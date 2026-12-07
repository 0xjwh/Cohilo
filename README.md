# Cohilo

Cohilo brings Dashboard, Information Hub, Valuation Desk, Portfolio and Trading Coach into one private browser application. One React and TypeScript client talks to one Python and FastAPI backend. PostgreSQL stores application state and research documents. Persistent file volumes hold Hub attachments and the original valuation evidence and reports.

Open [app/](app/README.md) to find the source. Each tab has matching folders in [app/frontend/src/features](app/frontend/src/features) and [app/backend/features](app/backend/features). The browser calls the FastAPI backend over HTTP. The [design catalogue](design/README.md) links each feature to its acceptance criteria, API contract, storage and tests.

## Run with Docker

For the prepared one-command development path on an existing Docker host, run `python3 deploy/app.py --local-development --apply`. It generates/reuses private credentials, starts Compose and checks readiness. Without `--apply` it previews the operation. The [pipeline and tool choices](design/runbooks/deployment-pipeline.md) explain the prepared GitHub Actions workflow and later OpenTofu/Ansible cloud phase; no cloud infrastructure is activated yet.

From the repository folder, with Docker Engine and Docker Compose available, create its database and worker credentials once and start the application.

```sh
python3 deploy/create_env.py
docker compose --env-file deploy.env up --build -d --wait
```

Open [Cohilo](http://127.0.0.1:8790/dashboard/). Local development opens directly without a username or password. The owner-only `deploy.env` keeps the separate database and worker credentials. A fresh installation opens an empty workspace. Imports, private HTTPS hosting, backups, restoration and release checks are covered in the [deployment guide](design/deployment.md).

For a hosted installation that requires browser sign-in, generate credentials with `python3 deploy/create_env.py --require-login` instead. Existing installations can opt into local development by setting `WORKSPACE_LOCAL_DEVELOPMENT=1` in `deploy.env` and recreating the app container.

For the complete Apple Silicon VM installation, HTTPS access from another machine, the signed-in agent worker, recovery and cloud preparation, follow the [step-by-step local VM runbook](design/runbooks/local-vm.md).

The [deployment file map](deploy/README.md) lists deployment scripts, configuration and supporting files with their purpose and execution location. For a graphical macOS development VM, start with the [macOS VM setup guide](design/runbooks/macos-vm.md), then configure [native Codex remote connections and app access](design/runbooks/macos-remote-access.md). The new [commented setup scripts](deploy/macos/README.md) prepare an isolated workstation; the existing Lima VM remains the Linux application server. Read the [verification record](design/runbooks/macos-vm-verification.md) for the checks performed and the manual acceptance still needed.

## Desktop setup

Use Python 3.12, Node.js 24 and pnpm 11.25.0. Run these commands from the repository folder.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -c app/backend/requirements.lock -r app/backend/requirements-dev.txt
(cd app/frontend && pnpm install --frozen-lockfile && pnpm run build)
.venv/bin/python -m research_workspace --open
```

On macOS, the launcher starts a private PostgreSQL instance. The first managed desktop start imports the original stores from data/ and indexes the existing valuation files. Back up these source stores before cutover. After setup, double-click **Open Cohilo.command**. The previous **Open Research Workspace.command** launcher remains available as a compatibility shortcut. Closing the terminal with Ctrl+C stops the server. The same command works with an explicitly configured PostgreSQL database on another platform. External databases use explicit imports. [Configuration and cutover](design/deployment.md)

## Sections

| Section | Work you can do |
| --- | --- |
| [Dashboard](design/stories/dashboard.md) | Configure watches, check source evidence and history, acknowledge changes and earnings notices. |
| [Information Hub](design/stories/hub.md) | Capture sources, keep versioned text and attachments, review tags and assessments, search and export. |
| [Valuation Desk](design/stories/valuation.md) | Create research requests, check mandatory evidence coverage, review stages and reports, and pin saved Hub reading to an evaluation. |
| [Portfolio](design/stories/portfolio.md) | Review holdings from an imported workbook, inspect formulas and save versioned annual planning drafts. |
| [Trading Coach](design/stories/trading.md) | Record trades, configure risk rules, inspect chart context and retain coaching reviews. |

From the unified environment, `python -m research_workspace.data_cli dashboard board` reads the same board as the browser. The `hub` and `valuation` subcommands likewise use the deployed stores. Valuation stages can run as durable background jobs with the dedicated Codex worker inside the Linux VM. The worker receives isolated inputs and submits results through authenticated callbacks. Its setup and sign-in are in the local VM runbook. Desktop conversation dispatch and manual prompts remain available for installations without a configured worker. [Application boundaries](design/architecture.md)

For maintenance, update the affected story, implementation and verification together. The release checks use synthetic fixtures and a disposable PostgreSQL database. [Release verification](design/deployment.md#release-verification)
