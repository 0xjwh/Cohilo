#!/usr/bin/env python3
"""Check five annual revenue and EPS periods in saved provider evidence."""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import io
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from ..paths import default_data_root
from .fetch_provider_data import FISCAL_STREET_URL, atomic_json, classify, sha

CSV_FIELDS = {
    "company_key", "currency", "period_type", "fiscal_year", "period_end",
    "metric", "value", "unit", "basis", "analyst_count", "as_of",
}
METRICS = ("revenue", "eps")
FMP_METRICS = {"revenue": ("revenueAvg", "numAnalystsRevenue"), "eps": ("epsAvg", "numAnalystsEps")}


def timestamp(value):
    """Accept documented date-only as-of fields and timestamps with offsets."""
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except ValueError:
        return None


def read_evidence(path):
    raw = path.read_bytes()
    return raw, {"path": str(path.resolve()), "sha256": sha(raw)}


def fiscal_response(manifest_path, cache_root, symbol, exchange, cutoff):
    raw, manifest_ref = read_evidence(manifest_path)
    manifest = json.loads(raw)
    if manifest.get("symbol") != symbol:
        raise ValueError("The run manifest is for a different ticker.")
    matching = [
        entry for entry in manifest["requests"]
        if entry["provider"] == "fiscal_ai" and entry["endpoint_id"] == "street_consensus"
    ]
    if not matching:
        missing_key = any(row["provider"] == "fiscal_ai" for row in manifest.get("not_configured", []))
        return None, [manifest_ref], "not_configured" if missing_key else "no_street_request", None
    if len(matching) != 1:
        raise ValueError("Expected exactly one Fiscal.ai Street Consensus request in the run manifest.")
    entry = matching[0]
    if entry["result"] == "cache_integrity_or_missing" or entry["result"] == "request_incomplete":
        return None, [manifest_ref], entry["result"], None
    if entry["endpoint"] != FISCAL_STREET_URL or entry["parameters"] != {
        "ticker": symbol, "exchange": exchange,
    }:
        raise ValueError("Saved Fiscal.ai request does not match the ticker, exchange and Street endpoint.")
    observed = timestamp(entry.get("requested_at"))
    if observed is None or observed > cutoff:
        return None, [manifest_ref], "request_time_missing_or_after_cutoff", None
    response_path = (cache_root / entry["response_path"]).resolve()
    if not response_path.is_relative_to(cache_root.resolve()):
        raise ValueError("Saved Fiscal.ai response path escapes its cache folder.")
    raw, response_ref = read_evidence(response_path)
    if response_ref["sha256"] != entry["response_sha256"]:
        raise ValueError("Saved Fiscal.ai response hash does not match its request record.")
    problem = None if entry["result"] == "data_received" else entry["result"]
    return json.loads(raw), [manifest_ref, response_ref], problem, entry["requested_at"]


def fiscal_rows(payload, company_key, currency, cutoff, received_at=None):
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        return [], "invalid_street_response"
    if payload.get("companyKey") != company_key or payload.get("currency") != currency:
        return [], "company_or_currency_mismatch"
    if payload.get("source") != "analyst_consensus" or payload.get("vendor") != "Zacks":
        return [], "street_source_unverified"
    updated = timestamp(payload.get("updatedAt"))
    if updated is not None and updated > cutoff:
        return [], "snapshot_after_cutoff"
    rows = []
    for index, period in enumerate(payload["data"]):
        if not isinstance(period, dict) or str(period.get("periodType")).lower() != "annual":
            continue
        metrics = period.get("metricsValues")
        if not isinstance(metrics, dict):
            continue
        for metric in METRICS:
            field = f"analyst_{metric}"
            estimate = metrics.get(field)
            if isinstance(estimate, dict):
                revised_at = estimate.get("asOf")
                date_kind = "consensus_revision" if revised_at is not None else "api_observation" if received_at else None
                rows.append({
                    "fiscal_year": period.get("fiscalYear"),
                    "period_end": period.get("reportDate"),
                    "metric": metric,
                    "value": estimate.get("mean"),
                    "basis": payload.get("epsBasis") if metric == "eps" else "revenue",
                    "analyst_count": estimate.get("numEstimates"),
                    "as_of": revised_at if revised_at is not None else received_at,
                    "date_kind": date_kind,
                    "source_row": f"data[{index}].metricsValues.{field}",
                })
                if not period.get("periodId"):
                    rows[-1]["input_issue"] = "issuer_fiscal_period_unmapped"
    return rows, None


def visible_rows(raw, company_key, currency):
    """Read the common CSV layout for an explicitly licensed annual consensus export."""
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if not reader.fieldnames or len(reader.fieldnames) != len(CSV_FIELDS) or set(reader.fieldnames) != CSV_FIELDS:
        raise ValueError("Consensus CSV columns do not match the documented layout.")
    rows = []
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"Consensus CSV row {reader.line_num} has the wrong number of columns.")
        if row["company_key"] != company_key or row["currency"] != currency:
            return [], "company_or_currency_mismatch"
        if row["period_type"].lower() != "annual" or row["metric"] not in METRICS:
            continue
        if row["unit"] != ("currency" if row["metric"] == "revenue" else "currency_per_share"):
            row["input_issue"] = "unit_unresolved"
        for key in ("fiscal_year", "analyst_count"):
            row[key] = int(row[key]) if re.fullmatch(r"[0-9]{1,9}", row[key]) else None
        row["source_row"] = f"CSV line {reader.line_num}"
        row["date_kind"] = "vendor_as_of"
        rows.append(row)
    return rows, None


def numeric_estimate(value, metric):
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return False
    return amount.is_finite() and (metric != "revenue" or amount >= 0)


def inspect_cell(row, metric, period_end, cutoff):
    if "input_issue" in row:
        return row["input_issue"]
    if row["period_end"] != period_end.isoformat():
        return "fiscal_period_end_mismatch"
    basis = str(row["basis"]).lower()
    if basis not in ({"gaap", "adjusted"} if metric == "eps" else {"revenue"}):
        return "accounting_basis_unresolved"
    if not numeric_estimate(row["value"], metric):
        return "estimate_missing_or_invalid"
    if type(row["analyst_count"]) is not int or row["analyst_count"] < 1:
        return "no_verified_contributor_count"
    observed = timestamp(row["as_of"])
    if observed is None or observed > cutoff:
        return "estimate_time_missing_or_after_cutoff"
    return "present"


def assess(provider, dataset, evidence_type, rows, refs, periods, cutoff, problem=None):
    cells = []
    for fiscal_year, period_end in periods.items():
        for metric in METRICS:
            matches = [row for row in rows if row["fiscal_year"] == fiscal_year and row["metric"] == metric]
            cell = {"fiscal_year": fiscal_year, "period_end": period_end.isoformat(), "metric": metric}
            if not matches:
                cell["status"] = problem or "missing_annual_estimate"
            elif len(matches) > 1:
                cell.update(
                    status="duplicate_annual_estimate",
                    source_rows=[row["source_row"] for row in matches],
                    source_values=[row["value"] if numeric_estimate(row["value"], metric) else None for row in matches],
                )
            else:
                row = matches[0]
                cell.update(
                    status=inspect_cell(row, metric, period_end, cutoff),
                    value=row["value"] if numeric_estimate(row["value"], metric) else None,
                    source_period_end=row["period_end"], basis=row["basis"],
                    analyst_count=row["analyst_count"], as_of=row["as_of"],
                    date_kind=row["date_kind"], source_row=row["source_row"],
                )
            cells.append(cell)
    missing = [cell for cell in cells if cell["status"] != "present"]
    eps_bases = {str(cell["basis"]).lower() for cell in cells if cell["metric"] == "eps" and cell["status"] == "present"}
    return {
        "provider": provider,
        "underlying_dataset": dataset,
        "evidence_type": evidence_type,
        "evidence": refs,
        "all_required_cells_present": not missing and len(eps_bases) == 1,
        "issues": ["mixed_eps_bases_across_years"] if len(eps_bases) > 1 else [],
        "single_contributor_cells": [
            {"fiscal_year": cell["fiscal_year"], "metric": cell["metric"]}
            for cell in cells if cell["status"] == "present" and cell["analyst_count"] == 1
        ],
        "missing_or_unverified": missing,
        "unmapped_annual_cells": [
            {"metric": row["metric"], "source_period_end": row["period_end"], "source_row": row["source_row"]}
            for row in rows if row.get("input_issue") == "issuer_fiscal_period_unmapped"
        ],
        "cells": cells,
    }


def fmp_context_issue(context, digest, symbol, exchange, currency, cutoff):
    if context is None:
        return "missing_fmp_context"
    if not isinstance(context, dict) or context.get("sample_sha256") != digest:
        return "fmp_context_hash_mismatch"
    required = {
        "endpoint": "/stable/analyst-estimates", "symbol": symbol, "exchange": exchange,
        "currency": currency, "period": "annual", "revenue_unit": "currency",
        "eps_unit": "currency_per_share",
    }
    for field, expected in required.items():
        if context.get(field) != expected:
            return f"fmp_context_{field}_unverified"
    if context.get("eps_basis") not in ("gaap", "adjusted"):
        return "accounting_basis_unresolved"
    observed = timestamp(context.get("as_of"))
    if observed is None or observed > cutoff:
        return "estimate_time_missing_or_after_cutoff"
    return None


def fmp_response_problem(payload):
    if not isinstance(payload, (list, dict)):
        return "invalid_fmp_response"
    for item in payload if isinstance(payload, list) else [payload]:
        if not isinstance(item, dict):
            return "invalid_fmp_response"
        # The saved plain-text response wrapper may contain the provider's access
        # error. Classify its message without copying it or assuming an HTTP status.
        message = {"error": item["non_json_response"]} if "non_json_response" in item else item
        result = classify(200, message)
        if result not in ("data_received", "no_data"):
            return result
    return None if isinstance(payload, list) else "invalid_fmp_response"


def fmp_candidate_year(period_end, explicit_year, periods):
    # Month-end substitutions are candidates for diagnosis only. Acceptance requires
    # an exact issuer end date even when the provider explicitly labels the fiscal year.
    for year, end in periods.items():
        if period_end == end.isoformat():
            return year
    if str(explicit_year) in {str(year) for year in periods}:
        return int(explicit_year)
    try:
        source_year = date.fromisoformat(period_end).year
    except (ValueError, TypeError):
        return None
    possible_years = [year for year, end in periods.items() if end.year == source_year]
    return possible_years[0] if len(possible_years) == 1 else None


def fmp_assessment(sample_path, context_path, symbol, exchange, currency, periods, cutoff):
    raw, sample_ref = read_evidence(sample_path)
    payload = json.loads(raw)
    refs = [sample_ref]
    context = None
    if context_path:
        context_raw, context_ref = read_evidence(context_path)
        context = json.loads(context_raw)
        refs.append(context_ref)
    context_issue = fmp_context_issue(context, sample_ref["sha256"], symbol, exchange, currency, cutoff)
    metadata = context if not context_issue else {}

    rows = []
    problem = fmp_response_problem(payload)
    for index, item in enumerate(payload if not problem else []):
        period_end = item.get("date")
        explicit_year = item.get("fiscalYear", item.get("fiscal_year"))
        year = fmp_candidate_year(period_end, explicit_year, periods)
        if year is None:
            continue
        issue = None
        if item.get("symbol") != symbol:
            issue = "missing_or_mismatched_symbol"
        elif any(str(item[k]) != str(year) for k in ("fiscalYear", "fiscal_year") if k in item):
            issue = "fiscal_year_mismatch"
        elif period_end != periods[year].isoformat():
            issue = "fiscal_period_end_mismatch"
        elif any(str(item[key]).lower() not in ("annual", "fy") for key in ("period", "periodType", "period_type") if key in item):
            issue = "nonannual_or_unverified_period"
        elif any(item[key] != exchange for key in ("exchange", "exchangeShortName") if key in item):
            issue = "exchange_mismatch"
        elif any(item[key] != currency for key in ("currency", "reportedCurrency") if key in item):
            issue = "currency_mismatch"
        for date_key in ("asOf", "as_of"):
            if not issue and date_key in item:
                observed = timestamp(item[date_key])
                as_of = metadata.get("as_of")
                snapshot = timestamp(as_of)
                if snapshot and len(as_of) == 10:
                    snapshot = snapshot.replace(hour=23, minute=59, second=59, microsecond=999999)
                if observed is None or observed > cutoff or (snapshot and observed > snapshot):
                    issue = "estimate_time_missing_or_after_cutoff"
        for metric, (field, count_field) in FMP_METRICS.items():
            metric_issue = issue
            unit_keys = ("epsUnit", "eps_unit") if metric == "eps" else ("revenueUnit", "revenue_unit")
            if not metric_issue and any(item[k] != ("currency_per_share" if metric == "eps" else "currency")
                                        for k in unit_keys if k in item):
                metric_issue = "unit_unresolved"
            if not metric_issue and metric == "eps" and any(
                str(item[k]).lower() != metadata.get("eps_basis") for k in ("epsBasis", "eps_basis") if k in item
            ):
                metric_issue = "accounting_basis_unresolved"
            candidate = {
                "fiscal_year": year, "period_end": period_end, "metric": metric,
                "value": item.get(field), "analyst_count": item.get(count_field),
                "basis": metadata.get("eps_basis") if metric == "eps" else "revenue",
                "source_row": f"[{index}].{field}", "as_of": metadata.get("as_of"),
                "date_kind": "vendor_as_of" if metadata else None, "symbol": item.get("symbol"),
            }
            if metric_issue or context_issue:
                candidate["input_issue"] = metric_issue or context_issue
            rows.append(candidate)
    result = assess("fmp", "Financial Modeling Prep analyst estimates", "vendor_sample",
                    rows, refs, periods, cutoff, problem)
    if context_issue:
        result["issues"].append(context_issue)
    if problem:
        result["issues"].append(problem)
    for cell in result["cells"]:
        matches = [r for r in rows if r["metric"] == cell["metric"] and r["fiscal_year"] == cell["fiscal_year"]]
        cell["raw_evidence_index"] = 0
        cell["raw_candidates"] = [
            {"source_row": r["source_row"], "source_period_end": r["period_end"], "symbol": r["symbol"],
             "value": r["value"] if numeric_estimate(r["value"], r["metric"]) else None,
             "analyst_count": r["analyst_count"]}
            for r in matches
        ]
        cell["numeric_present"] = any(r["symbol"] == symbol and numeric_estimate(r["value"], r["metric"]) for r in matches)
    result["numeric_cells_present"] = sum(cell["numeric_present"] for cell in result["cells"])
    return result


def export_path(profile_path, name, csv_only=False):
    """Resolve an explicitly configured local evidence file without opening a credential file."""
    if not isinstance(name, str) or not name.strip() or "://" in name:
        raise ValueError("invalid_local_evidence_path")
    path = (profile_path.parent / name).resolve()
    if any(part.startswith(".") for part in path.parts):
        raise ValueError("hidden_evidence_path")
    if path.suffix.lower() not in {".csv", ".tsv", ".json", ".xml", ".xlsx", ".xls", ".ods",
                                   ".pdf", ".html", ".htm", ".txt", ".eml", ".msg", ".zip"}:
        raise ValueError("unsupported_vendor_file_type")
    if csv_only and path.suffix.lower() != ".csv":
        raise ValueError("mapped_file_must_be_csv")
    if not path.is_file():
        raise ValueError("evidence_file_missing")
    return path


def licensed_sample_assessment(provider, profile_path, company_key, currency, periods, cutoff):
    sample = provider["licensed_sample"]
    refs = []
    rows = []
    issue = None
    dataset = None
    permission = None
    try:
        if sample is None:
            raise ValueError("licensed_sample_not_supplied")
        if not isinstance(sample, dict):
            raise ValueError("invalid_licensed_sample_settings")
        if not isinstance(sample.get("permission_reference"), str) or not sample["permission_reference"].strip():
            raise ValueError("private_import_permission_not_documented")
        permission = sample["permission_reference"]
        dataset = sample.get("underlying_dataset")
        original = export_path(profile_path, sample.get("original_path"))
        mapped = export_path(profile_path, sample.get("csv_path"), csv_only=True)
        raw, ref = read_evidence(original)
        refs.append({**ref, "role": "original_vendor_file"})
        mapped_from = sample.get("mapped_from_sha256")
        if (original != mapped or mapped_from is not None) and str(mapped_from).lower() != ref["sha256"]:
            raise ValueError("mapped_csv_original_hash_unverified")
        if mapped != original:
            raw, ref = read_evidence(mapped)
            refs.append({**ref, "role": "mapped_csv"})
        rows, issue = visible_rows(raw, company_key, currency)
    except (UnicodeError, csv.Error):
        issue = "invalid_consensus_csv"
    except ValueError as exc:
        issue = str(exc)
    except OSError:
        issue = "licensed_sample_file_unreadable"
    result = assess(provider["id"], dataset, "licensed_export", rows, refs, periods, cutoff, issue)
    result["permission_reference"] = permission
    if issue:
        result["issues"].append(issue)
    return result


def profile_exports(profile_path, company_key, currency, periods, cutoff):
    profile_path = profile_path.resolve()
    if profile_path.suffix.lower() != ".json" or any(part.startswith(".") for part in profile_path.parts):
        raise ValueError("Supply a secret-free provider profile JSON file.")
    profile_raw, profile_ref = read_evidence(profile_path)
    entries = json.loads(profile_raw).get("providers")
    if not isinstance(entries, list):
        raise ValueError("Provider profile requires a providers array.")
    providers = []
    seen = set()
    for provider in entries:
        provider_id = provider.get("id")
        if not isinstance(provider_id, str) or provider_id in seen or type(provider.get("enabled")) is not bool:
            raise ValueError("Provider profile requires distinct provider IDs and boolean enabled settings.")
        seen.add(provider_id)
        if provider["enabled"] and "forecastService" in provider["services"] and "licensed_sample" in provider:
            providers.append(licensed_sample_assessment(provider, profile_path, company_key, currency, periods, cutoff))
    return providers, profile_ref


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", required=True, type=str.upper)
    parser.add_argument("--exchange", required=True, type=str.upper, help="Primary exchange code, e.g. NASDAQ.")
    parser.add_argument("--currency", default="USD", type=str.upper)
    parser.add_argument("--first-year", required=True, type=int)
    parser.add_argument("--period-ends", required=True, nargs=5, type=date.fromisoformat)
    parser.add_argument("--as-of", help="Optional ISO date or timestamp with UTC offset. Default is now.")
    fiscal = parser.add_mutually_exclusive_group()
    fiscal.add_argument("--fiscal-ai-run", type=Path, help="Saved provider run.json.")
    fiscal.add_argument("--fiscal-ai-sample", type=Path, help="Provider-supplied raw Street Consensus JSON.")
    parser.add_argument("--visible-alpha-csv", type=Path, help="Licensed Visible Alpha consensus in the documented CSV layout.")
    parser.add_argument("--provider-profile", type=Path, help="Check local licensed exports selected in a secret-free providers.json. Does not connect to websites or APIs.")
    parser.add_argument("--fmp-sample", type=Path, help="Original FMP annual analyst-estimates JSON response.")
    parser.add_argument("--fmp-context", type=Path, help="Vendor-confirmed metadata tied to the FMP sample hash.")
    parser.add_argument("--cache-root", type=Path, help="Cache root containing responses for a saved API run.")
    parser.add_argument("--output", type=Path, help="Optional new output JSON path.")
    args = parser.parse_args()
    if args.fmp_context and not args.fmp_sample:
        parser.error("--fmp-context requires --fmp-sample.")
    if not any((args.fiscal_ai_run, args.fiscal_ai_sample, args.visible_alpha_csv, args.fmp_sample, args.provider_profile)):
        parser.error("Provide a provider profile, an FMP sample, a Fiscal.ai run or sample, or a Visible Alpha CSV.")
    if not re.fullmatch(r"[A-Z0-9.^_-]{1,24}", args.symbol) or not re.fullmatch(r"[A-Z0-9]{2,12}", args.exchange):
        parser.error("Invalid ticker or primary exchange code.")
    if not re.fullmatch(r"[A-Z]{3}", args.currency) or not 1900 <= args.first_year <= 9995:
        parser.error("Invalid reporting currency or first fiscal year.")
    now = datetime.now(timezone.utc)
    london_day = now.astimezone(ZoneInfo("Europe/London")).date().isoformat()
    cutoff = now if args.as_of is None else timestamp(args.as_of)
    if cutoff is None or cutoff > now:
        parser.error("Supply an ISO as-of date or timestamp no later than now.")
    if args.as_of and len(args.as_of) == 10 and cutoff.date() < now.date():
        cutoff = cutoff.replace(hour=23, minute=59, second=59, microsecond=999999)
    elif args.as_of and len(args.as_of) == 10:
        cutoff = now
    if args.period_ends != sorted(set(args.period_ends)) or args.period_ends[0] <= cutoff.date():
        parser.error("Supply five future issuer fiscal period ends in ascending order.")
    periods = dict(zip(range(args.first_year, args.first_year + 5), args.period_ends))
    company_key = f"{args.exchange}_{args.symbol}"
    cache_root = args.cache_root or default_data_root() / "StockValution" / args.symbol / "provider_data"
    result = {
        "company_key": company_key, "currency": args.currency, "as_of": cutoff.isoformat(),
        "status": "forecast_coverage_diagnostic_only",
        "scope": "Per-provider coverage. The orchestrated readiness review checks source quality and all other requirements separately.",
        "required_periods": {str(year): end.isoformat() for year, end in periods.items()},
        "providers": [],
    }
    try:
        if args.provider_profile:
            exports, result["export_profile"] = profile_exports(
                args.provider_profile, company_key, args.currency, periods, cutoff
            )
            result["providers"].extend(exports)
            if not exports:
                result["export_profile"]["issue"] = "no_selected_forecast_export_routes"
        if args.fiscal_ai_run or args.fiscal_ai_sample:
            if args.fiscal_ai_run:
                payload, refs, problem, received_at = fiscal_response(
                    args.fiscal_ai_run, cache_root, args.symbol, args.exchange, cutoff
                )
                evidence_type = "cached_api_run"
            else:
                raw, ref = read_evidence(args.fiscal_ai_sample)
                payload, refs, problem = json.loads(raw), [ref], None
                received_at = None
                evidence_type = "vendor_sample"
            rows, problem = ([], problem) if problem else fiscal_rows(
                payload, company_key, args.currency, cutoff, received_at
            )
            result["providers"].append(assess("fiscal_ai", "Zacks Investment Research", evidence_type,
                                              rows, refs, periods, cutoff, problem))
        if args.visible_alpha_csv:
            raw, ref = read_evidence(args.visible_alpha_csv)
            rows, problem = visible_rows(raw, company_key, args.currency)
            result["providers"].append(assess("visible_alpha", "S&P Global Visible Alpha", "licensed_export",
                                              rows, [ref], periods, cutoff, problem))
        if args.fmp_sample:
            result["providers"].append(fmp_assessment(args.fmp_sample, args.fmp_context, args.symbol,
                                                      args.exchange, args.currency, periods, cutoff))
        stamp = now.strftime("%Y%m%dT%H%M%S.%fZ")
        output = args.output or cache_root / london_day / f"{stamp}-coverage" / "coverage.json"
        if output.exists():
            parser.error("The output path already exists. Supply a new path.")
        atomic_json(output, result)
    except (OSError, TypeError, KeyError, AttributeError, ValueError, csv.Error) as exc:
        if type(exc) is ValueError:
            parser.error(str(exc))
        parser.error(f"Could not read or write the coverage evidence ({type(exc).__name__}).")
    print(output.resolve())
    for provider in result["providers"]:
        present = 10 - len(provider["missing_or_unverified"])
        if "numeric_cells_present" in provider:
            print(f"{provider['provider']}: {provider['numeric_cells_present']}/10 raw numeric candidates for the ticker")
        print(f"{provider['provider']}: {present}/10 cells present; complete on one EPS basis: {provider['all_required_cells_present']}")
        for cell in provider["missing_or_unverified"]:
            print(f"  FY{cell['fiscal_year']} {cell['metric']}: {cell['status']}")
        for issue in provider["issues"]:
            print(f"  {issue}")
    return 0 if any(provider["all_required_cells_present"] for provider in result["providers"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
