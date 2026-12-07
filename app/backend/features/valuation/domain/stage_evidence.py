"""Read validated saved stage evidence without changing financial observations."""

import hashlib
import os
from datetime import datetime
from pathlib import Path

from ..paths import service_directory
from ._contracts import error_messages, local_registry, read
from .history import _amount, _forecast


TITLES = {
    "company_metadata": "Company and security", "market_data": "Market data",
    "earnings_reports": "Earnings reports", "forecasts": "Published forecasts",
    "data_readiness": "Data readiness", "normalized_data": "Comparable financial data",
    "assumptions": "Scenario assumptions", "valuation": "Valuation",
    "numeric_review": "Calculation review", "report": "Report", "render_review": "Presentation review",
}


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contained(path, base):
    path = Path(path)
    if path != path.resolve() or not path.is_relative_to(base) or not path.is_file():
        raise ValueError("A referenced file is unavailable inside this ticker's workspace.")
    return path


def service_folder(service):
    folder = service_directory(service)
    manifest = read(folder / "service.json")
    if manifest["id"] != service:
        raise ValueError("The service manifest has a different identity.")
    # Instructions, configuration and contracts remain the executable agent specification.
    (folder / manifest["instructions"]).read_text()
    read(folder / manifest["config"])
    return folder, manifest


def validate_envelope(path, base, service, direction="output", expected_hash=None):
    contained(path, base)
    value = read(path)
    if not isinstance(value, dict):
        raise ValueError("The saved stage document must be a JSON object.")
    if value.get("service") != service:
        raise ValueError("The saved file belongs to a different service.")
    if expected_hash and digest(path) != expected_hash:
        raise ValueError("The saved file does not match its referenced SHA-256.")
    folder, manifest = service_folder(service)
    schema_path = folder / manifest[f"{direction}_schema"]
    if value.get("schema_version") != manifest["version"]:
        schema_path = folder / "schemas/legacy" / ("v" + value.get("schema_version", "")) / f"{direction}.schema.json"
    if not schema_path.is_file():
        raise ValueError("No matching producer contract is available for this saved version.")
    problems = error_messages(value, read(schema_path), local_registry(folder, service))
    if problems:
        raise ValueError("Saved stage contract validation failed. " + "; ".join(problems[:3]))
    return value


def identity(value):
    data = value.get("data", {})
    return (data.get("security") or {}).get("id") or data.get("security_id")


def load_artifact(root, base, path, service, cutoff, security=None, expected_hash=None, direction="output"):
    document = validate_envelope(path, base, service, direction, expected_hash)
    if stamp(document["as_of"]) > stamp(cutoff):
        raise ValueError("The saved artifact is newer than this research cutoff.")
    if direction == "output" and security and identity(document) not in (security, None):
        raise ValueError("The saved artifact belongs to a different security.")
    return {"path": path.relative_to(root).as_posix(), "hash": digest(path), "data": document}


def source_path(root, base, envelope, relative, content_hash=None):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError("The saved source path is invalid.")
    path = root / envelope["path"]
    target = Path(os.path.normpath(path.parent / relative))
    contained(target, base)
    if content_hash and digest(target) != content_hash:
        raise ValueError("The saved source does not match its recorded hash.")
    return target


def collect(workspace, record, definitions):
    """Discover same-security saved outputs, with older standalone evidence clearly dated."""
    root = workspace.root
    base = root / "StockValution" / record["ticker"]
    outputs, issues = {}, {d["id"]: [] for d in definitions}
    cutoff = record["date"]
    primary = None
    for link in record.get("files", []):
        path = root / link["path"]
        try:
            raw = read(contained(path, base))
            if isinstance(raw, dict) and raw.get("run_id") == record["run_id"] and raw.get("service") in {"orchestrator", "forecastService"}:
                primary = load_artifact(root, base, path, raw["service"], cutoff)
                break
        except (OSError, ValueError, KeyError, TypeError):
            continue
    security = identity(primary["data"]) if primary else None
    if primary:
        document = primary["data"]
        if document["service"] == "forecastService":
            outputs["forecasts"] = primary
        else:
            for row in document["data"].get("stage_results", []):
                sid, ref = row.get("stage_id"), row.get("output")
                if sid not in issues or not ref:
                    continue
                try:
                    target = source_path(root, base, primary, ref["path"], ref.get("content_hash"))
                    outputs[sid] = load_artifact(root, base, target, row["service"], cutoff, security, ref.get("content_hash"))
                except (OSError, ValueError, KeyError, TypeError) as error:
                    issues[sid].append(str(error))
    # Source stages are reusable candidates for this record. Reviewing one never
    # relabels its date or claims that a refresh has taken place.
    candidates = {
        "company_metadata": [base / "evidence/earnings/company_metadata.json"],
        "earnings_reports": list(base.glob("evidence/earnings/runs/*/output.json")) + [base / "evidence/earnings/output.json"],
    }
    lookup = {d["id"]: d for d in definitions}
    for sid, paths in candidates.items():
        if sid in outputs:
            continue
        valid = []
        for path in paths:
            try:
                artifact = load_artifact(root, base, path, lookup[sid]["service"], cutoff, security)
                if sid == "company_metadata" and (artifact["data"]["data"].get("security") or {}).get("ticker") != record["ticker"]:
                    continue
                valid.append(artifact)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        if valid:
            outputs[sid] = max(valid, key=lambda a: stamp(a["data"]["as_of"]))
            security = security or identity(outputs[sid]["data"])
    # Input references explicitly identify upstream identity where the canonical
    # saved company location differs from another project's layout.
    if primary:
        inp = root / primary["path"]
        try:
            request = validate_envelope(inp.with_name("input.json"), base, primary["data"]["service"], "input")
            ref = request.get("inputs", {}).get("company_metadata")
            if ref and "company_metadata" not in outputs:
                target = source_path(root, base, primary, ref["path"], ref.get("content_hash"))
                outputs["company_metadata"] = load_artifact(root, base, target, "companyMetaService", cutoff, security, ref.get("content_hash"))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for sid, artifact in list(outputs.items()):
        actual = identity(artifact["data"])
        if security and actual and actual != security:
            outputs.pop(sid)
            issues[sid].append("The saved output has a different security identity.")
    inputs = {}
    for sid, artifact in outputs.items():
        source = root / artifact["path"]
        try:
            candidate = load_artifact(root, base, source.with_name("input.json"), artifact["data"]["service"], cutoff, direction="input")
            if candidate["data"]["run_id"] == artifact["data"]["run_id"] and candidate["data"]["as_of"] == artifact["data"]["as_of"]:
                inputs[sid] = candidate
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return outputs, inputs, issues, security


def documents(root, base, artifact):
    result = []
    attachments = {a["id"]: a for a in artifact["data"].get("artifacts", [])}
    for report in artifact["data"].get("data", {}).get("reports", []):
        doc = report.get("document") or {}
        if not doc.get("id"):
            continue
        row = {"id": doc["id"], "title": doc.get("title", doc["id"]), "period": doc.get("period_id"),
               "summary": report.get("summary"), "sourcePath": None, "summaryPath": None, "issues": []}
        for direction, ref in (("sourcePath", doc), ("summaryPath", attachments.get(doc.get("summary_artifact_id"), {}))):
            relative = ref.get("content_path") if direction == "sourcePath" else ref.get("path")
            if relative:
                try:
                    path = source_path(root, base, artifact, relative, ref.get("content_hash"))
                    if path.suffix.lower() not in {".pdf", ".json", ".html", ".txt"}:
                        raise ValueError("The report source uses an unsupported file type.")
                    row[direction] = path.relative_to(root).as_posix()
                except (OSError, ValueError) as error:
                    row["issues"].append(str(error))
        result.append(row)
    return result


def forecast(artifact, record, root=None):
    data = artifact["data"]["data"]
    sources = {s["id"]: s.get("provider", s["id"]) for s in artifact["data"].get("sources", [])}
    source_records = {s["id"]: s for s in artifact["data"].get("sources", [])}
    provider_ids = {}
    for audit in data.get("provider_audit", []):
        for source_id in audit.get("source_ids", []):
            provider_ids.setdefault(source_id, set()).add(audit["provider_id"])
    cells = {r["period_id"]: r for r in data.get("coverage", {}).get("annual_metric_coverage", [])}
    options = []
    suggestions = []
    for point in data.get("points", []):
        if point.get("metric") not in {"eps", "revenue"}:
            continue
        cell = cells.get(point.get("period_id"), {}).get(point["metric"], {})
        eligible = (point.get("status") == "available" and cell.get("compatible") is True
                    and point["id"] in cell.get("point_ids", []) and point.get("value") is not None
                    and point.get("security_id") == data.get("security_id"))
        eligible = eligible and point.get("origin") == "published_estimate"
        observed = [source_records[source_id]["accessed_at"] for source_id in point.get("source_ids", []) if source_id in source_records]
        option = {"id": point["id"], "period": point.get("period_id"), "metric": point["metric"],
                        "value": _amount(point, allow_rejected=True), "rawValue": point.get("raw_value_text"),
                        "numericValue": point.get("value"), "unit": point.get("unit"), "currency": point.get("currency"),
                        "scale": point.get("scale", 1), "sourceIds": point.get("source_ids", []),
                        "providerIds": sorted({pid for sid in point.get("source_ids", []) for pid in provider_ids.get(sid, [])}),
                        "origin": point.get("origin"), "asOf": max(observed, key=stamp) if observed else None,
                        "formulaId": point.get("formula_id"), "inputIds": point.get("input_ids", []),
                        "rationale": point.get("rationale"), "verification": point.get("verification"),
                        "provider": ", ".join(sources.get(s, s) for s in point.get("source_ids", [])),
                        "basis": point.get("basis"), "compatibilityBasis": cell.get("basis") or point.get("basis"), "eligible": eligible,
                        "reason": point.get("rationale") or ("Compatible published observation." if eligible else "This observation is unresolved.")}
        if point.get("origin") == "published_estimate":
            options.append(option)
        elif point.get("origin") in {"derived", "model_forecast", "analyst_assumption", "user_input", "user_override"}:
            option["provider"] = "Agent calculation" if point.get("origin") == "derived" else "Model or user proposal"
            suggestions.append(option)
    periods = [{"id": p["id"], "label": p.get("label", p["id"])} for p in data.get("periods", [])
               if p.get("kind") in {"fiscal_year", "forecast_year"} and p["id"] in cells]
    matrix = record.get("providerMatrix", [])
    if root is not None:
        base = root / "StockValution" / record["ticker"]
        view = _forecast(root, base, root / artifact["path"], artifact["data"], record.get("company", record["ticker"]), data["security_id"])
        matrix = view["providerMatrix"] if view else []
    return {"periods": periods, "candidates": options, "suggestions": suggestions, "providerMatrix": matrix}
