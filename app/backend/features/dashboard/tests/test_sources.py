import hashlib
import io
import socket
import unittest
from email.message import Message
from unittest.mock import patch

from research_workspace.features.dashboard.domain import sources


URL = "https://data.example.org/reports/"
CONFIG = {"title": "Inflation", "anchor": "Headline CPI", "unit": "%"}
SOURCE = {"url": URL, "label": "Official data"}


def page(html):
    return {"url": URL, "html": html, "fetched_at": "2026-11-30T12:00:00+00:00",
            "sha256": hashlib.sha256(html.encode()).hexdigest()}


class Response(io.BytesIO):
    def __init__(self, body=b"", status=200, media_type="text/html; charset=utf-8", **headers):
        super().__init__(body)
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = media_type
        for key, value in headers.items():
            self.headers[key] = value

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class Connection:
    def __init__(self, response):
        self.response = response

    def request(self, *args, **kwargs):
        pass

    def getresponse(self):
        return self.response

    def close(self):
        pass


class SourceTests(unittest.TestCase):
    def test_discover_replay_repair_preserves_metadata(self):
        def snapshot(tag, number):
            return page(f"<html><body><{tag} id='reading'><b>Headline CPI</b> {number} percent (November 2026)</{tag}></body></html>")
        first, recipe = sources.extract_metric(snapshot("p", "3.1"), SOURCE, CONFIG)
        self.assertEqual((first["value"], first["unit"], first["period"], first["method"]),
                         ("3.1", "%", "November 2026", "discovered selector"))
        self.assertEqual(recipe, dict(SOURCE, selector="#reading"))
        second, _ = sources.extract_metric(snapshot("section", "3.2"), recipe, CONFIG)
        self.assertEqual((second["value"], second["method"]), ("3.2", "saved selector"))
        moved = page("<p id='reading'>Core CPI 4.0%</p><div><span>Headline CPI</span> +3.9% (2026-11)</div>")
        third, updated = sources.extract_metric(moved, recipe, CONFIG)
        self.assertEqual((third["method"], third["value"], third["url"], third["sha256"]),
                         ("relearned selector", "+3.9", URL, moved["sha256"]))
        self.assertNotEqual(updated["selector"], "#reading")

    def test_page_title_checks_document_identity_before_saved_locator(self):
        guarded = dict(SOURCE, page_title="aCme  Model 2", selector="#price")
        reading = "<p id='price'>Price $19.30</p>"
        for header in ("<head><title>Shop | ACME  Model 2</title></head>",
                       "<title>Acme Model 2</title>", "<h1>acme <b>Model 2</b></h1>"):
            observation, rule = sources.extract_metric(page(header + reading), guarded, {"anchor": "Price"})
            self.assertEqual(observation["value"], "19.30")
            self.assertEqual(observation["page_title"], "aCme Model 2")
            self.assertEqual(rule["page_title"], guarded["page_title"])
        for unrelated in ("<h1>Acme Model 20</h1>", "<div>Acme Model 2</div>",
                          "<h1 hidden>Acme Model 2</h1>", "<svg><title>Acme Model 2</title></svg>"):
            with self.assertRaisesRegex(ValueError, "page title or visible H1"):
                sources.extract_metric(page(unrelated + reading), guarded, {"anchor": "Price"})

    def test_latest_table_value_uses_date_and_replays_after_rows_reorder(self):
        rule = {**SOURCE, "page_title": "Policy rate", "table_column": "Target (%)", "date_column": "Date*"}
        header = "<h1>Policy rate</h1><table id='series'><tr><th>Date*</th><th>Change (%)</th><th>Target (%)</th></tr>"
        rows = [
            "<tr><th>2027-01-02</th><td>2</td><td>7</td></tr>",
            "<tr><th>Jan 1, 2026</th><td>2</td><td>4</td></tr>",
            "<tr><th>28 October 2026</th><td>0.25</td><td>2.50</td></tr>",
        ]
        src = page(header + "".join(rows) + "</table>")
        obs, learned = sources.extract_metric(src, rule, {})
        self.assertEqual((obs["value"], obs["unit"], obs["period"]), ("2.50", "%", "2026-10-28"))
        self.assertEqual((obs["html_tag"], obs["selector"]), ("table", "#series"))
        self.assertIn("td:nth-of-type(2)", obs["cell_selector"])
        again, _ = sources.extract_metric(page(header + "".join(reversed(rows)) + "</table>"), learned,
                                          {"anchor": "Main rate", "pattern": "(nonmatching)"})
        self.assertIn("saved table", again["method"])
        self.assertEqual((again["value"], again["date_column"]), ("2.50", "Date*"))
        self.assertNotEqual(again["cell_selector"], obs["cell_selector"])

    def test_table_rejects_bad_latest_cells_dates_headers_and_rules(self):
        rule = {**SOURCE, "page_title": "Policy rate", "table_column": "Target (%)", "date_column": "Date*"}
        head = "<tr><th>Date*</th><th>Target (%)</th></tr>"
        old = "<tr><th>2026-01-03</th><td>5.0</td></tr>"
        latest = "<tr><th>2026-11-15</th><td>2.70%</td></tr>"
        def html(rows, header=head):
            return "<table>" + header + rows + "</table>"
        variants = [
            (html(old + latest.replace("2.70%", "n/a")), "latest table date"),
            (html(old + latest.replace("2.70%", "2.5–2.70%")), "unsupported unit or annotation"),
            (html(old + latest.replace("<td>2.70%</td>", "")), "latest table date"),
            (html(old + latest.replace("2.70%", "$2.70")), "units"),
            (html(latest + latest), "Multiple rows"),
            (html(latest) + html(old), "one table header"),
            (html(latest, head.replace("</tr>", "<th>Target (%)</th></tr>")), "ambiguous"),
            (html(old + latest.replace("2026-11-15", "11/12/2026")), "Cannot rank"),
        ]
        for table, error in variants:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                sources.extract_metric(page("<h1>Policy rate</h1>" + table), rule, {"anchor": "Rate"})
        for key in ("page_title", "date_column", "table_column"):
            partial = {k:v for k,v in rule.items() if k != key}
            with self.assertRaisesRegex(ValueError, "requires"):
                sources.extract_metric(page("<h1>Policy rate</h1>" + html(latest)), partial, {"anchor": "Rate"})

    def test_positional_selector_rechecks_competing_rows(self):
        _, recipe = sources.extract_metric(page("<p>Headline CPI 3.1%</p>"), SOURCE, CONFIG)
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            sources.extract_metric(page("<p>Headline CPI 3.6%</p><p>Headline CPI 3.1%</p>"), recipe, CONFIG)

    def test_identical_dated_excerpt_can_be_repeated_in_bulletin(self):
        excerpt = "Headline CPI rose 3.2% in October 2026."
        structure = f"<ul><li>{excerpt}</li></ul><p>{excerpt}</p>"
        result, recipe = sources.extract_metric(page(structure), SOURCE, CONFIG)
        self.assertEqual(result["matching_selectors"], ["ul:nth-of-type(1) > li:nth-of-type(1)", "p:nth-of-type(1)"])
        self.assertEqual(recipe["selector"], result["matching_selectors"][0])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            sources.extract_metric(page(structure.replace("October", "September", 1)), recipe, CONFIG)

    def test_rules_disambiguate_two_comparison_bases(self):
        html = "<tr><th>Headline CPI</th><td>Annually 3.2%</td><td>Monthly 0.3%</td><td>Nov 2026</td></tr>"
        with self.assertRaisesRegex(ValueError, "multiple values"):
            sources.extract_metric(page(html), SOURCE, CONFIG)
        config = dict(CONFIG, pattern=r"Annually (?P<value>[0-9.]+)%", period_pattern=r"(Nov \d{4})")
        obs, _ = sources.extract_metric(page(html), SOURCE, config)
        self.assertEqual((obs["value"], obs["period"], obs["period_pattern"]), ("3.2", "Nov 2026", config["period_pattern"]))

    def test_wrong_basis_no_match_and_hidden_values(self):
        cases = [
            ("<p>Headline CPI 4 basis points</p>", "unit mismatch"),
            ("<p>Headline CPI 4 percentage points</p>", "unit mismatch"),
            ("<p>Other CPI 3.3%</p>", "no unique numeric match"),
            ("<section hidden><p>Headline CPI 7%</p></section><script>Headline CPI 5%</script>", "no unique numeric match"),
        ]
        for html, reason in cases:
            with self.subTest(html=html), self.assertRaisesRegex(ValueError, reason):
                sources.extract_metric(page(html), SOURCE, CONFIG)

    def test_extracts_number_not_printed_as_part_of_label_or_date(self):
        html = page("<p>10-year yield for 2026-10-23 was 3.8%.</p>")
        result, _ = sources.extract_metric(html, SOURCE, {"anchor": "10-year yield", "unit": "%"})
        self.assertEqual((result["value"], result["period"]), ("3.8", "2026-10-23"))

    def test_scaled_amount_preserves_denomination_and_rejects_a_changed_scale(self):
        for printed, unit in [("$2.1 billion", "billion $"), ("GBP 2.1 million", "million GBP"),
                              ("2.1 billion USD", "billion USD"), ("2.1 CAD million", "million CAD"),
                              ("A$2.1 billion", "billion A$"), ("2.1 million shares", "million shares")]:
            with self.subTest(printed=printed):
                result, _ = sources.extract_metric(page(f"<p>Revenue: {printed}</p>"), SOURCE, {"anchor": "Revenue"})
                self.assertEqual((result["value"], result["unit"], result["unit_basis"]), ("2.1", unit, "source text"))
                self.assertEqual(result["html_tag"], "p")
        for wrong_unit in ["USD", "million USD", "billion EUR"]:
            with self.subTest(wrong_unit=wrong_unit), self.assertRaisesRegex(ValueError, "unit mismatch"):
                sources.extract_metric(page("<p>Revenue: US$2.1 billion</p>"), SOURCE,
                                       {"anchor": "Revenue", "unit": wrong_unit})
        result, _ = sources.extract_metric(page("<p>Revenue: US$2.1 billion</p>"), SOURCE,
                                           {"anchor": "Revenue", "unit": "USD billions"})
        self.assertEqual(result["unit"], "USD billions")

    def test_observation_cannot_claim_a_missing_explicit_period(self):
        with self.assertRaisesRegex(ValueError, "period capture"):
            sources.extract_metric(page("<p>Headline CPI 2%</p>"), SOURCE, dict(CONFIG, period_pattern=r"(Q[1-4])"))

    def test_link_context_does_not_include_an_unrelated_period(self):
        html = page('''<table><tr><th>Q3 2026</th><td><a href="q3.pdf">Report</a></td></tr>
                        <tr><th>Q2 2026</th><td><a href="/q2.pdf">Report</a></td></tr></table>
                        <a href="file:///tmp/private">local</a>''')
        result = sources.links_from_page(html)
        self.assertEqual([(r["context"], r["url"]) for r in result],
                         [("Q3 2026 Report", URL + "q3.pdf"), ("Q2 2026 Report", "https://data.example.org/q2.pdf")])
        self.assertTrue(all(r["selector"] for r in result))

    def test_unrelated_neighbor_is_not_a_fallback_value(self):
        html = "<div><p>Headline CPI unavailable</p><p>Core prices 2.4%</p></div>"
        with self.assertRaisesRegex(ValueError, "separately labeled"):
            sources.extract_metric(page(html), SOURCE, CONFIG)

    def test_html_title_excludes_svg_and_body_text(self):
        html = "<html><head><title>Issuer &amp; Co.</title></head><svg><title>Icon</title></svg></html>"
        self.assertEqual(sources.document_title(html), "Issuer & Co.")
        self.assertFalse(any("Issuer" in n.text for n in sources.document_nodes(html)))

    def test_public_url_validation(self):
        self.assertEqual(sources.validate_url("https://example.org/café?q=a#f"), "https://example.org/caf%C3%A9?q=a")
        for bad in ("file:///etc/passwd", "http://127.0.0.1", "http://[::1]", "http://169.254.169.254/",
                    "https://person:secret@example.net/", "http://name.local", "https://example.org:99999",
                    "https://[::ffff:127.0.0.1]", "http://[64:ff9b::7f00:1]", "http://224.0.0.1"):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                sources.validate_url(bad)

    def test_rejects_dns_mixed_with_private_destination(self):
        records = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ("8.8.8.8", "192.168.0.1")]
        with patch.object(socket, "getaddrinfo", return_value=records), self.assertRaisesRegex(ValueError, "exclusively"):
            sources.fetch_page(URL)

    def test_redirect_revalidated_and_body_digest_matches_raw_evidence(self):
        with patch.object(sources, "_connect", return_value=Connection(Response(status=302, Location="http://127.0.0.1"))):
            with self.assertRaisesRegex(ValueError, "addresses"):
                sources.fetch_page(URL)
        body = b"<html>hello</html>"
        with patch.object(sources, "_connect", side_effect=[
            Connection(Response(status=301, Location="/latest")), Connection(Response(body))]):
            result = sources.fetch_page(URL)
        self.assertEqual((result["url"], result["raw"], result["sha256"]),
                         ("https://data.example.org/latest", body, hashlib.sha256(body).hexdigest()))

    def test_document_probe_checks_pdf_magic_without_consuming_download(self):
        class PdfResponse(Response):
            def read(self, n=-1):
                assert 0 < n <= 32
                return super().read(n)
        for media in ("application/pdf", "application/octet-stream"):
            with self.subTest(media=media), patch.object(sources, "_connect", return_value=Connection(
                    PdfResponse(b"%PDF-1.7\n" + b"x" * 2048, media_type=media))):
                result = sources.probe_document(URL)
                self.assertEqual((result["url"], result["kind"], result["media_type"]), (URL, "pdf", media))
                self.assertNotIn("sha256", result)
        with patch.object(sources, "_connect", return_value=Connection(Response(b"sign in", media_type="application/pdf"))):
            with self.assertRaisesRegex(ValueError, "signature"):
                sources.probe_document(URL)

    def test_probe_preserves_html_and_errors(self):
        body = b"<html>publisher</html>"
        with patch.object(sources, "_connect", return_value=Connection(Response(body))):
            result = sources.probe_document(URL)
            self.assertEqual((result["kind"], result["raw"]), ("html", body))
        for status in (403, 404):
            with patch.object(sources, "_connect", return_value=Connection(Response(status=status))):
                with self.assertRaisesRegex(ValueError, f"HTTP {status}"):
                    sources.probe_document(URL)

    def test_oversized_body(self):
        with patch.object(sources, "MAX_BYTES", 10), patch.object(sources, "_connect", return_value=Connection(Response(b"a" * 11))):
            with self.assertRaisesRegex(ValueError, "exceeded"):
                sources.fetch_page(URL)


if __name__ == "__main__":
    unittest.main()
