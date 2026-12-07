# Dashboard

A monitor connects one question to a repeatable source check. The browser and deployed Dashboard CLI share a PostgreSQL board, including its verified observations, source evidence and notification acknowledgments.

### DASH-01 · Propose a monitor from a question

As a researcher, I can describe the figure or earnings event I want and inspect a candidate before saving it.

- Accept a question alone or a question with a public URL. Show the publisher, proposed definition, matched passage and reporting period when available.
- For an ambiguous series, retain the ambiguity and request the missing scope. Verify the candidate against publisher content before creating the watch. A preview leaves the board unchanged.
- For earnings, bind the issuer and fiscal period. A release for another quarter cannot mark the watch as published.

The proposal, source-discovery and earnings tests cover ambiguous terms, issuer mismatches, failed candidates and a specific table column on a dated page. [Proposal tests](../../app/backend/features/dashboard/tests/test_proposal.py) · [Question tests](../../app/backend/features/dashboard/tests/test_question_watch.py) · [Earnings tests](../../app/backend/features/dashboard/tests/test_earnings.py)

### DASH-02 · Save, edit and recover sources

As a monitor owner, I can edit a source definition and keep the last working version until its replacement passes validation.

- Create a watch from a validated definition. For an edit, include its current revision. Competing edits produce a conflict.
- Replay the configured primary and fallback sources and show the outcome of each. Persist successful settings, evidence and observation in one transaction.
- An invalid selector or failed edit preserves the saved definition. When a source changes during monitoring, surface acquisition failures, try compatible fallbacks and retain the last verified value.

Configuration tests cover stale revisions, concurrent refreshes and edits, failed validation and series changes. Board tests exercise fallback recovery and source-specific evidence. [Configuration tests](../../app/backend/features/dashboard/tests/test_config.py) · [Board tests](../../app/backend/features/dashboard/tests/test_board.py)

### DASH-03 · Inspect evidence, check history and value changes

As a reader, I can trace a displayed figure to the original publisher response.

- Show the observed value, unit, observation timestamp, reporting period when known and publisher link. Keep individual acquisition attempts with their diagnostics.
- Retrieve the original HTML response by SHA-256. Show the first valid reading and subsequent numeric changes, including revisions to a period and reversions to an earlier value.
- Keep unchanged observations in the full check history. Changing the series or units begins an independent baseline and preserves earlier readings.

The change-history tests reopen a store after revisions, fallbacks and incompatible-unit edits. The PostgreSQL importer verifies the original response against its saved hash. [Change-history tests](../../app/backend/features/dashboard/tests/test_changes.py) · [PostgreSQL tests](../../app/backend/tests/test_postgres_board_journal.py)

### DASH-04 · Refresh, arrange and follow alerts

As a board owner, I can move a card, refresh one or all watches and acknowledge a release.

- Persist positions after reloading. A concurrent refresh preserves layout edits. A watch lease allows a single active check and prevents a stale worker from overwriting the result.
- The default board view follows available width as browser zoom or window size changes: narrow windows use a flowing list with full card text. An explicit Canvas or List selection remains selected during subsequent resizing. Automatic reflow preserves saved card positions.
- Configuration dialogs remain editable in short zoomed windows: their header and actions scroll with the fields when pinning them would obscure the form.
- Run due checks on the configured cadence. Manual watches wait for a request. Keep a verified release link with its issuer, fiscal period and alert.
- Emit one alert per distinct due event or release. Preserve the acknowledgment and notification ID across restarts.

The [zoom browser checks](../../app/frontend/tests/screens.browser.mjs) cover live board reflow and reachable configuration fields. The PostgreSQL tests launch simultaneous claims and read migrated acknowledgments. Board tests cover timer selection, dates without times, issuer releases and alert deduplication. [Board tests](../../app/backend/features/dashboard/tests/test_board.py) · [PostgreSQL tests](../../app/backend/tests/test_postgres_board_journal.py)

### DASH-05 · Bring an existing board into the deployed workspace

As an operator, I can move the complete SQLite board to PostgreSQL and verify that its history still belongs to the same monitors.

1. Stop the standalone Dashboard server and other board writers. Keep the original database and its backup. Configure the destination's `DATABASE_URL` and apply the workspace migrations.
2. From the repository folder, run `python -m research_workspace.manage import dashboard /path/to/board.sqlite3`. Supply the board selected by `DASHBOARD_DB` if it differs from `data/dashboard/board.sqlite3`.
3. Check the returned row counts for monitors, history, notices and evidence. Open a historical observation and inspect its original response. The import preserves monitor order, positions, revisions, notice IDs and acknowledgment flags. An interrupted standalone process's in-flight lease ends at cutover.
4. Use `python -m research_workspace.data_cli dashboard board` to read the deployed board from chat. The standalone `board.py` keeps using its selected SQLite file.

Import reads a consistent SQLite snapshot and commits the complete destination transaction after validation. Retrying the identical source preserves subsequent deployed edits. A different source or an occupied destination produces an error. The offline test compares both stores, reopens evidence, makes a new edit and retries the import. [PostgreSQL tests](../../app/backend/tests/test_postgres_board_journal.py)
