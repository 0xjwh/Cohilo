"""Run a domain's existing chat commands against the deployed stores."""

import argparse
from functools import partial
import sys


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__, usage="%(prog)s {dashboard,hub,valuation} [domain options]")
    parser.add_argument("domain", choices=["dashboard", "hub", "valuation"])
    domain = parser.parse_args(arguments[:1]).domain
    from .desktop import database_environment
    from .settings import Settings

    with database_environment():
        return run_domain(domain, arguments[1:], Settings.from_env())


def run_domain(domain, arguments, settings):
    if domain == "dashboard":
        from .features.dashboard.domain.cli import main as board_main
        from .features.dashboard.repository import DashboardStore

        return board_main(arguments, store=DashboardStore(settings.dsn))

    if domain == "hub":
        from .features.hub.domain.cli import main as hub_main
        from .features.hub.repository import PostgresLibrary

        return hub_main(arguments, library=PostgresLibrary(settings.dsn, settings.hub_root))

    from .features.valuation.domain.cli import main as valuation_main
    from .features.valuation.repository import PostgresWorkspace

    from .features.valuation.execution import StageExecution
    from .jobs.repository import JobRepository

    jobs = JobRepository(settings.dsn, lease_seconds=settings.job_lease_seconds,
                         run_timeout_seconds=settings.job_timeout_seconds,
                         queue_timeout_seconds=settings.job_queue_timeout_seconds)
    return valuation_main(arguments, root=settings.valuation_root,
                          workspace_factory=partial(PostgresWorkspace, settings.dsn),
                          workflow_factory=partial(StageExecution, jobs=jobs, enabled=bool(settings.runner_token)))


if __name__ == "__main__":
    sys.exit(main())
