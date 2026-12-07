"""Expose app/backend under the stable Python package name used by the CLI and ASGI server."""

# Resolve the source package location using the file itself, independent of the current shell directory.
from pathlib import Path

# Tell Python to load research_workspace submodules from app/backend, preserving stable CLI and ASGI import paths.
__path__ = [str(Path(__file__).resolve().parents[1] / "app" / "backend")]
