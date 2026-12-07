import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from research_workspace.features.valuation.domain.forecast_matrix import manual_pages, provider_matrix
from research_workspace.features.valuation.domain.history import _website_gaps, history
from research_workspace.features.valuation.tests.fixtures import archived_history


class ForecastMatrixTests(unittest.TestCase):
    def test_saved_micron_matrix_distinguishes_accepted_and_unchecked(self):
        record = next(r for r in history(archived_history()) if r["run_id"] == "MU_forecast_20261130T182016Z")
        matrix = {(r["year"], r["providerId"]): r for r in record["providerMatrix"]}
        self.assertEqual(len(matrix), 35)
        self.assertEqual(matrix["FY2027", "equibles"]["eps"]["status"], "comparison_only")
        self.assertIn("175.08318", matrix["FY2027", "equibles"]["eps"]["reason"])
        self.assertEqual(matrix["FY2027", "stock_analysis"]["eps"]["value"], "$175.08")
        self.assertEqual(matrix["FY2028", "alphavantage"]["eps"]["status"], "comparison_only")
        self.assertEqual(matrix["FY2028", "alphavantage"]["revenue"]["status"], "accepted")
        self.assertEqual(matrix["FY2029", "stock_analysis"]["eps"]["status"], "access_restricted")
        self.assertEqual(matrix["FY2030", "stock_analysis"]["eps"]["status"], "not_returned")
        self.assertEqual(matrix["FY2031", "equibles"]["revenue"]["status"], "not_returned")
        self.assertEqual(matrix["FY2031", "fintel"]["revenue"]["status"], "not_attempted")
        self.assertEqual(matrix["FY2027", "fmp"]["revenue"]["status"], "access_restricted")
        self.assertEqual(matrix["FY2031", "fintel"]["publicPage"], "https://fintel.io/sfo/us/mu")

    def test_diagnostics_are_specific_and_never_infer_cells_from_lists(self):
        audit = {"provider_id": "test", "transport": "api", "attempt_status": "available",
                 "available_period_ids": ["FY2027", "FY2028"], "available_metrics": ["eps", "revenue"],
                 "metric_diagnostics": [{"period_id": "FY2028", "metric": "eps", "status": "access_restricted",
                                         "reason": "The EPS row requires a subscription."}]}
        def build():
            return provider_matrix(["FY2028"], [audit], ["test", "skipped"], {}, {}, {}, {}, {}, {})
        rows = build()
        self.assertEqual(rows[0]["eps"]["status"], "access_restricted")
        self.assertEqual(rows[0]["revenue"]["status"], "unknown")
        self.assertEqual(rows[1]["eps"]["status"], "unknown")
        audit["metric_diagnostics"].append(dict(audit["metric_diagnostics"][0], status="not_returned"))
        self.assertEqual(build()[0]["eps"]["status"], "unknown")

    def test_website_note_requires_matching_bytes_identity_and_cutoff(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            directory = root / "StockValution" / "ISSUER"
            directory.mkdir(parents=True)
            path = directory / 'note.json'
            evidence = {"observed_at": "2026-01-02T12:00:00Z", "security_id": "NASDAQ:ISSUER:common",
                        "provider_id": "example", "annual_observations": [
                            {"fiscal_year": 2028, "issuer_period_end": "2028-08-31", "eps": None,
                             "reason": "No annual column or summary card.", "provider_year_label": None}]}
            path.write_text(json.dumps(evidence))
            doc = {"as_of": evidence["observed_at"], "data": {"security_id": evidence["security_id"],
                   "provider_audit": [{"provider_id": "example", "transport": "web", "attempt_status": "available"}],
                   "periods": [{"kind": "fiscal_year", "fiscal_year": 2028, "id": "FY2028", "end_date": "2028-08-31"}]},
                   "artifacts": [{"path": "note.json", "kind": "website_observations",
                                  "content_hash": hashlib.sha256(path.read_bytes()).hexdigest()}]}
            def notes():
                return _website_gaps(root, directory, directory / 'output.json', doc)
            self.assertEqual(list(notes()), [("example", "FY2028", "eps")])
            doc["as_of"] = "2026-01-01T12:00:00Z"
            self.assertEqual(notes(), {})
            doc["as_of"] = evidence["observed_at"]
            doc["data"]["security_id"] = "NASDAQ:OTHER:common"
            self.assertEqual(notes(), {})
            doc["data"]["security_id"] = evidence["security_id"]
            path.write_text(path.read_text() + "\n")
            self.assertEqual(notes(), {})

    def test_manual_urls_must_match_the_configured_website(self):
        valid = {"id": "vendor", "access_method": "manual_website", "setup_url": "https://www.example.org/",
                 "forecast_url": "https://example.org/us/{ticker_lower}", "credential_required": False}
        self.assertEqual(manual_pages([valid], "BRK.B", "NYSE:BRK.B:common")["vendor"]["publicPage"], "https://example.org/us/brk.b")
        for url in ("javascript:noop", "http://example.org/{ticker}", "https://other.org/{ticker}",
                    "https://name@example.org/{ticker}", "https://example.org/{unknown}"):
            with self.subTest(url=url):
                self.assertEqual(manual_pages([dict(valid, forecast_url=url)], "ABC", "NYSE:ABC:common"), {})
        self.assertEqual(manual_pages([valid], "ABC", "LSE:ABC:common"), {})
