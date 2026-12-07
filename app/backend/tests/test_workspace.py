"""Exercise mounted HTTP routes against isolated stores without binding a network port."""

import base64
import json
import os
import shutil
import unittest
from html.parser import HTMLParser
from http.client import parse_headers
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode, urljoin

from research_workspace.features.dashboard.domain.store import Store
from research_workspace.features.valuation.domain.workspace import Workspace
from research_workspace.features.hub.domain.library import Library
from research_workspace.server import Stores, WorkspaceHandler, sections_for


from research_workspace.paths import ROOT
HOST = "127.0.0.1:8790"


class StreamHandler(WorkspaceHandler):
    """Replace only the socket streams. Keep the production HTTP parser and routing."""

    def setup(self):
        self.rfile, self.wfile = self.request

    def finish(self):
        pass


class PageLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []
        self.links = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and "src" in attrs:
            self.assets.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.assets.append(attrs["href"])
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])


class WorkspaceHTTPTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        self.paths = Stores(directory / "board.sqlite", directory / "library", directory / "valuation")
        self.paths.valuation.mkdir()
        self.board = Store(self.paths.board)
        self.library = Library(self.paths.library)
        self.valuation = Workspace(self.paths.valuation)
        self.portfolio_data_path = directory / "portfolio" / "snapshot.json"
        self.trading_data_dir = directory / "trading"
        with patch("research_workspace.features.valuation.domain.chat.agent_available", return_value=False):
            sections = sections_for(
                self.board, self.library, self.valuation, portfolio_data_path=self.portfolio_data_path,
                trading_data_dir=self.trading_data_dir,
            )
        self.server = SimpleNamespace(server_port=8790, status=self.paths.status(), sections=sections)

    def request(self, method, path, payload=None, **headers):
        body = b"" if payload is None else json.dumps(payload).encode()
        fields = {"Host": HOST, "Content-Type": "application/json", "Content-Length": str(len(body)), **headers}
        head = [f"{method} {path} HTTP/1.0", *(f"{name}: {value}" for name, value in fields.items())]
        message = "\r\n".join(head).encode() + b"\r\n\r\n" + body
        reply = BytesIO()
        StreamHandler((BytesIO(message), reply), ("127.0.0.1", 1), self.server)
        reply.seek(0)
        status = int(reply.readline().split()[1])
        fields = parse_headers(reply)
        return status, fields, reply.read()

    def api(self, method, path, payload=None, *, status=200, **headers):
        code, fields, body = self.request(method, path, payload, **headers)
        self.assertEqual(code, status, body)
        self.assertEqual(fields.get_content_type(), "application/json")
        return json.loads(body)

    def test_redirects_and_store_identity(self):
        self.assertEqual(self.api("GET", "/api/status"), self.paths.status())
        for path, expected in [("/", "/dashboard/"), ("/hub?view=queue", "/hub/?view=queue"),
                               ("/portfolio", "/portfolio/"),
                               ("/valuation", "/valuation/"), ("/dashboard/configurations/?id=1&x=2",
                                                             "/dashboard/configurations?id=1&x=2")]:
            with self.subTest(path=path):
                status, headers, _ = self.request("GET", path)
                self.assertEqual(status, 308)
                self.assertEqual(urljoin(path, headers["Location"]), expected)

    def test_relative_store_overrides_keep_each_apps_data_location(self):
        with patch.dict(os.environ, {"DASHBOARD_DB": "boards/private.sqlite", "INFORMATION_HUB_STORE": "reading"}):
            stores = Stores.defaults()
        self.assertEqual(stores.board, ROOT / "data/dashboard/boards/private.sqlite")
        self.assertEqual(stores.library, ROOT / "data/hub/reading")
        self.assertEqual(stores.valuation, ROOT / "data/valuation")

    def test_section_links_and_assets_resolve_from_each_page(self):
        sections = {"/dashboard/", "/hub/", "/valuation/", "/portfolio/", "/trading/"}
        for path in ("/dashboard/", "/dashboard/configurations?id=1", "/hub/?view=queue", "/valuation/", "/portfolio/", "/trading/"):
            with self.subTest(path=path):
                status, fields, body = self.request("GET", path)
                self.assertEqual((status, fields.get_content_type()), (200, "text/html"))
                page = PageLinks()
                page.feed(body.decode())
                self.assertTrue(sections.issubset({urljoin(path, link) for link in page.links}))
                assets = [urljoin(path, asset) for asset in page.assets]
                self.assertIn("/navigation.css", assets)
                self.assertTrue(any(asset.endswith(".js") for asset in assets))
                for asset in assets:
                    status, headers, _ = self.request("GET", asset)
                    self.assertEqual(status, 200, asset)
                    self.assertTrue(headers.get_content_type() in ("text/css", "text/javascript",
                                                                   "application/javascript"), asset)

    def test_portfolio_mount_reads_only_the_bound_temporary_snapshot(self):
        self.assertEqual(self.api("GET", "/portfolio/api/portfolio")["status"], "empty")
        snapshot = {
            "status": "ready", "source": {"name": "Synthetic.xlsx"},
            "groups": [{"id": "sample", "rows": [{"ticker": "TEST", "price": None}]}],
            "issues": [],
        }
        self.portfolio_data_path.parent.mkdir()
        original = json.dumps(snapshot).encode()
        self.portfolio_data_path.write_bytes(original)
        self.assertEqual(self.api("GET", "/portfolio/api/portfolio?path=/etc/passwd"), snapshot)
        self.assertEqual(self.portfolio_data_path.read_bytes(), original)
        status, headers, body = self.request("HEAD", "/portfolio/api/portfolio")
        self.assertEqual((status, body), (200, b""))
        self.assertGreater(int(headers["Content-Length"]), 0)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_portfolio_rejects_mutations_cross_site_access_and_unlisted_files(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                status, headers, body = self.request(method, "/portfolio/api/portfolio", {"groups": []})
                self.assertEqual(status, 405, body)
                self.assertEqual(headers["Allow"], "GET, HEAD")
        self.assertFalse(self.portfolio_data_path.exists())
        self.api("GET", "/portfolio/api/portfolio", **{"Sec-Fetch-Site": "cross-site"}, status=403)
        self.api("GET", "/portfolio/api/portfolio", Origin="https://foreign.test", status=403)
        for path in ("/portfolio/.portfolio-data/snapshot.json", "/portfolio/../README.md",
                     "/portfolio/%2e%2e/README.md", "/portfolio/api/workspace"):
            with self.subTest(path=path):
                self.api("GET", path, status=404)

    def test_dashboard_move_updates_the_existing_board(self):
        monitor = self.board.create("metric", "Example series", {}, [])
        position = {"x": 56, "y": 85}
        self.api("POST", "/dashboard/api/move", {"id": monitor["id"], **position})
        saved, = self.api("GET", "/dashboard/api/board")["monitors"]
        self.assertEqual(saved["position"], position)
        self.assertEqual(Store(self.paths.board).get(monitor["id"])["position"], position)

    def test_trading_mount_uses_isolated_records_and_persistent_rules(self):
        result = self.api("GET", "/trading/api/state")
        self.assertEqual(result["trades"], [])
        rules = result["rules"]
        rules["minimum_reward_risk"] = 3
        self.api("POST", "/trading/api/rules", {"rules": rules, "revision": rules["revision"]})
        self.assertEqual(self.api("GET", "/trading/api/state")["rules"]["minimum_reward_risk"], 3)
        self.assertTrue((self.trading_data_dir / "journal.json").exists())
        self.api("POST", "/trading/api/rules", {"rules": rules, "revision": rules["revision"]}, status=409)
        self.api("GET", "/trading/api/state", Origin="https://foreign.test", status=403)
        self.api("GET", "/trading/.trading-data/journal.json", status=404)

    def test_hub_capture_and_attachment_use_the_existing_library(self):
        attachment = b"Original attachment\n<!-- workspace-navigation -->"
        saved = self.api("POST", "/hub/api/capture", {
            "url": "https://example.org/reading", "text": "Supplied research notes.",
            "files": [{"name": "notes.txt", "content_base64": base64.b64encode(attachment).decode()}],
        })
        self.assertEqual(Library(self.paths.library).latest(saved["id"]), saved)
        record_path = "/hub/api/records/" + saved["id"]
        self.assertEqual(self.api("GET", record_path + "?revision=1"), saved)
        status, fields, body = self.request("GET", record_path + "/attachments/0?revision=1&download=1")
        self.assertEqual((status, body), (200, attachment))
        self.assertEqual(fields.get_content_disposition(), "attachment")

    def test_valuation_request_writes_the_original_contract_and_is_readable(self):
        record = self.api("POST", "/valuation/api/requests", {"ticker": "IDX"}, status=201)["record"]
        self.assertEqual(Workspace(self.paths.valuation).get(record["id"]), record)
        self.assertEqual(self.api("GET", "/valuation/api/workspace")["records"], [record])
        query = urlencode({"record": record["id"], "path": record["files"][0]["path"]})
        data = self.api("GET", "/valuation/api/file?" + query)
        self.valuation.validate_request(data)
        self.assertEqual(data["inputs"], {"ticker": "IDX"})

    def test_archived_html_keeps_original_bytes_and_sandbox(self):
        ticker = self.paths.valuation / "StockValution/IDX"
        report = ticker / "HTML/IDX_saved_r1.html"
        report.parent.mkdir(parents=True)
        original = b"<html><body><!-- workspace-navigation -->Original report</body></html>"
        report.write_bytes(original)
        (ticker / "IDX_saved_r1.json").write_text(json.dumps({
            "ticker": "IDX", "analysis_cutoff": "2026-01-01T00:00:00Z", "revision": 1,
            "run_id": "saved", "data_points": [],
        }))
        record, = self.api("GET", "/valuation/api/workspace")["records"]
        query = urlencode({"record": record["id"], "path": report.relative_to(self.paths.valuation).as_posix()})
        status, fields, body = self.request("GET", "/valuation/api/file?" + query)
        self.assertEqual((status, body), (200, original))
        policy = fields["Content-Security-Policy"]
        self.assertIn("sandbox", policy)
        self.assertNotIn("allow-same-origin", policy)

    def test_route_and_origin_boundaries(self):
        self.api("GET", "/api/status", Host="foreign.test", status=403)
        self.api("POST", "/valuation/api/requests", {"ticker": "IDX"}, Origin="https://foreign.test", status=403)
        self.api("GET", "/valuation/api/workspace", **{"Sec-Fetch-Site": "cross-site"}, status=403)
        self.assertEqual(self.api("GET", "/valuation/api/workspace")["records"], [])
        self.api("POST", "/dashboard/api/move", {}, **{"Content-Type": "text/plain"}, status=415)
        for path in ("/api/board", "/dashboard/api/library", "/hub/api/workspace", "/valuation/api/board"):
            with self.subTest(path=path):
                self.api("GET", path, status=404)


if __name__ == "__main__":
    unittest.main()
