#!/bin/bash
# Run in the Ubuntu VM from the transferred release after exporting Caddy's public CA.
# Stop on failed commands, unset variables or a failed command anywhere in a pipeline.
set -euo pipefail
# New temporary files default to owner-only permissions.
umask 077
# Require the ordinary deployment account; individual privileged operations below explicitly use sudo.
[[ $(id -u) -ne 0 ]] || { echo 'Run as the deployment user with sudo access.' >&2; exit 1; }
# Refuse installation unless the exported TLS CA, credentials and worker source are present in this release.
[[ -s workspace-root.crt && -f deploy.env && -f app/backend/agent_runner.py ]] || {
    # Explain which release inputs are missing and exit unsuccessfully.
    echo 'Run from the release folder with deploy.env and workspace-root.crt.' >&2; exit 1;
}
# Create a private temporary file for the minimal worker environment, not the database/browser credentials.
settings=$(mktemp)
# Delete the temporary settings file on exit, including failure paths.
trap 'rm -f "$settings"' EXIT
# Run an embedded Python validator; its first argument is the temporary output path.
# The quoted heredoc passes Python source literally rather than performing shell substitutions.
python3 - "$settings" <<'PY'
# Read and write configuration using filesystem path objects.
from pathlib import Path
# Use regular expressions to reject malformed credentials or endpoint names.
import re
# Read the output argument and terminate with useful validation messages.
import sys
# Read simple KEY=VALUE entries from deploy.env; split only at the first equals sign.
# Ignore empty lines, comments and lines with no equals sign; this is not a general shell dotenv interpreter.
config = dict(line.split("=", 1) for line in Path("deploy.env").read_text().splitlines()
              if line and not line.startswith("#") and "=" in line)
# Extract only the dedicated API-worker token; do not copy database or browser passwords.
token = config.get("WORKSPACE_RUNNER_TOKEN", "")
# Extract the hostname or IPv4 address used by the private HTTPS deployment.
host = config.get("WORKSPACE_TLS_HOST", "")
# Require a 32–256 character token drawn from the deliberately restricted URL-safe character set.
if not re.fullmatch(r"[A-Za-z0-9._~-]{32,256}", token):
    # Abort before installing the worker when its credential is absent or malformed.
    sys.exit("A dedicated runner token must be set in deploy.env.")
# Restrict the host to letters, digits, dots and hyphens; this intentionally does not accept IPv6 literals.
if not re.fullmatch(r"[A-Za-z0-9.-]+", host):
    # Tell the operator which endpoint setting needs correction.
    sys.exit("Set WORKSPACE_TLS_HOST to the deployment hostname or IPv4 address.")
# Write exactly the token and HTTPS endpoint to the private temporary environment file.
Path(sys.argv[1]).write_text(f"WORKSPACE_RUNNER_TOKEN={token}\nWORKSPACE_AGENT_URL=https://{host}:8443\n")
PY
# Refresh Ubuntu package metadata before selecting packages.
sudo apt-get update
# Install sandboxing, TLS trust, Git, Node/npm and Python/schema-validation tools without optional recommendations.
sudo apt-get install -y --no-install-recommends bubblewrap ca-certificates git nodejs npm python3 python3-jsonschema python3-referencing
# Smoke-check that the system Python supports the validator API used by worker jobs.
/usr/bin/python3 -c 'from jsonschema import Draft202012Validator; from referencing import Registry; Draft202012Validator({}, registry=Registry()).validate({})'
# Create the shared read/execute directory for the separately pinned Codex installation.
sudo install -d -m 0755 /usr/local/lib/research-agent-tools
# Install this exact Codex CLI version under /usr/local/lib; 022 makes the tool readable by the worker account.
# The surrounding subshell limits the relaxed file-creation mask to this installation command.
(umask 022; sudo npm install --prefix /usr/local/lib/research-agent-tools --no-audit --no-fund @openai/codex@0.172.0)
# Create the service account only if it does not already exist, retaining any previous sign-in and spool.
if ! id research-worker >/dev/null 2>&1; then
    # Give the system account a dedicated group/home and a nologin shell; it is not an interactive desktop account.
    sudo useradd --system --user-group --create-home --home-dir /var/lib/research-worker \
        --shell /usr/sbin/nologin research-worker
fi
# Create private worker home, Codex authentication and job-spool directories owned by the worker account.
sudo install -d -m 0700 -o research-worker -g research-worker /var/lib/research-worker \
    /var/lib/research-worker/.codex /var/lib/research-worker/spool
# Create root-owned installation/configuration directories readable by the worker; source code is not worker-writable.
sudo install -d -m 0755 /opt/research-worker /opt/research-worker/app /opt/research-worker/research_workspace /opt/research-worker/app/backend /etc/research-worker
# Install the root import-routing module into the worker's independent source tree.
sudo install -m 0644 research_workspace/__init__.py /opt/research-worker/research_workspace/
# The worker and process supervisor have no database credentials. Direct API stage
# tools use the JSON-schema packages installed above; the API key is provisioned separately.
# Copy only the worker, archive helper and path helper modules, not the full web application.
for name in agent_runner agent_archives agent_api agent_api_tools agent_api_fetch paths; do
    # Install each module read-only to ordinary users; root remains its owner.
    sudo install -m 0644 "app/backend/$name.py" /opt/research-worker/app/backend/
done
# Install the public CA certificate used to verify the private HTTPS API.
sudo install -m 0644 workspace-root.crt /etc/research-worker/ca.crt
# Install the minimal secret environment as a root-only file that systemd reads when starting the service.
sudo install -m 0600 "$settings" /etc/research-worker/environment
# Install the service definition without starting or enabling it yet.
sudo install -m 0644 deploy/research-worker.service /etc/systemd/system/research-worker.service
# Tell systemd to reload unit definitions after installing the new unit file.
sudo systemctl daemon-reload
# Report the remaining sandbox verification and interactive Codex login steps from the VM runbook.
echo 'Worker installed. Run the sandbox and sign-in steps in the runbook, then start its service.'
