import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research_workspace.features.valuation.domain.history import _read, _validated_output, history


class HistoryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.directory = self.root / "StockValution" / "IDX"
        self.directory.mkdir(parents=True)
        # These display fixtures isolate mapping/attachment behavior from the full producer contracts.
        mock_validator = patch("research_workspace.features.valuation.domain.history._validated_output", side_effect=lambda p, d, *_: _read(p, d))
        mock_validator.start()
        self.addCleanup(mock_validator.stop)

    def save(self, relative, document):
        path = self.directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def test_forecast_displays_only_accepted_period_matched_estimates(self):
        point = {"id": "p", "security_id": "NASDAQ:IDX:common", "period_id": "FY2027",
                 "metric": "revenue", "origin": "published_estimate", "status": "available",
                 "value": 4.25, "scale": 10**9, "unit": "currency", "currency": "USD",
                 "source_ids": ["a"]}
        cell = {"status": "available", "compatible": True, "point_ids": ["p"], "basis": "Revenue"}
        source = {"service": "forecastService", "run_id": "check", "status": "partial",
                  "as_of": "2026-01-01T00:00:00Z", "sources": [{"id": "a", "provider": "Research firm"}],
                  "data": {"security_id": point["security_id"], "points": [point],
                           "coverage": {"annual_metric_coverage": [
                               {"period_id": "FY2027", "eps": cell, "revenue": cell},
                               {"period_id": "FY2028", "revenue": cell}]}}}
        path = self.save("provider_data/2026-01-01/check/output.json", source)
        # A symlink in a known attachment slot cannot expose another local file.
        protected = self.root / ".env.local"
        protected.write_text("temporary fixture", encoding="utf-8")
        path.with_name("comparison.json").symlink_to(protected)
        item, = history(self.root)
        self.assertEqual(item["periods"][0]["revenue"], "$4.25B")
        self.assertIn("Research firm", item["periods"][0]["revenue_source"])
        self.assertEqual(item["periods"][0]["eps"], "—")
        self.assertEqual(item["periods"][1]["revenue"], "—")
        self.assertEqual([f["label"] for f in item["files"]], ["Forecast data"])
        source["data"]["security_id"] = "NASDAQ:OTHER:common"
        self.save("provider_data/2026-01-01/check/output.json", source)
        self.assertEqual(history(self.root), [])

    def test_archive_selects_latest_revision_and_preserves_identity(self):
        archive = {"data_points": [], "analysis_cutoff": "2026-01-01T00:00:00Z",
                   "ticker": "IDX", "issuer": "Index", "run_id": "valuation-A", "revision": 1}
        self.save("IDX_first_r1.json", archive)
        first, = history(self.root)
        self.save("IDX_first_r2.json", dict(archive, revision=2))
        revised, = history(self.root)
        self.assertEqual(revised["id"], first["id"])
        self.assertTrue(revised["files"][0]["path"].endswith("_r2.json"))

    def test_failed_readiness_stays_separate_from_any_report(self):
        run = {"service": "orchestrator", "run_id": "one", "as_of": "2026-01-02T00:00:00Z",
               "status": "failed", "data": {"requested_ticker": "IDX",
               "reports": [{"path": "../../HTML/one.html"}],
               "readiness_gate": {"status": "failed", "reason": "No estimates.",
                                  "missing_requirements": ["FY2030 EPS"]}}}
        self.save("runs/one/output.json", run)
        self.save("HTML/one.html", "placeholder")
        self.save("runs/bad/output.json", dict(run, data={"requested_ticker": "IDX", "readiness_gate": "bad"}))
        result, = history(self.root)
        self.assertEqual(result["kind"], "readiness")
        self.assertEqual(result["summary"], "No estimates.")
        self.assertEqual(result["details"], ["FY2030 EPS"])
        self.assertEqual([f["label"] for f in result["files"]], ["Workflow result"])

    def test_output_must_belong_to_the_requested_cutoff(self):
        run = {"service": "orchestrator", "run_id": "one", "as_of": "2026-01-02T00:00:00Z",
               "status": "failed", "data": {"requested_ticker": "IDX"}}
        self.save("runs/one/output.json", run)
        self.save("runs/one/input.json", dict(run, as_of="2026-02-01T00:00:00Z", inputs={"ticker": "IDX"}))
        self.assertEqual(history(self.root), [])

    def test_completed_report_supports_noncanonical_filenames_and_hashes(self):
        import hashlib
        pdf = self.save("reports/Research.pdf", "fixture file")
        valid = {"path": "../../reports/Research.pdf", "content_hash": hashlib.sha256(pdf.read_bytes()).hexdigest()}
        wrong = dict(valid, content_hash="f"*64)
        self.save("runs/one/output.json", {"service": "orchestrator", "run_id": "one",
                  "as_of": "2026-01-02T00:00:00Z", "status": "complete",
                  "data": {"requested_ticker": "IDX", "reports": [valid, wrong],
                           "readiness_gate": {"status": "passed"}}})
        record, = history(self.root)
        self.assertEqual([f["label"] for f in record["files"]], ["Workflow result", "Open PDF report"])
        self.assertIn("differs", record["details"][0])

    def test_incomplete_new_service_envelope_fails_strict_producer_validation(self):
        path = self.save("runs/bad/output.json", {"service": "orchestrator", "status": "complete"})
        self.assertEqual(_validated_output(path, self.directory), {})

    def test_completed_valuation_summary_uses_the_matched_lead_method(self):
        envelope = {"schema_version": "1.1.0", "run_id": "one", "as_of": "2026-01-02T00:00:00Z",
                    "status": "complete"}
        gate = {"status": "passed"}
        ref = {"schema_version": "1.1.0", "service": "valuationService",
               "path": "valuation/output.json", "content_hash": None}
        stage = {"service": "valuationService", "status": "complete", "output": ref}
        self.save("runs/one/output.json", dict(envelope, service="orchestrator", data={
            "requested_ticker": "IDX", "security_id": "EX:IDX:common", "company_id": "company",
            "readiness_gate": gate, "reports": [{"path": "report.html"}], "stage_results": [stage]}))
        model = {"run_mode": "research", "readiness_gate": gate, "company": {"id": "company"},
                 "security": {"id": "EX:IDX:common", "ticker": "IDX"},
                 "points": [{"id": "base", "security_id": "EX:IDX:common", "scenario": "base", "value": 54,
                             "unit": "currency_per_share", "currency": "USD", "status": "available"}],
                 "methods": [{"role": "lead", "display_name": "DCF", "status": "complete",
                              "current_values": [{"availability": "available", "scenario": "base",
                                                  "value_point_id": "base"}]}]}
        self.save("runs/one/valuation/output.json", dict(envelope, service="valuationService", data=model))
        record, = history(self.root)
        self.assertEqual(record["metrics"], [{"label": "Base DCF / share", "value": "$54.00"}])
        self.assertIn("$54.00 per share", record["summary"])
        model["security"]["id"] = "EX:OTHER:common"
        self.save("runs/one/valuation/output.json", dict(envelope, service="valuationService", data=model))
        record, = history(self.root)
        self.assertEqual(record["metrics"], [])
