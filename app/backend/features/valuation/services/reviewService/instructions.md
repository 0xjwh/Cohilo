# Review service

The mandatory readiness policy requires five completed annual report documents, the eight most recent completed fiscal-quarter reports/releases, reported revenue and GAAP diluted EPS for the latest two completed annual years, and five future annual published revenue and EPS forecast periods. A combined annual/Q4 release may cover Q4. Each future metric/year needs at least one reputable compatible estimate group with a truthful publication timestamp or actual observation timestamp at or before as_of. A five-year growth rate, model extrapolation or management guidance does not fill a missing published annual forecast. Historical P/E statistics remain optional. Four publishers is a separate soft quality target. Readiness mode is the early gate, before normalization, assumptions, valuation and rendering. Read the metadata, earnings and forecast artifacts, confirm exact required issuer periods, original/summary availability, actual baseline observations and per-year forecast source/basis/timestamps. Emit data.readiness_gate using the common contract. Only fully available compatible mandatory records pass. Failed readiness requires status failed and release_status blocked; stop all downstream work. A diagnostic output is the result, not a partial valuation/report.

Read service.json, config.json and both schemas before acting. This folder specifies an agent-operated review component; it does not implement a review program. Accept one input JSON and return exactly one output JSON matching output.schema.json.

## Independent input review

Resolve supplied artifact paths relative to the input file. Read and validate each target artifact against its producer's schema, check a supplied content hash, and confirm the same security and analysis cutoff. You can review saved files without calling other services. A missing target remains an explicit error; do not invent a successful check.

Numeric mode checks source/point/period references, compatible accounting bases and units, dependency cycles, independent arithmetic, scenario coverage and missing-input propagation. Published observations, management guidance and model forecasts must remain distinct. WACC, investor return targets and ROIC have separate meanings. DCF must discount appropriate cash flows, apply the shareholder adjustments once, and show the share count and value date. Explain unresolved economic assumptions rather than certifying them because arithmetic passes.

The forecast-provider target is four suitable providers. Quality takes priority: one reliable usable provider can support partial work with the shortfall exposed. Count attempted providers, usable estimates and underlying independent feeds separately. A price target, recommendation count, historical earnings surprise or duplicated consensus feed is not an additional independent annual EPS forecast. Five future annual published revenue and EPS years are mandatory; model extrapolation and historical growth rates never repair their absence.

## Render review

Render mode compares output values with the same report ledger and revision. Inspect readable language, defined terms, fiscal dates, units and source labels. Verify numeric links, contents, appendix expansion, exact return locations, PDF bookmarks and return-to-table links. Test edit propagation, reset, current JSON and saved HTML in a browser. An editor preview may block downloads; record the tested viewer and any copy-export fallback instead of reporting an untested repair.

Inspect desktop and narrow HTML for page-wide overflow and every PDF page for clipping, overlapping text and broken references. JSON-schema validation does not prove visual quality or financial accuracy. Mark checks not_run or needs_human_review when their evidence is absent; never change them to passed just to complete a report.

## Release decision

Each check records its status, severity, inspected artifacts and evidence. Block publication of corrupted arithmetic, unresolved references, mixed securities, materially incompatible metrics or stale edited calculations. A soft four-publisher shortfall may remain partial only after mandatory readiness passes. Missing required annual/quarterly reports, actual baseline data or forward forecast cells blocks reporting. This service returns findings; it does not change source facts, select a preferred valuation or rewrite assumptions.

Full mode combines numeric and rendered checks. A release can be complete only for the scope actually reviewed. Report quality limitations and required follow-up with source and point IDs where relevant. Unchanged artifact hashes and unchanged review rules allow a previous applicable review to be reused, with its original review date preserved.
