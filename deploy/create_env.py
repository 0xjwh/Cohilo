"""Create private Docker Compose credentials once, without printing secrets."""

# Parse the optional --require-login switch and provide the usual --help output.
import argparse
# Open the credential file with explicit access flags and owner-only permissions.
import os
# Generate cryptographically strong random credentials, not predictable random numbers.
import secrets
# Represent the destination as a filesystem path that os.open can also accept.
from pathlib import Path


# Running this function creates one local credential file; it does not start Docker.
def main():
    # Use the module's opening description as the command-line help introduction.
    parser = argparse.ArgumentParser(description=__doc__)
    # A bare --require-login becomes True; omitting it selects local development mode.
    parser.add_argument("--require-login", action="store_true",
                        # Describe the browser behavior changed by this switch.
                        help="Require browser sign-in for a hosted installation.")
    # Validate the supplied arguments before attempting any filesystem changes.
    args = parser.parse_args()
    # Resolve this relative to the caller's working directory: run from the Chat root.
    destination = Path("deploy.env")
    # Handle the expected "already installed" case without replacing credentials.
    try:
        # O_WRONLY permits writing, O_CREAT creates the file, and O_EXCL fails if it
        # already exists (including a symlink). Octal 0600 grants only its owner
        # read/write access; an existing deployment must retain its original secrets.
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    # An existing file is deliberately an error, not permission to regenerate it.
    except FileExistsError:
        # Stop the command with a useful message and a nonzero process exit status.
        raise SystemExit("deploy.env already exists. Its credentials have been preserved.")
    # Wrap the raw file descriptor as UTF-8 text; leaving this block closes it.
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        # Compose reads KEY=VALUE lines. Hosted login selects 0; local mode selects 1.
        stream.write(f"WORKSPACE_LOCAL_DEVELOPMENT={0 if args.require_login else 1}\n")
        # Keep database bootstrap, application database, and worker API secrets separate.
        names = ["POSTGRES_ADMIN_PASSWORD", "POSTGRES_PASSWORD", "WORKSPACE_RUNNER_TOKEN"]
        # Only hosted mode needs an additional browser/operator sign-in password.
        if args.require_login:
            # Add that setting to the same private file, without changing the other keys.
            names.append("WORKSPACE_PASSWORD")
        # Generate a distinct secret for each setting rather than reusing one password.
        for name in names:
            # 32 random bytes become 64 hexadecimal characters; the alphabet is safe
            # in Compose env files without extra quoting or shell interpolation.
            stream.write(f"{name}={secrets.token_hex(32)}\n")
    # Report success without writing any password or token to the terminal or logs.
    print("Created deploy.env for this installation. Store a private backup.")


# Execute only when invoked as a script; importing this module creates no files.
if __name__ == "__main__":
    # Enter the credential-generation command after imports and definitions are loaded.
    main()
