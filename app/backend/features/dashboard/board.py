#!/usr/bin/env python3
"""Standalone Dashboard command-line launcher."""
import json
import sqlite3
import sys

from .domain.cli import main


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(2)
