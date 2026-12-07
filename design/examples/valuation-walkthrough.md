# Valuation API and agent walkthrough

With a configured runner, the browser queues a prepared financial stage and receives its job ID. A worker executes the stage after the HTTP request has returned. The stage URL, worker status and validated result survive closing the browser.

## Durable worker flow

This sequence follows the implemented HTTP, PostgreSQL and runner contracts. The step-by-step functional tests use a synthetic company and synthetic output. A live signed-in Codex session and a hosted deployment are outside that verification. [HTTP integration tests](../../app/backend/tests/test_agent_jobs_api.py) · [Runner subprocess tests](../../app/backend/tests/test_agent_runner.py)

```mermaid
sequenceDiagram
    actor Researcher
    participant UI as Browser
    participant API as FastAPI
    participant PG as PostgreSQL
    participant Runner as Agent runner
    participant Agent as Codex subprocess
    participant Files as Valuation files
    Researcher->>UI: Queue prepared stage
    UI->>API: POST stages/dispatch with record, stage, job
    API->>PG: Save queued job and frozen request
    API-->>UI: 202 job, workflow, message
    Runner->>API: POST claim with worker ID
    API->>PG: Claim job, create attempt and lease
    API-->>Runner: Job, input bundle and prompt
    Runner->>Agent: Run stage in isolated workspace
    Runner->>API: POST heartbeat with attempt credentials
    Agent-->>Runner: Service input, output and evidence files
    Runner->>API: POST result with attempt credentials and ZIP
    API->>Files: Validate and save immutable output archive
    API->>PG: Commit validated result and succeeded status
    API->>Files: Publish projected files, output last
    API-->>Runner: Accepted job
    UI->>API: GET stages when visible or reopened
    API-->>UI: Saved workflow and review eligibility
    Researcher->>UI: Inspect and approve when eligible
```

| Step | Request | What the caller receives |
| --- | --- | --- |
| Prepare | `POST /valuation/api/requests` with `{ticker}` returns 201 and a record. `POST /valuation/api/stages` with `{record,stage,action:"rerun",revision}` prepares that stage. | The stage workflow includes the prepared job ID. Its dated request lives in `StockValution/<ticker>/reviews/<record>/jobs/<job>/request.json`. |
| Queue | `POST /valuation/api/stages/dispatch` with `{record,stage,job}`. The workspace advertises `dispatchMode:"worker"` when `WORKSPACE_RUNNER_TOKEN` is configured. | HTTP 202 and `{job,workflow,message}`. Repeating the same dispatch returns the saved job. An available worker is needed to start it. |
| Execute | `POST /internal/agent-jobs/claim` with `{worker_id}`. | An idle worker receives `{job:null}`. A successful claim returns `{job,bundle_base64,prompt}` with attempt credentials and a working path in the job. The runner unpacks the isolated context, invokes the agent and sends authenticated heartbeats. |
| Submit | `POST /internal/agent-jobs/{job_id}/result` with `{attempt_id,attempt_token,archive_base64}`. | A valid result returns `{job}`. FastAPI checks identity, cutoff, dependencies, envelopes and evidence. A rejected archive cannot publish a stage. The failure callback accepts credentials and an error message. |
| Reopen | Open `/valuation/#run=<record>&view=stages&stage=<stage>`. The visible view requests `GET /valuation/api/stages?record=<record>` about every five seconds. | The stage’s saved execution status, heartbeat, deadlines, progress and errors. A lost response triggers a status check. Opening or polling the URL never creates a new attempt. |
| Review | `GET /valuation/api/jobs/{job_id}/result` returns `{service_input,service_output,artifact_hashes}` after success. An eligible approval uses `POST /valuation/api/stages` with `action:"approve"` and the current review revision. | The reviewer sees the financial checks and, after approval, the next eligible stage. A successful execution by itself grants no approval. |

The worker process authenticates to FastAPI. Its model subprocess receives the saved prompt and workspace without worker or database credentials in its environment. The worker keeps its pending callback locally and can resend identical accepted bytes if the response was lost. An expired or cancelled attempt cannot overwrite a later attempt. A researcher can cancel queued or running work using `POST /valuation/api/jobs/{job_id}/cancel` with `{}`. For a failed or timed-out job, `POST /valuation/api/jobs/{job_id}/retry` with `{}` queues the same job for a new claim after its inputs are checked. Changes to a stage with active work, or to its upstream review, require cancellation or completion first. [Worker protocol](../api.md) · [Execution lifecycle](../../app/backend/features/valuation/execution.py)

PostgreSQL owns the estimation request, append-only human review revisions and approvals, prepared stage requests, accepted structured stage documents, execution attempts, leases and validated result JSONB. Migration 070 and the idempotent backfill preserve existing validated documents and their exact bytes. The server retains original evidence and immutable result archives in file storage. Missing structured exports can be reconstructed from SQL; conflicting originals are not overwritten. The historical transcript below describes the earlier file-backed behavior and is retained as a dated record, not the current persistence specification. [Data model](../data-model.md) · [Current prompt and artifact example](agent-instructions.md)

## Historical conversation-mode walkthrough

The [original HTTP transcript](valuation-api-transcript.json) records the pre-worker flow on 1 December 2026 against disposable PostgreSQL through FastAPI’s in-process test client. It simulated delivery to a linked Codex conversation and used a synthetic service result for a fictional company. The temporary database and artifact directories were removed afterward. The remaining examples and revision numbers refer to that recording. Conversation delivery remains available when worker mode is disabled.

```mermaid
sequenceDiagram
    actor User
    participant UI as Browser
    participant API as FastAPI
    participant PG as PostgreSQL
    participant Files as Valuation files
    participant Agent as Linked Codex conversation
    User->>UI: Create estimation and run a stage
    UI->>API: POST /valuation/api/requests
    API->>Files: Write run input.json
    API->>PG: Upsert validated record summary
    API-->>UI: 201 with record
    UI->>API: POST /valuation/api/stages
    API->>Files: Save job request and review revision
    API-->>UI: Stage ready_to_run
    UI->>API: POST /valuation/api/stages/dispatch
    API->>Agent: Local subprocess, codex queue
    API-->>UI: queued, job submitted
    Agent->>Files: Save matching input.json and output.json
    loop Visible stage refresh, every 5 seconds
        UI->>API: GET /valuation/api/stages?record=...
        API->>Files: Read and validate input, output and dependencies
        API->>PG: Refresh record summary when listing records
        API-->>UI: awaiting_review, job completed
    end
    User->>UI: Approve stage
    UI->>API: POST /valuation/api/stages, action approve
    API->>Files: Commit review revision
    API-->>UI: approved and next eligible stage
```

The browser sends same-origin HTTP requests. For the default desktop launcher the base URL is `http://127.0.0.1:8790`. JSON POST requests use `Content-Type: application/json`; configured authentication also applies. All response snippets below are excerpts. The transcript contains the full responses, including all eleven stages and their review controls.

### 1. Create the estimation

```http
POST /valuation/api/requests
Content-Type: application/json

{"ticker":"EXAMPLE"}
```

HTTP 201 response excerpt

```json
{"record":{"id":"b457ab32e8097a32330d6865","ticker":"EXAMPLE","kind":"request","status":"pending","dispatchStatus":"ready"}}
```

The backend validates the ticker and the orchestrator contract, writes a dated request to `data/valuation/StockValution/EXAMPLE/runs/EXAMPLE_20261201T184637Z_c24818966036/input.json`, then builds a visible record and upserts its summary into `valuation_records.document`, a PostgreSQL JSONB column. Creation by itself does not execute research.

The real recorded ID in this example is `b457ab32e8097a32330d6865`. Actual API callers must use the returned ID. Job IDs, dates and paths are generated for each run.

### 2. Inspect and prepare a stage

```http
GET /valuation/api/stages?record=b457ab32e8097a32330d6865
```

The initial response has `revision: 0` and `nextStage: "company_metadata"`. This stage is `not_started`, `canRun: true`, and `canApprove: false`.

```http
POST /valuation/api/stages
Content-Type: application/json

{"record":"b457ab32e8097a32330d6865","stage":"company_metadata","action":"run","revision":0}
```

The API accepts both `run` and `rerun`; the current browser Run button sends `rerun`. This demonstration calls the equivalent `run` action. Optional fields are `comment`, `customization` and `selections`.

HTTP 200 response excerpt

```json
{"revision":1,"nextStage":"company_metadata","stages":[{"id":"company_metadata","status":"ready_to_run","job":{"id":"EXAMPLE_company_metadata_7c0a90ed3b9b4b879c8b8f09f57667f0","status":"ready"}}]}
```

The backend creates a frozen `request.json` under `data/valuation/StockValution/EXAMPLE/reviews/b457ab32e8097a32330d6865/jobs/EXAMPLE_company_metadata_7c0a90ed3b9b4b879c8b8f09f57667f0/`. It includes the ticker, service, job ID, cutoff, user feedback, approved dependency references and hashes, and the required sibling filenames `input.json` and `output.json`. It also commits a review revision on disk.

The revision is a concurrency check. Sending an outdated revision returns HTTP 409 so one browser window cannot silently overwrite another review.

### 3. Hand the job to Codex

```http
POST /valuation/api/stages/dispatch
Content-Type: application/json

{"record":"b457ab32e8097a32330d6865","stage":"company_metadata","job":"EXAMPLE_company_metadata_7c0a90ed3b9b4b879c8b8f09f57667f0"}
```

The backend claims the job, executes a subprocess, and records the delivery outcome. The command constructed by the code is equivalent to

```sh
codex queue --thread <linked-thread-uuid> --message '<saved stage prompt>' --resume -C /Users/jiaweihuo/Downloads/Chat
```

The prompt tells that conversation to read the saved stage request, execute the specified stage, save its matching input and output beside the request, then pause for review. The full prompt is in the transcript.

HTTP 200 response excerpt, with successful delivery simulated for this example

```json
{"workflow":{"revision":3,"stages":[{"id":"company_metadata","status":"queued","job":{"id":"EXAMPLE_company_metadata_7c0a90ed3b9b4b879c8b8f09f57667f0","status":"submitted"}}]},"message":"Sent to the linked Codex chat. Open that conversation if it needs to be resumed."}
```

Revision 3 reflects two further saved changes for claiming and recording delivery. `submitted` means the CLI accepted the handoff. It does not mean a valuation or stage has completed. Ambiguous delivery becomes `uncertain`. Without a usable CLI and linked conversation, the UI supplies a prompt to copy manually. The shipped Docker app does not provision a signed-in Codex session automatically.

Conversation delivery depends on the execution environment and the linked conversation’s access to the configured artifact paths.

### 4. Receive the agent's work

The stage's agent contract requires these sibling files

```text
request.json    Prepared by the backend
input.json      Actual service input saved by the agent
output.json     Actual service output saved by the agent
```

The synthetic output in the demonstration identifies `Fictional Example Memory Company`, security ticker `EXAMPLE`, and carries the prepared job's `run_id` and `as_of`. The complete service input and output are embedded in the transcript's `simulation` entry.

In the recorded conversation-mode flow, the agent supplies its result by writing the files directly. While the stage view is visible, the browser calls

```http
GET /valuation/api/stages?record=b457ab32e8097a32330d6865
```

about every five seconds. The general workspace listing calls `GET /valuation/api/workspace` every fifteen seconds while visible. Focus/visibility changes also refresh. Stage polling avoids replacing dirty review fields.

The backend checks the input and output schemas, job identity, cutoff, ticker/security, evidence hashes and approved dependency references. The browser receives this HTTP 200 excerpt after the synthetic matching files were saved

```json
{"revision":3,"stages":[{"id":"company_metadata","status":"awaiting_review","canApprove":true,"job":{"id":"EXAMPLE_company_metadata_7c0a90ed3b9b4b879c8b8f09f57667f0","status":"completed"}}]}
```

The UI redraws from this response. Discovery of a completed result is derived during the read and leaves the review revision at 3. A result with failed checks cannot unlock approval.

### 5. Approve and move forward

```http
POST /valuation/api/stages
Content-Type: application/json

{"record":"b457ab32e8097a32330d6865","stage":"company_metadata","action":"approve","revision":3}
```

HTTP 200 response excerpt

```json
{"revision":4,"nextStage":"market_data","stages":[{"id":"company_metadata","status":"approved","review":{"approved":true}}]}
```

The backend commits the approval and allows eligible dependent stages to run. This is one complete stage lifecycle. The eleven-stage estimation continues through its remaining stages and review gates; this demonstration did not produce a completed valuation.

## The separate browser conversation

The record chat has a different execution path. This request was also exercised

```http
POST /valuation/api/chat
Content-Type: application/json

{"record":"b457ab32e8097a32330d6865","message":"What is EPS?","use_agent":false}
```

HTTP 200 response

```json
{"messages":[{"role":"user","content":"What is EPS?"},{"role":"assistant","content":"Earnings per share (EPS) divides profit attributable to common shareholders by the share count. Adjusted EPS can exclude costs that GAAP earnings include."}],"chatAvailable":false}
```

This uses a built-in saved-data answer. `chatAvailable: false` reflects the demonstration's disabled agent availability; a real installation checks its local CLI sign-in.

With `use_agent: true`, the backend invokes a separate temporary `codex exec` session with selected record evidence and recent browser messages. It waits for a reply, saves the question and answer together in PostgreSQL, and returns the messages in the same HTTP response. That optional path was reviewed in source but not executed in this demonstration. It is read-only Q&A and does not run valuation stages. It also does not inherit the linked project conversation's full history. No callback is involved in either chat path.

## SQL state in the historical recording

| Information | Location used in this recording |
| --- | --- |
| Financial requests and actual service inputs/outputs | Valuation artifact files |
| Stage job requests, delivery state and review/approval revisions | Valuation artifact files |
| Original source documents and report files | Valuation artifact files |
| Visible record summaries | `valuation_records.document` JSONB, rebuilt from validated files |
| Browser chat messages | `valuation_messages` SQL rows |
| Linked Codex thread | `valuation_settings` SQL rows |
| Whole-request handoff status | `valuation_dispatches` SQL rows; separate from stage dispatch |
| Pinned Hub references | `valuation_hub_links`, including a versioned JSONB export and Hub revision foreign key |

For example, this actual SQL query after the approval and browser chat returned one indexed record

```sql
SELECT record_id,
       document->>'ticker' AS ticker,
       document->>'status' AS status,
       document->'stageProgress' AS stage_progress
FROM valuation_records;
```

```text
record_id                 ticker   status     stage_progress
b457ab32e8097a32330d6865  EXAMPLE  in_review  {"approved":1,"total":11}
```

There were two rows in `valuation_messages`, one for the question and one for the reply. There were zero rows in `valuation_dispatches` because the example used the stage dispatch route. Its delivery status belongs to the file-backed stage review.

A JSONB document is JSON stored inside PostgreSQL and can be queried with SQL. A `.json` artifact file is stored on the filesystem. The summary index used in this recording contains selected fields from the original files. It cannot reconstruct the historical inputs, outputs or review history by itself.

The current file storage is a persistent directory/volume served through backend file endpoints. It is not a separate object-storage server. Real application startup uses the configured PostgreSQL server, or the managed desktop launcher starts a private local PostgreSQL process. This demonstration used a separate temporary PostgreSQL process and did not start or migrate the user's live data.

## Implementation references

- [Worker claims and callbacks](../../app/backend/jobs/controller.py), [SQL jobs and attempts](../../app/backend/jobs/repository.py) and [runner adapter](../../app/backend/agent_runner.py)
- [HTTP routes and bodies](../../app/backend/features/valuation/controller.py)
- [Request creation and CLI queue bridge](../../app/backend/features/valuation/domain/workspace.py)
- [Stage preparation, validation and review](../../app/backend/features/valuation/domain/stages.py)
- [Optional synchronous agent Q&A](../../app/backend/features/valuation/domain/chat.py)
- [PostgreSQL repository](../../app/backend/features/valuation/repository.py) and [SQL migration](../../app/backend/migrations/040_valuation.sql)
- [Browser events and polling](../../app/frontend/src/features/valuation/web/app.js)
- [Current architecture](../architecture.md), [data model](../data-model.md) and [Valuation acceptance criteria](../stories/valuation.md)
