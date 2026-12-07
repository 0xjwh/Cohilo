# Inspect workspace data in pgAdmin

pgAdmin opens the live PostgreSQL tables in a separate browser window. Use it to inspect saved research, filter rows, run SELECT queries and explore table relationships. The optional Compose overlay connects to the existing `db` service and publishes its own page only on guest loopback. The five workspace tabs keep their existing HTTPS URLs. [Storage inventory](../data-model.md) · [Compose overlay](../../deploy/compose.admin.yaml)

## Enable the viewer on the VM

Run from the installed release in the **Linux VM** after the workspace has started and applied its migrations. Use the same Compose project name as the application. These commands use `research`, the default in the [VM runbook](local-vm.md).

```sh
cd ~/research-workspace
python3 deploy/setup_database_browser.py --project research
admin_compose() {
  docker compose --env-file deploy.env -p research -f compose.yaml -f deploy/compose.https.yaml -f deploy/compose.admin.yaml "$@"
}
admin_compose config --quiet
admin_compose up -d --no-deps --wait pgadmin
```

The setup command generates a pgAdmin web password and a separate PostgreSQL reader password. It prints the path to the owner-only `login.txt` record. It installs a single saved server, **Cohilo (read only)**, with the `workspace_reader` database identity. Repeating setup reuses the saved credentials. PostgreSQL receives a SCRAM verifier from psql. The administrator and application-owner credentials stay out of the pgAdmin container. [Provisioning helper](../../deploy/setup_database_browser.py) · [Server registration](../../deploy/pgadmin-servers.json)

The overlay pins the official pgAdmin 9.19.0 multi-platform image by digest. The publisher lists Linux ARM64 and AMD64. It runs as the image’s unprivileged user, without Linux capabilities, and listens on port 8080 inside the container. Its configuration and user storage persist in the `pgadmin_config` volume. [Image manifest](https://hub.docker.com/layers/dpage/pgadmin4/9.19.0/images/sha256-be4b61e4b356d06108b0f2ca802e797914073226b547e4224d5ab834348a3fe8) · [pgAdmin container documentation](https://www.pgadmin.org/docs/pgadmin4/9.19/container_deployment.html)

## Open the browser on the Mac

In a **Mac terminal** with Lima on PATH, use the SSH configuration for this VM. The tunnel binds only the Mac’s loopback interface. Leave it running while browsing. If another process already occupies local port 5050, choose a free port on the left of `-L` and use it in the browser URL. [Lima SSH configuration](https://lima-vm.io/docs/usage/ssh/)

```sh
ssh_config=$(limactl ls --format='{{.SSHConfigFile}}' research)
ssh -NT -F "$ssh_config" -o ControlPath=none -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:5050:127.0.0.1:5050 lima-research
```

In a **second Mac terminal** from the workspace root, copy the web login record privately. Its contents are intended for the operator’s password manager. The database passfile stays on the guest.

```sh
umask 077
mkdir -p data/deployment/client
login_copy=$(mktemp data/deployment/client/.pgadmin-login.XXXXXX)
limactl shell --workdir=/tmp research sh -ec \
  'cat "$HOME/.local/share/research-workspace/research/database-browser/login.txt"' > "$login_copy" && mv "$login_copy" data/deployment/client/pgadmin-login.txt
```

Open **http://127.0.0.1:5050/** on the Mac and sign in with the email and password in the record. Under **Servers → Cohilo (read only) → Databases → workspace → Schemas**, expand `public`, `dashboard` or `trading`. Right-click a table and choose **View/Edit Data → First 100 Rows**. PostgreSQL enforces the reader’s permissions. The web account administers its own pgAdmin settings.

## Query and check access

From the `workspace` database, open **Tools → Query Tool**. The first query checks the connected role, its session default, and actual table privileges. Expect `workspace_reader`, `on`, `true`, `false`.

```sql
SELECT current_user, current_setting('default_transaction_read_only'),
       has_table_privilege(current_user, 'public.hub_revisions', 'SELECT') AS can_read,
       has_table_privilege(current_user, 'public.hub_revisions', 'UPDATE') AS can_update;
```

List every migrated valuation review, including those awaiting their first saved revision. A null latest revision means there are no saved decisions for that record. Open `valuation_review_revisions.document` to inspect a saved decision, `valuation_stage_documents` for its stage inputs and outputs, and `valuation_run_requests` for saved run requests. Original attachments, report PDFs and evidence archives remain in their respective file volumes. [Review migration](../../app/backend/migrations/070_valuation_reviews.sql)

```sql
SELECT r.record_id, max(v.revision) AS latest_revision
FROM public.valuation_review_records AS r
LEFT JOIN public.valuation_review_revisions AS v USING (record_id)
GROUP BY r.record_id
ORDER BY r.record_id;
```

The reader has schema usage and SELECT access to the application’s tables and sequences. Default privileges cover future tables, sequences and schemas created by the migration owner `workspace`. Workspace writes, upgrades and restores still go through the application, migration and recovery tooling. [PostgreSQL default privileges](https://www.postgresql.org/docs/16/sql-alterdefaultprivileges.html) · [Deployment and recovery](../deployment.md)

## Stop, back up or restore

Close the SSH tunnel with Ctrl+C. In the guest run `admin_compose stop pgadmin` to stop the viewer. Keep its named volume and its private credential directory, `~/.local/share/research-workspace/research/database-browser/`. The directory is mode 0700. Docker bind-mounts two individually readable secret files from inside it for UID 5050. pgAdmin copies the reader passfile to its user storage with mode 0600 on first startup. [pgAdmin entrypoint](https://github.com/pgadmin-org/pgadmin4/blob/REL-9_19/pkg/docker/entrypoint.sh)

The existing workspace backup covers application data. To preserve pgAdmin preferences, saved SQL history and its current web login, back up the stopped viewer’s volume and its matching private directory together in encrypted storage. Keep backups of personal query history as private as the data. For a fresh restoration, start the recovered application, provision the reader against the restored database, and initialize a fresh pgAdmin volume. The application dump omits global roles and access grants, so run the provisioning helper again even if the web login files were restored. Opening the viewer needs no new Caddy route, LAN port or PostgreSQL host port.
