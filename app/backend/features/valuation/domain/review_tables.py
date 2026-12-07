"""Typed review controls over saved service data; never calculate financial values."""

import math
import re
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from ._contracts import read


SCHEMA = Path(__file__).parent / "schemas/review-values.schema.json"
IDENTITY = {"id", "company_id", "security_id", "ticker", "exchange", "security_type", "cik", "lei", "isin", "cusip", "sedol"}
PRIVATE = re.compile(r"credential|password|token|api.?key|auth|secret|profile_path|_path$|^path$", re.I)
TECHNICAL = {"source_ids", "point_ids", "input_ids", "raw_observation_ids", "input_artifacts", "artifacts", "sources", "raw_points", "raw_observations", "raw_observation_artifacts", "source_observations", "schema_version", "run_id", "as_of"}
VALUE_CONSTRAINTS = {"format", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "enum", "minLength", "maxLength", "pattern"}


def pointer(parts):
    return "/" + "/".join(str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def at_pointer(value, path):
    try:
        for part in path.lstrip("/").split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            value = value[int(part)] if isinstance(value, list) else value[part]
        return value
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def label(value):
    return str(value).replace("_", " ").strip().capitalize()


def _scalar(value):
    return value is None or isinstance(value, (str, int, float, bool))


def _equal(left, right):
    # JSON booleans do not become numeric values via Python's True == 1 behavior.
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return left == right


def _qualify_refs(value, filename):
    if isinstance(value, dict):
        return {key: filename + child if key == "$ref" and isinstance(child, str) and child.startswith("#")
                else _qualify_refs(child, filename) for key, child in value.items()}
    if isinstance(value, list):
        return [_qualify_refs(child, filename) for child in value]
    return value


@lru_cache(maxsize=64)
def _document(path, modified, size):
    return _qualify_refs(read(path), path.name)


def contract(path):
    info = path.stat()
    return _document(path, info.st_mtime_ns, info.st_size)


def _resolve(schema, folder):
    """Resolve only this service's checked-in contract references, without networking."""
    for _ in range(12):
        if "$ref" in schema:
            target, _, fragment = schema["$ref"].partition("#")
            if "://" in target or target.startswith("/") or ".." in Path(target).parts:
                return {}
            document = contract(folder / target) if target else {}
            schema = at_pointer(document, fragment) if fragment else document
            if not isinstance(schema, dict):
                return {}
        elif "anyOf" in schema or "oneOf" in schema:
            branches = schema.get("anyOf", schema.get("oneOf", []))
            selected = next((branch for branch in branches if branch.get("type") != "null"), {})
            nullable = any(branch.get("type") == "null" for branch in branches)
            schema = {**selected, "_nullable": nullable}
        else:
            return schema
    return {}


def _row(value, schema, path, location, title, folder, *, editable=True, source_ids=None, row_id=None, unit=None):
    spec = _resolve(schema, folder)
    dtype = spec.get("type")
    nullable = spec.get("_nullable", False) or isinstance(dtype, list) and "null" in dtype
    if isinstance(dtype, list):
        dtype = next((kind for kind in dtype if kind != "null"), None)
    if dtype not in {"number", "integer", "boolean", "string"}:
        dtype = "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "string"
    constraints = {key: spec[key] for key in VALUE_CONSTRAINTS if key in spec}
    constraints["nullable"] = nullable
    if dtype == "string":
        constraints.setdefault("maxLength", 4000)
    return {
        "id": row_id or location + ":" + pointer(path), "label": title,
        "path": pointer(path), "location": location, "type": dtype, "constraints": constraints,
        "original": value, "suggested": None, "hasSuggestion": False, "editable": editable,
        "sourceIds": list(source_ids or []), "unit": unit, "options": [],
    }


def _point_row(point, schema, path, location, folder):
    title = " · ".join(str(item) for item in [point.get("period_id"), point.get("scenario"), label(point.get("metric", "Value"))] if item)
    row = _row(point.get("value"), schema, path + ["value"], location, title, folder,
               row_id=location + ":/points/" + str(point.get("id", pointer(path))) + "/value",
               source_ids=point.get("source_ids"), unit=point.get("unit"))
    row.update({"pointId": point.get("id"), "origin": point.get("origin"), "basis": point.get("basis"),
                "currency": point.get("currency"), "scale": point.get("scale", 1), "rationale": point.get("rationale"),
                "inputIds": point.get("input_ids", []), "formulaId": point.get("formula_id"), "verification": point.get("verification")})
    if point.get("metric") == "revenue":
        row["constraints"]["minimum"] = 0
    return row


def _company_tables(data, folder):
    """Keep the identity review to the facts a person needs to approve."""
    tables = []
    fields = {
        "company": [("legal_name", "Company name"), ("country", "Country"), ("cik", "SEC company identifier"), ("website", "Website")],
        "security": [("ticker", "Ticker"), ("exchange", "Exchange"), ("security_type", "Share type"),
                     ("price_currency", "Share-price currency"), ("reporting_currency", "Reporting currency")],
    }
    for group, selected in fields.items():
        value = data.get(group) or {}
        rows = [_row(value.get(key), {"type": ["string", "null"]}, ["data", group, key], "output", title, folder,
                     editable=False, source_ids=value.get("source_ids")) for key, title in selected]
        tables.append({"id": "output_" + group, "title": "Company identity" if group == "company" else "Listing and currencies",
                       "description": "Identity comes from the saved evidence. Use feedback to request a correction.", "rows": rows})
    calendar = data.get("fiscal_calendar") or {}
    if calendar:
        rows = [_row(calendar.get("year_end_rule"), {"type": ["string", "null"]},
                     ["data", "fiscal_calendar", "year_end_rule"], "output", "Fiscal year-end rule", folder,
                     source_ids=calendar.get("source_ids"))]
        periods = [("last_completed_fiscal_year", None, calendar.get("last_completed_fiscal_year"))]
        periods += [("future_fiscal_years", index, period) for index, period in enumerate(calendar.get("future_fiscal_years", []))]
        for key, index, period in periods:
            if not period:
                continue
            path = ["data", "fiscal_calendar", key] + ([] if index is None else [index]) + ["end_date"]
            title = period.get("id", "Fiscal year") + (" completed year-end" if index is None else " forecast year-end")
            row = _row(period.get("end_date"), {"type": ["string", "null"], "format": "date"}, path,
                       "output", title, folder, source_ids=period.get("source_ids"))
            row["originalOrigin"] = "Reported fiscal year-end" if index is None else "Derived from the sourced fiscal rule"
            rows.append(row)
        tables.append({"id": "output_fiscal_calendar", "title": "Fiscal calendar", "description": "Check the latest completed fiscal year and each future fiscal year-end. These dates are not earnings announcement dates.", "rows": rows})
    profile = data.get("business_profile") or {}
    if profile:
        def sources(claims):
            return sorted({source for claim in claims for source in claim.get("source_ids", [])})
        rows = [_row(profile.get("description"), {"type": ["string", "null"]}, ["data", "business_profile", "description"],
                     "output", "Business description", folder, source_ids=sources(profile.get("claims", [])))]
        for index, segment in enumerate(profile.get("segments", [])):
            rows.append(_row(segment.get("description"), {"type": ["string", "null"]},
                             ["data", "business_profile", "segments", index, "description"], "output", segment.get("name", "Business segment"),
                             folder, source_ids=sources(segment.get("claims", []))))
        tables.append({"id": "output_business_profile", "title": "Business and segments", "description": "Review the sourced business description and the role of each segment.", "rows": rows})
    return tables


def tables_for_stage(root, stage):
    """Project checked-in contracts and saved envelopes into review rows, unchanged."""
    service = root / "services" / stage["service"]
    manifest = read(service / "service.json")
    folder = service / "schemas"
    input_schema = contract(service / manifest["input_schema"])
    output_schema = contract(service / manifest["output_schema"])
    tables = []

    def walk(value, schema, path, location, rows, sources=None):
        spec = _resolve(schema, folder)
        if _scalar(value):
            key = str(path[-1])
            if key in TECHNICAL or PRIVATE.search(key):
                return
            guarded = key in IDENTITY or key in {"release_status", "run_mode", "compatible", "verified", "complete", "status"} or "readiness_gate" in path or "coverage" in path
            date = key.endswith("date") or key.endswith("timestamp")
            row = _row(value, spec, path, location, label(key), folder,
                       editable=not guarded, source_ids=sources)
            if date and isinstance(value, str):
                row["constraints"]["format"] = "date-time" if "T" in value else "date"
            rows.append(row)
            return
        if isinstance(value, list):
            item_schema = spec.get("items", {})
            for index, child in enumerate(value):
                if isinstance(child, dict) and "metric" in child and "value" in child:
                    point_schema = _resolve(item_schema, folder).get("properties", {}).get("value", {"type": ["number", "null"]})
                    rows.append(_point_row(child, point_schema, path + [index], location, folder))
                elif isinstance(child, dict):
                    walk(child, item_schema, path + [index], location, rows, sources)
                elif _scalar(child):
                    # Lists of labels/notes remain readable in the raw JSON or free-text summaries.
                    continue
            return
        if isinstance(value, dict):
            sources = value.get("source_ids", sources)
            if "metric" in value and "value" in value:
                point_schema = spec.get("properties", {}).get("value", {"type": ["number", "null"]})
                rows.append(_point_row(value, point_schema, path, location, folder))
                return
            props = spec.get("properties", {})
            for key, child in value.items():
                if key in TECHNICAL or PRIVATE.search(key):
                    continue
                if key in {"company", "security"}:
                    # Issuer and listing identity is reviewed, never replaced by a table entry.
                    before = len(rows)
                    walk(child, props.get(key, {}), path + [key], location, rows, sources)
                    for row in rows[before:]:
                        row["editable"] = False
                else:
                    walk(child, props.get(key, {}), path + [key], location, rows, sources)

    saved_input = (stage.get("input") or {}).get("data", {})
    # Offer only real, non-sensitive scalar service input controls. Bound evidence references stay in raw JSON.
    controls = []
    for container in ("inputs", "options"):
        container_schema = input_schema.get("properties", {}).get(container, {})
        for key, spec in container_schema.get("properties", {}).items():
            if key in TECHNICAL or key in IDENTITY or PRIVATE.search(key) or key in {"exchange_hint", "issuer_hint"}:
                continue
            resolved = _resolve(spec, folder)
            dtype = resolved.get("type")
            if dtype in {"number", "integer", "boolean", "string"} or isinstance(dtype, list) and set(dtype) <= {"number", "integer", "boolean", "string", "null"} or "enum" in resolved and all(_scalar(value) for value in resolved["enum"]):
                value = saved_input.get(container, {}).get(key)
                origin = "Saved service input"
                if key not in saved_input.get(container, {}):
                    defaults = read(service / manifest["config"]).get("defaults", {})
                    value = defaults.get(key)
                    origin = "Service default" if key in defaults else "Not supplied"
                control = _row(value, spec, [container, key], "input", label(key), folder)
                if key == "mode":
                    control["editable"] = False
                control["originalOrigin"] = origin
                controls.append(control)
    if controls:
        tables.append({"id": "input_controls", "title": "Inputs for the next run", "description": "Changes are typed proposals for the agent's next validated service input.", "rows": controls})

    output = (stage.get("output") or {}).get("data", {})
    data = output.get("data", {})
    if stage["id"] == "company_metadata" and data:
        return tables + _company_tables(data, folder)
    schema = output_schema.get("properties", {}).get("data", {})
    props = _resolve(schema, folder).get("properties", {})
    for key, value in data.items():
        if key in TECHNICAL or PRIVATE.search(key) or key in {"reports", "raw_points", "input_artifacts"}:
            continue
        if stage["id"] == "forecasts" and key in {"points", "periods", "coverage", "provider_audit", "missing_fields", "provider_checks"}:
            continue
        rows = []
        walk(value, props.get(key, {}), ["data", key], "output", rows)
        if key in {"company", "security", "identity_resolution"}:
            for row in rows:
                row["editable"] = False
        if rows:
            collapsed = key in {"account_assessment", "missing_fields", "coverage", "readiness_gate", "transformations", "comparability_groups", "forecast_coverage", "limitations"}
            if stage["id"] in {"data_readiness", "numeric_review", "render_review"}:
                collapsed = key not in {"checks", "readiness_gate", "release_status", "follow_up"}
            tables.append({"id": "output_" + key, "title": label(key), "description": "Saved values and their sources remain unchanged. Edited results are proposals for agent review.", "rows": rows, "collapsed": collapsed})
    return tables


def _forecast_rows(stage):
    rows = {}
    for period in (stage.get("forecast") or {}).get("periods", []):
        for metric in ("eps", "revenue"):
            key = "forecast:" + period["id"] + ":" + metric
            rows[key] = {"id": key, "label": period["id"] + " " + metric.upper(), "type": "number",
                         "constraints": {"nullable": False, **({"minimum": 0} if metric == "revenue" else {})},
                         "editable": True, "location": "forecast", "original": None, "hasSuggestion": False}
    return rows


def validate_review_values(stage, customization, selections=None):
    proposals = customization.get("review_values", {})
    schema = read(SCHEMA)
    problems = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(proposals))
    if problems:
        raise ValueError("Visual review inputs are invalid. " + problems[0].message)
    rows = {row["id"]: row for table in stage.get("reviewTables", []) for row in table["rows"]}
    rows.update(_forecast_rows(stage))
    for row_id, proposal in proposals.items():
        row = rows.get(row_id)
        if not row or not row.get("editable"):
            raise ValueError("This review input is unknown or read-only: " + row_id)
        value = proposal["value"]
        if row["location"] == "forecast":
            _, period, metric = row_id.split(":")
            chosen = stage.get("review", {}).get("selections", {}) if selections is None else selections
            if chosen.get(period, {}).get(metric):
                raise ValueError("Choose either a published source or a user proposal for " + row["label"] + ", not both.")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                finite = math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite:
                raise ValueError(row["label"] + " requires a finite value.")
        constraints = row.get("constraints", {})
        value_schema = {"type": [row["type"], "null"] if constraints.get("nullable") else row["type"],
                        **{key: constraints[key] for key in VALUE_CONSTRAINTS if key in constraints}}
        errors = list(Draft202012Validator(value_schema, format_checker=FormatChecker()).iter_errors(value))
        if errors:
            raise ValueError(row["label"] + ": " + errors[0].message)
        mode = proposal["mode"]
        if mode == "original" and not _equal(value, row["original"]):
            raise ValueError("The original choice must match the unchanged saved value.")
        if mode == "suggested":
            options = (stage.get("forecast") or {}).get("suggestions", []) if row["location"] == "forecast" else row.get("options", [])
            selected = next((option for option in options if option.get("id") == proposal.get("option_id")), None)
            if row["location"] == "forecast":
                _, period, metric = row_id.split(":")
                if not selected or selected.get("period") != period or selected.get("metric") != metric or not _equal(value, selected.get("numericValue")):
                    raise ValueError("A suggested forecast must match its saved point, period, metric and value.")
            elif not row.get("hasSuggestion") or not _equal(value, row.get("suggested")):
                raise ValueError("No matching agent suggestion is available for this review input.")
        elif "option_id" in proposal:
            raise ValueError("An option reference applies only to a suggested choice.")


def review_value_issues(stage):
    """A proposal is resolved only by a matching saved service result, never by approval itself."""
    proposals = stage["review"]["customization"].get("review_values", {})
    try:
        validate_review_values(stage, stage["review"]["customization"])
    except ValueError as error:
        return [str(error)]
    rows = {row["id"]: row for table in stage.get("reviewTables", []) for row in table["rows"]}
    issues = []
    for row_id, proposal in proposals.items():
        if row_id.startswith("forecast:"):
            issues.append(row_id.replace(":", " ") + " is a user proposal. Choose a compatible published source to meet the forecast requirement.")
            continue
        row = rows.get(row_id)
        if row and not _equal(proposal["value"], row["original"]):
            issues.append(row["label"] + " has an unapplied review proposal. Rerun this stage and review the saved result.")
    return issues
