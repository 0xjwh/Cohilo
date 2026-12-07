"""Use an explicitly configured database, or a private PostgreSQL instance on this Mac."""

# Hash data-directory paths into short, repeatable socket aliases without exposing the full path.
import hashlib
# Read process environment and the current user ID; temporarily supply DATABASE_URL to the application.
import os
# Interpret file type and Unix permission bits before trusting a socket directory.
import stat
# Detect macOS, the only platform on which this helper manages PostgreSQL automatically.
import sys
# Turn a generator into a with-block that always performs its cleanup on exit.
from contextlib import contextmanager
# Build filesystem paths and inspect/create directories and symbolic links.
from pathlib import Path

# Use the workspace data directory as the default persistent database location.
from .paths import DATA


# Validate a private runtime directory and return a short symlink to the actual persistent database directory.
def cluster_alias(directory, runtime):
    # pgserver uses the path in a pg_ctl server-option string and as a Unix
    # socket name. Use a short ASCII alias for spaces, Unicode and long paths.
    # Create an owner-only socket directory if absent; an existing directory is checked below, not silently trusted.
    runtime.mkdir(mode=0o700, exist_ok=True)
    # Inspect the directory entry itself, without following a symlink supplied at this path.
    permissions = runtime.lstat()
    # Reject anything other than a real directory owned by this user with exactly owner-only permissions.
    if (not stat.S_ISDIR(permissions.st_mode) or permissions.st_uid != os.getuid()
            or stat.S_IMODE(permissions.st_mode) != 0o700):
        # Stop startup instead of allowing another user to interfere with the local database socket.
        raise ValueError("The local PostgreSQL socket directory must belong to you and have mode 0700.")
    # Use the first 24 hex digest characters for a short ASCII alias stable for this database path.
    alias = runtime / hashlib.sha256(os.fsencode(directory)).hexdigest()[:24]
    # Attempt the operation and handle the specific expected failure below.
    try:
        # Point the short alias at the persistent directory; the database files remain in that original location.
        alias.symlink_to(directory, target_is_directory=True)
    # A previous launch may have already created the alias; only reuse an exact matching symlink.
    except FileExistsError:
        # Reject a plain file/directory or a link targeting a different database.
        if not alias.is_symlink() or alias.readlink() != directory:
            # Report the conflicting alias rather than replacing a potentially active database entry.
            raise ValueError("The private PostgreSQL socket alias points to a different directory.")
    # Give pgserver the validated short path for both server startup and client connections.
    return alias


# The yield below marks the lifetime of the database environment inside the caller's with-block.
@contextmanager
# Use an external database when configured; otherwise manage one private PostgreSQL instance on macOS.
def database_environment():
    # An explicitly configured database takes priority over automatic local server creation.
    if os.getenv("DATABASE_URL"):
        # Tell the caller this is an externally managed database, so automatic local imports are not appropriate.
        yield False
        # Finish without changing DATABASE_URL or stopping a database managed elsewhere.
        return
    # On Linux/Windows, require a configured database or Compose; pgserver setup here is macOS-specific.
    if sys.platform != "darwin":
        # Give the operator the supported alternatives rather than trying an untested native installation.
        raise ValueError("Set DATABASE_URL, or start the workspace with Docker Compose.")
    # Attempt the operation and handle the specific expected failure below.
    try:
        # Load the optional macOS development dependency only when local database management is needed.
        from pgserver import PostgresServer
    # Turn a missing optional dependency into an actionable setup error.
    except ImportError as exc:
        # Preserve the original import failure as the cause while explaining how to prepare the environment.
        raise ValueError("For local PostgreSQL use Python 3.12 and app/backend/requirements-dev.txt, or set DATABASE_URL.") from exc
    # Select an override or data/postgres and resolve it to an absolute persistent directory.
    directory = Path(os.getenv("WORKSPACE_LOCAL_PGDATA", DATA / "postgres")).resolve()
    # Create the data directory and missing parents; request owner-only access for the final directory.
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Reject any group/other permission bits on the selected data directory.
    if directory.stat().st_mode & 0o077:
        # Require the operator to correct access instead of starting with readable private financial data.
        raise ValueError("The local PostgreSQL directory must be private to its owner (mode 0700).")
    # get_server() resolves symlinks before starting the server. Construct the
    # public server handle with the alias so pg_ctl and libpq use the same path.
    # Keep short runtime socket aliases per macOS user, separate from the persistent data files.
    runtime = Path("/private/tmp") / f"research-workspace-pg-{os.getuid()}"
    # Create the pgserver handle using the checked alias and request server shutdown during cleanup.
    server = PostgresServer(cluster_alias(directory, runtime), cleanup_mode="stop")
    # Obtain the managed server connection URI and expose it to Settings in this Python process.
    os.environ["DATABASE_URL"] = server.get_uri()
    # Attempt the operation and handle the specific expected failure below.
    try:
        # Let the caller start the application, marking this database as eligible for first-launch local imports.
        yield True
    # Run teardown when the application exits normally or raises an exception.
    finally:
        # Remove only the temporary connection setting supplied by this helper.
        os.environ.pop("DATABASE_URL", None)
        # Stop the managed PostgreSQL process; retain its persistent data for the next launch.
        server.cleanup()
