"""Prepare and record the GUI-account setup stage inside the intended macOS VM.

This first stage opens installed applications and records explicit operator
confirmation. It never retrieves passwords, fills login fields, grants macOS
permissions, or infers authentication from an application merely opening.
"""

# Parse explicit preview/apply choices without running a GUI as an import side effect.
import argparse
# Serialize changes to one guest report so two invocations cannot lose confirmations.
import fcntl
# Store only the fixed, nonsecret request/report schema.
import json
# Inspect the actual guest account and create private files without following links.
import os
# Verify the intended operating system and CPU before opening any application.
import platform
# Read an installed application's declared identity and displayed version.
import plistlib
# Resolve the current account's short name without reading credentials.
import pwd
# Validate bounded identifiers and MAC addresses without interpolating executable text.
import re
# Reject FIFOs, devices and other unexpected receipt-file types.
import stat
# Invoke native tools through argument arrays, never through a shell.
import subprocess
# Return distinct complete, incomplete and error statuses to an orchestrator.
import sys
# Timestamp operator confirmation without recording account names or login contents.
from datetime import datetime, timezone
# Keep explicit source-independent input/output and application paths.
from pathlib import Path
# Validate correlation identifiers and give atomic writes unique temporary filenames.
import uuid

# These identifiers are shared with the host controller; changing them changes the schema.
REQUEST_KIND = "research-macos-gui-request-v1"
REPORT_KIND = "research-macos-gui-report-v1"
# The current scope is fixed; a request cannot select arbitrary apps or executable paths.
APPS = {
    "onepassword": {
        "path": "/Applications/1Password.app",
        "bundle_id": "com.1password.1password",
        "check": "Confirm the intended account is signed in and its vault is usable without exposing any secret.",
    },
    "chrome": {
        "path": "/Applications/Google Chrome.app",
        "bundle_id": "com.google.Chrome",
        "check": "Confirm the intended Chrome profile is signed in; individual website sessions are separate.",
    },
    "outlook": {
        "path": "/Applications/Microsoft Outlook.app",
        "bundle_id": "com.microsoft.Outlook",
        "check": "Confirm the intended account is added and its inbox loads; do not send a test message.",
    },
}
# Limit report size before parsing; none of these files should contain screenshots or credentials.
MAX_DOCUMENT_BYTES = 65536
# A host can reject older reports after a recheck, even within the same request.
MAX_REPORT_REVISION = 2147483647
# A state describes setup progress; operator confirmation is deliberately not an automated login proof.
APP_STATES = {"needs_installation", "needs_user_authentication", "operator_confirmed", "launch_failed"}
# Keep request/report keys exact so accidental extra credential fields are rejected.
REQUEST_FIELDS = {"kind", "request_id", "generation", "vm_uuid", "expected_mac", "apps"}
REPORT_FIELDS = {"kind", "request_id", "generation", "vm_uuid", "expected_mac", "guest_user", "revision", "apps"}


def exact_fields(document, expected):
    """Reject unknown/missing fields without printing their values or names."""
    if not isinstance(document, dict) or set(document) != expected:
        raise ValueError("The GUI setup document does not match its exact schema.")


def valid_uuid(value):
    """Accept canonical UUID text, not permissive conversions from other JSON types."""
    if not isinstance(value, str):
        return False
    try:
        return str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def valid_version(value):
    """Keep only a bounded plain version label from the installed bundle."""
    return isinstance(value, str) and (value == "" or bool(re.fullmatch(r"[0-9][A-Za-z0-9 ._+()\-]{0,79}", value)))


def validate_request(document):
    """Validate the host's generation binding and fixed application scope."""
    exact_fields(document, REQUEST_FIELDS)
    if document["kind"] != REQUEST_KIND:
        raise ValueError("Unrecognized GUI setup request version.")
    if not valid_uuid(document["request_id"]) or not valid_uuid(document["vm_uuid"]):
        raise ValueError("The GUI setup request has an invalid correlation identifier.")
    if not isinstance(document["generation"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", document["generation"]):
        raise ValueError("The GUI setup request has an invalid generation.")
    if not isinstance(document["expected_mac"], str) or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", document["expected_mac"]):
        raise ValueError("The GUI setup request has an invalid lowercase MAC address.")
    selected = document["apps"]
    if not isinstance(selected, list) or len(selected) != len(APPS) or any(not isinstance(item, str) for item in selected):
        raise ValueError("The GUI setup request must contain the fixed application list.")
    if set(selected) != set(APPS):
        raise ValueError("The GUI setup request must contain each supported application exactly once.")
    return document


def validate_report(document, request):
    """Accept only a nonsecret report for this exact request and VM generation."""
    validate_request(request)
    exact_fields(document, REPORT_FIELDS)
    if document["kind"] != REPORT_KIND:
        raise ValueError("Unrecognized GUI setup report version.")
    # bool is an int subclass in Python, but true/false must not count as revision numbers.
    revision = document["revision"]
    if type(revision) is not int or not 1 <= revision <= MAX_REPORT_REVISION:
        raise ValueError("The GUI setup report revision must be a bounded positive integer.")
    for field in ("request_id", "generation", "vm_uuid", "expected_mac"):
        if document[field] != request[field]:
            raise ValueError("The GUI setup report belongs to a different or superseded request.")
    user = document["guest_user"]
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9._-]{0,63}", user):
        raise ValueError("The GUI setup report has an invalid guest account identifier.")
    entries = document["apps"]
    exact_fields(entries, set(request["apps"]))
    for entry in entries.values():
        exact_fields(entry, {"state", "version", "confirmed_at"})
        state = entry["state"]
        if not isinstance(state, str) or state not in APP_STATES or not valid_version(entry["version"]):
            raise ValueError("The GUI setup report has an invalid application state or version.")
        confirmation = entry["confirmed_at"]
        if state == "operator_confirmed":
            # Confirmations need a known bundle version and a timezone-qualified time.
            if not entry["version"] or not isinstance(confirmation, str) or len(confirmation) > 40:
                raise ValueError("An operator-confirmed entry needs its application version and confirmation time.")
            try:
                moment = datetime.fromisoformat(confirmation.replace("Z", "+00:00"))
            except ValueError as error:
                raise ValueError("The GUI setup confirmation timestamp is invalid.") from error
            if moment.tzinfo is None:
                raise ValueError("The GUI setup confirmation timestamp needs a timezone.")
        elif confirmation is not None:
            raise ValueError("Only an operator-confirmed application may contain a confirmation timestamp.")
    return document


def unique_object(pairs):
    """Reject duplicate JSON keys rather than accepting an ambiguous final value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("The GUI setup document contains duplicate fields.")
        result[key] = value
    return result


def read_json(path):
    """Read one bounded regular JSON file without following its final symlink."""
    # A linked parent could redirect even an O_NOFOLLOW open to a different directory.
    path = Path(path)
    if any(ancestor.is_symlink() for ancestor in path.parents):
        raise ValueError("The GUI setup document must not use symbolic links.")
    # O_NONBLOCK prevents an unexpected FIFO from blocking before fstat can reject it.
    descriptor = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("The GUI setup document must be a regular file.")
        contents = stream.read(MAX_DOCUMENT_BYTES + 1)
    if len(contents) > MAX_DOCUMENT_BYTES:
        raise ValueError("The GUI setup document exceeds the supported size.")
    try:
        document = json.loads(contents.decode("utf-8"), object_pairs_hook=unique_object)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("The GUI setup document is not valid UTF-8 JSON.") from error
    if not isinstance(document, dict):
        raise ValueError("The GUI setup document must be a JSON object.")
    return document


def write_json(path, document):
    """Atomically publish a private JSON document without following output links."""
    # The caller establishes a private directory and validates the fixed schema first.
    path = Path(path)
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise ValueError("The GUI setup output must not use symbolic links.")
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
    finally:
        if temporary.exists():
            temporary.unlink()


def native_environment():
    """Do not forward vault tokens, API credentials or agent settings to GUI helpers."""
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "__CF_USER_TEXT_ENCODING"}
    return {key: value for key, value in os.environ.items() if key in allowed}


def native(argv):
    """Run a fixed native command with bounded execution and captured diagnostics."""
    return subprocess.run(argv, check=True, capture_output=True, text=True,
                          timeout=30, env=native_environment()).stdout.strip()


def guest_identity(request):
    """Bind GUI operations to the requested virtual Mac and its logged-in desktop user."""
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise ValueError("GUI setup requires an Apple Silicon macOS guest.")
    uid = os.geteuid()
    if uid < 501:
        raise ValueError("Run GUI setup as the guest's normal desktop account, after Setup Assistant, without sudo.")
    if not native(["/usr/sbin/sysctl", "-n", "hw.model"]).startswith("VirtualMac"):
        raise ValueError("GUI setup refuses the physical Mac or an unverified hypervisor.")
    if os.stat("/dev/console").st_uid != uid:
        raise ValueError("Run GUI setup in the guest's currently logged-in desktop account.")
    user = pwd.getpwuid(uid).pw_name
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9._-]{0,63}", user):
        raise ValueError("The guest account identifier is unsupported by this report schema.")
    addresses = set(value.lower() for value in re.findall(r"\bether\s+((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})\b", native(["/sbin/ifconfig", "-a"])))
    if request["expected_mac"] not in addresses:
        raise ValueError("This guest's network identity does not match the requested VM.")
    return user


def application_version(app):
    """Inspect the allowlisted application bundle before it can be launched."""
    path = Path(app["path"])
    if path.is_symlink():
        raise ValueError("An application bundle is a symbolic link.")
    if not path.exists():
        return None
    if not path.is_dir():
        raise ValueError("An application bundle is not a directory.")
    info_path = path / "Contents/Info.plist"
    if info_path.is_symlink() or info_path.parent.is_symlink():
        raise ValueError("An application identity file is a symbolic link.")
    with info_path.open("rb") as stream:
        info = plistlib.load(stream)
    if not isinstance(info, dict) or info.get("CFBundleIdentifier") != app["bundle_id"]:
        raise ValueError("An installed application has an unexpected bundle identity.")
    version = info.get("CFBundleShortVersionString", "")
    if not version or not valid_version(version):
        raise ValueError("An installed application has no supported version label.")
    return version


def report_directory(path):
    """Create only the explicit report directory, with no redirected ancestors."""
    for ancestor in (path.parent, *path.parent.parents):
        if ancestor.is_symlink():
            raise ValueError("The GUI report directory must not contain symbolic links.")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = path.parent.stat()
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Use a private mode-0700 report directory owned by the guest user.")


def run_stage(args):
    """Open installed apps and record progress without attempting real authentication."""
    if not args.inside_guest:
        raise ValueError("--apply also requires --inside-guest.")
    request = validate_request(read_json(args.request))
    user = guest_identity(request)
    report_directory(args.report)
    # A private neighboring lock preserves state when multiple terminals invoke this stage.
    lock_path = args.report.with_name(args.report.name + ".lock")
    descriptor = os.open(str(lock_path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = None
        if args.report.exists() or args.report.is_symlink():
            previous = validate_report(read_json(args.report), request)
            if previous["guest_user"] != user:
                raise ValueError("The GUI setup report belongs to a different guest desktop account.")
        # Increase under the same file lock on every saved report, including pending reruns.
        revision = previous["revision"] + 1 if previous else 1
        if revision > MAX_REPORT_REVISION:
            raise ValueError("The GUI setup report revision is exhausted; request a fresh GUI setup stage.")
        confirmations = set(args.confirm_app)
        rechecks = set(args.recheck_app)
        # Inspect every bundle first, so no invalid confirmation can partially launch other apps.
        installed = {}
        for key in request["apps"]:
            try:
                installed[key] = (application_version(APPS[key]), False)
            except (OSError, ValueError, plistlib.InvalidFileException):
                installed[key] = (None, True)
        for key in confirmations:
            prior = previous["apps"][key] if previous else None
            version, failed = installed[key]
            if (not prior or prior["state"] not in {"needs_user_authentication", "operator_confirmed"}
                    or failed or not version or prior["version"] != version):
                raise ValueError("Confirmation requires a prior successful launch of the same installed app version. Run the stage without confirmation, complete its checks, then confirm.")
        report = {"kind": REPORT_KIND, "request_id": request["request_id"],
                  "generation": request["generation"], "vm_uuid": request["vm_uuid"],
                  "expected_mac": request["expected_mac"], "guest_user": user,
                  "revision": revision, "apps": {}}
        for key in request["apps"]:
            prior = previous["apps"][key] if previous else None
            version, failed = installed[key]
            entry = {"state": "needs_installation", "version": version or "", "confirmed_at": None}
            if failed:
                entry["state"] = "launch_failed"
            elif version:
                if key in confirmations:
                    # This is the operator's assertion after the documented check, not app-state inspection.
                    entry["state"] = "operator_confirmed"
                    entry["confirmed_at"] = prior["confirmed_at"] or datetime.now(timezone.utc).isoformat()
                elif (prior and prior["state"] == "operator_confirmed" and prior["version"] == version and key not in rechecks):
                    # Preserve an existing confirmation only while its app version and request remain unchanged.
                    entry = dict(prior)
                else:
                    try:
                        native(["/usr/bin/open", APPS[key]["path"]])
                        entry["state"] = "needs_user_authentication"
                    except (OSError, subprocess.SubprocessError):
                        # Capture no arbitrary native diagnostics in the portable report.
                        entry["state"] = "launch_failed"
            report["apps"][key] = entry
        validate_report(report, request)
        write_json(args.report, report)
    # A completed process may still need human action; exit 2 preserves that distinction.
    complete = all(item["state"] == "operator_confirmed" for item in report["apps"].values())
    print(json.dumps({"stage": "gui_setup_operator_confirmed" if complete else "gui_setup_needs_attention",
                      "generation": request["generation"], "report": str(args.report),
                      "apps": {key: item["state"] for key, item in report["apps"].items()}}, indent=2))
    return 0 if complete else 2


def absolute_path(value):
    """Validate paths lexically; preview performs no file inspection or expansion."""
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise argparse.ArgumentTypeError("Use an absolute path without '..'.")
    return path


def main(argv=None):
    """Preview first; applying only launches apps and saves nonsecret setup progress."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=absolute_path, help="Generation-bound request copied from the host")
    parser.add_argument("--report", required=True, type=absolute_path, help="Private guest report path; transfer this report back to the host")
    parser.add_argument("--inside-guest", action="store_true", help="Confirm this command is in the intended VM's desktop session")
    parser.add_argument("--apply", action="store_true", help="Inspect/open installed apps and record progress; never enter credentials")
    parser.add_argument("--confirm-app", action="append", default=[], choices=tuple(APPS), help="Explicitly confirm a previously launched app passed its documented sign-in check")
    parser.add_argument("--recheck-app", action="append", default=[], choices=tuple(APPS), help="Discard one app's prior confirmation and reopen it for checking")
    args = parser.parse_args(argv)
    if args.request == args.report:
        parser.error("The request and report must be different files.")
    if set(args.confirm_app) & set(args.recheck_app):
        parser.error("An app cannot be confirmed and rechecked in the same invocation.")
    if not args.apply:
        # Do not even read the request in preview: it works before a VM or transfer exists.
        print(json.dumps({"apply": False, "request": str(args.request), "report": str(args.report),
                          "apps": {key: {"path": value["path"], "operator_check": value["check"]} for key, value in APPS.items()},
                          "next": "In the requested guest desktop, add --inside-guest --apply. Credentials and permission grants remain outside this stage."}, indent=2))
        return 0
    try:
        return run_stage(args)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        # Generated errors are bounded explanations; native command output is never forwarded.
        detail = "A native preflight command failed; check the guest desktop and network identity." if isinstance(error, subprocess.SubprocessError) else str(error)
        print("GUI setup: " + detail, file=sys.stderr)
        return 1


# Imports by the host controller/tests never query this computer or open an application.
if __name__ == "__main__":
    sys.exit(main())
