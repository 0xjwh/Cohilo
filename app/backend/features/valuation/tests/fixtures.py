"""Offline synthetic research data used to exercise review, dispatch and source checks."""

import copy
import hashlib
import json
import os
import unittest
from pathlib import Path

from research_workspace.features.valuation.paths import RESOURCE_ROOT


def archived_history():
    location = os.getenv("WORKSPACE_TEST_VALUATION_HISTORY")
    if not location:
        raise unittest.SkipTest("Historical MU snapshot check requires WORKSPACE_TEST_VALUATION_HISTORY")
    return Path(location).resolve()


def service_output(service):
    file = RESOURCE_ROOT / "services/reviewService/fixtures" / f"{service}.output.json"
    return json.loads(file.read_text())


def saved_company(root):
    company = service_output("companyMetaService")
    ticker = company["data"]["security"]["ticker"]
    directory = root / "StockValution" / ticker / "evidence/earnings"
    directory.mkdir(parents=True)
    (directory / "company_metadata.json").write_text(json.dumps(company))
    return directory


def save_earnings(directory):
    envelope = service_output("earningsReportService")
    data = envelope["data"]
    coverage = data["coverage"]
    annual = coverage["required_completed_fiscal_year_ids"]
    quarters = coverage["required_fiscal_quarter_ids"]
    coverage.update(completed_fiscal_year_ids=annual, covered_fiscal_quarter_ids=quarters,
                    missing_completed_fiscal_year_ids=[], missing_fiscal_quarter_ids=[],
                    complete=True, quarterly_reporting_complete=True, reason="Synthetic issuer reports.")
    report_template = data["reports"][0]
    point_template = data["points"][0]
    data.update(reports=[], points=[], periods=[])
    envelope.update(artifacts=[], status="complete")
    for period in [*annual, *quarters]:
        year = int(period[2:6])
        q = int(period[-1]) if "Q" in period else None
        end = {1: f"{year - 1}-11-30", 2: f"{year}-02-28", 3: f"{year}-05-31"}.get(q, f"{year}-08-31")
        kind = "quarterly_report" if q else "annual_report"
        data["periods"].append({"id": period, "kind": "fiscal_quarter" if q else "fiscal_year",
                               "label": period, "end_date": end})
        report = copy.deepcopy(report_template)
        source = directory / f"{period}.txt"
        summary = directory / f"{period}.summary.json"
        source.write_text(f"Fictional {period} issuer report")
        summary.write_text(json.dumps({"summary": f"Fictional {period} summary"}))
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        summary_hash = hashlib.sha256(summary.read_bytes()).hexdigest()
        doc_id, summary_id = f"doc_{period}", f"summary_{period}"
        report["report_identity"].update(primary_period_id=period, document_type=kind, official_document_id=doc_id)
        report["document"].update(id=doc_id, period_id=period, document_type=kind, content_path=source.name,
                                  content_hash=source_hash, summary_artifact_id=summary_id)
        report["processing"].update(original_artifact_id=doc_id, summary_artifact_id=summary_id)
        report["covered_period_ids"] = [period]
        data["reports"].append(report)
        envelope["artifacts"].extend([
            {"id": doc_id, "kind": "original_document", "path": source.name, "content_hash": source_hash},
            {"id": summary_id, "kind": "document_summary", "path": summary.name, "content_hash": summary_hash},
        ])
    for period in annual[-2:]:
        actuals = {"period_id": period}
        for metric, basis, unit in (("revenue", "GAAP revenue", "currency"), ("eps", "GAAP diluted EPS", "currency_per_share")):
            point = dict(point_template, id=f"{period}_{metric}", metric=metric, period_id=period,
                         basis=basis, unit=unit, scale=1, value=2, raw_value_text="2")
            data["points"].append(point)
            actuals[metric] = {"status": "available", "point_ids": [point["id"]], "source_ids": point["source_ids"],
                               "basis": basis, "compatible": True, "origin": "reported", "reason": "Synthetic baseline.",
                               "published_at": envelope["as_of"], "observed_at": envelope["as_of"], "timing_basis": "published_at"}
        coverage["annual_actual_coverage"].append(actuals)
    (directory / "output.json").write_text(json.dumps(envelope))


def incomplete_forecast():
    envelope = service_output("forecastService")
    data = envelope["data"]
    point = data["points"][0]
    missing = {"status": "missing", "point_ids": [], "source_ids": [], "estimate_group_ids": [],
               "basis": None, "published_at": None, "observed_at": None, "timing_basis": None,
               "compatible": False, "origin": None, "reason": "Missing in this fictional source."}
    available = {"status": "available", "point_ids": [point["id"]], "source_ids": point["source_ids"],
                 "estimate_group_ids": ["synthetic_group"], "basis": point["basis"], "published_at": envelope["as_of"],
                 "observed_at": envelope["as_of"], "timing_basis": "published_at", "compatible": True,
                 "origin": "published_estimate", "reason": "Fictional published EPS."}
    data["coverage"]["annual_metric_coverage"] = [
        {"period_id": p["id"], "eps": available if p["id"] == point["period_id"] else missing, "revenue": missing}
        for p in data["periods"]]
    return envelope
