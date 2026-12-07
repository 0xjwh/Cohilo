#!/bin/bash
# Prepare a transferred source checkout INSIDE a new Apple Virtualization macOS guest.
# Running this file without --apply prints the plan and changes nothing.
# The VM itself, Homebrew bootstrap, account sign-ins and remote desktop are separate steps.

# Stop at the first failed command, unset variable, or failed stage of a pipeline.
set -euo pipefail
# Files created by this setup should initially be readable only by this guest user.
umask 077

# Keep all installer state local to this invocation until the operator opts in.
workspace=""
apply=false
inside_guest=false
install_apps=false

# Explain both the preview command and the deliberate installation command.
usage() {
    cat <<'HELP'
Usage: bash deploy/macos/guest_setup.sh --workspace /absolute/guest/source [options]

Without --apply, print a plan without installing software or creating files.
  --apply         Install the toolchain and source dependencies in the macOS VM.
  --inside-guest  Explicitly confirm this terminal belongs to the intended VM.
  --apps          Also install Chrome, 1Password and Visual Studio Code.
  --help          Show this explanation.

The installer also checks macOS/ARM64 and Apple's VirtualMac hardware identity.
It refuses the physical Mac, root execution, source paths on /Volumes, symlinked
setup directories, and an existing .venv not previously marked by this installer.
Install Apple's Command Line Tools and Homebrew in the guest first; see the runbook.
HELP
}

# Print an actionable failure and leave before any subsequent installation step.
fail() {
    printf 'Guest setup: %s\n' "$*" >&2
    exit 1
}

# Opening the script without options is a help request, never an implicit installation.
if [[ $# -eq 0 ]]; then usage; exit 0; fi

# Consume named options explicitly so a misspelled flag cannot select a surprising path.
while [[ $# -gt 0 ]]; do
    case "$1" in
        --workspace)
            # This option needs a separate value; a missing value is an argument error.
            [[ $# -ge 2 ]] || fail '--workspace requires an absolute path.'
            workspace="$2"
            shift 2
            ;;
        --apply) apply=true; shift ;;
        --inside-guest) inside_guest=true; shift ;;
        --apps) install_apps=true; shift ;;
        --help|-h) usage; exit 0 ;;
        *) fail "Unknown option: $1" ;;
    esac
done

# Require a deliberate existing checkout; this script never downloads private source.
[[ "$workspace" == /* && -d "$workspace" ]] || fail 'Choose an existing absolute --workspace directory.'
# Resolve symlinks before evaluating the destination or creating project-local state.
workspace=$(cd "$workspace" && pwd -P)
# The root directory and shared-volume paths are not isolated guest source checkouts.
[[ "$workspace" != / && "$workspace" != /Volumes && "$workspace" != /Volumes/* ]] || fail 'Copy source into the guest home; do not install into a shared /Volumes path.'
# Verify the recognizable source layout before installing dependencies into it.
for required in research_workspace/__init__.py app/backend/requirements-dev.txt app/backend/requirements.lock app/frontend/package.json app/frontend/pnpm-lock.yaml; do
    [[ -f "$workspace/$required" ]] || fail "The source checkout is missing $required."
done

# Describe the exact mutations before the --apply gate; preview needs no guest privileges.
printf 'Guest source: %s\n' "$workspace"
printf '%s\n' \
    'Plan: require guest-installed Command Line Tools and Homebrew.' \
    'Plan: install Homebrew python@3.12, node@24 and git (current patch releases).' \
    'Plan: install pnpm 11.25.0 into the private setup directory for this checkout.' \
    'Plan: create/reuse only an installer-owned .venv and install constrained Python requirements.' \
    'Plan: install frontend dependencies with the frozen lockfile and build the client.' \
    'Plan: record tool versions and write an environment helper; no shell profile changes.'
# Desktop applications are optional because the user may prefer their graphical installers.
if $install_apps; then
    printf '%s\n' 'Plan: install native Chrome, 1Password and Visual Studio Code; do not sign in.'
fi
# A preview returns here: no marker, virtualenv, package operation or download has happened.
if ! $apply; then
    printf '%s\n' 'Preview only. In the intended VM, add --apply --inside-guest to run this plan.'
    exit 0
fi

# An explicit confirmation prevents an accidentally pasted preview becoming an installation.
$inside_guest || fail '--apply also requires --inside-guest.'
# Restrict the prepared environment to the Apple Silicon macOS guest described by the guide.
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || fail 'This installer requires an ARM64 macOS guest.'
# Apple Virtualization macOS guests identify as VirtualMac; a physical Mac does not.
guest_model=$(sysctl -n hw.model 2>/dev/null || true)
[[ "$guest_model" == VirtualMac* ]] || fail 'No VirtualMac hardware identity found; refusing installation on the host or an unverified hypervisor.'
# User-owned virtualenvs and package configuration must not be created as root.
[[ "$EUID" -ne 0 ]] || fail 'Run as the guest desktop user, without sudo.'

# Own one hidden directory; package_source.py excludes hidden runtime directories from transfer.
state="$workspace/.macos-guest-setup"
# Never follow an existing state/virtualenv symlink to some other filesystem location.
[[ ! -L "$state" && ! -L "$workspace/.venv" ]] || fail 'Setup state and .venv must not be symbolic links.'
# An existing directory may only be resumed if its marker identifies this exact checkout.
if [[ -e "$state" ]]; then
    [[ -d "$state" && -f "$state/workspace" && ! -L "$state/workspace" ]] || fail 'Existing setup state is not recognized; inspect it before retrying.'
    [[ "$(cat "$state/workspace")" == "$workspace" ]] || fail 'The setup marker belongs to a different checkout.'
fi
# Avoid silently modifying a copied host virtualenv or a manually prepared environment.
if [[ -e "$workspace/.venv" ]]; then
    [[ -d "$workspace/.venv" && -f "$state/managed-venv" && ! -L "$state/managed-venv" ]] || fail 'An existing .venv is not owned by this setup; use a fresh source-only checkout.'
    [[ "$(cat "$state/managed-venv")" == "$workspace" ]] || fail 'The .venv ownership marker does not match this checkout.'
fi
# Reject output symlinks even when their targets do not exist; later writes must stay in this checkout.
for output in managed-venv npm env.sh versions.txt complete; do
    [[ ! -L "$state/$output" ]] || fail "The setup output $output must not be a symbolic link."
done
# A transferred dependency symlink can lead npm outside the source tree, so use fresh local dependencies.
[[ ! -L "$workspace/app/frontend/node_modules" ]] || fail 'Frontend node_modules must not be a symbolic link.'
# Check installer prerequisites before writing our own marker or invoking any package operation.
xcode-select -p >/dev/null 2>&1 || fail 'Install Command Line Tools in the guest using xcode-select --install, then retry.'
brew=$(command -v brew || true)
[[ -n "$brew" ]] || fail 'Install Homebrew in the guest using its official instructions, then retry.'
# Apple Silicon Homebrew belongs at /opt/homebrew; refuse a Rosetta/Intel toolchain.
[[ "$("$brew" --prefix)" == /opt/homebrew ]] || fail 'Use the native ARM64 Homebrew installation at /opt/homebrew.'

# Create a new marker only for a previously absent state directory, preserving existing state.
if [[ ! -d "$state" ]]; then
    mkdir -m 700 "$state"
    printf '%s\n' "$workspace" > "$state/workspace"
fi
# Homebrew tracks patch releases; application dependency versions remain in repository lockfiles.
"$brew" install python@3.12 node@24 git
# Ask Homebrew where these particular versioned formulae were installed.
python_prefix=$("$brew" --prefix python@3.12)
node_prefix=$("$brew" --prefix node@24)
# Prefer the selected Node and private pnpm, without modifying ~/.zshrc or other projects.
export PATH="$state/npm/bin:$node_prefix/bin:/opt/homebrew/bin:$PATH"
# Refuse an unexpected major version rather than building with the wrong runtime.
"$python_prefix/bin/python3.12" -c 'import sys; assert sys.version_info[:2] == (3, 12), sys.version'
[[ "$(node -p 'process.versions.node.split(".")[0]')" == 24 ]] || fail 'The selected Node runtime is not version 24.'
# Install pnpm with a project-local prefix; this does not require a global npm installation.
npm install --global --prefix "$state/npm" --no-audit --no-fund pnpm@11.25.0
# Check the pinned package-manager version before it reads the frontend dependency lock.
[[ "$(pnpm --version)" == 11.25.0 ]] || fail 'The selected pnpm executable does not match 11.25.0.'

# Mark ownership before creation so an interrupted venv creation can be resumed deliberately.
if [[ ! -e "$workspace/.venv" ]]; then
    printf '%s\n' "$workspace" > "$state/managed-venv"
fi
# venv can complete a partially created owned environment without removing user files.
"$python_prefix/bin/python3.12" -m venv "$workspace/.venv"
# Install runtime and development packages under the repository's tested Python constraints.
"$workspace/.venv/bin/python" -m pip install \
    -c "$workspace/app/backend/requirements.lock" \
    -r "$workspace/app/backend/requirements-dev.txt"
# A subshell changes directory only for frontend work, then restores our previous location.
(
    cd "$workspace/app/frontend"
    # Frozen mode refuses an out-of-date lockfile instead of changing dependency selection.
    pnpm install --frozen-lockfile
    # Build performs TypeScript validation and esbuild packaging used by the application image.
    pnpm run build
)

# Native desktop packages are installed only when explicitly included in the plan.
if $install_apps; then
    "$brew" install --cask google-chrome 1password visual-studio-code
fi
# Write a small shell helper with shell-escaped paths; it contains no account credentials.
{
    printf '%s\n' '# Source this file in a guest terminal to select the tools for this checkout.'
    printf 'export PATH=%q:%q:%q:"$PATH"\n' "$workspace/.venv/bin" "$state/npm/bin" "$node_prefix/bin"
} > "$state/env.sh"
# Record actual versions so a later reproduction can distinguish runtime patch drift.
{
    printf 'Recorded UTC: '; date -u '+%Y-%m-%dT%H:%M:%SZ'
    printf 'Guest model: %s\n' "$guest_model"
    sw_vers
    "$workspace/.venv/bin/python" --version
    node --version
    pnpm --version
    git --version
    printf '%s\n' 'Application dependency source: app/backend/requirements.lock and app/frontend/pnpm-lock.yaml'
} > "$state/versions.txt"
# Only successful completion creates this stamp; partial installations retain inspectable state.
date -u '+%Y-%m-%dT%H:%M:%SZ' > "$state/complete"
# Explain next steps without opening apps, importing data or starting a live application.
printf 'Setup complete. In this guest terminal run: source %q\n' "$state/env.sh"
printf '%s\n' 'Next: run guest_verify.sh, then open the installed apps and complete your own sign-ins.'
# The current ChatGPT/Codex desktop release is a deliberate manual checkpoint, not an assumed Homebrew package.
printf '%s\n' 'Install the current ChatGPT/Codex desktop app from the official app guide linked in the runbook.'
