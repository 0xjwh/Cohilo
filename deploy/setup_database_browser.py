"""Prepare an optional pgAdmin login and PostgreSQL reader for an existing Compose project."""

# Parse the selected Compose project and provide command-line help.
import argparse
# Use a Unix advisory lock so concurrent invocations share one credential set.
import fcntl
# Inspect ownership, set permissions, flush files, and manage directory descriptors.
import os
# Build paths without manual separators and inspect filesystem entries.
from pathlib import Path
# Validate project names and the exact format of saved hexadecimal credentials.
import re
# Generate strong random passwords for pgAdmin and its database reader.
import secrets
# Interpret permission bits and distinguish ordinary files from directories/symlinks.
import stat
# Execute Docker Compose directly, passing passwords through stdin instead of argv.
import subprocess
# Stage a complete credential file before atomically replacing its destination.
from tempfile import NamedTemporaryFile


# psql executes this block and its subsequent password change in one transaction.
# SQL reading guide (the string below is kept byte-for-byte unchanged):
# BEGIN opens a transaction covering all role grants and the later password change.
# pg_advisory_xact_lock serializes database-browser provisioning inside PostgreSQL;
# the lock's hashed name is stable and the transaction automatically releases it.
# DO $role$ runs a PL/pgSQL anonymous block; DECLARE introduces app_schema, whose
# type "name" matches PostgreSQL identifiers. The inner BEGIN starts that block.
# IF first checks pg_roles for workspace_reader. If absent, CREATE ROLE gives it
# login capability while explicitly denying superuser, database/role creation,
# inherited memberships, replication, and row-security bypass privileges.
# COMMENT marks this role as owned by this provisioner. ELSIF validates an existing
# role's marker, login flag, dangerous privileges, and absence of role memberships.
# RAISE EXCEPTION refuses to repurpose a role that fails those checks; END IF closes
# that branch. The check does not silently remove another role's privileges.
# FOR selects public plus every schema owned by the workspace application role.
# For each schema, EXECUTE format uses %I to quote its identifier safely. USAGE
# allows namespace access; SELECT grants access to its existing tables and sequences.
# END LOOP/END/$role$ close the loop and anonymous block, not the outer transaction.
# ALTER ROLE makes this reader's workspace sessions default to read-only; actual
# SELECT-only grants are still the protection if a client changes that default.
# GRANT CONNECT permits logging into workspace. ALTER DEFAULT PRIVILEGES extends
# reader grants to future schemas, tables, and sequences created by workspace.
# SET LOCAL selects SCRAM password hashing for the rest of this transaction.
# The subprocess later supplies psql's \password command and COMMIT; they are not
# in this constant so the generated reader password never appears in this SQL text.
ROLE_SQL = """
BEGIN;
SELECT pg_advisory_xact_lock(hashtextextended('workspace database browser provisioning', 0));
DO $role$
DECLARE
    app_schema name;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'workspace_reader') THEN
        CREATE ROLE workspace_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION NOBYPASSRLS;
        COMMENT ON ROLE workspace_reader IS 'Research Workspace database browser';
    ELSIF NOT EXISTS (
        SELECT 1 FROM pg_roles r
        WHERE rolname = 'workspace_reader'
          AND shobj_description(r.oid, 'pg_authid') = 'Research Workspace database browser'
          AND rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
          AND NOT EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member = r.oid)
    ) THEN
        RAISE EXCEPTION 'Refusing to reuse an unrelated or privileged workspace_reader role';
    END IF;
    -- public belongs to pg_database_owner in PostgreSQL 16. Other feature schemas belong to workspace.
    FOR app_schema IN SELECT nspname FROM pg_namespace
                      WHERE nspname = 'public' OR nspowner = 'workspace'::regrole LOOP
        EXECUTE format('GRANT USAGE ON SCHEMA %I TO workspace_reader', app_schema);
        EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO workspace_reader', app_schema);
        EXECUTE format('GRANT SELECT ON ALL SEQUENCES IN SCHEMA %I TO workspace_reader', app_schema);
    END LOOP;
END
$role$;
ALTER ROLE workspace_reader IN DATABASE workspace SET default_transaction_read_only = on;
GRANT CONNECT ON DATABASE workspace TO workspace_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE workspace GRANT USAGE ON SCHEMAS TO workspace_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE workspace GRANT SELECT ON TABLES TO workspace_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE workspace GRANT SELECT ON SEQUENCES TO workspace_reader;
SET LOCAL password_encryption = 'scram-sha-256';
"""


# Return an existing private credential file or create its first complete version.
def saved_file(path, content, mode):
    """Complete the first write atomically and preserve previously issued credentials."""
    # A symlink must not count as an absent file, even if its target does not exist.
    if not path.exists() and not path.is_symlink():
        # Stage alongside the final path so os.replace stays on the same filesystem.
        # delete=False lets us rename it before the temporary-file context closes.
        with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as pending:
            # Ensure an abandoned staging file is removed if any write/rename fails.
            try:
                # Write the complete credential text to the temporary file first.
                pending.write(content)
                # Send Python-buffered text to the operating system before fsync.
                pending.flush()
                # Ask the OS to persist the temporary file contents before publishing it.
                os.fsync(pending.fileno())
                # Apply the intended final permission bits before the rename.
                os.chmod(pending.name, mode)
                # Atomically publish the completed file; callers serialize via a lock.
                os.replace(pending.name, path)
            # This runs whether writing succeeds or raises an exception.
            finally:
                # Remove a leftover temporary file; successful rename already removed it.
                Path(pending.name).unlink(missing_ok=True)
    # lstat inspects the entry itself, preventing a symlink from hiding its file type.
    info = path.lstat()
    # Accept only a regular file owned by the current user, with the exact requested
    # permissions and a single hard link; refuse unexpected existing credential files.
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != mode or info.st_nlink != 1):
        # Stop rather than read/reuse credentials whose filesystem protection differs.
        raise SystemExit(f"Unexpected credential ownership, permissions or file type: {path}")
    # Reuse saved contents instead of the new candidate password on repeat runs.
    return path.read_text(encoding="utf-8")


# Prepare pgAdmin login files and return only the PostgreSQL reader password.
def private_credentials(directory):
    # Create the leaf directory owner-only (0700). Existing directories are checked
    # below; parents=True also creates missing parents using the process umask.
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    # Inspect the actual directory entry before relying on it as a privacy boundary.
    info = directory.lstat()
    # Require an actual directory with no symlinks anywhere in the selected path,
    # owned by the current user and granting access only to that owner.
    if (not stat.S_ISDIR(info.st_mode) or directory != directory.resolve()
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
        # Refuse unsafe or unexpected directory layouts instead of changing them silently.
        raise SystemExit("The database-browser directory must be owner-only and contain no symlinks.")
    # Open the directory itself so it can serve as the shared advisory-lock object.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    # Always close the directory descriptor, including on validation or write errors.
    try:
        # Wait for exclusive access; another cooperating setup process must finish first.
        fcntl.flock(fd, fcntl.LOCK_EX)
        # Compose bind-mounts these two individual files into a rootless container.
        # UID 5050 can open the mounts. Other guest users cannot traverse the 0700 parent.
        # Reuse/create a 64-character pgAdmin web password. File mode 0444 lets the
        # mounted container UID read it; its 0700 parent protects the host-side path.
        login = saved_file(directory / "pgadmin-password", secrets.token_hex(32) + "\n", 0o444).strip()
        # pgpass fields are hostname:port:database:username:password; db is the
        # Compose service hostname used inside the private container network.
        prefix = "db:5432:workspace:workspace_reader:"
        # Preserve/create the distinct reader password in the PostgreSQL pgpass format.
        entry = saved_file(directory / "pgpass", prefix + secrets.token_hex(32) + "\n", 0o444).strip()
        # Both saved files must match the formats this script issues; reject edits or
        # corruption before applying a password to PostgreSQL.
        if not re.fullmatch(r"[0-9a-f]{64}", login) or not re.fullmatch(prefix + r"[0-9a-f]{64}", entry):
            # Stop without printing either saved credential.
            raise SystemExit("Unexpected saved credential format. Restore this project's private files.")
        # Build a human-readable login record for the loopback-only pgAdmin UI.
        record = f"URL: http://127.0.0.1:5050\nEmail: operator@example.com\nPassword: {login}\n"
        # Keep that record owner-readable/writable (0600) and require it to agree
        # with the preserved bootstrap password rather than overwrite a mismatch.
        if saved_file(directory / "login.txt", record, 0o600) != record:
            # A mismatch may indicate mixed backups; stop for deliberate reconciliation.
            raise SystemExit("The saved login record and bootstrap password differ. Check the private backup.")
        # Give the caller just the reader secret, stripping the connection metadata.
        return entry.removeprefix(prefix)
    # Ensure the descriptor and its lock are released on every exit path.
    finally:
        # Closing the only descriptor releases the advisory directory lock.
        os.close(fd)


# Provision the reader in an existing database; this does not start the pgAdmin UI.
def main():
    # Reuse the opening description for the command-line help text.
    parser = argparse.ArgumentParser(description=__doc__)
    # Target the installed Compose project; omitting the flag selects research.
    parser.add_argument("--project", default="research", help="Name of the existing Compose project")
    # Parse/validate flags before inspecting credentials or contacting Docker.
    args = parser.parse_args()
    # Permit only normal Compose-name characters; slash/path traversal is excluded.
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.project):
        # Print usage and stop with argparse's error exit code for an invalid name.
        parser.error("Choose a valid Compose project name.")
    # The existing credentials and admin overlay must be available from this working
    # directory; running elsewhere could accidentally select the wrong installation.
    if not Path("deploy.env").is_file() or not Path("deploy/compose.admin.yaml").is_file():
        # Fail before creating browser credentials if the release directory is missing.
        parser.error("Run from the installed release containing deploy.env and the admin overlay.")
    # Keep project-specific secrets in the invoking VM user's private home storage,
    # outside the release tree that future application upgrades replace.
    directory = Path.home().resolve() / ".local/share/research-workspace" / args.project / "database-browser"
    # Reuse or issue the private credential files, then obtain the reader secret.
    password = private_credentials(directory)
    # With no TTY, psql's password command reads the two answers from stdin.
    # libpq generates a SCRAM verifier locally. Neither password appears in argv or SQL logs.
    # Inside the db container, use its configured administrator password via libpq
    # environment. exec replaces sh with psql. -X ignores psql startup files; -q
    # reduces output; -w forbids connection-password prompts. The host/user/database
    # come from that container, and "$@" preserves the separately supplied arguments.
    shell = 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec psql -X -q -w -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"'
    # Select the installed project and base Compose file; exec runs against its
    # already-running db container. No password value is part of this argument list.
    subprocess.run(["docker", "compose", "--env-file", "deploy.env", "-p", args.project, "-f", "compose.yaml",
                    # -T disables a TTY; sh -e stops on shell failure and -c runs shell.
                    # The extra "psql" becomes sh's $0; remaining flags become "$@".
                    # ON_ERROR_STOP aborts psql immediately if a provisioning step fails.
                    "exec", "-T", "db", "sh", "-ec", shell, "psql", "-v", "ON_ERROR_STOP=1",
                    # One psql connection runs BEGIN/role grants, changes the reader
                    # password from stdin, and commits the entire transaction last.
                    "-c", ROLE_SQL, "-c", r"\password workspace_reader", "-c", "COMMIT"],
                   # Answer the password and confirmation prompts through stdin as
                   # text. Hide normal stdout; a nonzero exit raises an exception.
                   input=f"{password}\n{password}\n", text=True, stdout=subprocess.DEVNULL, check=True)
    # Print only the location of the private login file, never its password contents.
    print(f"Reader ready. Private browser login: {directory / 'login.txt'}")


# Importing this module must not create credentials or contact the database.
if __name__ == "__main__":
    # Perform provisioning only when this file is executed as the command.
    main()
