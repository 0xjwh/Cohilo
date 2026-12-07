# Cohilo development and routing

Read the design catalogue and the story for the affected functionality before changing behavior. Maintain the story ID, acceptance criteria, implementation and verification in the same change. For new behavior add a story, and for retired behavior record its replacement or retirement. The catalogue describes the expected change workflow. [Design catalogue](design/README.md)

The deployed entry point is `research_workspace.application:create_app`. The desktop launcher is `python -m research_workspace`. Implement tab changes in the matching `app/frontend/src/features/<tab>/` and `app/backend/features/<tab>/` directories. The [application map](app/README.md) lists their names. FastAPI controllers validate the HTTP boundary and call feature-owned domain logic and PostgreSQL repositories. Preserve feature URLs, CLI compatibility and existing evidence. Keep shared code limited to common behavior with the same semantics. New SQL migrations are append-only. After changing an API contract, run `python -m research_workspace.openapi` from this folder and `pnpm run api:generate` from app/frontend/. The release check compares both generated files.

Route knowledge capture, tag and belief reviews, and retrieval of saved reading to InformationHub. Read app/backend/features/hub/AGENTS.md first. Within an active Hub conversation a pasted source link starts capture. In a mixed conversation distinguish saving a link from opening it for the task at hand.

Route watch definitions, refreshes, earnings reminders and card moves to Dashboard. Read app/backend/features/dashboard/AGENTS.md first. Use the unified data CLI for deployed Dashboard, Hub and valuation operations. Standalone launchers and CLIs may use independent stores.

Route financial evaluation and financial workflow maintenance to EvaluationTool. Follow app/backend/features/valuation/AGENTS.md, manifests and contracts. Treat Hub reading and personal weights as attributed context. Use the versioned Hub export boundary when attaching that context to an evaluation.

Route holdings and plans to Portfolio and trade lifecycle, charts and coaching to TradingCoach. Read the owning feature's instructions and README. Verify changes through their normal browser and API entry points and use disposable databases and temporary file storage for tests. Keep private stores, workbooks, credentials and financial evidence outside build contexts and source-control changes.
