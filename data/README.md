# Persistent application data

The desktop application keeps writable records and original import sources here. The backend's contracts, schemas, code and tests live under app/backend.

| Directory | Contents |
| --- | --- |
| postgres/ | Managed PostgreSQL cluster, created by the first desktop launch. |
| files/hub/ | PostgreSQL-backed Hub attachment blobs and materialized file views. |
| valuation/StockValution/ | Original financial documents, dated requests, service artifacts, review records and reports. Relative paths inside this tree retain their identities after relocation. |
| valuation/.evaluation-app/ | Existing standalone conversation database, available for initial PostgreSQL import. |
| valuation/private-forecast-exports/ | Explicitly supplied vendor exports. |
| valuation/.env.local and .env.web.local | Private credential files moved from the original project. Provider access still requires authorization of the named file or variables. |
| dashboard/ | Original board SQLite database for cutover and standalone commands. |
| hub/library/ | Original versioned file library for cutover and standalone commands. |
| portfolio/ | Original workbook extraction and snapshot for import. |
| trading/ | Original journal, history, extraction and chart evidence for import. |

The source stores are imported into PostgreSQL on first managed desktop startup. Subsequent browser writes use PostgreSQL and its file roots. A separately configured database uses explicit imports. Environment variables can override the storage paths. [Deployment and recovery](../design/deployment.md)

Keep a coordinated backup of PostgreSQL and the active file trees, plus original import sources and workbooks. The application build excludes this directory. Private files are excluded from source control.
