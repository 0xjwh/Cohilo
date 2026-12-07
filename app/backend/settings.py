"""Deployment configuration. Provider credential files are owned by the valuation workflow."""

# Compute a stable deployment identity without incorporating password values.
import hashlib
# Serialize the identity's ordered components consistently before hashing them.
import json
# Read the environment variables set by Compose or the native launcher.
import os
# Define a typed configuration record and hide secrets from its generated repr.
from dataclasses import dataclass, field
# Resolve storage and frontend locations into absolute filesystem paths.
from pathlib import Path
# Parse the browser origin into its scheme, hostname, credentials, path and suffixes.
from urllib.parse import urlsplit

# Parse PostgreSQL URI or keyword DSN formats using libpq's connection-string rules.
from psycopg.conninfo import conninfo_to_dict

# Shared source-layout defaults; ROOT is imported for module-level compatibility.
from .paths import DATA, FRONTEND, ROOT
# Let the valuation feature own its environment override and storage-root convention.
from .features.valuation.paths import default_data_root


# frozen=True prevents ordinary reassignment after creation; validation runs at creation.
@dataclass(frozen=True)
# One validated configuration object is shared by the application's components.
class Settings:
    # PostgreSQL connection string; repr=False avoids displaying embedded credentials.
    dsn: str = field(repr=False)
    # Exact scheme/host/optional port browsers use to reach this deployment.
    origin: str
    # Base directory for original attachments and other shared persistent files.
    file_root: Path
    # Valuation storage base, containing the writable StockValution artifact tree.
    valuation_root: Path
    # Directory containing the built frontend HTML, JavaScript, and styles.
    frontend: Path
    # Optional browser HTTP Basic password, hidden from object representations.
    password: str = field(default="", repr=False)
    # Browser HTTP Basic username; it is independent of the database's username.
    username: str = "research"
    # Enable periodic Dashboard source checks unless disabled for maintenance/recovery.
    scheduler: bool = True
    # Independent worker API secret, also omitted from object representations.
    runner_token: str = field(default="", repr=False)
    # How long a claimed job lease lasts before another worker may recover it.
    job_lease_seconds: int = 120
    # Maximum running-job duration, expressed in seconds (default 30 minutes).
    job_timeout_seconds: int = 1800
    # Maximum time a queued job may wait, in seconds (default one hour).
    job_queue_timeout_seconds: int = 3600
    # Explicit development mode can bypass browser sign-in; the default keeps it off.
    local_development: bool = False

    # Expose a derived path as an attribute rather than a method call.
    @property
    # Hub storage lives under the shared file root in its own subdirectory.
    def hub_root(self):
        # Join paths without creating any directory or reading its contents.
        return self.file_root / "hub"

    # Compute a deployment fingerprint when the identity property is accessed.
    @property
    def identity(self):
        # Parse the DSN, but select only connection-location fields below.
        connection = conninfo_to_dict(self.dsn)
        # Keep a stable order and omit passwords from the identity input.
        locations = [connection.get(key) for key in ("host", "port", "dbname", "user")]
        # Include the two persistent storage roots and browser origin so deployments
        # with the same database host but different storage/origins remain distinct.
        locations.extend((str(self.file_root), str(self.valuation_root), self.origin))
        # JSON gives a stable ordered representation; SHA-256 returns a compact ID.
        return hashlib.sha256(json.dumps(locations).encode()).hexdigest()

    # dataclass calls this hook after populating fields, including from_env's values.
    def __post_init__(self):
        # Split the configured browser origin so each part can be checked explicitly.
        uri = urlsplit(self.origin)
        # Accept only HTTP(S) with a host and no embedded credentials, path, query,
        # or fragment; an origin identifies the server rather than a particular page.
        if (uri.scheme not in {"http", "https"} or not uri.hostname or uri.username or uri.password
                or uri.path or uri.query or uri.fragment):
            # Reject malformed origins before the server uses them for request checks.
            raise ValueError("WORKSPACE_ORIGIN must be a single origin without a path.")
        # The named IPv4/IPv6 loopback origins may use plain HTTP for local access.
        if uri.hostname not in {"127.0.0.1", "localhost", "::1"}:
            # Remote origins always require HTTPS; they also require a browser
            # password unless explicit local-development mode bypasses browser login.
            if uri.scheme != "https" or (not self.password and not self.local_development):
                # Fail closed when remote origin/login configuration is incomplete.
                raise ValueError("A remote workspace requires HTTPS and WORKSPACE_PASSWORD.")
        # An empty token means no worker secret; any provided token must be long ASCII.
        if self.runner_token and (len(self.runner_token) < 32 or not self.runner_token.isascii()):
            # Reject short/unusable tokens rather than weakening worker authentication.
            raise ValueError("WORKSPACE_RUNNER_TOKEN must be an ASCII secret of at least 32 characters.")
        # Apply identical positive-integer validation to all job timing settings.
        for value in (self.job_lease_seconds, self.job_timeout_seconds, self.job_queue_timeout_seconds):
            # Python bool subclasses int, so explicitly reject True and False too.
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                # Zero/negative/non-integer timeouts would break scheduling semantics.
                raise ValueError("Job timeouts must be positive integer seconds.")
        # A configured database is mandatory; no implicit alternate store is selected.
        if not self.dsn:
            # Tell the operator which environment variable needs to be supplied.
            raise ValueError("Set DATABASE_URL to the workspace PostgreSQL database.")

    # Bind this factory to the class, allowing subclasses to construct their own type.
    @classmethod
    def from_env(cls):
        # Construct the dataclass from environment values; __post_init__ validates it.
        return cls(
            # Native deployments supply the DSN; Compose injects it for the app service.
            dsn=os.getenv("DATABASE_URL", ""),
            # Default to local loopback and normalize a conventional trailing slash.
            origin=os.getenv("WORKSPACE_ORIGIN", "http://127.0.0.1:8790").rstrip("/"),
            # Use an explicit persistent-files override or the repository's data/files.
            file_root=Path(os.getenv("WORKSPACE_FILE_ROOT", DATA / "files")).resolve(),
            # Respect valuation-owned path rules and WORKSPACE_VALUATION_ROOT.
            valuation_root=default_data_root(),
            # Serve the packaged frontend dist unless an alternative build is selected.
            frontend=Path(os.getenv("WORKSPACE_FRONTEND_DIST", FRONTEND / "dist")).resolve(),
            # Missing password remains empty; remote-mode validation decides if allowed.
            password=os.getenv("WORKSPACE_PASSWORD", ""),
            # Keep the operator username configurable independently of all secrets.
            username=os.getenv("WORKSPACE_USER", "research"),
            # Only the exact string "1" opts in to development without browser sign-in.
            local_development=os.getenv("WORKSPACE_LOCAL_DEVELOPMENT", "0") == "1",
            # Scheduling is on by default; use "0" during recovery/maintenance.
            scheduler=os.getenv("WORKSPACE_SCHEDULER", "1") == "1",
            # Worker authentication remains separate from browser sign-in configuration.
            runner_token=os.getenv("WORKSPACE_RUNNER_TOKEN", ""),
            # Convert strings to integer seconds; malformed strings raise ValueError.
            job_lease_seconds=int(os.getenv("WORKSPACE_JOB_LEASE_SECONDS", "120")),
            # Default running-job timeout is 1,800 seconds, or 30 minutes.
            job_timeout_seconds=int(os.getenv("WORKSPACE_JOB_TIMEOUT_SECONDS", "1800")),
            # Default waiting-job timeout is 3,600 seconds, or one hour.
            job_queue_timeout_seconds=int(os.getenv("WORKSPACE_JOB_QUEUE_TIMEOUT_SECONDS", "3600")),
        )
