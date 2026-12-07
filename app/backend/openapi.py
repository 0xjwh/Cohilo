"""Export or check the deployed API contract without a database or built frontend."""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .application import api_application
from .features.dashboard.repository import DashboardStore
from .features.hub.repository import PostgresLibrary
from .features.valuation.repository import PostgresWorkspace
from .settings import ROOT, Settings


def serialized_contract():
    # Route definitions only bind the repositories. No business operation is invoked.
    with TemporaryDirectory(prefix="workspace-contract-") as directory:
        root = Path(directory)
        settings = Settings("dbname=workspace_schema_only", "http://localhost", root, root, root,
                            scheduler=False)
        app = api_application(settings, DashboardStore(settings.dsn), PostgresLibrary(settings.dsn, root),
                              PostgresWorkspace(settings.dsn, root))
        return json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail when the checked-in schema differs")
    parser.add_argument("--output", type=Path, default=ROOT / "design/openapi.json")
    args = parser.parse_args(argv)
    expected = serialized_contract()
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != expected:
            parser.exit(1, "Schema differs. Run python -m research_workspace.openapi to regenerate it.\n")
    else:
        args.output.write_text(expected, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
