# Application architecture

Cohilo is one private web application with five feature boundaries. All active browser code lives under app/frontend. All backend code, contracts, schemas, workflow instructions, tools and Python tests live under app/backend. Saved records live under data/ on the desktop and persistent volumes in deployment.

```text
Chat/
├── app/
│   ├── frontend/
│   │   └── src/
│   │       ├── features/
│   │       │   ├── dashboard/
│   │       │   ├── hub/
│   │       │   ├── valuation/
│   │       │   ├── portfolio/
│   │       │   └── trading/
│   │       ├── shared/
│   │       └── api/
│   └── backend/
│       ├── features/
│       │   ├── dashboard/
│       │   ├── hub/
│       │   ├── valuation/
│       │   ├── portfolio/
│       │   └── trading/
│       ├── jobs/
│       ├── agent_runner.py
│       ├── migrations/
│       ├── tests/
│       ├── application.py
│       └── settings.py
├── data/
├── design/
└── deploy/
```

Each feature holds the layers it needs. For example, Valuation has its HTTP controllers, domain workflow, PostgreSQL repository, orchestrator and service specifications, shared financial contracts, configuration, tools and tests together. Hub owns its record schemas and source-curation workflows. [Application map](../app/README.md)

```mermaid
flowchart TD
    Browser["Browser · React and TypeScript"] <-->|HTTP APIs and JSON| API["Uvicorn and FastAPI"]
    API --> Features["Feature controller · domain logic · repository"]
    Features <-->|SQL and transactions| DB[("PostgreSQL")]
    Features <-->|Verified file reads and writes| Files["Persistent file directories"]
    Runner["Dedicated agent runner"] <-->|Claim, heartbeat and result callback| API
    Runner -->|Isolated attempt workspace| Agent["Codex CLI subprocess"]
    CLI["Workspace data CLI"] --> Features
    API -->|Compiled frontend and permitted downloads| Browser
```

## Source ownership

| Layer | Responsibilities | Entry points |
| --- | --- | --- |
| Frontend | Navigation, feature screens, forms, styles and visible errors/conflicts. Feature browser tests sit beside their screens. | [Client](../app/frontend/src/main.tsx), [features](../app/frontend/src/features), [shared controls](../app/frontend/src/shared) |
| HTTP controllers | Typed request parsing, status codes and serialization. | [FastAPI composition](../app/backend/application.py), each feature's controller.py |
| Domain and workflows | Monitor definitions, source curation, stage reviews, Portfolio planning validation and trading rules. Valuation owns the service that pins a Hub export. | [Backend features](../app/backend/features), [research handoff](../app/backend/features/valuation/evidence.py) |
| Persistence | PostgreSQL transactions and revisions, evidence validation and filesystem access. | Feature repository.py, [migrations](../app/backend/migrations), [data model](data-model.md) |
| Operations | Configuration, access policy, database lifecycle, imports, health checks and release verification. | [Settings](../app/backend/settings.py), [desktop database](../app/backend/desktop.py), [release checks](../deploy/verify.py) |

The small research_workspace package at the workspace root gives the backend its stable Python import and command name. Run Python commands from the workspace root. The deployed application reads its specifications from the backend features and its records from configured data roots. [Package entry point](../research_workspace/__init__.py)

## Frontend and backend communication

The production frontend is built into JavaScript and CSS under app/frontend/dist. FastAPI serves those assets and the API from one origin. React executes in the browser. The shell, Portfolio and Valuation's linked-reading panel use React and TypeScript. Dashboard, Hub, other Valuation views and Trading reuse their original document-based controls within the shared build. Each top-level navigation opens the same React entry with the selected feature.

For a Portfolio plan, the browser sends the workbook fingerprint, current revision and edited values to its HTTP controller. The repository checks the snapshot and saves the next revision atomically. The response supplies the saved revision. A stale write receives HTTP 409 while the browser retains the unsaved edit. Generated TypeScript declarations track the OpenAPI contract. [HTTP contract](api.md) · [Portfolio controller](../app/backend/features/portfolio/controller.py)

Backend features communicate through Python interfaces inside the application process. Pinning a Hub source calls the Hub's verified revision export, then saves its attributed bundle in the valuation repository. A later Hub review creates a new revision while the evaluation's saved pin continues to identify the selected version. The financial readiness gate independently validates required evidence. [Evidence service](../app/backend/features/valuation/evidence.py)

## Startup on a Mac

The workspace launcher runs python -m research_workspace --open.

1. An explicit DATABASE_URL selects a separately managed PostgreSQL database.
2. Otherwise, pgserver starts or attaches to a real private PostgreSQL process. Its default cluster directory is data/postgres, and Python connects through a local Unix socket.
3. FastAPI applies migrations and initializes feature repositories. It loads immutable workflow resources from app/backend/features/valuation and writable artifacts from data/valuation by default.
4. On first managed startup, recognized original stores under data/ are imported. The completion marker and feature import rules support retries. Subsequent application writes use PostgreSQL and the configured file roots.
5. Uvicorn serves the frontend, APIs and downloads at http://127.0.0.1:8790. The Dashboard scheduler checks due watches while enabled.

Closing the server releases its PostgreSQL handle. The managed process stops after its last participating client releases it. The database files persist for the next launch. [Launcher](../app/backend/__main__.py) · [Data layout](../data/README.md)

## Docker and storage

The base Compose stack runs app and db. The app contains FastAPI, the built frontend and backend feature resources. PostgreSQL 16 runs in db. Three named volumes persist database files, Hub files and valuation artifacts. The app talks to db through the private container network, and the host publishes the browser port on loopback. [Compose](../compose.yaml)

| State | Desktop default | Container volume mount |
| --- | --- | --- |
| PostgreSQL cluster | data/postgres | database at /var/lib/postgresql/data |
| Hub attachments | data/files/hub | files at /var/lib/research/files |
| Financial evidence and reports | data/valuation/StockValution | valuations at /var/lib/research/valuation/StockValution |

The file layer uses persistent filesystem directories. Python publishes complete files, verifies hashes and serves authorized downloads through FastAPI. PostgreSQL stores structured records and JSONB documents, including source text, assessments and revision metadata. Some provider response evidence is also stored as database bytes. Backup and restore must capture PostgreSQL and the active file trees at one recovery point. [Storage model](data-model.md) · [Operations](deployment.md)

## Scope of financial execution

The web application implements requests, saved records, edits, stage review, approval, dispatch state, validation, conversations and original-file access. Valuation's orchestrator and nine financial service manifests declare agent_contract_only. A configured worker executes a prepared stage under those specifications. Installations using conversation delivery hand the prompt to a linked project chat or an operator. Optional provider and agent features require the configured operator environment and the applicable explicit authorization. This deployment has a shared single-operator identity. [Financial workflow](../app/backend/features/valuation/orchestrator/service.json) · [Financial working instructions](../app/backend/features/valuation/AGENTS.md)


### Background valuation stages

The shared Settings preference selects the billing route for newly queued jobs. PostgreSQL pins `billing_mode` to the job: `codex` invokes the ChatGPT-signed-in CLI; `api` invokes the direct OpenAI Responses adapter with bounded file/research tools. API mode uses a separately provisioned worker-only key file, never Codex API-key authentication. Both paths retain the frozen inputs, heartbeat, schema checks and durable callback protocol. A missing credential or provider failure never switches billing routes. The original CLI lifecycle below applies to `codex`; see the [API setup and tool boundaries](runbooks/agent-billing.md) for `api`.

FastAPI saves the prepared stage job in PostgreSQL and returns HTTP 202 with the job ID. A separate runner on the operator’s VM claims the job over HTTP. It receives a bounded copy of the ticker files and valuation contracts, starts the signed-in Codex CLI in an isolated per-attempt directory, and renews an expiring lease. The runner owns the worker API credentials. The model subprocess receives the prompt and workspace through a restricted environment. Its CLI sign-in is separate from database and worker authentication. [Execution service](../app/backend/features/valuation/execution.py) · [Runner](../app/backend/agent_runner.py) · [Deployment options](deployment.md)

The runner sends its output archive to FastAPI. The backend validates it against the prepared request and approved dependencies, saves the immutable archive, commits the result JSONB and success in SQL, then publishes the stage files. PostgreSQL also owns dated estimation requests, immutable review revisions/approvals and the exact accepted structured stage documents. The PostgreSQL workflow is selected through the workspace persistence boundary; standalone file-based tools retain their explicit compatibility mode. Missing JSON exports can be rebuilt, while original evidence and report files retain their hash-checked file boundary. The visible stage polls every five seconds. Reopening its URL loads the same job and review. Human approval and financial readiness checks still control the next stage. [API walkthrough](examples/valuation-walkthrough.md) · [Storage model](data-model.md)

## Development and operator tools

The local VM already runs Docker Engine on Linux. Docker Desktop is not needed to run that engine or its containers. The VM and its private disk are managed by Lima on the Mac. A separate development checkout/project can run inside the guest, accessed through Lima's shell or VS Code Remote SSH. The production release remains a verified transfer target. The update helper builds a candidate before maintenance, takes a matched backup, migrates/backfills data, preserves the previous source/image and verifies HTTPS before reopening writers. [Development and updates](runbooks/development.md)

An optional pgAdmin container connects to PostgreSQL with a dedicated reader and exposes a loopback-only operator page. It does not share the application owner's database password. [Database browser](runbooks/database-browser.md)

File storage currently uses persistent volumes. The agreed next direction is self-hosted Garage alongside the application on the same Linux VM, both locally and on a future Azure host. A backend-owned storage interface keeps feature code independent of the host and any future managed-storage adapter. Implementation requires an adapter, verified object migration and recovery from a backup outside the VM. Adding a server alone would not convert existing path-based reads. [Object storage direction](storage-direction.md) · [Proposed acceptance criteria](stories/workspace.md#ws-13--host-portable-object-storage-alongside-the-application-proposed)
