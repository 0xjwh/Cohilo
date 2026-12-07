"""Standalone entry point for the Information Hub chat workflow."""

import sys


try:
    from ..domain.cli import main
except ModuleNotFoundError as exc:
    if exc.name not in ("jsonschema", "referencing"):
        raise
    sys.exit("Use the workspace .venv/bin/python, or install the Hub requirements first.")


if __name__ == "__main__":
    sys.exit(main())
