"""Apply immutable SQL migrations in order as one transaction under a PostgreSQL lock."""

# Fingerprint exact migration bytes so already-applied SQL cannot silently change.
import hashlib
# Find migration files relative to this module rather than the caller's directory.
from pathlib import Path

# Connect to PostgreSQL and run the schema changes inside one transaction.
import psycopg


# Replace migrate.py's filename with migrations/, preserving its parent directory.
MIGRATIONS = Path(__file__).with_name("migrations")


# Apply any new scripts to the database identified by this deployment's DSN.
def migrate(dsn):
    # The connection context commits on success, rolls back on failure, and closes.
    with psycopg.connect(dsn) as db:
        # Serialize cooperating migrators with a transaction-scoped advisory lock;
        # another application startup waits instead of racing to alter the schema.
        db.execute("SELECT pg_advisory_xact_lock(hashtext('research_workspace_schema'))")
        # Create the migration ledger if needed. Each row records a unique filename,
        # its exact SHA-256 fingerprint, and the database timestamp when it was applied.
        db.execute("""
            CREATE TABLE IF NOT EXISTS workspace_migrations (
                name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        # Read the ledger in filename order into a name-to-digest dictionary.
        applied = dict(db.execute("SELECT name, sha256 FROM workspace_migrations ORDER BY name"))
        # Sort the shipped numbered SQL filenames into their required execution order.
        scripts = sorted(MIGRATIONS.glob("*.sql"))
        # The applied filenames must be an exact prefix of shipped scripts: missing,
        # reordered, or inserted historical migrations indicate an incompatible release.
        if not scripts or [s.name for s in scripts[:len(applied)]] != list(applied):
            # Fail before applying new SQL; the enclosing transaction rolls back.
            raise RuntimeError("Application and database migration histories differ.")
        # Check historical files and apply only the remaining new files, in order.
        for script in scripts:
            # Hash raw bytes so even a changed newline in applied SQL is detected.
            source = script.read_bytes()
            # Store SHA-256 as the conventional 64-character hexadecimal digest.
            digest = hashlib.sha256(source).hexdigest()
            # A ledger entry means this script must be verified, not executed again.
            if script.name in applied:
                # Compare the current release's bytes with the originally applied bytes.
                if applied[script.name] != digest:
                    # Report which immutable migration changed, then abort the transaction.
                    raise RuntimeError(f"Applied migration was modified: {script.name}")
                # Move to the next file once the existing migration has been verified.
                continue
            # Execute the new trusted repository SQL in the same locked transaction.
            db.execute(source.decode("utf-8"))
            # Record success with parameterized values. Its ledger row and schema
            # changes commit together only if every later migration also succeeds.
            db.execute("INSERT INTO workspace_migrations(name, sha256) VALUES (%s, %s)", (script.name, digest))
