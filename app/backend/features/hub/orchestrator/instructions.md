# Operating the hub from chat

Read the manifest and the instructions and schemas for each requested operation. From the workspace root, use `.venv/bin/python -m research_workspace.data_cli hub` for the shared PostgreSQL library. For a separately requested file library, use `.venv/bin/python -m research_workspace.features.hub.tools.hub` and keep the selected `--store DIRECTORY` before each command. Stage request JSON and submitted attachment files in a temporary directory. Read the validated output before confirming a save. [Runtime setup](../README.md)

## Capture a link

1. Use `get URL`. Exit 3 means the source is new. For an existing item, show the current summary, effective tags by level and review status. Compare any new material with saved evidence. Surface other lookup errors.
2. Read the source and inventory its media using the capture service. Request the missing text or transcript if only a title or error page is readable. Follow source and attachment limitations. [Capture instructions](../services/capture/instructions.md)
3. Run `tags`. Read `all_tags` for labels already used on saved records and `tags_by_level` for the used labels grouped by their current levels. Prepare a grounded summary and choose one or more supported tags for each of Domain, Field, Subject, Topic and Focus independently. Reuse an existing tag at another level when it fits. Save the result with `capture INPUT.json`. Each available attachment has original bytes in the blob store and a named copy under the record folder.
4. Show the saved ID, summary and source link. Display the five named levels in one table with all of each level’s proposed tags together in ALL CAPS. Identify locally available files and any missing material. Link the record’s review at `/hub/?review=ID` on the active workspace origin, or `/?review=ID` on the standalone server, using the saved ID. Include the launch command when the page needs starting.
5. Initiate the interactive review unless the user already chose to defer or explicitly directed an immediate acceptance. Use an interactive question tool when available. Accept the full classification, apply additions, renames or removals at the requested levels together, or leave it pending. A saved record remains pending while awaiting a reply. [Review protocol](../services/curation/instructions.md)

For an intentional update, stage verified copies of applicable existing attachments with any new material. Prepare the complete capture and call `capture INPUT.json --update-revision N` using the observed revision. Identical evidence returns the current review. Changed evidence creates a new snapshot with pending tags and an unset weight. Keep the earlier evidence and assessments in their original revisions.

## Recall and handoff

For “show my existing tags” or a partial label lookup, read or filter the `all_tags` directory from the `tags` command. Each count represents distinct records, even when a record uses the same label at several levels. The directory uses reviewed tags where available and suggested tags on pending records. The local page provides the same directory in **Browse tags**.

Use `tags_by_level` to resolve requested levels. Supply `level_tags` to search records by named levels. A record must match at least one value in each requested level. Use `tags` for exact labels anywhere with `match` set to `all` or `any`. A legacy `path` array supplies positional filters in Domain, Field, Subject, Topic, Focus order. Interpret results as co-occurring labels on a single record.

Use `search QUERY.json` and report the full match count. Export large sets or handoffs with `export QUERY.json NEW_FOLDER`. Link the exported folder's bundle and keep its attachment files available together. Use a fresh folder under `data/hub/exports/` in the workspace root by default. Attribute claims to their sources and distinguish the user's weights from observed evidence. Valuation Desk applies its own readiness rules when using hub material.

## Open or reopen the web interface

For the standalone file library, run `.venv/bin/python -m research_workspace.features.hub.tools.hub serve` from the workspace root and open the printed address. The default is `http://127.0.0.1:8787/`. Use the same store option as the chat. A running server can be reused. After stopping it with Ctrl+C, run the same command to reopen the saved library.
