# assumptionService

The mandatory readiness policy requires five completed annual report documents, the eight most recent completed fiscal-quarter reports/releases, reported revenue and GAAP diluted EPS for the latest two completed annual years, and five future annual published revenue and EPS forecast periods. A combined annual/Q4 release may cover Q4. Each future metric/year needs at least one reputable compatible estimate group with a truthful publication timestamp or actual observation timestamp at or before as_of. A five-year growth rate, model extrapolation or management guidance does not fill a missing published annual forecast. Historical P/E statistics remain optional. Four publishers is a separate soft quality target. Before any work or cached-result reuse, validate the supplied readiness record and its referenced source/review artifacts. Missing or failed readiness means an immediate failed output with exact issues and no newly generated assumptions, valuation or report. Preserve the upstream gate unchanged; do not turn a model forecast into a gate-passing published observation. This rule applies to standalone calls too and overrides older permission to continue through missing required forecasts.

Read service.json first, then config.json and the input/output schemas. This folder contains agent instructions and strict JSON contracts only. It is not an implemented service, data fetcher or valuation engine.

Validate the submitted input before work. Reject unknown parameters. Resolve each artifact reference relative to the submitted input JSON file. Read the referenced files; verify the producer service, schema version, producer output schema, content hash when supplied, as_of, company and security. Reject evidence published after the analysis cutoff. A saved valid upstream output is sufficient: do not require an orchestrator or call a live upstream service. Return a clear issue for a missing, mismatched or invalid reference.

Financial numbers stay in points with stable IDs, units, periods, basis, origin and source/input references. Reuse a point ID only for the same observation; never overwrite source evidence. Resolve references across the saved input ledgers and the points produced by this service. Preserve source records needed by downstream readers. A null value is not zero.

Validate output shape before delivery. Apply the semantic checks listed in config.json as an explicit agent review; passing JSON Schema alone does not prove source accuracy, arithmetic or financial judgment. Set partial when useful work remains but a requested item is incomplete, failed when no valid useful output can be produced, and complete only when the requested checks and coverage pass. Record sources, issues and artifacts in their envelope arrays. Do not claim these agent-reviewed checks are implemented automated business tests.

The files in examples/ are clearly labelled synthetic or partial contract illustrations. They are not market research, forecasts, calibrated assumptions or investment recommendations. tests/cases.json specifies schema-validation cases only; business code is deferred.

Select published forecast anchors and justify scenario assumptions

Prefer fresh comparable published five-fiscal-year forecasts. Keep management guidance distinct from consensus. All five published revenue/EPS years must already exist before this service starts. Do not extrapolate missing years. Any later authorized scenario change must remain an assumption derived from those published anchors; it cannot repair missing readiness coverage. An agent may exercise justified judgment; it may not choose arbitrary values to complete a table or reach a preferred share price.

Create separate bear, base and bull operating paths. Each selected forecast says whether it is externally published, management guidance, a model forecast or missing. Retain all rejected observations and their reasons. One trustworthy estimate group for every required metric/year can satisfy horizon coverage; fewer than four publishers still requires a visible soft-target limitation. The soft target is four accepted reputable publishers. Count verified independent estimate groups separately; do not call shared or unknown feeds independent.

WACC needs sourced or justified funding weights and costs, with a clear derivation and sensitivity. ROIC needs an explicit NOPAT/invested-capital definition, available historical observations and relevant benchmarks, plus a justified future assumption. A supported proxy or explicit user rate remains an assumption with its limitations. Do not reuse the prior MU example's illustrative rates as facts. WACC, business ROIC and investor target annual returns serve different purposes.

If inputs.user_assumptions is supplied with service=user, validate the referenced file against schemas/user_assumptions.schema.json. Only explicit user_input/user_override points are accepted there; preserve their period, units, basis, date, IDs and rationale. Treat them as requested assumptions, not independently verified source facts.

Output only newly produced assumption/model points, selection records and calculation explanations. Keep upstream IDs and artifact references so a downstream agent can resolve the complete chain without copied provider payloads or an orchestrator. Include unresolved WACC/ROIC and unsupported forecast years explicitly rather than fabricating them.

The bundled producer contract at fixtures/normalizationService.output.schema.json validates the supplied normalization artifact without requiring a sibling service folder. Its data remains evidence supplied to this service; the service does not invoke the producer.

Standalone fixtures

The referenced files under fixtures/ are success-shaped or partial fictional producer outputs, packaged locally for contract inspection without an orchestrator. Their company/security IDs and cutoff agree. They are not results of a live pipeline execution. Validate these files against their producer contracts and inspect the synthetic-fixture issue before treating them as example inputs. No values in this packet are proposed financial defaults.
