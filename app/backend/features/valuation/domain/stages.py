"""Persistent human review and one-stage agent handoffs for the research workflow."""

import copy
import fcntl
import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from ..paths import RESOURCE_ROOT
from ._contracts import read
from .stage_evidence import TITLES, collect, contained, documents, forecast, identity, load_artifact, service_folder, source_path
from .review_tables import review_value_issues, tables_for_stage, validate_review_values
from .workspace import Conflict, safe_path


SCHEMAS = Path(__file__).parent / "schemas"
ACTIONS = {"save", "approve", "rerun", "run"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def accounting_family(value):
    text = str(value).lower().replace("-", " ")
    if "normalized" in text:
        return text
    if "non gaap" in text or "adjusted" in text:
        return "adjusted EPS"
    if "gaap" in text:
        return "GAAP EPS"
    return text


def validate(value, schema):
    check = Draft202012Validator(read(SCHEMAS / schema), format_checker=FormatChecker())
    failures = list(check.iter_errors(value))
    if failures:
        raise ValueError("Stage review contract failed. " + failures[0].message)


def write_json(path, value):
    temp = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)


def empty_review():
    return {"approved_hash": None, "comment": "", "customization": {}, "selections": {},
            "history": [], "invalidated": False, "job": None}


def execution_customization(value):
    """Visual review choices are post-result proposals, checked separately against the saved output."""
    return {key: item for key, item in value.items() if key != "review_values"}


class StageWorkflow:
    def __init__(self, workspace):
        self.workspace = workspace
        self.root = workspace.root

    def definitions(self):
        service_folder("orchestrator")
        return read(RESOURCE_ROOT / "orchestrator/workflow.json")["stages"]

    def directory(self, record):
        return safe_path(self.root, self.root / "StockValution" / record["ticker"] / "reviews" / record["id"])

    def has_reviews(self, record):
        directory = self.directory(record)
        return (directory / "state.json").is_file() or any((directory / "revisions").glob("[0-9]*.json"))

    def state(self, record):
        path = self.directory(record) / "state.json"
        # The append-only revision is the commit record. A crash before the
        # convenience state pointer is replaced can recover that complete commit.
        choices = [path, *sorted(path.parent.glob("revisions/[0-9]*.json"), reverse=True)]
        valid = []
        for candidate in choices:
            if not candidate.exists():
                continue
            try:
                contained(candidate, self.directory(record))
                value = read(candidate)
                validate(value, "stage-review.schema.json")
                if value["record_id"] == record["id"]:
                    valid.append(value)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        if valid:
            return max(valid, key=lambda value: value["revision"])
        if path.exists():
            raise ValueError("No valid saved review revision could be recovered.")
        return {"schema_version": "1.0.0", "record_id": record["id"], "revision": 0, "stages": {}}

    @contextmanager
    def locked(self, record):
        directory = self.directory(record)
        directory.mkdir(parents=True, exist_ok=True)
        lock = safe_path(self.root, directory / ".lock")
        with lock.open("a") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(file, fcntl.LOCK_UN)

    def save(self, record, state):
        validate(state, "stage-review.schema.json")
        directory = self.directory(record)
        archive = safe_path(self.root, directory / "revisions")
        archive.mkdir(exist_ok=True)
        target = safe_path(self.root, archive / f"{state['revision']:06d}.json")
        if target.exists():
            raise Conflict("This review revision already exists. Refresh the stage view.")
        write_json(target, state)
        write_json(safe_path(self.root, directory / "state.json"), state)

    def descendants(self, stage_id, definitions):
        affected = {stage_id}
        for definition in definitions:
            if affected.intersection(definition.get("depends_on", [])):
                affected.add(definition["id"])
        return affected - {stage_id}

    def ancestors(self, stage_id, definitions):
        required = {stage_id}
        for definition in reversed(definitions):
            if definition["id"] in required:
                required.update(definition.get("depends_on", []))
        return required - {stage_id}

    def snapshot(self, record_id):
        record = self.workspace.get(record_id)
        return self.for_record(record)

    def for_record(self, record):
        return self._snapshot(record, self.state(record))

    def sources(self, record, definitions):
        return collect(self.workspace, record, definitions)

    def job_has_output(self, record, stage_id, job):
        return (self.root / job["outputPath"]).is_file()

    def result_document(self, record, stage_id, job, path, service, direction, security=None):
        base = self.root / "StockValution" / record["ticker"]
        return load_artifact(self.root, base, path, service, job["as_of"], security, direction=direction)

    def accept_documents(self, record, stage_id, service_input, service_output):
        """Standalone validation already reads the original files in place."""

    def _snapshot(self, record, state):
        definitions = self.definitions()
        outputs, inputs, issues, security = self.sources(record, definitions)
        base = self.root / "StockValution" / record["ticker"]
        stages = []
        by_id = {}
        for definition in definitions:
            sid, service = definition["id"], definition["service"]
            service_folder(service)
            review = copy.deepcopy(state["stages"].get(sid, empty_review()))
            job = review["job"]
            if job:
                # Build the display prompt from the current mount, including for saved pre-move jobs.
                job["prompt"] = self.stage_prompt(job["path"])
            dependencies = {dep: by_id[dep] for dep in definition.get("depends_on", [])}
            context = {dep: by_id[dep] for dep in self.ancestors(sid, definitions)}
            approved_dependencies = all(s["review"]["approved"] for s in dependencies.values())
            replaced = False
            output = outputs.get(sid)
            stage_issues = list(issues[sid])
            if job and self.job_has_output(record, sid, job):
                try:
                    job_request = self.job_request(record, sid, review)
                    self.check_dependencies(job_request, job, context, dependencies)
                    execution_changed = (job_request["comment"] != review["comment"]
                                         or execution_customization(job_request["customization"]) != execution_customization(review["customization"])
                                         or sid != "forecasts" and job_request["selections"] != review["selections"])
                    if execution_changed:
                        raise ValueError("This result predates the current comments or input changes.")
                    candidate = self.result_document(record, sid, job, self.root / job["outputPath"], service, "output", security)
                    if candidate["data"]["run_id"] != job["run_id"] or candidate["data"]["as_of"] != job["as_of"]:
                        raise ValueError("This stage result does not match the prepared run ID and cutoff.")
                    candidate_security = candidate["data"]["data"].get("security")
                    unresolved_failure = candidate_security is None and candidate["data"].get("status") == "failed"
                    if sid == "company_metadata" and not unresolved_failure and (candidate_security or {}).get("ticker") != record["ticker"]:
                        raise ValueError("The company output identifies another ticker.")
                    try:
                        input_path = (self.root / job["outputPath"]).with_name("input.json")
                        candidate_input = self.result_document(record, sid, job, input_path, service, "input")
                        if candidate_input["data"]["run_id"] != job["run_id"] or candidate_input["data"]["as_of"] != job["as_of"]:
                            raise ValueError("The saved service input has another run identity.")
                        if sid == "company_metadata" and candidate_input["data"]["inputs"].get("ticker", "").upper() != record["ticker"]:
                            raise ValueError("The company input identifies another ticker.")
                        self.check_input_references(record, candidate_input, job_request, base, identity(candidate["data"]) or security)
                    except (OSError, ValueError, KeyError, TypeError) as error:
                        raise ValueError("The completed stage needs its matching validated input. " + str(error))
                    self.accept_documents(record, sid, candidate_input, candidate)
                    output = candidate
                    inputs[sid] = candidate_input
                    replaced = True
                    job["status"] = "completed"
                    if sid == "company_metadata":
                        security = identity(candidate["data"])
                except (OSError, ValueError, KeyError, TypeError) as error:
                    stage_issues.append(str(error))
                    job["status"] = "invalid"
            stale = bool(output and review["invalidated"] and not replaced)
            dependency_fingerprints = {dep: s["fingerprint"] for dep, s in dependencies.items()}
            stamp = fingerprint({"output": output["hash"] if output else None,
                                 "input": (inputs.get(sid) or {}).get("hash"),
                                 "comment": review["comment"],
                                 "customization": review["customization"], "selections": review["selections"],
                                 "dependencies": dependency_fingerprints})
            approved = bool(output and not stale and approved_dependencies and review["approved_hash"] == stamp
                            and (not job or job["status"] == "completed"))
            if review["approved_hash"] and not approved:
                stale = True
            review["approved"] = approved
            summary = self.summary(sid, output)
            if output and output["data"]["as_of"] != record["date"]:
                stage_issues.append("Saved evidence dated " + output["data"]["as_of"] + ". Its original date is preserved for review.")
            result = {"id": sid, "title": TITLES.get(sid, sid.replace("_", " ").title()), "service": service,
                      "dependsOn": list(dependencies), "summary": summary, "input": inputs.get(sid), "output": output,
                      "review": review, "issues": stage_issues, "documents": [], "files": [], "forecast": None, "job": job,
                      "fingerprint": stamp, "canApprove": False, "canRun": approved_dependencies,
                      "status": "not_started"}
            if sid == "earnings_reports" and output:
                result["documents"] = documents(self.root, base, output)
                for doc in result["documents"]:
                    stage_issues.extend(doc["issues"])
            if sid == "forecasts" and output:
                result["forecast"] = forecast(output, record, self.root)
            result["reviewTables"] = tables_for_stage(RESOURCE_ROOT, result)
            evidence_errors = self.evidence_errors(output, base)
            result["issues"].extend(evidence_errors)
            if output:
                for ref in output["data"].get("artifacts", []):
                    try:
                        asset = source_path(self.root, base, output, ref["path"], ref.get("content_hash"))
                        if asset.suffix.lower() in {".html", ".pdf", ".json", ".txt", ".png", ".jpg", ".jpeg", ".webp"}:
                            result["files"].append({"id": ref["id"], "label": ref.get("description") or asset.name,
                                                    "path": asset.relative_to(self.root).as_posix()})
                    except (OSError, ValueError, KeyError):
                        pass
            blocking = self.approval_issues(result)
            blocking.extend(review_value_issues(result))
            blocking.extend(evidence_errors)
            if output and sid in {"normalized_data", "assumptions"}:
                from .stage_selection import forecast_selection_issues
                chosen = by_id["forecasts"]["review"]["selections"]
                normalized = output["data"]["data"] if sid == "normalized_data" else (
                    (by_id["normalized_data"]["output"] or {}).get("data", {}).get("data"))
                blocking.extend(forecast_selection_issues(sid, output["data"]["data"], chosen, normalized))
            if blocking:
                approved = False
                review["approved"] = False
            if not approved_dependencies:
                stage_issues.append("Review and approve upstream stages first: " + ", ".join(s["title"] for s in dependencies.values() if not s["review"]["approved"]) + ".")
            if stale:
                stage_issues.append("The stage or its dependencies changed. Run it again before approving.")
            result["issues"].extend(problem for problem in blocking if problem not in result["issues"])
            result["canApprove"] = bool(output and approved_dependencies and not stale and not blocking
                                         and (not job or job["status"] not in {"sending", "submitted", "uncertain", "invalid"}))
            if approved:
                result["status"] = "approved"
            elif job and job["status"] in {"sending", "submitted", "uncertain", "ready"}:
                result["status"] = "ready_to_run" if job["status"] == "ready" else "queued"
            elif job and job["status"] == "invalid":
                result["status"] = "invalid"
            elif stale:
                result["status"] = "stale"
            elif output:
                result["status"] = "awaiting_review" if not blocking else "blocked"
            elif not approved_dependencies:
                result["status"] = "blocked"
            stages.append(result)
            by_id[sid] = result
        next_stage = next((s["id"] for s in stages if not s["review"]["approved"] and (s["canApprove"] or s["canRun"])), None)
        return {"record": record, "revision": state["revision"], "stages": stages, "nextStage": next_stage}

    def summary(self, sid, output):
        if not output:
            return "This stage has no validated saved output yet."
        data = output["data"].get("data", {})
        if sid == "company_metadata":
            return (data.get("company") or {}).get("legal_name", "Company identity saved.")
        for key in ("coverage", "readiness_gate"):
            if isinstance(data.get(key), dict) and data[key].get("reason"):
                return data[key]["reason"]
        if output["data"].get("issues"):
            return output["data"]["issues"][0].get("message", "Saved output ready for review.")
        return "Saved " + TITLES.get(sid, sid).lower() + " output is available for review."

    def approval_issues(self, stage):
        output = stage["output"]
        if not output:
            return []
        document = output["data"]
        data = document["data"]
        issues = []
        if document.get("status") == "failed":
            issues.append("The service reported a failed result. Resolve its findings before approval.")
        if stage["id"] == "company_metadata" and (data.get("identity_resolution") or {}).get("status") != "resolved":
            issues.append("The company and security identity is unresolved.")
        if stage["id"] == "earnings_reports":
            coverage = data.get("coverage", {})
            if not coverage.get("complete") or not coverage.get("quarterly_reporting_complete"):
                issues.append("Required annual or quarterly earnings coverage is incomplete.")
            actuals = coverage.get("annual_actual_coverage", [])
            if len(actuals) < 2 or any((row.get(metric) or {}).get("compatible") is not True
                                      or (row.get(metric) or {}).get("status") != "available"
                                      for row in actuals for metric in ("eps", "revenue")):
                issues.append("Two years of reported revenue and GAAP diluted EPS are required.")
            if len(stage["documents"]) < 5 or any(doc["issues"] or not doc["sourcePath"] or not doc["summaryPath"]
                                                  for doc in stage["documents"]):
                issues.append("Required report originals and their saved summaries must be available and hash-verified.")
        if stage["id"] == "forecasts":
            if len(stage["forecast"]["periods"]) != 5:
                issues.append("Exactly five future annual forecast periods must be present for approval.")
            try:
                self.validate_selections(stage, stage["review"]["selections"])
            except ValueError as error:
                issues.append(str(error))
            candidates = {p["id"]: p for p in stage["forecast"]["candidates"]}
            bases = set()
            for period in stage["forecast"]["periods"]:
                for metric in ("eps", "revenue"):
                    selected = stage["review"]["selections"].get(period["id"], {}).get(metric)
                    candidate = candidates.get(selected)
                    if not candidate or not candidate["eligible"]:
                        issues.append(f"{period['id']} {metric.upper()} needs a compatible published source selection.")
                    elif metric == "eps":
                        bases.add(accounting_family(candidate["compatibilityBasis"]))
            if len(bases) > 1:
                issues.append("Selected EPS accounting definitions differ. Resolve them in source evidence before approval.")
            if not data.get("coverage", {}).get("five_year_published_coverage_complete"):
                issues.append("The five-year published forecast requirement has unresolved coverage.")
        if stage["id"] == "data_readiness":
            if data.get("readiness_gate", {}).get("status") != "passed" or data.get("release_status") != "approved":
                issues.append("The mandatory data-readiness review has not passed.")
        if stage["id"] in {"numeric_review", "render_review"} and data.get("release_status") != "approved":
            issues.append("The review has blocking findings or an unapproved release.")
        return issues

    def validate_selections(self, stage, selections):
        if not isinstance(selections, dict):
            raise ValueError("Forecast selections must be an object.")
        if stage["id"] != "forecasts":
            if selections:
                raise ValueError("Source selections apply to the forecast stage.")
            return
        details = stage["forecast"] or {"periods": [], "candidates": []}
        periods = {p["id"] for p in details["periods"]}
        candidates = {p["id"]: p for p in details["candidates"]}
        for period, choices in selections.items():
            if period not in periods or not isinstance(choices, dict) or choices.keys() - {"eps", "revenue"}:
                raise ValueError("The selection contains an unknown forecast period or metric.")
            for metric, selected in choices.items():
                candidate = candidates.get(selected) if isinstance(selected, str) else None
                if not candidate or candidate["period"] != period or candidate["metric"] != metric:
                    raise ValueError("A selected point does not match this fiscal year and metric.")

    def update(self, record_id, stage_id, action, revision, comment="", customization=None, selections=None, *, before_update=None):
        if not isinstance(stage_id, str) or not isinstance(action, str) or action not in ACTIONS:
            raise ValueError("Choose save, approve or rerun for the stage.")
        if not isinstance(revision, int) or isinstance(revision, bool):
            raise ValueError("A review revision is required.")
        customization = {} if customization is None else customization
        if not isinstance(comment, str) or len(comment) > 12000 or not isinstance(customization, dict):
            raise ValueError("Comments and customizations must use the expected text and JSON formats.")
        if len(json.dumps(customization, allow_nan=False)) > 12000:
            raise ValueError("The input customization is too large.")
        record = self.workspace.get(record_id)
        with self.locked(record):
            state = self.state(record)
            if state["revision"] != revision:
                raise Conflict("The stage review changed in another window. Refresh before saving.")
            if before_update is not None:
                before_update()
            snapshot = self._snapshot(record, state)
            index = {s["id"]: s for s in snapshot["stages"]}
            if stage_id not in index:
                raise ValueError("Unknown workflow stage.")
            current = state["stages"].setdefault(stage_id, empty_review())
            selected = current["selections"] if selections is None else selections
            self.validate_selections(index[stage_id], selected)
            validate_review_values(index[stage_id], customization, selections=selected)
            if current.get("job") and (index[stage_id].get("job") or {}).get("status") == "completed":
                # A validated result with matching dependencies consumes the run's old
                # invalidation. Pending visual proposals still have their own checks.
                current["invalidated"] = False
                current.pop("proposal_invalidated", None)
            changed = any(current[k] != v for k, v in (("comment", comment), ("customization", customization), ("selections", selected)))
            if changed:
                if customization != current["customization"] and index[stage_id]["output"]:
                    raw_changed = execution_customization(customization) != execution_customization(current["customization"])
                    proposed = {**index[stage_id], "review": {**index[stage_id]["review"], "customization": customization, "selections": selected}}
                    pending = bool(review_value_issues(proposed))
                    if raw_changed:
                        current["invalidated"] = True
                        current.pop("proposal_invalidated", None)
                    elif pending:
                        if not current["invalidated"] or current.get("proposal_invalidated"):
                            current["proposal_invalidated"] = True
                        current["invalidated"] = True
                    elif current.pop("proposal_invalidated", False):
                        current["invalidated"] = False
                current.update(comment=comment, customization=customization, selections=selected, approved_hash=None)
                for sid in self.descendants(stage_id, self.definitions()):
                    target = state["stages"].setdefault(sid, empty_review())
                    target["invalidated"], target["approved_hash"] = True, None
                    target.pop("proposal_invalidated", None)
            if action in {"rerun", "run"}:
                if not index[stage_id]["canRun"]:
                    raise Conflict("Approve the upstream stages before running this stage.")
                self.prepare(record, stage_id, state)
            elif action == "approve":
                updated = next(s for s in self._snapshot(record, state)["stages"] if s["id"] == stage_id)
                if not updated["canApprove"]:
                    raise Conflict("This stage cannot be approved. " + " ".join(updated["issues"][:4]))
                current["approved_hash"] = updated["fingerprint"]
                current["invalidated"] = False
                current.pop("proposal_invalidated", None)
            current["history"].append({"at": now(), "action": action, "comment": comment})
            state["revision"] += 1
            self.save(record, state)
        return self.snapshot(record_id)

    def stage_prompt(self, relative):
        request = self.root / relative
        return (f"Read {RESOURCE_ROOT / 'stage-instructions.md'} and execute the single saved stage request "
                f"at {request}. Save input.json and output.json beside request.json, then pause for user review.")

    def prepare(self, record, stage_id, state):
        snapshot = self._snapshot(record, state)
        index = {s["id"]: s for s in snapshot["stages"]}
        stage = index[stage_id]
        review = state["stages"][stage_id]
        job_id = f"{record['ticker']}_{stage_id}_{uuid.uuid4().hex}"
        directory = safe_path(self.root, self.directory(record) / "jobs" / job_id)
        directory.mkdir(parents=True)
        source = stage["output"]
        dependencies = {}
        for sid in self.ancestors(stage_id, self.definitions()):
            item = index[sid]
            dependencies[sid] = {"path": os.path.relpath(self.root / item["output"]["path"], directory),
                                 "content_hash": item["output"]["hash"], "review_hash": item["fingerprint"],
                                 "review": {k: item["review"][k] for k in ("comment", "customization", "selections", "approved_hash")}}
        affected = self.descendants(stage_id, self.definitions())
        request = {"schema_version": "1.0.0", "record_id": record["id"], "ticker": record["ticker"],
                   "stage_id": stage_id, "service": stage["service"], "run_id": job_id, "as_of": now(),
                   "comment": review["comment"], "customization": review["customization"], "selections": review["selections"],
                   "source_output": {"path": os.path.relpath(self.root / source["path"], directory), "content_hash": source["hash"]} if source else None,
                   "dependencies": dependencies, "expected_output_path": "output.json", "input_path": "input.json",
                   "following_stages": [d["id"] for d in self.definitions() if d["id"] in affected],
                   "execution": "one_stage_then_pause_for_review"}
        validate(request, "stage-job.schema.json")
        self.write_request(record, stage_id, directory / "request.json", request)
        relative = (directory / "request.json").relative_to(self.root).as_posix()
        review["job"] = {"id": job_id, "path": relative, "outputPath": (directory / "output.json").relative_to(self.root).as_posix(),
                         "prompt": self.stage_prompt(relative),
                         "status": "ready", "run_id": job_id, "as_of": request["as_of"],
                         "dependency_hashes": {sid: index[sid]["fingerprint"] for sid in stage["dependsOn"]}}
        review["invalidated"], review["approved_hash"] = True, None
        for sid in affected:
            target = state["stages"].setdefault(sid, empty_review())
            target["invalidated"], target["approved_hash"] = True, None
            target["job"] = None

    def write_request(self, record, stage_id, path, request):
        write_json(path, request)

    def read_request(self, record, stage_id, path):
        return read(contained(path, self.directory(record)))

    def job_request(self, record, stage_id, review):
        job = review["job"]
        path = safe_path(self.directory(record), self.root / job["path"])
        request = self.read_request(record, stage_id, path)
        validate(request, "stage-job.schema.json")
        definition = next(d for d in self.definitions() if d["id"] == stage_id)
        if any(request[k] != value for k, value in (("record_id", record["id"]), ("ticker", record["ticker"]),
                                                   ("service", definition["service"]), ("stage_id", stage_id),
                                                   ("run_id", job["run_id"]), ("as_of", job["as_of"]))):
            raise ValueError("The stage job identity changed.")
        if path.name != "request.json" or self.root / job["outputPath"] != path.with_name("output.json"):
            raise ValueError("The stage job paths changed.")
        return request

    def check_dependencies(self, request, job, context, direct):
        if request["dependencies"].keys() != context.keys() or job["dependency_hashes"].keys() != direct.keys():
            raise ValueError("The stage job does not include its complete approved dependency context.")
        directory = (self.root / job["path"]).parent
        for sid, stage in context.items():
            reference = request["dependencies"][sid]
            expected_path = self.root / (stage["output"] or {}).get("path", "")
            supplied_path = Path(os.path.normpath(directory / reference["path"]))
            expected_review = {k: stage["review"][k] for k in ("comment", "customization", "selections", "approved_hash")}
            if (Path(reference["path"]).is_absolute() or not stage["review"]["approved"] or supplied_path != expected_path
                    or reference["content_hash"] != stage["output"]["hash"]
                    or reference["review_hash"] != stage["fingerprint"] or reference["review"] != expected_review):
                raise ValueError("The stage job was prepared for earlier upstream reviews.")
        if any(job["dependency_hashes"][sid] != stage["fingerprint"] for sid, stage in direct.items()):
            raise ValueError("The stage job dependency fingerprint changed.")

    def referenced_output(self, record, artifact, ref, base, cutoff, security):
        target = source_path(self.root, base, artifact, ref["path"], ref.get("content_hash"))
        return target, load_artifact(self.root, base, target, ref["service"], cutoff, security, ref.get("content_hash"))

    def check_input_references(self, record, artifact, request, base, security):
        references = []

        def visit(value):
            if isinstance(value, dict):
                if {"path", "service", "schema_version"}.issubset(value):
                    references.append(value)
                else:
                    for child in value.values():
                        visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(artifact["data"].get("inputs", {}))
        verified = {}
        for ref in references:
            target, saved = self.referenced_output(record, artifact, ref, base, request["as_of"], security)
            if saved["data"]["schema_version"] != ref["schema_version"]:
                raise ValueError("An input reference names the wrong producer version.")
            verified[target] = saved["hash"]
        definition = next(d for d in self.definitions() if d["id"] == request["stage_id"])
        job_directory = (self.root / artifact["path"]).parent
        for sid in definition.get("depends_on", []):
            ref = request["dependencies"][sid]
            target = Path(os.path.normpath(job_directory / ref["path"]))
            if verified.get(target) != ref["content_hash"]:
                raise ValueError("The service input omits or replaces an approved upstream artifact.")

    def evidence_errors(self, output, base):
        errors = []
        if output:
            for ref in output["data"].get("artifacts", []):
                try:
                    source_path(self.root, base, output, ref["path"], ref.get("content_hash"))
                except (OSError, ValueError, KeyError) as error:
                    errors.append(str(error))
        return list(dict.fromkeys(errors))

    def claim_dispatch(self, record_id, stage_id, job_id, *, before_claim=None):
        if not isinstance(stage_id, str) or not isinstance(job_id, str):
            raise ValueError("A workflow stage and job ID are required.")
        record = self.workspace.get(record_id)
        with self.locked(record):
            if before_claim is not None:
                before_claim()
            state = self.state(record)
            review = state["stages"].get(stage_id) or {}
            job = review.get("job")
            if not job or job["id"] != job_id or job["status"] != "ready":
                raise Conflict("This stage job was already dispatched or superseded.")
            current = next(s for s in self._snapshot(record, state)["stages"] if s["id"] == stage_id)
            if not current["canRun"] or current["job"]["status"] != "ready":
                raise Conflict("The stage dependencies changed. Prepare a new run.")
            request = self.job_request(record, stage_id, review)
            all_stages = {s["id"]: s for s in self._snapshot(record, state)["stages"]}
            context = {sid: all_stages[sid] for sid in self.ancestors(stage_id, self.definitions())}
            self.check_dependencies(request, job, context, {sid: all_stages[sid] for sid in current["dependsOn"]})
            if any(request[k] != review[k] for k in ("comment", "customization", "selections")):
                raise Conflict("The saved feedback changed after this job was prepared. Prepare a new run.")
            job["status"] = "sending"
            state["revision"] += 1
            self.save(record, state)
            return {"id": job_id, "prompt": self.stage_prompt(job["path"])}

    def finish_dispatch(self, record_id, stage_id, job_id, status):
        if not isinstance(status, str) or status not in {"submitted", "uncertain", "ready"}:
            raise ValueError("Unknown stage dispatch outcome.")
        record = self.workspace.get(record_id)
        with self.locked(record):
            state = self.state(record)
            job = (state["stages"].get(stage_id) or {}).get("job")
            if not job or job["id"] != job_id:
                raise Conflict("This stage job has been superseded.")
            if job["status"] != "sending":
                raise Conflict("This stage job is no longer waiting for delivery.")
            job["status"] = status
            state["revision"] += 1
            self.save(record, state)
        return self.snapshot(record_id)

    def artifact(self, record_id, stage_id, direction, document_id=None):
        snapshot = self.snapshot(record_id)
        stage = next((s for s in snapshot["stages"] if s["id"] == stage_id), None)
        if not stage:
            raise KeyError("Unknown workflow stage.")
        if direction in {"input", "output"}:
            path = (stage[direction] or {}).get("path")
        elif direction in {"source", "summary"}:
            doc = next((d for d in stage["documents"] if d["id"] == document_id), {})
            path = doc.get("sourcePath" if direction == "source" else "summaryPath")
        elif direction == "artifact":
            path = next((f["path"] for f in stage["files"] if f["id"] == document_id), None)
        else:
            raise ValueError("Choose a saved stage input, output, original or summary.")
        if not path:
            raise KeyError("The requested artifact is unavailable.")
        base = self.root / "StockValution" / snapshot["record"]["ticker"]
        return contained(self.root / path, base)
