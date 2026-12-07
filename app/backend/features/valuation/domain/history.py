"""Read saved research into display records. Browsing never runs a financial service."""

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from ..paths import RESOURCE_ROOT, service_directory
from .forecast_matrix import manual_pages, provider_matrix


TICKER = re.compile(r"[A-Z0-9][A-Z0-9.\-^=]{0,19}")
MISSING = "—"
PRODUCERS = {"orchestrator", "forecastService", "reportService", "valuationService"}


def _rows(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _local_file(path, directory):
    """Only expose regular files at their actual location in this ticker's folder."""
    try:
        path.relative_to(directory)
        return path == path.resolve() and path.is_file()
    except (OSError, ValueError, RuntimeError):
        return False


def _read(path, directory):
    if _local_file(path, directory):
        try:
            value = json.loads(path.read_bytes())
            if isinstance(value, dict):
                return value
        except (OSError, UnicodeError, ValueError, RecursionError):
            pass
    return {}


@lru_cache(maxsize=12)
def _contract(folder, signature, contract):
    from ._contracts import local_registry, read
    manifest = read(folder / "service.json")
    return read(folder / manifest[contract]), local_registry(folder, manifest["id"])


@lru_cache(maxsize=48)
def _validated(raw, folder, signature, contract):
    from ._contracts import error_messages
    schema, registry = _contract(folder, signature, contract)
    document = json.loads(raw)
    if error_messages(document, schema, registry):
        return {}
    return document


def _validated_envelope(path, directory, expected, content_hash, contract):
    if not _local_file(path, directory):
        return {}
    try:
        raw = path.read_bytes()
        if content_hash and hashlib.sha256(raw).hexdigest() != content_hash:
            return {}
        document = json.loads(raw)
        service = document.get("service")
        if service not in PRODUCERS or (expected and service != expected):
            return {}
        folder = service_directory(service)
        schemas = sorted((folder / "schemas").rglob("*.schema.json"))
        signature = tuple(f.stat().st_mtime_ns for f in [folder / "service.json", *schemas])
        return _validated(raw, folder, signature, contract)
    except (OSError, AttributeError, KeyError, TypeError, UnicodeError, ValueError, RecursionError):
        return {}


def _validated_output(path, directory, expected=None, content_hash=None):
    return _validated_envelope(path, directory, expected, content_hash, "output_schema")


def _date(value):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except (OverflowError, ValueError):
            pass
    return None


def _base(root, directory, path, document, company, kind, title, date, status):
    rel = path.relative_to(root).as_posix()
    return {
        "id": hashlib.sha256(rel.encode()).hexdigest()[:24],
        "run_id": document.get("run_id", path.parent.name),
        "ticker": directory.name,
        "company": company,
        "kind": kind,
        "status": status,
        "date": date,
        "title": title,
        "summary": "",
        "metrics": [],
        "periods": [],
        "details": [],
        "files": [],
    }


def _files(root, directory, candidates):
    return [{"label": label, "path": path.relative_to(root).as_posix()}
            for label, path in candidates if _local_file(path, directory)]


def _metric(label, value):
    return {"label": label, "value": str(value)}


def _amount(point, allow_rejected=False):
    """Format the recorded scale. Only the provider comparison may display a rejected quote."""
    allowed = ("available", "rejected") if allow_rejected else ("available",)
    if point.get("status") not in allowed or not point.get("currency"):
        return MISSING
    try:
        amount = Decimal(str(point["value"])) * Decimal(str(point.get("scale", 1)))
        if not amount.is_finite():
            return MISSING
    except (KeyError, InvalidOperation):
        return MISSING
    suffix = ""
    if point.get("unit") == "currency":
        for divisor, compact in [(10**12, "T"), (10**9, "B"), (10**6, "M")]:
            if abs(amount) >= divisor:
                amount /= divisor
                suffix = compact
                break
    elif point.get("unit") != "currency_per_share":
        return MISSING
    currency = point["currency"]
    prefix = "$" if currency == "USD" else f"{currency} "
    return f"{prefix}{amount:,.2f}{suffix}"


def _observed_value(metric, period, cell, points, sources):
    if cell.get("status") != "available" or cell.get("compatible") is not True:
        return MISSING, ""
    observations = {}
    for point_id in cell.get("point_ids", []):
        point = points.get(point_id, {})
        if (point.get("period_id") != period or point.get("metric") != metric
                or point.get("origin") != "published_estimate"):
            continue
        value = _amount(point)
        if value == MISSING:
            continue
        names = observations.setdefault(value, [])
        for source_id in point.get("source_ids", []):
            source = sources.get(source_id, source_id)
            if source not in names:
                names.append(source)
    if not observations:
        return MISSING, ""
    # Show divergent figures separately. Matching display precision never establishes independence.
    source = " · ".join(f"{value} ({', '.join(names)})" for value, names in observations.items())
    if cell.get("basis"):
        source += f" · {cell['basis']}"
    return " / ".join(observations), source


def _website_gaps(root, directory, path, document):
    """Older runs retain locked/absent website cells in a dated, hash-pinned observation."""
    periods = {p.get("fiscal_year"): p for p in _rows(document["data"].get("periods"))
               if p.get("kind") in {"fiscal_year", "forecast_year"}}
    web_providers = {a["provider_id"] for a in _rows(document["data"].get("provider_audit"))
                     if a.get("transport") == "web" and a.get("attempt_status") == "available"}
    notes = {}
    for item in _rows(document.get("artifacts")):
        if item.get("kind") != "website_observations" or not item.get("content_hash"):
            continue
        file = _reference(root, directory, path.parent, item.get("path"), {".json"})
        if not file:
            continue
        try:
            raw = file.read_bytes()
            if hashlib.sha256(raw).hexdigest() != item["content_hash"]:
                continue
            evidence = json.loads(raw)
        except (OSError, UnicodeError, ValueError, RecursionError):
            continue
        if not isinstance(evidence, dict) or evidence.get("security_id") != document["data"]["security_id"]:
            continue
        provider = evidence.get("provider_id")
        observed, cutoff = _date(evidence.get("observed_at")), _date(document.get("as_of"))
        if not isinstance(provider, str) or provider not in web_providers or not observed or not cutoff:
            continue
        if datetime.fromisoformat(observed.replace("Z", "+00:00")) > datetime.fromisoformat(cutoff.replace("Z", "+00:00")):
            continue
        for row in _rows(evidence.get("annual_observations")):
            if type(row.get("fiscal_year")) is not int:
                continue
            period = periods.get(row["fiscal_year"])
            reason = row.get("reason")
            if not period or row.get("issuer_period_end") != period["end_date"] or not isinstance(reason, str) or not reason:
                continue
            for metric in ("eps", "revenue"):
                if metric not in row or row[metric] is not None:
                    continue
                # The legacy website format has no enum. Only its explicit findings can classify a blank.
                if "both estimates are locked" in reason.lower():
                    state = "access_restricted"
                elif row.get("provider_year_label") is None and "no annual column" in reason.lower():
                    state = "not_returned"
                else:
                    state = "unknown"
                notes[(provider, period["id"], metric)] = state, reason
    return notes


def _forecast(root, directory, path, document, company, security_id):
    data = document["data"]
    identity = data.get("security_id")
    if not isinstance(identity, str) or (security_id and identity != security_id):
        return None
    if not security_id and directory.name not in identity.upper().split(":"):
        return None
    record = _base(root, directory, path, document, company, "forecast", "Published forecasts",
                   _date(document.get("as_of")), document.get("status"))
    coverage = data.get("coverage") or {}
    points = {p["id"]: p for p in _rows(data.get("points"))
              if isinstance(p.get("id"), str) and p.get("security_id") == identity}
    sources = {s["id"]: s.get("provider", s["id"]) for s in _rows(document.get("sources"))
               if isinstance(s.get("id"), str)}
    metrics_by_period = {r["period_id"]: r for r in _rows(coverage.get("annual_metric_coverage"))
                         if isinstance(r.get("period_id"), str)}
    periods = [p["id"] for p in _rows(data.get("periods"))
               if p.get("kind") in {"fiscal_year", "forecast_year"} and isinstance(p.get("id"), str)]
    for period in dict.fromkeys(periods + list(metrics_by_period)):
        row = {"year": period}
        for metric in ("eps", "revenue"):
            cell = metrics_by_period.get(period, {}).get(metric) or {}
            row[metric], row[f"{metric}_source"] = _observed_value(metric, period, cell, points, sources)
        record["periods"].append(row)
    request = _validated_envelope(path.with_name("input.json"), directory, "forecastService", None, "input_schema")
    requested = []
    if request.get("run_id") == document.get("run_id") and _date(request.get("as_of")) == _date(document.get("as_of")):
        requested = request.get("options", {}).get("provider_ids", [])
    audits = _rows(data.get("provider_audit"))
    # The current registry supplies readable labels only. Membership and financial decisions belong to the saved run.
    profile = _read(RESOURCE_ROOT / "config/providers.json", RESOURCE_ROOT)
    profiles = _rows(profile.get("providers"))
    names = {p["id"]: p["name"] for p in profiles
             if isinstance(p.get("id"), str) and isinstance(p.get("name"), str)}
    for audit in audits:
        for source in audit.get("source_ids", []):
            if source in sources:
                names[audit["provider_id"]] = sources[source]
                break
    values = {key: value for key, point in points.items() if (value := _amount(point, allow_rejected=True)) != MISSING}
    record["providerMatrix"] = provider_matrix([r["year"] for r in record["periods"]], audits, requested, names,
                                               points, values, metrics_by_period,
                                               _website_gaps(root, directory, path, document),
                                               manual_pages(profiles, directory.name, identity))
    count = sum(r["eps"] != MISSING and r["revenue"] != MISSING for r in record["periods"])
    total = len(record["periods"])
    if total:
        record["metrics"].append(_metric("Years with both estimates", f"{count} / {total}"))
    for key, label in [("accepted_reputable_provider_count", "Publishers with accepted data"),
                       ("verified_independent_group_count", "Verified independent groups")]:
        if coverage.get(key) is not None:
            record["metrics"].append(_metric(label, coverage[key]))
    record["summary"] = coverage.get("reason") or "Forecast collection finished without a coverage summary."
    for provider in _rows(data.get("provider_audit")):
        label = next((sources[s] for s in provider.get("source_ids", []) if s in sources),
                     provider.get("provider_id", "Provider"))
        record["details"].append(f"{label} — {provider.get('reason') or provider.get('attempt_status')}")
    record["files"] = _files(root, directory, [("Forecast data", path),
                              ("Source comparison", path.with_name("comparison.json"))])
    return record


def _reference(root, directory, base, value, extensions):
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        return None
    relative = Path(value)
    origin = root if relative.parts[:2] == ("StockValution", directory.name) else base
    original = origin / relative
    normalized = Path(os.path.abspath(original))
    if normalized.suffix.lower() not in extensions or not _local_file(normalized, directory):
        return None
    # Check the spelling before resolving '..' too: an intermediate symlink may change the destination.
    try:
        return normalized if original.resolve() == normalized else None
    except (OSError, RuntimeError):
        return None


def _released_details(root, directory, path, document, record):
    data = document["data"]
    files = []
    for attachment in _rows(data.get("reports")):
        asset = _reference(root, directory, path.parent, attachment.get("path"), {".html", ".pdf"})
        if not asset:
            continue
        expected = attachment.get("content_hash")
        if expected and hashlib.sha256(asset.read_bytes()).hexdigest() != expected:
            record["details"].append(f"The saved hash for {asset.name} differs from the file on disk.")
            continue
        files.append((f"Open {asset.suffix[1:].upper()} report", asset))

    stages = sorted(_rows(data.get("stage_results")), key=lambda s: s.get("service") != "valuationService")
    for stage in stages:
        service = stage.get("service")
        ref = stage.get("output") or {}
        if (service not in ("reportService", "valuationService") or stage.get("status") not in ("complete", "partial")
                or ref.get("service") != service):
            continue
        output = _reference(root, directory, path.parent, ref.get("path"), {".json"})
        if not output:
            continue
        stage_doc = _validated_output(output, directory, service, ref.get("content_hash"))
        if (stage_doc.get("schema_version") != ref.get("schema_version")
                or stage_doc.get("run_id") != document["run_id"]
                or _date(stage_doc.get("as_of")) != _date(document["as_of"])
                or stage_doc.get("status") not in ("complete", "partial")):
            continue
        payload = stage_doc["data"]
        if (payload.get("readiness_gate") or {}).get("status") != "passed":
            continue
        view = payload.get("report_view") if service == "reportService" else payload
        if not isinstance(view, dict):
            continue
        security = view.get("security") or {}
        if (security.get("ticker") != directory.name or security.get("id") != data.get("security_id")
                or (view.get("company") or {}).get("id") != data.get("company_id")):
            continue
        if service == "reportService":
            if view.get("run_id") != document["run_id"] or _date(view.get("as_of")) != _date(document["as_of"]):
                continue
            files.append(("Report data", output))
            # Read the report's own opening summary when no valuation-method figure has been found.
            if not record["metrics"]:
                claim = next((block["claim"]["text"] for section in _rows(view.get("sections"))
                              if section.get("placement") == "main" for block in _rows(section.get("blocks"))
                              if block.get("type") == "paragraph"), None)
                if claim:
                    record["summary"] = claim
                for scenario in ("bear", "base", "bull"):
                    values = [p for p in _rows(view.get("points")) if p.get("security_id") == security["id"]
                              and p.get("scenario") == scenario and p.get("metric") == "current_value_per_share"
                              and p.get("unit") == "currency_per_share" and p.get("status") == "available"]
                    if len(values) != 1:
                        continue
                    value = _amount(values[0])
                    if value != MISSING:
                        record["metrics"].append(_metric(f"{scenario.title()} model value / share", value))
                        if scenario == "base":
                            record["summary"] = f"The saved valuation gives a base-case value of {value} per share."
        elif payload.get("run_mode") == "research":
            files.append(("Valuation calculations", output))
            points = {p["id"]: p for p in _rows(payload.get("points"))
                      if p.get("security_id") == security["id"] and p.get("unit") == "currency_per_share"}
            for method in _rows(payload.get("methods")):
                if method.get("role") != "lead" or method.get("status") not in ("complete", "partial"):
                    continue
                for result in _rows(method.get("current_values")):
                    point = points.get(result.get("value_point_id"), {})
                    scenario = result.get("scenario")
                    if result.get("availability") != "available" or point.get("scenario") != scenario:
                        continue
                    value = _amount(point)
                    if value == MISSING:
                        continue
                    name = method["display_name"]
                    record["metrics"].append(_metric(f"{scenario.title()} {name} / share", value))
                    if scenario == "base":
                        record["summary"] = f"The saved {name} valuation gives a base-case value of {value} per share."
    return files


def _attempt(root, directory, path, document, company):
    data = document["data"]
    if data.get("requested_ticker") != directory.name or document.get("run_id") != path.parent.name:
        return None
    request_path = path.with_name("input.json")
    if request_path.exists():
        request = _read(request_path, directory)
        if (request.get("service") != "orchestrator" or request.get("run_id") != document["run_id"]
                or _date(request.get("as_of")) != _date(document.get("as_of"))
                or ((request.get("inputs") or {}).get("ticker") or "").upper() != directory.name):
            return None
    gate = data.get("readiness_gate") or {}
    status = document.get("status")
    # A successful collection or review by itself is not a completed valuation.
    released = status in ("complete", "partial") and gate.get("status") == "passed" and bool(data.get("reports"))
    kind = "valuation" if released else "readiness"
    record = _base(root, directory, path, document, company, kind,
                   "Valuation report" if released else "Valuation readiness",
                   _date(document.get("as_of")), status)
    files = [("Workflow result", path), ("Readiness review", path.with_name("readiness_review.output.json"))]
    if released:
        report_notes = [r["description"] for r in _rows(data.get("reports")) if r.get("description")]
        record["summary"] = report_notes[0] if report_notes else (
            f"{company} passed the saved data checks. The valuation report contains the assumptions and results.")
        if (data.get("coverage_summary") or {}).get("note"):
            record["details"].append(data["coverage_summary"]["note"])
        files += _released_details(root, directory, path, document, record)
    else:
        record["summary"] = gate.get("reason") or next(
            (issue["message"] for issue in _rows(document.get("issues")) if issue.get("message")),
            "The saved workflow has no released valuation report.")
    for key, label in [("annual_reports", "Annual reports"), ("quarterly_reports", "Quarterly results"),
                       ("annual_actuals", "Historical earnings years"), ("forecast_years", "Forecast years")]:
        rows = _rows(gate.get(key))
        if rows:
            if key in ("annual_actuals", "forecast_years"):
                count = sum(all((row.get(m) or {}).get("status") == "available" and
                                (row.get(m) or {}).get("compatible") is True for m in ("revenue", "eps"))
                            for row in rows)
            else:
                count = sum(row.get("status") == "available" for row in rows)
            record["metrics"].append(_metric(label, f"{count} / {len(rows)}"))
    record["details"].extend(s for s in gate.get("missing_requirements", []) if isinstance(s, str))
    record["files"] = _files(root, directory, files)
    return record


def _archive(root, directory, path, document):
    # Keep bookmarks and conversation IDs across presentation revisions of the same valuation.
    run_path = path.with_name(path.stem.rsplit("_r", 1)[0])
    record = _base(root, directory, run_path, document, document.get("issuer") or directory.name,
                   "valuation", "Archived valuation", _date(document.get("analysis_cutoff")), "archived")
    prices = {p.get("scenario"): _amount(p) for p in _rows(document.get("data_points"))
              if p.get("metric") == "current_value_per_share" and p.get("id", "").startswith("dcf_price_")}
    record["metrics"] = [_metric(f"{scenario.title()} DCF / share", prices[scenario])
                         for scenario in ("bear", "base", "bull") if prices.get(scenario, MISSING) != MISSING]
    if prices.get("base", MISSING) != MISSING:
        record["summary"] = f"The archived discounted cash flow model valued a share at {prices['base']} in its base case."
        if all(prices.get(s, MISSING) != MISSING for s in ("bear", "bull")):
            record["summary"] += f" The bear and bull cases ranged from {prices['bear']} to {prices['bull']}."
    else:
        record["summary"] = "This saved valuation uses the inputs available at its original analysis date."
    quality = (document.get("quality") or {}).get("explanation")
    if quality:
        record["details"].append(quality)
    record["details"].append("These figures belong to the dated model. Later source checks are separate history entries.")
    record["files"] = _files(root, directory, [
        ("Open HTML report", directory / "HTML" / f"{path.stem}.html"),
        ("Open PDF report", directory / "PDF" / f"{path.stem}.pdf"), ("Valuation data", path)])
    return record


def history(root: Path) -> list:
    """List one item per distinct saved run/stage. Raw API requests are not estimates."""
    root = Path(root).resolve()
    library = root / "StockValution"
    if library.is_symlink() or not library.is_dir():
        return []
    records = []
    for directory in library.iterdir():
        if not TICKER.fullmatch(directory.name) or directory.is_symlink() or not directory.is_dir():
            continue
        meta = _read(directory / "evidence/earnings/company_metadata.json", directory).get("data")
        meta = meta if isinstance(meta, dict) else {}
        security = meta.get("security")
        security = security if isinstance(security, dict) else {}
        if security.get("ticker") != directory.name:
            meta, security = {}, {}
        issuer = meta.get("company")
        company = issuer.get("legal_name") if isinstance(issuer, dict) else None
        company = company or directory.name
        outputs = list(directory.glob("runs/*/output.json"))
        outputs.extend(directory.glob("provider_data/*/*/output.json"))
        outputs.extend(directory.glob("runs/*/*/output.json"))
        for path in outputs:
            document = _validated_output(path, directory)
            if not isinstance(document.get("data"), dict) or not isinstance(document.get("run_id"), str):
                continue
            try:
                if document.get("service") == "orchestrator":
                    item = _attempt(root, directory, path, document, company)
                elif document.get("service") == "forecastService":
                    item = _forecast(root, directory, path, document, company, security.get("id"))
                else:
                    continue
            except (AttributeError, KeyError, TypeError, ValueError):
                # A malformed optional history entry must not hide other saved work.
                continue
            if item and item["date"] and item["status"] in ("complete", "partial", "failed"):
                records.append(item)
        # Archived report revisions can share a cutoff, run_id and valuation. Present the latest visible revision.
        revisions = {}
        for path in directory.glob("*_r[0-9]*.json"):
            if not re.fullmatch(r".+_r\d+", path.stem):
                continue
            document = _read(path, directory)
            if (document.get("ticker") != directory.name or not isinstance(document.get("data_points"), list)
                    or not isinstance(document.get("revision"), int) or not _date(document.get("analysis_cutoff"))):
                continue
            group = path.stem.rsplit("_r", 1)[0]
            if group not in revisions or document["revision"] > revisions[group][1]["revision"]:
                revisions[group] = path, document
        records.extend(_archive(root, directory, p, d) for p, d in revisions.values())
    return sorted(records, key=lambda r: (datetime.fromisoformat(r["date"].replace("Z", "+00:00")), r["id"]),
                  reverse=True)
