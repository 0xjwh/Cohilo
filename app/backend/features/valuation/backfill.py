"""Cut over validated historical valuation reviews on the configured PostgreSQL and artifact volume."""

import json

from research_workspace.settings import Settings

from .repository import PostgresWorkspace


def main():
    settings = Settings.from_env()
    workspace = PostgresWorkspace(settings.dsn, settings.valuation_root)
    print(json.dumps(workspace.index_records()))


if __name__ == "__main__":
    main()
