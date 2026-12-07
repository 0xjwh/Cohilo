import hashlib
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from research_workspace.features.dashboard.domain.engine import create, refresh, verify_source
from research_workspace.features.dashboard.domain.server import refresh_many, tick
from research_workspace.features.dashboard.domain.store import Store, clock, stamp


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Store(Path(self.tmp.name) / "state.db")
        self.primary = "https://agency.example/overview"
        self.alternative = "https://publisher.example/inflation"
        self.pages = {}
        self.calls = []

    def page(self, url):
        self.calls.append(url)
        if url not in self.pages:
            raise ValueError("HTTP 404")
        html = self.pages[url]
        return dict(url=url, html=html, raw=html.encode(), fetched_at=stamp(clock()),
                    sha256=hashlib.sha256(html.encode()).hexdigest())

    def metric(self, sources=None, interval=None):
        return create(self.db, dict(kind="metric", title="Annual inflation", config={
            "anchor": "Annual inflation", "interval_minutes": interval, "unit": "%"},
            sources=sources or [{"url": self.primary}, {"url": self.alternative}]))

    def test_fallback_history_and_recovery(self):
        m = self.metric()
        self.pages[self.alternative] = "<p id='cpi'>Annual inflation: 3.1% (October 2026)</p>"
        m = refresh(self.db, m["id"], fetch=self.page)
        self.assertEqual((m["latest"]["source_type"], m["latest"]["value"], m["status"]), ("fallback", "3.1", "partial"))
        self.assertEqual(self.db.snapshot(m["latest"]["sha256"]).decode(), self.pages[self.alternative])
        self.pages.clear()
        failed = refresh(self.db, m["id"], fetch=self.page)
        self.assertEqual(failed["latest"], m["latest"])
        self.assertEqual(failed["status"], "error")
        log = self.db.history(m["id"])
        self.assertIsNone(log[0]["observation"])
        self.assertEqual([a["url"] for a in log[0]["attempts"]], [self.primary, self.alternative])
        self.pages[self.primary] = "<p>Annual inflation: 3.3% (November 2026)</p>"
        self.assertEqual(refresh(self.db, m["id"], fetch=self.page)["status"], "ok")

    def test_discovers_and_saves_working_link_only(self):
        m = self.metric([{"url": self.primary}])
        self.pages[self.primary] = "<article><a href='/figures'>Annual inflation data</a></article>"
        self.pages["https://agency.example/figures"] = "<div>Annual inflation: 2.3%</div>"
        m = refresh(self.db, m["id"], fetch=self.page)
        self.assertEqual(m["latest"]["source_type"], "discovered")
        self.assertEqual(m["sources"][1]["discovered_from"], self.primary)
        self.assertTrue(m["sources"][1]["selector"])
        self.pages[self.primary] = "<p>Moved</p>"
        self.assertEqual(refresh(self.db, m["id"], fetch=self.page)["latest"]["method"], "saved selector")

    def test_candidate_must_reproduce_value(self):
        m = self.metric([{"url": self.primary}])
        self.pages[self.alternative] = "<p>Unemployment rate 4%</p>"
        with self.assertRaises(ValueError):
            verify_source(self.db, m["id"], {"url": self.alternative}, self.page)
        self.assertEqual(len(self.db.get(m["id"])["sources"]), 1)
        self.pages[self.alternative] = "<p>Annual inflation 3.1%</p>"
        verify_source(self.db, m["id"], {"url": self.alternative}, self.page)
        self.assertEqual(refresh(self.db, m["id"], fetch=self.page)["latest"]["url"], self.alternative)

    def test_separate_earnings_sources_with_one_notification(self):
        cal, ir = "https://aurora.example/events", "https://aurora.example/results"
        m = create(self.db, dict(kind="earnings", title="Aurora Q2 FY2027", config={"company": "Aurora", "period": "Q2 FY2027"},
                                 sources=[{"url": cal, "role": "calendar"}, {"url": ir, "role": "results"}]))
        self.pages[cal] = "<p>Q2 FY2027 earnings release scheduled for May 14, 2027</p>"
        self.pages[ir] = "<p>No report available yet.</p>"
        initial = refresh(self.db, m["id"], fetch=self.page)
        self.assertEqual(initial["latest"]["event_at"], "2027-05-14")
        self.assertIsNone(initial["latest"]["report_url"])
        self.assertEqual(self.db.board()["notifications"], [])
        self.pages[ir] = "<a href='/q2-results.pdf'>Aurora Q2 FY2027 financial results</a>"
        def probe(url):
            return {"kind": "pdf", "url": url, "fetched_at": stamp(clock()), "media_type": "application/pdf"}
        m = refresh(self.db, m["id"], fetch=self.page, probe=probe)
        proof = m["latest"]["evidence"]
        self.assertEqual(proof["event_at"]["url"], cal)
        self.assertEqual(proof["report_url"]["url"], ir)
        self.assertIn("May 14", proof["event_at"]["excerpt"])
        refresh(self.db, m["id"], fetch=self.page, probe=probe)
        notices = self.db.board()["notifications"]
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["report_url"], "https://aurora.example/q2-results.pdf")
        self.db.read_notice(notices[0]["id"])
        self.assertTrue(self.db.board()["notifications"][0]["read"])

    def test_persistent_layout_schedule_and_overlapping_checks(self):
        m = self.metric()
        token, _ = self.db.claim(m["id"])
        try:
            self.assertEqual(refresh(self.db, m["id"], fetch=self.page)["status"], "skipped")
            self.db.move(m["id"], 37, 320)
            self.db.schedule(m["id"], 15)
        finally:
            self.db.release(m["id"], token)
        m = Store(self.db.path).get(m["id"])
        self.assertEqual(m["position"], {"x": 37, "y": 320})
        self.assertEqual(m["config"]["interval_minutes"], 15)
        with patch("research_workspace.features.dashboard.domain.server.refresh") as call:
            self.assertEqual(tick(self.db), [])
            call.assert_not_called()
        self.db.schedule(m["id"], None)
        self.assertIsNone(self.db.get(m["id"])["next_due"])

    def test_full_and_due_only_choose_the_correct_watches(self):
        manual = self.metric()
        timed = self.metric(interval=10)
        self.pages[self.primary] = "<p>Annual inflation 2.3%</p>"
        def local(store, key, due_only=False):
            return refresh(store, key, due_only, self.page)
        with patch("research_workspace.features.dashboard.domain.server.refresh", local):
            self.assertEqual([m["id"] for m in tick(self.db)], [timed["id"]])
            self.assertEqual(len(refresh_many(self.db, [manual["id"], timed["id"]])), 2)
            self.assertEqual(tick(self.db), [])
        self.assertEqual(len(self.db.history(manual["id"])), 1)

    def test_due_alert_survives_restart_without_duplication(self):
        url = "https://aurora.example/events"
        m = create(self.db, dict(kind="earnings", title="Aurora earnings", config={"company": "Aurora", "period": "Q2 FY2027"},
                                 sources=[{"url": url, "role": "calendar"}]))
        self.pages[url] = "<p>Q2 FY2027 earnings release scheduled for May 14, 2027 at 2:30 PM UTC</p>"
        refresh(self.db, m["id"], fetch=self.page)
        from datetime import datetime, timezone
        due = datetime(2027, 5, 14, 14, 30, tzinfo=timezone.utc)
        self.db.check_calendar(due - timedelta(seconds=1))
        self.assertFalse(self.db.board()["notifications"])
        self.db.check_calendar(due)
        Store(self.db.path).check_calendar(due)
        self.assertEqual(len(self.db.board()["notifications"]), 1)

    def test_old_fallback_does_not_replace_more_recent_observation(self):
        watch = self.metric()
        self.pages[self.primary] = "<p>Annual inflation: 4.2% (October 2026)</p>"
        refresh(self.db, watch["id"], fetch=self.page)
        del self.pages[self.primary]
        self.pages[self.alternative] = "<p>Annual inflation: 2.8% (September 2026)</p>"
        failed = refresh(self.db, watch["id"], fetch=self.page)
        self.assertEqual(failed["status"], "error")
        self.assertEqual(failed["latest"]["period"], "October 2026")
        self.assertTrue(any("predates" in s for s in failed["issues"]))

    def test_discovers_explicitly_named_external_publisher(self):
        m = self.metric([{"url": self.primary}])
        self.pages[self.primary] = '<a href="' + self.alternative + '">Annual inflation at the statistical office</a>'
        self.pages[self.alternative] = "<p>Annual inflation: 3.1% (October 2026)</p>"
        result = refresh(self.db, m["id"], fetch=self.page)
        self.assertEqual(result["latest"]["url"], self.alternative)
        self.assertEqual(result["sources"][-1]["discovered_from"], self.primary)

    def test_calendar_precision_and_conflicting_times(self):
        a, b = "https://aurora.example/calendar", "https://aurora.example/news"
        m = create(self.db, dict(kind="earnings", title="Aurora Q2", config={"company":"Aurora", "period":"Q2 FY2027"},
                                 sources=[{"url": a, "role": "calendar"}, {"url": b, "role": "calendar"}]))
        self.pages[a] = "<p>Q2 FY2027 earnings release scheduled for May 14, 2027</p>"
        self.pages[b] = "<p>Q2 FY2027 earnings release scheduled for May 14, 2027 at 2:00 PM UTC</p>"
        m = refresh(self.db, m["id"], fetch=self.page)
        self.assertTrue(m["latest"]["event_at"].startswith("2027-05-14T14:00"))
        self.pages[a] = "<p>Q2 FY2027 earnings release scheduled for May 14, 2027 at 4:00 PM UTC</p>"
        m = refresh(self.db, m["id"], fetch=self.page)
        self.assertEqual(m["status"], "partial")
        self.assertFalse(m["latest"]["current_event_confirmed"])
        from datetime import datetime, timezone
        self.db.check_calendar(datetime(2027, 5, 15, tzinfo=timezone.utc))
        self.assertEqual(self.db.board()["notifications"], [])
