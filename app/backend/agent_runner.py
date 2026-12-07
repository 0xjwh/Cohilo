"""Remote stage worker. Run with python -m research_workspace.agent_runner --help."""

# Deployment/runtime boundary: deploy/install_worker.sh and research-worker.service
# arrange this long-running process under a dedicated signed-in service account.
# This module does not create a VM, desktop session, database or application server.
# It polls the app's internal agent-job API and runs one isolated stage at a time.
# Each immutable job chooses signed-in Codex or the direct OpenAI Responses API.
#
# Credentials have separate roles: WORKSPACE_RUNNER_TOKEN authenticates this parent
# process to the API; a claimed attempt_token authorizes one job attempt; the service
# account's Codex sign-in authorizes the CLI. Agent child environments omit worker,
# database and provider secrets, and agent tools receive a restricted filesystem view.
#
# Recovery is file based. Private attempt.json records, result.zip files and checksums
# survive service restarts. Pending callbacks are retried before new work is claimed;
# acknowledged results leave receipts, while rejected/failed attempts retain evidence.
# Do not delete the private work directory during an upgrade with unfinished callbacks.
# A desktop browser/password manager belongs in the interactive workstation account,
# separate from this service account and its unattended execution workspace.

import argparse
import base64
import binascii
import ctypes
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import http.client
import ipaddress
import json
import logging
import logging.handlers
import math
import os
from pathlib import Path
import re
import select
import selectors
import shutil
import signal
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote, urlsplit

from .agent_archives import MAX_ARCHIVE_BYTES, pack_directory, safe_relative_path, unpack_archive
from .agent_api import ApiConfig, ApiFailure, DEFAULT_MODEL, run_api
from .paths import ROOT


# Service logger; main() attaches a bounded rotating file handler in the private root.
LOG = logging.getLogger("research_workspace.agent_runner")
# Worker/attempt identifiers are bounded plain names suitable for private spool paths.
ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
# Job IDs also admit ticker punctuation; callback routes percent-encode that punctuation.
JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.=^-]{0,127}\Z")
# Base64 expands ZIP bytes by about 4/3; allow another 1 MiB for JSON and job metadata.
MAX_RESPONSE = 4 * ((MAX_ARCHIVE_BYTES + 2) // 3) + 1024 * 1024
# These callback statuses mean the attempt no longer owns a deliverable backend job.
STALE = {404, 409, 410}
# Terminal local receipts are archived and no longer retain the attempt secret.
TERMINAL = {"accepted", "rejected"}


# Represent an API failure using only its HTTP status, never response bodies that
# could contain credentials or private stage data. None means transport failure.
class APIError(Exception):
    # Retain the status for retry decisions and construct an operator-safe message.
    def __init__(self, status):
        self.status = status
        super().__init__(f"Runner API returned HTTP {status}." if status else "Runner API is unreachable.")

    # Retry network failures, server errors, timeouts and rate limiting. Other status
    # codes require rejection handling or operator intervention instead of blind retries.
    @property
    def retryable(self):
        return self.status is None or self.status >= 500 or self.status in {408, 429}


# Authenticated worker-to-backend HTTP boundary. The long-lived bearer token
# authorizes worker endpoints; each job also supplies its own attempt token.
class Client:
    # Require a bare API origin and a printable token. Plain HTTP is allowed only on
    # loopback; remote HTTPS verifies hostname and certificates using the system trust
    # store or --ca-file. Credentials are held in the parent process, not job files.
    def __init__(self, origin, token, ca_file=None):
        url = urlsplit(origin)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                or url.password is not None or url.query or url.fragment or url.path not in {"", "/"}):
            raise ValueError("Supply the backend origin without a path, query or credentials.")
        try:
            local = ipaddress.ip_address(url.hostname).is_loopback
        except ValueError:
            local = url.hostname.lower() == "localhost"
        if url.scheme == "http" and not local:
            raise ValueError("Remote runner connections require HTTPS.")
        if not token or not token.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise ValueError("A valid runner bearer token is required.")
        self.origin = f"{url.scheme}://{url.netloc}"
        self.host, self.port = url.hostname, url.port
        self.context = ssl.create_default_context(cafile=ca_file) if url.scheme == "https" else None
        self.token = token

    # POST JSON to /internal/agent-jobs without following redirects, bound the response
    # size before parsing it, and always close the connection. HTTP errors retain only
    # the status; socket/protocol errors become retryable APIError(None).
    def post(self, route, body, *, timeout=15):
        if self.context:
            connection = http.client.HTTPSConnection(self.host, self.port, context=self.context, timeout=timeout)
        else:
            connection = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            connection.request("POST", "/internal/agent-jobs/" + route,
                               body=json.dumps(body, separators=(",", ":")).encode(),
                               headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                raise APIError(response.status)
            raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError("Runner API response exceeds its size limit.")
            value = json.loads(raw) if raw else {}
            if not isinstance(value, dict):
                raise ValueError("Invalid runner API response.")
            return value
        except (OSError, http.client.HTTPException) as error:
            raise APIError(None) from error
        finally:
            connection.close()


# Create an owner-only state directory or validate that an existing one is an
# ordinary directory owned by this account with exactly 0700 permissions. Parent
# directories created by parents=True still follow the process umask.
def private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("The runner work directory must be owner-only (mode 0700).")


# Persist attempt metadata, prompts, or result archives by writing a sibling
# temporary file, syncing its contents, renaming it atomically, and syncing the
# parent directory. This makes restart recovery depend on durable files rather
# than partially written JSON/ZIP data; failed staging files are removed.
def atomic_file(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        scratch = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            scratch.unlink(missing_ok=True)
            raise
    try:
        os.replace(scratch, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        scratch.unlink(missing_ok=True)


# One durable job attempt, separate from any transient subprocess. attempt.json
# is the recovery record; terminal records discard the per-attempt secret.
class Attempt:
    # Associate the attempt directory with its current in-memory state. Construction
    # alone writes nothing; save() publishes state transitions.
    def __init__(self, directory, state):
        self.directory, self.state = directory, state

    # Merge new fields, persist the complete state atomically, then replace the
    # in-memory version. Accepted/rejected receipts remove attempt_token because
    # callbacks are no longer authorized or needed for those completed attempts.
    def save(self, phase, **values):
        updated = {**self.state, **values, "phase": phase}
        if phase in TERMINAL:
            updated.pop("attempt_token", None)
        atomic_file(self.directory / "attempt.json", json.dumps(updated).encode())
        self.state = updated

    # Supply the attempt ID and attempt-specific secret for heartbeat and callbacks;
    # the Client adds the independent worker bearer token in the HTTP header.
    def auth(self):
        return {key: self.state[key] for key in ("attempt_id", "attempt_token")}

    # Encode the job identifier as one URL path component before appending an action,
    # so ticker punctuation cannot change the endpoint path structure.
    def route(self, action):
        return f"{quote(self.state['id'], safe='')}/{action}"


# Maintain the backend lease concurrently with agent execution, archive work,
# and local writes. The monotonic deadline limits elapsed runtime independently
# of subsequent wall-clock changes; losing the lease stops local execution.
class Lease:
    """Supervise the agent while requests, ZIP validation and local file writes run."""

    # Record the initial lease expiry/deadline and prepare a daemon heartbeat thread.
    # The thread starts only when entering this object as a context manager.
    def __init__(self, client, attempt, shutdown, deadline):
        self.client, self.attempt, self.shutdown = client, attempt, shutdown
        self.seconds = attempt.state["lease_seconds"]
        self.deadline = deadline
        self.expires = time.monotonic() + self.seconds
        self.finished = threading.Event()
        self.problem = None
        self.thread = threading.Thread(target=self._heartbeat, daemon=True)

    # Renew at most every 30 seconds and at roughly one-third of the lease duration.
    # Transient failures do not extend the local expiry; denied/invalid heartbeats
    # record a permanent problem for the foreground check() to report.
    def _heartbeat(self):
        interval = min(30, self.seconds / 3)
        while not self.finished.wait(interval):
            try:
                self.client.post(self.attempt.route("heartbeat"), self.attempt.auth(),
                                 timeout=min(5, max(0.2, self.seconds / 4)))
            except APIError as error:
                if not error.retryable:
                    self.problem = "Backend revoked the lease or denied the heartbeat."
                    return
            except ValueError:
                self.problem = "Backend returned an invalid heartbeat."
                return
            else:
                self.expires = time.monotonic() + self.seconds

    # Fail the current job on shutdown, elapsed execution deadline, revoked lease,
    # or renewal expiry. Callers use these safe summaries in failure callbacks.
    def check(self):
        if self.shutdown.is_set():
            raise JobFailure("Runner shut down during execution.")
        if time.monotonic() >= self.deadline:
            raise JobFailure("Job exceeded its execution deadline.")
        if self.problem or time.monotonic() >= self.expires:
            raise JobFailure(self.problem or "Could not renew the job lease in time.")

    # Start lease renewal before running work and return the lease for repeated checks.
    def __enter__(self):
        self.thread.start()
        return self

    # Signal the heartbeat thread to finish and join it before leaving job processing,
    # so no renewal continues after the attempt moves to callback handling.
    def __exit__(self, *exc):
        self.finished.set()
        self.thread.join()


# Separate intentional, operator-safe job failure descriptions from arbitrary
# exceptions whose text might disclose private paths, tokens, or source content.
class JobFailure(Exception):
    """Only operator-safe summaries belong in backend failure callbacks."""


# Locate the signed-in Codex CLI and build its noninteractive stage command.
# Execution ignores user config/rules, uses an ephemeral session, denies approval
# prompts, and enables web search only when explicitly requested. The filesystem
# profile placeholder is replaced for each isolated job by execute(). Installing
# and signing in as the dedicated service account is the operator setup step.
def codex_command(web_search=False):
    binary = shutil.which("codex")
    if not binary:
        for path in ("/Applications/Codex.app/Contents/Resources/codex",
                     "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"):
            if os.access(path, os.X_OK):
                binary = path
                break
    if not binary:
        raise ValueError("Install and sign in to the Codex CLI, or configure --command-json.")
    flags = ["--search"] if web_search else ["-c", 'web_search="disabled"']
    return [binary, "--no-daemon", "-a", "never", *flags, "exec", "--ignore-user-config", "--ignore-rules",
            "--ephemeral", "--skip-git-repo-check", "-C", "{workspace}",
            "-c", 'cli_auth_credentials_store="file"', "-c", 'forced_login_method="chatgpt"',
            "-c", 'model_provider="openai"', "-c", 'default_permissions="research_stage"',
            "-c", "{filesystem_profile}",
            "-c", 'shell_environment_policy.inherit="none"', "-"]


def verify_codex_account_auth():
    """Reject a wrong cache before Codex's forced-mode check can clear that cache."""
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
    try:
        if home.is_symlink():
            raise ValueError("Linked authentication directory.")
        directory = home.stat()
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
                or directory.st_mode & 0o077):
            raise ValueError("Authentication directory is not private.")
        descriptor = os.open(home / "auth.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                    or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077
                    or not 1 <= metadata.st_size <= 1024 * 1024):
                raise ValueError("Invalid authentication file.")
            raw = stream.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("Authentication file is too large.")
            saved = json.loads(raw)
        if not isinstance(saved, dict) or saved.get("auth_mode") not in {None, "chatgpt"}:
            raise ValueError("Wrong authentication mode.")
        if any(saved.get(key) for key in ("OPENAI_API_KEY", "personal_access_token", "agent_identity",
                                         "bedrock_api_key", "bedrock_access_keys")):
            raise ValueError("Unexpected credential type.")
        tokens = saved.get("tokens")
        if not isinstance(tokens, dict) or not all(isinstance(tokens.get(key), str) and tokens[key].strip()
                                                  for key in ("access_token", "refresh_token", "id_token")):
            raise ValueError("Missing account credentials.")
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        raise JobFailure("Codex account access is unavailable or its saved authentication mode is incorrect. Sign in with ChatGPT as the worker account; no API fallback was attempted.") from None


# Build the Codex filesystem permission table: allow the selected workspace to
# be written, deny the account home/auth/private spool, and allow minimal runtime
# reads plus the actual CLI/sandbox helper packages. This constrains agent tool
# commands; the parent runner separately retains its API credentials.
def stage_filesystem(workspace, private_root, binary=None, secret_paths=()):
    # The model's command sandbox gets one writable subtree. Explicit denials
    # also cover systems that include temporary directories in :minimal.
    home = Path.home().resolve()
    auth = Path(os.environ.get("CODEX_HOME", home / ".codex")).resolve()
    permissions = {":minimal": "read"}
    if binary:
        executable = Path(binary).resolve()
        permissions[str(executable)] = "read"
        # npm puts the native sandbox helper in an architecture-specific package
        # beside its JS launcher. On a VM the install can reside outside /usr.
        scope = next((p for p in executable.parents if p.name == "@openai" and p.parent.name == "node_modules"), None)
        if scope:
            for package in scope.iterdir():
                if re.fullmatch(r"codex(?:-(?:linux|darwin)-(?:arm64|x64))?", package.name) and package.is_dir():
                    permissions[str(package.resolve())] = "read"
    permissions.update({str(home): "deny", str(auth): "deny", "/etc/research-worker": "deny",
                        str(private_root.resolve()): "deny",
                        str(workspace.resolve()): "write"})
    permissions.update({str(Path(path).resolve()): "deny" for path in secret_paths if path is not None})
    table = ", ".join(json.dumps(k, ensure_ascii=False) + "=" + json.dumps(v) for k, v in permissions.items())
    return "permissions.research_stage.filesystem={" + table + "}"


# On Linux make the parent process nondumpable before reading its bearer token.
# This restricts same-UID subprocess access to /proc credentials, memory and file
# descriptors. Failure aborts startup; other operating systems skip this Linux call.
def protect_runner_process():
    if sys.platform.startswith("linux"):
        # PR_SET_DUMPABLE protects this process's /proc/pid/environ, memory
        # and descriptors from other unprivileged processes with the same UID.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(4, 0, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "Cannot protect the worker process credentials.")


# Pass only the explicit runtime/auth-location allowlist to the supervisor and
# agent, excluding the configured token variable even if its name overlaps that
# list. Database/provider/API secrets are not inherited through the environment.
def child_environment(token_env):
    allowed = {"HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "CODEX_HOME", "SYSTEMROOT"}
    return {key: value for key, value in os.environ.items() if key in allowed and key != token_env}


# Watch a subprocess exit without releasing its PID yet. Linux/POSIX waitid or
# macOS kqueue keeps the process-group leader identity reserved while cleanup
# kills descendants, avoiding a saved/reused PID being mistaken for an old job.
@contextmanager
def exited_without_reaping(pid):
    if hasattr(os, "waitid"):
        yield lambda: os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
        return
    # CPython on macOS exposes the process-exit notification through kqueue.
    with closing(select.kqueue()) as events:
        try:
            events.control([select.kevent(pid, filter=select.KQ_FILTER_PROC,
                                          flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                          fflags=select.KQ_NOTE_EXIT)], 0, 0)
        except ProcessLookupError:
            yield lambda: True
        else:
            yield lambda: bool(events.control([], 1, 0))


# Run the agent in a fresh process group while monitoring a control pipe from
# the parent worker. Parent shutdown/crash closes that pipe, triggering group
# cleanup; normal exit also cleans up descendants before reaping the leader.
# This is an internal entry point, not a second independently polling worker.
def supervise(workspace, prompt, command):
    """A private control pipe closes even on worker SIGKILL. Never recover a process by its saved PID."""
    with open(prompt, "rb") as instructions, selectors.DefaultSelector() as control:
        control.register(sys.stdin.fileno(), selectors.EVENT_READ)
        with subprocess.Popen(command, cwd=workspace, stdin=instructions, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, start_new_session=True) as process:
            exited_normally = False
            try:
                # Keep the group leader's PID reserved while cleaning up its descendants.
                with exited_without_reaping(process.pid) as exited:
                    while not (exited_normally := exited()):
                        if control.select(0.15):
                            break
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    # macOS may return EPERM for an empty group with a zombie leader.
                    if not exited_normally:
                        raise
                code = process.wait()
    return code if code >= 0 else 128 - code


# Replace documented argv placeholders, then launch the private supervisor with
# the filtered environment. Repeatedly check the lease while waiting; any failure
# closes the control pipe so the supervisor stops the process group. Nonzero
# agent exit becomes a safe JobFailure. No shell interprets these argv values.
def execute(command, workspace, prompt, job_dir, private_root, token_env, lease, *, secret_paths=()):
    replacements = {"{workspace}": str(workspace), "{prompt_file}": str(prompt), "{job_dir}": str(job_dir)}
    args = []
    for arg in command:
        if arg == "{filesystem_profile}":
            args.append(stage_filesystem(workspace, private_root, command[0], secret_paths))
            continue
        for key, value in replacements.items():
            arg = arg.replace(key, value)
        args.append(arg)
    supervisor = [sys.executable, "-m", "research_workspace.agent_runner", "--supervise",
                  str(workspace), str(prompt), *args]
    with subprocess.Popen(supervisor, cwd=ROOT, env=child_environment(token_env), stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True) as guard:
        try:
            while True:
                lease.check()
                try:
                    code = guard.wait(timeout=0.15)
                    break
                except subprocess.TimeoutExpired:
                    pass
        finally:
            guard.stdin.close()
        if code:
            raise JobFailure(f"Agent process exited with status {code}.")


# Hold a nonblocking advisory lock for the entire worker lifetime. One work
# directory must not have two live pollers rewriting the same recovery records;
# opening the lock refuses symlinks and context exit releases the descriptor.
@contextmanager
def single_worker(root):
    private_directory(root)
    fd = os.open(root / "worker.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("This runner work directory is already in use.") from None
        yield


# Own the durable claim -> run -> result/fail -> accepted/rejected state machine.
# Completed receipts live in history; unfinished callbacks are retried before a
# new claim. Restart recovery never resumes a process using a recorded PID.
class Runner:
    # Validate the worker ID and namespace spool/history directories by API origin
    # and worker ID. This separates different configured workers sharing a parent
    # work directory without storing their bearer tokens in the namespace.
    def __init__(self, client, worker, directory, command, token_env, shutdown, *, api_config=None):
        if not ID.fullmatch(worker):
            raise ValueError("Worker ID must contain 1–128 letters, digits, hyphens or underscores.")
        self.client, self.worker, self.command = client, worker, command
        self.token_env, self.shutdown = token_env, shutdown
        # A supplied config marks the standard dual-mode adapter, even before an
        # API key is configured. Legacy/custom commands are Codex-mode-only.
        self.api_config = api_config
        identity = hashlib.sha256((client.origin + "\n" + worker).encode()).hexdigest()[:24]
        self.spool = directory / ("attempts-" + identity)
        private_directory(self.spool)
        self.history = self.spool / "history"
        private_directory(self.history)

    # Move a terminal attempt into history. Only a result durably accepted by the
    # backend permits deletion of its large workspace/archive/prompt; failed or stale
    # attempts keep evidence for inspection. The small final receipt remains.
    def archive(self, attempt):
        destination = self.history / attempt.state["attempt_id"]
        attempt.directory.rename(destination)
        if attempt.state.get("outcome") == "result":
            # The server has durably accepted the archive. Retain a small receipt.
            shutil.rmtree(destination / "workspace", ignore_errors=True)
            (destination / "result.zip").unlink(missing_ok=True)
            (destination / "prompt.txt").unlink(missing_ok=True)

    # Recover the oldest available unfinished attempt before accepting new work.
    # A restarted running attempt with a durable result.zip can deliver that result;
    # without one it reports interruption. Already-terminal records are archived.
    # The old agent is never rerun merely because callback delivery was interrupted.
    def pending(self):
        for path in sorted(self.spool.glob("*/attempt.json")):
            state = json.loads(path.read_bytes())
            attempt = Attempt(path.parent, state)
            if state["phase"] in TERMINAL:
                self.archive(attempt)
                continue
            if state["phase"] == "running":
                if (path.parent / "result.zip").is_file():
                    attempt.save("result")
                else:
                    attempt.save("fail", error="Runner restarted before the job produced a durable result.")
            return attempt
        return None

    # Deliver the saved result bytes (verifying size/checksum) or safe failure text
    # using both authentication levels. Transient failure leaves the attempt pending;
    # stale/revoked jobs become retained rejected receipts. Authentication errors
    # stop the worker, and invalid result responses are converted to fail callbacks.
    # Successful acknowledgement is persisted before local cleanup.
    def callback(self, attempt):
        phase = attempt.state["phase"]
        body = attempt.auth()
        if phase == "result":
            result = attempt.directory / "result.zip"
            if result.is_symlink() or not result.is_file() or result.stat().st_size > MAX_ARCHIVE_BYTES:
                attempt.save("fail", error="Durable output archive is missing or invalid.")
                return self.callback(attempt)
            raw = result.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if attempt.state.get("result_sha256", digest) != digest:
                attempt.save("fail", error="Durable output archive no longer matches its saved checksum.")
                return self.callback(attempt)
            body["archive_base64"] = base64.b64encode(raw).decode()
        else:
            body["error"] = attempt.state["error"]
        try:
            self.client.post(attempt.route(phase), body, timeout=30)
        except APIError as error:
            if error.retryable:
                LOG.warning("Callback pending for attempt %s.", attempt.state["attempt_id"])
                return False
            if error.status in {401, 403}:
                raise
            if error.status in STALE:
                attempt.save("rejected", http_status=error.status)
                self.archive(attempt)
                LOG.warning("Attempt %s rejected (HTTP %d); retained for inspection.",
                            attempt.state["attempt_id"], error.status)
                return True
            if phase == "result" and error.status in {400, 413, 422}:
                attempt.save("fail", error=f"Backend rejected the result archive (HTTP {error.status}).")
                return self.callback(attempt)
            raise
        attempt.save("accepted", outcome=phase)
        self.archive(attempt)
        LOG.info("Backend accepted %s callback for attempt %s.", phase, attempt.state["attempt_id"])
        return True

    # Validate identifiers and lease/deadline data, persist the new running attempt,
    # and unpack the bounded input bundle into its own workspace. Execute the agent
    # under heartbeat supervision, require input.json/output.json, and durably save
    # a bounded output ZIP plus checksum before delivering it. Expected processing
    # failures become safe fail records, retaining local evidence for recovery.
    def run_claim(self, response):
        job = response["job"]
        for field, pattern in (("id", JOB_ID), ("attempt_id", ID)):
            if not isinstance(job.get(field), str) or not pattern.fullmatch(job[field]):
                raise ValueError("Backend returned an invalid job identifier.")
        token = job.get("attempt_token")
        if not isinstance(token, str) or not 0 < len(token) <= 4096:
            raise ValueError("Backend returned an invalid attempt token.")
        if (self.history / job["attempt_id"]).exists():
            raise ValueError("Backend returned a previously completed attempt.")
        directory = self.spool / job["attempt_id"]
        directory.mkdir(mode=0o700)
        billing_mode = job.get("billing_mode", "codex")
        attempt = Attempt(directory, {**{field: job[field] for field in ("id", "attempt_id", "attempt_token")},
                                      "billing_mode": billing_mode})
        attempt.save("running")
        LOG.info("Claimed job %s, attempt %s.", job["id"], job["attempt_id"])
        try:
            if billing_mode not in {"codex", "api"}:
                raise JobFailure("The job specifies an unsupported billing mode; no agent was started.")
            if billing_mode == "api" and self.api_config is None:
                raise JobFailure("This legacy/custom worker cannot run API-billed jobs; no agent was started.")
            seconds = job["lease_seconds"]
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
                raise ValueError("Invalid lease.")
            deadline = datetime.fromisoformat(job["deadline"])
            if deadline.tzinfo is None:
                raise ValueError("Missing deadline timezone.")
            until = time.monotonic() + (deadline - datetime.now(timezone.utc)).total_seconds()
            attempt.state["lease_seconds"] = seconds
            with Lease(self.client, attempt, self.shutdown, until) as lease:
                workspace = directory / "workspace"
                unpack_archive(base64.b64decode(response["bundle_base64"], validate=True), workspace)
                job_dir = workspace / safe_relative_path(job["work_path"])
                if not job_dir.is_dir():
                    raise JobFailure("Bundle does not contain the requested working directory.")
                prompt = directory / "prompt.txt"
                if not isinstance(response.get("prompt"), str):
                    raise JobFailure("Backend did not supply a stage prompt.")
                atomic_file(prompt, response["prompt"].encode())
                lease.check()
                if billing_mode == "api":
                    run_api(workspace, job_dir, response["prompt"], lease,
                            key_file=self.api_config.key_file, model=self.api_config.model,
                            web_search=self.api_config.web_search)
                else:
                    if self.api_config is not None:
                        verify_codex_account_auth()
                    execute(self.command, workspace, prompt, job_dir, self.spool.parent, self.token_env, lease,
                            secret_paths=(self.api_config.key_file,) if self.api_config is not None else ())
                lease.check()
                if not all((job_dir / name).is_file() for name in ("input.json", "output.json")):
                    raise JobFailure("Agent did not produce both input.json and output.json.")
                raw = pack_directory(job_dir, exclude={"request.json"})
                lease.check()
                atomic_file(directory / "result.zip", raw)
                attempt.save("result", result_sha256=hashlib.sha256(raw).hexdigest())
        except (JobFailure, ApiFailure) as error:
            attempt.save("fail", error=str(error))
        except (ValueError, KeyError, TypeError, OSError, binascii.Error, OverflowError):
            attempt.save("fail", error="Cannot process this job bundle, its command or its output files.")
        return self.callback(attempt)

    # Retry one existing callback first; only when none remains ask for a new job.
    # A valid empty queue counts as a successful poll; a claimed job is processed
    # synchronously, so this runner executes at most one job at a time.
    def step(self):
        attempt = self.pending()
        if attempt is not None:
            return self.callback(attempt)
        response = self.client.post("claim", {"worker_id": self.worker,
                                             "billing_modes": ["codex", "api"] if self.api_config is not None else ["codex"]},
                                    timeout=30)
        if "job" not in response:
            raise ValueError("Backend returned an invalid claim.")
        return True if response["job"] is None else self.run_claim(response)


# Parse service/CLI configuration, protect credentials, select the Codex adapter
# or an explicit argv command, and take the exclusive work-directory lock. Install
# SIGINT/SIGTERM handlers for orderly lease/process shutdown, write bounded rotating
# logs, and poll/retry until shutdown. --once returns 75 for pending delivery and 0
# for a completed poll; configuration/authentication failures exit nonzero.
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Backend API origin")
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--work-dir", type=Path, required=True, help="Private local attempt and callback storage")
    parser.add_argument("--token-env", default="WORKSPACE_RUNNER_TOKEN", help="Name of the bearer token variable")
    parser.add_argument("--ca-file", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--adapter", choices=("codex",), default="codex")
    mode.add_argument("--command-json", help="JSON argv, with optional {prompt_file}, {workspace} and {job_dir}")
    parser.add_argument("--web-search", action="store_true", help="Enable hosted web search where the stage permits it")
    parser.add_argument("--api-key-file", type=Path,
                        default=os.environ.get("WORKSPACE_OPENAI_API_KEY_FILE", "/etc/research-worker/openai-api-key"),
                        help="Private OpenAI API key file; never pass the key itself")
    parser.add_argument("--api-model", default=os.environ.get("WORKSPACE_OPENAI_MODEL", DEFAULT_MODEL),
                        help="Model for the direct Responses API adapter")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=5)
    args = parser.parse_args(argv)
    try:
        if not math.isfinite(args.poll_seconds) or args.poll_seconds <= 0:
            raise ValueError("--poll-seconds must be positive.")
        protect_runner_process()
        client = Client(args.url, os.environ.get(args.token_env, ""), args.ca_file)
        command = json.loads(args.command_json) if args.command_json is not None else codex_command(args.web_search)
        if not isinstance(command, list) or not command or not all(isinstance(arg, str) for arg in command) or not command[0]:
            raise ValueError("--command-json must be a JSON array of strings beginning with an executable.")
        root = args.work_dir.expanduser().absolute()
        shutdown = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: shutdown.set())
        with single_worker(root):
            handler = logging.handlers.RotatingFileHandler(root / "runner.log", maxBytes=64 * 1024, backupCount=1)
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            LOG.addHandler(handler)
            LOG.setLevel(logging.INFO)
            try:
                api_config = None if args.command_json is not None else ApiConfig(
                    key_file=args.api_key_file, model=args.api_model, web_search=args.web_search)
                runner = Runner(client, args.worker_id, root, command, args.token_env, shutdown, api_config=api_config)
                while not shutdown.is_set():
                    try:
                        delivered = runner.step()
                    except APIError as error:
                        if not error.retryable:
                            raise
                        LOG.warning("Backend temporarily unavailable; will retry.")
                        delivered = False
                    if args.once:
                        return 0 if delivered else 75
                    shutdown.wait(args.poll_seconds)
            finally:
                LOG.removeHandler(handler)
                handler.close()
    except (OSError, ValueError, APIError) as error:
        parser.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["--supervise"]:
        raise SystemExit(supervise(sys.argv[2], sys.argv[3], sys.argv[4:]))
    raise SystemExit(main())
