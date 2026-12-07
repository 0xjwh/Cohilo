# Valuation Desk

Valuation Desk keeps the service contracts, review workflow and research tools in this feature. To open the unified application, run `.venv/bin/python -m research_workspace --open` from the workspace root and select **Valuation**. The desktop and container setup is in the [workspace guide](../../../../README.md). [Financial workflow](orchestrator/service.json) · [Browser implementation](../../../frontend/src/features/valuation/) · [Tests](tests/)

The service manifests, instructions, schemas and provider profiles are relative to this feature directory. Financial documents, reports, review jobs, the optional credential file and licensed exports belong under the valuation data root. Its default is `data/valuation` in the workspace, configurable with `WORKSPACE_VALUATION_ROOT`. Within that root, `StockValution` keeps its original spelling and internal directory layout. References inside a saved input or job resolve relative to that document. Run the commands in this guide from the workspace root.

## Open Valuation Desk

- **Browse research.** Expand a ticker in Estimation history, then select a dated estimation. Its Stages, Overview, Evidence and Research chat stay together. Independent forecast and readiness checks appear under Standalone checks; they keep their original dates and results.
- **Start an estimation.** Select **New estimation**, enter a ticker and create its request. Open **Stages** and run an eligible stage. With a configured worker, the API queues a durable job and the worker submits the completed result for validation. Reopening the same record shows its saved status and result. Without a configured worker, a linked project conversation or the copyable prompt provides the original file-based handoff. Creating a request uses no model tokens. The agent applies the project's existing readiness and credential rules.
- **Work in chat.** Open **Research chat** on a record for saved-data questions. The optional Codex mode sends the selected record, question and recent messages via your signed-in local CLI and uses your account. You can also use **Copy research prompt** in a new request and paste it into your usual project chat.
- **Use the desktop conversation bridge.** This optional mode is separate from the deployed background worker. Starting the server inside a Codex project thread links that conversation automatically. The app remembers it on this machine. To choose another thread, launch with `.venv/bin/python -m research_workspace --codex-thread YOUR_THREAD_UUID`. Without a linked conversation, use the copyable prompt. Results saved in chat appear when you revisit the browser.

The deployed app saves new estimation requests in PostgreSQL and exports their original bytes to `StockValution/<ticker>/runs/<run_id>/input.json`. The original whole-request conversation workflow saves its run index as `output.json` in that folder. Background stage execution stores jobs, attempts, leases and validated result documents in PostgreSQL. Original result bytes remain in immutable file bundles and the backend materializes the existing stage-file view after committing the result. Human decisions, prepared stage requests and accepted stage envelopes persist in PostgreSQL. Legacy review files can be imported once and preserved as originals. PostgreSQL also stores browser conversations. See the [API walkthrough](../../../../design/examples/valuation-walkthrough.md) and [worker runbook](../../../../design/runbooks/local-vm.md). To read a browser conversation from the project chat, use `.venv/bin/python -m research_workspace.data_cli valuation history` to find its record ID, then `.venv/bin/python -m research_workspace.data_cli valuation conversation RECORD_ID`.

## Review and rerun stages

Open **Stages** on a saved estimation to inspect the workflow. Each stage shows its input, output, summary, source issues and review status. Expand the JSON panels to inspect the complete saved envelopes. Cached evidence shows its original dates and source identity.

Visual review tables sit above the raw JSON panels. Each row is a variable, with its saved value, any supplied agent suggestion, a typed manual entry and the current final choice. Related sections use separate tables. The free-text feedback box remains available. Numeric ranges, whole numbers, dates, booleans and allowed choices are checked before saving and again by the server. Proposed corrections are saved for the next agent run; source files are never edited by a table control.

Forecast review has separate EPS and revenue tables, with fiscal years as rows and providers as columns. Select a source to update the final value and its attribution immediately. Missing provider cells show the recorded reason. Actual supplied calculations or model proposals appear alongside the sources with their origin and available formula/input references. Manual EPS is entered per share; manual revenue uses full currency units, with the currency shown. Manual and calculated proposals remain separate from published coverage. Save the choices, then review or rerun the stage as appropriate.

The clickable flow diagram shows the workflow dependencies, the current step, approved stages and stages waiting for review. Market data, earnings and forecast acquisition appear as separate branches after company identity. Sending a stage to Codex shows an in-progress indicator while the app waits for a validated result. A prepared request stays marked Ready to send until it is dispatched; unconfirmed delivery stays visible for checking in chat.

The visible workflow checks for updates every five seconds, including results saved from the project chat. It also checks when you return to the tab. New results appear without closing and reopening the app. Refreshes preserve unsaved review text, source choices, expanded sections and cursor position. A finished stage returns for user review before any dependent work proceeds.

| Stage | What to review |
| --- | --- |
| Company identity | Security, currency and fiscal calendar |
| Market data | Quote, dates and market inputs |
| Earnings reports | Downloaded originals, annual and quarterly coverage, and source-linked summaries |
| Forecasts | All provider results, missing figures, exclusions and the chosen EPS/revenue for each future year |
| Data readiness | Mandatory source coverage and exact gaps |
| Normalized data | Units, period mapping, accounting definitions and provenance |
| Assumptions | Chosen forecast anchors and justified scenario inputs |
| Valuation | Calculations, scenarios, sensitivities and input references |
| Numeric review | Source and arithmetic checks |
| Report | Presentation, explanations and evidence links |
| Render review | HTML/PDF layout and navigation checks |

Add a comment or customize the next-run input in a stage, then request a rerun. The app saves a dated stage job carrying the feedback and approved dependencies. Run that job in Codex or copy its prompt into the project chat. The agent saves the requested stage result and returns it for review. Changes mark affected downstream stages as needing new work and approval. Independent source branches follow the workflow dependencies.

In **Earnings reports**, ask for additional summary topics or explanations in the feedback. The agent reuses unchanged original documents and produces a new summary version where the requested instructions changed. In **Forecasts**, inspect every provider and choose the EPS and revenue source for each of the five years. Incomplete choices can be saved as a draft. Approval requires compatible published figures for every required cell, with a consistent EPS basis. Source-data gaps stay visible until they are resolved.

PostgreSQL retains the review revision, output fingerprint, comments, customization and selected point IDs. The standalone file-based workflow keeps `StockValution/<ticker>/reviews/<record_id>/state.json` and numbered revisions. For an existing deployed workspace, stop writers, back up the database and financial volume, migrate the schema and run `python -m research_workspace.features.valuation.backfill`. The command checks each record before committing it. Restore a complete financial archive together with its original source files and saved report assets. The [stage execution instructions](stage-instructions.md) define the same handoff for browser and project-chat work. The review and job JSON contracts are in [domain/schemas](domain/schemas). Original source outputs keep their own versions and remain inspectable.

## Set up the free forecast sources

Start with [provider settings](config/providers.json). **Seven of the 21 providers are enabled.** The other 14 are available for later. Set `enabled` to choose whether a provider participates. Entering a key or password does not select it. The current selection costs **$0**. The future subscription budget is **$200–$300 per year in total**. The paid alternatives and their limitations are in the [provider comparison](services/forecastService/provider-comparison.json).

Use `data/valuation/.env.local` for all seven selected sources. The three API keys and all four website username/password pairs are uncommented. For a website, leave both fields empty to start signed out. `account_type: no_account_needed` marks a public page in the provider settings. `optional_login` also starts with the public page. Both `public_website` and `manual_website` routes receive a public-page check during requested research. The latter also retains user-managed sign-in and export options. Entries for inactive providers are commented.

| Selected source | Fields in `.env.local` | Use |
| --- | --- | --- |
| Equibles | `EQUIBLES_API_KEY` | Try the free estimates API. [Get a free key](https://equibles.com/dashboard/apikeys) |
| Financial Modeling Prep | `FMP_API_KEY` | Keep your existing key. The previous MU check returned an access restriction. |
| Alpha Vantage | `ALPHAVANTAGE_API_KEY` | Keep your existing key. The previous MU check returned two annual periods. |
| Stock Analysis | `STOCK_ANALYSIS_USERNAME`, `STOCK_ANALYSIS_PASSWORD` | The agent can check the free public page with both fields empty. Stock Analysis credits S&P Global for its forecasts. [Data sources](https://stockanalysis.com/data-sources/) |
| Fintel | `FINTEL_USERNAME`, `FINTEL_PASSWORD` | Leave both blank. The agent checks the public forecast table signed out. [Micron’s public table](https://fintel.io/sfo/us/mu) |
| ChartMill | `CHARTMILL_USERNAME`, `CHARTMILL_PASSWORD` | The agent tries the public forecast page signed out and records visible figures or the actual security, login or paywall response. |
| Business Quant | `BUSINESS_QUANT_USERNAME`, `BUSINESS_QUANT_PASSWORD` | The agent checks the requested company’s public estimates page. Website coverage is assessed separately from the free API connector’s Apple sample. |

Git ignores `.env.local`. On a fresh checkout, copy [.env.example](.env.example) to `data/valuation/.env.local`. Website sign-in is user-managed. The API helper uses only the API key or token names explicitly authorized for the selected providers.

The [Chrome inspection list](config/browser_access.json) permits forecast pages on `stockanalysis.com`, `fintel.io`, `www.chartmill.com` and `businessquant.com`. It includes the allowed ticker URL templates. Chrome inspection is read-only and other destinations require your approval before inspection. Sign-in remains under your control. API providers keep their existing API access route. This repository policy guides the agent. Set the ChatGPT extension’s **Site access → On specific sites** in **Chrome → Extensions → Manage extensions → ChatGPT → Details** to the four listed origins. Also manage the approved domains in **ChatGPT Settings → Computer Use → Google Chrome → Manage**. Those ChatGPT domain approvals control prompts and do not themselves configure Chrome’s extension host permissions. Actual platform settings are separate from this JSON file. The agent uses the existing Chrome session without signing you out or switching accounts.

For a permitted export, you can leave the original in the data root’s `private-forecast-exports/` directory. Git ignores that folder. Tell the agent which provider supplied it and where the publisher permits private use. The agent can prepare the import when you request the check.

When you explicitly request a forecast-only run, name the provider keys you authorize. The agent checks the three selected APIs and all four selected forecast websites. `selection.required_access_channels` requires both API and website checks. The agent starts with signed-out public web-reader checks, then tries connected Chrome if the reader is blocked or incomplete. Chrome preserves your existing session. API success and API errors both leave website checks required. Each method’s URL, time and actual response are recorded. Valid cached API results retain their daily reuse policy. For each of the ten figures (revenue and EPS for five years), the comparison shows the values, dates and whether a second independent estimate group was available. Matching figures from a shared feed count once. A single compatible source can meet the existing coverage rule, with its lack of independent confirmation disclosed. [Cross-check policy](services/forecastService/config.json)

## Start here

Use [orchestrator/instructions.md](orchestrator/instructions.md) with a request matching [its input schema](orchestrator/schemas/input.schema.json). [The example request](orchestrator/examples/input.json) shows the envelope. The orchestrator reads each service's instructions and contracts at the appropriate stage and preserves the intermediate outputs.

The workflow is:

`company metadata → market data / earnings / forecasts → readiness gate → normalization → assumptions → valuation → numeric review → report → render review`

Market data, earnings and forecast acquisition can run in parallel after the security is identified. [orchestrator/workflow.json](orchestrator/workflow.json) owns the stage order and bindings; [orchestrator/config.json](orchestrator/config.json) owns workflow defaults.

## Where to change things

| Change | Location |
| --- | --- |
| Overall stage order, handoffs and default options | [orchestrator](orchestrator/service.json) |
| Company/security identity and fiscal calendar | [companyMetaService](services/companyMetaService/service.json) |
| Quote and market inputs used to assess valuation assumptions | [marketDataService](services/marketDataService/service.json) |
| Reported earnings documents, summaries and their cache policy | [earningsReportService](services/earningsReportService/service.json) |
| Published forecast coverage and provider comparison | [forecastService](services/forecastService/service.json) |
| Units, periods, accounting bases and comparable observations | [normalizationService](services/normalizationService/service.json) |
| Explicit scenario assumptions using complete published forecast anchors | [assumptionService](services/assumptionService/service.json) |
| Valuation methods and calculation requirements | [valuationService](services/valuationService/service.json) |
| Report structure, wording, glossary and format requirements | [reportService](services/reportService/service.json) |
| Numerical, source, language and rendered-artifact review | [reviewService](services/reviewService/service.json) |
| Shared vocabulary used by the contracts | [shared/contracts/v1/common.schema.json](shared/contracts/v1/common.schema.json) |

Every service has a manifest, instructions, strict input/output schemas, configuration, examples and positive/negative fixture cases. Open its `service.json` first. Financial evidence and assumptions belong in saved JSON artifacts, not prose hidden inside a renderer.

Downstream requests reference saved upstream outputs using an `artifactReference`. Paths are relative to the submitted request JSON. Before using them, the agent checks the upstream contract, hash when supplied, cutoff and security identity. A service can be used independently when its required upstream artifacts are supplied.

## Confirmed defaults

A run requires five completed annual reports and the eight most recent completed fiscal-quarter reports/releases. A combined annual/fourth-quarter release may cover Q4. It also needs reported revenue and GAAP diluted EPS for the latest two completed annual years. The report presents those two actual years beside five future years.

Five future annual published revenue and EPS forecast periods are mandatory. Each metric/year needs at least one reputable estimate group on a compatible basis with a truthful publication or observation timestamp. A growth-rate forecast, management guidance or model extrapolation cannot fill a missing year. Missing required reports, actuals or forward cells stops the run before assumptions, valuation and report generation or reuse; only a diagnostic output is saved. Four publishers remains a preferred quality target. One legitimate group per required metric/year can support the full horizon with the provider shortfall disclosed. Historical P/E statistics remain optional. Publisher count and independent underlying estimate groups are different measures. [The forecast provider assessment](services/forecastService/config.json) records capabilities, access limitations and the account recommendation order. Provider access is endpoint- and symbol-dependent; the current authorized diagnostic records actual access and usable horizon separately from generic API capability.

Reuse an unchanged saved document/summary when its content hash and summary instruction/schema versions still match. Changed content or summary contracts require a new validated summary. Keep the latest summary for each requested document/fiscal period, rather than dropping older quarters. Prefer selected APIs using existing credentials only when you authorize a refresh and its credential references. Account creation and paid subscriptions remain outside this work.

## Validate the contracts

Use Python 3.10 or later in your chosen environment:

~~~bash
.venv/bin/python -m pip install -r app/backend/features/valuation/requirements-contracts.txt
.venv/bin/python -m research_workspace.features.valuation.tools.validate_contracts --sync-shared
~~~

`--sync-shared` generates byte-identical `schemas/common.schema.json` copies inside service folders. This makes each folder's schemas portable. Edit the authoritative shared contract, then regenerate copies; do not edit generated copies by hand. Run without that flag to check that the bundles remain identical. `--service forecastService` selects one service's contract/fixture checks.

The validator checks schemas, manifests, local references, examples, negative cases and saved readiness-record consistency. The hard-gate release uses version 1.1.0 for changed service envelopes; unchanged metadata/market contracts remain 1.0.0. The original earnings 1.0.0 producer contract is preserved locally for historical cache validation; old outputs are never relabelled. It does not call providers, run business services, calculate a valuation or certify that financial evidence is correct.

From the workspace root, run the domain and provider-helper tests against temporary stores and fictional contract fixtures.

```sh
.venv/bin/python -m unittest discover -s app/backend/features/valuation/tests
.venv/bin/python -m unittest discover -s app/backend/features/valuation/tests/tools
```

Two additional regression cases check the original November 2026 MU forecasts and report collection. To include them, set `WORKSPACE_TEST_VALUATION_HISTORY` to the directory containing that saved `StockValution` tree when running the domain suite. All test writes use temporary directories.

## Existing reports and legacy material

[StockValution](../../../../data/valuation/StockValution/README.md) remains the report folder. Its ticker folders retain separate HTML and PDF outputs. Open a report's HTML file in a full browser for its interactive controls and exports; editor previews can restrict downloads. If downloads are blocked, use the report's Show JSON or Show HTML option, then copy the displayed text and save the copied text to a JSON file.

The original migration retained the previous specification, MU-specific programs and full report history under `archive/valuation/legacy_v1.2.1/`. Historical directories are optional in a checkout and are excluded from deployment releases. The migration manifest records and verifies the original file hashes. They are not dependencies of the new agent contracts. MU revision 3 remains visible in the report folder, together with its original input and source review. Its valuation date remains 25 October 2026; the expanded overview uses market data from 30 October and issuer evidence checked on 1 November.

Valuation Desk reads the existing report in its archived compatibility format. New runs use service output envelopes and the generic report-view schema. Dated validation records, where supplied with the historical archive, belong under `archive/valuation/validation/`.

## API keys and source selection

Choose providers in [config/providers.json](config/providers.json). The profile records selected APIs, website access methods and permitted sample files. The setup table above lists the current defaults. Each API still needs an authorized check of the key, endpoint access and usable periods.

Open the valuation data root’s `.env.local` file and enter your chosen key values there. [.env.example](.env.example) lists the supported variable names and `.env.local` is ignored by Git. Fiscal.ai Street Consensus uses `FISCAL_AI_API_KEY`. Do not put key values in provider JSON, saved reports or chat.

The workflow is agent-operated. The manual provider-check helper reads credentials for the providers explicitly selected for a check and saves daily cached evidence. After saving a key, explicitly request a refresh and authorize the named file and variables for that run. A request JSON saved at the workspace root can include these options:

~~~json
{
  "provider_profile_path": "app/backend/features/valuation/config/providers.json",
  "credential_file_path": "data/valuation/.env.local",
  "authorized_credential_env_names": ["FMP_API_KEY"]
}
~~~

These fields belong inside the request's `options` object; they are not a complete request. Paths are relative to that request JSON. An agent may use only the references you authorize for the requested task. A provider without an authorized/configured key is recorded separately from an API call that was attempted but rejected. No silent fallback to legacy web estimates or an old saved report is permitted. Daily API responses, including provider errors, are reused under [config/api_cache.json](config/api_cache.json); a missing or invalid saved response is not a cache hit. Readiness must pass before a report cache can be reused. Historical reports keep their original sources until a new requested run succeeds.

## Reading long JSON in VS Code

VS Code supports JSON folding without an extension. Use the gutter arrows to collapse an object or array. On Mac, **⌘K then ⌘0** folds all, **⌘K then ⌘J** unfolds all, **⇧⌥F** formats the document, and **⇧⌘O** jumps to a property. The Outline view is another way to browse the structure. These are VS Code's [JSON editing features](https://code.visualstudio.com/docs/languages/json) and [documented shortcuts](https://code.visualstudio.com/shortcuts/keyboard-shortcuts-macos.pdf).

Hover over schema-backed fields for descriptions. Keep the service `.json` files strict JSON: comments are not accepted by the contract validator. JSONC is useful for a separate annotated scratch copy or VS Code settings, but switching a contract to “JSON with Comments” does not make its comments valid for this project. Formatting remains an explicit action; saving does not automatically rewrite your files.

## How a later run finds previous earnings work

When you request a later run, the agent checks the ticker's `latest_run.json` for `earnings_output_path` and `earnings_output_content_hash`. After verifying the producer contract, hash and security, it supplies that saved output explicitly to the earnings stage. A previous reference that you supplied yourself takes precedence. The document/summary hashes and versions then determine reuse versus regeneration. This discovery is performed by the agent during a requested run; it is not an automatic background refresh.

## Latest MU evidence and summary

Open the [expanded report](../../../../data/valuation/StockValution/MU/HTML/MU_20261025T231553Z_r3.html) for the market and valuation summary, or the [five-year earnings overview](../../../../data/valuation/StockValution/MU/evidence/earnings/index.html) for FY2022-FY2026 originals and per-document summaries. The latest issuer release is also saved. The overview links directly to the downloaded statement pages.

The visible historical report retains its dated forecasts and source limitations. The current provider-check diagnostics are separate: they do not replace or relabel those old report figures. Historical P/E statistics are optional; the new readiness gate requires five future forecast years and two completed annual actual periods.

## Daily provider checks

[tools/fetch_provider_data.py](tools/fetch_provider_data.py) is the manual API acquisition helper. Its saved result covers API acquisition only. A complete forecast check also checks every selected website and records those outcomes before declaring source acquisition finished. For a forecast-only request, use `--forecast-only` and supply the selected, authorized API names with `--providers`. The helper saves redacted responses under `StockValution/{ticker}/provider_data/{London-date}/{UTC-timestamp}/`. Each request has parameters without secrets, an HTTP/provider result, retrieval time and SHA-256. Successes and provider errors are both cached. A changed key has a different non-secret fingerprint. Missing or corrupted cached evidence fails instead of silently repeating a request already recorded today.

~~~bash
.venv/bin/python -m research_workspace.features.valuation.tools.fetch_provider_data --forecast-only --symbol MU --providers fmp alphavantage equibles --credential-file data/valuation/.env.local
~~~

For a cache-only check, append `--offline-only`. It makes zero network requests and fails any request with no valid same-day cache. [config/api_cache.json](config/api_cache.json) records the policy. The helper collects evidence only; its HTTP success is not a passed financial readiness gate or a generated valuation report.

The 16 November MU access test and exact missing forecast years are indexed by [provider_data/latest_test.json](../../../../data/valuation/StockValution/MU/provider_data/latest_test.json). FMP returned a valid AAPL control quote but restricted the tested MU endpoints. Alpha Vantage returned two future annual forecast rows (FY2027/FY2028), so the required five-year forward horizon failed. No report is produced for that failed attempt.

## Test five forecast years before buying access

The coverage checker reads saved evidence and prints a coverage summary and any gaps. It writes a timestamped `coverage.json` under the ticker's provider folder with all ten cells (annual revenue and EPS for five fiscal years), evidence hashes, dates, EPS basis and contributor counts. Exit code 0 means at least one supplied feed presented all ten cells on a consistent EPS basis. Exit code 1 means none did. The orchestrated readiness review separately verifies financial comparability, provenance and the required historical documents and actuals.

### Test an FMP sample offline

FMP says its sales team can provide sample datasets. Ask for the original JSON returned by the Starter plan for Nasdaq-listed Micron (MU), using `/stable/analyst-estimates?symbol=MU&period=annual&page=0&limit=10`. Request consensus revenue and diluted EPS for FY2027 through FY2031, fiscal period ends, currency and units, GAAP or adjusted EPS, the sample date and the analyst count for each figure. Ask which plan can reproduce this response. [FMP sample policy](https://site.financialmodelingprep.com/faqs) · [Contact FMP](https://site.financialmodelingprep.com/contact)

Save the original reply and run the command below from the workspace root. It reads local files, counts the numeric estimates and writes a dated diagnostic showing the evidence and any gaps.

```bash
.venv/bin/python -m research_workspace.features.valuation.tools.check_forecast_coverage --symbol MU --exchange NASDAQ \
  --first-year 2027 --period-ends 2027-09-02 2028-08-31 2029-08-30 2030-08-29 2031-08-28 \
  --fmp-sample "path/to/mu-annual.json"
```

For a check against the vendor's definitions, add `--fmp-context "path/to/vendor-context.json"`. Use the fields below, copying the details from FMP's confirmation. Keep the original confirmation alongside the response. For `sample_sha256`, use the hash shown in the first diagnostic under `providers[0].evidence`. The two unit labels mean whole currency units for revenue and currency per share for EPS.

```json
{
  "sample_sha256": "<SHA-256 of the original response>",
  "symbol": "MU",
  "exchange": "NASDAQ",
  "endpoint": "/stable/analyst-estimates",
  "period": "annual",
  "currency": "USD",
  "revenue_unit": "currency",
  "eps_unit": "currency_per_share",
  "eps_basis": "<gaap or adjusted, as confirmed by FMP>",
  "as_of": "<vendor-confirmed date or timestamp with timezone>"
}
```

If a definition is unknown, keep it unresolved. An ambiguous year-end, missing value or undocumented EPS basis needs clarification before the sample can support a valuation. A successful sample demonstrates coverage on the sample date. Access through your own key requires a separate authorized check.

### Other provider samples

**Website or vendor exports.** In the provider profile, `licensed_sample` stays `null` until a permitted file is available. Each configured sample names its original file, a CSV in the layout below, and the provider's permission reference. Both paths are relative to the profile file. An example for an original supplied in the documented CSV layout is:

```json
{
  "original_path": "../../../../../data/valuation/private-forecast-exports/vendor-estimates.csv",
  "csv_path": "../../../../../data/valuation/private-forecast-exports/vendor-estimates.csv",
  "permission_reference": "Vendor email permitting private local analysis and storage, retained with the original export"
}
```

Replace the permission example with a reference to the actual terms or correspondence. When the CSV is mapped from a different original, also record the original's SHA-256 in `mapped_from_sha256` and preserve both files. Use `--provider-profile app/backend/features/valuation/config/providers.json` with the coverage checker's ticker, exchange and five fiscal-period arguments to inspect the selected files offline. A website login, screenshot or filename alone cannot establish the accuracy, accounting basis or permitted use of an estimate.

**Fiscal.ai.** Use the [Street Consensus endpoint](https://docs.fiscal.ai/docs/api-reference#street-consensus), which carries Zacks analyst estimates. Fiscal.ai documents up to five years and says personal API plans exclude Street Consensus. If you have a key entitled for MU, set `fiscal_ai` to `enabled: true` in [config/providers.json](config/providers.json) and add `FISCAL_AI_API_KEY` to `.env.local`. Then run from the workspace root:

```bash
.venv/bin/python -m research_workspace.features.valuation.tools.fetch_provider_data --symbol MU --providers fiscal_ai \
  --fiscal-exchange NASDAQ --credential-file data/valuation/.env.local
.venv/bin/python -m research_workspace.features.valuation.tools.check_forecast_coverage --symbol MU --exchange NASDAQ \
  --first-year 2027 --period-ends 2027-09-02 2028-08-31 2029-08-30 2030-08-29 2031-08-28 \
  --fiscal-ai-run "path/to/run.json"
```

Use the run path printed by the first command. If Fiscal.ai gives you a sample before purchase, substitute `--fiscal-ai-sample "path/to/street-response.json"` for `--fiscal-ai-run`. This needs the original Street Consensus JSON response for MU. The other Fiscal.ai endpoint supplies their model forecasts and guidance.

**S&P Visible Alpha.** Request a dated, licensed consensus export or sample. The [documented S&P/Kensho API](https://docs.kensho.com/llmreadyapi/api) is another way to obtain estimates with the relevant entitlement. This implementation uses a local CSV with one row per fiscal year and metric. Map the vendor's fields to these columns and retain the original export alongside it:

```csv
company_key,currency,period_type,fiscal_year,period_end,metric,value,unit,basis,analyst_count,as_of
```

For MU use `NASDAQ_MU`, `USD` and `annual`. Use `revenue,currency,revenue` for the metric, unit and basis of total revenue in full currency units. For diluted EPS use metric `eps`, unit `currency_per_share` and basis `gaap` or `adjusted` as defined by the vendor. Use the same EPS basis throughout the file and a date or timestamp from the source for `as_of`. If a period or contributor count is unavailable, leave it missing so the checker can flag it. Run the coverage command above with `--visible-alpha-csv "path/to/mu-consensus.csv"` in place of, or alongside, the Fiscal.ai evidence flag. Export checking runs locally without provider credentials. Both candidates remain optional.

Ask vendors for the ten cells in the command above, with period end, metric definition, units, EPS basis, observation date and contributing analyst counts per cell. The period ends follow [Micron's fiscal calendar rule](https://investors.micron.com/static-files/236af4a3-d99f-4287-b088-09721d0f6ace). If a provider returns placeholder calendar dates, the checker surfaces the mismatch for review.

The [forecast fallback proposal](services/assumptionService/forecast-fallback-proposal.md) explains how assumptions could be evaluated if published coverage is still short. It is a proposal for a separate policy decision. The current workflow requires all five published forecast years.

## Latest 16 November source attempt

The [failed readiness record](../../../../data/valuation/StockValution/MU/runs/MU_20261116T112507Z/output.json) records the current result: FY2029-FY2031 forward revenue/EPS estimates are absent, so normalization, assumptions, valuation and reporting were skipped. [latest_attempt.json](../../../../data/valuation/StockValution/MU/latest_attempt.json) identifies this attempt separately from the historical October report.

The [new earnings output](../../../../data/valuation/StockValution/MU/evidence/earnings/runs/MU_earnings_20261116T110137Z/output.json) contains five annual documents, eight fiscal-quarter releases, and the FY2025/FY2026 actual baseline. [Quarter metrics](../../../../data/valuation/StockValution/MU/evidence/earnings/runs/MU_earnings_20261116T110137Z/quarter_metrics.json) and compact source-linked summaries are saved in the same timestamped run folder. The previous earnings run and historical report remain available.

Filed documents can be amended or corrected, and IR download URLs can serve replacement content. During a requested run, check the official index for new quarters, amendments or corrections, and conditionally revalidate mutable IR downloads. An HTTP304 plus a matching local SHA-256 reuses the saved original and summary. Changed source bytes trigger validated replacement/review; source-content summaries are regenerated when their relevant content or summary instructions/schema changes. This uses document identity, source checks and hashes, not timestamps alone. The [SEC documents post-acceptance corrections and deletions](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data).
