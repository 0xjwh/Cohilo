import copy
import hashlib
import tempfile
import unittest
from pathlib import Path

from research_workspace.features.dashboard.domain.engine import (ConfigurationConflict, ValidationError, configurations, create,
                              refresh, save_configuration, verify_source)
from research_workspace.features.dashboard.domain.store import Store


class ConfigurationTests(unittest.TestCase):
    primary = "https://atlas.example/current"
    fallback = "https://secondary.example/data"
    now = "2026-11-30T12:40:00+00:00"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "board.sqlite")
        self.pages = {self.primary: '<p id="headline">Annual CPI 3.1% (October 2026)</p>',
                      self.fallback: '<p id="rate">Annual CPI 3.1% (October 2026)</p>'}
        self.calls = []
        self.spec = {"kind": "metric", "title": "Annual CPI", "config": {"anchor": "Annual CPI", "unit": "%"},
                     "sources": [{"url": self.primary}, {"url": self.fallback}]}

    def fetch(self, url):
        self.calls.append(url)
        if url not in self.pages:
            raise ValueError("HTTP 404")
        raw = self.pages[url].encode()
        return {"url": url, "html": self.pages[url], "raw": raw, "fetched_at": self.now,
                "sha256": hashlib.sha256(raw).hexdigest()}

    def save(self, spec=None, key=None, revision=None, **kwargs):
        return save_configuration(self.store, self.spec if spec is None else spec, key, revision,
                                  fetch=kwargs.pop("fetch", self.fetch), **kwargs)

    def config(self):
        return configurations(self.store)[0]

    def test_create_learns_all_sources_and_persists_provenance(self):
        saved = self.save()
        self.assertEqual(self.calls, [self.primary, self.fallback])
        config = self.config()
        checks = config["validation"]["checks"]
        self.assertEqual(config["definition"]["sources"][1]["selector"], "#rate")
        self.assertEqual([c["source_type"] for c in checks], ["primary", "fallback"])
        for c in checks:
            obs = c["observation"]
            self.assertEqual(self.store.snapshot(obs["sha256"]).decode(), self.pages[c["url"]])
        self.assertEqual(saved["latest"]["url"], self.primary)
        history = self.store.history(saved["id"])[0]
        self.assertEqual(history["definition"], config["definition"])
        self.assertEqual(history["revision"], config["revision"])
        revision = config["revision"]
        definition = config["definition"]
        definition["title"] = "Headline CPI"
        definition["config"]["interval_minutes"] = 60
        self.store.move(saved["id"], 150, 30)
        updated = self.save(definition, saved["id"], revision)
        self.assertEqual(updated["position"], {"x":150, "y":30})
        self.assertTrue(updated["next_due"])
        self.assertNotEqual(self.config()["revision"], revision)

    def test_page_title_round_trip_and_refresh_guard_rejection(self):
        self.spec["config"] = {"anchor": "Price"}
        self.spec["sources"] = [{"url": self.primary, "page_title": "Acme Printer"}]
        self.pages[self.primary] = "<h1>Acme printer</h1><p id='price'>Price $120 October 2026</p>"
        saved = self.save()
        config = self.config()
        self.assertEqual(config["definition"]["sources"][0]["page_title"], "Acme Printer")
        self.pages[self.primary] = "<h1>Atlas Printer</h1><p id='price'>Price $90 September 2026</p><a href='/price'>Price</a>"
        self.pages["https://atlas.example/price"] = "<h1>Other Printer</h1><p>Price $65</p>"
        failed = refresh(self.store, saved["id"], fetch=self.fetch)
        self.assertEqual(failed["status"], "error")
        self.assertEqual(failed["latest"]["value"], "120")
        self.assertEqual(len(failed["sources"]), 1)
        with self.assertRaisesRegex(ValidationError, "Acme Printer"):
            self.save(config["definition"], saved["id"], config["revision"])
        config["definition"]["sources"][0]["page_title"] = "Atlas Printer"
        self.save(config["definition"], saved["id"], config["revision"])
        changes = self.store.changes(saved["id"])
        self.assertEqual([event["kind"] for event in changes], ["new_series", "initial"])

    def test_table_column_switch_revalidates_and_starts_new_series(self):
        header = "<tr><th>Date</th><th>Actual rate</th><th>Target rate</th></tr>"
        self.spec["sources"] = [{"url": self.primary, "page_title": "Policy",
                                 "date_column": "Date", "table_column": "Actual rate"}]
        self.pages[self.primary] = "<h1>Policy</h1><table id='rates'>" + header + (
            "<tr><td>2026-10-28</td><td>2.25%</td><td>2.50%</td></tr></table>")
        saved = self.save()
        conf = self.config()
        src = conf["definition"]["sources"][0]
        self.assertEqual((src["selector"], src["table_column"]), ("#rates", "Actual rate"))
        src["table_column"] = "Target rate"
        changed = self.save(conf["definition"], saved["id"], conf["revision"])
        self.assertEqual(changed["latest"]["value"], "2.50")
        self.assertEqual(self.store.changes(saved["id"])[0]["kind"], "new_series")
        self.pages[self.primary] = self.pages[self.primary].replace("2.50%", "Awaiting publication")
        row = refresh(self.store, saved["id"], fetch=self.fetch)
        self.assertEqual(row["status"], "error")
        self.assertEqual(row["latest"]["value"], "2.50")

    def test_page_title_is_source_specific_and_metric_only(self):
        self.spec["config"]["page_title"] = "Acme"
        with self.assertRaisesRegex(ValueError, "page_title"):
            self.save()
        with self.assertRaisesRegex(ValueError, "page_title"):
            create(self.store, {"title": "Acme earnings", "kind":"earnings",
                                "config": {"company":"Acme", "period":"FY2027"},
                                "sources": [{"url":self.primary, "page_title":"Acme"}]})

    def test_broken_primary_and_fallback_reported_together(self):
        self.pages = {self.fallback: "<p>Core rate 7%</p>"}
        with self.assertRaises(ValidationError) as caught:
            self.save()
        self.assertEqual(self.calls, [self.primary, self.fallback])
        self.assertEqual([c["outcome"] for c in caught.exception.checks], ["failed", "failed"])
        self.assertIn("HTTP 404", str(caught.exception))
        self.assertIn(self.fallback, str(caught.exception))
        self.assertEqual(configurations(self.store), [])

    def test_changed_selector_must_match_exactly_and_failed_edit_is_atomic(self):
        m = self.save()
        row = self.config()
        new = copy.deepcopy(row["definition"])
        new["title"] = "Edited"
        new["sources"][1]["selector"] = "#missing"
        before = self.store.history(m["id"])
        with self.assertRaisesRegex(ValidationError, "#missing"):
            self.save(new, m["id"], row["revision"])
        self.assertEqual(self.config(), row)
        self.assertEqual(self.store.get(m["id"]), m)
        self.assertEqual(self.store.history(m["id"]), before)
        del new["sources"][1]["selector"]
        new = self.save(new, m["id"], row["revision"])
        self.assertEqual(new["sources"][1]["selector"], "#rate")

    def test_edit_rechecks_page_instead_of_using_cached_validation(self):
        m = self.save()
        row = self.config()
        del self.pages[self.fallback]
        with self.assertRaisesRegex(ValidationError, "HTTP 404"):
            self.save(row["definition"], m["id"], row["revision"])
        self.assertEqual(self.config()["revision"], row["revision"])
        self.assertEqual(self.store.get(m["id"])["latest"], m["latest"])

    def test_refresh_lease_and_schedule_race_preserve_the_active_configuration(self):
        m = self.save()
        row = self.config()
        key = m["id"]
        token, _ = self.store.claim(key)
        with self.assertRaises(ConfigurationConflict):
            self.save(row["definition"], key, row["revision"])
        self.store.release(key, token)

        def concurrent(url):
            self.store.schedule(key, 30)
            return self.fetch(url)
        with self.assertRaises(ConfigurationConflict):
            self.save(row["definition"], key, row["revision"], fetch=concurrent)
        self.assertEqual(self.store.get(key)["config"]["interval_minutes"], 30)
        self.assertEqual(len(self.store.history(key)), 1)
        self.assertFalse(self.config()["validation"]["current"])
        self.calls.clear()
        with self.assertRaises(ConfigurationConflict):
            self.save(row["definition"], key, row["revision"])
        self.assertEqual(self.calls, [])

    def test_can_round_trip_legacy_discovered_source_and_detect_changed_config(self):
        self.spec["sources"] = [{"url": self.primary}]
        m = create(self.store, self.spec)
        self.assertIsNone(self.config()["validation"])
        self.pages[self.primary] = '<a href="/fallback">Annual CPI bulletin</a>'
        self.pages["https://atlas.example/fallback"] = "<p>Annual CPI 3.1%</p>"
        refresh(self.store, m["id"], fetch=self.fetch)
        row = self.config()
        self.assertEqual(row["definition"]["sources"][1]["discovered_from"], self.primary)
        self.pages[self.primary] = '<p>Annual CPI 3.1%</p>'
        saved = self.save(row["definition"], m["id"], row["revision"])
        self.assertEqual(saved["sources"][1]["discovered_from"], self.primary)
        verify_source(self.store, m["id"], {"url": self.fallback}, fetch=self.fetch)
        self.assertFalse(self.config()["validation"]["current"])
        with self.assertRaises(ConfigurationConflict):
            self.save(row["definition"], m["id"], row["revision"])

    def test_pending_earnings_index_requires_matching_issuer_and_earnings_source(self):
        spec = {"kind":"earnings", "title":"Atlas Q2", "config":{"company":"Atlas","period":"Q2 FY2027"},
                "sources":[{"url":self.primary,"role":"results"}]}
        self.pages[self.primary] = "<h1>Atlas quarterly results</h1><p>Check back soon.</p>"
        m = self.save(spec)
        self.assertEqual(m["validation"]["checks"][0]["outcome"], "pending")
        self.assertIsNone(m["latest"]["report_url"])
        self.assertFalse(self.store.board()["notifications"])
        spec["config"]["company"] = "Wrong Company"
        with self.assertRaisesRegex(ValidationError, "Could not identify"):
            self.save(spec)
        spec["config"]["company"] = "Atlas"
        self.pages[self.primary] = "<h1>Atlas Q1 FY2027 quarterly results</h1><p>Archived results</p>"
        with self.assertRaisesRegex(ValidationError, "Could not identify"):
            self.save(spec)

    def test_changing_earnings_identity_retains_previous_notices_and_confirms_new_report(self):
        spec = {"kind":"earnings", "title":"Atlas Q2", "config":{"company":"Atlas","period":"Q2 FY2027"},
                "sources":[{"url":self.primary,"role":"results"}]}
        def probe(url):
            return {"kind": "pdf", "url": url, "fetched_at": self.now}
        for q in ("Q2", "Q3"):
            report = f"https://atlas.example/{q}.pdf"
            self.pages[self.primary] = f'<a href="{report}">Atlas {q} FY2027 financial results</a>'
            spec["config"]["period"] = q + " FY2027"
            spec["title"] = "Atlas " + q
            if q == "Q2":
                m = self.save(spec, probe=probe)
            else:
                m = self.save(spec, m["id"], self.config()["revision"], probe=probe)
            self.assertEqual(m["latest"]["report_url"], report)
        alerts = self.store.board()["notifications"]
        self.assertEqual([n["report_url"] for n in alerts], ["https://atlas.example/Q3.pdf","https://atlas.example/Q2.pdf"])
        refresh(self.store, m["id"], fetch=self.fetch, probe=probe)
        self.assertEqual(len(self.store.board()["notifications"]), 2)

    def test_source_rule_errors_include_the_failing_source(self):
        self.spec["sources"][1]["pattern"] = "("
        with self.assertRaisesRegex(ValidationError, "pattern") as exc:
            self.save()
        self.assertIn(self.fallback, str(exc.exception))
        self.assertEqual(self.store.board()["monitors"], [])
