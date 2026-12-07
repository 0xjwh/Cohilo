"""Share research requests with the orchestrator and keep private UI state on disk."""

import hashlib
import json
import re
import sqlite3
import subprocess
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from research_workspace.paths import ROOT as WORKSPACE_ROOT

from ..paths import RESOURCE_ROOT
from ._contracts import error_messages, local_registry, read
from .chat import cli_environment, codex_binary
from .history import TICKER, _date, history


REQUEST_STAMP = re.compile(r"\d{8}T\d{6}Z_[0-9a-f]{12}")


class Conflict(Exception):
    """The request state changed while the client was acting on it."""


def safe_path(root, path):
    if not path.is_relative_to(root) or path != path.resolve():
        raise ValueError("The file must be inside the local workspace.")
    return path


def request_id(relative_output_path):
    return hashlib.sha256(relative_output_path.as_posix().encode()).hexdigest()[:24]


def research_prompt(path):
    return (
        f"Open the saved research request at {path}. Read {RESOURCE_ROOT / 'README.md'}, "
        f"{RESOURCE_ROOT / 'stage-instructions.md'} and {RESOURCE_ROOT / 'orchestrator/service.json'}. Use the staged review workflow. "
        "Inspect its saved review state, prepare the first eligible stage job, then execute that stage only. "
        "Preserve the job's run ID, cutoff and referenced evidence. Save its validated output at the job's "
        "expected output path, then stop for user review before executing a dependent stage. "
        "Use existing permitted evidence and public sources. This request grants no access "
        "to credential files and authorizes no purchases."
    )


class Workspace:
    def __init__(self, root, thread_id=None):
        self.root = Path(root).resolve()
        self.identifier = hashlib.sha256(str(self.root).encode()).hexdigest()[:24]
        state = safe_path(self.root, self.root / ".evaluation-app")
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = safe_path(self.root, state / "workspace.sqlite3")
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS dispatches (
                    record TEXT PRIMARY KEY, status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY, record TEXT NOT NULL, role TEXT NOT NULL,
                    content TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_by_record ON messages(record, id);
            """)
            if thread_id:
                linked = str(uuid.UUID(thread_id))
                db.execute("INSERT OR REPLACE INTO settings VALUES ('thread', ?)", (linked,))
        self.codex = codex_binary()

    @property
    def thread(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT value FROM settings WHERE name = 'thread'").fetchone()
            return row[0] if row else None

    @property
    def dispatch_available(self):
        return bool(self.codex and self.thread)

    def connect(self):
        return sqlite3.connect(self.db, timeout=5)

    def validate_request(self, request):
        service = RESOURCE_ROOT / "orchestrator"
        manifest = read(service / "service.json")
        schema = read(service / manifest["input_schema"])
        errors = error_messages(request, schema, local_registry(service, manifest["id"]))
        if errors:
            raise ValueError("Orchestrator request failed validation. " + " ".join(errors))

    def create(self, ticker):
        if not isinstance(ticker, str) or not TICKER.fullmatch(ticker.strip().upper()):
            raise ValueError("Enter a ticker of up to 20 characters, such as MU or BRK.B.")
        ticker = ticker.strip().upper()
        service = RESOURCE_ROOT / "orchestrator"
        manifest = read(service / "service.json")
        now = datetime.now(timezone.utc)
        run_id = f"{ticker}_{now:%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:12]}"
        request = {
            "schema_version": manifest["version"], "service": manifest["id"], "run_id": run_id,
            "as_of": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "inputs": {"ticker": ticker}, "options": read(service / manifest["config"])["defaults"],
        }
        self.validate_request(request)
        directory = safe_path(self.root, self.root / "StockValution" / ticker / "runs" / run_id)
        directory.mkdir(parents=True, exist_ok=False)
        self.save_run_request(directory / "input.json", request)
        return self.get(request_id((directory / "output.json").relative_to(self.root)))

    def save_run_request(self, path, request):
        # Publish once, by rename, so simultaneous readers only see complete requests.
        temp = path.with_name(".input.tmp")
        temp.write_text(json.dumps(request, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.replace(path)

    def run_requests(self, library):
        for path in library.glob("*/runs/*/input.json"):
            if path != path.resolve():
                continue
            try:
                yield path, read(path)
            except (ValueError, OSError):
                continue

    def records(self):
        records = history(self.root)
        by_id = {r["id"]: r for r in records}
        names = {r["ticker"]: r["company"] for r in records if r.get("company")}
        dispatches = self.dispatch_statuses()
        library = safe_path(self.root, self.root / "StockValution")
        for path, request in self.run_requests(library):
            ticker, run_id = path.parents[2].name, path.parent.name
            if not TICKER.fullmatch(ticker) or not run_id.startswith(ticker + "_"):
                continue
            if not REQUEST_STAMP.fullmatch(run_id[len(ticker) + 1:]) or path != path.resolve():
                continue
            rid = request_id(path.with_name("output.json").relative_to(self.root))
            try:
                if (request["inputs"] != {"ticker": ticker} or request["run_id"] != run_id
                        or request["service"] != "orchestrator" or not isinstance(request["as_of"], str)):
                    continue
            except (OSError, KeyError, ValueError, TypeError):
                continue
            historical = by_id.get(rid)
            if historical:
                if historical["date"] == _date(request["as_of"]) and historical["run_id"] == run_id:
                    continue
                # An absent export must not let a whole-run output bypass the stored request cutoff.
                records.remove(historical)
            rel = path.relative_to(self.root).as_posix()
            status = dispatches.get(rid, "ready")
            summaries = {
                "ready": "The research request is saved. Run it in Codex to collect evidence and check whether a valuation is possible.",
                "submitted": "The request was sent to the linked Codex chat. Its result will appear here when the agent saves it.",
                "sending": "The request is being handed to Codex. Check the linked conversation for progress.",
                "uncertain": "Delivery could not be confirmed. Check the linked Codex chat before submitting the saved prompt manually.",
            }
            invalid = path.with_name("output.json").exists()
            if invalid:
                status = "invalid"
                summaries[status] = "The saved result could not be matched to this request and validated. Review it in the project chat."
            prompt = research_prompt(path)
            if invalid:
                prompt = (f"Review {path.with_name('output.json')} against {RESOURCE_ROOT / 'orchestrator/service.json'}. "
                          "Check its schema, run ID, cutoff and "
                          "security against the request. Diagnose the mismatch before making changes.")
            records.append({
                "id": rid, "run_id": run_id, "ticker": ticker, "company": names.get(ticker, ""),
                "kind": "request", "status": "invalid" if invalid else "pending", "date": request["as_of"], "title": "Estimation request",
                "summary": summaries[status], "dispatchStatus": status, "handoff": prompt,
                "metrics": [], "periods": [], "details": [],
                "files": [{"label": "Research request", "path": rel}],
            })
        for record in records:
            if record["kind"] == "request":
                self.stage_progress(record)
        return sorted(records, key=lambda r: (r["date"], r["id"]), reverse=True)

    def stage_workflow(self):
        from .stages import StageWorkflow
        return StageWorkflow(self)

    def stage_progress(self, record):
        """Summarize the current validated reviews without creating an orchestrator result."""
        stages = self.stage_workflow()
        try:
            if not stages.has_reviews(record):
                return
            workflow = stages.for_record(record)
        except (OSError, ValueError, KeyError):
            record.update(status="invalid", title="Stage review needs attention",
                          summary="The saved stage reviews could not be validated. Open Stages to review the issue.")
            return
        approved = sum(stage["review"]["approved"] for stage in workflow["stages"])
        total = len(workflow["stages"])
        record["stageProgress"] = {"approved": approved, "total": total}
        if total and approved == total:
            record.update(status="complete", title="Reviewed estimation",
                          summary=f"All {total} stages are approved. Open Stages to inspect the valuation and report.")
        else:
            record.update(status="in_review", title="Estimation in review",
                          summary=f"{approved} of {total} stages are approved. Open Stages to continue the review.")

    def get(self, rid, records=None):
        for record in self.records() if records is None else records:
            if record["id"] == rid:
                return record
        raise KeyError("This research record could not be found.")

    def attachment(self, rid, relative):
        record = self.get(rid)
        if relative not in {f["path"] for f in record["files"]}:
            raise KeyError("This file does not belong to the selected record.")
        base = self.root / "StockValution" / record["ticker"]
        path = safe_path(base, self.root / relative)
        if path.suffix.lower() not in {".json", ".html", ".pdf"} or not path.is_file():
            raise KeyError("This file is unavailable.")
        return path

    def messages(self, rid):
        with closing(self.connect()) as db:
            rows = db.execute("SELECT role, content FROM messages WHERE record = ? ORDER BY id", (rid,))
            return [{"role": role, "content": content} for role, content in rows]

    def save_turn(self, rid, before, question, reply):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT count(*) FROM messages WHERE record = ?", (rid,)).fetchone()[0]
            if count != before:
                raise Conflict("Another reply arrived first. Reopen the conversation and try again.")
            db.executemany("INSERT INTO messages(record, role, content) VALUES (?, ?, ?)", [
                (rid, "user", question), (rid, "assistant", reply)
            ])

    def mark_dispatch(self, rid, status):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE dispatches SET status = ? WHERE record = ?", (status, rid))

    def dispatch_statuses(self):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT record, status FROM dispatches"))

    def claim_dispatch(self, rid):
        with closing(self.connect()) as db, db:
            try:
                db.execute("INSERT INTO dispatches VALUES (?, 'sending')", (rid,))
            except sqlite3.IntegrityError as error:
                raise Conflict("This request has already been handed off. Check the linked chat.") from error

    def release_dispatch(self, rid):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM dispatches WHERE record = ?", (rid,))

    def dispatch(self, rid):
        record = self.get(rid)
        if record["kind"] != "request" or record["dispatchStatus"] == "invalid" or not self.dispatch_available:
            raise Conflict("Use the saved research prompt in your project chat.")
        path = self.attachment(rid, record["files"][0]["path"])
        request = read(path)
        self.validate_request(request)
        if request["options"] != read(RESOURCE_ROOT / "orchestrator/config.json")["defaults"]:
            raise Conflict("The saved options differ from the current defaults. Review this request in chat.")
        self.claim_dispatch(rid)
        delivery = self.send_to_codex(record["handoff"])
        if delivery["status"] == "ready":
            self.release_dispatch(rid)
            raise Conflict(delivery["message"])
        self.mark_dispatch(rid, delivery["status"])
        return self.get(rid), delivery["message"]

    def send_to_codex(self, prompt):
        """Deliver an already claimed request using the same project conversation."""
        if not self.dispatch_available:
            raise Conflict("Link a Codex project conversation, or copy the saved prompt into your chat.")
        try:
            completed = subprocess.run(
                [self.codex, "queue", "--thread", self.thread, "--message", prompt,
                 "--resume", "-C", str(WORKSPACE_ROOT)],
                cwd=WORKSPACE_ROOT, env=cli_environment(), stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=25, check=False,
            )
        except FileNotFoundError:
            return {"status": "ready", "message": "The Codex executable is unavailable. Copy the saved prompt into your chat."}
        except (OSError, subprocess.TimeoutExpired):
            return {"status": "uncertain", "message": "Delivery could not be confirmed. Check your Codex chat."}
        if completed.returncode:
            return {"status": "uncertain", "message": "Codex could not confirm delivery. Check your chat or use the saved prompt."}
        return {"status": "submitted", "message": "Sent to the linked Codex chat. Open that conversation if it needs to be resumed."}
