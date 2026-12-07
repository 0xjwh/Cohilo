# Dashboard

A local dashboard for monitoring public figures and company earnings from chat or the browser. Each watch has a movable card, a source trail and a refresh history. Chat and the browser operate on the same saved board.

Open **Open Cohilo.command** in the workspace root to see this board alongside Information Hub and Valuation Desk. [Combined workspace guide](../../../../README.md)

## View and edit monitor configurations

Open [Configurations](http://127.0.0.1:8765/configurations) from the board to inspect the saved watches. Each definition shows its source URLs in order, HTML locator, matching text, extraction rules and refresh timer. Earnings watches also show the issuer, fiscal period and which sources check the calendar or results.

To add a watch, enter a question such as “What is the annual UK CPI rate?” or “When will [company] next report earnings?” The source link is optional. Supplying a link starts the check on that page. With the link blank, the dashboard looks for a publisher and previews the reading and its source before you save. Include the comparison period when a page gives multiple rates (for example, annual UK CPI). The local builder reads the page and proposes an editable definition. Review the matched passage, value and period before saving. A request that cannot be matched reliably can be refined in the editor or in chat.

Saving fetches the configured sources again, including fallbacks, and checks the current pages against their rules. The draft becomes active only after validation succeeds. If an edit fails, the form keeps the changes for correction, and the saved watch continues with its previous settings. Editing an explicit metric locator requires it to match on the current page. Clearing the locator lets the app learn a new one from the matching rules. If another session changes the definition during editing, reopen the latest version before applying an edit.

## Source discovery and value history

For a question without a link, the dashboard recognizes a few official series directly. For other questions it asks the signed-in local Codex CLI to identify relevant public pages using web search. If the CLI is unavailable it tries a public search through DuckDuckGo. A general lookup sends the question. If the suggested pages fail validation, the dashboard can make one follow-up AI lookup with the attempted public URLs and their extraction diagnostics. The dashboard fetches the suggested publisher pages and tests the extraction against their actual HTML. The source search details show which pages were tried and why a candidate failed. A question with multiple interpretations can be refined without supplying a URL. When a generic label depends on the specific page, a saved page title or heading is also checked on subsequent refreshes. For a dated HTML table, the definition can store the exact value and date column headings. Each refresh finds the newest eligible row and records the selected cell, reporting date and unit.

Open **Value history** on a metric card or in its configuration to see the first recorded number and each change afterward, newest first. Each entry shows the previous and updated values, their reporting periods, observation times and publisher links. A revision to the same period and a later return to an earlier number both appear. Checks that find the same numeric value remain in the full check log. Reconfiguring a card for a different series or incompatible unit starts a new baseline and preserves the original readings. The view includes earlier saved observations and records changes as they are observed at refresh time.

## Use it in chat

| Request | What happens |
| --- | --- |
| “What is the annual UK CPI rate? Check every day.” | The dashboard finds the ONS bulletin, verifies the monthly reading and proposes a daily watch. |
| “Track the annual CPI change on this page: [link].” | Chat reads the publisher’s HTML, identifies the exact series and reporting period, saves the extraction rule, and runs the first check. |
| “Refresh CPI” or “Refresh my entire dashboard.” | The board checks the selected watches and records the outcome of each attempt. |
| “Refresh CPI every six hours” or “Turn the CPI timer off.” | The watch switches between timed and manual checks. |
| “Watch Micron’s next earnings and tell me when the report is downloadable.” | Chat resolves the upcoming fiscal period and issuer sources. The timeline shows the announced date when available. A verified release produces a board notification with the publisher’s PDF or HTML report. |
| “What changed, and where did that number come from?” | Chat can show the full numeric change history, previous checks, matched text and original HTML. |

Open the workspace from its root folder. In the browser, drag a card by its handle, or focus the handle and use arrow keys. Shift moves in larger increments. Positions persist across sessions. The list view is also available on narrow screens.

## Start the board

From the workspace root, run the shared app and open the Dashboard tab. Its chat command is `.venv/bin/python -m research_workspace.data_cli dashboard`. Both use the workspace PostgreSQL board. [Workspace setup](../../../../README.md)

To run a separate SQLite board, start its standalone server with the command below. General AI-assisted source discovery uses the local Codex CLI when available.

```sh
.venv/bin/python -m research_workspace.features.dashboard.board serve
```

Open [the local board](http://127.0.0.1:8765/). Chat can start it for you. It listens on your Mac’s loopback address. The server runs due checks while the browser is closed. With the computer asleep or the server stopped, the next server run catches up each overdue watch once. The alternative one-shot scheduler entry point is `.venv/bin/python -m research_workspace.features.dashboard.board tick`. New metric watches default to manual refresh.

The board saves earnings-due and results-available notifications, and chat can read them back. Date-only announcements trigger on that date in the computer’s local time zone. The board preserves explicit release times and offsets. Enable **Desktop alerts** in the Notifications panel to receive browser notifications while a board tab is open. A scheduled message in chat requires a chat automation for that particular request.

## How a figure gets onto the board

A metric definition gives a source URL, the series label and optional rules for the number, unit and period. The extractor locates the relevant visible HTML element, saves its selector locally and validates the text on each refresh. If the element moves, it looks for a unique match and saves the replacement locator. Ambiguous or missing data produces a diagnostic. The latest card retains its last verified figure and observation time after a failure.

A refresh tries the primary page, saved alternatives, and relevant links it can discover on those pages, including citations that name the watched series. A successful discovered source joins the fallback list. During a chat refresh the agent can also search the wider web, check that another publisher reports the same series and reporting basis, then save its independently verified URL and recipe. The local timer can replay those rules and explore linked pages. Question-only configuration uses web search during setup. Broader recovery of an existing watch can also run in an active chat or a separately requested agent automation. A page that requires client-side JavaScript may need its publisher’s static release or another source.

**Source details** shows the source URL, retrieval time, quoted passage, locator, extraction method and content hash. Metric observations distinguish a unit read from the page from one supplied in the definition. Check history retains failed attempts. The database holds the exact HTML response bytes by SHA-256. Earnings dates and release links each preserve their own evidence, even when they come from different pages. For a linked PDF, verification checks the file signature and attributes the fiscal period to the issuer’s link. A verified HTML release containing reported figures is also usable.

## Folder structure

This folder contains the standalone launcher, examples, tests and domain modules. Its `controller.py` serves the workspace HTTP API and `repository.py` implements PostgreSQL storage.

| Path | Purpose |
| --- | --- |
| `board.py` | JSON command-line interface used by chat. |
| `domain/sources.py` | Public-page fetching, HTML extraction, source locators, and bounded PDF probes. |
| `domain/earnings.py`, `domain/report_links.py` | Issuer/period matching, earnings dates and published-release verification. |
| `domain/discovery.py`, `domain/proposal.py`, `domain/engine.py` | Build definitions from page content, validate edits, refresh watches and discover fallbacks. |
| `domain/store.py` | SQLite persistence, saved positions, original evidence, history, timers and deduplicated alerts. |
| `domain/server.py` and [web assets](../../../frontend/src/features/dashboard/web/) | Local JSON API, due-watch worker and browser board. |
| `examples/`, `tests/` | A runnable CPI definition and isolated regression tests. |
| `data/dashboard/board.sqlite3` (workspace root) | Your local board, created on first use. The default path is independent of the shell’s working directory. |

The default store belongs to this app. Set `DASHBOARD_DB` or pass `--db PATH` before a command to use another board. Stop the server and other writers before copying the database for a backup.

## Standalone commands and input

Run these SQLite commands from the workspace root. Users can make the same requests in ordinary language. The `configurations` command returns the editable definitions and their revisions. `propose "question"` finds a source and drafts a definition. `propose URL "what to monitor"` uses an explicit source. Pass its `definition` to `save` to validate and create the watch, or pass an edited definition to `update ID REVISION` to replace an existing one.

```sh
.venv/bin/python -m research_workspace.features.dashboard.board board
.venv/bin/python -m research_workspace.features.dashboard.board configurations
.venv/bin/python -m research_workspace.features.dashboard.board save app/backend/features/dashboard/examples/uk-cpi.json
.venv/bin/python -m research_workspace.features.dashboard.board refresh ID
.venv/bin/python -m research_workspace.features.dashboard.board refresh
.venv/bin/python -m research_workspace.features.dashboard.board schedule ID 360
.venv/bin/python -m research_workspace.features.dashboard.board schedule ID off
.venv/bin/python -m research_workspace.features.dashboard.board changes ID
.venv/bin/python -m research_workspace.features.dashboard.board history ID
.venv/bin/python -m research_workspace.features.dashboard.board move ID 320 16
.venv/bin/python -m research_workspace.features.dashboard.board read NOTICE_ID
.venv/bin/python -m research_workspace.features.dashboard.board evidence HASH > saved-source.html
.venv/bin/python -m unittest discover -s app/backend/features/dashboard/tests -v
```

`save`, `update` and `verify-source ID` accept JSON on stdin as well as a file path. The earlier `create` command remains available to register a pending watch before its first refresh. The [UK CPI example](examples/uk-cpi.json) tracks the ONS twelve-month CPI rate using the bulletin’s published wording and a reporting-month capture. The phrase “rose by” is intentional. If the publisher changes to “fell by”, the rule requires review to preserve the sign. The example only becomes a watch when explicitly created.

For an earnings definition, set `kind` to `earnings`, supply `title`, and set `config.company` and `config.period` (for example `Q2 FY2027`). Supply the issuer’s actual calendar and results URLs in the ordered `sources` list. Each entry takes `url`, optional `label`, and optional `role` of `calendar`, `results` or `both`. Narrow ambiguous entries with literal `event_anchor`, `release_anchor` or `date_pattern`. Each earnings watch tracks one fiscal period.

For metrics, `anchor` is literal text. `pattern` and `period_pattern` run on the matched element’s whitespace-normalized text. Use one capturing group or named groups `value` and `period` respectively. Source-specific rules support publishers with different wording. `verify-source ID` accepts a source object, tests it, and saves a successful repair or fallback. Dates, notifications, and acquisition failures stay visible when evidence is incomplete.

The configurations page uses `GET /api/configurations`. Post `{intent}` with an optional `url` to `/api/configurations/propose` for a draft, then `{definition}` to `/api/configurations/save` to validate and create it. Edits include the saved watch’s `id` and `revision` in the same save request.

The browser reads `GET /api/board`, `GET /api/changes?id=ID` for numeric changes, and `GET /api/history?id=ID` for all checks. Same-origin JSON posts to `/api/refresh` take `{"id":"ID"}` or `{}` for the whole board. Layout changes use `/api/move` with `id,x,y` and acknowledgements use `/api/read` with the notification ID. All clients share the same refresh engine.
