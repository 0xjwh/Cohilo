#!/bin/zsh
cd -- "${0:A:h}/../../../.." || exit 1
if [[ ! -x .venv/bin/python ]]; then
  print "Set up the workspace Python environment using README.md."
  exit 1
fi
exec .venv/bin/python -m research_workspace.features.hub.tools.hub serve --open
