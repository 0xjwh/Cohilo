# normalizationService

The mandatory readiness policy requires five completed annual report documents, the eight most recent completed fiscal-quarter reports/releases, reported revenue and GAAP diluted EPS for the latest two completed annual years, and five future annual published revenue and EPS forecast periods. A combined annual/Q4 release may cover Q4. Each future metric/year needs at least one reputable compatible estimate group with a truthful publication timestamp or actual observation timestamp at or before as_of. A five-year growth rate, model extrapolation or management guidance does not fill a missing published annual forecast. Historical P/E statistics remain optional. Four publishers is a separate soft quality target. Before any work or cached-result reuse, validate the supplied readiness record and its referenced source/review artifacts. Missing or failed readiness means an immediate failed output with exact issues and no newly generated assumptions, valuation or report. Preserve the upstream gate unchanged; do not turn a model forecast into a gate-passing published observation. This rule applies to standalone calls too and overrides older permission to continue through missing required forecasts.

Read service.json first, then config.json and the input/output schemas. This folder contains agent instructions and strict JSON contracts only. It is not an implemented service, data fetcher or valuation engine.

Validate the submitted input before work. Reject unknown parameters. Resolve each artifact reference relative to the submitted input JSON file. Read the referenced files; verify the producer service, schema version, producer output schema, content hash when supplied, as_of, company and security. Reject evidence published after the analysis cutoff. Read inputs.readiness_review and require its readiness gate to pass before normalization. A saved valid upstream output is sufficient: do not require an orchestrator or call a live upstream service. Return a clear issue for a missing, mismatched or invalid reference.

Financial numbers stay in points with stable IDs, units, periods, basis, origin and source/input references. Reuse a point ID only for the same observation; never overwrite source evidence. Resolve references across the saved input ledgers and the points produced by this service. Preserve source records needed by downstream readers. A null value is not zero.

Validate output shape before delivery. Apply the semantic checks listed in config.json as an explicit agent review; passing JSON Schema alone does not prove source accuracy, arithmetic or financial judgment. Set partial when useful work remains but a requested item is incomplete, failed when no valid useful output can be produced, and complete only when the requested checks and coverage pass. Record sources, issues and artifacts in their envelope arrays. Do not claim these agent-reviewed checks are implemented automated business tests.

The files in examples/ are clearly labelled synthetic or partial contract illustrations. They are not market research, forecasts, calibrated assumptions or investment recommendations. tests/cases.json specifies schema-validation cases only; business code is deferred.

Normalize evidence without inventing economics

Read the referenced company metadata, earnings reports, forecasts and market data. Missing optional forecast or market files can yield a partial output; missing security identity or unusable required filings must not be hidden. Preserve raw_points exactly, including displayed scale and source basis. Produce new points and a transformation record for each converted or reconciled observation. Follow the unit, currency, fiscal-period, ADR/share and cash-flow-definition rules in config.json.

Do not turn GAAP into adjusted earnings by relabelling it. Do not substitute CFO-minus-capex for FCFE or FCFF. Do not annualize a partial period, infer an ADR ratio, change the share basis, or fill a missing FX rate without supported inputs. Retain unresolved series separately and exclude them from compatible forecast groups with reasons.

Every transformation names raw input IDs, output ID, exact expression, substituted arithmetic, source/target classifications and justified conversion constants. Currency or security ratios that are financial observations must refer to sourced rate/ratio points rather than unexplained constants. Classify independent estimate feeds separately from websites; use the producer's verified group evidence, never guess independence.

Standalone fixtures

The referenced files under fixtures/ are success-shaped or partial fictional producer outputs, packaged locally for contract inspection without an orchestrator. Their company/security IDs and cutoff agree. They are not results of a live pipeline execution. Validate these files against their producer contracts and inspect the synthetic-fixture issue before treating them as example inputs. No values in this packet are proposed financial defaults.

Retain the quote timestamp, price type and market-state context with the normalized quote ID. Valuation needs this context for exact time-to-target calculations. The historical-years default follows the request/collection default of one completed year; older comparisons are optional additional evidence, not an undocumented requirement.

The input target_currency comes explicitly from company metadata security.price_currency unless the user selects another valuation currency. Preserve raw reporting currency. All currency transformations belong here: use sourced FX/date conventions, and mark affected values unavailable if a rate is missing. Do not leave a later valuation service to silently reconcile price and reporting currencies.
