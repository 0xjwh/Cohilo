# Information Hub

### HUB-01 · Capture a public source

As a researcher, I can save readable source material before classifying it. An article capture retains its main text and attributable media. An X capture checks the post ID and author, distinguishes quoted material and records any inaccessible portions. A video capture can use a public caption track. Each record has its original URL, acquisition method, access time, title, coverage, limitations and summary. A login wall or wrong post identity leaves the library unchanged and explains the missing material. [Capture instructions](../../app/backend/features/hub/services/capture/instructions.md) · [Source-type, identity and inaccessible-page tests](../../app/backend/features/hub/tests/test_acquisition.py)

### HUB-02 · Inspect a revision’s attachments

As a reader, I can preview a supported saved picture and download the exact attachment associated with a revision. The inventory holds its original name, available public URL and SHA-256. Missing media retains its reason. A missing blob, out-of-range index or changed digest prevents a successful download. User-facing copies can be repaired from verified originals. [Preview/download round trip](../../app/backend/features/hub/tests/test_web.py) · [Named-file repair tests](../../app/backend/features/hub/tests/test_acquisition.py)

### HUB-03 · Classify or defer a saved source

As the curator, I can accept suggestions, leave them pending or edit Domain, Field, Subject, Topic and Focus independently. Chat presents five rows. Browser review supports tag lookup and free-text edits. Each level needs a nonempty list of distinct labels. Case-insensitive input is stored in ALL CAPS. Deferred records stay searchable. Blank labels, duplicate siblings and a stale expected revision leave the approved revision available. [Review instructions](../../app/backend/features/hub/services/curation/instructions.md) · [Classification and conflict tests](../../app/backend/features/hub/tests/test_hub.py)

### HUB-04 · Retrieve matching records

As a researcher, I can search by text in the library or query named tag levels from chat. Named level filters match any requested label within a level and require all specified levels. Positional legacy queries preserve their level mapping. Global label queries honor any/all and reviewed-only filters. Rank by label-match count, belief weight and stable ID. A search with no matches returns an empty result. Duplicate normalized terms in a structured query return a validation error. [Search and full-result tests](../../app/backend/features/hub/tests/test_hub.py) · [Retrieval implementation](../../app/backend/features/hub/domain/curation.py)

### HUB-05 · Import an older library

As the workspace owner, I can import each source revision in order, including older schema versions. The importer verifies original record identity and available blob hashes, keeps original snapshots in their original structure, and retains source files. A repeat import of identical records adds zero rows. A missing revision, broken file or conflicting snapshot rejects the affected item’s import. Earlier successfully imported items remain available. [Legacy schema/view tests](../../app/backend/features/hub/tests/test_hub.py) · [PostgreSQL import and conflict tests](../../app/backend/tests/test_hub_valuation_postgres.py)

### HUB-06 · Supply my own transcript or source text

As a contributor, I can submit a URL with pasted source material or supply a caption file when the link cannot be read. A saved text submission records user-provided acquisition and unverified completeness. Uploaded documents and images retain their bytes. Empty or invalid upload data produces a form error. A source without any readable content cannot be saved. [Web submission implementation](../../app/backend/features/hub/domain/web_capture.py) · [Caption fallback and invalid-upload tests](../../app/backend/features/hub/tests/test_web.py)

### HUB-07 · Review a grounded summary

As a reader, I can see a concise summary alongside retained source text. The web page accepts an explicit summary or extracts representative sentences in the source language. Agent capture can supply an attributed summary, including caveats and gaps. Long extracts mark truncation. Preserve speaker attribution and uncertainty in source claims. [Summary implementation](../../app/backend/features/hub/domain/summary.py) · [Long articles, short text and quoted-author cases](../../app/backend/features/hub/tests/test_summary.py)

### HUB-08 · Record my belief about a claim

As the reader, I can record a personal weight between −2 and +2 and optionally give a reason. Zero means considered and undecided. Null clears the weight. A tag-only edit preserves the assessment. A changed weight with no new reason clears the previous reason. A reason without a weight, an invalid number or a no-change review yields an error and leaves the current revision intact. [Review implementation](../../app/backend/features/hub/domain/curation.py) · [Invalid and repeated review tests](../../app/backend/features/hub/tests/test_hub.py)

### HUB-09 · Find and reuse a tag

As the curator, I can browse labels already used across all five levels, see their level memberships and select a label to inspect matching sources. Count each record once in the global directory, including labels used at two levels. Use reviewed lists where available and pending suggestions otherwise. An empty library has an empty directory. Suggested tags can reuse an existing term or known alias from a supported source. [Catalog count and multiple-level tests](../../app/backend/features/hub/tests/test_hub.py) · [Catalog and alias tests](../../app/backend/features/hub/tests/test_web.py)

### HUB-10 · Revisit and revise source evidence

As the original contributor, I can reopen a saved item by ID or canonical URL. Identical repeat capture returns the current record including its review. Changed source material requires explicit update against the current revision. That update starts new pending labels and clears the obsolete assessment. Two simultaneous changes can publish at most one successor. An old revision remains addressable. [Repeat capture and update tests](../../app/backend/features/hub/tests/test_hub.py) · [Concurrent PostgreSQL review test](../../app/backend/tests/test_hub_valuation_postgres.py)

### HUB-11 · Export attributed research

As a researcher handing material to another workflow, I can export all matched records, revisions, text, summaries, labels, weights, coverage and available attachments into a new folder. The bundle validates against the v4 contract and each available file matches its hash. An existing export destination or failed verification stops publication. Valuation Desk’s explicit pinned handoff uses the one-item form of this contract. [Bundle contract](../../app/backend/features/hub/contracts/bundle.schema.json) · [Portable export and handoff tests](../../app/backend/tests/test_hub_valuation_postgres.py)

### HUB-12 · Work in chat and the browser

As a deployed workspace user, I can capture, review, search and export against the same library through the browser and `python -m research_workspace.data_cli hub`. The record ID and revision returned by one interface resolve in the other. Unknown items return a missing-record response. Browser forms report failed or conflicting changes. A nested attachment volume supports verified atomic publication on its own filesystem. [CLI adapter](../../app/backend/data_cli.py) · [Cross-entry-point and nested-volume test](../../app/backend/tests/test_hub_valuation_postgres.py)
