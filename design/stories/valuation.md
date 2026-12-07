# Valuation Desk

### VAL-01 · Create a dated research request

As a researcher, I can enter a ticker and receive a validated orchestrator request containing its UTC cutoff, unique run ID, security input and current defaults. The request is atomically published under the ticker’s run folder. Repeating the ticker starts a separate run. Invalid symbols and storage paths outside the workspace fail before publication. Creating the request grants no provider access. [Creation, scoping and containment tests](../../app/backend/features/valuation/tests/test_workspace.py)

### VAL-02 · Inspect provider coverage for a fiscal year

As an analyst, I can inspect five future annual revenue and EPS rows with each selected provider’s value, basis, units, observation/publication time and original point ID where supplied. A requested acquisition checks selected APIs and selected website routes. Approved origins and ticker URL templates constrain browser inspection. Record blocked access and unchecked or excluded values for the specific provider, year and metric. A price target, other security or unmatched period cannot fill a cell. Preserve the distinction between publishers and independent feeds. [Forecast service](../../app/backend/features/valuation/services/forecastService/instructions.md) · [Matrix, identity and website-diagnostic tests](../../app/backend/features/valuation/tests/test_forecast_matrix.py)

### VAL-03 · Check readiness before releasing work

As the readiness reviewer, I need five annual reports, the eight most recent completed quarters, two completed annual revenue/GAAP diluted EPS baselines, and five future published annual revenue/EPS pairs on compatible bases. A combined annual/Q4 release can cover its quarter. One reputable group per forward cell can qualify with the four-publisher shortfall disclosed. Historical P/E is optional. A missing, unverifiable or incompatible mandatory item yields exact diagnostics and stops normalization, assumptions, valuation, report generation and report-cache reuse. [Readiness contract and fixtures](../../app/backend/features/valuation/orchestrator/fixtures) · [Failed-run history tests](../../app/backend/features/valuation/tests/test_history.py) · [Missing fifth-year EPS test](../../app/backend/features/valuation/tests/tools/test_forecast_coverage.py)

### VAL-04 · Reuse previously acquired evidence

As a researcher, I can reuse a verified source while preserving the identity of its original observation. Reuse both success and error results for the same authorized request on the same date. A corrupt saved response produces a diagnostic before a repeat fetch. Earnings-summary reuse requires matching source content and matching instruction/schema versions. Replacing one quarter retains the other required periods and their originals. [Daily cache tests](../../app/backend/features/valuation/tests/tools/test_provider_cache.py) · [Earnings reuse instructions](../../app/backend/features/valuation/services/earningsReportService/instructions.md)

### VAL-05 · Continue a record’s research conversation

As a researcher, I can ask about the selected record’s data and reopen its ordered transcript later from either interface. Saved-data mode retains missing values, periods and source attributions. Explicit agent mode uses the selected record and its conversation. If the CLI is unavailable, surface that limitation and keep local questions usable. Racing replies cannot overwrite each other. [Source-scoped chat tests](../../app/backend/features/valuation/tests/test_chat.py) · [Transcript persistence and conflict tests](../../app/backend/tests/test_hub_valuation_postgres.py)

### VAL-06 · Pin attributed reading to a valuation

As a researcher, I can link the displayed Hub revision in the Evidence view. The API accepts any existing exact Hub ID/revision for the selected valuation record. Verify available blob hashes, then retain the validated one-item bundle, original source text, coverage, personal assessment and attachment inventory. Show the revision, summary and original source link. A newer Hub review leaves the earlier pin intact. Repeating a link preserves its timestamp. Unlinking removes only that association. Errors identify an unknown item or revision (404), invalid selection (422), or unverifiable evidence (409). The request, stage approvals and financial gate keep their previous state. [OpenAPI models and endpoints](../../app/backend/features/valuation/evidence_controller.py) · [Handoff service](../../app/backend/features/valuation/evidence.py) · [Pinned handoff verification](../../app/backend/tests/test_hub_valuation_postgres.py)

### VAL-07 · Browse history and source files

As a reader, I can expand a ticker, select a dated request, and reopen its overview, stages, evidence or conversation by link. Independent checks and published reports keep their own dates and identities. A later validated result replaces its pending view under the same record ID. File retrieval checks the selected record, artifact path, producer format and any supplied hash. A mismatched cutoff or corrupt result returns a diagnostic and cannot become a released report. [Record history and artifact tests](../../app/backend/features/valuation/tests/test_history.py) · [Workspace scope tests](../../app/backend/features/valuation/tests/test_workspace.py)

When browser zoom leaves a short viewport, the complete history drawer scrolls so its search, saved runs and close control remain reachable. Verification: [zoom browser checks](../../app/frontend/tests/screens.browser.mjs).

### VAL-08 · Select forecast sources for downstream work

As the analyst, I can inspect EPS and revenue separately for each fiscal year and save incomplete choices as a draft. An approved selection requires a compatible published point for every required cell and a consistent EPS basis. Downstream normalized points retain the selected original IDs and assumptions check their lineage. A missing anchor, mixed basis, wrong period, changed provider point or cyclic provenance blocks approval. [Forecast editor tests](../../app/frontend/src/features/valuation/tests/test_forecast_review.cjs) · [Lineage and accounting checks](../../app/backend/features/valuation/tests/test_stage_selection.py)

### VAL-09 · Review inputs and propose a correction

As a stage reviewer, I can add comments or typed changes to a field, choose a saved suggestion or restore the original. The form shows original and proposed values, units and point IDs. Manual forecast numbers and inferred suggestions retain their origin. Invalid dates, nonfinite values, unknown fields and unsupported types block the edit. Corrections become dated work for the responsible service and preserve the original bytes. [Typed review tests](../../app/backend/features/valuation/tests/test_review_tables.py) · [Form interaction tests](../../app/frontend/src/features/valuation/tests/test_review_form.cjs)

### VAL-10 · Approve a stage or request a rerun

As the reviewer, I can inspect all eleven stage states and create a dated job with the selected stage, comment, customization and approved ancestor fingerprints. Replacing or invalidating an upstream input requires fresh dependent reviews. Independent branches retain their existing eligibility. A stale revision, missing source, different security or cutoff blocks approval or dispatch. The deployed app selects the latest committed PostgreSQL revision after restart. During cutover, a valid archived revision recovers a damaged legacy pointer. A conflicting copy of the same revision stops the record import. [Stage workflow and recovery tests](../../app/backend/features/valuation/tests/test_stages.py) · [Stage diagram tests](../../app/frontend/src/features/valuation/tests/test_stage_flow.cjs)

### VAL-11 · Submit a job to the linked project chat

As a researcher using conversation delivery, I can submit a prepared job or copy its prompt into the project chat. Where a signed-in CLI and linked thread are present, claim delivery before sending. Repeated submissions cannot dispatch the same job twice. An unlinked chat leaves the prepared job available. A timeout records uncertain delivery for inspection. Refreshed results preserve unsaved edits and clear completed-job indicators. [Stage route tests](../../app/backend/features/valuation/tests/test_stage_routes.py) · [Result refresh and stale-response tests](../../app/frontend/src/features/valuation/tests/test_refresh.cjs)

### VAL-12 · Assess an offline vendor sample

As an analyst considering a provider, I can inspect a permitted export and identify exactly which ten annual revenue/EPS cells are supported. Retain the original file and hash, provider permission reference where applicable, security, cutoff, units, period ends, basis and contributing counts. A wrong security, missing fifth-year value, inconsistent basis or changed source bytes yields explicit gaps. Sample access alone does not establish a live entitlement. [Sample tests](../../app/backend/features/valuation/tests/tools/test_forecast_coverage.py) · [Licensed export tests](../../app/backend/features/valuation/tests/tools/test_licensed_exports.py)

### VAL-13 · Inspect a reviewed report

As a reader, I can follow the lead valuation method, scenarios and supporting evidence into the matching HTML/PDF artifacts. Numeric review checks units, arithmetic, period lineage and scope. Render review checks saved files, navigation, controls and layout against the same ledger. Missing numerical or visual verification remains an explicit limitation. Open any saved HTML under the report-specific sandbox policy. [Review instructions and manual render acceptance](../../app/backend/features/valuation/services/reviewService/instructions.md) · [Completed-report compatibility tests](../../app/backend/features/valuation/tests/test_history.py)

### VAL-14 · Import valuation files and private state

As the workspace owner, I can retain the run/evidence folder structure and bring eligible historical conversations, dispatch claims and thread settings into PostgreSQL. Financial file import compares SHA-256 and preserves existing bytes. SQLite import runs from a read-only snapshot and preserves existing compatible turns and already-active settings. Repeating the same source adds no duplicate messages. Divergent message history or conflicting files abort the affected import. [Import implementation](../../app/backend/manage.py) · [Index and private-state import tests](../../app/backend/tests/test_hub_valuation_postgres.py)


### VAL-15 · Queue a stage and return to it

As a researcher, I can queue a prepared stage and close the tab after its 202 receipt. The same record/stage URL reopens the saved job and shows whether it is waiting for a worker or running, including available progress and heartbeat. A visible stage checks every five seconds and preserves unsaved feedback during refresh. If the submission response is lost, the UI checks saved status before offering another action. Reloading never creates or retries work. [Browser state and reconnection tests](../../app/frontend/src/features/valuation/tests/test_refresh.cjs) · [HTTP and reload tests](../../app/backend/tests/test_agent_jobs_api.py)

### VAL-16 · Execute under a bounded worker lease

As a runner operator, I can claim prepared work using a worker credential. One worker owns a given attempt. It runs the agent with a copy of the ticker context and financial contracts, and heartbeats as it works. The subprocess environment excludes the application bearer and database credentials. Loss of a heartbeat, a queue timeout or a hard deadline results in a saved timeout when the server checks the job. A stale attempt cannot publish its output. [Lease and concurrent-claim tests](../../app/backend/tests/test_agent_jobs_repository.py) · [Subprocess and credential tests](../../app/backend/tests/test_agent_runner.py)

### VAL-17 · Cancel or retry a saved job

As a researcher, I can cancel queued or running work and see a final cancellation even after refreshing. I see an error for a failed or timed-out job and can explicitly retry its still-current request. Retry keeps the job ID and gives its next claim a new attempt. A cancelled job requires a newly prepared run. Active work must finish or be cancelled before the reviewer changes its stage or an upstream review. Failure, cancellation and timeout cannot unlock approval. [Cancellation and retry tests](../../app/backend/tests/test_agent_jobs_api.py) · [Browser action tests](../../app/frontend/src/features/valuation/tests/test_refresh.cjs)

### VAL-18 · Receive and review a validated worker result

As a stage reviewer, I can inspect the committed service input, output and file hashes after an authenticated result callback. The backend checks the prepared request, approved dependencies, financial envelopes and evidence before saving success. An invalid bundle cannot publish work. Resending the accepted bytes recovers the receipt, and reopening the workflow can restore a missing projected file. I still approve the result separately when the financial gate permits it. [Result, rejection and recovery tests](../../app/backend/tests/test_agent_jobs_api.py) · [Callback replay tests](../../app/backend/tests/test_agent_jobs_repository.py)


### VAL-19 · Recover valuation reviews from PostgreSQL

As a reviewer, I can recover my dated estimation requests, prepared jobs, accepted stage inputs and outputs, feedback, choices and approval fingerprints from a database backup. After restart, the record list and stage view show the same decisions. An expected revision admits one concurrent successor. Reopening a record does not promote edited JSON exports into reviewed facts.

A cutover imports each record’s valid archived decisions, accepted baseline evidence envelopes and matching prepared stage documents under one record lock. It preserves the existing bytes and original fingerprints. A conflicting revision or an unverifiable frozen worker request stops the affected record. After a successful cutover, repeating the import leaves its committed revisions intact. A missing JSON export can be reconstructed byte for byte. A conflicting export remains available for investigation. Issuer originals, attachments, historical whole-run reports and provider caches still require the matching file backup. [PostgreSQL cutover, conflict and dump/restore tests](../../app/backend/features/valuation/tests/test_postgres_reviews.py) · [Worker publication tests](../../app/backend/tests/test_agent_jobs_api.py)
