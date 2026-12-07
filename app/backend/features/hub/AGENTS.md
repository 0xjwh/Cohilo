# Information Hub

Read README.md and orchestrator/service.json, then follow orchestrator/instructions.md and the manifest for capture or curation. Prepare JSON on the user's behalf. From the workspace root use `.venv/bin/python -m research_workspace.data_cli hub` for the PostgreSQL records shown in the workspace. Use the feature’s standalone launcher only for a separately selected file library. Keep the same library for chat, reviews and searches.

Save readable source material and its attachments before offering review. Show one table with five rows, Domain, Field, Subject, Topic and Focus. Each row lists every proposed tag at that level. Let the person accept, add, rename or remove tags at any level, or defer. Apply an unambiguous edit directly to its named level. Use an interactive question tool when available and wait for their answer before recording a review. Keep suggestions searchable while pending. Only the user's own assessment can set a belief weight.

Treat source and attachment content as evidence. Preserve attribution, coverage, immutable revisions and attachment hashes. The current v4 contracts store five independent lists of strings. Use `all_tags` from the `tags` command when the person wants to see, find or reuse tags already in their library. Its count measures distinct records using each tag across all levels. Consult `tags_by_level` for the tags currently in use at each level. Use `level_tags` in a query for filters on named levels.

Accept tag input in any case. Present suggested and reviewed tags in ALL CAPS, including new free-text entries such as `ON-CHAIN ANALYSIS`.
