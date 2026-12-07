# pgAdmin server registration, field by field

[`pgadmin-servers.json`](pgadmin-servers.json) registers the workspace database in the optional pgAdmin viewer. JSON does not support comments, so explanations live here to keep the imported file valid. The file contains connection metadata, not passwords. [`compose.admin.yaml`](compose.admin.yaml) mounts it read-only at `/pgadmin4/servers.json`.

| Field | What it does |
| --- | --- |
| `Servers` | Top-level object containing the connections that pgAdmin imports. |
| `Servers.1` | Identifier for this server entry in the import document. It is not a database ID or network port. |
| `Name` | Human-readable label shown in the pgAdmin browser: `Cohilo (read only)`. The label itself does not enforce permissions. |
| `Group` | Places the connection in the pgAdmin browser group named `Servers`. |
| `Host` | Connects to `db`, the PostgreSQL service name on the internal Compose network. It does not refer to the operator's laptop. |
| `Port` | Uses PostgreSQL's container port, `5432`. The base Compose file does not publish that port on the host. |
| `MaintenanceDB` | Opens the initial connection against the `workspace` database. |
| `Username` | Signs in as `workspace_reader`. The setup helper creates this role and grants read access to the workspace tables. PostgreSQL permissions, rather than the display name, enforce the read restriction. |
| `DBRestriction` | Limits the databases displayed for this server connection to `workspace`. This is a viewer setting; it is not a replacement for database permissions. |
| `ConnectionParameters` | Additional PostgreSQL/libpq connection options applied to this server entry. |
| `ConnectionParameters.sslmode` | `prefer` requests TLS if the database supports it and otherwise permits a non-TLS connection. It does not require or verify TLS. This connection stays on the private container network. Browser-to-pgAdmin access is a separate connection secured by the documented private SSH tunnel. |
| `ConnectionParameters.passfile` | `.pgpass` selects the reader password file in pgAdmin's user storage. The image startup process copies the file supplied through `PGPASS_FILE` into that storage with private permissions. Its contents are generated separately and never included in this JSON. |

The roles and files are prepared by [`setup_database_browser.py`](setup_database_browser.py). Follow the [database-browser runbook](../design/runbooks/database-browser.md) for provisioning, the SSH tunnel, the separate web login, and SQL checks that confirm read-only database privileges. Changing this seed JSON is not a password rotation and does not by itself update a PostgreSQL role.
