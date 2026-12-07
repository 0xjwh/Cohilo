"""Deployment boundaries, restart and all five tabs on disposable PostgreSQL."""

import base64
import os
import shutil
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from research_workspace.application import create_app
from research_workspace.manage import import_artifacts
from research_workspace.migrate import MIGRATIONS, migrate
from research_workspace.settings import ROOT, Settings


class FileImportTests(unittest.TestCase):
    def test_originals_are_retryable_and_collisions_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "old/StockValution"
            target = Path(tmp) / "new/StockValution"
            source.mkdir(parents=True)
            original = source / "evidence.pdf"
            original.write_bytes(b"Original fixture")
            self.assertEqual(import_artifacts(source, target)["files_copied"], 1)
            self.assertEqual(import_artifacts(source, target)["files_copied"], 0)
            original.write_bytes(b"Later edition")
            with self.assertRaisesRegex(ValueError, "different saved file"):
                import_artifacts(source, target)
            self.assertEqual((target / "evidence.pdf").read_bytes(), b"Original fixture")


@unittest.skipUnless(os.getenv("WORKSPACE_TEST_DSN"), "requires a disposable PostgreSQL server")
class DeploymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Use a random, test-owned database even when the supplied cluster is shared by QA suites.
        admin = os.environ["WORKSPACE_TEST_DSN"]
        name = "ws_test_" + uuid.uuid4().hex
        db = psycopg.connect(admin, autocommit=True)
        cls.addClassCleanup(db.close)
        db.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))
        cls.addClassCleanup(db.execute, psycopg.sql.SQL("DROP DATABASE {}").format(psycopg.sql.Identifier(name)))
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        evaluation = root / "EvaluationTool"
        cls.settings = Settings(make_conninfo(admin, dbname=name), "https://research.test",
                                root / "objects", evaluation, ROOT / "app/frontend/dist",
                                password="test-only", scheduler=False)
        cls.app = create_app(cls.settings)

    def client(self, app=None):
        credentials = base64.b64encode(b"research:test-only").decode()
        return TestClient(app or self.app, base_url=self.settings.origin,
                          headers={"Authorization": "Basic " + credentials})

    def test_access_and_invalid_requests(self):
        with TestClient(self.app, base_url=self.settings.origin) as anonymous:
            self.assertEqual(anonymous.get("/health/ready").status_code, 200)
            for path in ("/hub/", "/assets/workspace.js", "/openapi.json", "/dashboard/api/board"):
                self.assertEqual(anonymous.get(path).status_code, 401, path)
        with self.client() as client:
            path = "/valuation/api/requests"
            self.assertEqual(client.get(path, headers={"Host": "elsewhere.test"}).status_code, 403)
            self.assertEqual(client.post(path, json={"ticker": "ACME"}, headers={"Origin": "https://elsewhere.test"}).status_code, 403)
            self.assertEqual(client.post(path, content="ticker=ACME").status_code, 415)
            self.assertEqual(client.post(path, content=b'{"ticker":"A","ticker":"B"}',
                                         headers={"Content-Type": "application/json"}).status_code, 400)
            self.assertEqual(client.post(path, content=b'{"ticker":1e999}',
                                         headers={"Content-Type": "application/json"}).status_code, 400)
            self.assertEqual(client.post(path, json={"ticker": "A" * 40000}).status_code, 413)
            self.assertEqual(client.post(path, json={"ticker": "ACME", "unexpected": True}).status_code, 422)

    def test_shared_client_and_openapi(self):
        views = ("/dashboard/", "/dashboard/configurations", "/hub/", "/valuation/", "/trading/", "/portfolio/")
        with self.client() as client:
            pages = [client.get(path) for path in views]
            self.assertTrue(all(p.status_code == 200 for p in pages))
            self.assertEqual(len({p.content for p in pages}), 1)
            self.assertIn('id="workspace-root"', pages[0].text)
            self.assertEqual(client.get("/assets/workspace.js").status_code, 200)
            self.assertEqual(client.get("/dashboard/api/board").json()["monitors"], [])
            self.assertEqual(client.get("/portfolio/api/portfolio").json()["status"], "empty")
            with patch("research_workspace.features.trading.controller.agent_available", return_value=False):
                self.assertEqual(client.get("/trading/api/state").json()["trades"], [])
            schema = client.get("/openapi.json").json()["paths"]
            for endpoint in ("/dashboard/api/move", "/hub/api/capture", "/valuation/api/requests",
                             "/portfolio/api/draft", "/trading/api/trades"):
                self.assertIn(endpoint, schema)

    def test_context_survives_restart_without_changing_financial_request(self):
        with self.client() as client:
            captured = client.post("/hub/api/capture", json={
                "url": "https://example.org/test", "text": "A supplied piece of research.",
                "files": [{"name": "note.txt", "content_base64": base64.b64encode(b"original").decode()}],
            })
            self.assertEqual(captured.status_code, 200, captured.text)
            hub_id = captured.json()["id"]
            record = client.post("/valuation/api/requests", json={"ticker": "TEST"}).json()["record"]
            path = f"/api/valuation/records/{record['id']}/hub-links"
            self.assertEqual(client.post(path, json={"hub_id": hub_id, "revision": 1}).status_code, 200)
            self.assertEqual(client.post("/hub/api/review", json={
                "id": hub_id, "expected_revision": 1, "tags": "accept", "weight": 1,
            }).status_code, 200)
        with self.client(create_app(self.settings)) as restarted:
            link = restarted.get(path).json()["links"][0]
            self.assertEqual((link["revision"], link["role"], link["weight"]), (1, "attributed_context", None))
            attachment = restarted.get(f"/hub/api/records/{hub_id}/attachments/0?revision=1&download=1")
            self.assertEqual(attachment.content, b"original")
            request = restarted.get("/valuation/api/file", params={"record": record["id"], "path": record["files"][0]["path"]})
            self.assertEqual(request.json()["inputs"], {"ticker": "TEST"})
            self.assertEqual(restarted.delete(path + f"/{hub_id}/1").json(), {"links": []})

    def test_remote_deployment_requires_tls_and_authentication(self):
        with self.assertRaises(ValueError):
            replace(self.settings, password="")
        with self.assertRaises(ValueError):
            replace(self.settings, origin="http://research.test")

    def test_failed_schema_upgrade_rolls_back_and_a_changed_migration_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "migrations"
            shutil.copytree(MIGRATIONS, scripts)
            (scripts / "900_create.sql").write_text("CREATE TABLE workspace_release_test (id integer)")
            (scripts / "901_fail.sql").write_text("SELECT 1/0")
            with patch("research_workspace.migrate.MIGRATIONS", scripts):
                with self.assertRaises(psycopg.errors.DivisionByZero):
                    migrate(self.settings.dsn)
                with psycopg.connect(self.settings.dsn) as db:
                    self.assertIsNone(db.execute("SELECT to_regclass('workspace_release_test')").fetchone()[0])
                    self.assertIsNone(db.execute("SELECT name FROM workspace_migrations WHERE name='900_create.sql'").fetchone())
                first = sorted(scripts.glob("*.sql"))[0]
                first.write_text(first.read_text() + "\n-- changed after publication\n")
                with self.assertRaisesRegex(RuntimeError, "Applied migration was modified"):
                    migrate(self.settings.dsn)

    def test_database_outage_changes_readiness_and_preserves_liveness(self):
        with self.client() as client, patch("research_workspace.application.psycopg.connect",
                                           side_effect=psycopg.OperationalError("fixture outage")):
            self.assertEqual(client.get("/health/ready").status_code, 503)
            self.assertEqual(client.get("/health/live").json()["status"], "live")
