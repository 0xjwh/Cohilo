"""Update an existing Lima deployment from this Mac checkout without replacing its data.

Run on the Mac: python3 deploy/update_vm.py
The hidden --guest mode is transferred with the source and runs inside Lima.
"""

# Parse the host-facing options and internal --guest update arguments.
import argparse
# Encode HTTP Basic credentials for authenticated readiness checks; this encoding is not encryption.
import base64
# Use Unix advisory file locking to prevent two updates to the same Compose project.
import fcntl
# Turn generator functions into with-block managers that always release resources in finally.
from contextlib import contextmanager
# Generate UTC timestamps for uniquely named releases, images and recovery points.
from datetime import datetime, timezone
# Calculate SHA-256 checksums for transferred source and recovery artifacts.
import hashlib
# Read/write structured Compose configuration, probe results and update manifests.
import json
# Access environment variables, file descriptors, account IDs and executable permissions.
import os
# Use filesystem Paths locally and platform-independent POSIX paths for tar-member validation.
from pathlib import Path, PurePosixPath
# Validate identifiers/hostnames and extract the pinned worker CLI version with regular expressions.
import re
# Wait for lock-container output with a timeout rather than blocking forever on a pipe.
import selectors
# Convert termination requests into exceptions so maintenance cleanup can run.
import signal
# Copy source/credential files and find executables in PATH.
import shutil
# Verify HTTPS certificates against the deployment's saved private root certificate.
import ssl
# Run Docker, Lima and Linux administration commands as argument arrays without a shell.
import subprocess
# Send failure diagnostics to stderr and support the embedded helper's process interaction.
import sys
# Inspect and unpack verified source/worker archives.
import tarfile
# Create an automatically cleaned host-side temporary directory for source transfer.
import tempfile
# Build HTTP requests and open them with TLS verification and explicit timeouts.
from urllib.request import Request, urlopen
# Generate random suffixes for temporary containers, transfers and partially written files.
import uuid

# Find the repository root from this file, independently of the caller's working directory.
ROOT = Path(__file__).resolve().parents[1]
# Restrict VM/project identifiers to lowercase letters, digits, underscores and hyphens.
NAME = re.compile(r'^[a-z0-9][a-z0-9_-]*$')
# Cap the combined uncompressed source-file sizes at 512 MiB before extraction.
MAX_SOURCE_BYTES = 512 * 1024 * 1024
# The worker is a native Linux systemd service outside the application containers.
WORKER_UNIT = Path('/etc/systemd/system/research-worker.service')
# Refuse archive paths containing private credentials, runtime dependencies or saved financial data.
PRIVATE_PARTS = {'.git', '.codex', '.aws', '.venv', 'node_modules', 'data', 'archive', 'StockValution'}
# Require the core image, Compose/HTTPS and recovery definitions in every received release.
REQUIRED = {'Dockerfile', 'compose.yaml', 'deploy/compose.https.yaml', 'deploy/recovery.sh',
            # Also require the application and package entry points before accepting a source archive.
            'app/backend/application.py', 'research_workspace/__init__.py'}


# Run one external command; optional capture returns stdout, while errors always raise exceptions.
def run(argv, *, cwd=None, capture=False, env=None, timeout=None):
    # Convert Path objects to strings; check=True rejects nonzero exit codes, and cwd/env scope the
    # process.
    return subprocess.run([str(value) for value in argv], cwd=cwd, env=env, check=True,
                          # Use text I/O; capture only when requested and pass through any command
                          # timeout.
                          text=True, stdout=subprocess.PIPE if capture else None, timeout=timeout).stdout


# Identify cleanup uncertainty separately so recovery never assumes a lingering writer was stopped.
class MaintenanceCleanupError(RuntimeError):
    """A maintenance container could still be running; do not claim all writers stopped."""


# Make deployment_lock usable as a with block with guaranteed unlocking on exit.
@contextmanager
# Hold one project-specific lock for the entire upgrade, not merely individual Docker operations.
def deployment_lock(project):
    """Serialize the whole upgrade independently of release renames or app restarts."""
    # Store locks in the guest operator's state directory, outside directories renamed during
    # deployment.
    directory = Path.home() / '.local/state/research-workspace/updates'
    # Create that state path if needed; new leaf permissions are owner-only (0700).
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Open/create a private lock file for reading/writing; O_NOFOLLOW rejects a symlink at this
    # filename.
    descriptor = os.open(directory / (project + '.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    # Wrap the descriptor in a context-managed file so it is closed even on failure.
    with os.fdopen(descriptor, 'w') as lock:
        # Attempt a lock without blocking behind another upgrade.
        try:
            # LOCK_EX grants exclusive ownership; LOCK_NB makes contention fail immediately.
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Translate lock contention into a clear deployment error.
        except BlockingIOError as error:
            # Stop before touching the installation if another process owns this project's update
            # lock.
            raise RuntimeError('Another update is already running for this Compose project.') from error
        # Keep the lock held across whatever the caller does inside its with block.
        try:
            # Hand execution back to the upgrade routine while retaining the lock/file descriptor.
            yield
        # Always run the following unlock when the caller returns, fails or is interrupted.
        finally:
            # Release the advisory lock before the file context closes its descriptor.
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


# Force-remove a named one-off container, then independently prove it no longer exists.
def remove_maintenance_container(name):
    # First attempt cleanup without allowing a hung Docker command to block indefinitely.
    try:
        # docker rm -f terminates and removes the container; discard routine cleanup output.
        subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL,
                       # Discard stderr too and cap this first cleanup attempt at 20 seconds.
                       stderr=subprocess.DEVNULL, timeout=20)
    # Treat a missing/unreachable CLI or timeout as inconclusive rather than proof of removal.
    except (OSError, subprocess.TimeoutExpired):
        # Continue to the explicit existence check after an inconclusive removal attempt.
        pass
    # Query Docker afresh so success depends on observed absence, not the rm exit code alone.
    try:
        # List all container IDs matching the exact anchored name, including stopped containers.
        remaining = run(['docker', 'ps', '-a', '-q', '--filter', 'name=^/' + name + '$'],
                        # Capture/strip the IDs and bound the verification command to 15 seconds.
                        capture=True, timeout=15).strip()
    # If Docker cannot answer, do not report that application writers have certainly stopped.
    except (OSError, subprocess.SubprocessError) as error:
        # Raise the special cleanup error used to block unsafe automatic recovery.
        raise MaintenanceCleanupError('Could not verify removal of maintenance container ' + name) from error
    # A remaining container ID means removal has not been verified.
    if remaining:
        # Escalate this uncertainty so the caller keeps the installation in maintenance.
        raise MaintenanceCleanupError('Maintenance container may still be running: ' + name)


# Run migration/backfill/probe commands in separately named app containers with cleanup on every exit.
def run_maintenance(release, project, phase, command, *, env=None, options=()):
    # Include project, phase and a random suffix to avoid collisions with other one-off containers.
    name = project + '-update-' + phase + '-' + uuid.uuid4().hex[:12]
    # run starts a one-off app container; --rm cleans successful runs, -T disables a TTY and --no-deps
    # avoids starting services.
    argv = compose(release, project, 'run', '--rm', '-T', '--no-deps', '--name', name,
                   # Append optional Docker-run settings, then the app service and the exact
                   # maintenance command.
                   *options, 'app', *command)
    # Protect both success and failure paths with a finally cleanup clause.
    try:
        # Execute in the chosen release directory with the caller's optional maintenance environment.
        run(argv, cwd=release, env=env)
    # Always attempt removal, even when the command fails or its attached CLI is interrupted.
    finally:
        # rm -f also terminates a writer left behind by a killed attached CLI.
        # Force-remove and check absence rather than trusting only Compose's --rm behavior.
        remove_maintenance_container(name)


# Calculate a file checksum without loading the entire file into memory.
def checksum(path):
    # Initialize an empty SHA-256 hashing state.
    digest = hashlib.sha256()
    # Read the original bytes, not decoded/re-encoded text.
    with path.open('rb') as stream:
        # Read in 1 MiB chunks until an empty bytes value signals end of file.
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            # Incorporate each chunk in order into the same digest.
            digest.update(chunk)
    # Return the 64-character lowercase hexadecimal checksum.
    return digest.hexdigest()


# Validate an entire source archive before writing any extracted file into staging.
def extract_source(archive, destination, expected):
    """Verify every member before creating files; refuse links and private/runtime paths."""
    # Compare the received archive bytes with the digest supplied by the host-side packager.
    if checksum(archive) != expected:
        # Stop immediately on corruption or a mismatched source transfer.
        raise ValueError('Transferred source SHA-256 does not match the Mac archive.')
    # Open the input specifically as a gzip-compressed tar archive.
    with tarfile.open(archive, 'r:gz') as source:
        # Read its member metadata first so all paths/types can be validated before extraction.
        members = source.getmembers()
        # Reject more than 20,000 members or combined declared sizes above the 512 MiB limit.
        if len(members) > 20000 or sum(m.size for m in members) > MAX_SOURCE_BYTES:
            # Abort an archive too large for the bounded source-transfer contract.
            raise ValueError('Source archive exceeds its bounds.')
        # Track regular-file names for required-file checks and all names for duplicate detection.
        files, names = set(), set()
        # Inspect each directory/file header before creating anything on disk.
        for member in members:
            # Interpret the member name with POSIX separators even if the sender uses a different
            # platform.
            path = PurePosixPath(member.name)
            # Reject absolute paths, parent traversal and backslash names that could have ambiguous
            # meaning.
            if (path.is_absolute() or '..' in path.parts or '\\' in member.name or
                    # Require normalized relative paths; allow a directory's trailing slash but no
                    # empty path.
                    path.as_posix() != member.name.rstrip('/') or not path.parts or
                    # Reject any component that names private data, credentials, installed packages or
                    # version-control state.
                    any(part in PRIVATE_PARTS for part in path.parts) or
                    # Reject hidden components except the explicitly permitted .dockerignore build
                    # allowlist.
                    any(part.startswith('.') and part != '.dockerignore' for part in path.parts) or
                    # Reject known secret/config filenames even when they occur within an otherwise
                    # allowed source tree.
                    path.name in {'deploy.env', 'pgpass', 'pgadmin-password', 'login.txt'} or
                    # Accept regular files/directories only and reject duplicate archive member names.
                    not (member.isfile() or member.isdir()) or member.name in names):
                # Name the rejected member so the packager can be diagnosed without extracting it.
                raise ValueError(f'Unsafe or duplicate source member: {member.name!r}')
            # Remember this member name so a later duplicate cannot overwrite its content.
            names.add(member.name)
            # Distinguish actual regular files from directory-only entries.
            if member.isfile():
                # Add only regular filenames to the required-deployment-file check.
                files.add(member.name)
        # Ensure the archive contains every core runtime/deployment file listed in REQUIRED.
        if not REQUIRED.issubset(files):
            # Reject a partial source bundle before replacing or stopping any deployed service.
            raise ValueError('The source archive is missing required deployment files.')
        # After all metadata passes, extract each validated member manually.
        for member in members:
            # Join the safe relative archive member to the fresh staging directory.
            target = destination / member.name
            # Handle directory metadata separately from file contents.
            if member.isdir():
                # Create the directory and any missing parents; repeated existing parent entries are
                # permitted.
                target.mkdir(parents=True, exist_ok=True)
                # Use 0755 so the non-root container user can traverse/read staged source directories.
                target.chmod(0o755)
            # The remaining allowed member type is a regular file.
            else:
                # Ensure its parent directories exist before opening the output.
                target.parent.mkdir(parents=True, exist_ok=True)
                # Stream the member's bytes into a new file; xb refuses to overwrite any existing
                # target.
                with source.extractfile(member) as incoming, target.open('xb') as output:
                    # Copy bytes between the archive stream and output without decoding text.
                    shutil.copyfileobj(incoming, output)
                # Preserve only whether a source was executable: set 0755 for executable files and
                # 0644 otherwise.
                target.chmod(0o755 if member.mode & 0o111 else 0o644)


# Construct consistent Compose arguments; this function returns a command without executing it.
def compose(release, project, *arguments, env_file=None, override=None):
    # Choose credentials from an explicit env file or release/deploy.env and fix the Compose project
    # name.
    argv = ['docker', 'compose', '--env-file', env_file or release / 'deploy.env', '-p', project,
            # Always combine the base application/database definition with the private HTTPS overlay.
            '-f', release / 'compose.yaml', '-f', release / 'deploy/compose.https.yaml']
    # An optional final overlay can change image naming or temporarily suppress published ports.
    if override:
        # Append the override last so Compose applies it after the base and HTTPS definitions.
        argv += ['-f', override]
    # Return this shared command prefix followed by the caller's subcommand/arguments.
    return [*argv, *arguments]


# Determine the exact app image name without accidentally selecting a dependency image.
def application_image(release, project):
    # Compose can include dependency images even when --images is given a service.
    # Rendered configuration contains credentials: capture/parse it only in memory.
    # Render Compose as JSON in captured memory; its expanded values may contain secrets.
    rendered = run(compose(release, project, 'config', '--format', 'json'), capture=True)
    # Handle missing/malformed app configuration as a controlled deployment error.
    try:
        # Decode JSON and select only the app service definition.
        service = json.loads(rendered)['services']['app']
        # Require an object before interpreting its image/build fields.
        if not isinstance(service, dict):
            # Reject invalid service shape rather than continuing with an unreliable image guess.
            raise TypeError('Application service is not an object.')
    # Convert JSON, missing-key and type errors into the same operator-facing failure.
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        # Stop before any retagging when the application image cannot be identified.
        raise RuntimeError('Could not identify the application image in Compose configuration.') from error
    # Prefer an explicit Compose image name whenever one exists.
    if 'image' in service:
        # Use that configured image reference as the tag to replace during publication.
        image = service['image']
    # A build-only service needs Compose's generated project/service image name instead.
    else:
        # Require a build configuration and a validated project identifier before constructing the
        # fallback.
        if not service.get('build') or not NAME.fullmatch(project):
            # Reject a service with neither a usable image nor a verified build definition.
            raise RuntimeError('Compose application needs an image or build configuration.')
        # Build-only services are omitted from the JSON image field. Confirm the
        # project/service default against Compose's actual generated image list.
        # Compose normally names a build-only app image PROJECT-app.
        expected = project + '-app'
        # Read the actual generated image list to verify this expectation rather than assuming it.
        references = run(compose(release, project, 'config', '--images', 'app'), capture=True).splitlines()
        # Select only an exact match, allowing the equivalent explicit :latest tag.
        image = next((value.strip() for value in references if value.strip() in {expected, expected + ':latest'}), None)
        # Absence of that exact image name means the fallback could not be verified.
        if image is None:
            # Abort rather than retagging an unrelated dependency image.
            raise RuntimeError('Could not verify the generated application image in Compose output.')
    # Require one nonempty string reference without whitespace before passing it to Docker.
    if not isinstance(image, str) or not image or any(character.isspace() for character in image):
        # Reject malformed image values before changing image tags.
        raise RuntimeError('Compose application image must be one nonempty image reference.')
    # Return the verified app image reference to the upgrade routine.
    return image


# The following literal is Python sent into a temporary app container, not executed by importing this
# module.
# Embedded script, statement by statement: json serializes its reply; os reads DATABASE_URL; sys
# supplies stdin/exit; psycopg supplies PostgreSQL access.
# try wraps connection/locking errors. connect opens the configured database with a five-second
# connection timeout and a transaction-managed context.
# SET lock_timeout limits waiting for locks to 15 seconds; SET statement_timeout bounds statements at
# 20 seconds; idle_in_transaction_session_timeout releases an abandoned idle transaction after five
# minutes.
# to_regclass checks whether the agent_jobs table exists in older installations. When it exists,
# ACCESS EXCLUSIVE locks both job tables so no competing transaction can claim/enqueue/update jobs
# during writer shutdown.
# The count query reports queued/running jobs. Without that table the count is zero.
# print sends a flushed JSON count immediately; stdin.readline holds the transaction/locks until the
# parent sends a newline or closes input. Leaving the database context releases the locks.
# except reports only the exception class as flushed JSON, avoiding connection credentials in error
# text, then sys.exit(1) marks helper failure.
_LOCK_WRITERS = '''
import json, os, sys
import psycopg
try:
    with psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=5) as db:
        db.execute("SET lock_timeout = '15s'")
        db.execute("SET statement_timeout = '20s'")
        db.execute("SET idle_in_transaction_session_timeout = '5min'")
        exists = db.execute("SELECT to_regclass('agent_jobs')").fetchone()[0]
        if exists:
            db.execute('LOCK TABLE agent_jobs, agent_job_attempts IN ACCESS EXCLUSIVE MODE')
            active = db.execute("SELECT count(*) FROM agent_jobs WHERE status IN ('queued','running')").fetchone()[0]
        else:
            active = 0
        print(json.dumps({'active_jobs': active}), flush=True)
        sys.stdin.readline()
except Exception as error:
    print(json.dumps({'error': type(error).__name__}), flush=True)
    sys.exit(1)
'''


# Use this queue-lock generator as a with block whose finally clause always cleans up.
@contextmanager
# Hold database job-table locks while the caller stops HTTP, worker and viewer writers.
def idle_lock(release, project):
    """Keep queue claims blocked until all public writers have stopped."""
    # Name the locking container uniquely so cleanup can target exactly this attempt.
    name = project + '-update-lock-' + uuid.uuid4().hex[:12]
    # Create an isolated one-off app container without dependencies or a terminal.
    command = compose(release, project, 'run', '--rm', '-T', '--no-deps', '--name', name, 'app',
                      # Run the embedded Python with -u for immediate output and -c to execute the
                      # supplied code string.
                      'python', '-u', '-c', _LOCK_WRITERS)
    # Start the Docker CLI asynchronously; normalize Path arguments and use the release as cwd.
    process = subprocess.Popen([str(x) for x in command], cwd=release, text=True,
                               # Keep stdin open to control lock release and capture stdout for the
                               # helper's JSON status.
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    # Every outcome below must eventually release or remove the locking container.
    try:
        # Use the operating system's selector to wait for helper output without an unbounded readline.
        with selectors.DefaultSelector() as selector:
            # Subscribe to readability on the child process's stdout pipe.
            selector.register(process.stdout, selectors.EVENT_READ)
            # Allow at most 45 seconds for the lock helper to report its result.
            if not selector.select(timeout=45):
                # Fail maintenance before stopping services if the helper never becomes ready.
                raise RuntimeError('Timed out waiting for the maintenance database lock.')
        # Decode the first response line containing active_jobs or an error class.
        status = json.loads(process.stdout.readline())
        # A helper error means no usable maintenance lock was established.
        if 'error' in status:
            # Stop with its exception class and let finally remove the helper container.
            raise RuntimeError('Cannot establish the database maintenance lock: ' + status['error'])
        # Queued or running jobs prevent this update from stopping services automatically.
        if status['active_jobs']:
            # Tell the operator to finish/cancel those jobs explicitly, preserving their in-flight
            # work.
            raise RuntimeError(f"There are {status['active_jobs']} queued/running jobs. Let them finish or explicitly cancel them in the UI, then rerun this command. Nothing was stopped.")
        # Allow the caller to stop writers while this helper continues holding the database locks.
        yield
    # Release resources whether the body succeeds, raises or is interrupted.
    finally:
        # Try graceful stdin-based completion before forcibly ending a stuck process.
        try:
            # poll() returning None means the attached Docker CLI has not exited yet.
            if process.poll() is None:
                # The pipe may already have closed if the container failed; handle that below.
                try:
                    # Send the newline that allows the helper's stdin.readline to return and release
                    # its transaction.
                    process.stdin.write('\n')
                    # Flush the parent-side buffer so the newline reaches the helper immediately.
                    process.stdin.flush()
                    # Drain output and wait up to 15 seconds for normal child-process completion.
                    process.communicate(timeout=15)
                # Use termination if the pipe broke or graceful completion exceeded the timeout.
                except (BrokenPipeError, subprocess.TimeoutExpired):
                    # Send SIGTERM to the attached Docker CLI.
                    process.terminate()
                    # Give the terminated CLI a short additional opportunity to exit.
                    try:
                        # Drain/wait again, this time for up to ten seconds.
                        process.communicate(timeout=10)
                    # A second timeout means graceful CLI termination failed.
                    except subprocess.TimeoutExpired:
                        # Kill the CLI process; the outer cleanup still verifies removal of its
                        # container.
                        process.kill()
        # Even failure during pipe/process cleanup must not skip container cleanup.
        finally:
            # Closing an attached Docker CLI alone does not guarantee container exit.
            # Remove the actual locking container and verify it is gone; killing its CLI alone is
            # insufficient.
            remove_maintenance_container(name)


# Read simple KEY=value deployment settings into memory without executing shell content.
def config_values(release):
    # Start an empty dictionary; values can include secrets and must not be logged.
    values = {}
    # Read deployment configuration line by line from the release's private env file.
    for line in (release / 'deploy.env').read_text().splitlines():
        # Ignore empty/comment lines and lines without an assignment separator.
        if line and not line.startswith('#') and '=' in line:
            # Split only at the first equals sign so later equals signs remain part of a value.
            key, value = line.split('=', 1)
            # Trim surrounding whitespace and store the value under its trimmed key.
            values[key.strip()] = value.strip()
    # Return the settings for probes; this intentionally is not a general shell/dotenv interpreter.
    return values


# Check the published HTTPS endpoint using its real hostname and trusted local certificate.
def verify_https(release):
    # Load existing hostname/user/password settings without generating new credentials.
    values = config_values(release)
    # Read the TLS host; an empty default is rejected by the validation below.
    host = values.get('WORKSPACE_TLS_HOST', '')
    # Allow only hostname characters, excluding URL syntax, paths, ports and header delimiters.
    if not re.fullmatch(r'[A-Za-z0-9.-]+', host):
        # Stop if the existing installation has no usable TLS hostname.
        raise ValueError('The existing deployment needs a valid WORKSPACE_TLS_HOST.')
    # Use the fixed HTTPS port published by the current Lima/Compose setup.
    origin = f'https://{host}:8443'
    # Build a verifying TLS context using the saved workspace root CA; hostname verification remains
    # enabled.
    context = ssl.create_default_context(cafile=str(release / 'workspace-root.crt'))
    # Initialize request headers; public health checks need no credential by themselves.
    headers = {}
    # Add Basic authentication when the installation defines a workspace password.
    if values.get('WORKSPACE_PASSWORD'):
        # Construct username:password in memory, using research as the default username.
        raw = f"{values.get('WORKSPACE_USER', 'research')}:{values['WORKSPACE_PASSWORD']}"
        # Base64-encode the credential pair and attach it only to this verified HTTPS request.
        headers['Authorization'] = 'Basic ' + base64.b64encode(raw.encode()).decode()
    # Check readiness, authenticated API availability and the valuation browser page.
    for path in ('/health/ready', '/api/status', '/valuation/'):
        # Send each request with these headers, trusted TLS context and a 15-second timeout.
        with urlopen(Request(origin + path, headers=headers), context=context, timeout=15) as response:
            # Require the final HTTP response to be 200; urllib may have followed redirects first.
            if response.status != 200:
                # Report the failing route without exposing headers or credentials.
                raise RuntimeError('HTTPS verification failed for ' + path)
            # For readiness, also require the response JSON to explicitly say status=ready.
            if path == '/health/ready' and json.load(response).get('status') != 'ready':
                # Reject an HTTP-success response whose application state is not ready.
                raise RuntimeError('The updated application is not ready.')
    # Return the verified public origin for the success record and operator message.
    return origin


# Back up and update native worker code; preserve a locally customized systemd unit.
def update_worker(release, backup, prior_source, *, before_install):
    # Use the fixed Linux unit path defined at module scope.
    unit = WORKER_UNIT
    # A missing unit means no native worker unit is currently installed at the expected guest path.
    if not unit.exists():
        # Explain that a code upgrade does not bootstrap a new authenticated worker installation.
        print('No native worker is installed; its installation remains a separate setup step.')
        # Leave the absent worker unchanged and continue the application update.
        return
    # Verify the direct API validator's already-installed dependencies before replacing any code.
    run(['sudo', '-n', '-u', 'research-worker', '/usr/bin/python3', '-c',
         'from jsonschema import Draft202012Validator; from referencing import Registry; '
         'Draft202012Validator({}, registry=Registry()).validate({})'])
    # Publish a complete backup before arming rollback or changing the first file.
    # Choose the final recovery archive path for the worker program and unit.
    saved = backup / 'worker-program.tar'
    # Use a unique .partial name until the backup has been fully read and validated.
    temporary = backup / ('worker-program.' + uuid.uuid4().hex + '.partial')
    # Run tar as root without password prompts; archive paths relative to the filesystem root into
    # that temporary file.
    run(['sudo', '-n', 'tar', '-C', '/', '-cf', temporary,
         # Include both the deployed worker program directory and its systemd service definition.
         'opt/research-worker', 'etc/systemd/system/research-worker.service'])
    # Return archive ownership to the invoking operator so subsequent validation/backups can read it.
    run(['sudo', '-n', 'chown', f'{os.getuid()}:{os.getgid()}', temporary])
    # Restrict the backup to its owner because installed worker configuration may be private.
    temporary.chmod(0o600)
    # Open the completed uncompressed tar to verify its header structure is readable.
    with tarfile.open(temporary, 'r:') as archive:
        # Read all member metadata so a truncated/unreadable header is detected before changes.
        archive.getmembers()
    # Read every byte while hashing, proving the archive itself is readable beyond its headers.
    checksum(temporary)  # Complete readable archive, not merely an existing path.
    # Publish the completed worker archive by renaming the partial file to the final path.
    temporary.replace(saved)
    # Notify the caller to arm worker restoration immediately before the first installed-file
    # mutation.
    before_install()
    # Refresh the native worker and its execution adapters from the staged release.
    for name in ('agent_runner.py', 'agent_archives.py', 'agent_api.py',
                 'agent_api_tools.py', 'agent_api_fetch.py', 'paths.py'):
        # install copies each new module with predictable 0644 permissions using noninteractive sudo.
        run(['sudo', '-n', 'install', '-m', '0644', release / 'app/backend' / name,
             # Write each module into the worker's isolated backend package, not the operator's
             # checkout.
             Path('/opt/research-worker/app/backend') / name])
    # Refresh the root package shim so its import mapping matches the new worker modules.
    run(['sudo', '-n', 'install', '-m', '0644', release / 'research_workspace/__init__.py',
         # Target the shim inside /opt/research-worker rather than the application container
         # filesystem.
         '/opt/research-worker/research_workspace/__init__.py'])
    # Find the prior release's original unit for comparison with the installed unit.
    previous_unit = prior_source / 'deploy/research-worker.service'
    # A byte difference from that old template indicates an operator customization worth preserving.
    if previous_unit.is_file() and unit.read_bytes() != previous_unit.read_bytes():
        # Report preservation; the original source and recovery archive remain available for review.
        print('Keeping the locally customized worker unit. Its source and a backup are retained for review.')
    # With no detected customization, use the unit shipped in the new release.
    else:
        # Install the new unit as a readable system service file with explicit permissions.
        run(['sudo', '-n', 'install', '-m', '0644', release / 'deploy/research-worker.service', unit])
    # Tell systemd to reread unit definitions; this does not start a stopped worker.
    run(['sudo', '-n', 'systemctl', 'daemon-reload'])


# The following literal is a Python probe executed inside a maintenance app container. It changes no
# application data itself.
# Embedded imports provide Basic encoding, HTTP, JSON, environment, TCP, TLS, retries and URL parsing.
# urlsplit reads WORKSPACE_ORIGIN into host/port fields.
# create_default_context trusts the read-only mounted root CA. The Host header uses the configured
# public host:port so Caddy routes the request correctly.
# If WORKSPACE_PASSWORD exists, construct the user:password pair and Base64 Authorization header
# without printing either secret.
# range(6) allows six connection attempts. For each attempt, inspect readiness, API status and the
# valuation page. HTTPConnection supplies request/response parsing; the socket assigned below is
# encrypted before it is used.
# socket.create_connection reaches the private Docker DNS name proxy on 8443. wrap_socket uses the
# public hostname as TLS SNI and for certificate-name verification, despite connecting to proxy
# internally.
# request sends GET; getresponse reads status/headers; read consumes the response body before checking
# status. Require HTTP 200 and, for readiness, JSON status=ready. Application failures raise
# RuntimeError immediately.
# finally always closes that route's connection. break finishes after all routes pass.
# except retries transport/HTTP-protocol errors only; on the sixth attempt re-raise, otherwise wait
# one second. The final print reports success without request credentials.
_PRIVATE_HTTPS_PROBE = r'''
import base64, http.client, json, os, socket, ssl, time
from urllib.parse import urlsplit
origin = urlsplit(os.environ['WORKSPACE_ORIGIN'])
context = ssl.create_default_context(cafile='/tmp/workspace-root.crt')
headers = {'Host': origin.netloc}
if os.environ.get('WORKSPACE_PASSWORD'):
    raw = os.environ.get('WORKSPACE_USER', 'research') + ':' + os.environ['WORKSPACE_PASSWORD']
    headers['Authorization'] = 'Basic ' + base64.b64encode(raw.encode()).decode()
for attempt in range(6):
    try:
        for path in ('/health/ready', '/api/status', '/valuation/'):
            connection = http.client.HTTPConnection('proxy', 8443, timeout=5)
            try:
                transport = socket.create_connection(('proxy', 8443), timeout=5)
                connection.sock = context.wrap_socket(transport, server_hostname=origin.hostname)
                connection.request('GET', path, headers=headers)
                response = connection.getresponse()
                body = response.read()
                if response.status != 200:
                    raise RuntimeError('Private HTTPS check failed for ' + path + ': ' + str(response.status))
                if path == '/health/ready' and json.loads(body).get('status') != 'ready':
                    raise RuntimeError('Candidate application is not ready.')
            finally:
                connection.close()
        break
    except (OSError, http.client.HTTPException):
        if attempt == 5:
            raise
        time.sleep(1)
print('Candidate routes and pinned TLS certificate verified on the private Docker network.')
'''


# Guest-side wrapper: validate the project identifier and serialize the whole upgrade.
def guest_update(args):
    # Check the entire identifier against the allowed simple Compose-name pattern.
    if not NAME.fullmatch(args.project):
        # Reject unsafe/ambiguous project names before using them in locks or Docker names.
        raise ValueError('Use a simple Compose project name.')
    # Hold the persistent per-project update lock until the update and all cleanup finish.
    with deployment_lock(args.project):
        # Delegate the actual upgrade while keeping the lock context active.
        return _guest_update(args)


# Perform the Linux-side staged build, coordinated backup, migration, verification and publication.
def _guest_update(args):
    # Expand ~ using the guest operator's home and obtain an absolute existing-release path.
    release = Path(args.release_dir).expanduser().absolute()
    # Refuse a symlink, non-directory, home directory or filesystem root as the replaceable release.
    if release.is_symlink() or not release.is_dir() or release in {Path.home(), Path('/')}:
        # Require a dedicated source directory that can safely be renamed during the swap.
        raise ValueError('The existing release must be an ordinary dedicated directory.')
    # Both original private settings and the public TLS root certificate must already exist.
    if not (release / 'deploy.env').is_file() or not (release / 'workspace-root.crt').is_file():
        # Stop instead of silently generating new credentials for an existing database/worker.
        raise ValueError('Expected existing deploy.env and workspace-root.crt; this helper does not bootstrap credentials.')
    # Resolve the transferred archive to a canonical absolute guest path.
    archive = Path(args.archive).resolve()
    # Combine a UTC timestamp and source-hash prefix to label all artifacts for this update attempt.
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + args.sha256[:12]
    # Stage beside the live release, allowing same-filesystem directory renames later.
    staging = release.parent / ('.research-stage-' + stamp)
    # Choose the retained old-release name; it remains available for matched recovery.
    previous = release.with_name(release.name + '.previous-' + stamp)
    # Keep the recovery point in the operator's home backups directory, outside source releases.
    backup = Path.home() / 'backups' / ('update-' + stamp)
    # Reject a layout where renaming/deleting the release could also move/remove its own backup.
    if backup.is_relative_to(release):
        # Stop before creating staging when the configured source encompasses the backup path.
        raise ValueError('The release directory cannot contain its backup destination.')
    # Create a fresh owner-only staging directory; an existing name is an error rather than reused
    # state.
    staging.mkdir(mode=0o700)
    # Show progress immediately before source validation starts.
    print('Verifying transferred source before touching the running release.', flush=True)
    # Check the transferred hash, required files and safe paths, then extract the new source.
    extract_source(archive, staging, args.sha256)
    # Preserve the current deployment configuration byte for byte; never regenerate it.
    # Carry forward only the installed credentials/settings and trusted certificate from live source.
    for name in ('deploy.env', 'workspace-root.crt'):
        # Copy file contents and metadata to staging; never re-run credential generation during an
        # upgrade.
        shutil.copy2(release / name, staging / name)
    # Force the staged environment file back to owner-only readability/writability.
    (staging / 'deploy.env').chmod(0o600)
    # The unprivileged app probe reads this public certificate through a bind mount.
    # Make the non-secret root certificate readable by the unprivileged probe container.
    (staging / 'workspace-root.crt').chmod(0o644)
    # Compare Codex CLI pins only when a native worker is already installed.
    if WORKER_UNIT.exists():
        # Collect the old and new installer version strings for comparison.
        versions = []
        # Read the previous release and candidate release in the same order.
        for source in (release, staging):
            # Extract the explicit @openai/codex@VERSION pin from each worker installation script.
            match = re.search(r'@openai/codex@([0-9A-Za-z.-]+)', (source / 'deploy/install_worker.sh').read_text())
            # Record None when a pin cannot be determined; that uncertainty also blocks code-only
            # updating.
            versions.append(match.group(1) if match else None)
        # Require both recognized pins and exact agreement before touching the installed worker code.
        if None in versions or versions[0] != versions[1]:
            # A CLI runtime change needs the separate worker-install/upgrade procedure rather than
            # this file-only update.
            raise ValueError('This release changes the worker CLI installation. Follow the worker installer upgrade procedure before using a code-only update.')
    # Tag the candidate independently so building it cannot overwrite the running app's image tag.
    candidate = f'{args.project}-candidate:{stamp.lower()}'
    # Reserve an immutable-at-this-step rollback tag for the old application's image.
    rollback = f'{args.project}-rollback:{stamp.lower()}'
    # Keep the temporary image override beside the transferred archive, outside source being swapped.
    override = archive.parent / 'candidate-image.json'
    # Write a Compose-compatible JSON overlay that gives only the app service the candidate tag.
    override.write_text(json.dumps({'services': {'app': {'image': candidate}}}))
    # Explain that image construction happens before maintenance stops the live site.
    print('Building a separate candidate image while the existing app stays online.', flush=True)
    # Build the candidate app from staged source with the existing project and candidate-only image
    # override.
    run(compose(staging, args.project, 'build', 'app', override=override), cwd=staging)
    # Capture the currently running app container ID; no output means the app is not running.
    old_container = run(compose(release, args.project, 'ps', '-q', '--status', 'running', 'app'), capture=True).strip()
    # Capture the currently running HTTPS proxy ID for the same installed Compose project.
    old_proxy = run(compose(release, args.project, 'ps', '-q', '--status', 'running', 'proxy'), capture=True).strip()
    # Both services must be running before this routine assumes it can perform a normal upgrade.
    if not old_container or not old_proxy:
        # Reject a pre-existing outage; diagnose it before attempting a release replacement.
        raise RuntimeError('The current app and HTTPS proxy must be running. Diagnose their state before an upgrade.')
    # Inspect the old container's actual image ID, avoiding reliance on mutable tag names.
    old_image = run(['docker', 'inspect', '--format', '{{.Image}}', old_container], capture=True).strip()
    # Resolve the normal app tag that will point to the candidate only after backups succeed.
    target = application_image(staging, args.project)
    # Add a rollback tag to the old immutable image ID so later builds do not orphan it.
    run(['docker', 'image', 'tag', old_image, rollback])
    # Remember whether the worker was active; a stopped worker must remain stopped after success.
    worker_running = subprocess.run(['systemctl', 'is-active', '--quiet', 'research-worker']).returncode == 0
    # Find running pgAdmin containers belonging to this Compose project only.
    administrators = run(['docker', 'ps', '-q', '--filter', f'label=com.docker.compose.project={args.project}',
                          # Filter to the pgadmin service and split captured IDs so multiple viewer
                          # instances can be stopped/restored.
                          '--filter', 'label=com.docker.compose.service=pgadmin'], capture=True).split()
    # Track whether this attempt entered writer shutdown, which determines failure cleanup
    # obligations.
    stopped = False
    # Track whether both source-directory renames completed, for pre-migration source restoration.
    switched = False
    # Track whether migration execution began; after that, image-only rollback is unsafe.
    migrations_started = False
    # Track whether worker file replacement began and its saved program may need restoration.
    worker_updated = False
    # Track whether scheduled/browser writes might have resumed, affecting data-recovery advice.
    publication_started = False

    # Callback invoked only after a complete worker backup exists and just before worker changes
    # begin.
    def arm_worker_restore():
        # Refer to the enclosing upgrade's state variable rather than creating a callback-local
        # variable.
        nonlocal worker_updated
        # Arm pre-migration worker restoration for any subsequent failure.
        worker_updated = True

    # Everything after writer shutdown must take a deliberate recovery/maintenance path on failure.
    try:
        # Announce the queue check immediately, before it potentially prevents the update.
        print('Checking for active jobs and closing writers under the queue lock.', flush=True)
        # Acquire the job-table lock and reject active jobs before changing running-service state.
        with idle_lock(release, args.project):
            # Arm cleanup before the first stop command, since that command itself could partially
            # fail.
            stopped = True
            # Only stop the worker if it was observed running before maintenance.
            if worker_running:
                # Use noninteractive privileged systemd control so automation fails instead of hanging
                # at a password prompt.
                run(['sudo', '-n', 'systemctl', 'stop', 'research-worker'])
            # Skip viewer stopping when no pgAdmin instance was running.
            if administrators:
                # Stop every previously observed viewer container so SQL browsing cannot write during
                # backup.
                run(['docker', 'stop', *administrators])
            # Stop public ingress and app writers while the queue lock is still held.
            run(compose(release, args.project, 'stop', 'proxy', 'app'), cwd=release)
        # Create the owner-only backups parent if missing; recovery.sh creates the recovery point
        # beneath it.
        backup.parent.mkdir(mode=0o700, exist_ok=True)
        # The new helper's keep-stopped mode is compatible with the old Compose definition.
        # Use the new recovery helper against the current release/project to take a matched
        # database/file/config backup.
        run(['bash', staging / 'deploy/recovery.sh', 'save', backup, args.project], cwd=release,
            # Preserve the process environment but force the helper to keep app writers stopped after
            # the backup.
            env={**os.environ, 'WORKSPACE_BACKUP_KEEP_STOPPED': '1'})
        # Archive the complete prior release, including its configuration, inside the private matched
        # recovery point.
        run(['tar', '-C', release, '-czf', backup / 'source-before.tar.gz', '.'])
        # Retain the exact candidate source archive beside the old source for reproducible
        # diagnosis/recovery.
        shutil.copy2(archive, backup / 'source-after.tar.gz')
        # Record the Compose project, source digest and retained old-source path for this update.
        metadata = {'project': args.project, 'source_sha256': args.sha256, 'previous_source': str(previous),
                    # Also record current release, recovery path and rollback tag needed for manual
                    # recovery.
                    'release': str(release), 'backup': str(backup), 'rollback_image': rollback,
                    # Preserve exact previous image ID, normal target tag and original worker running
                    # state.
                    'previous_image_id': old_image, 'target_image': target, 'worker_was_running': worker_running,
                    # Record prior viewer IDs and the update stamp so services/state can be matched to
                    # this attempt.
                    'pgadmin_container_ids': administrators, 'updated_at': stamp}
        # Write a human-readable private update manifest into the backup directory.
        (backup / 'update.json').write_text(json.dumps(metadata, indent=2) + '\n')
        # Back up/refresh native worker code while writers remain stopped; the callback marks mutation
        # start.
        update_worker(staging, backup, release, before_install=arm_worker_restore)
        # Append checksums for extra update artifacts to the backup helper's existing checksum
        # manifest.
        with (backup / 'SHA256SUMS').open('a') as hashes:
            # Inspect recovery artifacts in stable filename order.
            for path in sorted(backup.iterdir()):
                # Hash only the newly added source, metadata and optional worker archive files here.
                if path.name in {'source-before.tar.gz', 'source-after.tar.gz', 'update.json', 'worker-program.tar'}:
                    # Write standard sha256sum format: digest, two spaces, relative filename and
                    # newline.
                    hashes.write(f'{checksum(path)}  {path.name}\n')
        # Check the complete manifest before any source-directory replacement or migration begins.
        run(['sha256sum', '--check', 'SHA256SUMS'], cwd=backup)
        # Move the current source aside under its timestamped previous-release name.
        release.rename(previous)
        # Move validated staging into the configured live release path.
        staging.rename(release)
        # Record that the two-step source swap finished, enabling precise pre-migration rollback.
        switched = True
        # Point the normal app image tag to the built candidate now that source/backups are ready.
        run(['docker', 'image', 'tag', candidate, target])
        # Announce the point where persistent database schema changes are about to begin.
        print('Applying immutable schema migrations with browser and worker writes stopped.', flush=True)
        # Disable the scheduler in maintenance containers/app starts while retaining other environment
        # settings.
        maintenance = {**os.environ, 'WORKSPACE_SCHEDULER': '0'}
        # Mark migration start before invoking it; even a failing command may have changed persistent
        # state.
        migrations_started = True
        # Run migrations in a named, separately cleaned one-off app container.
        run_maintenance(release, args.project, 'migrate',
                        # Invoke the management module's migrate command with scheduled checks
                        # disabled.
                        ['python', '-m', 'research_workspace.manage', 'migrate'], env=maintenance)
        # Older releases may lack valuation backfill; run it only when this source includes the
        # module.
        if (release / 'app/backend/features/valuation/backfill.py').is_file():
            # Use the same cleanup discipline for the optional structured-review backfill step.
            run_maintenance(release, args.project, 'backfill',
                            # Execute the valuation backfill module against the updated schema in
                            # maintenance mode.
                            ['python', '-m', 'research_workspace.features.valuation.backfill'], env=maintenance)
        # Prepare a temporary proxy override beside transfer artifacts, not inside the release.
        unpublished = archive.parent / 'unpublished-proxy.yaml'
        # Compose's !reset [] clears inherited proxy port publications while retaining internal
        # networking.
        unpublished.write_text('services:\n  proxy:\n    ports: !reset []\n')
        # Force-recreate only app, wait for its healthcheck, and leave database/dependencies
        # untouched.
        run(compose(release, args.project, 'up', '-d', '--no-deps', '--force-recreate', '--wait', 'app'),
            # Use the maintenance environment so the candidate app cannot schedule background writes
            # yet.
            cwd=release, env=maintenance)
        # Force-recreate only the proxy and wait for health before probing HTTPS internally.
        run(compose(release, args.project, 'up', '-d', '--no-deps', '--force-recreate', '--wait', 'proxy',
                    # Apply the no-published-ports overlay and maintenance environment to prevent
                    # premature public access.
                    override=unpublished), cwd=release, env=maintenance)
        # Run the internal HTTPS probe in a named app container with the scheduler disabled.
        run_maintenance(release, args.project, 'probe', ['python', '-c', _PRIVATE_HTTPS_PROBE], env=maintenance,
                        # Mount only the saved public root certificate, read-only, at the exact path
                        # used by the probe.
                        options=('-v', str(release / 'workspace-root.crt') + ':/tmp/workspace-root.crt:ro'))
        # Enabling the scheduler itself permits writes, even before a browser connects.
        # Mark publication before restarting with the normal scheduler setting: new writes can begin
        # immediately.
        publication_started = True
        # Persist this boundary beside the transfer so failures leave an explicit publication record.
        (archive.parent / 'publication.json').write_text(json.dumps({
            # Record that publication began and identify the matched pre-upgrade recovery point.
            'publication_started': True, 'backup': str(backup),
            # Explain why accepted post-publication work must be preserved before restoring older
            # data.
            'notice': 'The configured scheduler/public endpoint may accept new writes. Preserve current database state if later checks fail.'
        # Serialize the publication marker as readable JSON with a trailing newline.
        }, indent=2) + '\n')
        # Recreate the app with its normal installed environment, including the configured scheduler
        # setting.
        run(compose(release, args.project, 'up', '-d', '--no-deps', '--force-recreate', '--wait', 'app'), cwd=release)
        # Recreate the proxy without the temporary override, restoring its published HTTPS ports.
        run(compose(release, args.project, 'up', '-d', '--no-deps', '--force-recreate', '--wait', 'proxy'), cwd=release)
        # Verify the real hostname, trusted certificate and protected browser/API routes after
        # publication.
        origin = verify_https(release)
        # Restore viewer processes only when they were previously running and HTTPS checks passed.
        if administrators:
            # Start the same viewer container IDs recorded before maintenance.
            run(['docker', 'start', *administrators])
        # Restore worker execution only when the worker was previously active.
        if worker_running:
            # Start the worker using noninteractive privileged systemd control.
            run(['sudo', '-n', 'systemctl', 'start', 'research-worker'])
            # Require systemd to report the worker active; a failed start must not count as update
            # success.
            run(['systemctl', 'is-active', '--quiet', 'research-worker'])
        # Mark the result successful and attach the verified application URL.
        metadata.update(url=origin, success=True)
        # Write result.json where the host-side updater will fetch it after the guest command returns.
        (archive.parent / 'result.json').write_text(json.dumps(metadata, indent=2) + '\n')
        # Print the verified endpoint plus exact source and matched recovery paths for the operator.
        print(f'Update verified at {origin}. Prior source: {previous}. Matched backup: {backup}.', flush=True)
    # Catch interruptions as well as ordinary exceptions so stopped writers are handled consistently.
    except BaseException as failure:
        # Automatic old-code restoration is allowed only before migrations and with confirmed
        # maintenance cleanup.
        if stopped and not migrations_started and not isinstance(failure, MaintenanceCleanupError):
            # Attempt pre-migration recovery while retaining an outer fallback that can keep services
            # stopped.
            try:
                # If the complete source swap happened, undo it before bringing back old code.
                if switched:
                    # Move the failed candidate back to the staging path so it remains inspectable.
                    release.rename(staging)
                    # Put the previous source directory back at the installed release location.
                    previous.rename(release)
                    # Restore the normal image tag to the saved prior image.
                    run(['docker', 'image', 'tag', rollback, target])
                # Handle interruption between the first and second source rename, when only previous
                # exists.
                elif not release.exists() and previous.exists():
                    # Restore the old source path even though the full switched flag was never set.
                    previous.rename(release)
                # Restore native worker files only if replacement began and its complete backup is
                # available.
                if worker_updated and (backup / 'worker-program.tar').is_file():
                    # Extract the original program/unit at the filesystem root using saved permissions
                    # and noninteractive sudo.
                    run(['sudo', '-n', 'tar', '-C', '/', '--same-permissions', '-xf', backup / 'worker-program.tar'])
                    # Reload systemd so it uses the restored unit definition.
                    run(['sudo', '-n', 'systemctl', 'daemon-reload'])
                # Bring back app/proxy from the restored pre-migration release and wait for health.
                run(compose(release, args.project, 'up', '-d', '--no-deps', '--wait', 'app', 'proxy'), cwd=release)
                # Restore viewer state only for containers that had been active before the update.
                if administrators:
                    # Restart those recorded viewer containers.
                    run(['docker', 'start', *administrators])
                # Restore worker running state only when it had originally been active.
                if worker_running:
                    # Restart the old worker after its program/unit restoration.
                    run(['sudo', '-n', 'systemctl', 'start', 'research-worker'])
                # Record successful pre-migration recovery so the outer fallback does not stop the
                # restored site.
                stopped = False
                # Explain that the failed update recovered old code without a schema rollback.
                print('The update failed before migrations. The previous app and original worker state were restored.', file=sys.stderr)
            # If that recovery attempt itself fails, fall through to the conservative shutdown path.
            except Exception:
                # Tell the operator that automatic recovery is incomplete and maintenance must
                # continue.
                print('Automatic pre-migration recovery did not finish. Keep the installation in maintenance.', file=sys.stderr)
        # When shutdown obligations remain, stop possible writers before reporting the failure.
        if stopped:
            # Do not serve a partly migrated release or automatically replay an old worker.
            # Choose whichever source directory exists after a possibly interrupted swap for Compose
            # commands.
            current = release if release.exists() else previous
            # Begin the shutdown work list with app/proxy containers in that source directory.
            shutdown = [(compose(current, args.project, 'stop', 'proxy', 'app'), current)]
            # Include the worker only if it was originally running and could have been restarted.
            if worker_running:
                # Queue a privileged worker stop; None means no special subprocess working directory
                # is needed.
                shutdown.append((['sudo', '-n', 'systemctl', 'stop', 'research-worker'], None))
            # Visit all originally running viewer containers that may have been restarted before the
            # failure.
            for container in administrators:
                # Queue each viewer stop independently so one error does not prevent attempts on
                # others.
                shutdown.append((['docker', 'stop', container], None))
            # Assume all stops can succeed until a command returns failure or cannot complete.
            closed = True
            # Attempt every stop command and its associated working directory.
            for command, directory in shutdown:
                # Handle each process error locally so later writer-stop attempts still run.
                try:
                    # Bound each shutdown command to 45 seconds and retain the return code instead of
                    # raising on it.
                    status = subprocess.run([str(x) for x in command], cwd=directory, timeout=45)
                    # Keep closed true only if every completed stop command returned success.
                    closed = closed and status.returncode == 0
                # A launch error or timeout prevents confirming that all writers stopped.
                except (OSError, subprocess.TimeoutExpired):
                    # Remember that cleanup is uncertain while continuing the remaining stop attempts.
                    closed = False
            # Do not claim a consistent stopped state if any writer shutdown was unconfirmed.
            if not closed:
                # Report which kinds of writers the operator must inspect before treating the database
                # as idle.
                print('Stopping application writers could not be confirmed. Verify app, proxy, worker and pgAdmin state before treating the database as quiescent.', file=sys.stderr)
            # The special maintenance-container failure needs its own explicit uncertainty message.
            if isinstance(failure, MaintenanceCleanupError):
                # Warn that a one-off migration/lock/probe container also requires inspection.
                print('Maintenance-container termination is unconfirmed. Verify it before treating the database as quiescent.', file=sys.stderr)
            # After publication, the live database may contain work newer than the pre-upgrade backup.
            if publication_started:
                # Tell the operator to preserve/reconcile that work rather than blindly restore and
                # discard it.
                print('Update failed after publication began. The current database may contain new writes. Preserve and reconcile that current state; restoring the pre-update backup could discard accepted work.', file=sys.stderr)
            # Only claim maintenance shutdown when all recorded writers stopped and container cleanup
            # was verified.
            elif closed and not isinstance(failure, MaintenanceCleanupError):
                # State that the installation remains deliberately stopped for matched recovery.
                print('Update stopped during maintenance; application writers remain stopped.', file=sys.stderr)
            # Report exact recovery/source/image locations so the operator can restore a consistent
            # release.
            print(f'Backup: {backup}. Prior source: {previous if switched else release}. Preserved app image: {rollback}. '
                  # Explain that schema changes require matching data and source, not only an old
                  # Docker tag.
                  'A schema rollback requires matched source and data; do not swap only the image.', file=sys.stderr)
        # Re-raise the original failure so the outer CLI reports a non-successful update.
        raise


# Find Lima in precedence order: explicit option, this workspace's bundled runtime, then PATH.
def lima_executable(explicit=None):
    # An explicit --lima option overrides automatic runtime discovery.
    if explicit:
        # Expand a user-home abbreviation in that requested executable path.
        candidate = Path(explicit).expanduser()
        # Require a regular executable file before attempting to run the supplied program.
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            # Reject invalid --lima input with a precise operator-facing explanation.
            raise ValueError('The explicit --lima path must identify an executable limactl.')
        # Return the canonical absolute path for subsequent host-side invocations.
        return str(candidate.resolve())
    # Locate the runtime downloaded by this installation inside private deployment data.
    bundled = ROOT / 'data/deployment/runtime/lima/bin/limactl'
    # Use that bundled limactl only when it exists and is executable.
    if bundled.is_file() and os.access(bundled, os.X_OK):
        # Return the workspace runtime without requiring a shell PATH change.
        return str(bundled)
    # Otherwise search PATH for a system/user-installed Lima CLI.
    installed = shutil.which('limactl')
    # Accept a discovered executable path.
    if installed:
        # Return the PATH-selected Lima program.
        return installed
    # Fail before packaging/transferring source if no usable Lima CLI can be found.
    raise ValueError('Install Lima or supply --lima /absolute/path/to/limactl.')


# Mac-side entry: package source, transfer it to the guest, invoke the guest updater and record
# success.
def host_update(args):
    # Resolve the Lima executable using the user's override or discovery rules.
    executable = lima_executable(args.lima)
    # Validate both identifiers before interpolating them into Lima destinations or Compose
    # operations.
    if not NAME.fullmatch(args.vm) or not NAME.fullmatch(args.project):
        # Reject unsupported names early without touching the installed guest.
        raise ValueError('Use simple VM and Compose project names.')
    # Import the adjacent source allowlist/archiver only on the host path; guest mode does not need
    # it.
    import package_source
    # Choose a unique guest temporary directory so concurrent attempts cannot mix transferred files.
    remote = '/tmp/research-update-' + uuid.uuid4().hex
    # Create a host temporary directory whose files are automatically removed when this block exits.
    with tempfile.TemporaryDirectory(prefix='research-update-') as temp:
        # Set the host archive destination inside that private temporary directory.
        archive = Path(temp) / 'source.tar.gz'
        # Open the new archive in binary-write mode for the source packager.
        with archive.open('wb') as output:
            # Write the production source-only archive; local data and credentials are excluded by its
            # allowlist.
            package_source.write_archive(output)
        # Hash the completed archive and pass that digest separately to guest-side validation.
        digest = checksum(archive)
        # Create an owner-only transfer directory inside the guest; --workdir=/tmp avoids assuming
        # shared Mac paths.
        run([executable, 'shell', '--workdir=/tmp', args.vm, 'mkdir', '-m', '700', remote])
        # Copy the source archive using Lima's VM:path destination syntax.
        run([executable, 'copy', archive, f'{args.vm}:{remote}/source.tar.gz'])
        # Copy this updater separately so guest verification starts before any archive extraction is
        # trusted.
        run([executable, 'copy', Path(__file__).resolve(), f'{args.vm}:{remote}/update_vm.py'])
        # Run the transferred Python script inside the VM from /tmp.
        run([executable, 'shell', '--workdir=/tmp', args.vm, 'python3', remote + '/update_vm.py',
             # Select hidden guest mode and supply the guest archive path plus expected SHA-256.
             '--guest', '--archive', remote + '/source.tar.gz', '--sha256', digest,
             # Pass the existing guest release directory and Compose project, preserving their
             # installed data volumes.
             '--release-dir', args.release_dir, '--project', args.project])
        # Read result.json only after a successful guest exit; decode its verified update outcome in
        # memory.
        result = json.loads(run([executable, 'shell', '--workdir=/tmp', args.vm, 'cat', remote + '/result.json'], capture=True))
        # Locate the private host installation manifest used to remember the deployed runtime.
        manifest = ROOT / 'data/deployment/installation.json'
        # Only update an already existing installation record; this command does not invent bootstrap
        # state.
        if manifest.is_file():
            # Load existing manifest fields so unrelated installation metadata is preserved.
            installed = json.loads(manifest.read_text())
            # Require its VM name to match the updated VM before changing the record.
            if installed.get('vm') == args.vm:
                # Record the new source digest and the guest's complete success/recovery metadata.
                installed.update(source_sha256=digest, last_update=result)
                # Write through a sibling temporary file before replacing the manifest.
                temporary = manifest.with_suffix('.tmp')
                # Serialize the preserved/updated installation record as readable JSON.
                temporary.write_text(json.dumps(installed, indent=2) + '\n')
                # Set owner-only permissions before publishing that private manifest.
                temporary.chmod(0o600)
                # Atomically replace the old manifest with the completed temporary file.
                temporary.replace(manifest)
        # After success, ask the guest's Python to delete only this unique temporary transfer
        # directory.
        run([executable, 'shell', '--workdir=/tmp', args.vm, 'python3', '-c',
             # Pass the directory as argv[1], rather than interpolating it into executable Python
             # source. Failed attempts leave diagnostics intact.
             'import shutil,sys; shutil.rmtree(sys.argv[1])', remote])


# CLI entry point shared by the Mac packaging path and hidden Linux guest path.
def main():
    # Define a signal handler with the signum/frame signature required by signal.signal.
    def interrupted(signum, frame):
        # Turn SIGTERM into an exception so maintenance finally/except blocks run before exit.
        raise KeyboardInterrupt('Update interrupted; performing maintenance cleanup.')

    # Install that handler for termination requests; ordinary Ctrl-C already raises KeyboardInterrupt.
    signal.signal(signal.SIGTERM, interrupted)
    # Use the opening module description to explain the update command in --help.
    parser = argparse.ArgumentParser(description=__doc__)
    # Choose the Lima VM name; default to the installed research VM.
    parser.add_argument('--vm', default='research')
    # Choose the Compose project, whose name determines service/volume identity.
    parser.add_argument('--project', default='research')
    # Select the existing guest release directory; ~ is expanded later inside the guest.
    parser.add_argument('--release-dir', default='~/research-workspace', help='Existing guest release directory')
    # Allow an explicit limactl path when the runtime cannot be discovered automatically.
    parser.add_argument('--lima', help='Path to limactl when it is not on PATH')
    # Hide the internal guest-mode switch from normal help; it bypasses host packaging/transfer.
    parser.add_argument('--guest', action='store_true', help=argparse.SUPPRESS)
    # Hide the archive input, which the host normally supplies during guest execution.
    parser.add_argument('--archive', help=argparse.SUPPRESS)
    # Hide the expected archive digest used by guest-side transfer verification.
    parser.add_argument('--sha256', help=argparse.SUPPRESS)
    # Parse command-line options into an argparse namespace.
    args = parser.parse_args()
    # Translate anticipated validation/process failures into a concise nonzero CLI result.
    try:
        # Dispatch to the guest implementation only when its internal flag was explicitly supplied.
        if args.guest:
            # Require an archive path and exactly 64 lowercase hexadecimal SHA-256 characters for
            # guest mode.
            if not args.archive or not args.sha256 or not re.fullmatch('[a-f0-9]{64}', args.sha256):
                # Report a command-usage error before running guest mutations when required transfer
                # inputs are missing.
                parser.error('Guest mode requires a source archive and SHA-256.')
            # Run the locked Linux update procedure using the validated transfer arguments.
            guest_update(args)
        # Normal invocation from the Mac uses the host-side archive/copy procedure.
        else:
            # Package local source and invoke the guest updater through Lima.
            host_update(args)
    # Handle expected input, runtime, OS and failed-subprocess errors without printing a full
    # traceback.
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        # Exit with status 1 and the failure summary; cleanup/recovery details were emitted where
        # needed.
        parser.exit(1, f'Update did not complete: {error}\n')


# Importing the module defines helpers but never initiates an update.
if __name__ == '__main__':
    # Start the CLI workflow only when the file is executed directly.
    main()
