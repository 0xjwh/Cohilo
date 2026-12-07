#!/usr/bin/env python3
"""Offline contract/fixture checks only. This does not execute business services.

--sync-shared vendors byte-identical common contracts into each service folder.
References are resolved from registered local files; network retrieval is disabled.
"""
import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin

try:
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource
except ImportError as exc:
    raise SystemExit("Install requirements-contracts.txt in the selected Python environment before validation.") from exc

ROOT = Path(__file__).resolve().parents[1]
COMMON = ROOT / "shared/contracts/v1/common.schema.json"
SERVICE_BASE = "https://schemas.evaluationtool.local/services/"
CHECKS = []


def read(path):
    return json.loads(path.read_text(), parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Non-finite JSON value: " + value)))


def record(name, passed, details=None):
    CHECKS.append({"name": name, "passed": bool(passed), "details": details or []})


def local_path(base, relative):
    path = (base / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(base.resolve()):
        raise ValueError("Manifest file path leaves its service folder: " + relative)
    return path


def no_network(uri):
    raise ValueError("External schema retrieval is disabled: " + uri)


def pointer_get(value, pointer):
    if not pointer:
        return value
    if not pointer.startswith("/"):
        raise ValueError("Unsupported non-JSON-Pointer fragment: " + pointer)
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def apply_patch(instance, patches):
    value = copy.deepcopy(instance)
    for patch in patches:
        op, pointer = patch["op"], patch["path"]
        if op not in ("add", "replace", "remove") or not pointer.startswith("/"):
            raise ValueError("Fixture patch must use add/replace/remove with a JSON Pointer")
        parent_pointer, _, key = pointer.rpartition("/")
        parent = pointer_get(value, parent_pointer)
        key = key.replace("~1", "/").replace("~0", "~")
        if isinstance(parent, list):
            if op == "add": parent.insert(len(parent) if key == "-" else int(key), copy.deepcopy(patch["value"]))
            elif op == "replace": parent[int(key)] = copy.deepcopy(patch["value"])
            else: parent.pop(int(key))
        else:
            if op in ("replace", "remove") and key not in parent:
                raise KeyError("Fixture patch target does not exist: " + pointer)
            if op == "remove": del parent[key]
            else: parent[key] = copy.deepcopy(patch["value"])
    return value


def error_messages(instance, schema, registry):
    validator = Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())
    errors = ["/" + "/".join(map(str, error.absolute_path)) + ": " + error.message
              for error in validator.iter_errors(instance)]
    if not errors and isinstance(instance, dict) and instance.get("service") == "forecastService":
        errors.extend(forecast_diagnostic_errors(instance))
    return errors + readiness_record_errors(instance)


def forecast_diagnostic_errors(document):
    """A declared provider breakdown must account for every requested annual EPS and revenue cell."""
    data = document.get("data", {})
    audits = data.get("provider_audit", [])
    if not any("metric_diagnostics" in audit for audit in audits):
        return []
    errors = []
    if len({audit["provider_id"] for audit in audits}) != len(audits):
        errors.append("/data/provider_audit: a provider appears more than once in the breakdown")
    periods = {row["id"] for row in data.get("periods", []) if row["kind"] in {"fiscal_year", "forecast_year"}}
    periods.update(row["period_id"] for row in data.get("coverage", {}).get("annual_metric_coverage", []))
    required = {(period, metric) for period in periods for metric in ("eps", "revenue")}
    sources = {source["id"] for source in document["sources"]}
    owners = {}
    for audit in audits:
        for source in sources.intersection(audit["source_ids"]):
            owners.setdefault(source, set()).add(audit["provider_id"])
    published = [point for point in data["points"]
                 if point["origin"] == "published_estimate" and point["value"] is not None
                 and point["status"] in ("available", "rejected") and data["security_id"]
                 and point.get("security_id") == data["security_id"]]
    for index, provider in enumerate(audits):
        audit_path = f"/data/provider_audit/{index}/metric_diagnostics"
        provider_id = provider["provider_id"]
        observed = set()
        for point in published:
            linked = sources.intersection(provider["source_ids"], point["source_ids"])
            if linked and (point["id"] in provider["accepted_point_ids"]
                           or any(owners[source] == {provider_id} for source in linked)):
                observed.add((point["period_id"], point["metric"]))
        seen = set()
        for offset, item in enumerate(provider.get("metric_diagnostics", [])):
            key = (item["period_id"], item["metric"])
            path = f"{audit_path}/{offset}"
            if key[0] not in periods:
                errors.append(path + ": unknown fiscal period")
            if key in seen:
                errors.append(path + ": duplicate fiscal period and metric for this provider")
            if key in observed:
                errors.append(path + ": this provider also supplied a published value for this cell")
            seen.add(key)
        for period, metric in sorted(required - observed - seen):
            errors.append(f"{audit_path}: missing figure or diagnostic for {provider_id} {period} {metric}")
    return errors


def readiness_record_errors(instance):
    """Check saved gate declarations only; never fetch evidence or run a service."""
    if not isinstance(instance, dict) or not isinstance(instance.get("data"), dict):
        return []
    data, errors = instance["data"], []
    gate = data.get("readiness_gate")
    if not isinstance(gate, dict):
        return errors
    for name in ("annual_reports", "quarterly_reports", "annual_actuals", "forecast_years"):
        records = gate.get(name, [])
        periods = [row.get("period_id") for row in records if isinstance(row, dict)]
        if len(periods) != len(set(periods)):
            errors.append("/data/readiness_gate/" + name + ": duplicate fiscal periods cannot fill coverage")
    if gate.get("status") == "passed":
        from datetime import datetime
        def moment(value):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        for name in ("annual_actuals", "forecast_years"):
            for metric in ("revenue", "eps"):
                def canonical_basis(value):
                    aliases = {"GAAP": "GAAP", "US GAAP": "GAAP", "GAAP diluted": "GAAP diluted", "US GAAP diluted": "GAAP diluted"}
                    return aliases.get(value, value)
                bases = {canonical_basis(row.get(metric, {}).get("basis")) for row in gate.get(name, [])}
                if len(bases) > 1:
                    errors.append("/data/readiness_gate/" + name + ": mixed " + metric + " bases cannot pass readiness")
            for row in gate.get(name, []):
                for metric in ("revenue", "eps"):
                    cell = row.get(metric, {})
                    try:
                        timing_field = cell.get("timing_basis")
                        if moment(cell[timing_field]) > moment(instance["as_of"]):
                            errors.append("/data/readiness_gate/" + name + ": supporting availability timestamp is after as_of")
                        if cell.get("published_at") and moment(cell["published_at"]) > moment(instance["as_of"]):
                            errors.append("/data/readiness_gate/" + name + ": known publication is after as_of")
                    except (AttributeError, KeyError, TypeError, ValueError):
                        pass  # Shape/date-format errors are reported by JSON Schema.
    if instance.get("service") == "orchestrator" and gate.get("status") == "failed":
        blocked = {"normalized_data", "assumptions", "valuation", "numeric_review", "report", "render_review"}
        for stage in data.get("stage_results", []):
            if stage.get("stage_id") in blocked and (stage.get("status") != "skipped" or stage.get("output") is not None):
                errors.append("/data/stage_results: downstream stages must be skipped after readiness failure")
    return errors


def schema_refs(value):
    if isinstance(value, dict):
        if "$ref" in value:
            yield value["$ref"]
        for child in value.values():
            yield from schema_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from schema_refs(child)


def artifact_references(value, pointer=""):
    if isinstance(value, dict):
        if {"path", "service", "schema_version", "content_hash"}.issubset(value):
            yield pointer, value
        for key, child in value.items():
            yield from artifact_references(child, pointer + "/" + str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from artifact_references(child, pointer + "/" + str(index))


def local_registry(folder, sid):
    schemas = {path: read(path) for path in (folder / "schemas").rglob("*.schema.json")}
    aliases = schema_aliases(folder, sid, schemas)
    return Registry(retrieve=no_network).with_resources(
        (uri, Resource.from_contents(schema)) for uri, schema in aliases.items())


def schema_aliases(folder, sid, schemas):
    """Keep current and preserved legacy producer contracts in distinct namespaces."""
    version = read(folder / "service.json")["version"]
    prefix = SERVICE_BASE + sid + "/" + (version + "/" if version != "1.0.0" else "")
    aliases = {schema["$id"]: schema for schema in schemas.values()}
    for path, schema in schemas.items():
        relative = path.relative_to(folder / "schemas").as_posix()
        aliases[prefix + "schemas/" + relative] = schema
        if path.parent == folder / "schemas":
            aliases[prefix + path.name] = schema
        elif relative.startswith("legacy/v1.0.0/"):
            aliases[SERVICE_BASE + sid + "/" + path.name] = schema
    return aliases


def artifact_fixture_errors(example, example_path, folder):
    """Check saved example handoffs, not provider data or business semantics."""
    errors, security_ids = [], set()
    for pointer, reference in artifact_references(example.get("inputs", {})):
        target = (example_path.parent / reference["path"]).resolve()
        if not target.is_relative_to(folder.resolve()):
            errors.append(pointer + ": example artifact leaves its standalone service folder")
            continue
        if not target.is_file():
            errors.append(pointer + ": example artifact missing: " + reference["path"])
            continue
        try:
            raw = target.read_bytes()
            if reference["content_hash"] and hashlib.sha256(raw).hexdigest().lower() != reference["content_hash"].lower():
                errors.append(pointer + ": artifact content hash mismatch")
            artifact = read(target)
            if artifact.get("service") != reference["service"] or artifact.get("schema_version") != reference["schema_version"]:
                errors.append(pointer + ": artifact service/version differs from its reference")
            previous = "previous" in pointer
            if not previous and artifact.get("as_of") != example.get("as_of"):
                errors.append(pointer + ": upstream example cutoff mismatch")
            upstream_folder = ROOT / ("orchestrator" if reference["service"] == "orchestrator" else "services/" + reference["service"])
            if (upstream_folder / "service.json").is_file():
                upstream = read(upstream_folder / "service.json")
                producer_schema = local_path(upstream_folder, upstream["output_schema"])
                if artifact.get("schema_version") != upstream["version"]:
                    producer_schema = upstream_folder / "schemas/legacy" / ("v" + artifact["schema_version"]) / "output.schema.json"
                    if not producer_schema.is_file():
                        raise ValueError("No preserved producer contract for artifact version")
                failures = error_messages(artifact, read(producer_schema),
                                          local_registry(upstream_folder, reference["service"]))
                errors.extend(pointer + ": upstream fixture " + failure for failure in failures[:3])
            elif reference["service"] == "user" and (folder / "schemas/user_assumptions.schema.json").is_file():
                errors.extend(pointer + ": user fixture " + failure for failure in error_messages(
                    artifact, read(folder / "schemas/user_assumptions.schema.json"), local_registry(folder, folder.name))[:3])
            else:
                errors.append(pointer + ": no local contract for referenced service " + reference["service"])
            data = artifact.get("data", {})
            security = data.get("security")
            security_id = security.get("id") if isinstance(security, dict) else data.get("security_id")
            if security_id and not previous: security_ids.add(security_id)
        except Exception as exc: errors.append(pointer + ": " + str(exc))
    if len(security_ids) > 1: errors.append("Upstream example fixtures refer to different securities")
    return errors


def manifest_errors(value, folder):
    required = {"id", "version", "description", "instructions", "input_schema", "output_schema", "config", "dependencies", "implementation_status"}
    allowed = required | {"workflow", "tests", "examples"}
    errors = []
    if not isinstance(value, dict): return ["Manifest must be an object"]
    if required - set(value): errors.append("Missing manifest fields: " + ", ".join(sorted(required-set(value))))
    if set(value) - allowed: errors.append("Unknown manifest fields: " + ", ".join(sorted(set(value)-allowed)))
    if value.get("id") != folder.name: errors.append("Manifest ID must match folder name")
    if value.get("version") not in ("1.0.0", "1.1.0"): errors.append("Unsupported agent contract version")
    if value.get("implementation_status") != "agent_contract_only": errors.append("Manifest must identify this as agent_contract_only")
    if not isinstance(value.get("dependencies"), list) or any(not isinstance(x,str) for x in value.get("dependencies", [])):
        errors.append("Manifest dependencies must be service IDs")
    for key in ("description", "instructions", "input_schema", "output_schema", "config"):
        if not isinstance(value.get(key), str) or not value.get(key): errors.append("Manifest string required: " + key)
    return errors


def validate_service(folder, manifest, common_bytes, sync):
    sid = manifest["id"]
    if sync:
        target = folder / "schemas/common.schema.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(common_bytes)
    shared_copy = folder / "schemas/common.schema.json"
    record(sid + ": shared bundle identity", shared_copy.is_file() and shared_copy.read_bytes() == common_bytes)
    required = ("instructions", "input_schema", "output_schema", "config")
    paths = {}
    for field in required:
        try:
            path = local_path(folder, manifest[field]); paths[field] = path
            record(sid + ": manifest file " + field, path.is_file(), [str(path)])
        except (KeyError, ValueError) as exc:
            record(sid + ": manifest file " + field, False, [str(exc)])
    if any(field not in paths or not paths[field].is_file() for field in required): return
    schemas, aliases = {}, {}
    for path in sorted((folder / "schemas").rglob("*.schema.json")):
        try:
            schema = read(path)
            Draft202012Validator.check_schema(schema)
            if "$id" not in schema: raise ValueError("Schema needs a stable $id")
            schemas[path] = schema
            record(sid + ": schema " + path.name, True)
        except Exception as exc:
            record(sid + ": schema " + path.name, False, [str(exc)])
    for name in ("input_schema", "output_schema"):
        schema = schemas.get(paths[name])
        if schema:
            version_path = manifest["version"] + "/" if manifest["version"] != "1.0.0" else ""
            expected = SERVICE_BASE + sid + "/" + version_path + name.replace("_schema", "") + ".schema.json"
            record(sid + ": stable " + name + " ID", schema["$id"] == expected)
    aliases = schema_aliases(folder, sid, schemas)
    unresolved = []
    for path, schema in schemas.items():
        for ref in schema_refs(schema):
            base, fragment = urldefrag(urljoin(schema["$id"], ref))
            try:
                target = aliases[base]
                if fragment: pointer_get(target, unquote(fragment))
            except (KeyError, ValueError, IndexError, TypeError) as exc:
                unresolved.append(str(path.relative_to(folder)) + ": " + ref + " / " + str(exc))
    record(sid + ": local-only schema references", not unresolved, unresolved)
    registry = Registry(retrieve=no_network).with_resources((uri, Resource.from_contents(schema)) for uri,schema in aliases.items())
    for path in sorted(folder.rglob("*.json")):
        try: read(path); record(sid + ": JSON " + str(path.relative_to(folder)), True)
        except Exception as exc: record(sid + ": JSON " + str(path.relative_to(folder)), False, [str(exc)])
    examples = {}
    for direction in ("input", "output"):
        relative = manifest.get("examples", {}).get(direction, "examples/" + direction + ".json")
        try:
            example_path = local_path(folder, relative)
            example = read(example_path); examples[direction] = example
            errors = error_messages(example, schemas[paths[direction + "_schema"]], registry)
            record(sid + ": example " + direction, not errors, errors[:5])
            if direction == "input":
                fixture_errors = artifact_fixture_errors(example, example_path, folder)
                record(sid + ": standalone upstream example artifacts", not fixture_errors, fixture_errors)
            changed = dict(example, __unknown_contract_field__=True)
            record(sid + ": strict " + direction + " fields", bool(error_messages(changed, schemas[paths[direction + "_schema"]], registry)))
            changed = dict(example, service="unexpectedService")
            record(sid + ": fixed " + direction + " service", bool(error_messages(changed, schemas[paths[direction + "_schema"]], registry)))
            changed = dict(example, schema_version="999.0.0")
            record(sid + ": fixed " + direction + " version", bool(error_messages(changed, schemas[paths[direction + "_schema"]], registry)))
        except Exception as exc: record(sid + ": example " + direction, False, [str(exc)])
    if set(examples) == {"input", "output"}:
        record(sid + ": example run identity", all(examples["input"].get(k) == examples["output"].get(k) for k in ("run_id","as_of")))
    try:
        case_path = local_path(folder, manifest.get("tests", "tests/cases.json"))
        test_data = read(case_path)
        if test_data.get("service") != sid or test_data.get("schema_version") != manifest["version"]: raise ValueError("Test file must identify its service and current contract version")
        cases = test_data["cases"]
        record(sid + ": positive and negative cases supplied", any(c["kind"]=="positive" for c in cases) and any(c["kind"]=="negative" for c in cases))
        for case in cases:
            label = sid + ": case " + case["id"]
            try:
                if case["kind"] not in ("positive","negative") or case["schema"] not in ("input","output"): raise ValueError("Unknown case kind or schema")
                fixture = (case_path.parent / case["fixture"]).resolve()
                if not fixture.is_relative_to(folder.resolve()): raise ValueError("Fixture leaves its standalone service folder")
                instance = apply_patch(read(fixture), case.get("patch", []))
                errors = error_messages(instance, schemas[paths[case["schema"] + "_schema"]], registry)
                passed = not errors if case["kind"]=="positive" else bool(errors)
                if case.get("expected_error_contains"):
                    passed = passed and all(fragment in "\n".join(errors) for fragment in case["expected_error_contains"])
                record(label, passed, errors[:3] if not passed or case["kind"]=="negative" else [])
            except Exception as exc: record(label, False, [str(exc)])
    except Exception as exc: record(sid + ": fixture cases", False, [str(exc)])


def validate_workflow(manifests):
    orchestrator = manifests.get("orchestrator")
    if not orchestrator: return
    folder, manifest = orchestrator
    try:
        workflow = read(local_path(folder, manifest["workflow"]))
        stages = workflow["stages"]
        names = [s["id"] for s in stages]
        record("orchestrator: unique workflow stages", len(names)==len(set(names)))
        seen = set(); problems = []
        for stage in stages:
            if stage["service"] not in manifests: problems.append("Unknown service: " + stage["service"])
            declared = stage.get("depends_on", [])
            if any(dep not in seen for dep in declared): problems.append("Missing or forward dependency: " + stage["id"])
            for binding in stage.get("input_bindings", {}).values():
                refs = binding if isinstance(binding, list) else [binding]
                for ref in refs:
                    if isinstance(ref, dict) and "from_stage" in ref and ref["from_stage"] not in declared:
                        problems.append("Binding reads an undeclared upstream stage: " + stage["id"] + " -> " + ref["from_stage"])
            for binding in stage.get("options_bindings", {}).values():
                for key in ("from_stage", "default_from_stage"):
                    if key in binding and binding[key] not in declared:
                        problems.append("Option binding reads an undeclared upstream stage: " + stage["id"] + " -> " + binding[key])
            seen.add(stage["id"])
        record("orchestrator: workflow references and dependency order", not problems, problems)
        config = read(local_path(folder, manifest["config"]))
        request = read(folder / "examples/input.json")
        configured = copy.deepcopy(request)
        configured["options"] = {"earnings_history_years": 5, "include_newer_quarters": True,
                                 "forecast_years": 5, "allow_model_forecasts": False,
                                 "output_formats": ["html"], "reuse_cached_summaries": False}
        stage_map = {stage["id"]: stage for stage in stages}

        def stage_value(stage_id, selector):
            fixture_path = local_path(folder, workflow["validation_fixtures"][stage_id])
            source = read(fixture_path)
            return pointer_get(source, selector)

        def bind(value, sample):
            if isinstance(value, list): return [bind(item, sample) for item in value]
            if not isinstance(value, dict): return copy.deepcopy(value)
            if "from_stage" in value:
                upstream = stage_map[value["from_stage"]]
                if "select" in value: return stage_value(value["from_stage"], value["select"])
                return {"path": "fixtures/" + value["from_stage"] + "-output.json",
                        "service": upstream["service"], "schema_version": manifests[upstream["service"]][1]["version"], "content_hash": None}
            if "from_request" in value:
                try: result = pointer_get(sample, value["from_request"])
                except (KeyError, IndexError):
                    if "default_from_config" in value: return pointer_get(config, value["default_from_config"])
                    if "default_from_stage" in value: return stage_value(value["default_from_stage"], value["select"])
                    if "default_from_discovery" in value: return None  # No discovery side effects in offline fixture checks.
                    if value.get("omit_if_missing"): return None
                    raise
                return result
            if "from_service_config" in value:
                source = value["from_service_config"]
                source_folder, source_manifest = manifests[source["service"]]
                return pointer_get(read(local_path(source_folder, source_manifest["config"])), source["pointer"])
            raise ValueError("Unknown workflow binding: " + repr(value))

        for sample_name, sample in (("defaults", request), ("request overrides", configured)):
            for stage in stages:
                label = "orchestrator: " + stage["id"] + " input bindings / " + sample_name
                try:
                    target_folder, target_manifest = manifests[stage["service"]]
                    envelope = {key: sample[key] for key in ("schema_version", "run_id", "as_of")}
                    envelope["schema_version"] = target_manifest["version"]
                    envelope.update(service=stage["service"], inputs=copy.deepcopy(stage.get("input_values", {})),
                                    options=copy.deepcopy(stage.get("options_values", {})))
                    for field, binding in stage.get("input_bindings", {}).items():
                        result = bind(binding, sample)
                        if result is None and isinstance(binding, dict) and binding.get("omit_if_missing"): continue
                        envelope["inputs"][field] = result
                    for field, binding in stage.get("options_bindings", {}).items():
                        result = bind(binding, sample)
                        if result is None and isinstance(binding, dict) and binding.get("omit_if_missing"): continue
                        envelope["options"][field] = result
                    registry = local_registry(target_folder, stage["service"])
                    errors = error_messages(envelope, read(local_path(target_folder, target_manifest["input_schema"])), registry)
                    record(label, not errors, errors[:5])
                except Exception as exc: record(label, False, [str(exc)])
    except Exception as exc: record("orchestrator: workflow", False, [str(exc)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync-shared", action="store_true", help="Generate identical schemas/common.schema.json bundles")
    parser.add_argument("--service", action="append", help="Validate one service ID; repeat to select several")
    parser.add_argument("--report", type=Path, help="Optional JSON validation report path; stdout remains the default")
    args = parser.parse_args()
    common_bytes = COMMON.read_bytes()
    common = read(COMMON); Draft202012Validator.check_schema(common)
    profile_path = ROOT / "config/providers.json"
    if profile_path.is_file():
        profile_schema = read(ROOT / "config/providers.schema.json")
        Draft202012Validator.check_schema(profile_schema)
        profile = read(profile_path)
        validator = Draft202012Validator(profile_schema, format_checker=FormatChecker())
        errors = ["/" + "/".join(map(str, error.absolute_path)) + ": " + error.validator + " constraint failed"
                  for error in validator.iter_errors(profile)]
        record("secret-free provider profile schema", not errors, errors)
        changed = copy.deepcopy(profile)
        changed["providers"][0]["api_key"] = "fixture-placeholder-not-a-real-key"
        record("provider profile rejects secret-value fields", bool(list(validator.iter_errors(changed))))
    browser_path = ROOT / "config/browser_access.json"
    record("Chrome inspection policy supplied", browser_path.is_file())
    if browser_path.is_file():
        browser_schema = read(ROOT / "config/browser_access.schema.json")
        Draft202012Validator.check_schema(browser_schema)
        browser_policy = read(browser_path)
        browser_validator = Draft202012Validator(browser_schema, format_checker=FormatChecker())
        errors = ["/" + "/".join(map(str, error.absolute_path)) + ": " + error.message
                  for error in browser_validator.iter_errors(browser_policy)]
        record("Chrome inspection policy schema", not errors, errors)
        changes = {
            "all-site access": ("allow_all_sites", True),
            "another browser": ("browser_family", "edge"),
            "default allowance": ("default_action", "allow"),
            "an unrelated tab": ("unrelated_tabs", "inspect"),
        }
        for label, (field, value) in changes.items():
            changed = copy.deepcopy(browser_policy)
            changed[field] = value
            record("Chrome inspection policy rejects " + label, bool(list(browser_validator.iter_errors(changed))))
        changed = copy.deepcopy(browser_policy)
        changed["allowed_websites"][0]["origin"] = "https://unapproved.example"
        record("Chrome inspection policy rejects an unapproved site", bool(list(browser_validator.iter_errors(changed))))
        if profile_path.is_file():
            listed = {site["provider_id"]: site["forecast_url_template"] for site in browser_policy["allowed_websites"]}
            websites = {provider["id"]: provider["forecast_url"] for provider in profile["providers"]
                        if provider["enabled"] and provider["access_method"] in {"public_website", "manual_website"}}
            record("selected forecast websites match the Chrome inspection list",
                   all(listed.get(provider) == url for provider, url in websites.items()))
    paths = sorted((ROOT / "services").glob("*/service.json"))
    if (ROOT / "orchestrator/service.json").is_file(): paths.insert(0, ROOT / "orchestrator/service.json")
    manifests = {}
    for path in paths:
        try:
            manifest = read(path); errors = manifest_errors(manifest, path.parent)
            record("manifest: " + str(path.parent.relative_to(ROOT)), not errors, errors)
            if not errors: manifests[manifest["id"]] = (path.parent,manifest)
        except Exception as exc: record("manifest: " + str(path), False, [str(exc)])
    record("service manifests supplied", bool(manifests))
    for sid,(folder,manifest) in manifests.items():
        unknown = [dep for dep in manifest["dependencies"] if dep not in manifests]
        record(sid + ": dependency manifest references", not unknown, unknown)
        if args.service and sid not in args.service: continue
        try: validate_service(folder,manifest,common_bytes,args.sync_shared)
        except Exception as exc: record(sid + ": contract validation", False, [str(exc)])
    if args.service:
        record("requested service IDs resolve", all(sid in manifests for sid in args.service))
    validate_workflow(manifests)
    report={"status":"passed" if all(c["passed"] for c in CHECKS) else "failed","checks_run":len(CHECKS),"checks_passed":sum(c["passed"] for c in CHECKS),"services":sorted(manifests),"shared_contract_sha256":hashlib.sha256(common_bytes).hexdigest(),"limitations":["Offline schema and fixture validation only; no provider calls, financial calculations or business-service execution.","The service folders contain agent instructions and contracts, not implemented application services."],"checks":CHECKS}
    if args.report:
        args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="checks"},indent=2))
    for check in CHECKS:
        if not check["passed"]:print("FAIL:",check["name"],json.dumps(check["details"][:5]))
    return 0 if report["status"]=="passed" else 1


if __name__=="__main__":sys.exit(main())
