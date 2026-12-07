"""The offline contract, proxy redirects and legacy HEAD methods use production route registration."""

import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from research_workspace.features.hub.domain.library import Library
from research_workspace.features.hub.domain.web_capture import capture_submission
from research_workspace.application import add_browser_pages, api_application
from research_workspace.features.dashboard.repository import DashboardStore
from research_workspace.features.valuation.repository import PostgresWorkspace
from research_workspace.openapi import serialized_contract
from research_workspace.settings import ROOT, Settings


class ContractTests(unittest.TestCase):
    def test_offline_contract_is_current_and_declares_request_errors(self):
        with patch("psycopg.connect", side_effect=AssertionError("Offline export opened PostgreSQL")):
            generated = serialized_contract()
        self.assertEqual((ROOT / "design/openapi.json").read_text(), generated)
        schema = json.loads(generated)
        self.assertEqual(schema["components"]["securitySchemes"]["workspaceBasic"]["scheme"], "basic")
        self.assertEqual(schema["paths"]["/health/live"]["get"]["security"], [])
        response = schema["paths"]["/hub/api/capture"]["post"]["responses"]["422"]
        self.assertEqual(response["content"]["application/json"]["schema"]["$ref"], "#/components/schemas/ErrorResponse")

    def test_tls_proxy_redirects_keep_public_origin_and_encoded_query(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "assets").mkdir()
            (root / "index.html").write_text("<html>workspace</html>")
            settings = Settings("dbname=offline", "https://research.test", root, root, root, password="test-only")
            library = Library(root)
            fixture = capture_submission(library, {"url": "https://example.org/reading", "text": "Offline fixture.",
                                         "files": [{"name": "note.txt", "content_base64": "bm90ZQ=="}]})
            app = api_application(settings, DashboardStore(settings.dsn), library, PostgresWorkspace(settings.dsn, root))
            add_browser_pages(app, root)
            auth = "Basic " + base64.b64encode(b"research:test-only").decode()
            with TestClient(app, base_url="http://research.test", headers={"Authorization": auth},
                            follow_redirects=False) as client:
                search = "?q=R%26D&q=UK%2FGB&blank="
                redirects = {path: path + "/" for path in ("/dashboard", "/valuation", "/hub", "/portfolio", "/trading")}
                redirects.update({"/": "/dashboard/", "/dashboard/configurations/": "/dashboard/configurations"})
                for path, target in redirects.items():
                    for method in ("GET", "HEAD"):
                        with self.subTest(path=path, method=method):
                            response = client.request(method, path + search)
                            self.assertEqual((response.status_code, response.headers["location"]), (308, target + search))
                            self.assertEqual(client.head(target).status_code, 200)
                record = "/hub/api/records/" + fixture["id"]
                with (patch("research_workspace.features.portfolio.repository.PortfolioRepository.snapshot", return_value={"groups": []}),
                      patch("research_workspace.features.trading.repository.TradingStore.state", return_value={"trades": []}),
                      patch("research_workspace.features.trading.controller.agent_available", return_value=False),
                      patch("research_workspace.features.trading.repository.TradingStore.get", return_value=({}, {"chart_context_days": 7})),
                      patch("research_workspace.features.trading.repository.TradingStore.get_chart", return_value={"candles": []})):
                    paths = ("/api/status", "/hub/api/status", "/hub/api/library", record,
                             record + "/attachments/0?revision=1", "/portfolio/api/portfolio",
                             "/trading/api/state", "/trading/api/chart?id=t")
                    for path in paths:
                        with self.subTest(path=path):
                            head = client.head(path)
                            self.assertEqual(head.status_code, 200)
                            self.assertEqual(head.content, b"")
                            self.assertEqual(int(head.headers["content-length"]), len(client.get(path).content))
