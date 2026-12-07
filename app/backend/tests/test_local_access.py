"""Local development skips browser login while retaining request and worker boundaries."""

import base64
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from research_workspace.http_policy import BrowserPolicy
from research_workspace.paths import ROOT
from research_workspace.settings import Settings


class LocalAccessTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings("dbname=access_test", "https://research.local:8443",
                                 Path("/tmp/files"), Path("/tmp/valuation"), Path("/tmp/frontend"),
                                 password="existing-browser-password", local_development=True,
                                 runner_token="w" * 32)

    def client(self, settings=None):
        async def endpoint(request):
            return JSONResponse({"ok": True})

        app = Starlette(routes=[Route("/{path:path}", endpoint, methods=["GET", "POST"])])
        settings = settings or self.settings
        app.add_middleware(BrowserPolicy, settings=settings)
        return TestClient(app, base_url=settings.origin)

    def test_local_pages_apis_and_files_open_without_browser_credentials(self):
        with self.client() as client:
            for path in ("/dashboard/", "/hub/", "/valuation/", "/portfolio/", "/trading/",
                         "/assets/workspace.js", "/openapi.json", "/dashboard/api/board",
                         "/hub/api/records/test/attachments/0"):
                response = client.get(path)
                self.assertEqual(response.status_code, 200, path)
                self.assertNotIn("www-authenticate", response.headers)
            self.assertEqual(client.post("/portfolio/api/draft", json={}).status_code, 200)

    def test_local_mode_keeps_host_origin_and_worker_checks(self):
        with self.client() as client:
            self.assertEqual(client.get("/dashboard/", headers={"Host": "foreign.local"}).status_code, 403)
            self.assertEqual(client.post("/portfolio/api/draft", json={},
                                         headers={"Origin": "https://foreign.local"}).status_code, 403)
            self.assertEqual(client.get("/dashboard/api/board",
                                        headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
            self.assertEqual(client.post("/internal/agent-jobs/claim", json={}).status_code, 401)
            self.assertEqual(client.post("/internal/agent-jobs/claim", json={},
                                         headers={"Authorization": "Bearer " + "w" * 32}).status_code, 200)

    def test_hosted_login_can_be_reenabled_with_existing_password(self):
        with self.client(replace(self.settings, local_development=False)) as client:
            response = client.get("/dashboard/")
            self.assertEqual(response.status_code, 401)
            self.assertIn("Basic", response.headers["www-authenticate"])
            credential = base64.b64encode(b"research:existing-browser-password").decode()
            self.assertEqual(client.get("/dashboard/", headers={"Authorization": "Basic " + credential}).status_code, 200)

    def test_nonloopback_requires_https_and_hosted_mode_requires_password(self):
        replace(self.settings, password="")
        with self.assertRaises(ValueError):
            replace(self.settings, password="", local_development=False)
        with self.assertRaises(ValueError):
            replace(self.settings, origin="http://research.local:8443")

    def test_environment_opt_in_is_explicit(self):
        env = {"DATABASE_URL": "dbname=access_test", "WORKSPACE_ORIGIN": self.settings.origin}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ValueError):
                Settings.from_env()
            os.environ["WORKSPACE_LOCAL_DEVELOPMENT"] = "1"
            self.assertTrue(Settings.from_env().local_development)


class SetupCredentialsTests(unittest.TestCase):
    def create_env(self, directory, *args):
        return subprocess.run([sys.executable, str(ROOT / "deploy/create_env.py"), *args],
                              cwd=directory, capture_output=True, text=True)

    def test_fresh_local_setup_needs_no_browser_password_and_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.create_env(tmp).returncode, 0)
            destination = Path(tmp) / "deploy.env"
            content = destination.read_text()
            self.assertIn("WORKSPACE_LOCAL_DEVELOPMENT=1", content)
            self.assertNotIn("WORKSPACE_PASSWORD=", content)
            self.assertIn("POSTGRES_PASSWORD=", content)
            self.assertIn("WORKSPACE_RUNNER_TOKEN=", content)
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
            self.assertNotEqual(self.create_env(tmp, "--require-login").returncode, 0)
            self.assertEqual(destination.read_text(), content)

    def test_hosted_setup_generates_a_separate_browser_credential(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.create_env(tmp, "--require-login").returncode, 0)
            content = (Path(tmp) / "deploy.env").read_text()
            self.assertIn("WORKSPACE_LOCAL_DEVELOPMENT=0", content)
            self.assertIn("WORKSPACE_PASSWORD=", content)
