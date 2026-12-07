"""Verify the portfolio route boundary without opening stores or network listeners."""

import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from research_workspace.features.portfolio.domain.server import routes_for


class Request:
    def __init__(self, *, method="GET", headers=None):
        self.command = method
        self.headers = {"Host": "127.0.0.1:8790", **(headers or {})}
        self.server = SimpleNamespace(server_port=8790)
        self.wfile = BytesIO()
        self.response_headers = {}

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        self.response_headers[name] = value

    def end_headers(self):
        pass


class PortfolioRouteTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data_path = Path(temp.name) / "snapshot.json"
        self.routes = routes_for(data_path=self.data_path)

    def request(self, path="/api/portfolio", *, method="GET", headers=None):
        request = Request(method=method, headers=headers)
        self.routes(request, path, {})
        return request

    def test_missing_snapshot_reports_empty_without_creating_a_file(self):
        response = self.request()
        self.assertEqual(response.status, 200)
        payload = json.loads(response.wfile.getvalue())
        self.assertEqual(payload["status"], "empty")
        self.assertEqual(payload["groups"], [])
        self.assertIsNone(payload["source"])
        self.assertFalse(self.data_path.exists())

    def test_invalid_snapshot_does_not_leak_path_or_return_success(self):
        for content in (b"not JSON", b"[]", b'{"value":NaN}', b'{"value":1e999}'):
            with self.subTest(content=content):
                self.data_path.write_bytes(content)
                response = self.request()
                self.assertEqual(response.status, 500)
                self.assertNotIn(str(self.data_path).encode(), response.wfile.getvalue())
                self.assertEqual(self.data_path.read_bytes(), content)

    def test_origin_and_method_checks_apply_without_the_workspace_shell(self):
        for headers in ({"Host": "foreign.test"}, {"Origin": "https://foreign.test"},
                        {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request(headers=headers).status, 403)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                response = self.request(method=method)
                self.assertEqual(response.status, 405)
                self.assertEqual(response.response_headers["Allow"], "GET, HEAD")
        self.assertFalse(self.data_path.exists())

    def test_paths_are_explicitly_allowlisted(self):
        for path in ("/README.md", "/../snapshot.json", "/data/portfolio/snapshot.json",
                     "/%2e%2e/snapshot.json"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path).status, 404)

    def test_top_level_launch_link_does_not_allow_cross_site_data_reads(self):
        navigation = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                      "Sec-Fetch-Dest": "document"}
        page = self.request("/", headers=navigation)
        self.assertEqual(page.status, 200)
        self.assertIn(b"Open Portfolio in Cohilo", page.wfile.getvalue())
        self.assertEqual(page.response_headers["X-Frame-Options"], "DENY")
        for path in ("/api/portfolio", "/app.js", "/styles.css"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, headers=navigation).status, 403)
        for headers in (
            {"Sec-Fetch-Site": "cross-site"},
            {**navigation, "Sec-Fetch-Dest": "iframe"},
            {**navigation, "Sec-Fetch-Mode": "cors"},
            {**navigation, "Host": "foreign.test"},
            {**navigation, "Origin": "https://foreign.test"},
        ):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("/", headers=headers).status, 403)


if __name__ == "__main__":
    unittest.main()
