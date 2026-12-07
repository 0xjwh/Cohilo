# Deployment file map and reading guide

Start here to understand how the installation works. [Deployment and operations](../design/deployment.md) is the overview, not the only installation document. The existing Lima/Docker scripts install an application server. The new [macOS scripts](macos/README.md) create a separate graphical development workstation. Follow the [macOS DIY guide](../design/runbooks/macos-vm.md) for that workstation and the [remote guide](../design/runbooks/macos-remote-access.md) for native Codex pairing and another machine's app access.

## Read in this order

| Document | What it explains | When to use it |
| --- | --- | --- |
| This file | Every deployment entry point, its purpose, where it runs, and related runtime files | First |
| [One-command pipeline](../design/runbooks/deployment-pipeline.md) | Selected tools, prepared GitHub Actions workflow, local launcher and cloud gaps | Planning automated website creation/rebuild |
| [Secrets and graphical setup](../design/runbooks/workstation-secrets.md) | Machine-secret injection versus personal app sign-ins | Choosing how automated services authenticate |
| [Deployment and operations](../design/deployment.md) | Configuration, data import, backup, recovery and release checks | Before installing or changing a release |
| [Local VM installation](../design/runbooks/local-vm.md) | Lima, Linux, Docker, HTTPS, worker installation and account sign-in | Installing the existing headless server on a Mac |
| [Development and updates](../design/runbooks/development.md) | Current Mac-to-VM update workflow, guest development checkout and recovery boundaries | Maintaining the existing server |
| [macOS development VM](../design/runbooks/macos-vm.md) | UTM, macOS installation, guest tools, source transfer and safe cleanup | Building the graphical workstation yourself |
| [Guided macOS app setup](../design/runbooks/macos-gui-setup.md) | Generation-bound requests, manual 1Password/Chrome/Outlook setup and operator reports | Tracking the personal app setup stage after the guest is prepared |
| [Codex remote access](../design/runbooks/macos-remote-access.md) | Native remote pairing, guest Computer Use, optional Screen Sharing and SSH app tunnel | Connecting from other devices |
| [macOS verification](../design/runbooks/macos-vm-verification.md) | Actual live trial and cleanup, plus manual checks still open | Distinguishing tested infrastructure from pending account/remote acceptance |
| [Remote desktop workstation](../design/runbooks/remote-workstation.md) | Operating-system choice, remaining acceptance and future migration | Understanding the wider workstation design |
| [Database browser](../design/runbooks/database-browser.md) | pgAdmin login, SSH tunnel and read-only database inspection | Inspecting saved application data |
| [Verification record](../design/runbooks/local-vm-verification.md) | What was actually tested, on which date, and what remains unverified | Assessing readiness; instructions alone are not test evidence |
| [Workspace stories](../design/stories/workspace.md) | Acceptance criteria, especially WS-02, WS-04, WS-05, WS-10, WS-11 and proposed WS-12 | Reviewing or changing behavior |

The root [README](../README.md) describes prerequisites and the optional native Mac launcher. The [architecture](../design/architecture.md), [data model](../design/data-model.md) and [application map](../app/README.md) explain the components being deployed. They are reference material rather than extra installation steps.

## Maintained deployment scripts and configuration

Paths in this table are relative to the workspace root. For the existing Lima rows, "host" means the physical Mac and "guest" means Linux. The macOS workstation rows explicitly identify their physical Mac or macOS guest. Docker containers run inside Linux. A Python file is a sequence of actions; YAML and service files describe settings consumed by another program.

| File | Runs or is read where | What it does and when to use it |
| --- | --- | --- |
| [deploy/app.py](app.py) | Existing Docker host | Previews or, with `--apply`, prepares/reuses private env credentials, starts the development Compose project and checks container readiness. Default browser authentication; explicit `--local-development` for loopback development. Does not provision a host or replace production recovery. |
| [.github/workflows/deploy-development.yml](../.github/workflows/deploy-development.yml) | GitHub Actions, once enabled | Reuses full verification, loads a scoped 1Password env document, then deploys on the labelled Linux development runner. Prepared locally only; no GitHub runner or vault has been configured. |
| [deploy/macos/prepare_utm.sh](macos/prepare_utm.sh) | Physical Apple Silicon Mac | Downloads checksum-pinned UTM into a private cache, verifies its app build/signature/notarization, and keeps the installer. Plan-only unless `--apply`. |
| [deploy/macos/host_vm.py](macos/host_vm.py) | Physical Mac; Python 3.9+ standard library | Creates, installs, checks, starts, stops and deletes one owned macOS VM through UTM. UUID/name/token checks prevent adopting unrelated VMs; mutations require `--apply`. |
| [deploy/macos/pipeline.py](macos/pipeline.py) | Physical Mac; optional separate workstation automation | Sequences create/restore/boot or exact owned-generation deletion with persistent receipts/timeouts. The separate `gui-setup` stage issues guest-bound requests and validates manually transferred reports. Personal authentication remains manual and independent of website deployment. |
| [deploy/macos/gui_setup.py](macos/gui_setup.py) | Intended macOS guest's console account | Verifies the requested guest MAC and fixed app bundle identities, opens installed 1Password/Chrome/Outlook, and saves allowlisted progress/operator confirmations. Preview reads no request/report; apply does not retrieve/type secrets or prove live authentication. |
| [deploy/macos/guest_setup.sh](macos/guest_setup.sh) | Inside the macOS guest | Installs the supported toolchain and locked project dependencies; optionally Chrome, 1Password and VS Code. Refuses the physical Mac. Codex desktop and sign-ins are manual. |
| [deploy/macos/guest_verify.sh](macos/guest_verify.sh) | Inside the prepared guest | Uses temporary native PostgreSQL/storage for smoke checks and an optional release gate. Preview-only unless explicitly run inside a verified virtual Mac. |
| [deploy/create_vm.py](create_vm.py) | Mac; Python calls `limactl` | **First installation only.** Validates a private listening IPv4 address and creates a stopped `research` VM using the Docker template, Apple VZ, 4 CPUs, 5 GiB RAM and a 32 GiB disk. Disables host mounts and SSH-agent forwarding and selects HTTPS port forwarding. Starting the VM is a separate command. No desktop or RDP is installed. |
| [deploy/package_source.py](package_source.py) | Source computer | Produces a deterministic source-only archive with normalized permissions. Excludes credentials, private data and installed dependencies. `--development` adds documentation and backend tests. It neither deploys the archive nor transfers a Git history. |
| [deploy/create_env.py](create_env.py) | Deployment directory, normally guest | **Once per installation.** Generates distinct database and worker credentials into owner-only `deploy.env`; refuses to overwrite it. Default permits local browser access; `--require-login` also generates a browser password and selects hosted sign-in. It does not create PostgreSQL roles itself. |
| [deploy/update_vm.py](update_vm.py) | Mac entry point, then guest subprocess | Packages and transfers a candidate; builds it; locks maintenance; preserves source, credentials and data; migrates; verifies private HTTPS; publishes; restores previously active services. Its recovery branches deliberately distinguish failure before migrations from failure after publication. It is Lima-specific, not a general remote-cloud deploy command. |
| [deploy/setup_database_browser.py](setup_database_browser.py) | Guest release directory with Compose available | Creates/retains pgAdmin web and database-reader credentials and applies reader privileges. Changes PostgreSQL roles/grants; does not start a desktop or copy the database to your browser. Repeat after new tables are added as documented. |
| [deploy/verify.py](verify.py) | Prepared development computer or CI | Runs frontend checks, browser scenarios, contract checks and Python suites. Requires installed development dependencies and a disposable PostgreSQL server. Creates and drops a random test database; do not use a production database account. |
| [Dockerfile](../Dockerfile) | Docker build engine | Builds/tests the frontend in a Node stage, then packages it with Python/backend dependencies in the runtime image. The final application runs as UID 10001. Building an image does not install desktop software in the guest. |
| [.dockerignore](../.dockerignore) | Docker build client | Defines which source files may enter the build context. Keeps `data/`, credentials, dependencies and other private/runtime content out of the image input. |
| [compose.yaml](../compose.yaml) | Docker Compose on Linux | Defines the app and PostgreSQL, their environment, health checks, private network and persistent volumes. Default app publication is guest loopback port 8790. A project name identifies a separate set of volumes. |
| [deploy/init-database.sh](init-database.sh) | Official PostgreSQL container entrypoint | Creates the restricted application role/database on a **fresh** database volume, using the generated passwords. It does not rerun whenever a container restarts; changing the env file alone does not rotate an existing database password. |
| [deploy/compose.https.yaml](compose.https.yaml) | Compose, merged after the root file | Replaces the direct app port publication with Caddy and persistent TLS storage. Used with the same project name for every live operation. |
| [deploy/Caddyfile](Caddyfile) | Caddy proxy container | Selects the private hostname, HTTPS listener, internal certificate issuer and backend proxy. HTTPS provides a web UI, not a remote operating-system desktop. |
| [deploy/compose.admin.yaml](compose.admin.yaml) | Compose, optional overlay | Adds pgAdmin bound to guest loopback 5050, its settings volume and limited credentials. The documented SSH tunnel makes that browser UI reachable. |
| [deploy/pgadmin-servers.json](pgadmin-servers.json) | pgAdmin on startup | Registers a friendly connection to Docker service `db` as `workspace_reader`. JSON has no comment syntax; [field-by-field notes](pgadmin-servers.md) explain the whole file without making it invalid. |
| [deploy/install_worker.sh](install_worker.sh) | Guest; privileged installer | Installs the pinned Codex CLI, native dependencies, dedicated Linux service account, worker files and systemd unit. Interactive account sign-in and enabling the worker remain separate. This is not the graphical Codex application installer. |
| [deploy/configure_worker_api.py](configure_worker_api.py) | Interactive guest terminal | Installs or rotates the direct OpenAI API key using a hidden prompt and a private worker credential file. Does not change Codex sign-in, enable a worker or contact a model. |
| [deploy/research-worker.service](research-worker.service) | Linux systemd | Defines the dedicated worker's user, environment file, command, restart policy and process restrictions. Its service identity is separate from your interactive desktop identity. |
| [deploy/recovery.sh](recovery.sh) | Guest release directory | Takes a coordinated database/files/configuration recovery point or restores into a fresh project. Includes checksums and restart controls. Follow the documented writer-stop and recovery procedure; do not treat a VM snapshot alone as an application backup. |
| [.github/workflows/verify.yml](../.github/workflows/verify.yml) | GitHub Actions, if this source is in a connected repository | Prepares disposable CI services, runs the verifier and boots a disposable Compose deployment. Declaring this file does not configure or prove a successful remote CI run. |

The deployment programs and shell/configuration files include explanations of their options and side effects. A comment above a multiline expression explains the whole operation; closing brackets and blank lines do not perform separate actions. Embedded SQL/shell strings retain their bytes where they are part of the program's behavior. Read the adjacent explanation before running a command.

## Source used during startup, build, migration and worker execution

These files are part of the application as well as the deployment. The startup/configuration helpers are annotated inline. The worker and archive runtime have module, class and function guides explaining their service responsibilities; the table also identifies feature code used during an upgrade.

| File or group | Deployment role |
| --- | --- |
| [research_workspace/__init__.py](../research_workspace/__init__.py) | Makes `app/backend` importable as the stable `research_workspace` package used by Docker and CLI commands. |
| [app/backend/paths.py](../app/backend/paths.py) | Computes source and default data locations independently of the shell's working directory. |
| [app/backend/settings.py](../app/backend/settings.py) | Reads environment configuration, validates origin/credentials/timeouts, and selects persistent storage. |
| [app/backend/application.py](../app/backend/application.py) | `create_app` is the deployed ASGI factory: applies migrations, prepares storage, mounts routes/static files and manages the scheduler. |
| [app/backend/migrate.py](../app/backend/migrate.py) | Applies numbered SQL files under a transaction lock and refuses changed migration history. |
| [app/backend/migrations/](../app/backend/migrations/) | `001_workspace.sql`, `010_dashboard.sql`, `020_trading.sql`, `030_hub.sql`, `040_valuation.sql`, `050_portfolio.sql`, `060_agent_jobs.sql`, `070_valuation_reviews.sql`, `080_agent_billing.sql`. Published bytes are immutable: even adding comments changes their stored hash. See the [data model](../design/data-model.md) for explanations; new database changes need a new migration. |
| [app/backend/manage.py](../app/backend/manage.py) | CLI for migrations and explicit imports, plus one-time recognized local-source import during managed Mac startup. |
| [app/backend/features/valuation/backfill.py](../app/backend/features/valuation/backfill.py) | Copies historical valuation document structure into the new relational representation during an upgrade; preserves original evidence and supports retries. |
| [app/backend/agent_runner.py](../app/backend/agent_runner.py) | Long-running native worker: claims jobs, maintains leases, invokes the configured agent with restricted inputs and submits validated results. Installation copies this code outside the app container. |
| [app/backend/agent_api.py](../app/backend/agent_api.py), [agent_api_tools.py](../app/backend/agent_api_tools.py), [agent_api_fetch.py](../app/backend/agent_api_fetch.py) | Direct Responses API loop, bounded workspace tools and public evidence retrieval. Copied alongside the native worker; credentials are provisioned separately. |
| [app/backend/agent_archives.py](../app/backend/agent_archives.py) | Validates and packs/unpacks worker attempt archives. Copied alongside the worker. |
| [app/backend/openapi.py](../app/backend/openapi.py), [design/openapi.json](../design/openapi.json), [generated client types](../app/frontend/src/api/generated.d.ts) | Generate/check the API contract during release verification. Regenerate artifacts from code; do not hand-comment generated JSON. |
| [app/backend/requirements.txt](../app/backend/requirements.txt), [requirements.lock](../app/backend/requirements.lock), [requirements-dev.txt](../app/backend/requirements-dev.txt) | Runtime requirements, tested dependency constraints and additional local/test requirements. Referenced feature requirements are [Hub](../app/backend/features/hub/requirements.txt) and [valuation contracts](../app/backend/features/valuation/requirements-contracts.txt). |
| [app/frontend/package.json](../app/frontend/package.json), [pnpm-lock.yaml](../app/frontend/pnpm-lock.yaml), [pnpm-workspace.yaml](../app/frontend/pnpm-workspace.yaml), [tsconfig.json](../app/frontend/tsconfig.json) | npm scripts/dependency declarations, generated exact dependency graph, pnpm build permissions and TypeScript settings. JSON and generated locks are explained through their consuming build/verification code rather than inserted nonstandard comments. |
| [app/frontend/scripts/build.mjs](../app/frontend/scripts/build.mjs) | esbuild bundles the React client and feature CSS/JavaScript, writes the screen manifest and copies the HTML entry point. There is no configured frontend hot-reload server. |
| [Open Cohilo.command](../Open%20Cohilo.command), [app/backend/__main__.py](../app/backend/__main__.py), [desktop.py](../app/backend/desktop.py) | Optional native desktop launcher, single-instance listener and managed macOS PostgreSQL lifecycle. This starts a web app on the current computer; it is not a VM remote-desktop launcher. |
| [AGENTS.md](../AGENTS.md), [design/README.md](../design/README.md), [app/README.md](../app/README.md), [data/README.md](../data/README.md) | Maintainer rules, behavior catalogue, source ownership and private-data layout. |

## Verification files

| File or group | What it establishes |
| --- | --- |
| [test_vm_forwarding.py](../app/backend/tests/test_vm_forwarding.py) | VM creation requests the expected HTTPS-only automatic forwarding rules. |
| [test_vm_update.py](../app/backend/tests/test_vm_update.py) | Source packaging/validation and update/maintenance/recovery decisions using isolated fixtures and mocked commands. |
| [test_macos_vm.py](../app/backend/tests/test_macos_vm.py), [test_macos_guest_setup.py](../app/backend/tests/test_macos_guest_setup.py) | macOS lifecycle ownership, restore/delete restrictions, preview behavior, physical-host refusal and disposable-check environment/tool selection. |
| [test_macos_pipeline.py](../app/backend/tests/test_macos_pipeline.py), [test_app_deploy.py](../app/backend/tests/test_app_deploy.py) | Bounded generation lifecycle, preserved receipts, preview behavior, secret-file handling, existing-volume credential protection and container-specific readiness using mocked services. |
| [test_macos_gui_setup.py](../app/backend/tests/test_macos_gui_setup.py) | Guest/UI-stage validation, pending/confirmed transitions, app-version checks and stale-report rejection using isolated fixtures; no real account login. |
| [test_deployment.py](../app/backend/tests/test_deployment.py), [test_local_access.py](../app/backend/tests/test_local_access.py) | HTTP/auth/origin/storage behavior; some integration scenarios require a disposable PostgreSQL server. |
| [test_desktop.py](../app/backend/tests/test_desktop.py), [test_layout.py](../app/backend/tests/test_layout.py) | Native startup paths/identity and source-versus-data separation. |
| [test_agent_runner.py](../app/backend/tests/test_agent_runner.py), [test_agent_jobs_api.py](../app/backend/tests/test_agent_jobs_api.py), [test_agent_jobs_repository.py](../app/backend/tests/test_agent_jobs_repository.py) | Worker process isolation, callbacks, durable jobs and leases. |
| [app/frontend/tests/](../app/frontend/tests/), feature tests, [financial contract validator](../app/backend/features/valuation/tools/validate_contracts.py) | Browser and domain acceptance checks called by the release verifier. These are release inputs, not provisioning programs. |

The later pipeline change fixes the earlier CI authentication mismatch: the packaged-app smoke test now uses `create_env.py --require-login` before expecting `/portfolio/` to return HTTP 401. Local isolated checks confirm the generated mode; a remote GitHub Actions execution has not yet been performed.

## Generated and private deployment files

These are also part of operating an installation, but are not portable source. Their roles are listed here without copying private values. Do not edit downloaded vendor programs or historical verification snapshots to add explanatory comments.

| Location | What it contains and how it is used |
| --- | --- |
| `data/deployment/runtime/lima/`, `lima.tar.gz` | Downloaded Lima distribution, executables, official templates and vendor documentation. The updater can discover this bundled executable. |
| Mac pipeline `STATE_ROOT/GENERATION/gui-request.json`, `gui-result.json` | Private nonsecret GUI-stage request and imported per-app report, bound to a generation, VM and request ID. Transfer manually; never place personal account details in these files. |
| `~/.lima/research/lima.yaml`, `ssh.config`, guest disk | Actual VM settings, generated SSH connection configuration and persistent guest disk. This is where a VM exists; `create_vm.py` is only its creation recipe. Keep SSH private keys out of source. |
| Guest `~/research-workspace/deploy.env` | Generated deployment credentials. Back up privately; never overwrite simply to update code. |
| Guest `~/.local/share/research-workspace/<project>/database-browser/` | Optional viewer files: `pgadmin-password` contains the web password, `pgpass` contains the database reader credential, and `login.txt` records the operator login details. These are private and distinct from `deploy.env`; no `pgadmin.env` is generated. |
| Guest `workspace-root.crt`; `data/deployment/client/` | Public TLS trust certificate and locally saved client/login material. A public CA certificate is shareable; password files and the CA private key are not. |
| `data/deployment/installation.json`, `installation-notes.md`, `live-verification.json` | Host-specific installation metadata, private notes and recorded checks. The updater updates selected manifest fields after success. |
| `data/deployment/Open Research VM.command` | Host-specific convenience launcher for the existing web application/tunnel. Despite the name, it does not provide a Linux desktop. |
| `data/deployment/prepare_import.py`, `import-and-install.sh`, `import-snapshot/`, `import-snapshot.tar.gz` | One-off source-data preparation, import commands and original migration evidence. These can reference private source paths. Keep them with the original cutover record rather than reuse as a fresh general installer. |
| `data/deployment/releases/` | Saved source archives from earlier installations. Preserve versions matching a backup. |
| `data/deployment/verification/20261206/` | Historical `rehearse.sh`, `check_live.py`, `check_rehearsal.py`, API hashes, before-state and logs from the dated rehearsal. Recorded evidence is not a generic test suite. |
| `data/deployment/*.log` | Historical provisioning, transfer, image-build and startup output. May contain private operational details. |
| Guest `/opt/research-worker/`, `/etc/research-worker/`, `/var/lib/research-worker/` | Installed worker code, private connection settings, provider authentication and attempt spool. The desktop user's login does not automatically sign in this service account. |
| Guest `~/backups/`, previous-release directories, Docker named volumes | Coordinated recovery files, retained source versions and live database/evidence/TLS/viewer storage. Guest-local copies still depend on the VM host; copy recovery points to independent storage. |

## Why Python, shell and YAML are mixed

Python is a sensible choice for these multi-step operations: it makes argument validation, archive inspection, JSON, hashing, subprocess errors and recovery state easier to explain and test. It is not required to get a graphical desktop. A desktop can be installed through an installer or automated with scripts; afterwards you can use its graphical applications normally.

Use shell for a short sequence of operating-system commands; Compose YAML for container settings; systemd for a background Linux service. For repeatable configuration of several workstations, Ansible or cloud-init is a possible next layer. Infrastructure-as-code tools would become useful when creating hosted machines/networking. Rewriting all existing Python as shell would add work without providing the missing desktop or remote access.

For the VM-first development goal, keep the existing tested update logic and later separate its guest update engine from the Mac/Lima transport. That change needs its own implementation and checks; today's `update_vm.py` still assumes Lima.

## Comment/documentation review verification · 6 December 2026

All 16 edited Python modules were compiled and compared with their pre-edit complete abstract syntax trees, including original docstrings and embedded SQL/script strings: identical. The shell/configuration/dependency edits preserve their non-comment content; YAML structure, shell and embedded-Python syntax, and the frontend build script's syntax/formatting and equivalent minified output were checked. JSON and published SQL migrations were not modified.

The existing VM update/forwarding tests ran 23 tests; worker tests ran 15 with one expected Linux-only skip on macOS; desktop/layout/local-access tests ran 11. Total: **48 passed, one skipped**. Documentation validation checked 186 local link targets and balanced code fences. The complete database/browser release gate and a live VM/desktop deployment were not run for these annotation changes. The subsequently identified CI authentication-mode mismatch is fixed by the pipeline change described above.

## macOS workstation implementation verification · 6 December 2026

The later workstation implementation adds guarded host/guest helpers and explicit development-archive inputs for the app README, native launcher, CI workflow and public storage README. These inputs are an exact allowlist; private data and account configuration remain excluded. The lifecycle, guest safety and source/update suites pass **56 tests**. A real temporary development archive was inspected for the new files and private-data exclusions, then removed. Shell syntax checks pass. The [macOS verification record](../design/runbooks/macos-vm-verification.md) separately records the actual UTM trial, cleanup and outstanding account/remote acceptance.
