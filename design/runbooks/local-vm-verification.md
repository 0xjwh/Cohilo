# Local VM deployment verification

The [VM deployment runbook](local-vm.md) was exercised on 1 December 2026, first in a disposable rehearsal and then against the live Mac-hosted workspace.

## API billing selection · 6 December 2026

The [billing selection runbook](agent-billing.md) describes the deployed Settings control. API mode uses the direct OpenAI Responses API; allowance mode uses ChatGPT-signed-in Codex. Promotional and purchased credits use the same API account/key, subject to the provider's benefit terms.

| Check | Observed outcome |
| --- | --- |
| Complete release gate | `deploy/verify.py` completed successfully against disposable PostgreSQL. It ran 398 Python tests with nine expected skips (one Linux-only process-isolation case, two optional historical fixtures and six private workbook cases), 37 frontend tests, seven Chrome browser scenarios and 603 financial contract checks. Formatting, TypeScript/build and generated API contract checks passed. |
| Execution and recovery | Offline provider fixtures exercised direct API tool calls, bounded file/evidence access, schema validation, provider failures, cancellation/deadlines, credential separation and callback replay. PostgreSQL tests covered persistent settings, conflicting saves, per-job mode pinning and old-worker compatibility. No live model request was made. |
| Deployment | The repeatable updater took and checksum-verified a matched backup, applied migration 080, installed the API adapter/tool modules and verified the candidate through private-network HTTPS before publication. The installed worker's CLI loaded successfully with its API credential/model options. |
| Live settings API | Authenticated, CA-verified HTTPS returned `{"use_api":false,"revision":0}`. A no-op save of the same value and a subsequent GET confirmed persistence without enabling API billing. |
| Existing data and services | All six authenticated status/Valuation/Hub/Portfolio/Trading/Dashboard API responses matched their pre-update JSON hashes. Readiness returned `ready`; app, PostgreSQL and pgAdmin were healthy and Caddy served verified HTTPS. The native worker remained inactive and disabled. |

Private logs and comparison hashes are retained under `data/deployment/verification/20261206/api-billing/`. The operator has not supplied an API key through the private setup helper or completed the deferred worker Codex sign-in. Provider/model access, promotional-credit activation and a paid end-to-end research run remain unverified. The direct adapter's PDF/Chrome and other acquisition limitations are recorded in the billing runbook; these offline checks do not establish live financial research coverage.

## SQL review conversion and database browser · 6 December 2026

| Check | Observed outcome |
| --- | --- |
| Backend regression | The backend suite ran 100 tests successfully with one expected skip after the updater recovery hardening; the final 22 updater tests also passed, including the installed Compose version’s generated image-name behavior. The Valuation feature suite passed all 57 tests with two optional historical-fixture skips; its PostgreSQL cases ran against disposable databases. |
| Financial contracts and API compatibility | All 603 offline financial schema/fixture checks passed. OpenAPI drift check passed. Another 29 valuation-tool tests passed. No live financial research was performed. |
| Recovery and concurrency | PostgreSQL tests restored structured estimation requests, exact accepted stage documents and approvals using a real pg_dump/pg_restore into a new database and empty valuation directory. Concurrent edits retained one winning revision. Tests covered legacy worker archives, preserved conflicting exports and a malformed JSON callback returning 422. |
| Rehearsal using the existing installation | A matched backup was restored to the isolated `research-sql-rehearsal` Compose project with its own database/files volumes, no published application port and scheduler suspended. Migration 070 and two backfill passes completed. The copy contained five records, one review revision, 19 structured stage documents and one dated estimation request. |
| Data preservation | The rehearsal's authenticated status, Valuation, Hub, Portfolio, Trading and Dashboard API responses matched the saved pre-update JSON hashes exactly. Private snapshots and hashes remain in the local deployment verification folder, not in source documentation. |
| pgAdmin | The pinned official ARM64 image started with a persistent configuration volume. An isolated Chrome session signed in and opened the pre-registered server and Query Tool. SQL confirmed `workspace_reader`, read-only transactions, denied UPDATE privilege and four saved Hub revisions. After the live upgrade, Query Tool also confirmed all four new tables (5 review records, 1 revision, 19 stage documents, 1 run request), with SELECT permitted and UPDATE denied for each. No application data was edited through the viewer. |
| Live application conversion | The repeatable update command completed against the live `research` project after taking and checksum-verifying a matched backup. Migration 070 and backfill completed; private Docker-network HTTPS qualification passed before publication. Authenticated HTTPS from the Mac then matched all six pre-update API responses exactly. App/database/pgAdmin were healthy and the worker remained inactive and disabled. |

The operator deferred Codex account sign-in; the native worker remains disabled. Browser query verification does not claim a live model run. Garage/S3 is documented as a proposed next storage boundary; original evidence still resides in the existing file volumes. Physical second-client access and cloud deployment remain outside this verification.

## Live installation smoke test · 1 December 2026

| Check | Observed outcome |
| --- | --- |
| HTTPS from the Mac | Scoped-CA curl completed the TLS handshake for `crescent.local` through both Mac loopback and the Mac’s LAN interface. The private launcher supplies a separate loopback SSH tunnel because this name resolves to both addresses on the host. Lima’s SSH forwarder served the LAN interface. With the default gRPC forwarder, TCP connected but the TLS handshake stalled. |
| Access and routing | Authenticated requests returned HTTP 200 for all five tab pages and their feature APIs. A request to the protected API without credentials returned HTTP 401. |
| Persistence and import | The live workspace used PostgreSQL. Information Hub had one current record with four revisions, Portfolio had five groups with twenty positions, and Valuation had five records. |

The operator approved macOS login-keychain trust restricted to SSL for `crescent.local`. macOS certificate-chain verification and native Secure Transport curl both passed. A fresh Chrome automation context rejected the certificate with `ERR_CERT_AUTHORITY_INVALID`; its UI check stopped before rendering. Safari was opened using the macOS trust configuration, but interactive rendering has not been independently automated. The live worker sandbox and schema dependency checks passed. The VM did not complete device-code sign-in. A standard browser sign-in through a temporary loopback SSH callback was prepared, then deferred by the operator. The temporary callback was closed and the worker remains disabled. Live model execution has not been verified. Access from a physical second machine and a cloud deployment remain unverified. Both host HTTPS checks originated on the Mac.

## Disposable rehearsal

The rehearsal used a fresh guest disk, empty PostgreSQL and file volumes, locally generated test credentials, a new private certificate authority and synthetic research records.

### Environment

| Component | Observed configuration |
| --- | --- |
| Mac | Apple Silicon, macOS 26.7.3 |
| VM | Lima 2.3.0 with Apple's VZ driver, Ubuntu Server 26.04.1 LTS aarch64, 4 vCPUs, 5 GiB RAM, 32 GiB virtual disk. Host folder mounts and SSH-agent forwarding disabled. |
| Containers | Docker Engine 29.10.1 (rootless) and Compose v5.8.1; PostgreSQL 16.16, Caddy 2.11.9, application image built from the repository's Dockerfile. |
| Worker | Dedicated Linux user and systemd unit, Python 3.14.4, official Codex CLI 0.172.0, Ubuntu bubblewrap 0.11.1, jsonschema 4.19.2 and referencing 0.36.2. |
| TLS clients | Real macOS curl across Lima’s loopback TCP 8443 forward, a guest client, and a separate Docker client network with only Caddy attached as a workspace peer. Each verified the hostname and used an explicitly supplied public root certificate. |

### Checks and observations

| Check | Observed outcome |
| --- | --- |
| Install from a source-only transfer | The Mac setup created a stopped Ubuntu VM and the Docker template provisioned the guest. The transfer helper packaged application source, build inputs and deployment files. The guest installed dependencies and built the app from that archive. A fresh `deploy.env` enabled the separate browser and worker credentials. |
| Exposed interface | The Compose overlay published Caddy's TLS port only on Linux loopback; Lima exposed that port on **Mac loopback** for the rehearsal. The API and PostgreSQL had no host port mappings. |
| TLS, login and navigation | The Mac received `{"status":"ready"}` with a matching hostname and trusted CA. The independent client network received 401 on the protected status endpoint without credentials, then opened all five tab pages with its browser credential. The VM client also opened the Dashboard configuration deep link and called the five native section APIs. |
| Codex process boundary | A real local command under the default rootless Docker configuration failed at bubblewrap namespace creation. Running the pinned CLI as the unprivileged Ubuntu service account with distribution bubblewrap succeeded. Under the restrictive workspace policy, it wrote inside an isolated workspace and could not read a sibling attempt credential, a synthetic provider auth file or the non-dumpable broker's process environment. Real sign-in data was never used. |
| Background stage lifecycle | Through authenticated HTTPS a client captured synthetic Hub text and an attachment, created a fictional valuation, pinned the source revision, prepared company metadata and received HTTP 202 on queueing. The deployed systemd runner polled with its separate bearer credential, claimed the bundle and ran a deterministic command adapter. FastAPI validated the returned input/output, saved the result and reported a completed job awaiting human review. |
| Validator in the actual downloaded workspace | An early rehearsal found that the claim omitted nested financial contract fixtures. After correcting the resource copy, the worker ran the actual project validator in its freshly downloaded workspace. **603 of 603** offline checks passed. The deployed API image also passed all 603. |
| Explicit retry | Retrying the failed job delivered a new attempt; the corrected result was validated and available from the result API. |
| Interrupted callback and bounded replay | A separate fictional `TEST.B` record exercised a ticker containing punctuation. The TLS proxy stopped just before callback delivery. The worker wrote `result.zip` to its private spool and its service stopped. After restarting Caddy and the worker, the server accepted the same attempt's callback. The adapter invocation counter was **1**. The result API returned `TEST.B` and the original Hub link and attachment bytes were intact. |
| Container recreation | Recreating both the app and PostgreSQL preserved completed results across API restart; the HTTPS client revisited the same records. |
| Full backup and restore | The documented helper quiesced writers and backed up PostgreSQL, Hub files, valuations, TLS state, matching credentials and the worker spool. It restored to a second Compose project with fresh volumes and the scheduler suspended. All six stored checksums passed. Two completed jobs retained identical result-document and archive digests in the source and recovery databases. Both restored records returned their pinned source revisions and exact original attachment bytes. The recovered proxy's public root certificate was byte-identical to the original and its URL authenticated with the existing scoped trust. |
| Final source rebuild | The release including the latest stage-state handling rebuilt and the authenticated five-section checks and stored dotted-ticker result passed again. |

The rehearsal exercised the actual app, database, proxy, worker process, TLS trust and persistence. A deterministic adapter supplied fictional stage outputs. The installed Codex CLI executed offline sandbox commands. Account sign-in, device authorisation, a paid model request and live financial acquisition require the operator’s own account and permissions.

During the disposable rehearsal the Mac listener stayed on loopback. A separate client namespace tested TLS naming, trust and authentication. A physical second device, the Mac’s LAN firewall, DNS on the user’s network, broadband NAT and public internet reachability still need the second-machine checks in the runbook. The cloud/AMD64 path is documented for a subsequent rehearsal; this run used ARM64. No public DNS entry, router rule or host-wide certificate trust was configured.

## Application release gate

The final `deploy/verify.py` run passed on the Mac against a disposable PostgreSQL database. It reported 313 Python tests across the workspace and seven test locations, with nine expected skips: one Linux-specific process-isolation check, two historical-data checks and six private workbook checks. The independent Ubuntu sandbox diagnostics above verified the Linux process boundary. The 36 frontend tests, the compiled five-tab browser scenario, frontend formatting/build, generated OpenAPI/TypeScript agreement and all 603 financial contract checks passed.

The new [callback integration tests](../../app/backend/tests/test_agent_jobs_api.py) exercise thirteen scenarios, including refresh/restart, explicit retry, cancellation, credential separation, malformed archives, mode changes, immutable rerun context, simultaneous review/dispatch, failed research diagnostics and the deployed CLI. The [repository tests](../../app/backend/tests/test_agent_jobs_repository.py) verify competing claims and durable attempts; the [runner tests](../../app/backend/tests/test_agent_runner.py) verify subprocess ownership, restricted credentials and callback replay.
