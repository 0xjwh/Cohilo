import hashlib
import unittest

from research_workspace.features.dashboard.domain.earnings import inspect_earnings


class EarningsSourcesTest(unittest.TestCase):
    company = "Larkspur Inc."
    period = "Q2 FY2027"
    primary = "https://ir.larkspur.example/events"

    def inspect(self, html, role="both", *, url=None, **overrides):
        url = url or self.primary
        page = dict(html=html, url=url, fetched_at="2027-01-10T08:00:00Z",
                    sha256=hashlib.sha256(html.encode()).hexdigest())
        config = dict(company=self.company, period=self.period, title="Larkspur earnings", **overrides)
        result, source = inspect_earnings(page, {"url": url, "role": role}, config)
        self.assertEqual(source["url"], url)
        self.assertEqual(result["sha256"], page["sha256"])
        return result

    def test_lookup_calendar_uses_the_matching_row_and_timezone(self):
        html = """<table><tr><td>Q1 FY2027 Financial Results</td><td>Jan 8, 2027</td></tr>
          <tr id="next"><td>Second Quarter Fiscal 2027 Financial Results</td>
          <td>8 April 2027 at 4:30 PM ET</td></tr></table>"""
        result = self.inspect(html, "calendar")
        self.assertEqual(result["event_at"], "2027-04-08T16:30:00-04:00")
        self.assertIn("#next", result["event_evidence"]["selector"])
        self.assertIsNone(result["report_url"])

    def test_release_only_uses_exact_quarter_and_primary_document(self):
        html = """<ul><li><a href="/q2-2026.pdf">Q2 FY2026 earnings release</a></li>
            <li><a href="/q2-call">Q2 FY2027 Earnings Call webcast</a></li>
            <li><a href="/q2-results">Second Quarter Fiscal 2027 financial results</a></li>
            <li><a id="pdf" href="/media/q2.pdf">FY2027 Q2 earnings release (PDF)</a></li></ul>"""
        result = self.inspect(html, "results")
        self.assertEqual(result["report_url"], "https://ir.larkspur.example/media/q2.pdf")
        self.assertEqual(result["report_evidence"]["selector"], "#pdf")
        self.assertIsNone(result["event_at"])

    def test_release_date_notice_is_not_the_release(self):
        html = """<h1>Larkspur Announces Date for Q2 FY2027 Financial Results</h1>
           <p>We will report Q2 FY2027 financial results April 8, 2027.</p>
           <p><a href="/news/notice">Q2 FY2027 earnings release date</a></p>"""
        result = self.inspect(html)
        self.assertEqual(result["event_at"], "2027-04-08")
        self.assertIsNone(result["report_url"])

    def test_calendar_preannouncement_pdf_never_qualifies(self):
        html = """<li>Q2 2027 earnings release date announced
         <a href="/notice.pdf">Download PDF</a></li>"""
        self.assertIsNone(self.inspect(html, "results")["report_url"])

    def test_link_to_a_pdf_on_release_page(self):
        html = """<h1>Larkspur Reports Q2 FY2027 Financial Results</h1>
           <p>Revenue grew year over year.</p><a href="/download/102">PDF version</a>"""
        result = self.inspect(html, "results", url="https://ir.larkspur.example/releases/q2")
        self.assertEqual(result["report_url"], "https://ir.larkspur.example/download/102")
        self.assertIn("Larkspur Reports", result["excerpt"])

    def test_release_html_when_publisher_has_no_pdf(self):
        html = """<h1>Larkspur Reports Q2 FY2027 Financial Results</h1><p>Reported revenue was $1.</p>"""
        result = self.inspect(html, "results", url="https://ir.larkspur.example/releases/q2")
        self.assertEqual(result["report_url"], "https://ir.larkspur.example/releases/q2")

    def test_mixed_calendar_page_checks_company_in_matching_entry(self):
        html = """<table><tr><td>Other Corp Q2 FY2027 earnings release</td>
            <td>April 7, 2027</td></tr><tr><td>Larkspur Inc. Q2 FY2027 earnings</td>
            <td>April 9, 2027</td></tr></table>"""
        result = self.inspect(html, "calendar", url="https://calendar.example/companies")
        self.assertEqual(result["event_at"], "2027-04-09")

    def test_wrong_quarter_has_no_event_even_if_manually_configured(self):
        html = "<p>Q1 2027 earnings release on January 8, 2027.</p>"
        result = self.inspect(html, scheduled_for="2027-04-08")
        self.assertIsNone(result["event_at"])
        self.assertIsNone(result["report_url"])
        self.assertIn("no verified match", result["method"])

    def test_prevents_unrelated_results_document_from_being_used(self):
        html = """<a href="/q2-notes">Q2 FY2027 Earnings presentation</a>
           <a href="/events/not-a-report">Q2 FY2027 earnings release</a>
           <a href="/old">Q2 FY2026 financial results</a>"""
        self.assertIsNone(self.inspect(html, "results")["report_url"])

    def test_ambiguous_report_requires_narrower_anchor(self):
        html = """<a href="/quarter/fr.pdf">Q2 FY2027 earnings release French</a>
           <a href="/quarter/en.pdf">Q2 FY2027 earnings release English</a>"""
        with self.assertRaisesRegex(ValueError, "Multiple earnings release"):
            self.inspect(html, "results")
        result = self.inspect(html, "results", release_anchor="English")
        self.assertTrue(result["report_url"].endswith("en.pdf"))

    def test_ambiguous_calendar_and_date_pattern(self):
        html = """<p>Q2 FY2027 earnings release rescheduled from April 6, 2027 to April 9, 2027.</p>"""
        with self.assertRaisesRegex(ValueError, "Multiple earnings dates"):
            self.inspect(html)
        result = self.inspect(html, date_pattern=r"to (?P<date>\w+ \d+, \d{4})")
        self.assertEqual(result["event_at"], "2027-04-09")

    def test_timezone_is_required_to_claim_a_time(self):
        html = "<p>FY 2027 Q2 earnings release: 2027-04-08 at 4:30 p.m.</p>"
        self.assertEqual(self.inspect(html)["event_at"], "2027-04-08")
        html = "<p>FY 2027 Q2 earnings release: 2027-04-08T16:30:00+02:00</p>"
        self.assertEqual(self.inspect(html)["event_at"], "2027-04-08T16:30:00+02:00")

    def test_calendar_skips_unrelated_date_in_adjacent_card(self):
        html = """<section><div>Q2 FY2027 earnings release date to be confirmed.</div>
             <div>Board meeting May 6, 2027.</div></section>"""
        self.assertIsNone(self.inspect(html, "calendar")["event_at"])

    def test_minority_companies_on_publication_index(self):
        html = '<li><a href="/other.pdf">Other Corp reports Q2 FY2027 results</a></li>'
        result = self.inspect(html, "results", url="https://publisher.example/releases")
        self.assertIsNone(result["report_url"])

    def test_annual_watch_skips_quarterly_and_accepts_combined_report(self):
        self.period = "FY 2027"
        html = """<a href="/quarter.pdf">Larkspur Q1 FY2027 earnings release</a>
             <a href="/annual.pdf">Fourth Quarter and Full Year 2027 Financial Results</a>"""
        self.assertTrue(self.inspect(html, "results")["report_url"].endswith("annual.pdf"))
        self.period = "Q4 FY2027"
        self.assertTrue(self.inspect(html, "results")["report_url"].endswith("annual.pdf"))

    def test_generic_press_release_link_with_publisher_headline_in_href(self):
        html = """<head><title>Larkspur Inc. | Investor relations</title></head>
            <a href="/press/larkspur-reports-second-quarter-fiscal-2027-results">Press release</a>"""
        result = self.inspect(html, "results", url="https://investors.example/issuer")
        self.assertIn("second-quarter-fiscal-2027", result["report_url"])
        self.assertIn("second-quarter", result["excerpt"])

    def test_generic_download_from_unrelated_section_is_not_preferred(self):
        html = """<h1>Larkspur Reports Q2 FY2027 Results</h1>
              <p>ESG brochure <a href="/corporate-brochure.pdf">Download PDF</a></p>"""
        url = "https://investors.example/earnings-q2"
        self.assertEqual(self.inspect(html, "results", url=url)["report_url"], url)

    def test_publication_date_on_pending_notice_is_not_event_timing(self):
        html = """<p>March 2, 2027 – Larkspur Q2 FY2027 release date to be confirmed.</p>"""
        self.assertIsNone(self.inspect(html, "calendar")["event_at"])
