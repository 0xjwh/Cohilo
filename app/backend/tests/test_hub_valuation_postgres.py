"""Run against a disposable PostgreSQL DSN. Each case owns a fresh schema and files."""

import hashlib
import errno
import io
import json
import os
import shutil
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


from research_workspace.paths import ROOT
DSN = os.environ.get("WORKSPACE_TEST_DSN")


@unittest.skipUnless(DSN, "WORKSPACE_TEST_DSN is required for isolated PostgreSQL tests")
class HubValuationPostgresTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from research_workspace.features.hub.repository import PostgresLibrary
        from research_workspace.features.valuation.repository import PostgresWorkspace

        self.schema = "hub_valuation_test_" + uuid.uuid4().hex
        with psycopg.connect(DSN, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        self.dsn = make_conninfo(DSN, options=f"-c search_path={self.schema}")
        with psycopg.connect(self.dsn) as db:
            for name in ("030_hub.sql", "040_valuation.sql", "060_agent_jobs.sql", "070_valuation_reviews.sql"):
                db.execute((ROOT / "app/backend/migrations" / name).read_text())

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name).resolve()
        self.hub = PostgresLibrary(self.dsn, self.temp / "hub")
        self.desk = self.temp / "desk"
        self.desk.mkdir()
        self.workspace = PostgresWorkspace(self.dsn, self.desk)

    def drop_schema(self):
        import psycopg
        from psycopg import sql
        with psycopg.connect(DSN, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def capture(self, library):
        fixture = json.loads((ROOT / "app/backend/features/hub/examples/capture.json").read_text())
        (self.temp / "attachment.txt").write_text("Fictional lab notes")
        fixture["attachments"].append({"name": "Notes", "kind": "document", "url": None,
                                       "local_file": "attachment.txt", "status": "available", "note": None})
        return library.capture(fixture, self.temp)

    def test_hub_import_revision_history_blobs_duplicates_search_and_conflict(self):
        from research_workspace.features.hub.domain.library import Library
        source = Library(self.temp / "original")
        original = self.capture(source)
        identity = original["id"]
        update = source.review({"id": identity, "expected_revision": 1, "tags": "accept", "weight": -1})
        self.assertEqual(self.hub.import_library(source.root)["inserted_revisions"], 2)
        self.assertEqual(self.hub.import_library(source.root)["unchanged_revisions"], 2)
        self.assertEqual(self.hub.revision(identity, 1), original)
        self.assertEqual(self.capture(self.hub), update)
        self.assertEqual(self.hub.search({"reviewed_only": True})["items"], [update])
        self.assertEqual(len(self.hub.tags()["all_tags"]), 5)
        export = self.temp / "reading"
        self.hub.export({}, export)
        self.assertEqual((export / original["attachments"][1]["blob_path"]).read_bytes(), b"Fictional lab notes")
        # Reusing a revision number for different source content cannot replace its published revision.
        path = source.records / identity / "1.json"
        path.write_text(json.dumps({**original, "summary": "A changed summary"}))
        with self.assertRaisesRegex(ValueError, "Conflicting content"):
            self.hub.import_library(source.root)
        self.assertEqual(self.hub.revision(identity, 1), original)
        self.assertEqual(self.hub.latest(identity), update)

    def test_hub_concurrent_reviews_preserve_one_winner(self):
        saved = self.capture(self.hub)
        def review(weight):
            try:
                return self.hub.review({"id": saved["id"], "expected_revision": 1, "weight": weight})
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            winners = [r for r in pool.map(review, [1, -1]) if r]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.hub.latest(saved["id"]), winners[0])
        self.assertIsNone(self.hub.revision(saved["id"], 1)["weight"])

    def test_deployed_cli_reads_the_same_repositories_and_nested_blob_mount(self):
        from research_workspace.data_cli import main
        real_link = os.link

        def same_volume_only(source, destination):
            if Path(source).parent != Path(destination).parent:
                raise OSError(errno.EXDEV, "cross-device link")
            real_link(source, destination)

        with patch("research_workspace.features.hub.domain.library.os.link", side_effect=same_volume_only):
            item = self.capture(self.hub)
        record = self.workspace.create("CLI")
        env = {"DATABASE_URL": self.dsn, "WORKSPACE_FILE_ROOT": str(self.temp),
               "WORKSPACE_VALUATION_ROOT": str(self.desk), "WORKSPACE_ORIGIN": "http://localhost:8790"}
        with patch.dict(os.environ, env):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["hub", "get", item["id"]]), 0)
            self.assertEqual(json.loads(out.getvalue()), item)
            out = io.StringIO()
            with redirect_stdout(out):
                main(["valuation", "history"])
            self.assertEqual(json.loads(out.getvalue())[0]["id"], record["id"])

    def test_valuation_index_dispatch_and_imported_chat(self):
        from research_workspace.features.valuation.domain.workspace import Workspace, Conflict
        from research_workspace.features.valuation.repository import PostgresWorkspace
        thread = str(uuid.uuid4())
        legacy = Workspace(self.desk, thread)
        record = legacy.create("DEMO")
        rid = record["id"]
        legacy.save_turn(rid, 0, "Status?", "Pending")
        self.assertEqual(self.workspace.index_records(), {"indexed_records": 1})
        self.assertEqual(self.workspace.import_private_state(legacy.db)["messages"], 2)
        self.assertEqual(self.workspace.import_private_state(legacy.db), {"messages": 0, "settings": 0, "dispatches": 0})
        self.assertEqual(self.workspace.thread, thread)
        self.assertEqual(legacy.messages(rid), self.workspace.messages(rid))
        self.workspace.save_turn(rid, 2, "Continue?", "Review")
        self.assertEqual(len(PostgresWorkspace(self.dsn, self.desk).messages(rid)), 4)
        with self.assertRaises(Conflict):
            self.workspace.save_turn(rid, 2, "Duplicate", "Duplicate")
        self.workspace.claim_dispatch(rid)
        with self.assertRaises(Conflict):
            self.workspace.claim_dispatch(rid)
        self.workspace.mark_dispatch(rid, "uncertain")
        self.assertEqual(self.workspace.get(rid)["dispatchStatus"], "uncertain")
        self.assertEqual(len(legacy.messages(rid)), 2)

    def test_handoff_is_pinned_verified_and_separate_from_financial_evidence(self):
        import psycopg
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from research_workspace.features.valuation.evidence_controller import router
        from research_workspace.features.valuation.evidence import ResearchContext
        app = FastAPI()
        app.include_router(router(ResearchContext(self.workspace, self.hub)))
        item = self.capture(self.hub)
        record = self.workspace.create("DEMO")
        self.assertFalse((self.desk / ".evaluation-app").exists())
        request_file = self.workspace.attachment(record["id"], record["files"][0]["path"])
        before = hashlib.sha256(request_file.read_bytes()).digest()
        url = f"/api/valuation/records/{record['id']}/hub-links"
        selection = {"hub_id": item["id"], "revision": 1}
        with TestClient(app) as client:
            self.assertEqual(client.get(url).json(), {"links": []})
            self.assertEqual(client.get(url.replace(record["id"], "0" * 24)).status_code, 404)
            response = client.post(url, json=selection)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["links"][0]["role"], "attributed_context")
            self.hub.review({"id": item["id"], "expected_revision": 1, "weight": 2})
            self.assertEqual(client.post(url, json=selection).json(), response.json())
            self.assertIsNone(client.get(url).json()["links"][0]["weight"])
            self.assertEqual(client.post(url, json={**selection, "revision": 99}).status_code, 404)
            self.assertEqual(client.post(url, json={**selection, "role": "forecast"}).status_code, 422)
            with psycopg.connect(self.dsn) as db:
                bundle = db.execute("SELECT bundle FROM valuation_hub_links").fetchone()[0]
            self.assertEqual(bundle["items"], [item])
            (self.hub.root / item["attachments"][1]["blob_path"]).write_bytes(b"corrupt")
            self.assertEqual(client.post(url, json={**selection, "revision": 2}).status_code, 409)
            self.assertEqual(client.delete(f"{url}/{item['id']}/1").json(), {"links": []})
        self.assertEqual(hashlib.sha256(request_file.read_bytes()).digest(), before)
        self.assertEqual(self.workspace.get(record["id"])["status"], "pending")
        self.assertEqual(self.hub.latest(item["id"], materialize=False)["revision"], 2)

    def test_legacy_revision_exports_through_the_same_context_service(self):
        from research_workspace.features.hub.domain.library import item_id
        from research_workspace.features.valuation.evidence import ResearchContext
        fixture = json.loads((ROOT / "app/backend/features/hub/examples/capture.json").read_text())
        hub_id = item_id(fixture["source"]["url"])
        tags = [fixture["suggested_tags"][level][0] for level in ("domain", "field", "subject", "topic", "focus")]
        old = {**fixture, "id": hub_id, "schema_version": "1.0", "revision": 1, "attachments": [],
               "suggested_tags": tags, "reviewed_tags": tags, "weight": -1, "weight_reason": "Sparse data"}
        source = self.temp / "legacy"
        folder = source / "records" / hub_id
        folder.mkdir(parents=True)
        (folder / "1.json").write_text(json.dumps(old))
        self.hub.import_library(source)
        rid = self.workspace.create("TEST")["id"]
        context = ResearchContext(self.workspace, self.hub)
        pin, = context.pin(rid, hub_id, 1)
        self.hub.upgrade(hub_id)
        self.assertEqual(context.list_links(rid), [pin])
        self.assertEqual(pin.bundle["items"][0]["schema_version"], "4.0")
        self.assertEqual(pin.attribution()["weight_reason"], old["weight_reason"])
        self.assertEqual(self.hub.original_revision(hub_id, 1), old)
