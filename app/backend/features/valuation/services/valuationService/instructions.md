# valuationService

The mandatory readiness policy requires five completed annual report documents, the eight most recent completed fiscal-quarter reports/releases, reported revenue and GAAP diluted EPS for the latest two completed annual years, and five future annual published revenue and EPS forecast periods. A combined annual/Q4 release may cover Q4. Each future metric/year needs at least one reputable compatible estimate group with a truthful publication timestamp or actual observation timestamp at or before as_of. A five-year growth rate, model extrapolation or management guidance does not fill a missing published annual forecast. Historical P/E statistics remain optional. Four publishers is a separate soft quality target. Before any work or cached-result reuse, validate the supplied readiness record and its referenced source/review artifacts. Missing or failed readiness means an immediate failed output with exact issues and no newly generated assumptions, valuation or report. Preserve the upstream gate unchanged; do not turn a model forecast into a gate-passing published observation. This rule applies to standalone calls too and overrides older permission to continue through missing required forecasts.

Read service.json first, then config.json and the input/output schemas. This folder contains agent instructions and strict JSON contracts only. It is not an implemented service, data fetcher or valuation engine.

Validate the submitted input before work. Reject unknown parameters. Resolve each artifact reference relative to the submitted input JSON file. Read the referenced files; verify the producer service, schema version, producer output schema, content hash when supplied, as_of, company and security. Reject evidence published after the analysis cutoff. A saved valid upstream output is sufficient: do not require an orchestrator or call a live upstream service. Return a clear issue for a missing, mismatched or invalid reference.

Financial numbers stay in points with stable IDs, units, periods, basis, origin and source/input references. Reuse a point ID only for the same observation; never overwrite source evidence. Resolve references across the saved input ledgers and the points produced by this service. Preserve source records needed by downstream readers. A null value is not zero.

Validate output shape before delivery. Apply the semantic checks listed in config.json as an explicit agent review; passing JSON Schema alone does not prove source accuracy, arithmetic or financial judgment. Set partial when useful work remains but a requested item is incomplete, failed when no valid useful output can be produced, and complete only when the requested checks and coverage pass. Record sources, issues and artifacts in their envelope arrays. Do not claim these agent-reviewed checks are implemented automated business tests.

The files in examples/ are clearly labelled synthetic or partial contract illustrations. They are not market research, forecasts, calibrated assumptions or investment recommendations. tests/cases.json specifies schema-validation cases only; business code is deferred.

Calculate from the supplied evidence and assumptions

Read and validate both saved input outputs. Resolve their point/source ledgers as one dependency graph without changing or duplicating the financial definitions. Use config.json for reviewed formulas, method routing, metric definitions and DCF explanations. Expressions describe the mathematics; never execute arbitrary expression text. This contract does not implement the future deterministic engine.

Always assess P/E and FCFF DCF. Assess SOTP when distinct businesses support separate economics; assess other configured methods when relevant or requested. Record why a method is complete, partial, unsupported or unsuitable. Method selection never authorizes a new provider request or a hidden numerical assumption. Request missing inputs from their owning service or leave the method incomplete.

For each calculated point, record formula ID, ordered input IDs, full-precision result and substituted arithmetic. Maintain consistent units, currency, periods, accounting basis and enterprise-versus-equity ownership. Future-price rows are grouped by scenario, then year. Current DCF value is distinct from future sale prices and entry-price thresholds.

Apply the DCF walkthrough: forecast FCFF; identify long-term profit, growth and reinvestment using ROIC; calculate the post-forecast value; discount dated cash flows and post-forecast value; add separately valued assets; deduct debt, reserves and other claims once; divide by explicitly defined economic shares. Show the origins of WACC and ROIC. Explain terminal-value share and one-variable sensitivities in plain language. Do not imply either rate is a forecast return on the stock.

Annual DCF share prices require future financing, cash, distributions and share-count schedules. Do not hold present net cash fixed or compound current value at WACC to invent those annual prices. Missing inputs block dependent calculations while unrelated valid methods can continue. Never average incompatible methods or change assumptions merely to make their answers agree.

Use options.investor_hurdle_rates from the validated request as explicit return targets. If corresponding points are supplied in the assumptions artifact, preserve and reconcile them. Do not load assumptionService/config.json or use an unstated fallback rate; this service must work from its supplied artifacts and local contracts.

Standalone fixtures

The referenced files under fixtures/ are success-shaped or partial fictional producer outputs, packaged locally for contract inspection without an orchestrator. Their company/security IDs and cutoff agree. They are not results of a live pipeline execution. Validate these files against their producer contracts and inspect the synthetic-fixture issue before treating them as example inputs. No values in this packet are proposed financial defaults.

A date-based calculation may have no numeric point inputs. In that case its calculation_steps entry must provide typed context_refs to saved input artifacts plus the target-time/day-count constants in context_constants. Do not invent a one-year interval when the actual quote-to-target interval differs.

## Summary valuation context

When requested, derive trailing/forward P/E, market value, indicative enterprise value, cash-flow yield, net cash and dividend yield from supplied normalized evidence. Retain exact formulas and input point IDs in the output ledger. Actual shares outstanding and model economic shares have different purposes. Reject non-positive EPS as a meaningful P/E denominator. A five-year average or median P/E requires a consistent dated series, disclosed sampling frequency, contemporaneously available earnings, missing/loss-period counts and no look-ahead. The report service presents these points; it does not calculate or source them.
