# Report service

Present the two supplied annual actual periods beside the five future annual published forecast periods. Label reported GAAP diluted EPS, forecast EPS basis, fiscal dates and sources explicitly. Preserve all five annual documents and eight quarterly releases as evidence context. Do not substitute a modelled forecast for a missing published year or invent historical P/E statistics.

The mandatory readiness policy requires five completed annual report documents, the eight most recent completed fiscal-quarter reports/releases, reported revenue and GAAP diluted EPS for the latest two completed annual years, and five future annual published revenue and EPS forecast periods. A combined annual/Q4 release may cover Q4. Each future metric/year needs at least one reputable compatible estimate group with a truthful publication timestamp or actual observation timestamp at or before as_of. A five-year growth rate, model extrapolation or management guidance does not fill a missing published annual forecast. Historical P/E statistics remain optional. Four publishers is a separate soft quality target. Before any work or cached-result reuse, validate the supplied readiness record and its referenced source/review artifacts. Missing or failed readiness means an immediate failed output with exact issues and no newly generated assumptions, valuation or report. Preserve the upstream gate unchanged; do not turn a model forecast into a gate-passing published observation. This rule applies to standalone calls too and overrides older permission to continue through missing required forecasts.

Read service.json, config.json, schemas/input.schema.json and schemas/output.schema.json before acting. This is an agent-operated component. There is no implemented business-service program in this folder.

## Standalone execution

Accept one input JSON file. Resolve referenced paths relative to that file. Read each upstream output and validate its producer schema, content hash when supplied, company/security identity and analysis cutoff. A saved set of valid inputs is sufficient; do not call other services or fetch market data during rendering. Return exactly one output JSON object matching output.schema.json. Do not place prose outside it.

## Build one report view

Use the supplied company, normalized ledger, assumptions, valuation results and review findings. Financial numbers belong in the ledger and table cells reference point IDs. Text must distinguish company-reported facts, published forecasts, model choices and calculations. An assumption is never a quotation from an external source.

Use config.json input_bindings to resolve the supplied valuation periods, entry-price records and return-target point IDs. Build the horizon and return-target columns from those records; do not use a report-local year count, hurdle-rate list or sourcing threshold. Preserve the upstream coverage target, attempted/usable/independent counts, quality flags and limitations. If a mandatory report, actual baseline or published forecast is missing, stop without rendering or reusing a current report. Optional metrics may show an explicit limitation; upstream disagreements require review.

The report must explain each method in plain English. For DCF, show the present value of the explicit forecast, the present value of later cash flows, operating business value, additions/deductions for shareholders and the per-share calculation. Explain how WACC changes discounting and how long-term ROIC changes reinvestment at the chosen growth rate. State whether the rates were calculated from sourced inputs or selected assumptions. The terminal-value share is a proportion of operating value, not a probability or investment return.

Use presentation.json as the authoritative presentation specification and summary_metrics.json for the summary metric definitions. Resolve values from supplied ledger points; show requested missing ratios with a reason. Do not manufacture a five-year P/E average without its defined historical sample and coverage record. Introduce necessary terms before using them. Group valuation tables by Bear, Base and Bull, then by fiscal year. Use a dated title such as "Model value as of ..."; a saved report must not describe an old valuation as today's live value. Source gaps remain visible even when formulas validate.

## Navigation and formats

Generate stable section, table, row, cell, point-detail and source anchors. Every number-to-detail link needs a return target. HTML remembers the exact clicked location; each detail also lists the tables that use that value. Opening a link must reveal a collapsed appendix. Contents, source references and appendix links work without external data access.

PDF requires native internal links, a clickable contents page, document-outline bookmarks and explicit return-to-table links. PDF is a fixed view of the supplied revision. Do not represent its links as editable calculation controls.

HTML editing, reset, JSON export and saved HTML must preserve original source facts and the immutable baseline. Recalculate dependent points and update displayed arithmetic and input references after edits. Invalid inputs make dependent values unavailable. The actual historical quote remains separate from a what-if return-calculation price.

Browser downloads can be blocked by an editor preview even when edits work. Explain that exports should be opened in a normal browser and provide an in-page copy-export fallback. Do not disable editor security or claim that a preview can silently write files. Check the viewer actually used before claiming its download behavior has been repaired.

## Reuse and review

Check mandatory readiness before fingerprinting or cache reuse. Fingerprint the effective input content, presentation/instruction versions and requested formats. Reuse existing artifacts only when readiness has passed and those inputs are unchanged. A refreshed source or changed rules creates a new identified revision; do not overwrite historical evidence. Source-document summaries are owned by earningsReportService and must not be regenerated by this service.

Render HTML and PDF from the same validated view. Validate financial references and exact arithmetic, then inspect desktop/mobile HTML and every PDF page. Report schema validation, financial review, browser testing and visual review separately. A failed format is not a successful export. Emit partial status with the specific missing work when a useful view remains.

The compatibility schema for the existing MU snapshot lives at archive/valuation/legacy_v1.2.1/equity_valuation_spec/schemas/report_view.schema.json, relative to the workspace root. It is not retained as this service's local schema. This folder's schemas/report_view.schema.json is the distinct new generic report-view contract; schemas/output.schema.json defines its service output envelope. Archived tools apply only to historical formats and are not a hidden live-data pipeline or a dependency of this service.
