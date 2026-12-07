"""Exercise persistence, lifecycle checks, stale results and local HTTP boundaries."""

import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research_workspace.features.trading.domain.coaching import analyze
from research_workspace.features.trading.domain.model import ConflictError, DEFAULT_RULES, ValidationError, fingerprint
from research_workspace.features.trading.domain.server import routes_for
from research_workspace.features.trading.domain.store import Store


def sample(**edits):
    return {"symbol": "BTC/USD", "direction": "long", "status": "planned", "entry_price": 100,
            "entry_time": "2026-01-01T12:00", "stop_loss": 95, "take_profit": 110,
            "risk_fraction": .01, "leverage_cap": 10, "commission": 0, **edits}


class Request:
    def __init__(self, method="GET", payload=None, headers=None):
        raw = json.dumps(payload).encode() if payload is not None else b""
        self.command = method
        self.headers = {"Host": "127.0.0.1:8790", "Content-Type": "application/json", "Content-Length": str(len(raw)), **(headers or {})}
        self.server = SimpleNamespace(server_port=8790)
        self.wfile = BytesIO()
        self.rfile = BytesIO(raw)
        self.response_headers = {}
    def send_response(self, status): self.status = status
    def send_header(self, key, value): self.response_headers[key] = value
    def end_headers(self): pass


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)

    def test_lifecycle_persists_and_close_requires_exit(self):
        saved = self.store.save_trade(sample())
        self.assertEqual(Store(self.temp.name).get(saved["id"])[0]["status"], "planned")
        with self.assertRaises(ValidationError):
            self.store.save_trade({**saved, "status": "closed"}, saved["revision"])
        opened = self.store.save_trade({**saved, "status": "open"}, saved["revision"])
        self.assertEqual(opened["sizing_balance"], 10000)
        closed = self.store.save_trade({**opened, "status": "closed", "exit_price": 110, "exit_time": "2026-01-02T12:00"}, opened["revision"])
        self.assertEqual(closed["calculations"]["net_pnl"], 200)
        self.assertEqual(closed["analysis"]["kind"], "review")
        self.assertTrue(list((Path(self.temp.name) / "history").glob("*.json")))

    def test_stale_saves_and_reviews_cannot_overwrite(self):
        saved = self.store.save_trade(sample())
        trade, rules = self.store.get(saved["id"])
        review = {"content": "Test response", "fingerprint": fingerprint(trade, rules)}
        self.store.save_trade({**saved, "thesis": "New thesis"}, saved["revision"])
        with self.assertRaises(ConflictError): self.store.save_trade(saved, saved["revision"])
        with self.assertRaises(ConflictError): self.store.save_analysis(saved["id"], review=review)

    def test_rule_changes_update_checks_mark_agent_stale_and_preserve_historical_size(self):
        saved = self.store.save_trade(sample(status="open"))
        trade, rules = self.store.get(saved["id"])
        review = {"content": "Test response", "fingerprint": fingerprint(trade, rules)}
        self.store.save_analysis(saved["id"], review=review)
        self.store.save_rules({"starting_balance": 50000, "minimum_reward_risk": 3}, rules["revision"])
        result = self.store.state()["trades"][0]
        self.assertFalse(result["analysis_stale"])
        self.assertTrue(any(c["id"] == "target" and c["status"] == "fail" for c in result["analysis"]["checks"]))
        self.assertTrue(result["agent_reviews"][0]["stale"])
        self.assertEqual(result["calculations"]["position_size"], saved["calculations"]["position_size"])
        self.assertEqual(self.store.preview(result)["calculations"]["position_size"], saved["calculations"]["position_size"])

    def test_preview_and_incomplete_draft_do_not_persist(self):
        result = self.store.preview(sample(entry_price=None, entry_time=None))
        self.assertIsNone(result["calculations"]["position_size"])
        self.assertTrue(any(c["id"] == "entry" and c["status"] == "missing" for c in result["analysis"]["checks"]))
        self.assertEqual(self.store.state()["trades"], [])
        self.assertFalse(self.store.path.exists())

    def test_short_direction_and_invalid_levels_are_flagged(self):
        check = analyze(sample(direction="short"), DEFAULT_RULES)
        self.assertTrue(any(c["id"] == "stop" and c["status"] == "fail" for c in check["checks"]))
        self.assertTrue(any(c["id"] == "target" and c["status"] == "fail" for c in check["checks"]))

    def test_rule_arrays_validate_and_persist(self):
        updated = self.store.save_rules({"strategies": ["A", "A", "B"]}, 1)
        self.assertEqual(updated["strategies"], ["A", "B"])
        with self.assertRaises(ValidationError): self.store.save_rules({"patterns": [""]}, updated["revision"])

    def test_nonfinite_values_and_incompatible_times_rejected(self):
        for fields in ({"entry_price": float("inf")}, {"risk_fraction": float("nan")}, {"commission": -1}, {"direction": "flat"}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError): self.store.save_trade(sample(**fields))


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.routes = routes_for(data_dir=self.temp.name)

    def call(self, path, method="GET", payload=None, headers=None):
        req = Request(method, payload, headers)
        with patch("research_workspace.features.trading.domain.server.agent_available", return_value=False):
            self.routes(req, path, {})
        return req, json.loads(req.wfile.getvalue()) if req.wfile.getvalue() else None

    def test_same_origin_json_only_and_explicit_paths(self):
        for headers in ({"Host": "evil.test"}, {"Origin": "https://evil.test"}, {"Sec-Fetch-Site": "cross-site"}):
            req, _ = self.call("/api/state", headers=headers)
            self.assertEqual(req.status, 403)
        req, _ = self.call("/api/trades", "POST", {"trade": sample()}, {"Content-Type": "text/plain"})
        self.assertEqual(req.status, 415)
        req, _ = self.call("/data/trading/journal.json")
        self.assertEqual(req.status, 404)

    def test_request_size_and_head(self):
        req, _ = self.call("/api/trades", "POST", {}, {"Content-Length": "9999999"})
        self.assertEqual(req.status, 400)
        req, data = self.call("/api/state", "HEAD")
        self.assertEqual(req.status, 200)
        self.assertIsNone(data)
        self.assertGreater(int(req.response_headers["Content-Length"]), 0)

    def test_preview_is_local_and_agent_requires_destination_consent(self):
        req, response = self.call("/api/preview", "POST", {"trade": sample()})
        self.assertEqual(req.status, 200)
        self.assertEqual(response["analysis"]["method"], "rule-based")
        _, saved = self.call("/api/trades", "POST", {"trade": sample()})
        with patch("research_workspace.features.trading.domain.server.agent_review") as agent:
            req, body = self.call("/api/agent-review", "POST", {"id": saved["trade"]["id"]})
            self.assertEqual(req.status, 400)
            agent.assert_not_called()


if __name__ == "__main__": unittest.main()
