"""Exercise destructive-operation boundaries without allocating a real VM."""

# Load the standalone stdlib helper without requiring it to be a Python package.
import importlib.util
# Capture human-readable CLI output without cluttering test logs.
import io
# Inspect and deliberately corrupt the private ownership manifests used by tests.
import json
# Compare resulting private state-file permissions.
import stat
# Simulate native UTM errors rather than launching the actual application.
import subprocess
# Give each regression case its own automatically cleaned temporary directory.
import tempfile
# Use the repository's standard unittest runner and mocking tools.
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# Resolve the script relative to this test, so the tests also run from another cwd.
SCRIPT = Path(__file__).resolve().parents[3] / "deploy/macos/host_vm.py"
SPEC = importlib.util.spec_from_file_location("macos_host_vm", SCRIPT)
vm = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vm)


class MacOSVMTests(unittest.TestCase):
    """Verify ownership, installer protection, and safe command construction."""

    def setUp(self):
        # No test touches the workspace's real manifest or UTM's VM library.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state.json"
        self.app = Path("/tmp/Verified UTM.app")
        self.identifier = "d412476b-82c8-408a-96aa-8d75f34f4a84"
        self.args = SimpleNamespace(name="test-vm", memory_mib=12288, cpus=6,
                                    disk_gib=96, ipsw=None, force=False,
                                    confirm_delete=None, confirm_installed=False,
                                    confirm_installer_reset=False)

    def write_owned_state(self, **changes):
        # This is an independent ownership record, not one copied from a live VM.
        state = {"kind": vm.STATE_KIND, "name": "test-vm", "vm_uuid": self.identifier,
                 "owner_token": "b5648579-601b-4a98-9157-1fe328e123cf",
                 "stage": "created", "ever_started": False}
        state.update(changes)
        vm.save_state(self.path, state, exclusive=True)
        return state

    def test_dry_run_never_opens_utm_or_writes_state(self):
        # Without --apply, even delete is a pure printed plan on any platform.
        with patch.object(vm.subprocess, "run") as native, redirect_stdout(io.StringIO()):
            result = vm.main(["delete", "--state-file", str(self.path)])
        self.assertEqual(result, 0)
        native.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_identity_returns_public_binding_after_ownership_checks(self):
        # Both UTM reads must verify the saved VM before exposing its network identity.
        state = self.write_owned_state()
        with patch.object(vm, "run_script", side_effect=["started", "AA:BB:CC:DD:EE:FF"]) as native:
            result = vm.operate("identity", self.args, self.app, self.path)
        self.assertEqual(result, {"name": "test-vm", "vm_uuid": self.identifier,
                                  "power_status": "started", "network_mac": "aa:bb:cc:dd:ee:ff"})
        self.assertNotIn(state["owner_token"], json.dumps(result))
        for call in native.call_args_list:
            self.assertIn(vm.ownership_guard(state), call.args[1])
        self.assertEqual(vm.load_state(self.path), state)

    def test_identity_rejects_an_unusable_network_binding(self):
        # Malformed adapter output must never enter a guest setup request.
        self.write_owned_state()
        with patch.object(vm, "run_script", side_effect=["started", "missing value"]):
            with self.assertRaisesRegex(ValueError, "valid network adapter"):
                vm.operate("identity", self.args, self.app, self.path)

    def test_existing_name_cannot_be_adopted_or_replaced(self):
        # Discovering an existing VM fails before allocating anything or reserving metadata.
        with patch.object(vm, "run_script", return_value="true") as native:
            with self.assertRaisesRegex(ValueError, "already has this name"):
                vm.create(self.args, self.app, self.path)
        self.assertEqual(native.call_count, 1)
        self.assertFalse(self.path.exists())

    def test_existing_manifest_is_never_overwritten(self):
        # The saved ownership record wins even if its VM no longer exists.
        state = self.write_owned_state()
        with patch.object(vm, "run_script") as native:
            with self.assertRaisesRegex(ValueError, "state file already exists"):
                vm.create(self.args, self.app, self.path)
        native.assert_not_called()
        self.assertEqual(vm.load_state(self.path), state)

    def test_create_records_exact_owned_uuid_and_uses_no_host_shares(self):
        # A deterministic fake UUID stands in for UTM's real creation response.
        with patch.object(vm, "run_script", side_effect=["false", self.identifier]) as native:
            created = vm.create(self.args, self.app, self.path)
        self.assertEqual(created["vm_uuid"], self.identifier)
        self.assertEqual(vm.load_state(self.path), created)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        program = native.call_args.args[1]
        self.assertIn("directory shares:{}", program)
        self.assertIn("guest size:98304", program)
        self.assertIn(vm.marker(created), program)
        self.assertNotIn("macRecoveryIpsw", program)

    def test_interrupted_creation_keeps_a_recovery_record(self):
        # A failed Apple Event may still have allocated a VM; do not erase its marker.
        failure = subprocess.CalledProcessError(1, "osascript", stderr="connection lost")
        with patch.object(vm, "run_script", side_effect=["false", failure]):
            with self.assertRaises(subprocess.CalledProcessError):
                vm.create(self.args, self.app, self.path)
        self.assertEqual(json.loads(self.path.read_text())["stage"], "creating")
        with self.assertRaisesRegex(ValueError, "did not record a VM UUID"):
            vm.load_state(self.path)

    def test_install_cannot_erase_a_vm_after_first_boot(self):
        # Once any first boot was requested, restoration is no longer permitted.
        self.write_owned_state(ever_started=True)
        with patch.object(vm, "run_script") as native:
            with self.assertRaisesRegex(ValueError, "erases the guest disk"):
                vm.operate("install", self.args, self.app, self.path)
        native.assert_not_called()

    def test_install_cannot_erase_a_confirmed_completed_restore(self):
        # The same protection applies when restore finished but Setup Assistant has not started.
        self.write_owned_state(installation_completed=True)
        with patch.object(vm, "run_script") as native:
            with self.assertRaises(ValueError):
                vm.operate("install", self.args, self.app, self.path)
        native.assert_not_called()

    def test_duplicate_install_is_rejected_even_when_previous_reply_was_lost(self):
        # The request marker is saved before talking to UTM, so a timeout is not retry permission.
        self.write_owned_state()
        failure = subprocess.CalledProcessError(1, "osascript", stderr="Apple Event timed out")
        with patch.object(vm, "run_script", side_effect=failure):
            with self.assertRaises(subprocess.CalledProcessError):
                vm.operate("install", self.args, self.app, self.path)
        self.assertTrue(vm.load_state(self.path)["install_attempted"])
        with patch.object(vm, "run_script") as native:
            with self.assertRaisesRegex(ValueError, "already requested"):
                vm.operate("install", self.args, self.app, self.path)
        native.assert_not_called()

    def test_earlier_manifest_installing_stage_also_prevents_duplicate_restore(self):
        # Manifests from the first implementation did not yet have the attempt boolean.
        self.write_owned_state(stage="installing")
        with patch.object(vm, "run_script") as native:
            with self.assertRaisesRegex(ValueError, "already requested"):
                vm.operate("install", self.args, self.app, self.path)
        native.assert_not_called()

    def test_failed_first_boot_is_still_protected_from_reinstallation(self):
        # Persist the irreversible boundary before asking UTM to boot the guest.
        self.write_owned_state()
        failure = subprocess.CalledProcessError(1, "osascript")
        with patch.object(vm, "run_script", side_effect=["", failure]):
            with self.assertRaises(subprocess.CalledProcessError):
                vm.operate("start", self.args, self.app, self.path)
        self.assertTrue(vm.load_state(self.path)["ever_started"])

    def test_stop_requests_graceful_shutdown_by_default(self):
        # A normal stop should not silently choose UTM's force-off default.
        self.write_owned_state()
        with patch.object(vm, "run_script", return_value="") as native:
            vm.operate("stop", self.args, self.app, self.path)
        self.assertTrue(native.call_args.args[1].endswith("stop ownedVM by request"))
        self.assertIn("if installerBusy then error", native.call_args.args[1])

    def test_forced_stop_explicitly_allows_utm_to_cancel_an_active_restore(self):
        # UTM may cancel a started restore on force; its download phase still rejects stop.
        self.write_owned_state(stage="installing", install_attempted=True)
        self.args.force = True
        with patch.object(vm, "run_script", return_value="") as native:
            vm.operate("stop", self.args, self.app, self.path)
        self.assertTrue(native.call_args.args[1].endswith("stop ownedVM by force"))
        self.assertNotIn("if installerBusy then error", native.call_args.args[1])

    def test_delete_requires_the_exact_confirmation_name(self):
        # --apply alone cannot remove the recorded machine.
        self.write_owned_state()
        self.args.confirm_delete = "another-vm"
        with patch.object(vm, "run_script") as native:
            with self.assertRaisesRegex(ValueError, "confirm-delete test-vm"):
                vm.operate("delete", self.args, self.app, self.path)
        native.assert_not_called()

    def test_delete_checks_ownership_and_stopped_state_in_same_script(self):
        # The guards and deletion share one AppleScript operation to prevent a lookup/action gap.
        state = self.write_owned_state()
        self.args.confirm_delete = "test-vm"
        with patch.object(vm, "run_script", return_value="") as native:
            vm.operate("delete", self.args, self.app, self.path)
        program = native.call_args.args[1]
        self.assertIn(self.identifier, program)
        self.assertIn(vm.marker(state), program)
        self.assertIn('name of ownedVM is not "test-vm"', program)
        # AppleScript must read a returned configuration record locally, not use it as an object specifier.
        self.assertIn("set ownedConfig to get configuration of ownedVM", program)
        self.assertIn("if notes of ownedConfig is not", program)
        self.assertIn("backend of ownedVM is not apple", program)
        self.assertIn("status of ownedVM is not stopped", program)
        self.assertIn("set installerRecord to query install ownedVM", program)
        self.assertIn("if installerBusy then error", program)
        self.assertTrue(program.endswith("delete ownedVM"))
        self.assertEqual(vm.load_state(self.path)["stage"], "deleted")

    def test_failed_ownership_guard_does_not_write_a_deletion_receipt(self):
        # A native name/token mismatch must propagate without claiming anything was deleted.
        original = self.write_owned_state()
        self.args.confirm_delete = "test-vm"
        failure = subprocess.CalledProcessError(1, "osascript", stderr="ownership token does not match")
        with patch.object(vm, "run_script", side_effect=failure):
            with self.assertRaises(subprocess.CalledProcessError):
                vm.operate("delete", self.args, self.app, self.path)
        self.assertEqual(vm.load_state(self.path), original)

    def test_delete_rejects_active_download_even_if_power_state_is_stopped(self):
        # UTM reports stopped during download, so power state alone is insufficient for deletion.
        original = self.write_owned_state(stage="installing", install_attempted=True)
        self.args.confirm_delete = "test-vm"
        failure = subprocess.CalledProcessError(1, "osascript", stderr="An installer/download is still active")
        with patch.object(vm, "run_script", side_effect=failure) as native:
            with self.assertRaises(subprocess.CalledProcessError):
                vm.operate("delete", self.args, self.app, self.path)
        program = native.call_args.args[1]
        self.assertLess(program.index("if installerBusy then error"), program.index("delete ownedVM"))
        self.assertIn("if not installerKnown then error", program)
        self.assertEqual(vm.load_state(self.path), original)

    def test_cleanup_confirmation_never_overrides_a_known_active_installer(self):
        # Recovery only tolerates lost/failed progress after UTM was fully quit and reopened.
        state = self.write_owned_state(stage="installing", install_attempted=True)
        guard = vm.installer_guard(state, allow_reset=True)
        self.assertIn("if installerBusy then error", guard)
        self.assertNotIn("if not installerKnown then error", guard)

    def test_invalid_uuid_and_symlink_state_are_refused(self):
        # Neither malformed identifiers nor filesystem indirection can select a target VM.
        self.write_owned_state(vm_uuid="not-a-uuid")
        with self.assertRaises(ValueError):
            vm.load_state(self.path)
        symlink = self.path.with_name("linked.json")
        symlink.symlink_to(self.path)
        with self.assertRaisesRegex(ValueError, "symlink"):
            vm.load_state(symlink)

    def test_status_preserves_install_success_across_utm_restart(self):
        # Remember completion before UTM discards its in-memory install-progress object.
        self.write_owned_state()
        with patch.object(vm, "run_script", side_effect=["stopped", "installed"]):
            result = vm.operate("status", self.args, self.app, self.path)
        self.assertEqual(result["installation"], "installed")
        self.assertTrue(vm.load_state(self.path)["installation_completed"])

    def test_status_does_not_treat_inactive_partial_progress_as_completed(self):
        # A false installing flag without full progress must not authorize first boot/reinstallation policy.
        self.write_owned_state()
        with patch.object(vm, "run_script", side_effect=["stopped", "incomplete: 0.5"]) as native:
            vm.operate("status", self.args, self.app, self.path)
        self.assertNotIn("installation_completed", vm.load_state(self.path))
        self.assertIn("progress of p is greater than or equal to 1", native.call_args.args[1])

    def test_apple_script_values_are_escaped_not_executed(self):
        # Even an unusual app path remains one AppleScript string literal.
        self.assertEqual(vm.quote('a"b\\c\nd'), '"a\\"b\\\\c\\nd"')
        with patch.object(vm.subprocess, "run", return_value=SimpleNamespace(stdout="stopped\n")) as native:
            self.assertEqual(vm.run_script(self.app, "return 1"), "stopped")
        arguments = native.call_args.args[0]
        self.assertEqual(arguments[:2], ["/usr/bin/osascript", "-e"])
        self.assertNotIn("shell", native.call_args.kwargs)


# Allow this focused safety suite to run with the built-in Python 3.9 interpreter.
if __name__ == "__main__":
    unittest.main()
