# Portfolio

Open **Portfolio** in Cohilo to inspect the imported workbook, review its source and edit an annual plan. The shared frontend serves this section at `/portfolio/`.

**Overview** shows holdings by asset class. Search, change the sort order, or select a row to inspect its saved values, inferred currencies and source formulas. The equity mix uses the supplied workbook conversion and requires reconciliation to its subtotal. The original summary combines currencies and omits property. Source notes retain those limitations.

**Annual plan** accepts independent quantity and price inputs for the years in the snapshot. Blank inputs remain unplanned, and an explicit zero remains zero. London prices use GBX, with position values expressed in GBP. Liabilities use negative balances. **Save draft** stores a new PostgreSQL revision for this workbook. Another browser can reopen the same saved plan. After a conflicting save, export your edits before reloading the latest revision.

### Bring a browser draft across

1. From the repository folder, import the workbook snapshot with `.venv/bin/python -m research_workspace.manage import portfolio /path/to/snapshot.json`. The importer preserves source fields and the original workbook SHA-256. Repeating the same import preserves newer snapshots.
2. Open **Annual plan**. When using the same browser, scheme, hostname and port as the previous app, select **Load draft from this browser**. The reader looks for `research-portfolio-plan-v1:<workbook SHA-256>`.
3. When moving to a different address or browser, open the original local workspace and select **Annual plan → Export draft**. In the destination workspace, select **Import draft file** and choose that JSON export.
4. Review the imported year and holding inputs, then choose **Save draft**. A malformed export or a different workbook fingerprint produces an error. Importing a draft never removes the original browser copy.

### Storage and interfaces

This folder contains the HTTP controller, PostgreSQL repository and standalone snapshot reader. The source workbook remains a separate file. PostgreSQL stores immutable snapshot JSON, the currently selected snapshot and revisioned drafts. The three tables are defined in [the portfolio migration](../../migrations/050_portfolio.sql). The legacy file reader accepts `data/portfolio/snapshot.json` for explicit local import. Browsing performs no acquisition or financial refresh.

| Route | Response or request |
| --- | --- |
| GET `/portfolio/api/portfolio` | The saved current snapshot, or an empty state |
| GET `/portfolio/api/draft?fingerprint=…` | Workbook fingerprint, current revision and its planned inputs |
| PUT `/portfolio/api/draft?fingerprint=…` | Submit the expected revision and draft. A stale revision or inactive workbook returns 409 |

Changes to portfolio behavior should cover its [stories and acceptance criteria](../../../../design/stories/portfolio.md). Run the shared calculation checks with `node --test app/frontend/src/features/portfolio/tests/test_calculations.mjs` from the repository folder. Run `.venv/bin/python -m unittest discover -s app/backend/features/portfolio/tests -v` for the Python tests. They use temporary fixtures. Set `WORKSPACE_TEST_DSN` to a disposable PostgreSQL database to exercise the concurrent-save test.
