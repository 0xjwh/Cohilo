import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from research_workspace.features.valuation.domain.chat import answer


class RecordChatTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "ticker": "TEST", "kind": "forecast", "title": "Forecasts", "date": "2026-11-30",
            "summary": "Two remaining forecast years have no data.",
            "periods": [
                {"year": "FY2027", "eps": "$5.00", "eps_source": "$5.00 (Publisher A), adjusted",
                 "revenue": "$10.00B"},
                {"year": "FY2028", "eps": "—", "revenue": "—"},
            ],
            "details": [], "metrics": [], "files": [{"label": "Source comparison", "path": "private/path"}],
        }

    def test_metric_followup_keeps_year_source_and_missing_values(self):
        first = "What is EPS for FY2027?"
        self.assertIn("$5.00 (Publisher A), adjusted", answer(self.record, [], first, []))
        followup = answer(self.record, [], "And 2028?", [{"role": "user", "content": first}])
        self.assertEqual(followup, "FY2028 — EPS unavailable.")

    def test_provider_questions_use_the_requested_year_and_metric(self):
        limited = {"status": "access_restricted", "value": None, "reason": "The subscription did not cover this endpoint."}
        available = {"status": "accepted", "value": "$5.00", "reason": "The fiscal year and basis match."}
        self.record["providerMatrix"] = [
            {"provider": "Financial Modeling Prep", "providerId": "fmp", "year": "FY2029",
             "eps": limited, "revenue": limited},
            {"provider": "Example", "providerId": "example", "year": "FY2028",
             "eps": available, "revenue": available},
        ]
        reply = answer(self.record, [], "Why is FMP EPS missing in FY29?", [])
        self.assertIn("Financial Modeling Prep", reply)
        self.assertIn("FY2029", reply)
        self.assertIn(limited["reason"], reply)
        self.assertNotIn("Revenue", reply)
        self.assertNotIn("Example", reply)

    def test_passes_only_selected_evidence_and_chat_to_explicit_cli(self):
        def cli(command, **arguments):
            payload = json.loads(arguments["input"])
            self.assertEqual("TEST", payload["record"]["ticker"])
            self.assertEqual("Earlier question", payload["recent_messages"][0]["content"])
            self.assertNotIn("private/path", arguments["input"])
            self.assertNotIn("FMP_API_KEY", arguments["env"])
            self.assertIn("--ephemeral", command)
            Path(command[command.index("--output-last-message") + 1]).write_text("Model reply")
            return subprocess.CompletedProcess(command, 0)

        with patch("research_workspace.features.valuation.domain.chat.agent_available", return_value=True), patch("research_workspace.features.valuation.domain.chat.codex_binary", return_value="codex"), patch("research_workspace.features.valuation.domain.chat.subprocess.run", side_effect=cli):
            messages = [{"role": "user", "content": "Earlier question"}]
            self.assertEqual("Model reply", answer(self.record, [], "What changed?", messages, True))
