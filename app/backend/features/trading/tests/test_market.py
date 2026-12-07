"""Chart-source boundary, provenance and no-network-on-read tests."""

from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research_workspace.features.trading.domain.market import get_chart


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.trade = {"symbol": "BTC/USD", "status": "closed", "entry_time": "2026-01-26T11:00:00", "exit_time": "2026-01-29T13:00:00"}
        self.timestamp = int(datetime(2026, 1, 26, tzinfo=timezone.utc).timestamp())
        self.raw = json.dumps([[self.timestamp, 90, 110, 100, 105, 10]]).encode()

    def chart(self, **kwargs):
        return get_chart(self.trade, data_dir=self.tmp.name, **kwargs)

    def test_empty_get_never_fetches(self):
        with patch("research_workspace.features.trading.domain.market._fetch") as fetch:
            result = self.chart()
        fetch.assert_not_called()
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("Refresh", result["issues"][0])

    def test_refresh_persists_evidence_get_reuses_and_repeated_refresh_reuses(self):
        with patch("research_workspace.features.trading.domain.market._fetch", return_value=self.raw) as fetch:
            result = self.chart(refresh=True)
            read = self.chart()
            repeated = self.chart(refresh=True)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(result["bars"], read["bars"])
        self.assertEqual(result["source"], repeated["source"])
        self.assertEqual(read["bars"][0], {"time": "2026-01-26", "low": 90, "high": 110, "open": 100, "close": 105, "volume": 10})
        raw_path = Path(self.tmp.name) / "market-cache" / (result["source"]["sha256"] + ".raw.json")
        self.assertEqual(raw_path.read_bytes(), self.raw)
        self.assertTrue(any("Missing daily candles" in issue for issue in result["issues"]))

    def test_corrupt_original_is_not_presented(self):
        with patch("research_workspace.features.trading.domain.market._fetch", return_value=self.raw):
            result = self.chart(refresh=True)
        evidence = Path(self.tmp.name) / "market-cache" / (result["source"]["sha256"] + ".raw.json")
        evidence.write_bytes(b"tampered")
        with patch("research_workspace.features.trading.domain.market._fetch") as fetch:
            result = self.chart()
        fetch.assert_not_called()
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["bars"], [])

    def test_failure_is_saved_and_same_day_not_duplicated(self):
        with patch("research_workspace.features.trading.domain.market._fetch", side_effect=OSError("test unavailable")) as fetch:
            first = self.chart(refresh=True)
            second = self.chart(refresh=True)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(first, second)
        self.assertIn("test unavailable", first["issues"][0])

    def test_rejects_noncrypto_urls_and_invalid_candle_without_request(self):
        for symbol in ("AAPL", "../../secret", "https://foreign.test/BTC-USD"):
            self.trade["symbol"] = symbol
            with patch("research_workspace.features.trading.domain.market._fetch") as fetch:
                result = self.chart(refresh=True)
            fetch.assert_not_called()
            self.assertEqual(result["status"], "unavailable")
        self.trade["symbol"] = "BTC/USD"
        invalid = json.dumps([[self.timestamp, 90, 95, 100, 105, 10]]).encode()
        with patch("research_workspace.features.trading.domain.market._fetch", return_value=invalid):
            result = self.chart(refresh=True)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("inconsistent", result["issues"][0])

    def test_dates_and_window_limits(self):
        with patch("research_workspace.features.trading.domain.market._fetch") as fetch:
            self.assertEqual(self.chart(before_days=-1, refresh=True)["status"], "unavailable")
            self.assertEqual(self.chart(before_days=True, refresh=True)["status"], "unavailable")
            self.trade["exit_time"] = "2026-01-20"
            self.assertIn("before", self.chart(refresh=True)["issues"][0])
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
