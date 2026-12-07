"""Release checks. Requires a scratch PostgreSQL server, frontend deps and Chromium."""

# Read configuration from the environment and copy it for child test processes.
import os
# Locate the repository independently of the directory from which this script is run.
from pathlib import Path
# Discover executables such as pnpm and node on the current PATH.
import shutil
# Run the frontend, contract, and Python checks as separate processes.
import subprocess
# Reuse this script's Python interpreter, including its installed virtualenv packages.
import sys
# Give each test run a unique database name to avoid collisions with other runs.
import uuid

# PostgreSQL driver used to create and remove the disposable test database.
import psycopg
# Compose SQL identifiers safely; a database name is not a SQL string value.
from psycopg import sql
# Replace only the database portion of an existing libpq connection string.
from psycopg.conninfo import make_conninfo


# __file__ is deploy/verify.py; parents[1] is the Chat repository root two levels up.
ROOT = Path(__file__).resolve().parents[1]


# Centralize subprocess behavior. The * makes directory and env keyword-only options.
def run(args, *, directory=ROOT, env=None):
    # Execute the argument list without a shell. check=True aborts on a failed check;
    # env=None inherits this process's environment, and output remains visible.
    subprocess.run(args, cwd=directory, env=env, check=True)


# This verifier runs checks and creates/drops a scratch database, not a live deployment.
def main():
    # The caller must explicitly name a disposable PostgreSQL server with CREATE DATABASE.
    admin = os.environ.get("WORKSPACE_TEST_DSN")
    # Refuse to guess a database server or silently skip the persistence checks.
    if not admin:
        # End before running checks when the required test database setting is absent.
        raise SystemExit("Set WORKSPACE_TEST_DSN to a disposable PostgreSQL server with permission to create databases.")
    # Allow an explicit PNPM executable, otherwise find pnpm using the inherited PATH.
    pnpm = os.getenv("PNPM") or shutil.which("pnpm")
    # Both tools are needed: pnpm launches package scripts, while Node runs JavaScript.
    if not pnpm or not shutil.which("node"):
        # This message describes the expected toolchain; this script does not install it.
        raise SystemExit("Install Node 24 and pnpm 11.25.0 for the frontend checks.")
    # In order: check formatting, generated API types, bundle/type checking, client
    # tests, and real-browser behavior. A failure prevents the later release checks.
    for args in (["run", "format:check"], ["run", "api:check"], ["run", "build"], ["test"], ["run", "test:browser"]):
        # Expand each task's arguments and run where the frontend package.json lives.
        run([pnpm, *args], directory=ROOT / "app/frontend")
    # Compare the backend's generated OpenAPI contract with its saved reference.
    run([sys.executable, "-m", "research_workspace.openapi", "--check"])
    # Validate the financial workflow's schemas and supplied contract fixtures.
    run([sys.executable, "-m", "research_workspace.features.valuation.tools.validate_contracts"])
    # The random suffix prevents this verifier from targeting an existing named database.
    scratch = "release_test_" + uuid.uuid4().hex
    # unittest discovery runs each directory explicitly; the tools subdirectory is
    # included separately so its valuation-specific provider tests are also executed.
    suites = (
        "app/backend/tests",                       # Shared application and deployment checks.
        "app/backend/features/dashboard/tests",    # Watch, refresh, and dashboard persistence.
        "app/backend/features/hub/tests",          # Capture, curation, and saved research.
        "app/backend/features/valuation/tests",    # Valuation workflows and stored state.
        "app/backend/features/valuation/tests/tools",  # Data-provider and tooling checks.
        "app/backend/features/portfolio/tests",    # Holdings, planning, and portfolio storage.
        "app/backend/features/trading/tests",      # Trades, coaching, and evidence storage.
    )
    # CREATE/DROP DATABASE must run outside a transaction, hence autocommit=True.
    # The context manager closes the admin connection when this block exits.
    with psycopg.connect(admin, autocommit=True) as db:
        # Quote the random database name as an SQL identifier, not interpolated raw SQL.
        name = sql.Identifier(scratch)
        # Create a new database on the explicitly supplied disposable test server.
        db.execute(sql.SQL("CREATE DATABASE {}").format(name))
        # Once creation succeeds, always attempt cleanup even if a test command fails.
        try:
            # Preserve other environment variables but point tests at this run's
            # scratch database, retaining host, port, and credentials from admin.
            env = {**os.environ, "WORKSPACE_TEST_DSN": make_conninfo(admin, dbname=scratch)}
            # Execute suites sequentially so a failing suite stops the verification.
            for tests in suites:
                # Use this interpreter's unittest discovery from the repository root.
                run([sys.executable, "-m", "unittest", "discover", "-s", tests],
                    # Only these child processes receive the scratch database setting.
                    env=env)
        # Cleanup happens on success or exception; it is not a rollback of live data.
        finally:
            # Drop exactly this run's generated database. PostgreSQL can reject this
            # if a leaked test connection remains; that cleanup error stays visible.
            db.execute(sql.SQL("DROP DATABASE {}").format(name))
    # This line is reached only after all checks and database cleanup have succeeded.
    print("Workspace release checks passed.")


# Importing helpers must not start frontend builds or create a database.
if __name__ == "__main__":
    # Run the release verifier only for direct script execution.
    main()
