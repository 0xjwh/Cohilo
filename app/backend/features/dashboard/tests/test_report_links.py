import hashlib
import unittest
from research_workspace.features.dashboard.domain.earnings import inspect_earnings
from research_workspace.features.dashboard.domain.report_links import verify_report_link


BASE = "https://ir.larkspur.example"
CONFIG = {"company": "Larkspur", "period": "Q2 FY2027"}


def page(path, html):
    return dict(url=BASE + path, html=html, raw=html.encode(), fetched_at="2027-01-10T08:00:00Z",
                sha256=hashlib.sha256(html.encode()).hexdigest(), media_type="text/html", kind="html")


def checked_pdf(path):
    return dict(url=BASE + path, kind="pdf", media_type="application/pdf", fetched_at="2027-01-10T08:00:00Z")


def check(home, documents):
    calls = []
    def probe(url):
        calls.append(url)
        doc = documents[url]
        if isinstance(doc, ValueError):
            raise doc
        return doc
    obs, _ = inspect_earnings(home, {"url": home["url"]}, CONFIG)
    assert obs["report_url"], "Test index must identify a candidate link"
    verified, blobs, issue = verify_report_link(home, obs, CONFIG, probe=probe)
    return verified, blobs, issue, calls


class VerifyReportLinksTest(unittest.TestCase):
    def setUp(self):
        self.index = page("/news", '<a href="/q2">Larkspur Reports Q2 FY2027 Financial Results</a>')
        self.heading = '<h1>Larkspur Reports Q2 FY2027 Financial Results</h1>'
        self.figures = '<p>Net income was $135.2 million.</p>'

    def test_404_does_not_announce_results_or_erase_the_earnings_date(self):
        home = page("/news", self.index["html"] + '<p>Q2 FY2027 earnings release: February 1, 2027</p>')
        result, _, issue, _ = check(home, {BASE + "/q2": ValueError("Source returned HTTP 404")})
        self.assertIsNone(result["report_url"])
        self.assertEqual(result["event_at"], "2027-02-01")
        self.assertIn("404", issue)

    def test_http_200_coming_soon_response(self):
        upcoming = page("/q2", self.heading + '<p>Coming soon</p><a href="/q2.pdf">PDF version</a>')
        result, _, issue, calls = check(self.index, {BASE + "/q2": upcoming})
        self.assertIsNone(result["report_url"])
        self.assertIn("unavailable", issue)
        self.assertEqual(calls, [BASE + "/q2"])

    def test_redirect_to_prior_quarter_is_rejected_before_following_its_pdf(self):
        older = page("/previous", '<h1>Larkspur Reports Q1 FY2027 Financial Results</h1>' + self.figures +
                     '<a href="/q1.pdf">PDF version</a>')
        result, _, issue, calls = check(self.index, {BASE + "/q2": older})
        self.assertIsNone(result["report_url"])
        self.assertIn("fiscal period", issue)
        self.assertEqual(calls, [BASE + "/q2"])

    def test_release_page_supplies_verified_pdf_and_html_hash(self):
        current = page("/q2", self.heading + self.figures + '<a href="/files/24">PDF version</a>')
        result, blobs, issue, calls = check(self.index, {BASE + "/q2": current, BASE + "/files/24":
                                           checked_pdf("/cdn/q2-fy2027.pdf")})
        self.assertEqual(result["report_url"], BASE + "/cdn/q2-fy2027.pdf")
        self.assertEqual(result["report_evidence"]["url"], current["url"])
        self.assertEqual(result["report_evidence"]["source_link"]["url"], self.index["url"])
        self.assertEqual(result["report_evidence"]["link_checks"][-1]["kind"], "pdf")
        self.assertEqual(blobs[current["sha256"]], current["raw"])
        self.assertIsNone(issue)
        self.assertEqual(calls, [BASE + "/q2", BASE + "/files/24"])

    def test_direct_release_can_be_used_without_another_download(self):
        current = page("/q2", self.heading + self.figures)
        result, _, issue, calls = check(current, {})
        self.assertEqual(result["report_url"], current["url"])
        self.assertEqual(calls, [])
        self.assertIsNone(issue)

    def test_broken_pdf_uses_verified_html_when_available(self):
        current = page("/q2", self.heading + self.figures + '<a href="/files/q2.pdf">PDF version</a>')
        result, _, issue, calls = check(self.index, {BASE + "/q2": current, BASE + "/files/q2.pdf":
                                       ValueError("Source returned HTTP 404")})
        self.assertEqual(result["report_url"], current["url"])
        self.assertIn("/files/q2.pdf", issue)
        self.assertEqual(calls, [BASE + "/q2", BASE + "/files/q2.pdf"])

    def test_direct_pdf_refuses_explicitly_wrong_fiscal_period_in_redirect(self):
        home = page("/news", '<a href="/download">Q2 FY2027 earnings release</a>')
        result, _, issue, _ = check(home, {BASE + "/download": checked_pdf("/docs/q1-fy2027-results.pdf")})
        self.assertIsNone(result["report_url"])
        self.assertIn("different fiscal period", issue)
