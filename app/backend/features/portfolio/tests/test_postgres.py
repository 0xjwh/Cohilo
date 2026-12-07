"""Exercise the native HTTP contract and concurrent saves in an isolated PostgreSQL schema."""

import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor


DSN = os.environ.get("WORKSPACE_TEST_DSN")


@unittest.skipUnless(DSN, "set WORKSPACE_TEST_DSN to a scratch PostgreSQL database")
class PortfolioPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from research_workspace.migrate import MIGRATIONS
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from research_workspace.features.portfolio.controller import create_router
        from research_workspace.features.portfolio.repository import PortfolioRepository

        schema = "portfolio_test_" + uuid.uuid4().hex
        with psycopg.connect(DSN) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

        def clean():
            with psycopg.connect(DSN) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

        cls.addClassCleanup(clean)
        cls.test_dsn = make_conninfo(DSN, options="-c search_path=" + schema)
        with psycopg.connect(cls.test_dsn) as db:
            db.execute((MIGRATIONS / "050_portfolio.sql").read_text())
        cls.repository = PortfolioRepository(cls.test_dsn)
        app = FastAPI()
        app.include_router(create_router(cls.repository))
        cls.client = TestClient(app)

    def test_roundtrip_revisions_and_conflicts(self):
        import psycopg
        fingerprint = "a" * 64
        first = {"source": {"sha256": fingerprint, "filename": "fixture.xlsx"}, "planningYears": [2030],
                 "groups": [{"id": "debt", "rows": [{"id": "d", "asset_class": "debt", "value": -125.65}]}]}
        base = "/portfolio/api"
        self.assertEqual(self.client.get(base + "/portfolio").json()["status"], "empty")
        first_id = self.repository.import_snapshot(first)
        self.assertEqual(self.repository.import_snapshot(first), first_id)
        self.assertEqual(self.client.get(base + "/portfolio").json(), first)
        path = base + "/draft?fingerprint=" + fingerprint
        self.assertEqual(self.client.get(path).json(), {"fingerprint": fingerprint, "draft": {}, "revision": 0})
        valid = {"2030": {"d": {"quantity": 0, "unit_price": -800}}}
        invalid = [
            {"2031": {}}, {"2030": {"missing": {"quantity": 1, "unit_price": None}}},
            {"2030": {"d": {"quantity": True, "unit_price": 0}}},
            {"2030": {"d": {"quantity": "1", "unit_price": 0}}},
            {"2030": {"d": {"quantity": 1}}},
            {"2030": {"d": {"quantity": 1, "unit_price": 0, "currency": "GBP"}}},
            {"2030": {"d": {"quantity": 10**15 + 1, "unit_price": 0}}},
            {"2030": {"d": {"quantity": 1, "unit_price": 500}}},
            {"2030": {"d": {"quantity": -1, "unit_price": None}}},
        ]
        for draft in invalid:
            self.assertEqual(self.client.put(path, json={"revision": 0, "draft": draft}).status_code, 422)
        with ThreadPoolExecutor(2) as workers:
            responses = list(workers.map(lambda _: self.client.put(path, json={"revision": 0, "draft": valid}), range(2)))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        self.assertEqual(self.client.get(path).json(), {"fingerprint": fingerprint, "draft": valid, "revision": 1})
        self.assertEqual(self.client.put(path, json={"revision": 1, "draft": valid}).json()["revision"], 1)
        partial = {"2030": {"d": {"quantity": 0.125, "unit_price": None}}}
        self.assertEqual(self.client.put(path, json={"revision": 1, "draft": partial}).json(),
                         {"fingerprint": fingerprint, "draft": partial, "revision": 2})
        new = {**first, "source": {"sha256": "b" * 64, "filename": "second.xlsx"}}
        self.repository.import_snapshot(new)
        self.repository.import_snapshot(first)
        self.assertEqual(self.client.get(base + "/portfolio").json(), new)
        self.assertEqual(self.client.put(path, json={"revision": 1, "draft": {}}).status_code, 409)
        self.assertEqual(self.client.get(path).json()["draft"], partial)
        with self.assertRaises(RuntimeError):
            with psycopg.connect(self.test_dsn) as db:
                self.repository.import_snapshot({**new, "source": {"sha256": "c" * 64}}, connection=db)
                raise RuntimeError("rollback test")
        self.assertEqual(self.client.get(base + "/portfolio").json(), new)
        self.assertEqual(self.client.get(base + "/draft?fingerprint=" + "c"*64).status_code, 404)
