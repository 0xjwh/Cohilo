"""Create and manage one owned macOS desktop VM using UTM's supported AppleScript API.

Run on the physical Apple Silicon Mac with Python 3.9 or newer. No third-party
Python package is needed. Every mutation requires --apply; create and install
are deliberately separate because an Apple recovery download is large. This
helper never installs UTM, copies host credentials, or changes the Lima server.
"""

# Parse human-readable commands and reject invalid options before using UTM.
import argparse
# Serialize lifecycle commands so start/install/delete cannot race on one manifest.
import fcntl
# Encode the small ownership manifest without adding a Python dependency.
import json
# Atomically reserve/write state and restrict its filesystem permissions.
import os
# Check that the host CPU is compatible with Apple's macOS virtualization.
import platform
# Read the installed application's version without launching the application.
import plistlib
# Restrict names to a predictable, single-line form for safe ownership checks.
import re
# Invoke native tools as argument arrays; no command goes through a shell.
import subprocess
# Exit with a failing status when an operation cannot safely proceed.
import sys
# Generate independent identifiers for the VM ownership marker and state writes.
import uuid
# Keep all path manipulation explicit and independent of the caller's cwd.
from pathlib import Path

# Resolve the Chat repository root from this file's deploy/macos location.
ROOT = Path(__file__).resolve().parents[2]
# Keep VM metadata in the existing ignored runtime-data area, outside source.
DEFAULT_STATE = ROOT / "data/deployment/macos-vm/state.json"
# A versioned marker distinguishes our state file from unrelated JSON files.
STATE_KIND = "research-workspace-macos-vm-v1"
# The installed UTM version must expose macOS creation and installation scripting.
MIN_UTM_VERSION = (5, 0, 9)
# These commands alter either VM data, power state, or installer state.
MUTATIONS = {"create", "install", "start", "stop", "delete"}


def quote(value):
    """Represent a value as an AppleScript string, never as executable syntax."""
    # Backslashes must be escaped before quotes and control characters.
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    # A literal newline would otherwise change the generated program structure.
    return '"' + escaped.replace("\n", "\\n").replace("\r", "\\r") + '"'


def script(app, body):
    """Address this exact UTM.app rather than an arbitrary installed copy."""
    # An extended Apple Event timeout allows Apple's hardware lookup on creation.
    return "with timeout of 600 seconds\n" + "tell application " + quote(app) + "\n" + body + "\nend tell\nend timeout"


def run_script(app, body):
    """Execute a supported UTM AppleScript and return its text result."""
    # The subprocess timeout is slightly longer than the Apple Event timeout.
    result = subprocess.run(["/usr/bin/osascript", "-e", script(app, body)],
                            check=True, text=True, capture_output=True, timeout=620)
    # Strip the output terminator without hiding any nonzero exit status.
    return result.stdout.strip()


def checked_name(value):
    """Use simple display names that can be compared exactly in saved state."""
    # Reject separators, control characters and overly long names at the CLI boundary.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value):
        raise argparse.ArgumentTypeError("Use 1–80 letters, digits, dots, underscores or hyphens for the VM name.")
    # Preserve the chosen case: ownership comparison must be exact.
    return value


def marker(state):
    """Make the VM's visible Notes field carry a second ownership check."""
    # The random token prevents an unrelated VM with the same name being adopted.
    return STATE_KIND + ":" + state["owner_token"]


def load_state(path):
    """Validate metadata before it can identify a VM for a destructive operation."""
    # Symlinks are unnecessary for a private manifest and make ownership ambiguous.
    if path.is_symlink():
        raise ValueError("The state file must not be a symlink.")
    # Missing or malformed state is an error; we never infer ownership from a name.
    state = json.loads(path.read_text())
    # Refuse unrelated documents and unknown future schema versions.
    if state.get("kind") != STATE_KIND:
        raise ValueError("This is not a recognized VM ownership manifest.")
    # Validate both the display name and the cryptographic-strength random token.
    checked_name(state["name"])
    uuid.UUID(state["owner_token"])
    # A missing VM id records an interrupted creation and is intentionally unusable.
    if not state.get("vm_uuid"):
        raise ValueError("Creation did not record a VM UUID. Inspect UTM and the manifest before recovery; do not create another VM blindly.")
    # Invalid identifiers cannot be interpolated into subsequent AppleScript commands.
    uuid.UUID(state["vm_uuid"])
    # Return only after all identifiers used by the lifecycle commands are valid.
    return state


def save_state(path, state, exclusive=False):
    """Reserve new state exclusively or replace existing metadata atomically."""
    # This creates only the selected runtime-data directory, never a VM image tree.
    path.parent.mkdir(parents=True, exist_ok=True)
    # The initial reservation must fail if another run already owns this filename.
    if exclusive:
        descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        # Close the file even if serialization or writing raises an exception.
        with os.fdopen(descriptor, "w") as stream:
            json.dump(state, stream, indent=2)
            stream.write("\n")
        return
    # A unique neighboring file permits atomic replacement on the same filesystem.
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        # Flush a complete JSON document before exposing it at the manifest path.
        with os.fdopen(descriptor, "w") as stream:
            json.dump(state, stream, indent=2)
            stream.write("\n")
        os.replace(str(temporary), str(path))
    finally:
        # Remove only this exact temporary metadata file if replacement failed.
        if temporary.exists():
            temporary.unlink()


def ownership_guard(state):
    """Check UUID, name, Notes token and backend inside the same Apple Event."""
    # UUID lookup never selects the first VM or searches using an approximate name.
    return ("set ownedVM to virtual machine id " + quote(state["vm_uuid"]) + "\n"
            # Verify the user did not repurpose or rename the recorded machine.
            "if name of ownedVM is not " + quote(state["name"]) + " then error \"VM name does not match ownership manifest.\"\n"
            # Materialize the returned record before reading its Notes field; it is not an object specifier.
            "set ownedConfig to get configuration of ownedVM\n"
            # The second marker rejects state files accidentally pointing at another VM.
            "if notes of ownedConfig is not " + quote(marker(state)) + " then error \"VM ownership token does not match.\"\n"
            # This helper has no authority to operate on existing Linux/QEMU VMs.
            "if backend of ownedVM is not apple then error \"Expected the Apple virtualization backend.\"\n")


def installer_guard(state, allow_reset=False):
    """Reject an asynchronous installer even while its VM power state is stopped."""
    # A newly created blank VM legitimately has no installer record yet.
    may_have_installer = state.get("install_attempted") or state.get("stage") != "created"
    # After UTM restarts its in-memory progress disappears; require explicit recovery confirmation.
    require_known = may_have_installer and not allow_reset and not state.get("installation_completed")
    # Read the result first and raise outside the try block so our own safety error is never swallowed.
    return ("set installerKnown to false\n"
            "set installerBusy to false\n"
            "set installerProblem to \"\"\n"
            "try\n"
            "set installerRecord to query install ownedVM\n"
            "set installerBusy to installing of installerRecord\n"
            "set installerKnown to true\n"
            "on error problemText\n"
            "set installerProblem to problemText\n"
            "end try\n"
            "if installerBusy then error \"An installer/download is still active. Wait for it, or fully quit UTM to cancel before reopening and retrying cleanup.\"\n" +
            # The reset option never bypasses installerBusy; it handles only missing/failed query state.
            ("if not installerKnown then error \"Cannot verify installer completion. Fully quit UTM, reopen it, then repeat delete with --confirm-installer-reset. Details: \" & installerProblem\n" if require_known else ""))


def preflight(app):
    """Inspect prerequisites without downloading, launching or changing a VM."""
    # macOS guests require an Apple Silicon Mac for this supported UTM path.
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("Run the host helper on an Apple Silicon Mac, outside Rosetta.")
    # UTM's supported scripting creation path requires host macOS 13 or later.
    if int(platform.mac_ver()[0].split(".")[0]) < 13:
        raise ValueError("UTM scripted Apple VM creation requires macOS 13 or newer.")
    # Read the trusted app bundle the user already downloaded and verified.
    with (app / "Contents/Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    # Accept a release suffix while comparing the three numeric version components.
    version = str(info.get("CFBundleShortVersionString", ""))
    parts = tuple(int(part) for part in re.findall(r"\d+", version)[:3])
    if parts < MIN_UTM_VERSION:
        raise ValueError("UTM 5.0.9 or newer is required for scripted macOS installation.")
    # Confirm this is the expected application rather than an arbitrary app bundle.
    if info.get("CFBundleIdentifier") != "com.utmapp.UTM":
        raise ValueError("The selected application is not the expected UTM bundle.")
    # These useful facts also make verification output reproducible in the runbook.
    return {"host_macos": platform.mac_ver()[0], "architecture": platform.machine(),
            "utm_version": version, "utm_app": str(app),
            "setup_assistant": "Complete account setup in the VM window; no host credentials are copied."}


def create(args, app, path):
    """Create a stopped blank macOS VM and immediately record its ownership."""
    # Refuse to replace any previous state, including an interrupted creation record.
    if path.exists() or path.is_symlink():
        raise ValueError("A state file already exists. Use its status command; do not overwrite it.")
    # Check the human-readable name before writing state or allocating a disk.
    exists = run_script(app, "return exists virtual machine named " + quote(args.name))
    if exists == "true":
        raise ValueError("A UTM VM already has this name. Choose a new name; existing VMs are never adopted.")
    # Reserve metadata before the remote operation so an interruption stays visible.
    state = {"kind": STATE_KIND, "name": args.name, "owner_token": str(uuid.uuid4()),
             "vm_uuid": None, "stage": "creating", "ever_started": False,
             "utm_app": str(app)}
    save_state(path, state, exclusive=True)
    # UTM expects RAM and drive sizes in MiB; the user-facing disk option uses GiB.
    config = ("name:" + quote(args.name) + ", notes:" + quote(marker(state)) +
              ", os:macOS, memory:" + str(args.memory_mib) + ", cpu cores:" + str(args.cpus) +
              ", drives:{{guest size:" + str(args.disk_gib * 1024) + "}}" +
              # No host directories or USB devices are attached to the guest.
              ", directory shares:{}, network interfaces:{{mode:shared}}")
    # A local Apple IPSW makes the chosen OS repeatable; omission uses Apple's latest compatible image.
    if args.ipsw:
        config += ", macRecoveryIpsw:(POSIX file " + quote(Path(args.ipsw).expanduser().resolve()) + ")"
    # Native macOS creation supplies the display, keyboard and pointer automatically.
    body = "set newVM to make new virtual machine with properties {backend:apple, configuration:{" + config + "}}\nreturn id of newVM"
    identifier = run_script(app, body)
    # Keep only a valid returned UUID; a failure leaves the reserved manifest for investigation.
    state["vm_uuid"] = str(uuid.UUID(identifier))
    state["stage"] = "created"
    save_state(path, state)
    # The VM remains stopped and uninstalled until the separate install command.
    return state


def operate(command, args, app, path):
    """Operate only on the exact VM identified by a validated ownership manifest."""
    # Every path, including read-only status, first validates the saved identity.
    state = load_state(path)
    guard = ownership_guard(state)
    if command == "identity":
        # Return only public VM identity and its first adapter, never the ownership token.
        # The GUI stage uses this MAC to reject a request executed inside another guest.
        status = run_script(app, guard + "return (status of ownedVM) as text")
        address = run_script(app, guard + "set vmConfig to get configuration of ownedVM\n"
                             "set adapters to network interfaces of vmConfig\n"
                             "return address of item 1 of adapters").lower()
        # A missing/unsupported adapter must fail rather than weaken guest binding.
        if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", address):
            raise ValueError("The owned VM did not return a valid network adapter identity.")
        return {"name": state["name"], "vm_uuid": state["vm_uuid"],
                "power_status": status, "network_mac": address}
    if command == "status":
        # Query installation separately because UTM forgets that progress after app restart.
        status = run_script(app, guard + "return (status of ownedVM) as text")
        try:
            progress = run_script(app, guard + "set p to query install ownedVM\nif not installing of p and progress of p is greater than or equal to 1 then return \"installed\"\nif not installing of p then return \"incomplete: \" & ((progress of p) as text)\nreturn \"installing: \" & ((progress of p) as text)")
            # Persist successful restore so UTM can be quit before the first boot.
            if progress == "installed":
                state["installation_completed"] = True
                save_state(path, state)
        except subprocess.CalledProcessError as error:
            # Show restore failures or unavailable progress; neither means installation succeeded.
            progress = (error.stderr or str(error)).strip()
        return {"name": state["name"], "vm_uuid": state["vm_uuid"], "stage": state["stage"],
                "power_status": status, "installation": progress}
    if command == "install":
        # Reinstall erases the primary drive, so disallow it after any requested first boot.
        if state.get("ever_started") or state.get("installation_completed"):
            raise ValueError("Installation is disabled after a completed restore or first boot because it erases the guest disk.")
        # One request per VM prevents repeating a restore after a timeout or asynchronous failure.
        if state.get("install_attempted") or state.get("stage") != "created":
            raise ValueError("Installation was already requested. Use status; after a failed restore, clean up this test VM and create a fresh one instead of reinstalling its disk.")
        # Record before sending the Apple Event: a lost reply must not allow a second installer.
        state["install_attempted"] = True
        state["stage"] = "installation_requested"
        save_state(path, state)
        # UTM downloads the selected compatible IPSW if creation did not specify one.
        run_script(app, guard + "install ownedVM")
        state["stage"] = "installing"
    elif command == "start":
        # Before the first boot, require a successful restore recorded by this UTM process.
        if not state.get("ever_started") and not state.get("installation_completed") and not args.confirm_installed:
            run_script(app, guard + "set p to query install ownedVM\nif installing of p then error \"Installation is still in progress.\"\nif progress of p is less than 1 then error \"Installation has not completed.\"")
        # Record the point of no return before boot; failed starts can still be retried safely.
        state["ever_started"] = True
        state["installation_completed"] = True
        state["stage"] = "boot_requested"
        save_state(path, state)
        run_script(app, guard + "start ownedVM")
    elif command == "stop":
        # A graceful request is the default; --force explicitly selects power-off.
        method = "force" if args.force else "request"
        # UTM itself force-cancels an active restore even for "by request"; guard the default path.
        restore_check = "" if args.force else installer_guard(state)
        run_script(app, guard + restore_check + "stop ownedVM by " + method)
        state["stage"] = "shutdown_requested"
    elif command == "delete":
        # Require the exact display name in addition to --apply and the ownership checks.
        if args.confirm_delete != state["name"]:
            raise ValueError("Deletion requires --confirm-delete " + state["name"])
        # Refuse to delete a running VM; the operator must stop and verify it first.
        run_script(app, guard + installer_guard(state, args.confirm_installer_reset) +
                   "if status of ownedVM is not stopped then error \"Stop this VM before deleting it.\"\ndelete ownedVM")
        # Keep a small deletion receipt; never recursively delete an arbitrary filesystem path.
        state["stage"] = "deleted"
        save_state(path, state)
        return state
    # Preserve the returned state even when a requested shutdown is still finishing.
    save_state(path, state)
    return state


def main(argv=None):
    """Validate the request, show a plan by default, and execute only with --apply."""
    parser = argparse.ArgumentParser(description=__doc__)
    # A positional command keeps the small lifecycle visible in --help output.
    parser.add_argument("command", choices=["plan", "preflight", "create", "install", "status", "identity", "start", "stop", "delete"])
    parser.add_argument("--utm-app", type=Path, default=Path("/Applications/UTM.app"), help="Exact verified UTM.app bundle")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE, help="Private ownership manifest; retain it until deletion")
    parser.add_argument("--name", type=checked_name, default="research-macos-dev", help="Name used only when creating a new VM")
    parser.add_argument("--memory-mib", type=int, default=12288, help="Guest RAM in MiB (12288 = 12 GiB)")
    parser.add_argument("--cpus", type=int, default=6, help="Virtual CPU cores")
    parser.add_argument("--disk-gib", type=int, default=96, help="Maximum guest disk size in GiB")
    parser.add_argument("--ipsw", type=Path, help="Optional local Apple restore image; otherwise UTM downloads latest compatible macOS")
    parser.add_argument("--apply", action="store_true", help="Actually execute the requested mutation")
    parser.add_argument("--force", action="store_true", help="For stop only: power off immediately, potentially losing guest changes")
    parser.add_argument("--confirm-delete", help="For delete only: repeat the exact VM name")
    parser.add_argument("--confirm-installed", action="store_true", help="For first start only: confirm you verified restore finished in UTM if UTM restarted and lost installer progress")
    parser.add_argument("--confirm-installer-reset", action="store_true", help="For delete only: confirm you fully quit and reopened UTM after an interrupted/failed installer; never bypasses a known active installer")
    args = parser.parse_args(argv)
    # Resolve paths explicitly; the chosen working directory does not change VM selection.
    app = args.utm_app.expanduser().resolve()
    path = args.state_file.expanduser().absolute()
    # Bound resource values to catch unit mistakes before allocating VM storage.
    if not 4096 <= args.memory_mib <= 131072 or not 1 <= args.cpus <= 64 or not 32 <= args.disk_gib <= 2048:
        parser.error("Choose 4096–131072 MiB RAM, 1–64 CPUs and a 32–2048 GiB disk appropriate for this Mac.")
    # Catch a mistyped local restore image before reserving ownership or creating a disk.
    if args.ipsw and not args.ipsw.expanduser().is_file():
        parser.error("--ipsw must point to an existing local Apple restore image.")
    # A plan never launches UTM or reserves a state file and works before installation.
    if args.command == "plan" or (args.command in MUTATIONS and not args.apply):
        print(json.dumps({"command": args.command, "apply": False, "utm_app": str(app),
                          "state_file": str(path), "name_for_creation": args.name,
                          "memory_mib": args.memory_mib, "cpus": args.cpus, "disk_gib": args.disk_gib,
                          "network": "shared NAT", "host_directory_shares": [],
                          "clipboard": "UTM Apple backend default: disabled; do not enable sharing in settings",
                          "next": "Read the macOS workstation runbook; add --apply to a mutation when ready."}, indent=2))
        return 0
    try:
        # All real commands inspect platform and application prerequisites first.
        facts = preflight(app)
        if args.command == "preflight":
            result = facts
        else:
            # Opening the exact bundle registers its AppleScript dictionary and may request Automation permission.
            subprocess.run(["/usr/bin/open", "-a", str(app)], check=True, timeout=30)
            # Use a separate lock file because atomic manifest replacement changes its inode.
            path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = path.with_name(path.name + ".lock")
            # Refuse symlinks: the locking file must belong to this explicit state path.
            lock_descriptor = os.open(str(lock_path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            with os.fdopen(lock_descriptor, "r+") as lock:
                # Fail immediately when another lifecycle command is already using this state.
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = create(args, app, path) if args.command == "create" else operate(args.command, args, app, path)
        # Structured output can be saved as a verification receipt or read directly.
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        # Include native AppleScript diagnostics instead of concealing permission or installer errors.
        detail = getattr(error, "stderr", None) or str(error)
        print("macOS VM helper: " + detail.strip(), file=sys.stderr)
        return 1


# Importing this module in tests does not allocate a VM or open any application.
if __name__ == "__main__":
    sys.exit(main())
