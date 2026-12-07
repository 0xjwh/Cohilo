import hashlib
import tempfile
import unittest
from pathlib import Path

from research_workspace.features.dashboard.domain.engine import save_configuration
from research_workspace.features.dashboard.domain.proposal import propose
from research_workspace.features.dashboard.domain.store import Store


class QuestionWatchTests(unittest.TestCase):
    def page(self, url, html):
        raw = html.encode()
        return dict(url=url, html=html, raw=raw, sha256=hashlib.sha256(raw).hexdigest(),
                    fetched_at="2026-11-30T12:00:00Z")

    def test_ask_without_a_link_then_save_verified_publisher_source(self):
        url = "https://station.example/readings"
        html = "<head><title>Fern Station weather</title></head><p id='temp'>Air temperature 3.1</p>"
        def fetch(address):
            return self.page(address, html)
        def lookup(target):
            self.assertEqual(target, "Fern Station air temperature")
            return [dict(url=url, label="Fern Station", method="ai", reason="Station observations", anchor="Air temperature")]
        p = propose(None, "What is the Fern Station air temperature, checked every 3 hours?", fetch, finder=lookup)
        self.assertIsNotNone(p["preview"], p["message"])
        self.assertEqual(p["preview"]["value"], "3.1")
        self.assertEqual(p["discovery"]["candidates"][0]["status"], "verified")
        source = p["definition"]["sources"][0]
        self.assertEqual(source["anchor"], "Air temperature")
        self.assertEqual(source["page_title"], "Fern Station weather")
        self.assertEqual(p["definition"]["config"]["interval_minutes"], 180)
        with tempfile.TemporaryDirectory() as temp:
            m = save_configuration(Store(Path(temp) / "board.db"), p["definition"], fetch=fetch)
            self.assertEqual(m["latest"]["url"], url)

    def test_unrelated_place_cannot_supply_an_answer_for_a_generic_label(self):
        def wrong(url):
            return self.page(url, "<head><title>Minster Station weather</title></head><p>Air temperature 9</p>")
        found = lambda _, **kw: [dict(url="https://weather.example/measurements", method="ai", anchor="Air temperature")]
        p = propose("   ", "What is the Fern Station air temperature?", wrong, finder=found)
        self.assertIsNone(p["definition"])
        self.assertIsNone(p["preview"])
        self.assertEqual(p["discovery"]["candidates"][0]["status"], "failed")

    def test_failed_official_path_retries_general_lookup_and_preserves_diagnostics(self):
        first, second = "https://first.example/annual", "https://second.example/data"
        def lookup(_, *, skip_known=False):
            return ([dict(url=second, method="ai", label="Agency", reason="New bulletin")]
                    if skip_known else [dict(url=first, method="official")])
        def fetch(url):
            if url == first:
                raise ValueError("HTTP 404")
            return self.page(url, "<p>Annual change 3.1%</p>")
        p = propose("", "Annual change", fetch, finder=lookup)
        self.assertEqual(p["preview"]["url"], second)
        self.assertEqual([r["status"] for r in p["discovery"]["candidates"]], ["failed","verified"])
        self.assertIn("404", p["discovery"]["candidates"][0]["error"])

    def test_supplied_link_bypasses_discovery_and_ambiguous_question_needs_only_clarification(self):
        url = "https://index.example/data"
        def fail_find(_):
            self.fail("Explicit links must use the supplied page")
        self.assertEqual(propose(url, "What is the score?", lambda u:self.page(u,"<p>Score 21</p>"),
                                 finder=fail_find)["preview"]["value"], "21")
        def ambiguous(_):
            raise ValueError("Which country's CPI should be followed?")
        p = propose(None,"What is CPI?",finder=ambiguous)
        self.assertIsNone(p["definition"])
        self.assertIn("country",p["message"])

    def test_publisher_definition_can_ground_an_alternative_literal_label(self):
        definition = "https://central.example/target"
        dashboard = "https://central.example/live"
        html = {definition: "<head><title>Policy interest rate</title></head><p>The policy instrument targets the overnight rate.</p>",
                dashboard: "<head><title>Bank of River City</title></head><p>Policy interest rate 2.5%</p>"}
        def lookup(_):
            return [dict(url=definition, method="ai", anchor="Target"),
                    dict(url=dashboard, method="ai", anchor="Policy interest rate")]
        p = propose(None,"What is the Bank of River City overnight policy rate?",lambda u:self.page(u,html[u]),finder=lookup)
        self.assertIsNotNone(p["preview"],p["message"])
        self.assertEqual(p["preview"]["scope_url"],definition)
        self.assertEqual(p["preview"]["url"],dashboard)
        visits = []
        def read(u):
            visits.append(u)
            return self.page(u, html[u])
        p = propose(None, "Bank of River City overnight policy rate", read,
                    finder=lambda q: list(reversed(lookup(q))))
        self.assertIsNotNone(p["preview"], p["message"])
        self.assertEqual(visits, [dashboard, definition])
        self.assertEqual(p["discovery"]["candidates"][0]["status"], "verified")

    def test_identity_and_cadence_from_a_when_question(self):
        url = "https://ir.finch.example/calendar"
        def fetch(u):
            return self.page(u, "<h1>Finch upcoming events</h1><p>Q3 FY2027 earnings release scheduled for June 1, 2027.</p>")
        p = propose(None,"When will Finch next report earnings?",fetch,
                    finder=lambda _: [dict(url=url, method="ai", label="Finch")])
        self.assertIsNotNone(p["preview"],p["message"])
        self.assertEqual(p["definition"]["config"]["company"],"Finch")
        self.assertEqual(p["preview"]["event_at"],"2027-06-01")

    def test_ai_refines_an_unusable_label_to_a_dated_table_on_same_url(self):
        url = "https://river.example/policy"
        html = (
            "<head><title>River City central bank</title></head><h1>Policy rate</h1>"
            "<p>Monetary policy sets the target for the overnight rate.</p>"
            "<table id='rates'><thead><tr><th>Date</th><th>Target (%)</th><th>Change (%)</th></tr></thead>"
            "<tbody><tr><th>October 1, 2026</th><td>3.50</td><td>+0.50</td></tr>"
            "<tr><th>November 1, 2026</th><td>3.75</td><td>+0.25</td></tr></tbody></table>"
        )
        calls = []
        def lookup(question, *, skip_known=False, rejected=None):
            if not rejected:
                return [dict(url=url, method="ai", anchor="Latest decision")]
            self.assertEqual(rejected[0]["status"], "failed")
            return [dict(url=url, method="ai", table_column="Target (%)", date_column="Date")]
        def fetch(address):
            calls.append(address)
            return self.page(address, html)
        result = propose(None, "What is the River City overnight policy rate?", fetch, finder=lookup)
        self.assertIsNotNone(result["preview"], result["discovery"])
        self.assertEqual((result["preview"]["value"],result["preview"]["period"]),("3.75","2026-11-01"))
        self.assertEqual(calls,[url])
        with tempfile.TemporaryDirectory() as temp:
            m = save_configuration(Store(Path(temp)/"board.db"),result["definition"],fetch=fetch)
            self.assertEqual(m["sources"][0]["table_column"],"Target (%)")
            self.assertEqual(m["latest"]["value"],"3.75")
