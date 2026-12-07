# Portfolio

### PORT-01 · Inspect an imported workbook

As a portfolio owner, I can open Portfolio from any workspace section and see the holdings in the last imported snapshot.

- An empty database shows “No portfolio snapshot yet.” A failed request shows an error and a retry action.
- The overview shows each asset group, its supplied subtotal and the currency or currency limitation. Search finds a holding by name, asset class or source sheet. Filter by asset class and sort either by workbook order or name.
- Opening a holding shows the saved quantity, unit price, currency, source sheet and row, and original formula where supplied. Formulas remain displayed as evidence. Source notes show the supplied issues, original summary, workbook fingerprint and import date.
- The PostgreSQL import keeps all snapshot fields and retains older snapshots. Reimporting identical content succeeds without creating a duplicate or reactivating an older snapshot.

Coverage includes source round trips and a real browser opening a holding and its formula. [PostgreSQL tests](../../app/backend/features/portfolio/tests/test_postgres.py) · [Browser tests](../../app/frontend/tests/screens.browser.mjs)

### PORT-02 · Understand totals, currencies and allocation

As a portfolio owner, I can distinguish a workbook subtotal from a consolidated account value.

- Net worth remains unconsolidated when workbook totals combine currencies or omit property. The view labels the saved price basis, inferred currencies and absent quote dates.
- The equity breakdown uses the workbook’s selected USD-to-GBP conversion for designated source rows. The mix is shown only when all stock positions can be reconciled to the supplied subtotal within 0.01. The largest four positions are shown individually and smaller ones are grouped.
- Presentation rounding affects display only. Editing a plan, sorting holdings and viewing allocations do not refresh a quote or change the source.

Coverage includes missing currency, inconsistent source totals and denomination handling. [Calculation checks](../../app/frontend/src/features/portfolio/tests/test_calculations.mjs) · [Shared presentation model](../../app/frontend/src/features/portfolio/web/model.mjs)

### PORT-03 · Edit a plan across years and devices

As a planner, I can save quantity and price inputs for an imported holding and reopen those inputs from another workspace browser.

- Each source planning year and holding has its own pair of inputs. A blank stays blank, and an explicit zero stays zero. A planned value appears when both inputs are present. Quantities are nonnegative. Liability prices are nonpositive. Finite absolute values are capped at 10¹⁵.
- The value uses quantity × input price in the source currency. A GBX quote divides by 100 for display in GBP. The browser preserves valid edits when moving between years or internal views. Leaving the document with an unsaved edit prompts the user.
- Save creates one PostgreSQL revision scoped to the workbook fingerprint. Competing saves from the same base revision yield one success and one conflict. After a conflict, the current editor retains its unsaved values and can export them before reloading.
- At narrow widths and high browser zoom, the planning table scrolls horizontally to every input. The asset name column stops sticking when it would cover the editable columns.
- Revert restores the last loaded or saved plan. Saving matching content again preserves the current revision. Importing a new workbook keeps earlier draft revisions available by fingerprint.

Coverage includes zero, blank, GBX, liabilities, immutable saved history, competing clients and a page reload. [Browser tests](../../app/frontend/tests/screens.browser.mjs) · [Chrome zoom checks](../../app/frontend/tests/zoom.browser.mjs) · [PostgreSQL tests](../../app/backend/features/portfolio/tests/test_postgres.py)

### PORT-04 · Bring an existing browser plan into the workspace

As a returning user, I can carry a previously saved browser plan to the matching workbook.

- On the same browser origin, Annual plan offers **Load draft from this browser** when the original storage key exists for this workbook. Loading makes it an unsaved editor draft. **Save draft** commits the reviewed inputs. The original storage entry stays available.
- For a different browser or origin, **Export draft** downloads a JSON file containing the format version, workbook fingerprint and planning inputs. **Import draft file** validates the matching workbook, years, holding IDs and numeric ranges before changing the editor.
- A malformed file or mismatched fingerprint produces a visible message. Existing saved revisions and the original workbook remain available.
- To transfer a plan into an existing server draft, export the current draft first if you want to retain a portable copy. Review the imported inputs before saving. PostgreSQL preserves previous saved revisions.

Coverage includes old browser keys, zero versus blank and rejected imports. [Client tests](../../app/frontend/tests/client.test.mjs) · [Browser tests](../../app/frontend/tests/screens.browser.mjs)
