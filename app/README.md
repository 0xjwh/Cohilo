# Application source

The browser and server have matching feature folders. Each backend feature contains its controller, domain logic, repository, contracts, tools, instructions and tests where applicable.

| Tab | Frontend | Backend | Acceptance criteria |
| --- | --- | --- | --- |
| Dashboard | [dashboard](frontend/src/features/dashboard) | [dashboard](backend/features/dashboard) | [DASH stories](../design/stories/dashboard.md) |
| Information Hub | [hub](frontend/src/features/hub) | [hub](backend/features/hub) | [HUB stories](../design/stories/hub.md) |
| Valuation Desk | [valuation](frontend/src/features/valuation) | [valuation](backend/features/valuation) | [VAL stories](../design/stories/valuation.md) |
| Portfolio | [portfolio](frontend/src/features/portfolio) | [portfolio](backend/features/portfolio) | [PORT stories](../design/stories/portfolio.md) |
| Trading Coach | [trading](frontend/src/features/trading) | [trading](backend/features/trading) | [TRADE stories](../design/stories/trading.md) |

Frontend entry, navigation and shared HTTP utilities live in [frontend/src](frontend/src). Backend composition and shared HTTP policies live in [backend](backend). SQL migrations live in [backend/migrations](backend/migrations). Shared integration tests live in [backend/tests](backend/tests), while browser and feature-specific tests sit beside their owning feature.

The browser uses HTTP APIs on the same FastAPI origin. For example, a Portfolio draft is validated against its workbook fingerprint and expected revision, committed in PostgreSQL and returned to the browser. The two sides share generated API types. [HTTP contract](../design/api.md)

Saved records, financial evidence, original imports and runtime state live under [data](../data/README.md) on the desktop and persistent volumes in deployment. Historical project metadata and snapshots live under archive/. The root research_workspace package exposes this backend under the stable Python CLI and ASGI module names. [Architecture](../design/architecture.md) · [Run the application](../README.md)
