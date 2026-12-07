import json
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from research_workspace.features.dashboard.domain import discovery


class DiscoveryTests(unittest.TestCase):
    def test_official_source_uses_precise_series_without_external_search(self):
        with patch.object(discovery, "_ai_search", side_effect=AssertionError("unnecessary lookup")):
            candidate = discovery.discover("What's the current annual CPI change for the UK?")[0]
            self.assertEqual(candidate["method"], "official")
            self.assertIn("ons.gov.uk", candidate["url"])
            bank = discovery.discover("Track the UK base rate every hour")[0]
            self.assertEqual(bank["anchor"], "Current Bank Rate")

    def test_clarifies_missing_country_or_basis_without_supplying_a_different_measure(self):
        for question, message in [("What is annual CPI?", "country"), ("UK headline CPI?", "monthly change")]:
            with self.subTest(question=question), self.assertRaisesRegex(ValueError, message):
                discovery.discover(question)

    def test_extra_qualifiers_and_retry_use_general_search(self):
        with patch.object(discovery, "_ai_search", return_value=[{"url": "https://example.org/verified-later"}]) as search:
            discovery.discover("What is UK annual core CPI?")
            search.assert_called_once()
            search.reset_mock()
            discovery.discover("Track UK annual CPI", skip_known=True)
            search.assert_called_once()
            self.assertEqual(discovery._official("US annual CPI excluding food in the UK"), [])

    def test_ai_returns_structured_safe_links_in_ephemeral_process(self):
        def respond(args, **kwargs):
            self.assertIn("--ignore-user-config", args)
            self.assertIn('permissions.source_lookup.filesystem={":root"="deny"}', args)
            self.assertIn("shell_tool", args)
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            self.assertIn("Canadian policy rate", kwargs["input"])
            self.assertNotIn("Canadian policy rate", args)
            output = Path(args[args.index("--output-last-message") + 1])
            output.write_text(json.dumps({"clarification": "", "candidates": [
                {"url": "file:///private.txt"}, {"url": "http://localhost/foo"},
                {"url": "https://bank.example/rates", "label": "Example Bank", "anchor": "Policy rate"},
                {"url": "https://bank.example/rates", "anchor": "#duplicate"}]}))
            return type("Result", (), {"returncode": 0})()
        with patch("research_workspace.features.dashboard.domain.discovery.shutil.which", return_value="/test/codex"), patch("research_workspace.features.dashboard.domain.discovery.subprocess.run", side_effect=respond):
            results = discovery.discover("Canadian policy rate")
        self.assertEqual(results, [{"url": "https://bank.example/rates", "label": "Example Bank",
                                   "anchor": "Policy rate", "reason": "", "method": "ai"}])

    def test_retry_skips_shortcuts_and_includes_previous_failures_as_data(self):
        rejected = [{"url": "https://example.org/archive", "error": "Ambiguous figure"}]
        def respond(args, **kwargs):
            self.assertIn("Ambiguous figure", kwargs["input"])
            output = Path(args[args.index("--output-last-message") + 1])
            output.write_text(json.dumps({"clarification": "", "candidates": [{
                "url": "https://example.org/current", "table_column": "Policy Rate (%)", "date_column": "Decision date"
            }]}))
            return type("Result", (), {"returncode": 0})()
        with patch("research_workspace.features.dashboard.domain.discovery.shutil.which", return_value="/test/codex"), patch("research_workspace.features.dashboard.domain.discovery.subprocess.run", side_effect=respond):
            result = discovery.discover("UK annual CPI", skip_known=True, rejected=rejected)
        self.assertEqual((result[0]["table_column"],result[0]["date_column"]), ("Policy Rate (%)", "Decision date"))

    def test_general_web_fallback_validates_unwrapped_links_and_deduplicates(self):
        url = "https://museum.example/visitor-count"
        encoded = quote(url, safe="")
        html = '<a class="result__a" href="//duckduckgo.com/l/?uddg=' + encoded + '">Annual count</a>'
        html += '<a class="result__a" href="' + url + '">Duplicate</a><a class="result__a" href="http://localhost">Local</a>'
        with patch.object(discovery, "_ai_search", side_effect=ValueError("AI unavailable")), patch.object(
                discovery, "fetch_page", return_value={"url": discovery._SEARCH, "html": html}):
            result = discovery.discover("How many visitors went to the museum?")
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0]["url"], result[0]["method"]), (url, "web_search"))

    def test_ambiguous_ai_response_does_not_trigger_search_for_another_metric(self):
        with patch.object(discovery, "_ai_search", side_effect=discovery._Clarification("Which quarter?")), patch.object(discovery, "_public_search") as search:
            with self.assertRaisesRegex(ValueError, "Which quarter"):
                discovery.discover("What are Sample Co earnings?")
        search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
