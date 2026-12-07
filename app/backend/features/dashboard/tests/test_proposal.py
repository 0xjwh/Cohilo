import hashlib
import unittest
from research_workspace.features.dashboard.domain.proposal import propose
from research_workspace.features.dashboard.domain.sources import extract_metric

URL = "https://stats.example/figures"
ONS = "https://www.ons.gov.uk/economy/inflationandpriceindices/bulletins/consumerpriceinflation/latest"


def source(html, final=None):
    def fetch(url):
        return dict(url=final or url, html=html, raw=html.encode(), fetched_at="2026-11-20T12:00:00Z",
                    sha256=hashlib.sha256(html.encode()).hexdigest())
    return fetch


class ProposalTests(unittest.TestCase):
    def test_label_in_table_and_cadence(self):
        html = "<table><tr id='cpi'><th>Headline CPI</th><td>3.2%</td><td>October 2026</td></tr></table>"
        draft = propose(URL, "Please track the latest Headline CPI every six hours", source(html))
        conf = draft["definition"]
        self.assertEqual(draft["preview"]["value"], "3.2")
        self.assertEqual(conf["config"]["interval_minutes"], 360)
        self.assertEqual(conf["sources"][0]["selector"], "#cpi")
        obs, _ = extract_metric(source(html.replace("3.2", "4.1"))(URL), conf["sources"][0], conf["config"])
        self.assertEqual((obs["method"], obs["value"]), ("saved selector", "4.1"))

    def test_synonym_is_replaced_with_publisher_label(self):
        html = "<div><b>Year-over-year GDP growth</b> 1.3% March 2026</div>"
        r = propose(URL, "Monitor the annual gross domestic product growth", source(html))
        self.assertEqual(r["preview"]["value"], "1.3")
        self.assertEqual(r["definition"]["config"]["anchor"], "Year-over-year GDP growth")

    def test_ambiguous_rows_and_wrong_qualifier(self):
        html = "<p>Headline CPI 3.1%</p><p>Core CPI 4.0%</p>"
        self.assertIsNone(propose(URL, "Track the US monthly CPI", source(html))["preview"])
        self.assertIsNone(propose(URL, "Track CPI", source("<p>Core CPI 4.0%</p>"))["preview"])
        r = propose(URL, "Track inflation", source("<p>Annual inflation 3.1%</p><p>Monthly inflation 0.4%</p>"))
        self.assertIsNone(r["preview"])
        self.assertIn("Several", r["message"])
        self.assertEqual(r["definition"]["sources"][0]["url"], URL)

    def test_ons_recipe_requires_exact_series_country_and_basis(self):
        html = "<p>The Consumer Prices Index (CPI) rose by 3.5% in the 12 months to October 2026, up from 3.1%.</p>"
        r = propose(ONS, "Track the annual UK CPI inflation rate", source(html))
        self.assertEqual((r["preview"]["period"], r["preview"]["value"]), ("October 2026", "3.5"))
        timed = propose(ONS, "the annual change in headline CPI, checked every 24 hours.", source(html))
        self.assertEqual(timed["definition"]["config"]["interval_minutes"], 1440)
        self.assertEqual(timed["preview"]["value"], "3.5")
        for target in ["CPI", "monthly CPI", "annual US CPI", "annual core CPI", "annual CPIH", "annual food CPI"]:
            with self.subTest(target=target):
                self.assertIsNone(propose(ONS, "Track " + target, source(html))["preview"])
        self.assertIsNone(propose(ONS, "annual UK CPI", source(html, URL))["preview"])

    def test_missing_page_is_editable(self):
        def failed(url):
            raise ValueError("Source returned HTTP 404.")
        r = propose(URL, "Unemployment rate", failed)
        self.assertIsNone(r["preview"])
        self.assertIn("HTTP 404", r["message"])
        self.assertEqual(r["definition"]["config"]["anchor"], "Unemployment rate")

    def test_specific_and_unspecified_earnings(self):
        url = "https://ir.larkspur.example/calendar"
        html = "<p>Larkspur Q2 FY2027 earnings release scheduled for May 5, 2027.</p>"
        for target in ["Watch Larkspur’s Q2 FY2027 earnings", "Monitor earnings for Larkspur Q2 FY2027"]:
            r = propose(url, target, source(html))
            self.assertEqual(r["definition"]["config"]["company"], "Larkspur")
            self.assertEqual(r["preview"]["event_at"], "2027-05-05")
        partial = propose(url, "Watch Larkspur’s next earnings", source("<p>No announced date.</p>"))
        self.assertEqual(partial["definition"]["config"]["company"], "Larkspur")
        self.assertIsNone(partial["preview"])
        self.assertIn("fiscal period", partial["message"])
        metric = propose(url, "Track earnings per share", source("<p>Earnings per share $2.67</p>"))
        self.assertEqual(metric["definition"]["kind"], "metric")

    def test_next_earnings_uses_only_upcoming_confirmed_issuer_period(self):
        url = "https://ir.larkspur.example/calendar"
        html = ("<h1>Larkspur Earnings Calendar</h1>"
                "<p>Q1 FY2026 earnings release scheduled for March 5, 2026.</p>"
                "<p>Third Quarter Fiscal 2027 earnings release scheduled for August 5, 2027.</p>"
                "<p>Q2 FY2027 earnings release scheduled for May 5, 2027.</p>")
        r = propose(url, "Watch Larkspur’s next earnings", source(html))
        self.assertEqual(r["definition"]["config"]["period"], "Q2 FY2027")
        self.assertEqual(r["preview"]["event_at"], "2027-05-05")
        tied = propose(url, "Watch Larkspur’s next earnings", source(html.replace("August 5", "May 5")))
        self.assertIsNone(tied["preview"])
        self.assertIn("Multiple fiscal periods", tied["message"])
        third_party = propose(URL, "Watch Larkspur’s next earnings", source(html))
        self.assertIsNone(third_party["preview"])

    def test_cadence_after_page_and_list_sale_ambiguity(self):
        r = propose(URL, "Can you monitor the share price on this page every six hours?", source("<p>Share price $3</p>"))
        self.assertEqual(r["preview"]["value"], "3")
        self.assertEqual(r["definition"]["config"]["interval_minutes"], 360)
        ambiguous = propose(URL, "Track the price", source("<p>List price $39</p><p>Sale price $15</p>"))
        self.assertIsNone(ambiguous["preview"])

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            propose("file:///private/board", "CPI", source(""))
        with self.assertRaises(ValueError):
            propose(URL, " ", source(""))
