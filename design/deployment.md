# Deployment and operations

Start with the [deployment file map and reading guide](../deploy/README.md) for the complete inventory, what each script does and where to run it. This page is the operations overview; the linked runbooks supply installation, development and database-viewer procedures.

The [one-command pipeline design](runbooks/deployment-pipeline.md) selects GitHub Actions, Compose, 1Password, and later OpenTofu/Ansible. A local development launcher and Actions workflow are prepared for an existing Docker host. Fresh cloud provisioning, public DNS/HTTPS, native worker initialization and production release/recovery remain explicit next stages. Website deployment is independent of personal desktop sign-in.

The existing Lima setup is a headless application server. For a graphical macOS VM with Chrome, 1Password, Codex and development inside the guest, follow the [macOS DIY setup](runbooks/macos-vm.md) and [native Codex remote-access guide](runbooks/macos-remote-access.md). Its separate setup scripts are implemented; [verification](runbooks/macos-vm-verification.md) records the actual trial and pending manual checks. The [workstation design](runbooks/remote-workstation.md) explains the remaining migration and future hosting work.

The supported deployment is a private, single-operator installation. Compose runs one app process plus PostgreSQL 16. The app image contains the frontend, backend and financial contracts. Three named volumes persist the database, Hub files and valuation artifacts. The root [Dockerfile](../Dockerfile), [Compose file](../compose.yaml) and [build context allowlist](../.dockerignore) describe what ships.

For installation from downloads through a local Linux VM, HTTPS on a second machine and the independent signed-in Codex worker, follow the [detailed VM runbook](runbooks/local-vm.md). Its dedicated unprivileged Linux worker runs alongside the containers and submits durable stage results through the API.

For the installed Lima VM, use `python3 deploy/update_vm.py` from the Mac checkout to build, back up, migrate/backfill and verify a replacement release. The helper discovers this workspace's bundled Lima, preserves deployment credentials/volumes and leaves an inactive worker inactive. See the [development and update guide](runbooks/development.md) for entering the VM, an isolated development checkout, Remote SSH and matched recovery. The optional [pgAdmin viewer](runbooks/database-browser.md) provides read-only SQL access over a private connection.

**Settings → Use API billing** selects direct OpenAI API execution for new background jobs; off uses the worker's signed-in Codex allowance. The flag is stored in PostgreSQL, while its API key is configured separately on the worker. Follow the [agent billing runbook](runbooks/agent-billing.md); updates do not supply a key, activate credits, start a stopped worker or perform a paid model call.

## Fresh installation

Run from the folder containing `compose.yaml`. Build from the **whole Cohilo repository**, including `app/frontend`, `app/backend` and the root Python entry point. The backend feature folders contain all required schemas and workflow resources.

```sh
python3 deploy/create_env.py
docker compose --env-file deploy.env up --build -d --wait
docker compose --env-file deploy.env ps
curl --fail http://127.0.0.1:8790/health/ready
```

The setup utility creates a mode-0600 credential file and refuses to overwrite an existing one. Its default local development configuration sets `WORKSPACE_LOCAL_DEVELOPMENT=1`, so [the local Dashboard](http://127.0.0.1:8790/dashboard/) opens without browser credentials. Database and worker credentials are still generated separately. Keep the credential file in a private backup. Compose publishes only the app at `127.0.0.1:8790`. The database role used by FastAPI owns the workspace database and has no PostgreSQL superuser, role-creation or database-creation rights.

| Configuration | Meaning |
| --- | --- |
| `WORKSPACE_PORT` | Host-side app port, default 8790. The loopback origin follows it automatically. |
| `WORKSPACE_ORIGIN` | Exact browser origin, including a nonstandard port. An address outside loopback requires HTTPS. Hosted mode also requires a workspace password. |
| `WORKSPACE_LOCAL_DEVELOPMENT` | Set to `1` for local development without browser sign-in, including a private LAN test on a phone or tablet. It ignores an existing browser password without removing it. Backend default is `0`; the fresh local setup utility selects `1`. Host/origin validation and worker token authentication remain active. |
| `WORKSPACE_USER`, `WORKSPACE_PASSWORD` | Shared operator credential when local development mode is off. Browser and private API requests use HTTP Basic authentication. The default user is `research`. |
| `POSTGRES_ADMIN_PASSWORD`, `POSTGRES_PASSWORD` | Separate database bootstrap-admin and application-role credentials for Compose. Database initialization runs once on a fresh volume. Rotating a database password requires changing the PostgreSQL role and its stored configuration together. |
| `DATABASE_URL` | For a native or separately managed FastAPI deployment, a PostgreSQL connection string targeting a dedicated database whose owner can apply migrations. Compose supplies the DSN and libpq password internally. |
| `WORKSPACE_FILE_ROOT`, `WORKSPACE_VALUATION_ROOT` | Native storage paths, defaulting to `data/files` and `data/valuation`. The valuation path contains the writable `StockValution/` tree. Workflow resources ship in `app/backend/features/valuation`. |
| `WORKSPACE_LOCAL_PGDATA` | Optional managed macOS PostgreSQL directory, defaulting to `data/postgres`. It must be owner-only. |
| `WORKSPACE_SCHEDULER` | Set to `0` to disable automatic dashboard checks during maintenance. A manual refresh remains available. |

To enable sign-in for a new hosted installation, run `python3 deploy/create_env.py --require-login`. For an existing local installation, set `WORKSPACE_LOCAL_DEVELOPMENT=1` in its existing `deploy.env` and recreate only the app (`docker compose --env-file deploy.env up -d --no-deps app`, including the same Compose overlays used at installation). Keep database passwords and the worker token intact. To restore hosted sign-in, set `WORKSPACE_LOCAL_DEVELOPMENT=0` and supply `WORKSPACE_PASSWORD`, then recreate the app. The local setting is intended for development on trusted devices; use hosted mode for a public deployment.

For private HTTPS hosting, put a TLS reverse proxy on the host in front of the loopback app port, set `WORKSPACE_ORIGIN` to its public HTTPS origin, and recreate the app. The proxy must preserve the public Host, Authorization and Origin headers. Keep the database on the private network. Use one app replica. The supported background stage worker runs under a dedicated Linux service account with its own Codex sign-in and private execution workspace. The VM runbook installs and supervises it. Desktop conversation dispatch and connected browser inspection remain separate optional integrations. Manual prompts and saved-file review remain available when worker mode is not configured.

## Cut over existing data

1. Back up the standalone stores and workbooks and stop their writers, including any dashboard timer. Record the source paths and feature-specific counts. Start with empty destination stores.
2. Apply migrations. The app does this during startup. For a hosted cutover, bring up the database by itself and run migrations before starting the UI.
3. Import each source from an explicit path. Import valuation files before its private state. Imports preserve original data. A detected historical conflict needs reconciliation with the saved source. When retrying, use the same source snapshot.
4. Compare IDs, counts, sample originals and dates, then open each populated tab. Switch browser and chat tools together so future writes go to the new deployment. Keep the original sources with the backup.

For Compose, define the following shell convenience function from the repository folder. Later examples use it. On a fresh destination `dc up -d --wait db` and `dc run --rm -T --no-deps app python -m research_workspace.manage migrate` create the schema.

```sh
dc() { docker compose --env-file deploy.env "$@"; }
```

Mount only the source being imported, read-only. For SQLite sources, mount their **directory** so the main database and any accompanying WAL are available together. The app's container user (UID 10001) needs read access to the mounted copy. The example below imports the selected board snapshot.

```sh
dc run --rm -T --no-deps -v "/absolute/path/to/board-backup:/imports:ro" app \
  python -m research_workspace.manage import dashboard /imports/board.sqlite3
```

| Import name | Source to select | Verify |
| --- | --- | --- |
| `dashboard` | Dashboard SQLite file | Monitor order, observations, notice acknowledgements and original response digest. |
| `hub` | Complete Hub library directory | Original, reviewed and latest revisions; open an attachment and check its bytes. |
| `valuation-files` | Original directory mounted with basename `StockValution` | Retained file paths, request ID and a historical report or missing-coverage record. |
| `valuation-state` | EvaluationTool's private workspace SQLite file | Conversation ordering, delivery state and saved settings. |
| `portfolio` | Exported portfolio snapshot JSON | Fingerprint, holdings, currencies, issues and planning years. Original workbook stays in the operator's archive. |
| `trading` | Complete `.trading-data` directory | Trades, rules, journal revisions, chart evidence and extraction provenance. |

Native imports use `python -m research_workspace.manage import FEATURE PATH` with the same environment as the server. The first managed Mac launch imports the recognized local stores automatically. A Portfolio draft saved only in browser local storage follows the [portable draft workflow](stories/portfolio.md). For deployed chat commands, use `python -m research_workspace.data_cli` from the app environment. [Per-feature import guarantees](data-model.md)

## Back up and restore

Coordinate **one recovery point** across PostgreSQL and both file trees. Stop background and manual writers, including external CLIs and financial workflows. Preserve the matching application source or image version, credential configuration, and the original Portfolio and Trading workbooks separately. Keep backups private. The following commands assume the `dc` function above and a local shell.

```sh
umask 077
backup_dir="backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup_dir"
dc stop app
dc exec -T db pg_dump -U workspace -d workspace -Fc --no-owner --no-acl > "$backup_dir/workspace.dump" &&
  dc run --rm -T --no-deps app tar -C /var/lib/research/files -cf - . > "$backup_dir/hub-files.tar" &&
  dc run --rm -T --no-deps app tar -C /var/lib/research/valuation/StockValution -cf - . > "$backup_dir/valuations.tar" &&
  dc up -d --wait app
```

If a backup step fails, keep its partial files separate, correct the failure and take a complete new backup before resuming writes. Test restoration periodically. Restore into a **fresh Compose project with fresh volumes**. Choose an unused host port and retain the same release and credentials. Define a separate function so each command targets the recovery installation. Set `backup_dir` to the chosen complete backup.

```sh
recover() { WORKSPACE_SCHEDULER=0 WORKSPACE_PORT=8791 WORKSPACE_ORIGIN=http://127.0.0.1:8791 docker compose --env-file deploy.env -p research-recovery "$@"; }
recover up -d --wait db
recover exec -T db pg_restore -U workspace -d workspace --no-owner --no-acl --exit-on-error --single-transaction < "$backup_dir/workspace.dump" &&
  recover run --rm -T --no-deps app tar --no-same-owner -C /var/lib/research/files -xf - < "$backup_dir/hub-files.tar" &&
  recover run --rm -T --no-deps app tar --no-same-owner -C /var/lib/research/valuation/StockValution -xf - < "$backup_dir/valuations.tar" &&
  recover up --build -d --wait app
```

Start the recovery installation with automatic source checks disabled when restoring an active monitoring board for inspection. Confirm the health response, compare an original attachment and financial artifact with their saved SHA-256, open an exact-revision Hub pin, and verify a Portfolio draft or trading revision. Once verified, use the recovered installation or switch the private proxy to it. Keep the previous deployment and its volumes until cutover is accepted.

## Release verification

Install the development requirements from the [desktop setup](../README.md#desktop-setup), install frontend dependencies with the frozen lockfile, and configure a **disposable** PostgreSQL server that permits database creation. Install Chromium with `(cd app/frontend && pnpm exec playwright-core install chromium)` or set `CHROMIUM_PATH` to an existing compatible Chrome/Chromium executable. From the Chat root run:

```sh
.venv/bin/python deploy/verify.py
```

Export `WORKSPACE_TEST_DSN` for that test server before running the command. The verifier creates and removes a random test database. It checks frontend formatting, TypeScript and bundle build, client and browser behavior, source-screen regressions, the saved API contract, financial schemas/fixtures and all feature and workspace Python suites. Private workbook reconciliation checks run when the local source fixture exists. Use `python -m research_workspace.openapi` when deliberately changing the HTTP contract. [Verifier](../deploy/verify.py) · [CI workflow](../.github/workflows/verify.yml)

For an upgrade, take the matched backup, stage the new image against a recovered copy, verify readiness and the affected user stories, then deploy the same release to the live installation. Published SQL migrations are immutable and applied under one transaction lock. If an upgrade must be rolled back after a schema change, restore the matching pre-upgrade database and files with the prior image. `docker compose down` retains named volumes. Keep backups on a separate durable destination before retiring a host.
