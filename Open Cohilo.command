#!/bin/sh
# macOS double-click entry point for the native web app; this does not open a VM desktop.
# Work from this launcher's directory so relative source/environment paths are correct.
cd "$(dirname "$0")" || exit 1
# Require an executable project Python and an already-built frontend before starting.
if [ -x .venv/bin/python ] && [ -f app/frontend/dist/index.html ]; then
    # Replace this shell with the launcher, request a browser window and forward extra arguments.
    exec .venv/bin/python -m research_workspace --open "$@"
fi
# Explain missing setup rather than downloading dependencies or altering data automatically.
echo "Complete the Desktop setup in the repository's README.md, then reopen the workspace."
# A nonzero exit marks missing prerequisites as failure for callers and the terminal window.
exit 1
