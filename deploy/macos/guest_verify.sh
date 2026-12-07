#!/bin/bash
# Check the native macOS development stack against NEW temporary data only.
# This does not use the desktop launcher, import host records or contact a provider/model.
# Default mode describes the check; --run --inside-guest deliberately executes it in a VM.

# Abort on command failures/unset variables and protect newly created local files.
set -euo pipefail
umask 077

# Track explicit options without assuming the current working directory is the source tree.
workspace=""
run=false
inside_guest=false
release=false

# Present a short, copyable invocation and the distinction between smoke/release checks.
usage() {
    cat <<'HELP'
Usage: bash deploy/macos/guest_verify.sh --workspace /absolute/guest/source [options]
  --run           Execute checks; without it, print a read-only preview.
  --inside-guest  Confirm this is the intended Apple Virtualization macOS VM.
  --release       Also run deploy/verify.py against the temporary PostgreSQL cluster.
  --help          Show this explanation.

The smoke check starts disposable native PostgreSQL, creates fresh schema/storage,
and requests readiness, the five pages and application status through TestClient.
It proves native dependencies and API/assets, not remote desktop or network access.
The full release gate needs the guest-installed private pnpm and native Chrome;
--apps in guest_setup installs Chrome. No browser download happens during checks.
HELP
}

# Emit failures consistently, retaining the nonzero status for automation and the operator.
fail() { printf 'Guest verification: %s\n' "$*" >&2; exit 1; }

# With no arguments, explain the operation before requiring a workspace path.
if [[ $# -eq 0 ]]; then usage; exit 0; fi

# Consume only known options so a typo cannot target an unintended environment.
while [[ $# -gt 0 ]]; do
    case "$1" in
        --workspace)
            [[ $# -ge 2 ]] || fail '--workspace requires an absolute path.'
            workspace="$2"
            shift 2
            ;;
        --run) run=true; shift ;;
        --inside-guest) inside_guest=true; shift ;;
        --release) release=true; shift ;;
        --help|-h) usage; exit 0 ;;
        *) fail "Unknown option: $1" ;;
    esac
done

# Require the explicit source checkout, resolving aliases before applying safety checks.
[[ "$workspace" == /* && -d "$workspace" ]] || fail 'Choose an existing absolute --workspace directory.'
workspace=$(cd "$workspace" && pwd -P)
[[ "$workspace" != / && "$workspace" != /Volumes && "$workspace" != /Volumes/* ]] || fail 'Use a guest-local checkout, not a shared /Volumes directory.'
# State precisely what the preview would execute; it does not invoke Python or PostgreSQL.
printf 'Guest source: %s\n' "$workspace"
printf '%s\n' 'Plan: check native app readiness and five pages with fresh temporary PostgreSQL/storage.'
if $release; then printf '%s\n' 'Plan: also run the full existing release gate using that temporary cluster.'; fi
if ! $run; then
    printf '%s\n' 'Preview only. In the intended VM, add --run --inside-guest to execute.'
    exit 0
fi

# Both an explicit operator flag and an actual virtual Mac are required before starting services.
$inside_guest || fail '--run also requires --inside-guest.'
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || fail 'This check requires an ARM64 macOS guest.'
guest_model=$(sysctl -n hw.model 2>/dev/null || true)
[[ "$guest_model" == VirtualMac* ]] || fail 'No VirtualMac hardware identity found; refusing host execution.'
[[ "$EUID" -ne 0 ]] || fail 'Run as the guest desktop user, without sudo.'
# Use only the guest-created Python environment and never follow a top-level venv symlink.
[[ ! -L "$workspace/.venv" && -x "$workspace/.venv/bin/python" ]] || fail 'Run guest_setup.sh in this source checkout first.'
# Use known tool directories directly rather than sourcing a mutable shell helper as executable code.
export PATH="$workspace/.venv/bin:$workspace/.macos-guest-setup/npm/bin:/opt/homebrew/opt/node@24/bin:/opt/homebrew/bin:$PATH"
# Give the embedded Python only nonsecret path/mode arguments; the quoted heredoc prevents shell expansion.
cd "$workspace"
# -E ignores inherited PYTHONPATH/PYTHONHOME before Python starts, keeping imports in this checkout/venv.
"$workspace/.venv/bin/python" -E - "$workspace" "$release" <<'PY'
# Standard modules handle temporary paths, child checks and predictable cleanup.
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# Keep only basic process settings; never forward database/provider credentials or private test-source overrides.
def verification_environment(source):
    # HOME keeps its original value; we do not redirect the user's home or change their account state.
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TMP", "TEMP", "LANG",
               "LC_ALL", "LC_CTYPE", "TZ", "TERM", "__CF_USER_TEXT_ENCODING"}
    return {key: value for key, value in source.items() if key in allowed}


# Resolve the exact optional release tools before PostgreSQL starts, without running either executable.
def release_tools(workspace, chrome):
    # guest_setup installs this pinned pnpm; an inherited PNPM setting cannot substitute another command.
    pnpm = workspace / ".macos-guest-setup/npm/bin/pnpm"
    if not pnpm.is_file() or not os.access(pnpm, os.X_OK):
        raise RuntimeError("Full release checks need private pnpm; run guest_setup.sh in this checkout first.")
    # playwright-core does not install a browser itself; require the native Chrome described in the guide.
    if not chrome.is_file() or not os.access(chrome, os.X_OK):
        raise RuntimeError("Full release checks need /Applications/Google Chrome.app; install Chrome with guest_setup.sh --apps or omit --release.")
    return {"PNPM": str(pnpm), "CHROMIUM_PATH": str(chrome)}


# Apply the allowlist before importing application code or creating any child process.
clean_environment = verification_environment(os.environ)
os.environ.clear()
os.environ.update(clean_environment)

# Read only the explicit guest source and whether the larger release suite was requested.
workspace = Path(sys.argv[1]).resolve()
release = sys.argv[2] == "true"
# Preflight the optional full suite now; missing tools should not start a temporary database.
tools = release_tools(workspace, Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")) if release else {}
# Verify the intended interpreter before importing macOS-specific pgserver dependencies.
if sys.version_info[:2] != (3, 12):
    raise SystemExit("Verification requires the prepared Python 3.12 virtualenv.")
# Import the application's native database helper and HTTP test boundary, not its desktop launcher.
from pgserver import get_server
from fastapi.testclient import TestClient
from research_workspace.application import create_app
from research_workspace.settings import Settings

# A short random /private/tmp path avoids the Unix socket filename limit and contains no source data.
scratch = Path(tempfile.mkdtemp(prefix="rwcheck-", dir="/private/tmp"))
# Track the server handle so cleanup still happens if migrations or HTTP assertions fail.
server = None
try:
    # PostgreSQL owns a fresh mode-0700 data directory; it binds a local Unix socket, not a LAN port.
    pgdata = scratch / "pg"
    pgdata.mkdir(mode=0o700)
    # Use pgserver's public factory; this random directory cannot name a previously existing server.
    server = get_server(pgdata, cleanup_mode="stop")
    # Name the fresh cluster's postgres database explicitly; no supplied live DSN is consulted.
    dsn = server.get_uri(database="postgres")
    # Point both evidence roots into this run's temporary directory and disable external refresh jobs.
    settings = Settings(dsn=dsn, origin="http://127.0.0.1:8799", file_root=scratch / "files",
                        valuation_root=scratch / "valuation", frontend=workspace / "app/frontend/dist",
                        scheduler=False, local_development=True)
    # The factory migrates only the fresh cluster and creates empty temporary stores.
    app = create_app(settings)
    # TestClient exercises HTTP routes in-process; it does not publish a server to another machine.
    with TestClient(app, base_url=settings.origin) as client:
        for route in ("/health/ready", "/dashboard/", "/hub/", "/valuation/", "/portfolio/", "/trading/", "/assets/workspace.js", "/api/status"):
            response = client.get(route)
            if response.status_code != 200:
                raise RuntimeError(f"Native smoke check failed: {route} returned {response.status_code}")
            print(f"PASS {route}: HTTP 200")
    # Optional full checks inherit only the freshly created test cluster connection.
    if release:
        # Explicit tool paths override no user settings and are inherited by the verifier's frontend children.
        env = {**os.environ, **tools, "WORKSPACE_TEST_DSN": dsn}
        subprocess.run([sys.executable, str(workspace / "deploy/verify.py")], cwd=workspace, env=env, check=True)
finally:
    # Stop the exact server this check created before deleting its temporary data tree.
    if server is not None:
        # Keep the process identity before cleanup releases the pgserver handle.
        process = server.get_postmaster_info().process
        server.cleanup()
        # Wait for a possible asynchronous kill to finish; a timeout preserves the data and fails visibly.
        if process.is_running():
            try:
                process.wait(timeout=5)
            except Exception as exc:
                raise RuntimeError(f"PostgreSQL did not stop; temporary data retained at {scratch}") from exc
        # Remove only our mkdtemp-created tree after confirmed shutdown, never an operator-supplied path.
        shutil.rmtree(scratch)
    else:
        # A constructor failure may leave a process without a returned handle; do not unlink possibly live data.
        print(f"PostgreSQL startup did not finish. Inspect and stop its process before deleting {scratch}.", file=sys.stderr)

# This success describes native smoke/release checks, not graphical automation or second-machine access.
print("Guest checks passed; temporary PostgreSQL and data removed. Complete the separate GUI/remote-access checks.")
PY
