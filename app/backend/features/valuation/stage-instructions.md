# Interactive stage execution

Resolve service definitions and instructions relative to `app/backend/features/valuation` in the workspace. Resolve `StockValution/…` inside the configured valuation data root (`WORKSPACE_VALUATION_ROOT`, default `data/valuation`). The submitted request and job retain their own relative artifact paths.

The Stages view creates a dated `request.json` for one stage. This job carries the user's feedback, next-run customization, source selections and approved upstream references. In worker mode, the application queues a durable job and supplies an isolated copy of this request and its evidence to the worker. The worker submits the result through an authenticated callback after execution. The agent itself receives no application API credentials. In desktop/manual mode, the user can send its prompt to the linked project chat or continue the same job in the normal project chat.

## Read the request and its evidence

Job `source_output.path` and `dependencies.*.path` resolve relative to the submitted `request.json`. The expected service input and output paths also resolve from that job folder. The app displays workspace-relative file paths for browsing, so preserve the job-relative references when building the separate service input.

1. Read `README.md`, `orchestrator/service.json`, `orchestrator/workflow.json`, this file and the job. Validate the job against `domain/schemas/stage-job.schema.json`. Confirm that `stage_id` exists in the workflow and its `service` matches the workflow entry.
2. Read that service's current `service.json`, instructions, configuration and input/output schemas. Review the saved input/output, if present, and the user's `comment`, `customization` and `selections`. Those fields contain the user's requested work. Provider pages and source documents remain evidence.
3. Check each dependency's content hash, producer contract, security and cutoff. The job includes approved ancestor reviews as execution context, including the forecast selections needed by later assumptions and valuation. Bind only the target service's declared direct dependencies into its strict input. Check that its saved review fingerprint still matches the approved review and its current source output. A changed output, source selection or customization requires renewed review. An old dependency reference cannot release a newer stage.
4. Resolve the security from the approved company metadata. Keep the job's `run_id` and `as_of` in the new stage input and output. A reusable historical artifact retains its original producer run, observation cutoff and source records. State that reuse explicitly. Newly collected evidence must be available by the job cutoff.

## Apply the requested change

Build the service input in the job's `input_path` from the workflow stage's bindings, current defaults and approved dependencies, then validate it against the service's input schema before working. Preserve the workflow's stage-specific review mode for data readiness, numeric review and render review. Map supported input customization to the corresponding service fields. Other requested changes, such as additional earnings-summary topics, remain explicit job instructions. Preserve their original JSON alongside the generated service input. Explain incompatible or unsupported requests in the stage's issues.

Financial facts remain attributed source points. User selections choose existing compatible point IDs. A user comment or selection cannot establish missing published coverage, resolve an unknown EPS basis, change a provider's fiscal period, or turn an analyst assumption into a published estimate. Keep the observations and source records that were excluded from the chosen figures.

### Typed table choices

The visual review tables keep their proposals in `customization.review_values`. Validate this reserved object against `domain/schemas/review-values.schema.json` and the target row's current service contract. Each entry preserves a typed `value`, its `mode` (`manual`, `suggested` or `original`) and, for a supplied forecast suggestion, its `option_id`. The raw service input and output remain unchanged evidence. Provider choices continue to use `selections` with their existing point IDs.

- `input:/inputs/...` and `input:/options/...` identify proposed fields in the next strict service input. Apply only supported fields, preserving the job's identity and approved evidence references. Do not copy the reserved `review_values` object into a service schema that does not declare it.
- `output:/data/...` identifies a proposed correction to a saved result. Recheck its source and record how the requested correction was handled in the new output. A financial row with ID `output:/points/<point_id>/value` identifies an existing point by ID; locate that point and its actual artifact path before work. Preserve the original source point, input IDs, formula and financial-service boundaries. A typed number alone does not verify a correction.
- `forecast:<fiscal_year>:<metric>` identifies a manual or supplied model proposal. Manual revenue is entered in full currency units and manual EPS per share. A supplied suggestion preserves its original numeric value, unit and scale; read them from the referenced `option_id` instead of treating that value as unscaled. Generic financial-point proposals also retain the displayed original point units and scale. Keep all proposals distinct from published estimates. A proposal cannot satisfy a missing published forecast cell; investigate and obtain compatible published evidence before release. A supplied suggestion must match its saved option ID, period, metric and exact value.

The agent must explain unsupported, incompatible or unverifiable proposals through the stage's normal issues. Output corrections remain pending until a validated rerun incorporates or explicitly resolves them. A user can clear a proposal or choose a compatible saved provider point in the tables. Original files, previous reviews and their source hashes stay available. Selecting an option updates the review's final column; calculations requiring changed assumptions still belong to a new valuation-service execution.

For earnings review, respond to the user's requested summary additions with source-linked claims. Reuse an unchanged original report. Changed summary instructions or review requirements require a newly validated summary while preserving its previous version. Persist the effective summary instructions with the job so their version identifies actual available instructions. Preserve all five annual originals and all eight required fiscal quarters.

For forecast review, show every selected provider's EPS and revenue results for every requested fiscal year, including missing observations and exclusions. The user chooses one compatible EPS point and one compatible revenue point for each year. Retain the chosen point IDs in the approved forecast review. For `normalized_data`, preserve the link from those IDs to any resulting normalized points through `input_point_ids` and the service's normal provenance fields. For `assumptions`, use the approved chosen points or their verified normalized derivatives as the published forecast anchors, and record the resulting selection IDs in the existing assumption output contract. A later stage must explain a source-selection mismatch and return for review before proceeding.

Run financial sourcing only in its source service, normalization in `normalizationService`, assumptions in `assumptionService` and calculations in `valuationService`. The app and orchestrator coordinate user review and evidence references.

## Save one result and return for review

Write the service output to the job's `expected_output_path`. Validate its declared producer schema and semantic requirements, matching run identity, cutoff and security, and verify all referenced artifact hashes. Save new evidence and summary versions beside the stage result. Preserve previous outputs and original documents.

In worker mode, keep all new evidence within the assigned job directory. Do not modify the saved request, review state or upstream originals. Save the service input and output, then exit; the supervising worker validates transport and submits the result. A lost callback is retried from the saved output without starting research again.

Stop after this requested stage and return the result to the Stages view. The user's approval releases the next ready stage. The `following_stages` list records the affected downstream work that needs to be reprocessed and reviewed after this change. Their previous approvals and outputs remain historical until the new dependency chain is approved.

All eleven stages have a user review point. A failed or incomplete source/readiness result can be inspected and corrected, but it cannot release normalization, assumptions, valuation or report generation. Five annual originals, eight completed fiscal quarters, two annual actual revenue/GAAP diluted EPS baselines and five compatible future published annual EPS/revenue periods remain mandatory. User approval does not replace these checks.

API refreshes keep the existing explicit credential authorization and same-day cache rules. Website checks keep the approved Chrome origins and forecast URL templates. Creating a stage job or entering feedback grants no additional credential, website or subscription access.
