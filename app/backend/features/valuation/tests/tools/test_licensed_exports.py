"""Exercise website export selection with fictional offline evidence."""
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from research_workspace.features.valuation.tools import check_forecast_coverage as coverage


class LicensedExportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.profile = self.root / "providers.json"
        self.csv_file = self.root / "vendor.csv"
        self.periods = {year: date(year, 6, 30) for year in range(2025, 2030)}
        self.cutoff = datetime(2024, 7, 1, tzinfo=timezone.utc)
        self.rows = [
            dict(company_key="TEST_FICT", currency="USD", period_type="annual", fiscal_year=year,
                 period_end=end, metric=metric, value="0.00" if metric == "eps" else "75.20",
                 unit="currency_per_share" if metric == "eps" else "currency",
                 basis="gaap" if metric == "eps" else "revenue", analyst_count=3, as_of="2024-06-01")
            for year, end in self.periods.items() for metric in coverage.METRICS
        ]
        self.sample = dict(original_path="vendor.csv", csv_path="vendor.csv",
                           permission_reference="Fictional publisher authorizes private local storage and use.")
        self.provider = dict(id="fictional", enabled=True, services=["forecastService"], licensed_sample=self.sample)

    def write_csv(self):
        with self.csv_file.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=sorted(coverage.CSV_FIELDS))
            writer.writeheader()
            writer.writerows(self.rows)

    def assess(self):
        return coverage.licensed_sample_assessment(
            self.provider, self.profile, "TEST_FICT", "USD", self.periods, self.cutoff)

    def test_profile_cli_selects_permitted_files_and_preserves_cells(self):
        self.write_csv()
        self.profile.write_text(json.dumps({"providers": [
            self.provider, {**self.provider, "id": "disabled", "enabled": False},
            {**self.provider, "id": "not_supplied", "licensed_sample": None},
            {"id": "api_only", "enabled": True, "services": ["forecastService"]},
        ]}))
        output = self.root / "coverage.json"
        completed = subprocess.run([
            sys.executable, "-m", "research_workspace.features.valuation.tools.check_forecast_coverage",
            "--symbol", "FICT", "--exchange", "TEST", "--first-year", "2025",
            "--as-of", "2024-07-01", "--period-ends", *map(str, self.periods.values()),
            "--provider-profile", str(self.profile), "--output", str(output),
        ], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(output.read_text())
        self.assertEqual(result["export_profile"]["sha256"], coverage.sha(self.profile.read_bytes()))
        passed, unavailable = result["providers"]
        self.assertEqual((passed["provider"], passed["all_required_cells_present"]), ("fictional", True))
        self.assertEqual(len(passed["evidence"]), 1)
        self.assertEqual(passed["permission_reference"], self.sample["permission_reference"])
        self.assertEqual((passed["cells"][1]["value"], passed["cells"][1]["status"]), ("0.00", "present"))
        self.assertEqual(unavailable["issues"], ["licensed_sample_not_supplied"])

    def test_changed_original_or_missing_fifth_year_fails(self):
        original = self.root / "export.txt"
        original.write_text("Fictional publisher data")
        self.rows.pop()
        self.write_csv()
        self.sample.update(original_path=original.name, mapped_from_sha256=coverage.sha(original.read_bytes()))
        result = self.assess()
        self.assertEqual([ref["role"] for ref in result["evidence"]], ["original_vendor_file", "mapped_csv"])
        self.assertEqual([(x["fiscal_year"], x["metric"]) for x in result["missing_or_unverified"]], [(2029, "eps")])
        original.write_text("Revised fictional publisher data")
        self.assertEqual(self.assess()["issues"], ["mapped_csv_original_hash_unverified"])

    def test_missing_permission_and_hidden_target_are_rejected_before_reading(self):
        hidden_file = self.root / ".env.local"
        hidden_file.touch()
        self.csv_file.symlink_to(hidden_file)
        with patch.object(coverage, "read_evidence", side_effect=AssertionError("unexpected file read")):
            self.sample["permission_reference"] = ""
            self.assertEqual(self.assess()["issues"], ["private_import_permission_not_documented"])
            self.sample["permission_reference"] = "Fictional grant"
            self.assertEqual(self.assess()["issues"], ["hidden_evidence_path"])


if __name__ == "__main__":
    unittest.main()
