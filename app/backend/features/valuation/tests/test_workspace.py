import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from research_workspace.features.valuation.domain.workspace import Conflict, Workspace
from research_workspace.features.valuation.domain.stages import StageWorkflow
from research_workspace.features.valuation.paths import RESOURCE_ROOT


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.workspace = Workspace(self.root)

    def test_create_reopen_and_scope_transcript(self):
        first = self.workspace.create(" brk.b ")
        second = self.workspace.create("BRK.B")
        self.assertNotEqual(first["id"], second["id"])
        request_path = self.workspace.attachment(first["id"], first["files"][0]["path"])
        request = json.loads(request_path.read_text())
        self.assertEqual(request["inputs"], {"ticker": "BRK.B"})
        self.assertEqual(request["options"]["forecast_years"], 5)
        self.assertFalse(request["options"]["allow_model_forecasts"])
        self.assertNotIn("credential_file_path", request["options"])
        self.workspace.save_turn(first["id"], 0, "Status?", first["summary"])
        reopened = Workspace(self.root)
        self.assertEqual(reopened.messages(first["id"])[0]["content"], "Status?")
        self.assertEqual(reopened.messages(second["id"]), [])
        with self.assertRaises(Conflict):
            reopened.save_turn(first["id"], 0, "Race", "Race")
        with self.assertRaises(KeyError):
            reopened.attachment(first["id"], second["files"][0]["path"])
        for symbol in ("", "../report", "some words", 123):
            with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                reopened.create(symbol)

    def test_dispatch_guards_and_duplicate_delivery(self):
        record = self.workspace.create("MU")
        with self.assertRaises(Conflict):
            self.workspace.dispatch(record["id"])
        self.workspace = Workspace(self.root, str(uuid4()))
        self.workspace.codex = "/path/to/codex"
        with patch("research_workspace.features.valuation.domain.workspace.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as send:
            result, _ = self.workspace.dispatch(record["id"])
            self.assertEqual(result["dispatchStatus"], "submitted")
            self.assertIn(record["files"][0]["path"], send.call_args.args[0][5])
            with self.assertRaises(Conflict):
                self.workspace.dispatch(record["id"])
            send.assert_called_once()

    def test_uncertain_delivery_survives_restart(self):
        record = self.workspace.create("MU")
        self.workspace = Workspace(self.root, str(uuid4()))
        self.workspace.codex = "/path/to/codex"
        with patch("research_workspace.features.valuation.domain.workspace.subprocess.run", side_effect=subprocess.TimeoutExpired("codex", 25)):
            result, _ = self.workspace.dispatch(record["id"])
        self.assertEqual(result["dispatchStatus"], "uncertain")
        self.assertEqual(Workspace(self.root).get(record["id"])["dispatchStatus"], "uncertain")

    def test_request_and_saved_result_share_selection_and_chat(self):
        record = self.workspace.create("MU")
        path = self.root / record["files"][0]["path"]
        request = json.loads(path.read_text())
        original = RESOURCE_ROOT / "orchestrator/tests/fixtures/readiness_failed.json"
        result = json.loads(original.read_text())
        result.update(run_id=request["run_id"], as_of=request["as_of"])
        result["data"]["requested_ticker"] = "MU"
        self.workspace.save_turn(record["id"], 0, "Status?", "Pending")
        path.with_name("output.json").write_text(json.dumps(result))
        revised = self.workspace.get(record["id"])
        self.assertEqual((revised["kind"], revised["status"]), ("readiness", "failed"))
        self.assertEqual(len(self.workspace.records()), 1)
        self.assertEqual(self.workspace.messages(revised["id"])[0]["content"], "Status?")

    def test_invalid_result_surfaces_a_repair_action(self):
        record = self.workspace.create("MU")
        path = self.root / record["files"][0]["path"]
        path.with_name("output.json").write_text('{"incomplete":true}')
        revised = self.workspace.get(record["id"])
        self.assertEqual(revised["dispatchStatus"], "invalid")
        self.assertIn("Review", revised["handoff"])
        with self.assertRaises(Conflict):
            self.workspace.dispatch(record["id"])

    def test_symlinked_storage_is_rejected(self):
        target = self.root / "outside"
        target.mkdir()
        (self.root / "StockValution").symlink_to(target, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.workspace.create("MU")
        self.assertEqual(list(target.iterdir()), [])

    def test_request_history_tracks_persisted_stage_reviews(self):
        record = self.workspace.create("REVIEW")
        workflow = StageWorkflow(self.workspace)
        workflow.update(record["id"], "company_metadata", "save", 0, comment="Review the primary share listing.")
        saved = Workspace(self.root).get(record["id"])
        self.assertEqual(saved["status"], "in_review")
        self.assertEqual(saved["stageProgress"], {"approved": 0, "total": 11})
        self.assertIn("0 of 11", saved["summary"])
        self.assertEqual(len(workflow.snapshot(record["id"])["stages"]), 11)

    def test_saved_job_prompt_tracks_the_current_mount(self):
        record = self.workspace.create("MOVE")
        workflow = StageWorkflow(self.workspace)
        snapshot = workflow.update(record["id"], "company_metadata", "run", 0)
        job = next(stage["job"] for stage in snapshot["stages"] if stage["id"] == "company_metadata")
        original_request = (self.root / job["path"]).read_bytes()
        with tempfile.TemporaryDirectory() as temporary:
            moved = Path(temporary).resolve()
            shutil.copytree(self.root / "StockValution", moved / "StockValution")
            reopened = StageWorkflow(Workspace(moved))
            state = reopened.directory(record) / "state.json"
            original_review = state.read_bytes()
            snapshot = reopened.snapshot(record["id"])
            displayed = next(stage["job"] for stage in snapshot["stages"] if stage["id"] == "company_metadata")
            self.assertIn(str(moved / job["path"]), displayed["prompt"])
            self.assertIn(str(RESOURCE_ROOT / "stage-instructions.md"), displayed["prompt"])
            self.assertNotIn(str(self.root), displayed["prompt"])
            self.assertEqual(state.read_bytes(), original_review)
            claimed = reopened.claim_dispatch(record["id"], "company_metadata", job["id"])
            self.assertEqual(claimed["prompt"], displayed["prompt"])
            self.assertEqual((moved / job["path"]).read_bytes(), original_request)


if __name__ == "__main__":
    unittest.main()
