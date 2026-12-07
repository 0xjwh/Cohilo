# Forecast fallback proposal

**Status: discussion only; inactive.** This walkthrough does not change the current [assumption instructions](instructions.md), schemas or configuration. Today's gate still requires five published future annual revenue/EPS periods, five annual reports, eight completed fiscal-quarter reports/releases and two annual actual revenue/GAAP diluted EPS baselines. Missing coverage stops the run. Reading or approving this document alone does not enable a fallback or authorize a retest.

## What would change

A separately approved, versioned mode could retain nearby published forecasts and calculate the remaining years from supported business drivers. Every calculated year would say **model forecast**, with its assumptions and arithmetic visible. It would never be presented as another analyst's forecast or counted as an independent provider.

Suggested eligibility for that future mode: retain all existing historical-document and actual-baseline requirements, and require compatible published revenue and EPS for at least the nearest two future fiscal years. This two-year minimum is a proposed policy choice, not a claim that two years make a forecast reliable. With those anchors, years three through five could be modelled only after the checks below pass. With fewer anchors or unsupported drivers, stop with the exact missing items.

The existing five-published-year mode would remain available and unchanged. A fallback run would have a distinct gate/version, output label and cache identity; a failed strict gate would never be rewritten as passed.

## Inputs and evidence quality

Use a frozen cutoff and verified company, security, fiscal calendar, currency and share definition. Preserve original documents, provider responses, observation/publication dates, hashes and versions. Follow the existing daily API cache policy during an explicitly authorized refresh.

The minimum modelling packet would contain:

- The required annual and quarterly history, including revenue, costs, margins, taxes, cash flow, investment and share counts needed by the selected method. Two annual revenue/EPS baselines alone are insufficient for an operating model.
- Comparable nearby published forecasts, including accounting basis, currency, period, analyst counts when available and independent-feed assessment. Management guidance remains separately labelled. Unknown GAAP/adjusted comparability cannot be repaired by averaging.
- Evidence for each material driver: historical ranges and cycle position, dated management disclosures, published estimates or relevant benchmarks. Explain why that evidence supports a future assumption; a citation does not turn an assumed rate into a reported fact.
- A share-count and accounting-adjustment bridge. Annual diluted weighted-average shares, period-end shares and the current trading share count have different purposes.

Keep rejected observations and reasons. Four publishers stays a soft quality target. Neither multiple websites using one feed nor a provider's historical forecast rows create extra independent future coverage.

## How the forecast would be built

First preserve the published anchors unchanged. Then select one supported revenue method and build the income, share and cash schedules around it. Do not extend peak EPS with a single compound growth rate merely to complete the horizon.

The proposed formula plan would state units, signs, timing and ordered input IDs. For business bucket `b` and fiscal year `t`:

| Step | Exact relationship | Required explanation |
| --- | --- | --- |
| Revenue, where comparable shipment data exists | `revenue[b,t] = revenue[b,t-1] × (1 + shipment_growth[b,t]) × (1 + realized_price_per_unit_growth[b,t])`; `revenue[t] = sum(revenue[b,t])` | Consistent shipment units; price includes any stated mix effect. Buckets must reconcile to total revenue. |
| Revenue, where that detail is unavailable | `revenue[t] = revenue[t-1] × (1 + revenue_growth[t])` | The growth path needs dated anchors and a cycle-based rationale. Do not invent shipment or price detail. |
| Operating profit | `gross_profit[t] = sum(revenue[b,t] × gross_margin[b,t])`; `EBIT[t] = gross_profit[t] − R&D[t] − SG&A[t] + other_operating_items_net[t]` | Reconcile all operating expenses; avoid subtracting costs already included in gross margin. |
| Earnings | `pretax_profit[t] = EBIT[t] + interest_income[t] − interest_expense[t] + other_nonoperating_items_net[t]`; `common_net_income[t] = pretax_profit[t] − tax_expense[t] − income_attributable_to_noncontrolling_interests[t] − preferred_dividends[t]` | Separate financing, tax losses and unusual items. `tax_expense = pretax_profit × effective_tax_rate` is usable only with a supported tax treatment. |
| EPS | `diluted_EPS[t] = (common_net_income[t] + dilution_numerator_adjustments[t]) / annual_diluted_weighted_average_shares[t]` | Reconcile any required convertible-security adjustments, dilution, buybacks, their funding and loss-year dilution treatment. Do not assume adjustments are zero without checking. Shares cannot be chosen to achieve an EPS target. |
| Operating cash for a later DCF, if supported | `FCFF[t] = EBIT[t] × (1 − operating_tax_rate[t]) + depreciation_and_amortization[t] − capital_expenditure[t] − change_in_operating_working_capital[t]` | FCFF means cash available to debt and equity funders. Its schedules must reconcile; EPS alone does not supply them. |

EBIT is operating profit before financing and tax. R&D is research and development; SG&A is selling, general and administrative expense. A dilution numerator adjustment can restore the after-tax interest saved when convertible debt is assumed to become shares; whether any adjustment is needed must be checked for the security.

If only total gross margin is supported, use `gross_profit = total_revenue × total_gross_margin` rather than inventing bucket margins. Any gradual move toward a mid-cycle driver must disclose the target and annual weights: `driver[t] = (1 − weight[t]) × anchor_driver + weight[t] × supported_mid_cycle_driver`. Both target and weights are explicit assumptions, not automatic defaults.

Build GAAP and adjusted earnings separately. An adjusted EPS bridge requires identified adjustments and their tax effects; do not compare it with GAAP EPS as one series. If an anchor's implied margin is calculated from `published_EPS × assumed_shares / published_revenue`, label the margin as derived using assumed shares. It is not a published margin.

Missing cash-flow drivers would leave DCF unavailable. WACC (the combined funding return used to discount operating cash) and future ROIC (the business's after-tax return on invested capital) would require their own evidence, definitions and sensitivities; this proposal supplies no rates or terminal assumptions.

## MU: down, base and up logic

These are hypotheses to test against source evidence, not current MU forecasts. No financial inputs or prices are proposed here.

| Case | Business path to investigate | Consequences to reconcile |
| --- | --- | --- |
| Down | Weaker demand or excess supply; shipment or realized-price pressure; slower adjustment of production costs. | Lower margins and inventory cash consumption; committed capital spending may continue despite weaker earnings. |
| Base | Demand, pricing, product mix and costs move toward a supported mid-cycle relationship. | Explain the transition from published anchors; avoid carrying an unusually strong or weak quarter indefinitely. |
| Up | Stronger demand or higher-value mix, supported by feasible capacity and customer demand. | Expansion can require investment and working capital before cash arrives; constrain margins and shipment growth by credible operating limits. |

If using HBM, other DRAM and NAND buckets, reconcile them without counting HBM again inside total DRAM. Avoid applying the same mix benefit both to realized prices and to a separate revenue uplift. Explain what evidence would invalidate each case. Do not assign probabilities without a defensible method.

## Traceability and checks against actuals

Every financial observation or assumption needs a stable point ID, value/unit/scale, fiscal period, basis, origin, evidence anchors and rationale. Each calculated result also needs a versioned formula ID, ordered input IDs, exact substituted values, result and a plain-language explanation. A reader should be able to follow `model EPS → net income → revenue/margins/taxes/shares → evidence and explicit assumptions` without opening narrative notes to discover hidden inputs. Missing values remain null; source records remain unchanged.

Before accepting the proposed mode:

1. Tie historical inputs to statements and reconcile revenue buckets, net income/EPS, weighted shares, cash, debt, capital spending and working capital. Show fiscal-year/quarter alignment and amendments. Do not assume annual diluted EPS exactly equals four rounded quarterly EPS values.
2. Replay the method at historical cutoffs using only evidence available then; compare each available forecast horizon with later actuals on the same basis. Preserve the actual vintage used. Revised facts or later commentary cannot leak into the earlier forecast.
3. Report signed revenue error `(forecast − actual) / abs(actual)` when actual revenue is nonzero, absolute EPS error and errors in material margins/cash drivers. Avoid percentage EPS errors around zero or losses. Compare with simple predeclared benchmarks, such as unchanged drivers and any genuinely saved consensus vintage.
4. Set error tolerances and acceptance reasons before judging results; keep a holdout period where feasible. Record failed cases, cycle coverage and sample size. If suitable historical vintages are absent, say validation is unavailable; do not claim a backtest passed. Five years of history does not automatically span a full memory cycle.
5. Check scenario consistency, capacity limits, loss/tax treatment, dilution, financing and cash needs. Review sensitivities to the largest drivers. After each new release, compare the frozen forecast with actuals and explain changes in price, volume, mix, costs or timing.

If material schedules do not tie, assumptions lack evidence, validation cannot support the claimed use, or results depend on unsupported inputs, the fallback is not ready. Save exact diagnostics rather than a completed report.

## Owners and approval sequence

Source services collect evidence and report gaps. `normalizationService` owns units, currencies, periods and accounting-basis reconciliation. `assumptionService` selects anchors, justifies scenario drivers and supplies the formula plan. `valuationService` executes the deterministic financial equations and any separately supported valuation. `reviewService` checks evidence, arithmetic and model limitations; `reportService` presents supplied results. The orchestrator validates each handoff and enforces the selected gate. A standalone service must enforce the same rules.

Activation would require explicit user agreement on the mode, minimum anchors and validation standard, followed by reviewed contract/config changes and positive/negative fixtures. Because the current gate stops before normalization, a future fallback workflow would need an explicit evidence-eligibility stage before normalization and a model-readiness review before valuation/reporting. No service could silently bypass the current gate. Retesting or generating model values comes after those decisions; this document performs neither.
