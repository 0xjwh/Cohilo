# Trading Coach

Trading Coach is a local Cohilo tab for recording a setup, checking it against editable rules and reviewing the completed trade. Start the workspace from the workspace root with `.venv/bin/python -m research_workspace --open`, then select **Trading Coach**.

The initial journal imports the two identified BTC/USD trades from **Tarding Log.xlsx**, Journal rows 9–10. The original workbook stays unchanged. Its source hash, formulas, notes, missing values and known spreadsheet issues are retained in `data/trading/workbook-source.json`. Example rows without a symbol or direction are excluded from actual trade statistics.

## Use the journal

Create a planned trade with its ticker/pair, intended entry, stop, target, risk, strategy, thesis and invalidation condition. Preview checks without saving, or save the draft and return to it. Change its status to open when entered. A closed trade requires an exit price and date/time. Commission must be explicitly recorded, including zero when there was none. Empty commission prevents a net result from being reported as complete.

The Rules view controls starting balance, maximum risk, minimum reward to risk, maximum leverage, required setup notes and chart context. Its strategy, pattern, session, mood, mistake and symbol lists begin with the workbook's Config sheet and can be edited. The workbook supplied dropdowns and sizing formulas but no minimum reward to risk or coaching thresholds: the 1% maximum risk, 2R minimum and 10× maximum are clearly identified as editable application defaults. Reviews compare against current rules, not an assertion about the rules in force at the original trade date.

Planned trades follow the current starting balance. Imported, open and closed trades retain the balance used for sizing when imported or first opened, so later settings changes do not rewrite historical size or P&L. Explicit changes to a trade's prices, quantity or risk recalculate that trade and preserve the prior version. The source spreadsheet remains separate. Review snapshots are marked stale after their relevant trade inputs or rules change.

## Calculations and evidence

The workbook's risk budget is its starting balance multiplied by the row risk fraction, except for an explicit row override. Row 9's 99.98 override is preserved. Risk-based units equal budget divided by absolute entry-to-stop distance. Notional is units multiplied by entry. The leverage setting follows the workbook: the smaller of entry divided by stop distance and the row leverage cap. Margin is notional divided by that leverage setting. New cases also enforce the notional leverage cap in both sizing branches; this additional guard does not change the two imported results.

When actual executed quantity is provided, it replaces the derived quantity for P&L and actual risk. Otherwise the interface identifies quantity as derived, not verified against broker executions. Net P&L is directional price change multiplied by units, less recorded commission. Realized R divides net P&L by initial actual stop risk; a separate risk-budget multiple remains available. Reward to risk and break-even win rate exclude fees. MAE/MFE R values are direction-aware multiples of stop distance; the original signed source percentages remain preserved separately. Account return uses the trade's sizing balance, not the price change percentage.

The two imported results reproduce approximately −203.88 and −1.76, totaling −205.64. The app includes both trades in statistics and does not reproduce the workbook's summary formulas that accidentally omit row 9. The original expected-value formula error remains documented. The app reports the sample mean rather than claiming a reliable forward expectancy. Mixed-currency monetary results are not summed.

Source timestamps lack a timezone. Calendar dates are usable for daily chart context, but exact intraday placement is not established. Account currency is not specified in the workbook; USD is an explicit application assumption for the BTC/USD records. Row 9's recorded MAE is above a worse exit and remains flagged rather than silently changed. Source execution labels describe price relationships; they do not prove slippage, order omission or the cause of a loss.

## Price chart

The chart module serves cached public Coinbase daily candles for supported cryptocurrency/USD pairs. The default view includes seven days before entry and seven days after exit, with context editable. Open trades have no invented future prices. UTC market candles remain distinct from the workbook's timezone-naive timestamps and from the user's execution venue.

Reading a chart makes no network request. Refresh explicitly fetches candles and saves source URLs, response bytes, hashes, retrieval time and outcomes. Identical same-day success or error requests are reused. Missing or corrupted evidence produces an unavailable state rather than fabricated candles. Unsupported symbols retain that limitation. The chart does not place trades or access broker accounts.

## Coaching and agent review

Rule checks run locally and are explicitly labelled **rule-based**. They inspect missing setup context, risk and reward thresholds, leverage, timestamp uncertainty, recorded mindset and, after closing, execution relative to the original stop and observation inconsistencies. Setup-only checks on a historical trade exclude exit information from their narrative. They do not validate the original market thesis or predict returns.

The optional agent review uses the installed, signed-in local Codex CLI. Before requesting it, the interface must ask the user to confirm sending the selected trade and rules to their signed-in Codex account; the API requires `consent: true`. The review receives only that supplied evidence. Tool use, browsing, plugins, shell commands and project instructions are disabled for the child model. Setup mode removes retrospective trade fields. Successful reviews and their exact evidence are saved locally. Missing sign-in, sandbox restrictions, timeouts and other failures return a visible error and leave rule-based checks available. CLI sign-in alone does not prove a review can complete.

The real agent path was tested on the imported February 3–5 BTC/USD trade after the user explicitly approved sending that trade and the current rules to their signed-in Codex account. The model produced a review addressing the undocumented trigger, the exit beyond the stop, the adverse-excursion inconsistency and a specific next-trade habit. The response and its exact input evidence were saved locally. A normal desktop launch is needed when an enclosing execution sandbox prevents the CLI from starting.

## Data and API

This folder contains the controller, PostgreSQL repository and shared validation, calculations, coaching and chart code. Its [frontend](../../../frontend/src/features/trading/) owns the interface. The app listens only through the local workspace and checks host, origin, request size and explicit routes. The workspace stores journal revisions and original chart evidence in PostgreSQL. The standalone file store uses `data/trading/journal.json` for current records and `data/trading/history/` for previous revisions. Keep this directory private and backed up with the workbook. Test stores use temporary directories.

| Route | Purpose |
| --- | --- |
| `GET api/state` | Trades, rules, source issues, formulas and current local sign-in availability |
| `POST api/trades` | Save `{trade, revision}` with conflict detection |
| `POST api/rules` | Save `{rules, revision}` with conflict detection |
| `POST api/preview` | Return `{trade, analysis}` for unsaved `{trade}` |
| `POST api/analyze` | Save local checks for `{id, mode?}` |
| `POST api/agent-review` | Request a real model review for `{id, mode?, consent:true}` |
| `GET api/chart?id=…` | Read cached candles only |
| `POST api/chart/refresh` | Refresh candles for `{id, before_days, after_days}` |

Run tests from the workspace root with `.venv/bin/python -m unittest discover -s app/backend/features/trading/tests -v`, then the workspace integration suite with `.venv/bin/python -m unittest discover -s app/backend/tests -v`.

To run the optional checks against a workbook extraction, set `TRADING_TEST_WORKBOOK_SOURCE` to the path of a test copy of `workbook-source.json`.
