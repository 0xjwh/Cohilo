# Develop the application and update the local VM

This guide documents the **currently implemented Mac-to-VM release workflow**. The requested next direction is to make a graphical VM the primary development computer; see the [remote workstation gap and migration plan](remote-workstation.md). Its desktop setup and VM-native publishing command are not implemented yet. The guest development option in section 6 is useful groundwork but does not itself complete that transition.

In the current release workflow, the Mac checkout is the editable source. The `research` VM contains a transferred release, an application image built from that release, PostgreSQL, file volumes, the HTTPS proxy, and a separately installed worker. Editing a file on the Mac does not automatically change the VM. The VM has no shared host-directory mount. This separation lets you review and test a change before replacing the running release.

Use this guide after the [initial VM setup](local-vm.md). Commands labelled **Mac** run in macOS Terminal; commands labelled **VM** run after entering Linux. The live installation currently uses `https://crescent.local:8443`; a new installation uses its own `WORKSPACE_TLS_HOST`. Leave existing credentials, database volumes and source evidence in place.

## 1. Choose where to edit

For the existing Mac-to-VM workflow, the source is `/Users/jiaweihuo/Downloads/Cohilo`. Once the workstation transition is accepted, its guest development checkout becomes the primary source location. The source layout in either checkout is:

| Change | Location |
| --- | --- |
| Feature screens | `app/frontend/src/features/<feature>/` |
| Shared client code | `app/frontend/src/shared/` |
| HTTP endpoints and domain logic | `app/backend/features/<feature>/` |
| Durable agent delivery | `app/backend/jobs/`, `app/backend/agent_runner.py` |
| SQL schema migrations | A new numbered file in `app/backend/migrations/` |
| Expected behavior | `design/stories/` |
| Deployment setup | `deploy/`, root `Dockerfile` and `compose.yaml` |

The frontend uses React/TypeScript plus retained feature controls bundled with **esbuild**. The build script is `app/frontend/scripts/build.mjs`. There is no Vite development server or configured hot-reload frontend command. Run the existing build after changing client code, then reload the browser. A change to the API contract also needs regenerated OpenAPI and TypeScript declarations.

For the direct Lima commands later in this guide, this Mac has a bundled verified Lima distribution rather than a global Homebrew install. In each new **Mac** terminal, add its binary directory once:

```sh
export PATH="/Users/jiaweihuo/Downloads/Cohilo/data/deployment/runtime/lima/bin:$PATH"
```

A different installation can use its own verified Lima path or Homebrew's normal shell setup. The update helper itself finds this workspace's bundled executable automatically.

## 2. Check a change before deployment

**Mac**, from the checkout:

```sh
cd /Users/jiaweihuo/Downloads/Cohilo
.venv/bin/python -m research_workspace.openapi --check
cd app/frontend
pnpm run format:check
pnpm run api:check
pnpm run build
pnpm test
cd ../..
```

Run relevant backend tests as well. Tests that use PostgreSQL need a disposable database selected by `WORKSPACE_TEST_DSN`; never point that variable at the live `research` database. The complete release gate is `WORKSPACE_TEST_DSN='<disposable connection>' .venv/bin/python deploy/verify.py`. The database account for this gate must be allowed to create/drop test databases. It also requires frontend dependencies and Chromium as described in the [deployment guide](../deployment.md#release-verification).

If you deliberately changed HTTP request/response models, regenerate rather than ignoring drift:

```sh
.venv/bin/python -m research_workspace.openapi
cd app/frontend
pnpm run api:generate
pnpm run build
pnpm test
cd ../..
```

The candidate Docker image also runs the existing frontend build and tests. Its build is useful validation, but does not replace the database and behavior tests above.

## 3. Update the existing VM in one command

First finish or explicitly cancel queued/running valuation jobs. Keep the laptop awake and connected to power. Close direct database writers and standalone CLIs that modify this deployment. The updater briefly takes the browser offline while backing up and applying migrations. It preserves an inactive/disabled worker; an update never starts a previously stopped agent merely because its files changed.

**Mac**:

```sh
cd /Users/jiaweihuo/Downloads/Cohilo
python3 deploy/update_vm.py
```

The command expects the existing VM `research`, Compose project `research`, and guest release `~/research-workspace`. For a different installation:

```sh
python3 deploy/update_vm.py \
  --vm research \
  --project research \
  --release-dir '~/research-workspace' \
  --lima /absolute/path/to/lima/bin/limactl
```

The helper selects an explicit `--lima` first, then this workspace’s bundled `data/deployment/runtime/lima/bin/limactl`, then `limactl` on `PATH`. This keeps the existing VM on its tested Lima distribution unless you deliberately select another one. Start a stopped VM first with `LIMA_SSH_PORT_FORWARDER=true limactl start research`. The updater deliberately refuses to bootstrap an absent application or replace its credentials.

The command performs these steps:

1. Packages only release source and build inputs. It excludes live data, `.env` files, installed dependencies, Git metadata and provider sign-in caches.
2. Transfers the archive to a private temporary guest directory. Takes a nonblocking per-project Linux file lock under `~/.local/state/research-workspace/updates/`, held through the complete guest update and recovery. A concurrent update of the same project stops immediately. Compares the archive SHA-256 against the Mac value and rejects unsafe paths, duplicate entries, links and unexpected runtime/private files before extracting anything.
3. Extracts into a **separate private staging directory**. Copies existing `deploy.env` and the public `workspace-root.crt` byte for byte. Builds a separately tagged candidate image while the old application continues serving.
4. Checks the existing application and proxy are running. Retains the exact old application image under a rollback tag.
5. Starts a short-lived maintenance container that locks `agent_jobs` then `agent_job_attempts` in that order. It rejects the update if any job remains queued/running. With zero active jobs and claims blocked, it stops the native worker if running, any running project pgAdmin container, and the browser proxy/app. It releases the queue lock after writers stop. Lock acquisition and its idle lifetime are bounded. Every maintenance container has a unique name; cleanup forcibly removes it and confirms its absence, including after interruption. Unconfirmed removal leaves the installation in maintenance for inspection.
6. Runs the matched recovery backup with automatic restart disabled. PostgreSQL, Hub files, valuation files, TLS data, credentials and an existing worker spool are included. It also saves the old source, incoming source, worker program/unit, old image ID/tag and update metadata. Checks all saved hashes.
7. Completes and reads the worker program/unit backup in a temporary file, then atomically publishes `worker-program.tar` before changing the first worker file. An incomplete archive is never used for automatic worker recovery. Updates installed worker Python files without reinstalling apt packages, npm or Codex and without touching its environment file, account sign-in or spool. A locally customized service unit is retained. A change to the pinned Codex version requires the separate installer upgrade procedure and is rejected before downtime.
8. Renames the old release to a dated sibling and moves verified source into the original release path. The parent directory stays private. Named Docker volumes retain the same Compose project identities.
9. Runs immutable SQL migrations, then the idempotent Valuation review backfill when that module exists in the release. It never repeats the original Hub/Portfolio/Trading imports or resets a volume. The scheduler and browser remain stopped during migration/backfill; their named containers are removed and checked after each command.
10. Starts the candidate app with its scheduler disabled and the proxy with **no published ports**. A temporary probe container on the private Docker network checks `/health/ready`, `/api/status` and `/valuation/` over HTTPS. It uses the configured hostname for TLS verification and the HTTP Host header, and pins the existing public CA. Configured browser authentication is used internally without printing its secret. These checks cannot expose a temporary host port through Lima forwarding.
11. Records the publication boundary before enabling the configured scheduler, then recreates the app and normal public proxy. Repeats authenticated, CA-verified HTTPS checks from the guest. From this boundary onward, the database may accept new work; failure requires preserving that current state as explained below.
12. Restarts only the worker/pgAdmin processes that were running before the update. An inactive worker remains inactive. Reports the backup and previous-source paths. Updates the Mac's private installation manifest only after success.

The command retains the old source and backup; it does not automatically delete them or prune images. Plan disk space for these recovery points. The success message proves the checked routes and TLS connection work from inside the VM. Open the real browser afterward, inspect a saved record, and verify another client when remote access matters. It does not claim that a live agent task ran.

## 4. Inspect the running release

**Mac**:

```sh
limactl shell --workdir=/tmp research
```

**VM**:

```sh
cd ~/research-workspace
dc() { docker compose --env-file deploy.env -p research -f compose.yaml -f deploy/compose.https.yaml "$@"; }
dc ps
dc logs --tail=80 app
sudo systemctl status research-worker --no-pager
```

The installed worker is separate from the app container. Its program lives under `/opt/research-worker`, its provider sign-in and spool under `/var/lib/research-worker`, and its private connection settings under `/etc/research-worker`. Editing the Mac worker module therefore needs the update command above; rebuilding only the web container does not update that native program.

Do not print `deploy.env`, `/etc/research-worker/environment`, provider auth files or attempt-spool metadata into shared chats. Routine health checks do not need those values. Use `exit` to leave the VM shell.

## 5. If an update fails

Before maintenance, the old application remains online. An archive, build, configuration or busy-queue failure makes no live source/data change. Staged source and a candidate image may remain for inspection.

After writers stop but **before migrations begin**, the updater attempts to restore the old source/image/worker program and the prior running state. A backup failure is reported; an incomplete backup is not a recovery point. If recovery itself fails, the command leaves writers stopped and prints the retained paths.

Once migration starts, the updater does **not** automatically roll back schema or resume an old worker. A schema transaction may have succeeded even if a later backfill, startup or HTTPS check failed. Treat the database and source as one release. Keep writers stopped while reviewing the exact failed phase. Do not run `docker compose down --volumes`, recreate credentials or reimport the original data to repair an update.

Private qualification completes before the updater enables the scheduler or publishes the proxy. If a later check fails **after publication begins**, the configured scheduler or users may already have written new data. The updater requests shutdown and reports any unconfirmed cleanup. Preserve a new matched backup of this current state once writers are confirmed stopped, then repair the release or reconcile those writes before restoring an earlier backup. The pre-update backup alone cannot provide a lossless rollback after this point. The failed transfer directory retains `publication.json` identifying that boundary; the failure message states this explicitly.

To inspect a suspected leftover maintenance container without reading secrets, run `docker ps -a --filter 'name=research-update-'` in the VM. Confirm its purpose and status before any manual cleanup. Do not assume killing an attached Docker CLI stopped its container, and do not restart the app when the updater reports that maintenance-container removal was unconfirmed.

The VM backup is under `~/backups/update-<timestamp>-<source-hash>/`. It contains `update.json`, `SHA256SUMS`, `source-before.tar.gz`, `source-after.tar.gz` and the matched recovery files. `update.json` identifies the preserved old application image tag and old source directory; it contains no token values. A verified backup can be copied to encrypted independent storage.

For a schema-changing rollback, use the previous source and the complete pre-update backup with the existing [fresh-project restore procedure](local-vm.md#7-restart-back-up-and-rehearse-a-restore), after resolving any writes accepted since publication. Keep the original installation stopped until recovery is accepted. The old application image remains locally tagged so you can reuse its exact bytes rather than rely on a rebuild:

```sh
# VM; use the exact tags printed in this backup's update.json.
docker image inspect research-rollback:TIMESTAMP-HASH --format '{{.Id}}'
```

The recovery helper normally builds the selected source. For an on-VM recovery using the exact preserved app image, run the **new helper** from the **old source directory** and specify the tag. Replace each placeholder with the paths in `update.json`, and choose a fresh recovery project:

```sh
# VM; original app/proxy and worker remain stopped.
cd /home/YOUR_GUEST_USER/research-workspace.previous-TIMESTAMP-HASH
WORKSPACE_RECOVERY_APP_IMAGE=research-rollback:TIMESTAMP-HASH \
  bash /home/YOUR_GUEST_USER/research-workspace/deploy/recovery.sh \
  restore /home/YOUR_GUEST_USER/backups/update-TIMESTAMP-HASH research-recovery
```

The new helper is necessary because older releases did not implement this optional image selector. It verifies the preserved image exists, skips rebuilding it, and still refuses existing recovery volumes. If the current release directory was never switched, the new helper is in the extracted sibling `.research-stage-<stamp>/deploy/recovery.sh` directory. The private `/tmp/research-update-...` transfer directory contains the updater and source archive, not an extracted recovery helper. After a pre-migration recovery succeeds, normal operation already uses the previous release; a database restore is unnecessary.

Never point an old image at the upgraded production database. Preserve the old worker program/unit from `worker-program.tar` alongside its matching source when rolling that component back; provider credentials are separately retained. The restored browser application is initially kept without automatic monitoring or a worker until its records are checked.

## 6. Optional: edit inside a separate VM development checkout

The running guest release should stay a deployment target. Create a separate directory for development and give it a separate database/project. This also keeps edits inside the guest from being lost when a later Mac update replaces the release source.

**Mac**, create a source-only development archive. The flag adds backend tests and design documents; credentials and live data are still excluded:

```sh
cd /Users/jiaweihuo/Downloads/Cohilo
dev_transfer=$(mktemp -d)
python3 deploy/package_source.py --development "$dev_transfer/development.tar.gz"
shasum -a 256 "$dev_transfer/development.tar.gz"
limactl copy "$dev_transfer/development.tar.gz" research:/tmp/research-development.tar.gz
limactl shell --workdir=/tmp research
```

**VM**, compare the hash with the Mac value before unpacking:

```sh
sha256sum /tmp/research-development.tar.gz
umask 077
mkdir ~/research-workspace-dev
cd ~/research-workspace-dev
tar --same-permissions --no-same-owner -xzf /tmp/research-development.tar.gz
python3 deploy/create_env.py
```

Use a **separate Compose project and unused loopback port**. This example does not use the production HTTPS overlay or worker:

```sh
devdc() { WORKSPACE_PORT=8791 WORKSPACE_ORIGIN=http://127.0.0.1:8791 WORKSPACE_SCHEDULER=0 docker compose --env-file deploy.env -p research-dev "$@"; }
devdc up --build -d --wait
devdc ps
curl --fail http://127.0.0.1:8791/health/ready
```

`research-dev` creates separate named volumes and credentials. Leave the live worker disabled for this development endpoint. Creating `deploy.env` generates a worker token but does not start a runner. Use fictional data for development. Do not mount production volumes or point development `DATABASE_URL`/`WORKSPACE_TEST_DSN` at the live database.

To see this development service from the Mac, explicitly forward only its loopback port through Lima's generated SSH configuration. The default production VM rule forwards only HTTPS 8443, so development 8791 is not exposed automatically. See the SSH setup below.

There is no automatic host/guest source synchronization. Changes made inside `~/research-workspace-dev` belong to that guest checkout. The currently implemented updater still publishes from the Mac checkout, so it needs reviewed source there (transferred as source or through an agreed Git remote/branch). That round trip is a current limitation, not the intended workstation workflow: the [workstation proposal](remote-workstation.md) calls for a verified VM-native publishing command. Do not copy guest `deploy.env`, database files, spool or provider credentials back as source.

## 7. Optional: VS Code Remote SSH

Install [Visual Studio Code](https://code.visualstudio.com/download) for macOS and Microsoft's **Remote - SSH** extension (`ms-vscode-remote.remote-ssh`) through the editor's Extensions panel. VS Code opens files on the guest over SSH; you do not need a shared filesystem mount. [Official Remote SSH guide](https://code.visualstudio.com/docs/remote/ssh)

Lima generates the instance's SSH configuration. Its location is normally `$HOME/.lima/research/ssh.config`, or `$LIMA_HOME/research/ssh.config` when that environment variable selects another instance root. Use this generated file so the hostname, port, key and user match the VM. Do not disable host-key verification or forward the Mac SSH agent. [Lima SSH documentation](https://lima-vm.io/docs/usage/ssh/)

In VS Code **User Settings (JSON)**, set the absolute generated configuration path:

```json
{
  "remote.SSH.configFile": "/Users/jiaweihuo/.lima/research/ssh.config"
}
```

Choose **Remote-SSH: Connect to Host…**, select the host alias from that configuration, then **Open Folder…** and open the guest's `~/research-workspace-dev`. Lima's generated alias is normally `lima-research`; verify the alias in the file if it differs. The editor and extensions may download a VS Code server into the deployment user's guest home. This does not install an agent under `research-worker` or grant the editor that account's credentials.

To access development port 8791 from a browser, use the editor's **Ports** view to forward it locally, or run this in a separate **Mac** terminal, using the verified alias/configuration:

```sh
ssh -F "$HOME/.lima/research/ssh.config" \
  -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:8791:127.0.0.1:8791 lima-research
```

Keep that terminal open and visit `http://127.0.0.1:8791`. This SSH tunnel uses the existing management connection; it does not expose PostgreSQL or add a LAN listener. Close it with Ctrl-C when finished.

For the simplest development loop, edit guest source, run `devdc up --build -d --wait`, and reload the browser. That uses the same Dockerfile/esbuild path as deployment. Faster Python autoreload or frontend watch commands can be added as an explicit development configuration later; neither is currently a supported command in this repository.

## Verification scope

Offline tests cover deterministic packaging, private-data separation, development test/doc inclusion, archive rejection, bundled Lima selection, whole-update lock exclusion, active-job refusal, interrupted maintenance-container cleanup, atomic worker backup, migration failure, private qualification before publication and preservation of current state after publication failure. They do not launch Docker or a VM. The live update rehearsal and observed application checks are recorded separately in [deployment verification](local-vm-verification.md). Do not interpret the existence of this guide as evidence that live provider sign-in, all business workflows or a physical second-client test ran.
