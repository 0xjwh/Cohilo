# Trading Coach

The journal records trades, rules, derived calculations and dated reviews. The active application stores immutable journal revisions and chart evidence in PostgreSQL. Each trade keeps its own inputs, sizing basis and review history.

### TRADE-01 · Capture a setup and follow it through closing

As a trader, I can preview an incomplete plan, save it, open it and close it when exit details are known.

- Preview leaves persistent journal state unchanged. Saved trades receive stable IDs. Reopening the journal preserves those IDs and trade revisions.
- An open trade requires entry information. A closed trade also requires exit time and price. Reject an exit before entry, mixed timezone conventions and non-finite inputs.
- Persist the sizing balance when opening a trade. Updating the default balance later preserves that trade's historical size.
- A stale revision produces a conflict. For two concurrent edits of the same revision, one commits and the other must reload. A failed change preserves the earlier state.

The lifecycle tests exercise status changes, input failures, open-position sizing and previews. The PostgreSQL test races two editors and verifies the saved revisions. [Journal tests](../../app/backend/features/trading/tests/test_store_routes.py) · [PostgreSQL tests](../../app/backend/tests/test_postgres_board_journal.py)

### TRADE-02 · Review calculations and change trading rules

As a trader, I can understand the risk calculations and compare my trades with rules I can edit.

- Show entry, stop and target assumptions, applied risk budget, leverage cap, size, margin and reward to risk when sufficient inputs exist. Distinguish recorded and derived units.
- Preserve a row-specific risk budget, source notes, missing inputs, workbook formulas and disclosed assumptions. Include each identified trade once in aggregate counts. Mixed currencies and unknown commission prevent a combined monetary total.
- Rule changes require the current rules revision. Recalculate local checks and mark earlier agent assessments stale when their evidence fingerprint differs.
- Keep the sample mean and observed win rate tied to the saved closed trades and their available results.

The journal suite tests stale saves and updated checks. The optional original-workbook reconciliation suite compares known rows and covers missing fees, mixed currencies and fixed historical balances. [Journal tests](../../app/backend/features/trading/tests/test_store_routes.py) · [Workbook reconciliation tests](../../app/backend/features/trading/tests/test_workbook_reconciliation.py)

### TRADE-03 · Read and explicitly refresh price context

As a trader, I can inspect previously saved candles and choose when to retrieve new ones.

- Opening the chart reads its cache. A new request requires an explicit refresh and validates the supported symbol and bounded date range.
- Each saved response retains the exact bytes, request identity, venue, retrieval time and SHA-256. Validate saved evidence before presenting candles. Record missing days, future-window limitations, unsupported pairs and source errors.
- Reuse a verified same-day success or error. Concurrent attempts for the same request share one acquisition in the deployed repository. Failure or missing data returns an unavailable state with the issue.

Chart tests use deterministic response fixtures. PostgreSQL tests import raw bytes and issue concurrent requests with a stubbed upstream failure. [Chart tests](../../app/backend/features/trading/tests/test_market.py) · [PostgreSQL tests](../../app/backend/tests/test_postgres_board_journal.py)

### TRADE-04 · Request and retain a coaching review

As a trader, I can compare rule-based checks with a review I explicitly authorize for a selected trade.

- A local preview runs deterministic rule checks. Review mode selects setup or completed-trade evidence as appropriate.
- An agent review requires explicit consent for sending trade and rule evidence. If the CLI or review is unavailable, surface the failure before saving a review.
- Verify the review fingerprint against the current rules and saved trade at commit time. Preserve the original review evidence in the journal revision and omit its private evidence payload from the public trade summary.

The route tests check the consent boundary without calling an agent. Journal tests reject reviews that raced with a trade edit and mark saved reviews stale when the rules change. [Route and journal tests](../../app/backend/features/trading/tests/test_store_routes.py) · [PostgreSQL tests](../../app/backend/tests/test_postgres_board_journal.py)

### TRADE-05 · Import a private journal with its original evidence

As an operator, I can move an existing standalone journal and reopen it with the same source records, trades and analyses.

1. Stop the local writer and retain the original Trading Coach data directory. Configure the destination's `DATABASE_URL` and apply migrations.
2. From the repository folder, run `python -m research_workspace.manage import trading /path/to/.trading-data`. Include `journal.json`, `history/`, `workbook-source.json` and `market-cache/` when available. The extraction can initialize a journal when there is no current journal JSON.
3. Check the returned counts for source files, journal revisions, chart requests and raw responses. The deployment preserves source JSON and historical files byte-for-byte under their relative paths. It stores chart evidence by digest and reuses imported success/error records.
4. Verify the trade IDs, rules and revision and inspect a saved chart. Keep the separately held source workbook and original directory with the operator's backups.

A conflicting revision, mismatched evidence hash or missing referenced response aborts the transaction. A repeat of the identical import preserves later deployed changes. A changed source or a previously occupied destination produces an error. [PostgreSQL tests](../../app/backend/tests/test_postgres_board_journal.py)
