"""Run repeatable macOS VM infrastructure stages without storing desktop logins.

This standard-library controller runs on the physical Mac, either from Terminal
or a trusted self-hosted GitHub Actions runner in its logged-in desktop session.
It delegates every VM mutation to host_vm.py's ownership-checked API. A generation
has its own permanent receipt; recreating means choosing a new generation.
"""

# Parse explicit pipeline commands rather than evaluating caller-provided shell text.
import argparse
# Lock the physical host's pipeline state across independently dispatched jobs.
import fcntl
# Load the guest stage's shared schema without executing its command-line entry point.
import importlib.util
# Store machine-readable receipts without a third-party dependency.
import json
# Reserve private files/directories and atomically replace completed receipts.
import os
# Keep generation identifiers suitable for a directory and a UTM display name.
import re
# Invoke the existing VM helper through a structured argument vector.
import subprocess
# Reuse this Python 3.9+ interpreter for the helper and return useful exit codes.
import sys
# Use a monotonic deadline so wall-clock corrections cannot extend a restore wait.
import time
# Give each receipt a UTC timestamp independent of the host's timezone.
from datetime import datetime, timezone
# Resolve the controller, checkout and persistent metadata paths explicitly.
from pathlib import Path
# Validate VM identifiers and create unique atomic-write temporary filenames.
import uuid

# Resolve source files from this controller, not the runner's changing working directory.
ROOT = Path(__file__).resolve().parents[2]
HOST_HELPER = Path(__file__).with_name("host_vm.py")
# Distinguish this controller's receipts from unrelated JSON in an operator-selected directory.
PIPELINE_KIND = "research-workspace-macos-pipeline-v1"
VM_KIND = "research-workspace-macos-vm-v1"
# Avoid busy polling the macOS installer and its Apple Event bridge.
POLL_SECONDS = 15


def gui_module():
    """Use one request/report schema on both the host and the guest."""
    # Loading is deferred so unrelated lifecycle commands retain their existing behavior.
    spec = importlib.util.spec_from_file_location("workstation_gui_setup", Path(__file__).with_name("gui_setup.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PipelineError(RuntimeError):
    """An actionable refusal or incomplete operation, without sensitive helper output."""


def generation_name(value):
    """Keep one generation inside one directory; never allow path traversal."""
    # A bounded lowercase identifier also produces an unambiguous UTM display name.
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", value):
        raise argparse.ArgumentTypeError("Use 1–40 lowercase letters, digits or hyphens, starting with a letter or digit.")
    return value


def checked_paths(args):
    """Validate destinations before even a preview can describe unsafe persistence."""
    # Persistent state must survive actions/checkout cleanup and RUNNER_TEMP cleanup.
    if not args.state_root.is_absolute() or not args.utm_app.is_absolute():
        raise PipelineError("--state-root and --utm-app must both be absolute paths.")
    # Reject a direct symlink, then resolve ancestor links before checking containment.
    if args.state_root.is_symlink():
        raise PipelineError("--state-root must not be a symbolic link.")
    root = args.state_root.resolve()
    # State inside the checkout can be removed by the next checkout, losing safe deletion identity.
    if root == ROOT or ROOT in root.parents or root == Path(root.anchor):
        raise PipelineError("Choose a dedicated --state-root outside the source checkout, not a filesystem root.")
    # A runner's temporary directory is also unsuitable for durable ownership receipts.
    runner_temp = os.environ.get("RUNNER_TEMP")
    if runner_temp:
        temporary = Path(runner_temp).resolve()
        if root == temporary or temporary in root.parents:
            raise PipelineError("--state-root must survive jobs; do not put it under RUNNER_TEMP.")
    # Resolve the app once so every delegated lifecycle command addresses the same bundle.
    app = args.utm_app.resolve()
    generation = root / args.generation
    # Never follow a generation entry into another installation's metadata directory.
    if generation.is_symlink():
        raise PipelineError("The generation directory must not be a symbolic link.")
    return root, app, generation


def read_json(path):
    """Read private regular metadata without following a substituted symlink."""
    if path.is_symlink() or not path.is_file():
        raise PipelineError("Expected a regular metadata file: " + str(path))
    document = json.loads(path.read_text())
    if not isinstance(document, dict):
        raise PipelineError("Expected a JSON object in " + str(path))
    return document


def write_receipt(path, report):
    """Publish a complete owner-only receipt without partially overwriting its predecessor."""
    # Refuse redirects even when a symlink points at a nonexistent file.
    if path.is_symlink():
        raise PipelineError("The pipeline receipt must not be a symbolic link.")
    report["updated_utc"] = datetime.now(timezone.utc).isoformat()
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        # Closing the stream flushes the whole document before atomic replacement.
        with os.fdopen(descriptor, "w") as stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
        os.replace(str(temporary), str(path))
    finally:
        # Delete only this invocation's temporary receipt if writing/replacement failed.
        if temporary.exists():
            temporary.unlink()


class Controller:
    """Manage one explicitly selected generation while the caller holds the host lock."""

    def __init__(self, args, app, directory):
        self.args = args
        self.app = app
        self.directory = directory
        # Both paths are fixed; callers cannot pass an arbitrary manifest to delete.
        self.manifest = directory / "vm.json"
        self.receipt = directory / "pipeline.json"
        self.name = "research-macos-" + args.generation
        # A single bounded budget includes helper calls, installation and power-state waits.
        self.deadline = time.monotonic() + args.timeout_seconds

    def remaining(self):
        """Return a positive operation budget or fail without another native call."""
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise PipelineError("Pipeline deadline reached; metadata and VM are retained. Inspect status before explicit recovery or destruction.")
        return remaining

    def pause(self):
        """Wait a bounded interval rather than repeatedly querying UTM in a tight loop."""
        time.sleep(min(POLL_SECONDS, self.remaining()))

    def helper(self, command, *options):
        """Call the existing ownership guard and keep its private manifest output out of logs."""
        argv = [sys.executable, str(HOST_HELPER), command,
                "--utm-app", str(self.app), "--state-file", str(self.manifest), *options]
        try:
            # Capture output: create/start/stop print owner_token, which must stay off CI logs.
            completed = subprocess.run(argv, check=True, capture_output=True, text=True,
                                       timeout=min(650, self.remaining()))
        except subprocess.TimeoutExpired as error:
            # A timed-out Apple Event may still have started work; never assume rollback.
            raise PipelineError("VM helper timed out during " + command + "; keep the generation and inspect its status. No automatic cleanup was attempted.") from error
        except subprocess.CalledProcessError as error:
            # Do not echo subprocess stdout, stderr or a generated AppleScript containing identity tokens.
            raise PipelineError("VM helper refused or failed " + command + " (exit " + str(error.returncode) + "). Run host_vm.py status with this generation's vm.json to inspect native diagnostics; no automatic cleanup was attempted.") from error
        try:
            result = json.loads(completed.stdout)
        except (TypeError, ValueError) as error:
            raise PipelineError("VM helper returned an unreadable result during " + command + "; inspect the retained generation before retrying.") from error
        if not isinstance(result, dict):
            raise PipelineError("VM helper returned an unexpected result during " + command + ".")
        return result

    def manifest_state(self):
        """Validate the selected generation's ownership before relying on saved completion."""
        state = read_json(self.manifest)
        if state.get("kind") != VM_KIND or state.get("name") != self.name:
            raise PipelineError("The VM manifest does not belong to this pipeline generation.")
        # A reserved manifest without a UUID is deliberately not adopted by this controller.
        try:
            uuid.UUID(state["vm_uuid"])
            uuid.UUID(state["owner_token"])
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise PipelineError("The VM manifest lacks a valid recorded identity; inspect UTM and the generation manually.") from error
        if Path(state.get("utm_app", "")).resolve() != self.app:
            raise PipelineError("The manifest was created with a different UTM application path.")
        return state

    def report(self):
        """Require a pipeline-owned receipt instead of adopting an arbitrary directory."""
        report = read_json(self.receipt)
        if (report.get("kind") != PIPELINE_KIND or report.get("generation") != self.args.generation
                or report.get("name") != self.name or report.get("utm_app") != str(self.app)):
            raise PipelineError("The pipeline receipt does not match this generation and UTM application.")
        return report

    def summary(self, report, current=None):
        """Return only intentional nonsecret fields to GitHub logs or the terminal."""
        output = {"generation": self.args.generation, "name": self.name,
                  "stage": report["stage"], "state_file": str(self.manifest)}
        if current:
            # Never relay arbitrary helper keys: its owner_token is private metadata.
            if "power_status" in current:
                output["power_status"] = current["power_status"]
            if "installation" in current:
                installation = str(current["installation"])
                # Native diagnostic text can contain generated AppleScript; keep it out of CI logs.
                safe = installation in ("installed", "installed (recorded completion)", "not applicable")
                safe = safe or bool(re.fullmatch(r"(?:installing|incomplete): [0-9.]+", installation))
                output["installation"] = installation if safe else "unavailable; inspect with host_vm.py status"
        if report.get("next"):
            output["next"] = report["next"]
        if report.get("gui_setup"):
            # Only the host's normalized app-state summary enters the pipeline log.
            output["gui_setup"] = report["gui_setup"]
        return output

    def wait_installed(self):
        """Require restore completion and stopped power before first boot."""
        while True:
            current = self.helper("status")
            state = self.manifest_state()
            installation = current.get("installation", "")
            # An active installer always wins over a stale completion flag.
            if not installation.startswith("installing:"):
                # A successful earlier status persisted this flag before a UTM restart lost query history.
                completed = installation == "installed" or state.get("installation_completed") is True
                if not completed:
                    raise PipelineError("Restore failed or its completion could not be verified. Keep this generation, inspect host_vm.py status, and recover explicitly.")
                if current.get("power_status") == "stopped":
                    return current
            self.pause()

    def wait_power(self, expected):
        """Observe real power state rather than treating a requested transition as complete."""
        while True:
            current = self.helper("status")
            if current.get("power_status") == expected:
                return current
            self.pause()

    def create(self):
        """Create fresh infrastructure and stop the pipeline at the manual account checkpoint."""
        # Exclusive directory creation prevents replacing even a deleted generation's receipt.
        self.directory.mkdir(mode=0o700)
        report = {"kind": PIPELINE_KIND, "generation": self.args.generation,
                  "name": self.name, "utm_app": str(self.app), "stage": "creation_requested"}
        write_receipt(self.receipt, report)
        try:
            options = ["--name", self.name, "--apply"]
            if self.args.ipsw:
                options += ["--ipsw", str(self.args.ipsw.resolve())]
            self.helper("create", *options)
            # Read the real manifest before another action; do not rely only on command output.
            self.manifest_state()
            report["stage"] = "installation_requested"
            write_receipt(self.receipt, report)
            self.helper("install", "--apply")
            report["stage"] = "waiting_for_installation"
            write_receipt(self.receipt, report)
            self.wait_installed()
            report["stage"] = "boot_requested"
            write_receipt(self.receipt, report)
            self.helper("start", "--apply")
            current = self.wait_power("started")
            # Host macOS 26 cannot use UTM's macOS 27 first-account provisioning API.
            report["stage"] = "ready_for_manual_setup"
            report["next"] = "Complete guest Setup Assistant and guest_setup.sh, then run this controller's gui-setup stage for 1Password, Chrome and Outlook. Sign-ins, permissions and Codex pairing remain explicit acceptance steps."
            write_receipt(self.receipt, report)
            return self.summary(report, current)
        except (Exception, KeyboardInterrupt):
            # Cancellation/failure is not authority to delete infrastructure or a completed guest.
            report["failed_after_stage"] = report["stage"]
            report["stage"] = "incomplete"
            report["next"] = "Inspect this generation with status. Keep its files; use explicit owned-VM cleanup if needed, then choose a new generation for another create."
            write_receipt(self.receipt, report)
            raise

    def status(self):
        """Show a deleted receipt without launching UTM, or inspect the owned live guest."""
        report = self.report()
        # An interrupted create may have reserved a generation before obtaining a VM UUID.
        if not self.manifest.exists():
            return self.summary(report)
        state = self.manifest_state()
        if state.get("stage") == "deleted":
            report["stage"] = "deleted"
            return self.summary(report, {"power_status": "absent", "installation": "not applicable"})
        current = self.helper("status")
        if state.get("installation_completed") and not current.get("installation", "").startswith("installing:"):
            current["installation"] = "installed (recorded completion)"
        return self.summary(report, current)

    def gui_setup(self):
        """Issue a guest-bound request or import its explicitly recorded UI setup result."""
        report = self.report()
        state = self.manifest_state()
        # A receipt from a former VM must never be reused for a new or deleted generation.
        if state.get("stage") == "deleted" or not state.get("installation_completed"):
            raise PipelineError("GUI setup requires this generation's installed, non-deleted VM.")
        identity = self.helper("identity")
        if (identity.get("vm_uuid", "").lower() != state["vm_uuid"].lower()
                or identity.get("name") != self.name or identity.get("power_status") != "started"):
            raise PipelineError("Start the exact owned VM before entering or importing GUI setup.")
        gui = gui_module()
        request_path = self.directory / "gui-request.json"
        result_path = self.directory / "gui-result.json"
        supplied = getattr(self.args, "gui_report", None)
        restart = getattr(self.args, "restart_gui", False)
        # A new request invalidates all prior confirmations; never combine reset and import.
        if restart and supplied:
            raise PipelineError("Restart GUI setup separately before importing a new guest report.")
        expected = {"kind": gui.REQUEST_KIND, "request_id": str(uuid.uuid4()),
                    "generation": self.args.generation, "vm_uuid": state["vm_uuid"].lower(),
                    "expected_mac": identity["network_mac"].lower(), "apps": list(gui.APPS)}
        gui.validate_request(expected)
        if request_path.exists() or request_path.is_symlink():
            request = gui.validate_request(gui.read_json(request_path))
            # Preserve the nonce on resume, but require a new request after device changes.
            for key in ("generation", "vm_uuid", "expected_mac", "apps"):
                if request[key] != expected[key] and not restart:
                    raise PipelineError("GUI request no longer matches this VM; explicitly restart GUI setup.")
            if restart:
                request = expected
                gui.write_json(request_path, request)
        else:
            if supplied:
                raise PipelineError("Issue a GUI setup request before importing a guest result.")
            request = expected
            gui.write_json(request_path, request)
        # Importing is an operator action, not cryptographic proof of a live authenticated session.
        # Schema validation rejects passwords, arbitrary notes and unknown fields before persistence.
        result = None
        if result_path.exists() and not restart:
            stored = gui.read_json(result_path)
            if stored.get("request_id") == request["request_id"]:
                # Corrupt current history must fail; discarding it could allow a stale replay.
                result = gui.validate_report(stored, request)
            elif not gui.valid_uuid(stored.get("request_id")):
                raise PipelineError("The saved GUI result has no valid request identity; inspect the retained file before restarting setup.")
            # An older request's report is retained but never advances this new request.
        if supplied:
            incoming = gui.validate_report(gui.read_json(supplied), request)
            # A report copied before a recheck must not restore its revoked confirmations.
            # Equal identical reports are safe to import again after a lost host response.
            if result and (incoming["revision"] < result["revision"]
                           or (incoming["revision"] == result["revision"] and incoming != result)):
                raise PipelineError("The GUI report is older than or conflicts with the last imported revision. Transfer the latest guest report, or explicitly restart GUI setup if its history was lost.")
            result = incoming
            gui.write_json(result_path, result)
        apps = {key: (result["apps"][key]["state"] if result else "not_started") for key in gui.APPS}
        confirmed = all(value == "operator_confirmed" for value in apps.values())
        report["stage"] = "gui_setup_operator_confirmed" if confirmed else "gui_setup_needs_attention"
        report["gui_setup"] = {"request_file": str(request_path), "result_file": str(result_path),
                               "apps": apps, "evidence": "operator_report_only" if result else "not_run"}
        report["next"] = ("Operator confirmations are recorded, not continuously verified. Complete separate Codex/remote/browser acceptance; use --restart-gui to recheck sign-ins."
                          if confirmed else "Copy gui-request.json into the guest, run gui_setup.py there, complete requested authentication, then import the nonsecret report with --gui-report. Exit 2 means attention is required.")
        write_receipt(self.receipt, report)
        return self.summary(report, identity)

    def destroy(self):
        """Stop and delete the selected generation without removing its recovery receipt."""
        # This exact name confirmation is checked before any native query or shutdown.
        if self.args.confirm_delete != self.name:
            raise PipelineError("Destruction requires --confirm-delete " + self.name)
        report = self.report()
        state = self.manifest_state()
        if state.get("stage") == "deleted":
            report["stage"] = "deleted"
            return self.summary(report, {"power_status": "absent"})
        current = self.helper("status")
        # Power may say stopped while IPSW download is active; never cancel it implicitly.
        if current.get("installation", "").startswith("installing:"):
            raise PipelineError("An installer is active. Wait for it or use the documented manual installer recovery; this pipeline never quits UTM or resets installer guards.")
        if current.get("power_status") != "stopped":
            options = ["--apply"]
            if self.args.force_stop:
                options += ["--force"]
            self.helper("stop", *options)
            try:
                self.wait_power("stopped")
            except PipelineError as error:
                raise PipelineError("The VM did not confirm shutdown before the deadline. It was not deleted. Save guest work and retry destroy with an explicit --force-stop only if acceptable.") from error
        # The lower-level helper rechecks UUID/name/token/backend/power/installer together.
        self.helper("delete", "--confirm-delete", self.name, "--apply")
        if self.manifest_state().get("stage") != "deleted":
            raise PipelineError("Deletion returned without a deleted manifest; retain state and inspect UTM.")
        report["stage"] = "deleted"
        report["next"] = "Keep this receipt. Choose a new generation to create another VM; installer downloads remain reusable."
        write_receipt(self.receipt, report)
        return self.summary(report, {"power_status": "absent"})


def main(argv=None):
    """Preview by default; explicit apply permits lifecycle work or GUI-stage receipts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("create", "status", "destroy", "gui-setup"))
    parser.add_argument("--generation", required=True, type=generation_name)
    parser.add_argument("--state-root", required=True, type=Path,
                        help="Dedicated durable directory outside the checkout and RUNNER_TEMP")
    parser.add_argument("--utm-app", required=True, type=Path, help="Absolute verified UTM.app path")
    parser.add_argument("--apply", action="store_true", help="Execute create/destroy/GUI-stage tracking; otherwise show a plan")
    parser.add_argument("--gui-report", type=Path, help="For gui-setup: import the guest's nonsecret per-app report")
    parser.add_argument("--restart-gui", action="store_true", help="For gui-setup: issue a new request and invalidate previous confirmations")
    parser.add_argument("--ipsw", type=Path, help="Optional retained Apple restore image for create")
    parser.add_argument("--confirm-delete", help="For destroy: repeat research-macos-GENERATION exactly")
    parser.add_argument("--force-stop", action="store_true", help="For destroy: explicitly permit loss of unsaved guest work")
    parser.add_argument("--timeout-seconds", type=int, default=5400, help="Total lifecycle wait budget; default 90 minutes")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout_seconds <= 21600:
        parser.error("Choose a timeout between 1 and 21600 seconds.")
    if args.ipsw and (args.command != "create" or not args.ipsw.is_file()):
        parser.error("--ipsw is for create only and must name an existing restore file.")
    if args.force_stop and args.command != "destroy":
        parser.error("--force-stop is only valid with destroy.")
    if (args.gui_report or args.restart_gui) and args.command != "gui-setup":
        parser.error("--gui-report and --restart-gui are only valid with gui-setup.")
    if args.gui_report and args.restart_gui:
        parser.error("Restart GUI setup separately from importing a report.")
    # Restore process-global umask when tests or another Python caller invoke main directly.
    previous_umask = None
    try:
        root, app, directory = checked_paths(args)
        if args.command != "status" and not args.apply:
            # A preview needs neither UTM nor a state directory and creates no lock/receipt.
            print(json.dumps({"command": args.command, "apply": False,
                              "generation": args.generation, "name": "research-macos-" + args.generation,
                              "utm_app": str(app), "state_file": str(directory / "vm.json"),
                              "checkpoint": "Guest account, app sign-ins and macOS permissions are separate manual steps."}, indent=2))
            return 0
        # New files belong only to the runner/operator account, without changing existing permissions.
        previous_umask = os.umask(0o077)
        if args.command == "create":
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not root.is_dir():
            raise PipelineError("No pipeline state directory exists; inspect the requested generation.")
        # One persistent lock serializes lifecycle work and GUI tracking on this physical host.
        descriptor = os.open(str(root / ".pipeline.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            controller = Controller(args, app, directory)
            result = getattr(controller, args.command.replace("-", "_"))()
        print(json.dumps(result, indent=2))
        # A launched app or pending human step must not appear green to a pipeline caller.
        if args.command == "gui-setup" and result["stage"] != "gui_setup_operator_confirmed":
            return 2
        return 0
    except (PipelineError, OSError, ValueError, KeyError) as error:
        # Errors never include helper stdout or its private ownership token.
        print("macOS pipeline: " + str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("macOS pipeline interrupted; generation state was retained for inspection.", file=sys.stderr)
        return 130
    finally:
        if previous_umask is not None:
            os.umask(previous_umask)


# Unit tests can import all functions without opening UTM or creating directories.
if __name__ == "__main__":
    sys.exit(main())
