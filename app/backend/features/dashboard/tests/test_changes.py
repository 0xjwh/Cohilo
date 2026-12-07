import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from research_workspace.features.dashboard.domain.changes import numeric_changes
from research_workspace.features.dashboard.domain.engine import configurations, create, refresh, save_configuration, verify_source
from research_workspace.features.dashboard.domain.store import Store


class ChangeHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / "board.sqlite3")
        self.url = "https://agency.example/releases"
        self.fallback = "https://publisher.example/figures"
        self.pages = {}
        self.spec = dict(kind="metric", title="Annual inflation", config={"anchor": "Annual inflation"},
                         sources=[{"url": self.url}])

    def fetch(self, url):
        if url not in self.pages:
            raise ValueError("Unavailable")
        raw = self.pages[url].encode()
        return dict(url=url, raw=raw, html=raw.decode(), fetched_at="2026-11-30T12:00:00Z",
                    sha256=hashlib.sha256(raw).hexdigest())

    def set_price(self, value, period, url=None):
        self.pages[url or self.url] = f"<p id='inflation'>Annual inflation {value}% in {period}</p>"

    def test_verified_history_survives_restart_with_both_sources_and_reversions(self):
        self.set_price("2.500", "August 2026")
        watch = save_configuration(self.db, self.spec, fetch=self.fetch)
        key = watch["id"]
        self.set_price("2.50", "September 2026")
        refresh(self.db, key, fetch=self.fetch)
        self.set_price("9", "September 2026", self.fallback)
        verify_source(self.db, key, {"url": self.fallback}, fetch=self.fetch)
        self.pages.clear()
        refresh(self.db, key, fetch=self.fetch)
        self.set_price("2.7", "September 2026", self.fallback)
        refresh(self.db, key, fetch=self.fetch)
        self.set_price("2.5", "October 2026")
        refresh(self.db, key, fetch=self.fetch)
        db = Store(self.db.path)
        changes = db.changes(key)
        self.assertEqual([r["kind"] for r in changes], ["change", "change", "initial"])
        self.assertEqual([r["current"]["value"] for r in changes], ["2.5", "2.7", "2.500"])
        self.assertEqual(changes[1]["previous"]["value"], "2.50")
        self.assertEqual(changes[1]["previous"]["period"], "September 2026")
        self.assertEqual(changes[1]["previous"]["url"], self.url)
        self.assertEqual(changes[1]["current"]["url"], self.fallback)
        self.assertEqual(changes[0]["previous"], changes[1]["current"])
        self.assertIsNone(changes[2]["previous"])
        old_evidence = db.snapshot(changes[1]["current"]["sha256"]).decode()
        self.assertIn(changes[1]["current"]["value"], old_evidence)
        self.assertEqual(len(db.history(key)), 6)

    def test_timer_and_title_edits_remain_comparable_and_repurposed_watch_restarts(self):
        self.set_price("2.50", "September 2026")
        m = save_configuration(self.db, self.spec, fetch=self.fetch)
        conf = configurations(self.db)[0]
        spec = conf["definition"]
        spec["title"] = "UK annual inflation"
        spec["config"]["interval_minutes"] = 60
        self.set_price("2.7", "September 2026")
        save_configuration(self.db, spec, key=m["id"], revision=conf["revision"], fetch=self.fetch)
        conf = configurations(self.db)[0]
        spec = conf["definition"]
        spec["config"]["anchor"] = "Monthly inflation"
        self.pages[self.url] = "<p id='inflation'>Monthly inflation 0.5% in September 2026</p>"
        save_configuration(self.db, spec, key=m["id"], revision=conf["revision"], fetch=self.fetch)
        history = self.db.changes(m["id"])
        self.assertEqual([r["kind"] for r in history], ["new_series", "change", "initial"])
        self.assertIsNone(history[0]["previous"])

    def test_existing_unversioned_refresh_rows_ties_and_unit_comparison(self):
        key = create(self.db, self.spec)["id"]
        examples = [
            ("−1,000.500", "USD", "a"), ("-1000.5000", "$", "b"),
            ("−1.0005", "thousand USD", "c"), ("-0.0010005000", "million $", "d"),
            ("−1,000.500000000000000000000000000000001", "USD", "e"), ("12.5", "EUR", "f"),
        ]
        with self.db.connection(True) as db:
            for value, unit, label in examples:
                obs = dict(value=value, unit=unit, url=self.url, excerpt=label)
                record = dict(at="2026-01-10T12:00:00Z", status="ok", observation=obs)
                db.execute("INSERT INTO history(monitor_id,body) VALUES(?,?)", (key, json.dumps(record)))
        readings = self.db.changes(key)
        self.assertEqual([r["kind"] for r in readings], ["new_series", "change", "initial"])
        self.assertEqual(readings[1]["previous"]["excerpt"], "d")
        self.assertEqual(readings[1]["current"]["excerpt"], "e")
        self.assertEqual(len(self.db.history(key)), 6)

    def test_switch_to_earnings_and_back_and_unusable_records(self):
        def result(at, observation):
            return dict(at=at, status="ok", observation=observation)
        entries = [
            result("a", {"value": 0}), result("b", {"value": "n/a"}),
            result("c", {"value": "0.0"}), result("d", {"report_url": None, "event_at": None}),
            result("e", {"value": 0}), result("f", {"value": 1}),
        ]
        self.assertEqual([c["kind"] for c in numeric_changes(entries)], ["change", "new_series", "initial"])
        self.assertEqual(numeric_changes(entries)[0]["previous_at"], "e")
        self.assertEqual(numeric_changes(entries[3:4]), [])
        with self.assertRaises(KeyError):
            self.db.changes("missing")
