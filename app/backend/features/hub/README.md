# Information Hub

Save articles, videos and X posts from chat or a local web page. Each record keeps the source material, summary, attachments and a five-level subject classification. Chat and the browser share records when connected to the same workspace.

Open **Open Cohilo.command** in the workspace root to browse this library alongside Dashboard and Valuation Desk. [Combined workspace guide](../../../../README.md)

This folder contains the HTTP controller, PostgreSQL repository and shared library, taxonomy and acquisition code. From the workspace root, `.venv/bin/python -m research_workspace.data_cli hub` uses the same PostgreSQL records and `data/files/hub` attachment store as the workspace browser. The standalone command below uses a file library.

## Open the local page

On macOS, double-click `Open Information Hub.command` in this folder to start the server or reopen the running page. From a terminal, run the server and open the printed address. [Open Information Hub](http://127.0.0.1:8787/)

```sh
cd ~/Downloads/Cohilo
.venv/bin/python -m research_workspace.features.hub.tools.hub serve
```

Keep the terminal running while using the page. Press Ctrl+C to stop it. To reopen it later, run the same commands and reload the page. To use a different port, run `.venv/bin/python -m research_workspace.features.hub.tools.hub serve --port 8788`. On a new machine, first create the environment with Python 3.10 or newer.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r app/backend/features/hub/requirements.txt
```

## Capture and review

**In chat**, say “Save this to my hub” with a link. The agent reads the source, writes an attributed summary and shows all the suggested tags in one table with a row for each level. Accept all five rows, request edits in one reply, or leave the suggestions pending. For example, “Add Ether to Subject and remove Transaction fees from Focus.” Pending items are searchable and available in the review queue.

**On the page**, choose **Add source** and paste a public URL. The reader can collect HTML article text, supported public X posts and WebVTT captions exposed through HTML video tracks. It can download supported raster images and PDFs (up to eight files, 8 MiB each). For X it checks the post identity and can include quoted text and media. When the link is inaccessible, paste the source text or supply a WebVTT or SRT caption file. You can also attach pictures and documents. A link identifies the source even when you supply its text. The form can take your own summary. Otherwise it selects representative sentences from the source in the original language. A chat capture can produce an agent-written summary of the argument and caveats. [Capture guidance](services/capture/instructions.md)

**Review on the page** shows the five levels together. Type in a level’s input to find matching tags already used anywhere in your library, including at another level. Click a suggestion to add it, or highlight it with the arrow keys and press **Enter**. To add your own tag, type it and press **Enter** without highlighting a suggestion. Click a chip to edit it and press **Enter** to commit the change. Click its **×** to remove it. Each row needs at least one tag. Choose **Save review** to write your changes to the record.

Tags use **ALL CAPS** in chat and on the page. You can type in any case. For example, entering `on-chain analysis` gives you `ON-CHAIN ANALYSIS`.

Each level has an independent list. For a source comparing Bitcoin and Ether, one record could have these tags.

| Level | What belongs here | Tags on this record |
| --- | --- | --- |
| Domain | Broad areas of knowledge | FINANCE |
| Field | Disciplines or sectors | DIGITAL ASSETS |
| Subject | Entities or bodies of work | BITCOIN, ETHER |
| Topic | Themes the source covers | ON-CHAIN ANALYSIS, NETWORK ECONOMICS |
| Focus | Specific measures, practices or questions | REALIZED PRICE CROSSOVERS, TRANSACTION FEES |

Each tag describes the record as a whole. Adding Ether to Subject requires editing only that row. The record keeps its original suggestions alongside your reviewed lists.

A **belief weight** expresses your own assessment of the takeaway. −2 means strongly doubt, −1 lean toward doubt, 0 considered and undecided, +1 lean toward belief, and +2 strongly believe. Leave it unset to record no assessment. A reason can identify which claim you weighed and why.

## Find and reuse material

Open **Browse tags** and type part of a label to search the directory of tags already used in your library. In chat, ask “Which tags have I used?” or run the `tags` command. Its `all_tags` list includes each used tag once across all five levels. Each entry gives its label, the levels where it appears and the number of distinct saved records currently using it. Select a tag to see those records. A record that uses a tag at two levels counts once. The directory uses a record's reviewed tags when available and its suggestions while review is pending. An empty library has an empty directory.

The same command returns `tags_by_level`, grouping those used labels by level. Each count shows how many saved records currently use the label at that level. You can reuse a tag from `all_tags` at any level where it describes the source.

Ask “Find records whose Subject includes Bitcoin or Ether and whose Topic includes On-chain analysis.” A level-specific search matches any requested tag within each level and requires a match in every requested level.

```json
{"level_tags":{"subject":["BITCOIN","ETHER"],"topic":["ON-CHAIN ANALYSIS"]}}
```

For labels anywhere in a record, ask “Find anything tagged Bitcoin or Transaction fees” or use `{"tags":["BITCOIN","TRANSACTION FEES"],"match":"any"}`. Complete labels match regardless of case or extra whitespace. Results include pending and negatively weighted items unless you request a filter. With multiple label terms the order follows match count, then belief weight, then stable item ID. Older queries using `path` still work. Their first value filters Domain, the second Field and so on in level order.

Ask “Export everything with Finance in Domain and Digital assets in Field for my next chat” for a folder containing `bundle.json` and its available files. Keep the folder together. Each result includes its revision, source text, URL, summary, original and reviewed tags, weight, attachment references and coverage limitations.

## Library and JSON contracts

The default location is `data/hub/library/` under the workspace root. Set `INFORMATION_HUB_STORE` or put `--store DIRECTORY` before the command to use another location, including for `serve`. To relocate a library, copy the whole directory. The default store is independent of the current working directory.

| Inside the selected library | Contents |
| --- | --- |
| `records/<id>/<revision>.json` | Immutable numbered snapshots of the source, summary, tag lists, assessment and attachment inventory. |
| `records/<id>/attachments/` | Named, local copies of each available attachment for opening directly. Created or repaired when the item is saved or opened. |
| `blobs/<sha256>` | Original attachment bytes indexed by content hash. The JSON refers to these portable paths. |

Unavailable attachments retain their public URL when known and an explanation. A v4 classification has five keys, `domain`, `field`, `subject`, `topic` and `focus`. Each holds a nonempty list of distinct strings. When opening a v1, v2 or v3 record, the hub validates its original format and collects its labels at each level for the current view. The original historical snapshots remain available. Run `upgrade ID_OR_URL` to save the current format as a new revision with the existing review and weight. See the [example capture](examples/capture.json), [record contract](contracts/record.schema.json) and [bundle contract](contracts/bundle.schema.json).

A repeat capture of identical evidence returns the current record. To replace changed source evidence deliberately, use `capture INPUT.json --update-revision N`. Earlier snapshots remain available. The new evidence starts with pending labels and no belief weight. The local filesystem must support hard links for revision publication.

## Try the command line

These commands use the included fictional source in a temporary library. The same helper powers chat operations. [Orchestrator manifest](orchestrator/service.json)

```sh
demo_dir=$(mktemp -d)
.venv/bin/python -m research_workspace.features.hub.tools.hub --store "$demo_dir/library" capture app/backend/features/hub/examples/capture.json
.venv/bin/python -m research_workspace.features.hub.tools.hub --store "$demo_dir/library" review app/backend/features/hub/examples/review.json
.venv/bin/python -m research_workspace.features.hub.tools.hub --store "$demo_dir/library" tags
.venv/bin/python -m research_workspace.features.hub.tools.hub --store "$demo_dir/library" search app/backend/features/hub/examples/query.json
.venv/bin/python -m research_workspace.features.hub.tools.hub --store "$demo_dir/library" export app/backend/features/hub/examples/query.json "$demo_dir/reading"
```

Use `get ID_OR_URL` to read the current record. An absent item returns exit code 3. Run `.venv/bin/python -m unittest discover -s app/backend/features/hub/tests -v` from the workspace root to test with temporary libraries.
