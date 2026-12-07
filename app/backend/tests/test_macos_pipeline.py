"""Check pipeline boundaries with temporary receipts; never launch UTM or a VM."""

# Import the standalone controller without requiring deployment code to be a package.
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# Resolve through the test's location so CI and local working directories behave alike.
SCRIPT = Path(__file__).resolve().parents[3] / "deploy/macos/pipeline.py"
SPEC = importlib.util.spec_from_file_location("macos_pipeline", SCRIPT)
pipeline = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pipeline)


class MacOSPipelineTests(unittest.TestCase):
    """Exercise generation ownership, retained failure state and explicit destruction."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "persistent"
        self.root.mkdir()
        self.app = Path("/Applications/UTM.app")
        self.args = SimpleNamespace(generation="trial-1", state_root=self.root,
                                    utm_app=self.app, timeout_seconds=90, ipsw=None,
                                    confirm_delete=None, force_stop=False,
                                    gui_report=None, restart_gui=False)
        self.controller = pipeline.Controller(self.args, self.app, self.root / "trial-1")

    def owned(self, stage="created", completed=False):
        # Synthetic identities belong only to this test's private temporary directory.
        self.controller.directory.mkdir(exist_ok=True)
        state = {"kind": pipeline.VM_KIND, "name": self.controller.name,
                 "vm_uuid": "1df38d4d-3937-49da-888f-b60ba6f39880",
                 "owner_token": "1e3a1341-b1c0-4007-bad0-0d7ac0f34b45",
                 "utm_app": str(self.app), "stage": stage,
                 "installation_completed": completed}
        self.controller.manifest.write_text(json.dumps(state))
        report = {"kind": pipeline.PIPELINE_KIND, "generation": self.args.generation,
                  "name": self.controller.name, "utm_app": str(self.app), "stage": stage}
        pipeline.write_receipt(self.controller.receipt, report)
        return state

    def gui_identity(self, **changes):
        # The mocked UTM identity is public metadata, independent of the owner token.
        value = {"name": self.controller.name,
                 "vm_uuid": "1df38d4d-3937-49da-888f-b60ba6f39880",
                 "power_status": "started", "network_mac": "aa:bb:cc:dd:ee:ff"}
        value.update(changes)
        return value

    def issue_gui_request(self):
        self.owned(completed=True)
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            result = self.controller.gui_setup()
        request = json.loads((self.controller.directory / "gui-request.json").read_text())
        return request, result

    def guest_report(self, request, state="operator_confirmed", revision=1):
        # This synthetic report represents an operator assertion, never a real login.
        report = dict(request)
        report["kind"] = pipeline.gui_module().REPORT_KIND
        report["guest_user"] = "researcher"
        report["revision"] = revision
        report["apps"] = {key: {"state": state, "version": "1.0",
                                "confirmed_at": "2026-12-06T10:00:00+00:00" if state == "operator_confirmed" else None}
                          for key in request["apps"]}
        path = self.root / "guest-report.json"
        path.write_text(json.dumps(report))
        self.args.gui_report = path
        return report

    def test_preview_does_not_create_state_or_call_native_tools(self):
        target = self.root / "never-created"
        with patch.object(pipeline.subprocess, "run") as native, redirect_stdout(io.StringIO()):
            result = pipeline.main(["create", "--generation", "test", "--state-root", str(target),
                                    "--utm-app", str(self.app)])
        self.assertEqual(result, 0)
        native.assert_not_called()
        self.assertFalse(target.exists())

    def test_invalid_generation_and_checkout_state_are_rejected(self):
        for value in ("../escape", "one/two", "Uppercase", "-start", "a" * 41):
            with self.assertRaises(pipeline.argparse.ArgumentTypeError):
                pipeline.generation_name(value)
        self.args.state_root = pipeline.ROOT / "data/pipeline"
        with self.assertRaisesRegex(pipeline.PipelineError, "outside"):
            pipeline.checked_paths(self.args)

    def test_gui_preview_does_not_read_report_or_create_state(self):
        target = self.root / "preview-only"
        with patch.object(pipeline.subprocess, "run") as native, patch.object(pipeline, "gui_module") as schema:
            with redirect_stdout(io.StringIO()):
                result = pipeline.main(["gui-setup", "--generation", "test", "--state-root", str(target),
                                        "--utm-app", str(self.app), "--gui-report", "/nonexistent/report.json"])
        self.assertEqual(result, 0)
        native.assert_not_called()
        schema.assert_not_called()
        self.assertFalse(target.exists())

    def test_gui_request_is_private_vm_bound_and_resumable(self):
        request, result = self.issue_gui_request()
        self.assertEqual(request["vm_uuid"], self.gui_identity()["vm_uuid"])
        self.assertEqual(request["expected_mac"], self.gui_identity()["network_mac"])
        self.assertEqual(result["stage"], "gui_setup_needs_attention")
        self.assertEqual(set(result["gui_setup"]["apps"].values()), {"not_started"})
        self.assertNotIn("owner_token", json.dumps(request))
        path = self.controller.directory / "gui-request.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            self.controller.gui_setup()
        self.assertEqual(json.loads(path.read_text()), request)

    def test_gui_stage_rejects_deleted_or_uninstalled_vm_before_native_call(self):
        for stage, completed in (("deleted", True), ("installing", False)):
            self.owned(stage=stage, completed=completed)
            with patch.object(self.controller, "helper") as native:
                with self.assertRaisesRegex(pipeline.PipelineError, "installed, non-deleted"):
                    self.controller.gui_setup()
            native.assert_not_called()

    def test_gui_stage_rejects_stopped_or_different_vm(self):
        self.owned(completed=True)
        for changes in ({"power_status": "stopped"}, {"vm_uuid": "55555555-5555-4555-8555-555555555555"}):
            with patch.object(self.controller, "helper", return_value=self.gui_identity(**changes)):
                with self.assertRaisesRegex(pipeline.PipelineError, "exact owned VM"):
                    self.controller.gui_setup()
        self.assertFalse((self.controller.directory / "gui-request.json").exists())

    def test_gui_report_preserves_pending_authentication(self):
        request, _ = self.issue_gui_request()
        self.guest_report(request, "needs_user_authentication")
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            result = self.controller.gui_setup()
        self.assertEqual(result["stage"], "gui_setup_needs_attention")
        self.assertEqual(set(result["gui_setup"]["apps"].values()), {"needs_user_authentication"})

    def test_gui_confirmations_are_operator_evidence_and_restart_invalidates_them(self):
        request, _ = self.issue_gui_request()
        self.guest_report(request)
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            result = self.controller.gui_setup()
            self.assertEqual(result["stage"], "gui_setup_operator_confirmed")
            self.assertEqual(result["gui_setup"]["evidence"], "operator_report_only")
            self.args.gui_report = None
            self.args.restart_gui = True
            reset = self.controller.gui_setup()
            self.args.restart_gui = False
            resumed = self.controller.gui_setup()
        renewed = json.loads((self.controller.directory / "gui-request.json").read_text())
        self.assertNotEqual(renewed["request_id"], request["request_id"])
        self.assertEqual(reset["stage"], "gui_setup_needs_attention")
        self.assertEqual(resumed["stage"], "gui_setup_needs_attention")

    def test_gui_report_from_old_request_cannot_be_imported(self):
        request, _ = self.issue_gui_request()
        self.args.restart_gui = True
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            self.controller.gui_setup()
            self.args.restart_gui = False
            self.guest_report(request)
            with self.assertRaises(ValueError):
                self.controller.gui_setup()
        self.assertFalse((self.controller.directory / "gui-result.json").exists())

    def test_gui_replayed_confirmation_cannot_undo_a_newer_recheck(self):
        request, _ = self.issue_gui_request()
        old_report = self.guest_report(request)
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            self.controller.gui_setup()
            self.guest_report(request, "needs_user_authentication", revision=2)
            self.controller.gui_setup()
            # Both an old revision and changed contents at the current revision must fail.
            for revision in (1, 2):
                old_report["revision"] = revision
                self.args.gui_report.write_text(json.dumps(old_report))
                with self.assertRaisesRegex(pipeline.PipelineError, "last imported revision"):
                    self.controller.gui_setup()
        self.assertEqual(self.controller.report()["stage"], "gui_setup_needs_attention")
        retained = json.loads((self.controller.directory / "gui-result.json").read_text())
        self.assertEqual(retained["revision"], 2)
        self.assertEqual(retained["apps"]["chrome"]["state"], "needs_user_authentication")

    def test_gui_identical_report_can_be_imported_again(self):
        request, _ = self.issue_gui_request()
        self.guest_report(request)
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            first = self.controller.gui_setup()
            again = self.controller.gui_setup()
        self.assertEqual(first["stage"], "gui_setup_operator_confirmed")
        self.assertEqual(again["stage"], first["stage"])

    def test_gui_corrupt_current_history_does_not_bypass_revision_checks(self):
        request, _ = self.issue_gui_request()
        report = self.guest_report(request)
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            self.controller.gui_setup()
            report["revision"] = "corrupted"
            (self.controller.directory / "gui-result.json").write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                self.controller.gui_setup()

    def test_gui_unknown_report_fields_are_not_persisted(self):
        request, _ = self.issue_gui_request()
        report = self.guest_report(request)
        report["password"] = "NEVER-LOG-THIS"
        self.args.gui_report.write_text(json.dumps(report))
        with patch.object(self.controller, "helper", return_value=self.gui_identity()):
            with self.assertRaises(ValueError) as error:
                self.controller.gui_setup()
        self.assertNotIn("NEVER-LOG-THIS", str(error.exception))
        self.assertFalse((self.controller.directory / "gui-result.json").exists())

    def test_gui_mac_change_requires_explicit_restart(self):
        self.issue_gui_request()
        with patch.object(self.controller, "helper", return_value=self.gui_identity(network_mac="00:11:22:33:44:55")):
            with self.assertRaisesRegex(pipeline.PipelineError, "explicitly restart"):
                self.controller.gui_setup()
            self.args.restart_gui = True
            self.controller.gui_setup()
        request = json.loads((self.controller.directory / "gui-request.json").read_text())
        self.assertEqual(request["expected_mac"], "00:11:22:33:44:55")

    def test_gui_pending_returns_attention_exit_code_to_pipeline_callers(self):
        self.owned(completed=True)
        with patch.object(pipeline.Controller, "helper", return_value=self.gui_identity()), redirect_stdout(io.StringIO()):
            result = pipeline.main(["gui-setup", "--generation", self.args.generation, "--state-root", str(self.root),
                                    "--utm-app", str(self.app), "--apply"])
        self.assertEqual(result, 2)

    def test_existing_generation_is_not_overwritten(self):
        self.owned(stage="deleted")
        previous = self.controller.receipt.read_bytes()
        with patch.object(self.controller, "helper") as helper:
            with self.assertRaises(FileExistsError):
                self.controller.create()
        helper.assert_not_called()
        self.assertEqual(self.controller.receipt.read_bytes(), previous)

    def test_failed_creation_preserves_receipt_and_never_deletes(self):
        with patch.object(self.controller, "helper", side_effect=pipeline.PipelineError("failed")) as helper:
            with self.assertRaises(pipeline.PipelineError):
                self.controller.create()
        self.assertEqual(helper.call_count, 1)
        receipt = json.loads(self.controller.receipt.read_text())
        self.assertEqual(receipt["stage"], "incomplete")
        self.assertEqual(receipt["failed_after_stage"], "creation_requested")

    def test_create_restores_then_boots_and_records_manual_checkpoint(self):
        calls = []

        def native(command, *options):
            calls.append(command)
            if command == "create":
                self.owned()
            if command == "status":
                return {"installation": "installed", "power_status": "started" if "start" in calls else "stopped"}
            return {"owner_token": "never-log-this"}

        with patch.object(self.controller, "helper", side_effect=native):
            result = self.controller.create()
        self.assertEqual(calls, ["create", "install", "status", "start", "status"])
        self.assertEqual(result["stage"], "ready_for_manual_setup")
        self.assertNotIn("never-log-this", json.dumps(result))
        self.assertIn("Setup Assistant", result["next"])

    def test_restore_timeout_keeps_the_owned_vm(self):
        self.owned(stage="installing")
        with patch.object(self.controller, "helper", return_value={"installation": "installing: 0.0", "power_status": "stopped"}) as helper:
            with patch.object(self.controller, "pause", side_effect=pipeline.PipelineError("deadline")):
                with self.assertRaisesRegex(pipeline.PipelineError, "deadline"):
                    self.controller.wait_installed()
        self.assertEqual([call.args[0] for call in helper.call_args_list], ["status"])
        self.assertTrue(self.controller.manifest.exists())

    def test_deleted_status_uses_receipt_without_opening_utm(self):
        self.owned(stage="deleted", completed=True)
        with patch.object(self.controller, "helper") as helper:
            result = self.controller.status()
        helper.assert_not_called()
        self.assertEqual(result["power_status"], "absent")

    def test_recorded_completion_survives_lost_utm_query_history(self):
        self.owned(stage="boot_requested", completed=True)
        with patch.object(self.controller, "helper", return_value={"power_status": "started", "installation": "No installation was started"}):
            result = self.controller.status()
        self.assertEqual(result["installation"], "installed (recorded completion)")

    def test_wrong_destroy_confirmation_never_queries_or_stops_vm(self):
        self.owned()
        self.args.confirm_delete = "another-vm"
        with patch.object(self.controller, "helper") as helper:
            with self.assertRaisesRegex(pipeline.PipelineError, "confirm-delete"):
                self.controller.destroy()
        helper.assert_not_called()

    def test_active_installer_blocks_destroy_even_with_force_stop(self):
        self.owned(stage="installing")
        self.args.confirm_delete = self.controller.name
        self.args.force_stop = True
        with patch.object(self.controller, "helper", return_value={"installation": "installing: 0.1", "power_status": "stopped"}) as helper:
            with self.assertRaisesRegex(pipeline.PipelineError, "installer is active"):
                self.controller.destroy()
        self.assertEqual([call.args[0] for call in helper.call_args_list], ["status"])

    def test_shutdown_timeout_never_deletes(self):
        self.owned(stage="boot_requested", completed=True)
        self.args.confirm_delete = self.controller.name
        with patch.object(self.controller, "helper", return_value={"installation": "installed", "power_status": "started"}) as helper:
            with patch.object(self.controller, "wait_power", side_effect=pipeline.PipelineError("deadline")):
                with self.assertRaisesRegex(pipeline.PipelineError, "not deleted"):
                    self.controller.destroy()
        self.assertEqual([call.args[0] for call in helper.call_args_list], ["status", "stop"])

    def test_destroy_records_deletion_only_after_helper_receipt(self):
        self.owned(stage="boot_requested", completed=True)
        self.args.confirm_delete = self.controller.name

        def native(command, *options):
            if command == "delete":
                state = self.controller.manifest_state()
                state["stage"] = "deleted"
                self.controller.manifest.write_text(json.dumps(state))
            return {"installation": "installed", "power_status": "stopped"}

        with patch.object(self.controller, "helper", side_effect=native) as helper:
            result = self.controller.destroy()
        self.assertEqual([call.args[0] for call in helper.call_args_list], ["status", "delete"])
        self.assertEqual(result["stage"], "deleted")
        self.assertTrue(self.controller.receipt.exists())

    def test_native_diagnostics_and_owner_token_are_not_logged(self):
        self.owned()
        result = self.controller.summary(self.controller.report(), {"owner_token": "SECRET-MARKER", "installation": "AppleScript contained SECRET-MARKER"})
        self.assertNotIn("SECRET-MARKER", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
