"""PostgreSQL review history and accepted documents. Original evidence stays under the ticker root."""

import hashlib
import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from tempfile import NamedTemporaryFile

import psycopg
from psycopg.types.json import Jsonb

from research_workspace.agent_archives import read_archive, safe_relative_path

from .domain.stage_evidence import contained, digest, identity, stamp
from .domain.stages import StageWorkflow, read, validate
from .domain.workspace import Conflict, safe_path


def restore_export(root, relative, body):
    """Publish a missing export without replacing a different file or following links."""
    path = safe_path(root, root / relative)
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, prefix=".export-") as pending:
            pending.write(body)
            pending.flush()
            try:
                os.link(pending.name, path)
            except FileExistsError:
                pass
    if not path.is_file() or digest(path) != hashlib.sha256(body).hexdigest():
        raise ValueError(f"The saved file differs from its committed document: {relative}")
    return path


def committed_archive(root, result):
    path = safe_path(root, root / safe_relative_path(result["archive_path"]))
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != result["archive_sha256"]:
        raise ValueError("The saved result bundle failed its hash check.")
    files = read_archive(raw)
    if {name: hashlib.sha256(body).hexdigest() for name, body in files.items()} != result["artifact_hashes"]:
        raise ValueError("The saved result bundle does not match its committed manifest.")
    return files


class PostgresStageWorkflow(StageWorkflow):
    def __init__(self, workspace):
        super().__init__(workspace)
        self.transaction = ContextVar("valuation_review_transaction", default=None)

    @contextmanager
    def locked(self, record):
        active = self.transaction.get()
        if active:
            if active[0] != record["id"]:
                raise RuntimeError("A valuation review transaction belongs to exactly one record.")
            yield active[1]
            return
        with psycopg.connect(self.workspace.dsn) as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                       ("valuation-review:" + record["id"],))
            token = self.transaction.set((record["id"], db))
            try:
                if not db.execute("SELECT 1 FROM valuation_review_records WHERE record_id=%s",
                                  (record["id"],)).fetchone():
                    self._import_record(record, db)
                yield db
            finally:
                self.transaction.reset(token)

    def has_reviews(self, record):
        with psycopg.connect(self.workspace.dsn) as db:
            row = db.execute(
                "SELECT EXISTS (SELECT 1 FROM valuation_review_revisions WHERE record_id=r.record_id AND revision>0) "
                "FROM valuation_review_records r WHERE record_id=%s", (record["id"],)).fetchone()
        if row:
            return row[0]
        directory = self.directory(record)
        return (directory / "state.json").exists() or (directory / "revisions").exists()

    def for_record(self, record):
        with self.locked(record):
            return super().for_record(record)

    def state(self, record):
        with self.locked(record) as db:
            latest = db.execute("SELECT document FROM valuation_review_revisions WHERE record_id=%s "
                                "ORDER BY revision DESC LIMIT 1", (record["id"],)).fetchone()
            return latest[0] if latest else {
                "schema_version": "1.0.0", "record_id": record["id"], "revision": 0, "stages": {}}

    def save(self, record, state):
        validate(state, "stage-review.schema.json")
        with self.locked(record) as db:
            if self.state(record)["revision"] + 1 != state["revision"]:
                raise Conflict("This review revision already exists. Refresh the stage view.")
            self._insert_revision(db, state)

    @staticmethod
    def _insert_revision(db, state):
        db.execute("INSERT INTO valuation_review_revisions(record_id,revision,document) VALUES (%s,%s,%s)",
                   (state["record_id"], state["revision"], Jsonb(state)))

    def _legacy_revisions(self, record):
        directory = self.directory(record)
        revisions = {}
        pointer = directory / "state.json"
        archive = safe_path(directory, directory / "revisions")
        files = sorted(archive.glob("[0-9]*.json"))
        if pointer.exists():
            files.append(pointer)
        for path in files:
            try:
                state = read(contained(path, directory))
                validate(state, "stage-review.schema.json")
                if state["record_id"] != record["id"]:
                    raise ValueError("The review belongs to a different record.")
                number = state["revision"]
                if path != pointer and path.stem != f"{number:06d}":
                    raise ValueError("The filename and review revision disagree.")
            except (ValueError, OSError, KeyError, TypeError) as exc:
                # Older file-based versions explicitly recover a torn convenience pointer.
                if path == pointer and revisions and not path.is_symlink():
                    continue
                raise ValueError(f"Cannot import valuation review {record['id']}/{path.name}: {exc}") from exc
            if number in revisions and revisions[number] != state:
                raise ValueError(f"Conflicting valuation review revision {number} for {record['id']}.")
            revisions[number] = state
        return [revisions[number] for number in sorted(revisions)]

    def _import_record(self, record, db):
        revisions = self._legacy_revisions(record)
        definitions = self.definitions()
        outputs, inputs, issues, security = super().sources(record, definitions)
        db.execute("INSERT INTO valuation_records(record_id,document) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                   (record["id"], Jsonb(record)))
        db.execute("INSERT INTO valuation_review_records(record_id,source_issues,source_security,source_kind) VALUES (%s,%s,%s,%s)",
                   (record["id"], Jsonb(issues), security, record["kind"]))
        for kind, group in (("baseline_input", inputs), ("baseline_output", outputs)):
            for stage, artifact in group.items():
                self._remember(record, stage, kind, artifact)
        imported_jobs = set()
        for state in revisions:
            self._insert_revision(db, state)
            for stage, review in state["stages"].items():
                job = review["job"]
                if job and job["id"] not in imported_jobs:
                    request = self.job_request(record, stage, review)
                    previous = db.execute("SELECT request,result FROM agent_jobs WHERE "
                                          "(job_id,record_id,stage)=(%s,%s,%s)", (job["id"], record["id"], stage)).fetchone()
                    if previous:
                        frozen, result = previous
                        path = self.root / job["path"]
                        if frozen["stage_request"] != request or digest(path) != frozen["request_sha256"]:
                            raise ValueError(f"The historical job request conflicts with its queued copy: {job['id']}")
                        if result:
                            self.remember_worker_result(record, stage, path.parent, result)
                    imported_jobs.add(job["id"])
            # Validate historical input/output pairs against the review and dependencies at the time.
            if any(review["job"] and (self.root / review["job"]["outputPath"]).is_file()
                   and not self._document(record, stage, self.root / review["job"]["outputPath"], "output")
                   for stage, review in state["stages"].items()):
                self._snapshot(record, state)

    def _remember(self, record, stage, kind, artifact, body=None):
        db = self.transaction.get()[1]
        name, expected = artifact["path"], artifact["hash"]
        key = (record["id"], stage, kind, name)
        row = db.execute("SELECT sha256 FROM valuation_stage_documents WHERE "
                         "(record_id,stage_id,kind,relative_path)=(%s,%s,%s,%s)", key).fetchone()
        if row:
            if row[0] != expected:
                raise ValueError(f"A different stage document already occupies {name}.")
            return
        if body is None:
            body = contained(self.root / name, self.root / "StockValution" / record["ticker"]).read_bytes()
        if hashlib.sha256(body).hexdigest() != expected or json.loads(body) != artifact["data"]:
            raise ValueError(f"Stage document changed during validation: {name}")
        db.execute("INSERT INTO valuation_stage_documents(record_id,stage_id,kind,relative_path,sha256,document,source_bytes) "
                   "VALUES (%s,%s,%s,%s,%s,%s,%s)", (*key, expected, Jsonb(artifact["data"]), body))

    def sources(self, record, definitions):
        db = self.transaction.get()[1]
        issues, security, source_kind = db.execute("SELECT source_issues,source_security,source_kind FROM valuation_review_records "
                                      "WHERE record_id=%s", (record["id"],)).fetchone()
        inputs, outputs = {}, {}
        for stage, document_kind, path, checksum, data in db.execute(
                "SELECT stage_id,kind,relative_path,sha256,document FROM valuation_stage_documents "
                "WHERE record_id=%s AND kind IN ('baseline_input','baseline_output')", (record["id"],)):
            (outputs if document_kind == "baseline_output" else inputs)[stage] = {"path": path, "hash": checksum, "data": data}
        if source_kind == "request" and record["kind"] != "request":
            # A whole-run conversation may publish an original run index after the request was opened.
            # Capture its newly available stages while retaining earlier, reviewed baselines.
            new_outputs, new_inputs, issues, resolved_security = super().sources(record, definitions)
            security = security or resolved_security
            for direction, current, candidates in (("output", outputs, new_outputs), ("input", inputs, new_inputs)):
                for stage, artifact in candidates.items():
                    if stage in current:
                        continue
                    if direction == "input" and stage in outputs and outputs[stage]["data"]["run_id"] != artifact["data"]["run_id"]:
                        continue
                    if direction == "output" and security and identity(artifact["data"]) not in (None, security):
                        continue
                    self._remember(record, stage, "baseline_" + direction, artifact)
                    current[stage] = artifact
            db.execute("UPDATE valuation_review_records SET source_kind=%s,source_issues=%s,source_security=%s "
                       "WHERE record_id=%s", (record["kind"], Jsonb(issues), security, record["id"]))
        return outputs, inputs, issues, security

    def _document(self, record, stage_id, path, kind):
        name = path.relative_to(self.root).as_posix()
        row = self.transaction.get()[1].execute("SELECT sha256,document FROM valuation_stage_documents "
                "WHERE (record_id,stage_id,kind,relative_path)=(%s,%s,%s,%s)",
                (record["id"], stage_id, kind, name)).fetchone()
        return {"path": name, "hash": row[0], "data": row[1]} if row else None

    def job_has_output(self, record, stage, job):
        if self._document(record, stage, self.root / job["outputPath"], "output"):
            return True
        if not super().job_has_output(record, stage, job):
            return False
        # A tracked worker job can only publish the exact pair accepted by its callback.
        row = self.transaction.get()[1].execute("SELECT status, result->'artifact_hashes' FROM agent_jobs "
                                               "WHERE job_id=%s", (job["id"],)).fetchone()
        if not row:
            return True
        if row[0] != "succeeded":
            return False
        directory = safe_path(self.directory(record), (self.root / job["outputPath"]).parent)
        return all((directory / name).is_file() and digest(contained(directory / name, directory)) == row[1][name]
                   for name in ("input.json", "output.json"))

    def result_document(self, record, stage_id, job, path, service, direction, security=None):
        saved = self._document(record, stage_id, path, direction)
        if saved:
            if direction == "output" and security and identity(saved["data"]) not in (security, None):
                raise ValueError("The saved artifact belongs to a different security.")
            return saved
        return super().result_document(record, stage_id, job, path, service, direction, security)

    def accept_documents(self, record, stage_id, service_input, service_output):
        self._remember(record, stage_id, "input", service_input)
        self._remember(record, stage_id, "output", service_output)

    def remember_worker_result(self, record, stage, directory, result, files=None):
        """Accept only the bytes represented by a successful callback, including pre-cutover jobs."""
        archive = files
        for kind, key in (("input", "service_input"), ("output", "service_output")):
            path = safe_path(self.root, directory / (kind + ".json"))
            name = path.relative_to(self.root).as_posix()
            checksum = result["artifact_hashes"][path.name]
            artifact = {"path": name, "hash": checksum, "data": result[key]}
            saved = self._document(record, stage, path, kind)
            if saved:
                if saved["hash"] != checksum:
                    raise ValueError("A committed worker result disagrees with the saved stage document.")
                continue
            if archive is not None:
                body = archive[path.name]
            else:
                body = path.read_bytes() if path.is_file() else None
                if body is None or hashlib.sha256(body).hexdigest() != checksum:
                    archive = committed_archive(self.root, result)
                    body = archive[path.name]
            self._remember(record, stage, kind, artifact, body)

    def write_request(self, record, stage_id, path, request):
        body = (json.dumps(request, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
        relative = path.relative_to(self.root).as_posix()
        self._remember(record, stage_id, "request", {"path": relative, "hash": hashlib.sha256(body).hexdigest(),
                                                     "data": request}, body)
        restore_export(self.root, relative, body)

    def read_request(self, record, stage_id, path):
        saved = self._document(record, stage_id, path, "request")
        if saved:
            return saved["data"]
        value = super().read_request(record, stage_id, path)
        validate(value, "stage-job.schema.json")
        self._remember(record, stage_id, "request", {"path":path.relative_to(self.root).as_posix(),
                                                    "hash":digest(path), "data":value})
        return value

    def referenced_output(self, record, artifact, ref, base, cutoff, security):
        if Path(ref["path"]).is_absolute():
            raise ValueError("The saved source path is invalid.")
        path = safe_path(base, Path(os.path.normpath((self.root / artifact["path"]).parent / ref["path"])))
        name = path.relative_to(self.root).as_posix()
        row = self.transaction.get()[1].execute(
            "SELECT sha256, document FROM valuation_stage_documents WHERE record_id=%s AND relative_path=%s "
            "AND kind IN ('baseline_output','output') LIMIT 1", (record["id"], name)).fetchone()
        if not row:
            return super().referenced_output(record, artifact, ref, base, cutoff, security)
        checksum, document = row
        if (ref.get("content_hash") not in (None, checksum) or document["service"] != ref["service"]
                or stamp(document["as_of"]) > stamp(cutoff) or security and identity(document) not in (None, security)):
            raise ValueError("The saved input reference disagrees with the approved upstream document.")
        return path, {"path": name, "hash": checksum, "data": document}

    def export_context(self, record, state, root):
        db = self.transaction.get()[1]
        jobs = {review["job"]["id"] for review in state["stages"].values() if review.get("job")}
        for kind, name, body in db.execute(
                "SELECT kind,relative_path,source_bytes FROM valuation_stage_documents WHERE record_id=%s",
                (record["id"],)):
            if kind in {"baseline_input", "baseline_output"} or Path(name).parent.name in jobs:
                restore_export(root, name, body)
        directory = safe_path(root, root / self.directory(record).relative_to(self.root))
        directory.mkdir(parents=True, exist_ok=True)
        # The staging directory is private and disposable. Include current SQL decisions for the worker.
        safe_path(root, directory / "state.json").write_text(json.dumps(state), encoding="utf-8")

    def export_document(self, record, relative, root):
        with self.locked(record) as db:
            row = db.execute("SELECT source_bytes FROM valuation_stage_documents WHERE record_id=%s AND "
                             "relative_path=%s LIMIT 1", (record["id"], relative)).fetchone()
            if row:
                return restore_export(root, relative, row[0])
        return None

    def artifact(self, record_id, stage_id, direction, document_id=None):
        if direction in {"input", "output"}:
            snap = self.snapshot(record_id)
            artifact = next((s[direction] for s in snap["stages"] if s["id"] == stage_id), None)
            if not artifact:
                raise KeyError("The requested artifact is unavailable.")
            return self.export_document(snap["record"], artifact["path"], self.root)
        return super().artifact(record_id, stage_id, direction, document_id)
