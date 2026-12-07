# Workspace HTTP API

The public application serves one same-origin React client and FastAPI feature routes. Valuation stage execution supports asynchronous submission with a durable receipt. The deployed API exposes its schema at `GET /openapi.json`. The checked-in OpenAPI 3.1 document lists every canonical business operation, its request body and query fields, and the response shape declared by the handler. Some domain responses are extensible JSON objects. Their owning services validate the richer record formats. [OpenAPI contract](openapi.json) · [Route registration](../app/backend/application.py)

## Export and verify

Run from the repository folder using the Python environment with the deployment requirements installed.

```sh
python -m research_workspace.openapi
python -m research_workspace.openapi --check
python -m unittest discover -s app/backend/tests -p test_openapi.py
```

The export uses production route registration and a temporary file root. It runs offline without PostgreSQL, compiled frontend assets, market data, provider credentials or an agent session. CI can run the check against the committed file. To write elsewhere, pass `--output PATH`. Schema changes and their owning code should be reviewed together. [Exporter](../app/backend/openapi.py) · [Drift and proxy tests](../app/backend/tests/test_openapi.py)

After exporting a changed contract, regenerate the browser declarations from app/frontend. Include the OpenAPI document and the generated declarations together in the change.

```sh
cd app/frontend
pnpm run api:generate
pnpm run api:check
```

The linked-reading and Portfolio draft views derive their request and response types from the corresponding OpenAPI paths. The workbook snapshot and legacy Hub library listing retain extensible domain shapes. TypeScript checks the generated declarations during the production build. The release verifier compares them with the OpenAPI document offline. [Generated declarations](../app/frontend/src/api/generated.d.ts) · [Frontend scripts](../app/frontend/package.json)

## Transport and errors

- Configure the public origin, including the port when nonstandard. The browser uses that origin for its requests. Runner endpoints use their own bearer credential. The server checks host and origin. Browser access outside loopback requires HTTPS. Hosted mode uses HTTP Basic credentials; explicit `WORKSPACE_LOCAL_DEVELOPMENT=1` skips the browser challenge for local development, including trusted LAN devices, even when a browser password remains configured. The default loopback installation also opens without login when no password is set. Worker bearer authentication is unchanged. The two GET health probes are public.
- Write requests with bodies use `application/json`. Duplicate properties, nonfinite numbers and a non-object JSON body fail. Domain body limits include 32 MiB for Hub submissions and 1 MiB for annual plans. Check the operation-specific limits before uploading. Mutations returning validation problems identify field locations without reflecting the complete request.
- HTTP 400 covers invalid domain values or malformed JSON, 401 missing/invalid credentials, 403 disallowed origin, 404 unavailable records or files, 409 stale or conflicting revisions, 413 oversized bodies, 415 unsupported media, 422 request/schema or configuration validation, and 503 unavailable services. Error envelopes have an `error` string and may contain `fields` or source `checks`.
- Browser routes `/`, `/dashboard`, `/hub`, `/valuation`, `/portfolio` and `/trading` redirect to the canonical tab path. The root opens Dashboard. `/dashboard/configurations/` redirects to the slashless configurations page. GET and HEAD return 308 with a root-relative location and the original query, preserving the public origin behind a TLS-terminating proxy.
- Browser pages and static assets support HEAD. The existing workspace-status, Hub read, Trading state/chart and Portfolio snapshot routes also accept HEAD and return headers with an empty body. HEAD aliases, browser document routes, static assets and the older Trading chart refresh alias are omitted from the business-operation inventory.

[Request boundary and limits](../app/backend/http_policy.py) · [Deployment tests](../app/backend/tests/test_deployment.py)

## Operations

Paths below are relative to the public workspace origin. IDs and revisions in write requests come from the resource being edited.

| Method and path | Contract |
| --- | --- |
| GET `/health/live` | Liveness and non-sensitive instance fingerprint. |
| GET `/health/ready` | Readiness of the database migration table and required app/frontend/file paths. Returns 503 when unavailable. |
| GET `/api/status` | Application identity, backend, persistence type and valuation workspace identifier. |
| GET `/api/settings/agent-execution` | Saved workspace preference `{use_api,revision}`; defaults to `false,0`. Contains no credentials. |
| PUT `/api/settings/agent-execution` | Send `{use_api,expected_revision}`. Return the confirmed preference; a stale revision returns 409. Applies only to new background jobs. |

### Dashboard

| Method and path | Contract |
| --- | --- |
| GET `/dashboard/api/board` | Current monitors, saved state and alerts. Checks the saved calendar for newly due notices. |
| GET `/dashboard/api/configurations` | Monitor definitions, current revisions and source settings. |
| GET `/dashboard/api/history?id=…` | Full observation and source-check log for one monitor. |
| GET `/dashboard/api/changes?id=…` | First reading and subsequent numeric changes with provenance. |
| POST `/dashboard/api/configurations/propose` | Supply intent and optional URL. Return an editable candidate and source diagnostics. |
| POST `/dashboard/api/configurations/save` | Validate a complete definition. Creation returns 201. An edit supplies both ID and existing revision and returns 200. |
| POST `/dashboard/api/refresh` | Supply one monitor ID or an empty object to refresh all. Return individual outcomes. |
| POST `/dashboard/api/move` | Save a monitor’s board coordinates. |
| POST `/dashboard/api/read` | Acknowledge a saved notification by its numeric ID. |

[Dashboard router](../app/backend/features/dashboard/controller.py) · [User stories](stories/dashboard.md)

### Information Hub

| Method and path | Contract |
| --- | --- |
| GET `/hub/api/status` | Library identity. |
| GET `/hub/api/library` | Latest records and taxonomy counts for the directory and five levels. |
| GET `/hub/api/records/{identity}` | Retrieve the latest record or a pinned `revision`. |
| GET `/hub/api/records/{identity}/attachments/{index}` | Return verified bytes from the selected revision. `download=1` requests attachment disposition. |
| POST `/hub/api/capture` | Supply a URL with optional text, title, summary and base64 uploads. Return the saved revision. |
| POST `/hub/api/review` | Supply a record ID, expected revision and requested changes to tags or personal assessment. Return the new revision. |
| POST `/hub/api/search` | Apply global or level-specific filters and return a validated bundle of matching records. |

[Hub router](../app/backend/features/hub/controller.py) · [Versioned Hub contracts](../app/backend/features/hub/contracts) · [User stories](stories/hub.md)

### Valuation Desk

| Method and path | Contract |
| --- | --- |
| GET `/valuation/api/health` | Valuation workspace identity. |
| GET `/valuation/api/workspace` | Validated records, chat/dispatch availability and dispatchMode (worker or conversation). Worker mode permits enqueueing even while all runners are offline. |
| POST `/valuation/api/requests` | Validate a ticker request and publish the dated input. Returns 201. |
| GET `/valuation/api/file?record=…&path=…` | Serve a file advertised for this record from its ticker directory. Saved HTML uses a report-specific CSP. |
| GET `/valuation/api/stages?record=…` | Current workflow, stage artifacts, reviews, selections and diagnostics. For a durable job, stage.job.execution carries its saved worker status, attempt number, heartbeat, deadlines, progress and error. |
| GET `/valuation/api/stages/artifact` | Supply record, stage, direction and optional document to fetch the permitted artifact. |
| POST `/valuation/api/stages` | Apply a save, approval or job action to the specified stage/revision. Optional comments, customization and source selections persist with the decision. |
| POST `/valuation/api/stages/dispatch` | Send `{record,stage,job}` for a prepared job. Worker mode returns 202 with `{job,workflow,message}` upon enqueue. Conversation delivery returns 200 with `{workflow,message}`. |
| GET `/valuation/api/jobs/{job_id}` | Return `{job}` with the saved execution status. Unknown ID returns 404. |
| GET `/valuation/api/jobs/{job_id}/result` | Return `{service_input,service_output,artifact_hashes}` for a succeeded job. An unfinished or unsuccessful job returns 409. |
| POST `/valuation/api/jobs/{job_id}/cancel` | Send `{}` to cancel queued or running work. Return 200 with `{job,workflow}`. Late callbacks cannot publish a result. |
| POST `/valuation/api/jobs/{job_id}/retry` | Send `{}` to requeue a failed or timed-out job after checking its prepared inputs. Return 202 with `{job,workflow}` for the same ID. An incompatible state returns 409. |
| POST `/valuation/api/dispatch` | Dispatch a saved eligible record using the linked project chat. |
| GET `/valuation/api/chat?record=…` | Record-scoped stored conversation and chat availability. |
| POST `/valuation/api/chat` | Send a question using saved-data mode or explicit agent mode. Append both messages under optimistic concurrency. |
| GET `/api/valuation/records/{record_id}/hub-links` | List pinned Hub research context, including revision, attribution and personal assessment. |
| POST `/api/valuation/records/{record_id}/hub-links` | Validate and link one existing `hub_id` and `revision`. Repeating the same pin preserves the link. |
| DELETE `/api/valuation/records/{record_id}/hub-links/{hub_id}/{revision}` | Remove that association and return the remaining links. The source revision stays available. |

[Valuation router](../app/backend/features/valuation/controller.py) · [Pinned evidence controller and DTOs](../app/backend/features/valuation/evidence_controller.py) · [Stage contracts](../app/backend/features/valuation/domain/schemas) · [User stories](stories/valuation.md)

### Internal agent runner

All operations below are JSON POST requests under `/internal/agent-jobs` authenticated by the runner bearer. Callback bodies also include the claim’s `attempt_id` and `attempt_token`. The browser receives neither credential. A missing or incorrect bearer returns 401 on a configured worker API. An expired or superseded attempt cannot commit a result.

| Path | Request and response |
| --- | --- |
| `/claim` | Send `{worker_id,billing_modes:["codex","api"]}` for the dual-mode worker; omitted modes mean Codex-only for old workers. Receive `{job:null}` when no compatible work is queued or `{job,bundle_base64,prompt}`. A claim carries saved `billing_mode`, attempt credentials, lease length and relative working path. |
| `/{job_id}/heartbeat` | Send attempt credentials and optional `progress`. Receive `{job}` with the renewed lease, bounded by the original execution deadline. |
| `/{job_id}/result` | Send attempt credentials and `archive_base64`, the ZIP containing service input, output and evidence files. Receive `{job}` after validation and publication. Invalid archives or financial envelopes return 422. Replaying identical accepted bytes for the same attempt recovers its receipt. |
| `/{job_id}/fail` | Send attempt credentials and `error`. Receive `{job}` with the recorded failure. A new attempt requires an explicit retry. |

[Runner controller and request types](../app/backend/jobs/controller.py) · [Job lifecycle](../app/backend/jobs/repository.py) · [Stage validation and publication](../app/backend/features/valuation/execution.py)

### Portfolio

| Method and path | Contract |
| --- | --- |
| GET `/portfolio/api/portfolio` | Active imported workbook snapshot, or empty state before import. |
| GET `/portfolio/api/draft?fingerprint=…` | Latest planning draft and revision for a known original workbook fingerprint. |
| PUT `/portfolio/api/draft?fingerprint=…` | Validate the expected revision and proposed full planning inputs. A stale revision or inactive workbook returns 409. |

[Portfolio router](../app/backend/features/portfolio/controller.py) · [User stories](stories/portfolio.md)

### Trading Coach

| Method and path | Contract |
| --- | --- |
| GET `/trading/api/state` | Trades, rules, issues and current agent availability. |
| POST `/trading/api/preview` | Analyze an unsaved trade without committing journal state. |
| POST `/trading/api/trades` | Save validated trade inputs with the applicable trade revision. |
| POST `/trading/api/rules` | Save rule changes with the expected rules revision. |
| POST `/trading/api/analyze` | Save a deterministic analysis of the specified trade and mode. |
| POST `/trading/api/agent-review` | With explicit consent, request a review of the selected evidence and save it if still current. |
| GET `/trading/api/chart` | Read a saved chart window by trade ID and optional before/after days. |
| POST `/trading/api/chart/refresh` | Request a chart refresh for the supplied window. A valid cached same-day result is reused. The compatibility alias is POST `/trading/api/chart`. |

[Trading router](../app/backend/features/trading/controller.py) · [User stories](stories/trading.md)
