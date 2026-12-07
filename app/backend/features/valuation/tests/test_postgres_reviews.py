"""The deployed review workflow must recover from SQL alone and keep original evidence immutable."""

from concurrent.futures import ThreadPoolExecutor
import json
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
import uuid

import psycopg
from psycopg.conninfo import make_conninfo

from research_workspace.migrate import migrate
from research_workspace.features.valuation.domain.workspace import Conflict, Workspace
from research_workspace.features.valuation.paths import RESOURCE_ROOT
from research_workspace.features.valuation.repository import PostgresWorkspace
from research_workspace.features.valuation.tests.fixtures import saved_company, save_earnings, service_output


def stage(snapshot, name="company_metadata"):
    return next(item for item in snapshot["stages"] if item["id"] == name)


def postgres_tool(name):
    program = shutil.which(name)
    if program:
        return Path(program)
    try:
        import pgserver
    except ImportError:
        return None
    path = Path(pgserver.__file__).parent / "pginstall/bin" / name
    return path if path.is_file() else None


@unittest.skipUnless(os.getenv("WORKSPACE_TEST_DSN"), "requires disposable PostgreSQL")
class SQLReviewTests(unittest.TestCase):
    def database(self):
        admin = os.environ["WORKSPACE_TEST_DSN"]
        name = "review_" + uuid.uuid4().hex
        with psycopg.connect(admin, autocommit=True) as db:
            db.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))

        def drop():
            with psycopg.connect(admin, autocommit=True) as db:
                db.execute(psycopg.sql.SQL("DROP DATABASE {}").format(psycopg.sql.Identifier(name)))
        self.addCleanup(drop)
        return make_conninfo(admin, dbname=name)

    def setUp(self):
        self.dsn = self.database()
        migrate(self.dsn)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = PostgresWorkspace(self.dsn, self.root)

    def legacy_result(self):
        old = Workspace(self.root)
        record = old.create("EXAMPLE")
        rid = record["id"]
        workflow = old.stage_workflow()
        snap = workflow.update(rid, "company_metadata", "run", 0, "Keep the submitted source.")
        job = stage(snap)["job"]
        folder = (self.root / job["path"]).parent
        request = json.loads((RESOURCE_ROOT / "services/companyMetaService/examples/input.json").read_text())
        result = service_output("companyMetaService")
        for name, value in (("input.json", request), ("output.json", result)):
            value.update(run_id=job["run_id"], as_of=job["as_of"])
            (folder / name).write_text(json.dumps(value))
        snap = workflow.update(rid, "company_metadata", "approve", 1, "Keep the submitted source.")
        self.assertTrue(stage(snap)["review"]["approved"])
        return record, job, stage(snap)["fingerprint"]

    def test_backfill_retains_history_decisions_and_original_bytes(self):
        record, job, fingerprint = self.legacy_result()
        rid = record["id"]
        workflow = self.store.stage_workflow()
        directory = workflow.directory(record)
        (directory / "state.json").write_text("{")
        originals = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        self.store.index_records()
        self.store.index_records()
        self.assertEqual(originals, {p: p.read_bytes() for p in self.root.rglob("*.json")})
        with psycopg.connect(self.dsn) as db:
            revisions = list(db.execute("SELECT revision FROM valuation_review_revisions ORDER BY revision"))
            self.assertEqual(revisions, [(1,), (2,)])
            documents = list(db.execute("SELECT kind FROM valuation_stage_documents ORDER BY kind"))
            self.assertEqual(documents, [("input",), ("output",), ("request",)])
        # Mutated legacy state or service files never acquire authority after a successful cutover.
        (directory / "state.json").write_text(json.dumps({"record_id": rid, "revision": 999, "stages": {}}))
        output = self.root / job["outputPath"]
        output.write_text("[]")
        snap = self.store.stage_workflow().snapshot(rid)
        self.assertEqual((snap["revision"], stage(snap)["fingerprint"]), (2, fingerprint))
        self.assertTrue(stage(snap)["review"]["approved"])
        self.assertEqual(output.read_bytes(), b"[]")
        with self.assertRaisesRegex(ValueError, "differs from its committed document"):
            workflow.artifact(rid, "company_metadata", "output")

    def test_conflicting_legacy_revision_rolls_back_entire_record(self):
        record, _, _ = self.legacy_result()
        flow = self.store.stage_workflow()
        path = flow.directory(record) / "state.json"
        forged = json.loads(path.read_text())
        forged["stages"]["company_metadata"]["comment"] = "Competing content for the same revision"
        path.write_text(json.dumps(forged))
        with self.assertRaisesRegex(ValueError, "Conflicting valuation review revision"):
            self.store.index_records()
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM valuation_review_records").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM valuation_review_revisions").fetchone()[0], 0)
        path.unlink()
        self.store.index_records()
        self.assertTrue(stage(flow.snapshot(record["id"]))["review"]["approved"])

    def test_only_one_concurrent_successor_and_no_new_review_json(self):
        record = self.store.create("EXAMPLE")
        rid = record["id"]
        def write(comment):
            flow = PostgresWorkspace(self.dsn, self.root).stage_workflow()
            try:
                return flow.update(rid, "company_metadata", "save", 0, comment)["revision"]
            except Conflict:
                return "conflict"
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(list(pool.map(write, ("one", "two"))), [1, "conflict"])
        self.assertFalse((self.store.stage_workflow().directory(record) / "state.json").exists())
        self.assertEqual(self.store.get(rid)["stageProgress"]["approved"], 0)

    def test_real_database_dump_restores_request_reviews_and_envelopes_with_empty_file_root(self):
        dump, restore = postgres_tool("pg_dump"), postgres_tool("pg_restore")
        if not dump or not restore:
            self.skipTest("requires PostgreSQL dump/restore client tools")
        record, job, fingerprint = self.legacy_result()
        self.store.index_records()
        name = self.root / "backup.dump"
        subprocess.run([dump, "-Fc", "-f", name, "--dbname", self.dsn], check=True)
        target = self.database()
        subprocess.run([restore, "--no-owner", "--no-privileges", "--dbname", target, name], check=True)
        empty = self.root / "restored-volume"
        empty.mkdir()
        restarted = PostgresWorkspace(target, empty)
        restored = restarted.get(record["id"])
        self.assertEqual(restored["stageProgress"]["approved"], 1)
        snap = restarted.stage_workflow().snapshot(record["id"])
        self.assertEqual((snap["revision"], stage(snap)["fingerprint"]), (2, fingerprint))
        self.assertEqual(stage(snap)["review"]["comment"], "Keep the submitted source.")
        self.assertEqual(list(empty.iterdir()), [])
        original = self.root / job["outputPath"]
        exported = restarted.stage_workflow().artifact(record["id"], "company_metadata", "output")
        self.assertEqual(exported.read_bytes(), original.read_bytes())
        request = restored["files"][0]["path"]
        self.assertEqual(restarted.attachment(record["id"], request).read_bytes(), (self.root / request).read_bytes())
        successor = restarted.stage_workflow().update(record["id"], "market_data", "run", 2)
        self.assertEqual(successor["revision"], 3)

    def test_whole_run_publication_fills_missing_stages_after_baseline_cutover(self):
        directory = saved_company(self.root)
        record = self.store.create("EXAMPLE")
        flow = self.store.stage_workflow()
        initial = flow.update(record["id"], "company_metadata", "approve", 0)
        self.assertIsNone(stage(initial, "earnings_reports")["output"])
        save_earnings(directory)
        result = json.loads((RESOURCE_ROOT / "orchestrator/tests/fixtures/readiness_failed.json").read_text())
        result.update(run_id=record["run_id"], as_of=record["date"])
        result["data"]["security_id"] = stage(initial)["output"]["data"]["data"]["security"]["id"]
        path = self.root / record["files"][0]["path"]
        path.with_name("output.json").write_text(json.dumps(result))
        published = self.store.get(record["id"])
        self.assertEqual(published["kind"], "readiness")
        updated = flow.snapshot(record["id"])
        self.assertTrue(stage(updated)["review"]["approved"])
        self.assertIsNotNone(stage(updated, "earnings_reports")["output"])
        # Even if the export is missing, the stored request cutoff protects whole-run history.
        path.unlink()
        result["as_of"] = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        path.with_name("output.json").write_text(json.dumps(result))
        self.assertEqual(self.store.get(record["id"])["kind"], "request")

    def test_reusable_baseline_survives_removal_of_structured_source_envelope(self):
        directory = saved_company(self.root)
        record = self.store.create("EXAMPLE")
        flow = self.store.stage_workflow()
        approved = flow.update(record["id"], "company_metadata", "approve", 0)
        baseline = directory / "company_metadata.json"
        original = baseline.read_bytes()
        baseline.unlink()
        snap = PostgresWorkspace(self.dsn, self.root).stage_workflow().snapshot(record["id"])
        self.assertTrue(stage(snap)["review"]["approved"])
        self.assertEqual(stage(snap)["fingerprint"], stage(approved)["fingerprint"])
        self.assertEqual(flow.artifact(record["id"], "company_metadata", "output").read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
