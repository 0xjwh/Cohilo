"""Exercise GUI setup using fake bundles and mocked native calls; never open apps."""

# Load this standalone deployment script without installing a package or invoking its CLI.
import importlib.util
import io
import json
import os
import plistlib
import stat
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# Resolve the source through this file, so test execution is independent of cwd.
SCRIPT = Path(__file__).resolve().parents[3] / "deploy/macos/gui_setup.py"
SPEC = importlib.util.spec_from_file_location("macos_gui_setup", SCRIPT)
gui = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gui)


class MacOSGUISetupTests(unittest.TestCase):
    """Test the guest/account boundary, truthful states, and disposable receipts."""

    def setUp(self):
        # Resolve macOS's temporary-directory aliases before checking symlink guards.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.request = {"kind": gui.REQUEST_KIND,
                        "request_id": "f93fd5ac-8bfb-49eb-bd42-3af78f673e25",
                        "generation": "trial-1",
                        "vm_uuid": "1df38d4d-3937-49da-888f-b60ba6f39880",
                        "expected_mac": "aa:bb:cc:dd:ee:ff", "apps": list(gui.APPS)}
        self.request_path = self.root / "request.json"
        gui.write_json(self.request_path, self.request)
        self.report_path = self.root / "private/report.json"
        self.args = SimpleNamespace(request=self.request_path, report=self.report_path,
                                    inside_guest=True, confirm_app=[], recheck_app=[])
        # Application paths point only to disposable fake bundles; native calls are mocked too.
        self.apps = {key: dict(app, path=str(self.root / "Applications" / Path(app["path"]).name))
                     for key, app in gui.APPS.items()}
        self.app_patch = patch.object(gui, "APPS", self.apps)
        self.app_patch.start()
        self.addCleanup(self.app_patch.stop)

    def install(self, key, version="1.0", bundle_id=None):
        # Minimal bundle metadata is enough to test identity/version checks without installing software.
        info = Path(self.apps[key]["path"]) / "Contents/Info.plist"
        info.parent.mkdir(parents=True, exist_ok=True)
        with info.open("wb") as stream:
            plistlib.dump({"CFBundleIdentifier": bundle_id or self.apps[key]["bundle_id"],
                          "CFBundleShortVersionString": version}, stream)
        return info

    def install_all(self):
        for key in self.apps:
            self.install(key)

    def run_guest(self, user="researcher", native_error=None):
        # Only the VM/console identity is replaced; real validation, files and state transitions run.
        with patch.object(gui, "guest_identity", return_value=user):
            with patch.object(gui, "native", return_value="", side_effect=native_error) as native:
                with redirect_stdout(io.StringIO()):
                    result = gui.run_stage(self.args)
        return result, native

    def report(self):
        return gui.read_json(self.report_path)

    def confirmed_report(self):
        # Produce a valid confirmation through the public state transition, not a fabricated shortcut.
        self.install_all()
        self.run_guest()
        self.args.confirm_app = list(self.apps)
        result, native = self.run_guest()
        self.assertEqual(result, 0)
        native.assert_not_called()
        self.args.confirm_app = []
        return self.report()

    def test_preview_has_no_file_reads_hardware_queries_or_writes(self):
        absent = self.root / "does-not-exist"
        with patch.object(gui, "read_json") as reader, patch.object(gui, "native") as native:
            with patch.object(gui, "guest_identity") as identity, redirect_stdout(io.StringIO()) as output:
                result = gui.main(["--request", str(absent / "request.json"),
                                   "--report", str(absent / "report.json")])
        self.assertEqual(result, 0)
        self.assertFalse(absent.exists())
        reader.assert_not_called()
        native.assert_not_called()
        identity.assert_not_called()
        self.assertEqual(set(json.loads(output.getvalue())["apps"]), set(self.apps))

    def test_apply_requires_explicit_guest_choice_before_reading_request(self):
        self.args.inside_guest = False
        with patch.object(gui, "read_json") as reader:
            with self.assertRaisesRegex(ValueError, "inside-guest"):
                gui.run_stage(self.args)
        reader.assert_not_called()

    def test_physical_mac_is_refused_before_console_or_app_access(self):
        with patch.object(gui.platform, "system", return_value="Darwin"), patch.object(gui.platform, "machine", return_value="arm64"):
            with patch.object(gui.os, "geteuid", return_value=501), patch.object(gui, "native", return_value="Mac16,1") as native:
                with self.assertRaisesRegex(ValueError, "physical Mac"):
                    gui.guest_identity(self.request)
        native.assert_called_once_with(["/usr/sbin/sysctl", "-n", "hw.model"])

    def test_non_mac_and_root_are_refused_before_native_queries(self):
        with patch.object(gui, "native") as native:
            with patch.object(gui.platform, "system", return_value="Linux"):
                with self.assertRaisesRegex(ValueError, "macOS guest"):
                    gui.guest_identity(self.request)
            with patch.object(gui.platform, "system", return_value="Darwin"), patch.object(gui.platform, "machine", return_value="arm64"):
                with patch.object(gui.os, "geteuid", return_value=0):
                    with self.assertRaisesRegex(ValueError, "without sudo"):
                        gui.guest_identity(self.request)
        native.assert_not_called()

    def test_guest_requires_active_console_account_and_matching_network(self):
        with patch.object(gui.platform, "system", return_value="Darwin"), patch.object(gui.platform, "machine", return_value="arm64"):
            with patch.object(gui.os, "geteuid", return_value=501), patch.object(gui.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="researcher")):
                with patch.object(gui.os, "stat", return_value=SimpleNamespace(st_uid=502)):
                    with patch.object(gui, "native", return_value="VirtualMac2,1"):
                        with self.assertRaisesRegex(ValueError, "logged-in"):
                            gui.guest_identity(self.request)
                with patch.object(gui.os, "stat", return_value=SimpleNamespace(st_uid=501)):
                    with patch.object(gui, "native", side_effect=["VirtualMac2,1", "ether 11:22:33:44:55:66"]):
                        with self.assertRaisesRegex(ValueError, "network identity"):
                            gui.guest_identity(self.request)
                    with patch.object(gui, "native", side_effect=["VirtualMac2,1", "en0: ether AA:BB:CC:DD:EE:FF"]):
                        self.assertEqual(gui.guest_identity(self.request), "researcher")

    def test_missing_apps_remain_pending_without_launches(self):
        result, native = self.run_guest()
        self.assertEqual(result, 2)
        native.assert_not_called()
        self.assertEqual({entry["state"] for entry in self.report()["apps"].values()}, {"needs_installation"})

    def test_successful_launch_never_claims_authentication(self):
        self.install_all()
        result, native = self.run_guest()
        self.assertEqual(result, 2)
        self.assertEqual(native.call_count, 3)
        self.assertEqual(self.report()["revision"], 1)
        for key, app in self.apps.items():
            native.assert_any_call(["/usr/bin/open", app["path"]])
            self.assertEqual(self.report()["apps"][key],
                             {"state": "needs_user_authentication", "version": "1.0", "confirmed_at": None})

    def test_confirming_fresh_app_is_refused_before_any_launch(self):
        self.install_all()
        self.args.confirm_app = ["chrome"]
        with patch.object(gui, "guest_identity", return_value="researcher"), patch.object(gui, "native") as native:
            with self.assertRaisesRegex(ValueError, "prior successful launch"):
                gui.run_stage(self.args)
        native.assert_not_called()
        self.assertFalse(self.report_path.exists())

    def test_explicit_confirmation_is_recorded_and_preserved_on_rerun(self):
        previous = self.confirmed_report()
        result, native = self.run_guest()
        self.assertEqual(result, 0)
        native.assert_not_called()
        self.assertEqual(self.report(), dict(previous, revision=previous["revision"] + 1))
        self.assertTrue(all(entry["confirmed_at"] for entry in previous["apps"].values()))

    def test_report_revision_increases_across_pending_confirmation_and_recheck(self):
        self.install_all()
        self.run_guest()
        self.assertEqual(self.report()["revision"], 1)
        self.run_guest()
        self.assertEqual(self.report()["revision"], 2)
        self.args.confirm_app = list(self.apps)
        self.run_guest()
        self.assertEqual(self.report()["revision"], 3)
        self.args.confirm_app = []
        self.args.recheck_app = ["chrome"]
        self.run_guest()
        self.assertEqual(self.report()["revision"], 4)
        self.assertEqual(self.report()["apps"]["chrome"]["state"], "needs_user_authentication")

    def test_revision_overflow_is_refused_before_launching_or_replacing_report(self):
        previous = self.confirmed_report()
        previous["revision"] = gui.MAX_REPORT_REVISION
        gui.write_json(self.report_path, previous)
        self.args.recheck_app = ["chrome"]
        with patch.object(gui, "guest_identity", return_value="researcher"), patch.object(gui, "native") as native:
            with self.assertRaisesRegex(ValueError, "revision is exhausted"):
                gui.run_stage(self.args)
        native.assert_not_called()
        self.assertEqual(self.report(), previous)

    def test_report_rejects_missing_boolean_noninteger_or_out_of_range_revisions(self):
        report = self.confirmed_report()
        for revision in (True, False, None, "1", 1.0, 0, -1, gui.MAX_REPORT_REVISION + 1):
            with self.subTest(revision=revision):
                with self.assertRaisesRegex(ValueError, "revision"):
                    gui.validate_report(dict(report, revision=revision), self.request)
        del report["revision"]
        with self.assertRaisesRegex(ValueError, "exact schema"):
            gui.validate_report(report, self.request)

    def test_changed_bundle_version_invalidates_only_its_confirmation(self):
        previous = self.confirmed_report()
        self.install("chrome", version="2.0")
        result, native = self.run_guest()
        self.assertEqual(result, 2)
        native.assert_called_once_with(["/usr/bin/open", self.apps["chrome"]["path"]])
        self.assertEqual(self.report()["apps"]["chrome"],
                         {"state": "needs_user_authentication", "version": "2.0", "confirmed_at": None})
        self.assertEqual(self.report()["apps"]["onepassword"], previous["apps"]["onepassword"])

    def test_changed_version_cannot_be_confirmed_using_old_launch(self):
        self.install_all()
        self.run_guest()
        self.install("chrome", version="2.0")
        self.args.confirm_app = ["chrome"]
        with self.assertRaisesRegex(ValueError, "same installed app version"):
            self.run_guest()

    def test_recheck_discards_selected_confirmation_and_reopens_app(self):
        self.confirmed_report()
        self.args.recheck_app = ["outlook"]
        result, native = self.run_guest()
        self.assertEqual(result, 2)
        native.assert_called_once_with(["/usr/bin/open", self.apps["outlook"]["path"]])
        self.assertEqual(self.report()["apps"]["outlook"]["state"], "needs_user_authentication")
        self.assertIsNone(self.report()["apps"]["outlook"]["confirmed_at"])

    def test_wrong_bundle_identity_cannot_be_launched(self):
        self.install("chrome", bundle_id="org.example.unexpected")
        result, native = self.run_guest()
        self.assertEqual(result, 2)
        native.assert_not_called()
        self.assertEqual(self.report()["apps"]["chrome"]["state"], "launch_failed")

    def test_malformed_plist_is_a_reported_app_failure(self):
        info = self.install("chrome")
        with info.open("wb") as stream:
            plistlib.dump(["not", "an", "application", "identity"], stream)
        result, native = self.run_guest()
        self.assertEqual(result, 2)
        native.assert_not_called()
        self.assertEqual(self.report()["apps"]["chrome"]["state"], "launch_failed")

    def test_native_launch_failure_does_not_copy_diagnostics_to_report(self):
        self.install_all()
        error = subprocess.CalledProcessError(1, ["open"], output="private-native-output", stderr="private-native-error")
        result, native = self.run_guest(native_error=error)
        self.assertEqual(result, 2)
        self.assertEqual(native.call_count, 3)
        text = self.report_path.read_text()
        self.assertNotIn("private-native", text)
        self.assertEqual({entry["state"] for entry in self.report()["apps"].values()}, {"launch_failed"})

    def test_request_rotation_and_guest_account_change_reject_previous_report(self):
        self.install_all()
        self.run_guest()
        with self.assertRaisesRegex(ValueError, "different guest desktop account"):
            self.run_guest(user="another")
        self.request["request_id"] = "344e6042-d169-4ff7-bbc6-ea293793024d"
        gui.write_json(self.request_path, self.request)
        with self.assertRaisesRegex(ValueError, "superseded request"):
            self.run_guest()

    def test_request_rejects_extra_secrets_and_incorrect_application_scope(self):
        wrong = dict(self.request, password="this-value-must-not-be-echoed")
        with self.assertRaises(ValueError) as caught:
            gui.validate_request(wrong)
        self.assertNotIn("this-value", str(caught.exception))
        for apps in (["chrome"], ["chrome", "chrome", "outlook"], ["onepassword", "chrome", "arbitrary"]):
            with self.assertRaises(ValueError):
                gui.validate_request(dict(self.request, apps=apps))

    def test_report_rejects_unknown_fields_false_confirmation_and_stale_bindings(self):
        report = self.confirmed_report()
        for field, value in (("password", "private-value"), ("request_id", "344e6042-d169-4ff7-bbc6-ea293793024d"),
                             ("generation", "different"), ("expected_mac", "11:22:33:44:55:66")):
            with self.assertRaises(ValueError):
                gui.validate_report(dict(report, **{field: value}), self.request)
        for entry in ({"state": "operator_confirmed", "version": "1.0", "confirmed_at": None},
                      {"state": "operator_confirmed", "version": "1.0", "confirmed_at": "2026-12-06T10:00:00"},
                      {"state": "operator_confirmed", "version": "", "confirmed_at": "2026-12-06T10:00:00Z"},
                      {"state": "needs_user_authentication", "version": "1.0", "confirmed_at": "2026-12-06T10:00:00Z"},
                      {"state": "logged_in", "version": "1.0", "confirmed_at": None}):
            with self.assertRaises(ValueError):
                gui.validate_report(dict(report, apps=dict(report["apps"], chrome=entry)), self.request)

    def test_json_reader_rejects_symlinks_duplicate_fields_and_oversized_documents(self):
        link = self.root / "linked.json"
        link.symlink_to(self.request_path)
        with self.assertRaises(OSError):
            gui.read_json(link)
        directory_link = self.root / "linked-directory"
        directory_link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic links"):
            gui.read_json(directory_link / "request.json")
        invalid = self.root / "invalid.json"
        invalid.write_text('{"kind": 1, "kind": 2}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            gui.read_json(invalid)
        invalid.write_text(" " * (gui.MAX_DOCUMENT_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "size"):
            gui.read_json(invalid)

    def test_json_reader_rejects_fifo_without_waiting_for_a_writer(self):
        fifo = self.root / "not-a-file"
        os.mkfifo(str(fifo))
        with self.assertRaisesRegex(ValueError, "regular file"):
            gui.read_json(fifo)

    def test_report_directory_and_atomic_report_are_private(self):
        self.run_guest()
        self.assertEqual(stat.S_IMODE(self.report_path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.report_path.stat().st_mode), 0o600)
        self.assertEqual(list(self.report_path.parent.glob("*.tmp")), [])
        self.report_path.parent.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "mode-0700"):
            self.run_guest()

    def test_output_symlink_cannot_overwrite_another_file(self):
        target = self.root / "untouched.json"
        target.write_text("unchanged")
        link = self.root / "output.json"
        link.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "symbolic links"):
            gui.write_json(link, self.request)
        self.assertEqual(target.read_text(), "unchanged")

    def test_native_environment_excludes_secret_values(self):
        with patch.dict(gui.os.environ, {"HOME": "/Users/example", "PATH": "/usr/bin:/bin",
                                        "OP_SERVICE_ACCOUNT_TOKEN": "private-vault-value",
                                        "OPENAI_API_KEY": "private-api-value"}, clear=True):
            self.assertEqual(gui.native_environment(), {"HOME": "/Users/example", "PATH": "/usr/bin:/bin"})

    def test_cli_native_error_never_prints_captured_output(self):
        error = subprocess.CalledProcessError(1, ["sysctl"], output="private-output", stderr="private-error")
        with patch.object(gui, "run_stage", side_effect=error), redirect_stderr(io.StringIO()) as output:
            result = gui.main(["--request", str(self.request_path), "--report", str(self.report_path),
                               "--inside-guest", "--apply"])
        self.assertEqual(result, 1)
        self.assertNotIn("private", output.getvalue())
        self.assertIn("native preflight", output.getvalue())


if __name__ == "__main__":
    unittest.main()
