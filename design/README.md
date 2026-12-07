# Design and user stories

Use this folder to decide what the workspace should do and to trace the agreed behavior into code. The [application map](../app/README.md) pairs each tab’s frontend, backend and stories. It covers the five sections deployed together and the workflows they share.

| Design document | Question it answers |
| --- | --- |
| [Architecture](architecture.md) | Which component owns a behavior? Where should a change go? |
| [HTTP API](api.md) · [OpenAPI contract](openapi.json) | How does the browser call FastAPI? Which operations, fields and failure responses can callers expect? |
| [Valuation execution walkthrough](examples/valuation-walkthrough.md) · [Historical conversation-mode transcript](examples/valuation-api-transcript.json) | How does a worker claim and complete a stage, what survives a browser restart, and how did the earlier chat handoff work? |
| [Data model](data-model.md) | Which records belong in PostgreSQL, which originals live in file storage, and which references survive edits? |
| [Detailed local VM runbook](runbooks/local-vm.md) · [Verification](runbooks/local-vm-verification.md) | How do I install Linux, containers, HTTPS and a signed-in worker on this Mac, and connect another machine? |
| [Development and repeatable updates](runbooks/development.md) | How do I enter the VM, edit an isolated development checkout and deploy a verified release without replacing its data? |
| [Database browser](runbooks/database-browser.md) | How do I inspect PostgreSQL and run read-only SQL through pgAdmin? |
| [Agent instructions example](examples/agent-instructions.md) | What prompt, request, schemas and files does Codex actually receive, and how does a returned result reach the right record? |
| [Agent billing selection](runbooks/agent-billing.md) | How does the Settings switch choose direct OpenAI API usage or the signed-in Codex allowance, and where are credentials configured? |
| [Object storage direction](storage-direction.md) | Which S3-compatible storage should we adopt, and what must be verified before replacing the current file volumes? |
| [Deployment and operations](deployment.md) | How do I run, test, import, back up, restore and upgrade the workspace? |
| [One-command deployment pipeline](runbooks/deployment-pipeline.md) | Which tools will recreate the website unattended, what is prepared locally, and what remains before cloud deployment? |
| [Secrets and graphical setup](runbooks/workstation-secrets.md) | How does 1Password supply automation credentials, and which personal desktop sign-ins remain separate? |
| [Deployment file map](../deploy/README.md) | Which scripts/configuration files participate, where do they run, and in which order should I read the guides? |
| [macOS VM setup](runbooks/macos-vm.md) · [Verification](runbooks/macos-vm-verification.md) | How do I create, configure and remove my own isolated Mac development workstation? |
| [Guided macOS app setup](runbooks/macos-gui-setup.md) | How do I launch 1Password, Chrome and Outlook in the intended guest, complete their sign-ins myself and record what was checked? |
| [Codex remote connections and app access](runbooks/macos-remote-access.md) | How do I use the VM's Codex, browser and desktop tools remotely, and open the app from another machine? |
| [Remote desktop workstation design](runbooks/remote-workstation.md) | Which parts of the local pilot are implemented, what remains for acceptance, and how could it move off this Mac? |

## Behavior catalogue

| Area | Stories and acceptance criteria | Scope |
| --- | --- | --- |
| Workspace | [WS stories](stories/workspace.md) | Navigation, access, migrations, imports, operational recovery and compatible releases |
| Dashboard | [DASH stories](stories/dashboard.md) | Proposing and saving a watch, verifying source changes, history, refreshing, layout, alerts, import |
| Information Hub | [HUB stories](stories/hub.md) | Acquisition, supplied evidence, review, taxonomy, belief weights, retrieval, original attachments, revisions, export, import |
| Valuation Desk | [VAL stories](stories/valuation.md) | Requests, history, provider/source coverage, mandatory readiness, cache, stage review, worker execution and recovery, conversation, reports, Hub references |
| Portfolio | [PORT stories](stories/portfolio.md) | Source snapshots, holdings and formulas, currency reconciliation, annual plans, revision conflicts and portable drafts |
| Trading Coach | [TRADE stories](stories/trading.md) | Trade lifecycle, rules and calculations, chart evidence, coaching reviews and import |

Each story groups a user goal with observable acceptance criteria. Several controls can implement the same story. An operation that spans two tabs has a receiving owner. For example, VAL-06 owns attaching research to an evaluation, and HUB-11 owns the versioned export it consumes.

## Changing behavior

1. Find the existing goal by area and stable ID. For a new goal, use the next unused ID in that area. State who needs the outcome and why.
2. Edit its acceptance criteria in plain language. Specify inputs, success, observable failures and what is saved. Include stale revisions, missing information, permissions or retries when they affect the outcome. Clarify what happens to existing saved data when a change alters its interpretation.
3. Update the owning feature. If the change crosses a boundary, update the consuming story, the HTTP or data-model document, and the relevant versioned contract. Keep the original evidence and validate backward compatibility.
4. Verify each changed criterion through the appropriate browser, HTTP, CLI, persistence or contract test. Add a regression case for a newly exposed failure. Link the checks or record a reproducible manual acceptance procedure.
5. For a removed behavior, remove the active criteria and retain a brief retired ID with its replacement or reason. Keep IDs unique across the history of the feature. A proposal can be marked **Proposed** until implementation and verification are complete.

### Example story to copy

```markdown
### AREA-00 · Short name

As a [role], I can [action] so that [outcome].

- Given [starting state], when [action], then [observable outcome].
- When [invalid input or conflict], the user sees [feedback] and [saved-state outcome].
- After [refresh, restart or retry], [expected behavior].

Verification: [test or manual procedure](relative-path).
```

The financial instructions, schemas and readiness checks under the Valuation feature remain authoritative for financial processing. A story that changes financial behavior requires the associated manifest, contract, fixtures and tests to agree. [Valuation working instructions](../app/backend/features/valuation/AGENTS.md)
