"""Exercise the five-year check with fictional provider evidence and no credentials."""
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from research_workspace.features.valuation.tools import check_forecast_coverage as coverage
from research_workspace.features.valuation.tools import fetch_provider_data as fetch

PERIODS = {
    year: date(year, 8, 31) for year in range(2027, 2032)
}


class FmpSampleChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sample = self.root / "annual.json"
        self.context_file = self.root / "vendor-context.json"
        self.rows = [
            {"symbol": "MU", "date": end.isoformat(), "revenueAvg": 1000,
             "epsAvg": -2, "numAnalystsRevenue": 3, "numAnalystsEps": 1}
            for end in PERIODS.values()
        ]
        self.context = {
            "endpoint": "/stable/analyst-estimates", "symbol": "MU", "exchange": "NASDAQ",
            "period": "annual", "currency": "USD", "revenue_unit": "currency",
            "eps_unit": "currency_per_share", "eps_basis": "adjusted", "as_of": "2026-11-15",
        }

    def save_evidence(self):
        self.sample.write_text(json.dumps(self.rows))
        self.context["sample_sha256"] = fetch.sha(self.sample.read_bytes())
        self.context_file.write_text(json.dumps(self.context))

    def run_check(self, include_context=True):
        output = self.root / "coverage.json"
        command = [
            sys.executable, "-m", "research_workspace.features.valuation.tools.check_forecast_coverage",
            "--symbol", "MU", "--exchange", "NASDAQ", "--first-year", "2027",
            "--as-of", "2026-11-16", "--period-ends", *map(str, PERIODS.values()),
            "--fmp-sample", str(self.sample), "--output", str(output),
        ]
        if include_context:
            command.extend(("--fmp-context", str(self.context_file)))
        completed = subprocess.run(command, capture_output=True, text=True)
        self.assertIn(completed.returncode, (0, 1), completed.stderr)
        return completed.returncode, json.loads(output.read_bytes())["providers"][0]

    def test_bare_data_distinguishes_numeric_presence_from_verified_coverage(self):
        self.save_evidence()
        code, result = self.run_check(include_context=False)
        self.assertEqual((code, result["provider"], result["numeric_cells_present"]), (1, "fmp", 10))
        self.assertFalse(result["all_required_cells_present"])

    def test_documented_sample_passes_and_preserves_evidence(self):
        self.save_evidence()
        code, result = self.run_check()
        self.assertEqual(code, 0)
        self.assertTrue(result["all_required_cells_present"])
        self.assertEqual(len(result["single_contributor_cells"]), 5)
        self.assertEqual({ref["sha256"] for ref in result["evidence"]},
                         {fetch.sha(p.read_bytes()) for p in (self.sample, self.context_file)})

    def test_changed_sample_cannot_reuse_metadata(self):
        self.save_evidence()
        self.rows[-1]["epsAvg"] = 4
        self.sample.write_text(json.dumps(self.rows))
        code, result = self.run_check()
        self.assertEqual((code, result["all_required_cells_present"]), (1, False))

    def test_omitted_fifth_year_eps_is_named(self):
        self.rows[-1]["epsAvg"] = None
        self.save_evidence()
        code, result = self.run_check()
        self.assertEqual((code, result["numeric_cells_present"]), (1, 9))
        self.assertEqual([(c["fiscal_year"], c["metric"]) for c in result["missing_or_unverified"]],
                         [(2031, "eps")])

    def test_duplicate_and_unmatched_periods_fail(self):
        self.rows[-1]["date"] = "2031-09-30"
        self.rows.append(dict(self.rows[0]))
        self.save_evidence()
        code, result = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual({c["fiscal_year"] for c in result["missing_or_unverified"]}, {2027, 2031})

    def test_wrong_company_and_quarterly_row_never_qualify(self):
        self.rows[0]["symbol"] = "AAPL"
        self.rows[-1]["period"] = "Q4"
        self.save_evidence()
        code, result = self.run_check()
        self.assertEqual(code, 1)
        missing = {c["fiscal_year"] for c in result["missing_or_unverified"]}
        self.assertTrue({2027, 2031}.issubset(missing))


class ForecastCoverageChecks(unittest.TestCase):
    def test_fiscal_request_authenticates_in_header_and_reuses_daily_cache(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(fetch.request, "build_opener") as opener:
            response = MagicMock(status=200, headers={})
            response.read.return_value = b'{"data":[]}'
            opener.return_value.open.return_value.__enter__.return_value = response
            root = Path(directory)
            key = "fictional-test-key"
            options = {"fiscal_exchange": "NASDAQ"}
            first_path, first = fetch.run("MU", root, {"fiscal_ai": key}, ["fiscal_ai"], **options)
            _, second = fetch.run("MU", root, {"fiscal_ai": key}, ["fiscal_ai"], **options)
            self.assertEqual((first["network_requests"], second["cache_hits"]), (1, 1))
            opener.return_value.open.assert_called_once()
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, f"{fetch.FISCAL_STREET_URL}?ticker=MU&exchange=NASDAQ")
            self.assertEqual(req.get_header("X-api-key"), key)
            self.assertNotIn(key, first_path.read_text())
            cutoff = datetime.now(timezone.utc)
            payload, refs, issue, _ = coverage.fiscal_response(first_path, root, "MU", "NASDAQ", cutoff)
            self.assertEqual((payload, len(refs), issue), ({"data": []}, 2, None))
            (root / first["requests"][0]["response_path"]).write_text("{}")
            with self.assertRaisesRegex(ValueError, "does not match"):
                coverage.fiscal_response(first_path, root, "MU", "NASDAQ", cutoff)

    def test_fiscal_checks_actual_years_not_quarters_or_unmatched_provider_dates(self):
        estimate = {"mean": 0, "numEstimates": 1, "asOf": None}
        data = [
            {"fiscalYear": year, "reportDate": end.isoformat(), "periodId": f"annual-{year}",
             "periodType": "Annual", "metricsValues": {"analyst_revenue": estimate, "analyst_eps": estimate}}
            for year, end in PERIODS.items()
        ]
        data[3].update(fiscalYear=None, periodId=None)
        data[4]["periodType"] = "Quarterly"
        cutoff = datetime(2026, 11, 30, tzinfo=timezone.utc)
        payload = {"companyKey": "NASDAQ_MU", "currency": "USD", "epsBasis": "adjusted",
                   "source": "analyst_consensus", "vendor": "Zacks", "data": data}
        rows, issue = coverage.fiscal_rows(payload, "NASDAQ_MU", "USD", cutoff, "2026-11-29T19:00:00Z")
        report = coverage.assess("fiscal_ai", "Zacks", "cached_api_run", rows, [], PERIODS, cutoff, issue)
        self.assertFalse(report["all_required_cells_present"])
        self.assertEqual(len(report["unmapped_annual_cells"]), 2)
        self.assertEqual(len(report["single_contributor_cells"]), 6)
        self.assertEqual({cell["fiscal_year"] for cell in report["missing_or_unverified"]}, {2030, 2031})
        self.assertEqual({cell["date_kind"] for cell in report["cells"] if cell["status"] == "present"},
                         {"api_observation"})
        payload["source"] = "model"
        self.assertEqual(coverage.fiscal_rows(payload, "NASDAQ_MU", "USD", cutoff)[1], "street_source_unverified")

    def test_visible_alpha_cli_saves_complete_and_later_mixed_basis_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "visible-sample.csv"
            output = root / "coverage.json"
            fields = sorted(coverage.CSV_FIELDS)
            rows = [
                {"company_key": "NASDAQ_MU", "currency": "USD", "period_type": "annual",
                 "fiscal_year": year, "period_end": period_end, "metric": metric, "value": "10",
                 "unit": "currency" if metric == "revenue" else "currency_per_share",
                 "basis": "revenue" if metric == "revenue" else "adjusted",
                 "analyst_count": 2, "as_of": "2026-11-15"}
                for year, period_end in PERIODS.items() for metric in coverage.METRICS
            ]
            command = [
                sys.executable, "-m", "research_workspace.features.valuation.tools.check_forecast_coverage",
                "--symbol", "MU", "--exchange", "NASDAQ", "--first-year", "2027",
                "--as-of", "2026-11-16", "--period-ends", *map(str, PERIODS.values()),
                "--visible-alpha-csv", str(source),
            ]
            for index, expected_status in enumerate((0, 1)):
                if index:
                    rows[-1]["basis"] = "gaap"
                    output = root / "mixed-coverage.json"
                with source.open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(rows)
                completed = subprocess.run([*command, "--output", str(output)], capture_output=True, text=True)
                self.assertEqual(completed.returncode, expected_status, completed.stderr)
                result = json.loads(output.read_bytes())["providers"][0]
                self.assertEqual(result["all_required_cells_present"], not index)
                self.assertEqual(result["issues"], ["mixed_eps_bases_across_years"] if index else [])
                self.assertEqual(result["evidence"][0]["sha256"], fetch.sha(source.read_bytes()))


if __name__ == "__main__":
    unittest.main()
