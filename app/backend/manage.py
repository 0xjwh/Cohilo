"""Offline migration commands. Sources are read explicitly and never overwritten."""

# Define the migrate/import subcommands and validate their command-line arguments.
import argparse
# Compare original and copied files using exact SHA-256 content fingerprints.
import hashlib
# Print import results as structured JSON for operators and calling scripts.
import json
# Flush copied data to storage and publish it with an atomic hard-link operation.
import os
# Resolve explicit source paths and preserve directory-relative artifact names.
from pathlib import Path
# Stage each copied artifact beside its destination before publishing it.
from tempfile import NamedTemporaryFile

# Connect to PostgreSQL for the first-launch import marker and coordination lock.
import psycopg

# Discover the Dashboard standalone store according to that feature's path rules.
from .features.dashboard.domain.store import default_db_path
# Discover the Information Hub standalone library directory.
from .features.hub.domain.library import default_library_path
# Import a parsed portfolio snapshot through the PostgreSQL repository.
from .features.portfolio.repository import PortfolioRepository
# Parse the selected portfolio snapshot file before persistence.
from .features.portfolio.domain.server import read_snapshot
# Use Dashboard's migration boundary for its legacy SQLite data.
from .features.dashboard.repository import import_legacy as import_dashboard
# Use Trading's migration boundary for its legacy data and evidence.
from .features.trading.repository import import_legacy as import_trading
# Preserve Hub library revisions and files via its PostgreSQL-backed library.
from .features.hub.repository import PostgresLibrary
# Import valuation private state and index retained valuation artifacts.
from .features.valuation.repository import PostgresWorkspace
# Reuse an explicit database environment or the desktop-managed PostgreSQL setup.
from .desktop import database_environment
# Apply/check immutable schema migrations before any data-import command.
from .migrate import migrate
# Read the same validated database and file-root configuration as the application.
from .settings import Settings
# Locate recognized native source stores beneath the repository's data directory.
from .paths import DATA


# Return a file's SHA-256 as bytes for equality checks without loading it all at once.
def digest(path):
    # Open in binary mode so hashes reflect exact bytes rather than decoded text.
    with path.open("rb") as stream:
        # Stream the file through SHA-256 and return the fixed-size binary digest.
        return hashlib.file_digest(stream, "sha256").digest()


# Copy a complete valuation artifact tree without overwriting different saved data.
def import_artifacts(source, destination):
    """Keep relative paths and original bytes. An interrupted import can be retried."""
    # Require the source to exist; normalize both roots to absolute resolved paths.
    source, destination = source.resolve(strict=True), destination.resolve()
    # The expected original directory name is part of this import boundary.
    if not source.is_dir() or source.name != "StockValution":
        # Reject a file or an accidentally selected parent/sibling directory.
        raise ValueError("Select the original StockValution directory.")
    # Native operation may already use the original tree as its persistent location.
    if source == destination:
        # Report that no copy is necessary instead of trying to copy onto itself.
        return {"files_copied": 0, "already_mounted": True}
    # Nested trees could recursively consume copied files or mix source and output.
    if destination.is_relative_to(source) or source.is_relative_to(destination):
        # Require separate trees to preserve the source and make retries predictable.
        raise ValueError("Choose independent source and destination artifact directories.")
    # Count only files newly published by this invocation, not already-identical files.
    count = 0
    # Walk every descendant while retaining its path relative to StockValution.
    for path in source.rglob("*"):
        # Refuse symlinks, which could point outside the selected source tree.
        if path.is_symlink():
            # Identify the relative problem path without following its target.
            raise ValueError(f"Unexpected symlink in artifact tree: {path.relative_to(source)}")
        # Directories themselves have no file bytes to copy.
        if path.is_dir():
            # Skip this entry and inspect the next one in the source tree.
            continue
        # Reject devices, FIFOs, sockets and other non-regular filesystem entries.
        if not path.is_file():
            # Stop instead of opening a potentially blocking or unsafe special file.
            raise ValueError("The artifact tree contains a special file.")
        # Keep the original subdirectory/filename beneath the new artifact root.
        target = destination / path.relative_to(source)
        # Detect a symlink in the target path that would redirect the copy elsewhere.
        if target.resolve() != target:
            # Preserve the destination boundary instead of following an unexpected link.
            raise ValueError("Unexpected symlink in destination artifact tree.")
        # Fingerprint the original before copying so concurrent source changes can surface.
        expected = digest(path)
        # A retry may find a previously published file at this exact relative path.
        if target.exists():
            # Identical bytes are safe to reuse; different bytes are a historical conflict.
            if digest(target) != expected:
                # Refuse to overwrite either version; the operator must reconcile them.
                raise ValueError(f"A different saved file occupies {path.relative_to(source)}")
            # Skip this entry and inspect the next one in the source tree.
            continue
        # Create any required destination subdirectories without deleting existing ones.
        target.parent.mkdir(parents=True, exist_ok=True)
        # Use a temporary file on the destination filesystem, and read the source
        # in binary mode. Leaving the context closes both and removes the staging name.
        with NamedTemporaryFile(dir=target.parent, prefix=".import-") as stage, path.open("rb") as original:
            # Copy in 1 MiB chunks so large evidence files do not fill memory.
            while chunk := original.read(1024 * 1024):
                # Append the next original byte block to the staging file.
                stage.write(chunk)
            # Push Python's buffered writes to the OS before syncing and hashing.
            stage.flush()
            # Request persistence of the staged content before making it visible.
            os.fsync(stage.fileno())
            # Verify the copy against the pre-copy fingerprint, detecting a changed
            # source or incomplete copy before publishing a destination file.
            if digest(Path(stage.name)) != expected:
                # Leave the source intact and let context cleanup discard this stage.
                raise ValueError("Source changed during import. Stop writers and retry.")
            # Publish only if no other importer has claimed the final filename.
            try:
                # Atomically add the final hard link without overwriting a destination.
                # The temp name is later removed; the final name retains the same bytes.
                os.link(stage.name, target)
                # Record one successful new artifact publication.
                count += 1
            # Another process may have published the same path after our exists check.
            except FileExistsError:
                # Treat an identical concurrent copy as success, but reject a conflict.
                if digest(target) != expected:
                    # Preserve both source and existing destination for reconciliation.
                    raise ValueError("A conflicting file was published during import.")
    # Return a small machine-readable summary after every artifact has been checked.
    return {"files_copied": count}


# Route an explicitly chosen source to the feature that owns its migration semantics.
def import_data(settings, feature, source):
    # Fail immediately for a missing source rather than letting an importer create it.
    source = Path(source).resolve(strict=True)
    # Dashboard imports its selected legacy database.
    if feature == "dashboard":
        # Delegate using the configured destination PostgreSQL database.
        return import_dashboard(settings.dsn, source)
    # Trading imports its complete source data/evidence directory.
    if feature == "trading":
        # Let the Trading repository preserve its own revision/provenance guarantees.
        return import_trading(settings.dsn, source)
    # Hub imports its original library and attachment tree.
    if feature == "hub":
        # Supply both the destination database and Hub's persistent file directory.
        return PostgresLibrary(settings.dsn, settings.hub_root).import_library(source)
    # Portfolio accepts a serialized snapshot rather than a live workbook.
    if feature == "portfolio":
        # Parse then import through the repository, which returns the saved snapshot ID.
        snapshot_id = PortfolioRepository(settings.dsn).import_snapshot(read_snapshot(source))
        # Expose the stable ID in the command's JSON result.
        return {"snapshot_id": snapshot_id}
    # Remaining supported imports belong to valuation and share its storage settings.
    workspace = PostgresWorkspace(settings.dsn, settings.valuation_root)
    # Import conversations, delivery state and settings from the selected private store.
    if feature == "valuation-state":
        # Let valuation reconcile the source state through its own import implementation.
        return workspace.import_private_state(source)
    # Original artifacts must be present before valuation indexes their records.
    if feature == "valuation-files":
        # Copy first, index second, and merge both operations' result fields for output.
        return {**import_artifacts(source, settings.valuation_root / "StockValution"), **workspace.index_records()}
    # Guard direct Python callers as well as argparse's allowed-feature choices.
    raise ValueError("Unknown feature import.")


# Discover recognized native stores for the desktop launcher's initial cutover.
def import_local_once(settings):
    """First cutover on the desktop; standalone writers should be stopped before launch."""
    # This connection coordinates the setup marker; individual feature importers
    # manage their own writes, so a failed run relies on their retry semantics.
    with psycopg.connect(settings.dsn) as db:
        # Serialize cooperating desktop import attempts until this transaction ends.
        db.execute("SELECT pg_advisory_xact_lock(hashtext('workspace-local-import'))")
        # A committed marker means the first desktop cutover has already completed.
        if db.execute("SELECT 1 FROM workspace_setup WHERE step='desktop-import'").fetchone():
            # Leave saved data untouched on later desktop launches.
            return
        # Preserve insertion order: valuation files are imported before private state.
        sources = {
            # Let Dashboard supply its configured/default standalone database path.
            "dashboard": DATA / "dashboard" / default_db_path(),
            # Let Hub supply its configured/default standalone library path.
            "hub": DATA / "hub" / default_library_path(),
            # Pick the recognized native portfolio snapshot location.
            "portfolio": DATA / "portfolio/snapshot.json",
            # Pick the recognized native trading data directory.
            "trading": DATA / "trading",
            # Use the already configured valuation artifacts tree, possibly in place.
            "valuation-files": settings.valuation_root / "StockValution",
            # Locate the retained standalone evaluation UI's private SQLite database.
            "valuation-state": settings.valuation_root / ".evaluation-app/workspace.sqlite3",
        }
        # Attempt each recognized source in the order shown above.
        for feature, path in sources.items():
            # Missing legacy data is normal on a fresh desktop installation.
            if path.exists():
                # Import only present sources through the same explicit routing function.
                import_data(settings, feature, path)
        # Mark the initial scan complete only after every attempted import succeeds;
        # commit occurs when the connection context exits without an exception.
        db.execute("INSERT INTO workspace_setup(step) VALUES ('desktop-import')")


# Implement python -m research_workspace.manage for native or container execution.
def main():
    # Use the module description as the command's help introduction.
    parser = argparse.ArgumentParser(description=__doc__)
    # Require an action and store its name in args.action.
    sub = parser.add_subparsers(dest="action", required=True)
    # The migrate action only brings the destination schema to the shipped version.
    sub.add_parser("migrate")
    # The import action adds feature/source arguments after its command name.
    command = sub.add_parser("import")
    # Restrict import routing to supported feature names, including separate valuation stages.
    command.add_argument("feature", choices=("dashboard", "hub", "valuation-files", "valuation-state", "portfolio", "trading"))
    # Parse the required source as a Path; import_data later verifies it exists.
    command.add_argument("source", type=Path)
    # Reject invalid or missing arguments before initializing a database environment.
    args = parser.parse_args()
    # Convert expected operator/configuration failures into a concise nonzero exit.
    try:
        # Honor an explicit DATABASE_URL; otherwise use the desktop database setup
        # provided by this context manager, which restores temporary environment changes.
        with database_environment():
            # Resolve and validate the same configuration used by the application.
            settings = Settings.from_env()
            # Both actions first validate/apply the append-only database schema.
            migrate(settings.dsn)
            # The migrate-only action has no source-data work after the schema step.
            if args.action == "import":
                # Execute the selected import and print its structured result as JSON.
                print(json.dumps(import_data(settings, args.feature, args.source)))
    # These expected filesystem/configuration/import errors need an operator message.
    except (OSError, ValueError, RuntimeError) as exc:
        # Exit with failure status 1 and the error text; do not report success.
        parser.exit(1, f"{exc}\n")


# Importing helpers for startup/tests must not run a management command.
if __name__ == "__main__":
    # Enter the command only when this module is the Python process entry point.
    main()
