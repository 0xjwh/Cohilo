"""Prepare credentials and start the local Compose website with one command.

The default is a read-only plan. Add --apply to build/start the selected Compose
project. Browser login is required unless --local-development is explicit.
Docker Engine and Compose must already be available; this is not cloud provisioning.
"""

# Parse explicit operator choices without treating a bare invocation as deployment.
import argparse
# Prevent simultaneous commands from changing the same installation.
import fcntl
# Print a reviewable plan containing paths and commands, never credential values.
import json
# Create private files exclusively and construct a controlled child environment.
import os
# Validate project names and the name of an optional secret-bearing environment variable.
import re
# Find Docker without installing software or selecting a different container engine.
import shutil
# Check file types and permissions before reading a credential file.
import stat
# Run existing deployment tools as argument arrays, without shell interpolation.
import subprocess
# Use the same interpreter for the existing credential generator and return failures clearly.
import sys
# Stage complete credential files privately before publishing them without overwrite.
import tempfile
# Resolve source files independently of the caller's working directory.
from pathlib import Path
# Validate the nonsecret browser origin before printing it as a URL.
from urllib.parse import urlsplit

# This script is deploy/app.py, one directory below the workspace root.
ROOT = Path(__file__).resolve().parents[1]
# Runtime credentials belong in data, which the Docker/source archives exclude.
DEFAULT_ENV = ROOT / "data/deployment/local-app/deploy.env"
# These are exactly the variables consumed by the base Compose installation.
SETTINGS = {
    "POSTGRES_ADMIN_PASSWORD", "POSTGRES_PASSWORD", "WORKSPACE_RUNNER_TOKEN",
    "WORKSPACE_LOCAL_DEVELOPMENT", "WORKSPACE_PASSWORD", "WORKSPACE_PORT",
    "WORKSPACE_ORIGIN", "WORKSPACE_USER", "WORKSPACE_SCHEDULER",
    "WORKSPACE_JOB_LEASE_SECONDS", "WORKSPACE_JOB_TIMEOUT_SECONDS",
    "WORKSPACE_JOB_QUEUE_TIMEOUT_SECONDS",
}
# These generated values must be present even for loopback-only development.
REQUIRED = {"POSTGRES_ADMIN_PASSWORD", "POSTGRES_PASSWORD", "WORKSPACE_RUNNER_TOKEN"}
# Ask the application inside this exact Compose project, avoiding a different host listener.
READY = "from urllib.request import urlopen; urlopen('http://127.0.0.1:8790/health/ready', timeout=4).close()"


def project_name(value):
    """Accept a stable Compose project identifier rather than shell syntax or a path."""
    # A project determines persistent volume names; it must not change accidentally.
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", value):
        raise argparse.ArgumentTypeError("Use 1–63 lowercase letters, digits, hyphens or underscores for --project.")
    return value


def variable_name(value):
    """Validate a variable's name without reading the secret stored in it."""
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", value):
        raise argparse.ArgumentTypeError("--env-source must name an uppercase environment variable.")
    return value


def environment_path(value):
    """Keep credentials outside the build context and preserve symlink checks for apply."""
    # Require an explicit absolute path; no expansion of environment variables is performed.
    path = Path(value).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise argparse.ArgumentTypeError("--env-file must be an absolute path without '..'.")
    # Source-tree credentials are allowed only under excluded runtime data.
    if ROOT in path.parents and ROOT / "data" not in path.parents:
        raise argparse.ArgumentTypeError("Inside this source tree, keep --env-file under data/; otherwise use an external private directory.")
    return path


def child_environment(source):
    """Retain OS/Docker connectivity settings while withholding pipeline secrets."""
    # HOME keeps its original value; this command does not redirect the user's account.
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TMP", "TEMP", "LANG",
               "LC_ALL", "LC_CTYPE", "TERM", "TZ", "DOCKER_HOST", "DOCKER_CONTEXT",
               "DOCKER_CONFIG", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"}
    # In particular, OP/GITHUB/WORKSPACE/POSTGRES/COMPOSE variables cannot override deploy.env.
    return {key: value for key, value in source.items() if key in allowed}


def parse_credentials(contents, local_development):
    """Validate a literal generated env file without evaluating shell or dotenv expressions."""
    # Bound accidental oversized secret material before parsing or persisting it.
    if len(contents) > 65536:
        raise ValueError("The deployment environment exceeds 64 KiB.")
    values = {}
    for line in contents.decode("utf-8").splitlines():
        # Blank lines and full-line comments are harmless and remain in the saved bytes.
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        # This simple format matches create_env.py and avoids surprising Compose expansions.
        if not separator or key not in SETTINGS or key in values:
            raise ValueError("Use unique, recognized KEY=VALUE entries from create_env.py and the base Compose settings.")
        # Reject interpolation, quoting and whitespace instead of guessing their dotenv semantics.
        if any(ord(char) < 33 or ord(char) > 126 or char in "\"'#$\\" for char in value):
            raise ValueError("Use literal unquoted deployment values without whitespace, quotes, '#', '$' or backslashes.")
        values[key] = value
    # Credential names may be reported, but their contents must never enter diagnostics.
    missing = sorted(key for key in REQUIRED if not values.get(key))
    if missing:
        raise ValueError("Missing deployment fields: " + ", ".join(missing))
    expected = "1" if local_development else "0"
    if values.get("WORKSPACE_LOCAL_DEVELOPMENT") != expected:
        raise ValueError("Existing/supplied browser mode does not match the command. Use --local-development only for mode 1; credentials and mode were not changed.")
    if not local_development and not values.get("WORKSPACE_PASSWORD"):
        raise ValueError("Hosted mode requires WORKSPACE_PASSWORD in the deployment environment.")
    # Validate the printed port/origin as nonsecret configuration, without printing arbitrary values.
    port = values.get("WORKSPACE_PORT", "8790")
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("WORKSPACE_PORT must be an integer between 1 and 65535.")
    origin = values.get("WORKSPACE_ORIGIN", "http://127.0.0.1:" + port)
    try:
        uri = urlsplit(origin)
        # Accessing port also validates numeric syntax/range; suppress any supplied value in errors.
        uri.port
    except ValueError as error:
        raise ValueError("WORKSPACE_ORIGIN has an invalid host or port.") from error
    if (uri.scheme not in {"http", "https"} or not uri.hostname or uri.username or uri.password
            or uri.path or uri.query or uri.fragment):
        raise ValueError("WORKSPACE_ORIGIN must be a plain HTTP(S) origin without credentials, path, query or fragment.")
    # The base stack publishes only loopback HTTP; remote HTTPS needs separately configured routing/TLS.
    if uri.hostname not in {"127.0.0.1", "localhost", "::1"} and uri.scheme != "https":
        raise ValueError("A remote WORKSPACE_ORIGIN requires HTTPS configured separately from this local launcher.")
    return values, origin


def read_private(path):
    """Read an existing regular, owner-only file without following a final symlink."""
    # Nonblocking open prevents an unexpected FIFO from hanging before its type can be checked.
    descriptor = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("The deployment environment must be a regular mode-0600 file; fix permissions explicitly before retrying.")
        if info.st_uid != os.getuid():
            raise ValueError("The deployment environment must belong to the current deployment user.")
        return stream.read(65537)


def publish_credentials(path, contents):
    """Publish a complete mode-0600 file atomically, never replacing existing credentials."""
    # A temporary neighbor and final name share a filesystem, permitting exclusive hard-link publication.
    with tempfile.NamedTemporaryFile(prefix=".deployment-env-", dir=str(path.parent)) as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(contents)
        stream.flush()
        os.fsync(stream.fileno())
        # link fails if the final filename appeared concurrently; it never truncates that file.
        os.link(stream.name, str(path))


def prepare_credentials(args, env):
    """Reuse exact credentials or create them once; authentication mode never changes implicitly."""
    # Only an applied invocation reaches this read of the optional secret-bearing variable.
    supplied = None
    if args.env_source:
        value = os.environ.get(args.env_source)
        if not value:
            raise ValueError("The named --env-source variable is missing or empty.")
        supplied = value.encode("utf-8")
        parse_credentials(supplied, args.local_development)
    if args.env_file.exists() or args.env_file.is_symlink():
        current = read_private(args.env_file)
        parsed = parse_credentials(current, args.local_development)
        if supplied is not None and supplied != current:
            raise ValueError("The supplied environment differs from the existing file. Refusing credential rotation; preserve the current database credentials.")
        return parsed
    # A source from the secrets manager is persisted exactly, including its final newline.
    if supplied is None:
        # Reuse the reviewed generator in a private temporary directory, not the source checkout.
        with tempfile.TemporaryDirectory(prefix=".create-app-env-", dir=str(args.env_file.parent)) as folder:
            command = [sys.executable, str(ROOT / "deploy/create_env.py")]
            if not args.local_development:
                command.append("--require-login")
            subprocess.run(command, cwd=folder, env=env, check=True, capture_output=True, timeout=30)
            supplied = read_private(Path(folder) / "deploy.env")
    parsed = parse_credentials(supplied, args.local_development)
    publish_credentials(args.env_file, supplied)
    return parsed


def compose_command(docker, args):
    """Use explicit project, configuration and credential paths for every Compose operation."""
    return [docker, "compose", "--project-name", args.project, "--env-file", str(args.env_file),
            "-f", str(ROOT / "compose.yaml")]


def apply(args):
    """Check Docker, retain credentials, build/start services and test the selected container."""
    docker = shutil.which("docker")
    if not docker:
        raise ValueError("Docker is unavailable. Install/start Docker Engine with Compose, then rerun this command.")
    env = child_environment(os.environ)
    # Remove the chosen source even if its name happens to match an otherwise allowed setting.
    if args.env_source:
        env.pop(args.env_source, None)
    # Fail before creating credentials when the Docker installation/daemon is unavailable.
    try:
        subprocess.run([docker, "compose", "version", "--short"], env=env, check=True, capture_output=True, timeout=30)
        subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"], env=env, check=True, capture_output=True, timeout=30)
    except (subprocess.SubprocessError, OSError) as error:
        raise ValueError("Docker Engine or Compose is not ready. Start the intended Docker engine and check 'docker info' and 'docker compose version'.") from error
    # Inspect existing ancestors before mkdir can follow a symlink into an unintended location.
    if args.env_file.parent.resolve() != args.env_file.parent:
        raise ValueError("The deployment environment directory must not contain symlinks.")
    # Lost credentials must not silently become new passwords for existing PostgreSQL volumes.
    if not args.env_source and not args.env_file.exists() and not args.env_file.is_symlink():
        volumes = subprocess.run([docker, "volume", "ls", "--filter",
                                  "label=com.docker.compose.project=" + args.project,
                                  "--format", "{{.Name}}"], env=env, check=True,
                                 capture_output=True, text=True, timeout=30)
        if volumes.stdout.strip():
            raise ValueError("This Compose project already has persistent volumes but its environment file is missing. Restore the original file or supply its exact vault copy with --env-source; new passwords were not generated.")
    # Only applied, validated paths may receive a new private runtime directory.
    args.env_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if stat.S_IMODE(args.env_file.parent.stat().st_mode) & 0o077:
        raise ValueError("Use a private mode-0700 directory for the deployment environment.")
    # A neighboring lock serializes this installation without replacing the credentials inode.
    lock_path = args.env_file.with_name(args.env_file.name + ".lock")
    descriptor = os.open(str(lock_path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        values, origin = prepare_credentials(args, env)
        command = compose_command(docker, args)
        # Named volumes persist across runs; this command never uses down --volumes.
        subprocess.run(command + ["up", "--build", "-d", "--wait", "--wait-timeout", "180"],
                       cwd=ROOT, env=env, check=True, timeout=1800)
        # This confirms the selected app/container/database, not an unrelated host port or proxy.
        subprocess.run(command + ["exec", "-T", "app", "python", "-c", READY],
                       cwd=ROOT, env=env, check=True, timeout=30)
    print("Application ready: " + origin + "/dashboard/")
    print("Credential/configuration file: " + str(args.env_file))
    print("Browser sign-in: " + ("disabled for explicit local development" if args.local_development else "required; username " + values.get("WORKSPACE_USER", "research")))
    print("The base stack listens on the Docker host's loopback interface; remote access/TLS are configured separately.")


def main(argv=None):
    """Show the intended operation unless --apply explicitly requests installation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=project_name, default="research-dev", help="Stable Compose project/volume prefix")
    parser.add_argument("--env-file", type=environment_path, default=DEFAULT_ENV, help="Absolute private deployment environment path")
    parser.add_argument("--env-source", type=variable_name, help="Environment variable containing the complete literal deployment file; read only with --apply")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--local-development", action="store_true", help="Explicitly omit browser sign-in for private local development")
    mode.add_argument("--require-login", action="store_true", help="Require browser sign-in (already the default)")
    parser.add_argument("--apply", action="store_true", help="Create/reuse credentials and build/start the website")
    args = parser.parse_args(argv)
    if not args.apply:
        # No Docker lookup, environment-content read, file inspection or write occurs in preview.
        print(json.dumps({"apply": False, "project": args.project, "env_file": str(args.env_file),
                          "env_source_variable": args.env_source, "browser_login": not args.local_development,
                          "command": compose_command("docker", args) + ["up", "--build", "-d", "--wait", "--wait-timeout", "180"],
                          "next": "Install/start Docker with Compose if needed; add --apply to run."}, indent=2))
        return 0
    try:
        apply(args)
        return 0
    except (ValueError, OSError, UnicodeError, subprocess.SubprocessError) as error:
        # Exceptions from child commands contain command/path metadata, never credential contents.
        if isinstance(error, subprocess.SubprocessError):
            detail = "A deployment command failed or timed out. Inspect the selected Compose project; no automatic rollback was attempted."
        else:
            detail = str(error)
        print("Application deployment: " + detail, file=sys.stderr)
        print("Existing credentials and persistent volumes are retained. Do not regenerate passwords or delete volumes to retry.", file=sys.stderr)
        return 1


# Importing this module for tests never starts containers or reads deployment secrets.
if __name__ == "__main__":
    sys.exit(main())
