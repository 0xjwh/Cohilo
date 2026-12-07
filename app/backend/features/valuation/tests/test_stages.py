"""Regressions for persisted review gates, source choices and stale stage jobs."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research_workspace.features.valuation.domain.stages import StageWorkflow, read
from research_workspace.features.valuation.domain.workspace import Conflict, Workspace
from research_workspace.features.valuation.paths import RESOURCE_ROOT
from research_workspace.features.valuation.tests.fixtures import archived_history, saved_company, save_earnings, service_output


class StageReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.workspace = Workspace(self.root)
        self.workflow = StageWorkflow(self.workspace)
        directory = saved_company(self.root)
        save_earnings(directory)
        self.record = self.workspace.create("EXAMPLE")

    def stage(self, snapshot, sid):
        return next(s for s in snapshot["stages"] if s["id"] == sid)

    def act(self, stage, action, **changes):
        current = self.workflow.snapshot(self.record["id"])
        return self.workflow.update(self.record["id"], stage, action, current["revision"], **changes)

    def test_real_saved_evidence_and_forecast_drafts(self):
        ticker = Path("StockValution/MU")
        shutil.copytree(archived_history() / ticker, self.root / ticker, ignore=shutil.ignore_patterns("reviews"))
        self.record = next(r for r in self.workspace.records() if r["run_id"] == "MU_forecast_20261130T230942Z")
        snap = self.workflow.snapshot(self.record["id"])
        self.assertEqual(len(snap["stages"]), 11)
        reports = self.stage(snap, "earnings_reports")
        self.assertEqual(len(reports["documents"]), 13)
        self.assertTrue(all(d["sourcePath"] and d["summaryPath"] for d in reports["documents"]))
        stage = self.stage(snap, "forecasts")
        self.assertEqual(len(stage["forecast"]["candidates"]), 34)
        candidate = next(p for p in stage["forecast"]["candidates"] if p["period"] == "FY2029")
        selections = {"FY2029": {candidate["metric"]: candidate["id"]}}
        saved = self.act("forecasts", "save", comment="Verify the fiscal mapping.", selections=selections)
        self.assertEqual(self.stage(saved, "forecasts")["review"]["selections"], selections)
        with self.assertRaises(Conflict):
            self.act("forecasts", "approve", comment="Verify the fiscal mapping.", selections=selections)
        with self.assertRaises(ValueError):
            self.act("forecasts", "save", selections={"FY2027": {"eps": candidate["id"]}})
        self.assertEqual(self.workflow.snapshot(self.record["id"])["revision"], saved["revision"])

    def test_jobs_invalidate_dependents_and_include_approved_context(self):
        self.act("company_metadata", "approve")
        snap = self.act("earnings_reports", "approve")
        self.assertTrue(self.stage(snap, "earnings_reports")["review"]["approved"])
        snap = self.act("earnings_reports", "rerun", comment="Explain capex and customer financing.")
        stage = self.stage(snap, "earnings_reports")
        job = stage["job"]
        request = read(self.root / job["path"])
        self.assertEqual(request["comment"], "Explain capex and customer financing.")
        self.assertIn("company_metadata", request["dependencies"])
        self.assertIn("data_readiness", request["following_stages"])
        self.assertFalse(self.stage(snap, "data_readiness")["review"]["approved"])
        self.workflow.claim_dispatch(self.record["id"], "earnings_reports", job["id"])
        with self.assertRaises(Conflict):
            self.workflow.claim_dispatch(self.record["id"], "earnings_reports", job["id"])
        self.workflow.finish_dispatch(self.record["id"], "earnings_reports", job["id"], "submitted")
        reopened = StageWorkflow(Workspace(self.root)).snapshot(self.record["id"])
        self.assertEqual(self.stage(reopened, "earnings_reports")["job"]["status"], "submitted")

    def test_changed_upstream_review_cannot_dispatch_old_job(self):
        self.act("company_metadata", "approve")
        snap = self.act("market_data", "run")
        job = self.stage(snap, "market_data")["job"]
        self.act("company_metadata", "save", comment="Recheck identity.")
        self.act("company_metadata", "approve", comment="Recheck identity.")
        with self.assertRaises((Conflict, ValueError)):
            self.workflow.claim_dispatch(self.record["id"], "market_data", job["id"])

    def test_missing_original_revokes_earnings_approval(self):
        self.act("company_metadata", "approve")
        snap = self.act("earnings_reports", "approve")
        path = self.root / self.stage(snap, "earnings_reports")["documents"][0]["sourcePath"]
        path.write_bytes(b"changed source document")
        changed = self.stage(self.workflow.snapshot(self.record["id"]), "earnings_reports")
        self.assertFalse(changed["review"]["approved"])
        self.assertFalse(changed["canApprove"])

    def test_revision_commit_recovers_after_pointer_write_failure(self):
        from research_workspace.features.valuation.domain import stages
        original = stages.write_json

        def interrupted(path, value):
            if path.name == "state.json":
                raise OSError("simulated interruption")
            return original(path, value)

        with patch("research_workspace.features.valuation.domain.stages.write_json", side_effect=interrupted), self.assertRaises(OSError):
            self.act("company_metadata", "save", comment="Review note.")
        recovered = self.workflow.snapshot(self.record["id"])
        self.assertEqual(recovered["revision"], 1)
        self.assertEqual(self.stage(recovered, "company_metadata")["review"]["comment"], "Review note.")
        self.act("company_metadata", "approve", comment="Review note.")
        self.assertEqual(self.workflow.snapshot(self.record["id"])["revision"], 2)

    def test_unexpected_types_and_revision_races(self):
        self.act("company_metadata", "save")
        with self.assertRaises(Conflict):
            self.workflow.update(self.record["id"], "company_metadata", "save", 0)
        for payload in ({"customization": []}, {"action": {}}, {"stage_id": []}):
            args = dict(record_id=self.record["id"], stage_id="company_metadata", action="save", revision=1)
            args.update(payload)
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.workflow.update(**args)

    def test_complete_choices_allow_accepted_adjusted_aliases_and_reject_gaap_mixing(self):
        periods = [{"id": f"FY{year}"} for year in range(2027, 2032)]
        candidates = []
        selections = {}
        for index, period in enumerate(periods):
            selections[period["id"]] = {}
            for metric in ("eps", "revenue"):
                point = {"id": period["id"] + metric, "period": period["id"], "metric": metric,
                         "eligible": True, "basis": "Non-GAAP", "compatibilityBasis": "Non-GAAP" if index else "adjusted non-GAAP EPS (basic versus diluted unspecified)"}
                selections[period["id"]][metric] = point["id"]
                candidates.append(point)
        stage = {"id": "forecasts", "forecast": {"periods": periods, "candidates": candidates},
                 "review": {"selections": selections}, "output": {"data": {"status": "complete", "data": {
                     "coverage": {"five_year_published_coverage_complete": True}}}}}
        self.assertEqual(self.workflow.approval_issues(stage), [])
        candidates[0]["compatibilityBasis"] = "US GAAP diluted"
        self.assertTrue(any("definitions differ" in issue for issue in self.workflow.approval_issues(stage)))

    def test_completed_input_cannot_replace_an_approved_dependency(self):
        import os
        from research_workspace.features.valuation.domain.stage_evidence import digest

        self.act("company_metadata", "approve")
        snap = self.act("market_data", "run")
        job = self.stage(snap, "market_data")["job"]
        folder = (self.root / job["path"]).parent
        metadata = read(self.root / self.stage(snap, "company_metadata")["output"]["path"])
        metadata["data"]["company"]["legal_name"] = "Alternate saved company name"
        alternate = self.root / "StockValution/EXAMPLE/alternate_metadata.json"
        alternate.write_text(json.dumps(metadata))
        request = read(RESOURCE_ROOT / "services/marketDataService/examples/input.json")
        request.update(run_id=job["run_id"], as_of=job["as_of"])
        request["inputs"]["company_metadata"].update(path=os.path.relpath(alternate, folder), content_hash=digest(alternate))
        result = read(RESOURCE_ROOT / "services/marketDataService/examples/output.json")
        result.update(run_id=job["run_id"], as_of=job["as_of"], artifacts=[])
        result["data"]["security_id"] = metadata["data"]["security"]["id"]
        (folder / "input.json").write_text(json.dumps(request))
        (folder / "output.json").write_text(json.dumps(result))
        invalid = self.stage(self.workflow.snapshot(self.record["id"]), "market_data")
        self.assertEqual(invalid["job"]["status"], "invalid")
        self.assertTrue(any("approved upstream artifact" in issue for issue in invalid["issues"]))

    def test_wrong_ticker_and_changed_input_never_release_a_job(self):
        self.record = self.workspace.create("AAA")
        snap = self.act("company_metadata", "run")
        job = self.stage(snap, "company_metadata")["job"]
        folder = (self.root / job["path"]).parent
        request = read(RESOURCE_ROOT / "services/companyMetaService/examples/input.json")
        request.update(run_id=job["run_id"], as_of=job["as_of"])
        request["inputs"] = {"ticker": "AAA"}
        output = service_output("companyMetaService")
        output.update(run_id=job["run_id"], as_of=job["as_of"], artifacts=[])
        output["data"]["security"].update(ticker="ZZZ", id="NASDAQ:ZZZ:common")
        (folder / "input.json").write_text(json.dumps(request))
        (folder / "output.json").write_text(json.dumps(output))
        invalid = self.stage(self.workflow.snapshot(self.record["id"]), "company_metadata")
        self.assertFalse(invalid["canApprove"])
        output["data"]["security"].update(ticker="AAA", id="NASDAQ:AAA:common")
        (folder / "output.json").write_text(json.dumps(output))
        accepted = self.act("company_metadata", "approve")
        self.assertTrue(self.stage(accepted, "company_metadata")["review"]["approved"])
        (folder / "input.json").write_text("{}")
        invalid = self.stage(self.workflow.snapshot(self.record["id"]), "company_metadata")
        self.assertFalse(invalid["review"]["approved"])
        self.assertEqual(invalid["job"]["status"], "invalid")


if __name__ == "__main__":
    unittest.main()
