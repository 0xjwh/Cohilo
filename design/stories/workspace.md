# Shared workspace

### WS-01 · Navigate all five sections

As a researcher, I can open the application or bookmark a section and land in the correct workspace view.

- The shared header and browser titles identify the application as Cohilo, including selected Hub sources and Valuation records. Existing section names and URLs remain stable.
- Opening the root leads to Dashboard. Each of the five tabs, and Dashboard configurations, serves the same compiled entry. The current section is marked in navigation.
- A direct link, a reload and the browser's back navigation retain the selected URL. A missing page returns a missing-page response.
- Native controls load for the chosen feature. Changing tabs isolates page-specific event listeners.

Verification uses the [HTTP integration tests](../../app/backend/tests/test_deployment.py) and the [five-screen browser test](../../app/frontend/tests/screens.browser.mjs). For branding acceptance, open all five sections plus Dashboard configurations, then select a Hub source and a Valuation record using disposable fixtures: the shared header reads Cohilo and each browser title includes Cohilo.

### WS-02 · Protect one private workspace

As the operator, I can open local development without signing in and configure one credential when hosting the application, its records and files.

- An unauthenticated request to a protected page, API, attachment or API description receives a sign-in challenge when authentication is configured. A request with a foreign Host or an explicit foreign Origin is rejected.
- Explicit local development mode opens pages, APIs and attachments without a browser login, including the private LAN HTTPS development address. Fresh development setup selects this mode. Existing credentials can remain configured for a later switch back to hosted mode.
- With local development disabled, a remote origin requires HTTPS and a password. Worker callbacks continue to require their own credential in both modes. Host and Origin validation remains enabled. Compose publishes only a loopback app port and keeps the database on its internal network.
- The health checks permit a deployment monitor to read liveness/readiness without credentials. Their bodies contain status and, for liveness, an opaque workspace identifier.
- Invalid JSON, duplicate keys, unsupported media types and oversized commands fail before a write. A stale revision returns the owning feature's conflict response.

Verification uses [HTTP policy](../../app/backend/http_policy.py) and the [access and request tests](../../app/backend/tests/test_deployment.py), plus [local development access tests](../../app/backend/tests/test_local_access.py).

### WS-03 · Start or reopen the desktop workspace

As the operator, I can open the same desktop workspace twice without starting competing servers against it.

- On a prepared Mac, **Open Cohilo.command** opens the configured loopback origin. The previous **Open Research Workspace.command** remains a compatible shortcut. The launcher starts the managed PostgreSQL instance as needed. On first managed startup, discovered source stores are imported before serving requests.
- A checkout or database directory can contain spaces, Unicode or a long pathname. PostgreSQL uses an owner-only Unix socket directory and the original data directory across launches.
- A later launch with the same identity and port reopens the running application. If a different listener occupies that port, the launcher reports the conflict.
- Closing the server releases its scheduler. State survives the next launch through PostgreSQL and the configured file roots.

Verify on a prepared desktop by opening the launcher twice, creating a synthetic draft and restarting. The launcher checks the running instance identity. Socket tests cover private directory permissions and competing aliases. Integration tests exercise persistence across application instances. [Launcher](../../app/backend/__main__.py) · [Socket tests](../../app/backend/tests/test_desktop.py) · [Integration tests](../../app/backend/tests/test_deployment.py)

### WS-04 · Migrate a store without losing its history

As an operator, I can bring a saved workspace into a fresh deployment and reconcile the imported state.

- Startup applies ordered migrations under a database lock. A previously applied SQL file with different content or history stops startup.
- An operator can import each supported source from an explicit path. A successful import preserves its identities, provenance and history according to the feature's import story. An identical retry can complete after an interruption. A conflicting historical file is reported and remains available to investigate.
- A failed first desktop import leaves the cutover marker unset so it can resume. For an external database, the operator controls the initial import and verifies the results before allowing edits.
- Browser-only Portfolio drafts require a separate user action to load or export from the original browser and origin.

Verification uses [migration code](../../app/backend/migrate.py), [import and restart tests](../../app/backend/tests/test_deployment.py), [board and journal imports](../../app/backend/tests/test_postgres_board_journal.py), [Hub and Valuation imports](../../app/backend/tests/test_hub_valuation_postgres.py) and [Portfolio tests](../../app/backend/features/portfolio/tests/test_postgres.py).

### WS-05 · Run and recover a release

As an operator, I can replace the application image or restore an installation while preserving the database and original files.

- A fresh signed-in operator can open all five sections after application and database readiness succeed. A database outage makes readiness return 503; liveness remains available while the process is running.
- Replacing the application container reuses the database, attachments and valuation volumes. The deployment excludes private source stores from the built image.
- Restoring a matched database backup and both file trees into an isolated installation restores the same record IDs, attachments, valuation pins and saved drafts. A new edit after restoration creates the next revision.
- Any release that changes the public API regenerates the contract. The offline checker reports a stale API snapshot. Validation failures in financial contracts stop the release check.

Use the [release and recovery procedures](../deployment.md), [deployment tests](../../app/backend/tests/test_deployment.py) and [API reference](../api.md). CI installs PostgreSQL 16 dump/restore clients to match its disposable PostgreSQL 16 server when verifying database recovery.

### WS-06 · Share reviewed research across tabs

As a researcher, I can trace a valuation reference to the attributed reading I selected in Hub.

- A saved association identifies one source and revision. A later Hub review leaves existing associations pointing to the original version.
- Removing an association keeps its source and evaluation accessible. Following the link opens the exact saved revision, including its assessment and available attachments.
- An attachment, note or personal opinion supplied as context does not change mandatory financial evidence coverage.

[VAL-06](valuation.md) owns the pin operation. [HUB-11](hub.md) owns the versioned export. [Integration coverage](../../app/backend/tests/test_hub_valuation_postgres.py) exercises the boundary.

### WS-07 · Work from one source tree

As a maintainer, I can locate each feature's screens, server implementation and supporting resources together.

- The frontend's feature directories own their screens, styles and browser tests. The backend's matching directories own controllers, domain logic, repositories, contracts, workflows, tools and Python tests.
- Desktop records and original import sources live under data/. Changing the source location preserves saved artifact bytes, record IDs and relative evidence references.
- The packaged application starts using only the application source, its root import entry point and configured persistent volumes. Historical project folders are kept under archive/.
- The shared release command runs the relocated tests, API contract checks and financial fixture checks from the workspace root.

Verification includes the relocation regression and a fresh Docker build. [Relocation tests](../../app/backend/tests/test_layout.py) · [Release verifier](../../deploy/verify.py)


### WS-08 · Use the workspace on phones, tablets and desktops

As a researcher, I can use the same workspace on an iPhone, iPad or desktop without losing access to navigation, forms or evidence.

- All five sections and Dashboard configurations fit narrow phone (320–390 CSS pixels), tablet (768–1024 pixels) and desktop viewports without page-level horizontal scrolling. Wide evidence, holdings and planning tables scroll within their panels.
- Workspace navigation scrolls horizontally when needed; Settings remains visible. Hub and Valuation sidebars become dismissible drawers on tablets and phones. Controls, dialogs and forms remain reachable in portrait and landscape.
- Increasing Chrome page zoom on an already-open desktop page through 200%, 300%, 400% and 500% reflows the layout as the CSS viewport narrows and shortens. Text remains enlarged. The current workspace tab stays visible, automatic Dashboard layout follows the breakpoint, and history drawers and dialog forms remain fully scrollable even at a 256×160 CSS-pixel viewport.
- Touch form inputs use readable 16-pixel text and primary controls have at least 44-pixel touch heights. Content expands and reflows as the viewport changes; financial content is preserved.

Verification: [responsive browser scenarios](../../app/frontend/tests/screens.browser.mjs) exercise supported routes, narrow widths, drawers, dialogs and tables using disposable fixtures, with [real Chrome zoom checks](../../app/frontend/tests/zoom.browser.mjs) covering an already-open page and access to controls in short viewports. The zoom test uses full Chromium in headless mode so the browser settings page is available in CI; `CHROMIUM_PATH` can select a locally installed Chrome executable.

### WS-09 · Choose workspace appearance

As a researcher, I can choose Light, Dark or System appearance from Settings in every section.

- System is the default and follows device appearance changes while the page is open. Explicit Light or Dark takes precedence over the device setting.
- The choice applies to navigation, feature content, forms, dialogs and tables; status colors remain distinguishable. It survives reloads and section navigation, and changes in another browser tab synchronize.
- Theme is applied before the first stylesheet paints to avoid a light flash on dark pages. Invalid saved preferences use System; unavailable browser storage does not prevent opening the application or changing the current page's appearance.
- Settings is keyboard accessible, including native dialog focus handling and Escape to close.

Verification: [appearance browser scenarios](../../app/frontend/tests/screens.browser.mjs), using system preference emulation and storage failure fixtures.

### WS-10 · Inspect PostgreSQL through a private database browser

As the workspace operator, I can open pgAdmin over a private SSH tunnel and inspect each feature's saved tables and relationships using a dedicated reader.

- The optional viewer starts alongside a healthy, migrated workspace. It binds only the VM’s loopback port 5050. The existing Caddy routes and database network exposure stay the same.
- A separate web login opens a pre-registered PostgreSQL connection as `workspace_reader`. Provisioning is repeatable and retains issued credentials. The pgAdmin container receives only its web and reader credentials.
- The operator can inspect existing and future application-owned tables across the workspace schemas. Transactions default to read-only and actual grants reject modifications to application data, including after a client changes its transaction default.
- Recreating the viewer with its existing volume retains its settings. The workspace recovery procedure can restore application data independently, then the operator reapplies reader grants and starts the viewer.

Verification uses the [operator procedure and privilege query](../runbooks/database-browser.md), [Compose overlay](../../deploy/compose.admin.yaml) and [role provisioning](../../deploy/setup_database_browser.py).

### WS-11 · Update the existing VM from reviewed source

As the workspace operator, I can deploy a source change with one command while preserving the database, files, credentials and previous release needed for recovery.

- The Mac command finds the explicit, bundled or PATH Lima installation and transfers a source-only archive. Hash, path, member-type and size checks run before source replacement. A candidate image builds while the current application stays available.
- Queued or running jobs prevent maintenance without stopping services. After an idle queue is locked against new claims, the helper stops writers and captures a consistent, checksum-verified database/file/credential backup and the previous source/image.
- The existing migration history is verified, new append-only migrations run, and existing structured valuation reviews are backfilled idempotently. Original domain imports and credential generation are not repeated.
- Healthy startup and authenticated, hostname/CA-verified HTTPS checks precede restoration of formerly running worker/viewer processes. A stopped worker stays stopped. Failures after migrations keep writers stopped and report a matched recovery point rather than silently starting incompatible old code.
- An isolated VM development checkout uses a different Compose project, credentials and data volumes. Development never points its tests at the installed application's database.

Verification: [source-transfer and maintenance tests](../../app/backend/tests/test_vm_update.py), [update helper](../../deploy/update_vm.py), [development guide](../runbooks/development.md) and the dated [live verification record](../runbooks/local-vm-verification.md).

### WS-12 · Develop and research inside a remote desktop VM (Proposed)

As the operator, I can connect from another computer to a graphical VM containing my research tools, Codex and development checkout, so my local computer can serve only as a client.

- The chosen VM operating system and architecture support the named financial terminal, password manager, browser and Codex interface. Required vendor sign-in, remote-session and desktop integration behavior is verified rather than inferred from a successful package install. Native Computer Use and the operator's signed-in browser are required: Codex inside the guest must inspect and operate an actual native app window and the connected browser. A Linux-only workstation currently fails this acceptance criterion.
- A real second machine can reach the VM over a private network, log in after reboot, lock/unlock and reconnect to the intended working session. Remote desktop and administrative services are not publicly exposed. Test GUI automation across disconnect/lock separately; Windows requires an active unlocked desktop and unattended continuation is not assumed.
- Source, editor, browser profiles and downloads reside in the desktop guest. Builds/tests run there or in an explicitly connected Linux development guest, with no host-side development requirement. Development uses separate credentials and disposable data; it does not use the installed application's data stores.
- A separate GUI setup stage binds requests and reports to the owned VM generation, UUID, current network identity and a fresh request ID. Its guest helper checks the normal logged-in virtual-Mac account and expected bundle identities before opening 1Password, Chrome and Outlook. Missing apps, failed launches and pending authentication remain attention states; opening an app cannot count as authenticated. Increasing report revisions prevent an older imported confirmation from replacing a newer imported recheck.
- Personal app confirmations are explicit human assertions after a previously recorded launch of the same app version. Reports contain only allowlisted nonsecret identity/state/version/timestamp fields. Changing the request invalidates old reports, and rechecking an app or changing its version requires renewed confirmation. The current stage uses manual transfers and sign-in; no password fetching/typing, screenshot evidence or automatic session verification is implied.
- A reviewed release can be published from the VM development checkout through a verified update/recovery path without a required round trip through the Mac. Publishing does not overwrite that development checkout.
- Existing application records and original evidence survive a matched backup/restore and cutover. The unattended worker retains its separate service identity and sign-in; the desktop user's provider session is not assumed to authenticate the worker.
- A separate always-on host remains usable with the former development Mac shut down. A Mac-hosted trial explicitly records that it still depends on that Mac.

Implementation status: **local pilot tooling and GUI-stage scaffold implemented; end-to-end acceptance remains open**. The [commented macOS helpers](../../deploy/macos/README.md) prepare verified UTM, create/install/control an owned Apple VM, install the guest toolchain and run checks with disposable native PostgreSQL. The [DIY guide](../runbooks/macos-vm.md) covers GUI account setup and source transfer; the [guided app stage](../runbooks/macos-gui-setup.md) adds resumable launch/attention/operator-confirmation tracking for 1Password, Chrome and Outlook, with manual request/report transfer. [Remote access](../runbooks/macos-remote-access.md) prioritizes the same native Codex remote connection used on the physical Mac. Actual account sign-in, native Computer Use, a second client, the eventual financial terminal, VM-native publishing and off-Mac hosting must still pass their acceptance checks. [Historical verification and cleanup](../runbooks/macos-vm-verification.md) · [VM safety tests](../../app/backend/tests/test_macos_vm.py) · [Guest setup safety tests](../../app/backend/tests/test_macos_guest_setup.py) · [GUI-stage tests](../../app/backend/tests/test_macos_gui_setup.py) · [Generation/report-import tests](../../app/backend/tests/test_macos_pipeline.py). Keep this story Proposed until the full workstation workflow is verified.

### WS-13 · Host portable object storage alongside the application (Proposed)

As the operator, I can run file storage on the same VM as the application and move the complete installation to Azure or another Linux host without rewriting feature logic.

- The initial object-storage service is Garage with persistent data and metadata volumes in the application deployment. The local and Azure deployments use the same backend storage interface; hosting on Azure does not require Azure Blob Storage or an AWS account.
- The backend selects the private endpoint, bucket and credentials from deployment configuration. Feature code calls a shared storage interface; PostgreSQL retains object keys, sizes and digests, never a machine-specific absolute path as the object identity.
- Existing attachments, valuation evidence and result archives are copied and read back with matching digests before switching reads. Original volumes remain available until a matched restore has passed. Upload failures do not publish database references to incomplete objects.
- Authorized downloads, Hub-to-Valuation references, agent workspace materialization and callback replay retain their existing behavior. Application users and model processes do not receive storage administration credentials.
- Recreating containers preserves objects. A coordinated database/object backup stored outside the VM restores the same record identities and evidence on a clean host. The initial single-VM deployment is explicitly not redundant across hosts.
- ARM64 local deployment and the chosen Azure architecture each pass the storage operations, persistence and restore checks before being recorded as supported. A future managed-storage provider requires its own adapter verification and migration.

Implementation status: proposed; no Garage service or storage adapter is deployed yet. Verification follows the [storage migration and acceptance gate](../storage-direction.md#migration-and-acceptance-gate), with actual results recorded in the deployment verification log.

### WS-14 · Select API billing or the signed-in Codex allowance

As the operator, I can select direct OpenAI API usage in Settings or use my signed-in Codex allowance, so each new background job follows the intended billing source.

- The shared Settings dialog loads the preference from the backend and confirms a change only after it is saved. The default is off. It persists across browser refresh, sections and server restart. Stale revisions return a conflict and an unconfirmed save offers a reload.
- Each new job atomically captures the saved billing mode. Queued/running work, idempotent re-submission, explicit retries and callback recovery retain that mode; job details display it. A later preference change cannot redirect already queued work.
- API mode calls the OpenAI Responses API directly with the worker's privately configured API key. The same API account can hold promotional and purchased credits; the flag does not promise free usage or check that balance. Off invokes Codex with validated ChatGPT account authentication. Neither route silently falls back to the other.
- The browser, backend preference, job payload, model-visible tools and saved receipts never contain the API key. The API worker reads a private external credential file; Codex tool permissions deny that file and worker configuration. An API credential does not replace the Codex account login.
- The direct adapter has bounded file/research tools and preserves original request/dependency files. Forecast source restrictions and unavailable browser methods remain explicit. Both routes submit input/output/evidence through the existing validation and callback boundary; invalid data and missing mandatory evidence are not accepted as approved research.
- Missing credentials, provider failures, refusals, incomplete outputs or execution limits produce an inspectable failure. A provider request with uncertain outcome is not automatically repeated. Replaying an already prepared result callback does not run a model again.
- An old worker without API capability can claim only Codex jobs. A custom test adapter is Codex-only by default. Deployments preserve a previously disabled worker and never perform a paid call merely by installing this feature.

Verification: PostgreSQL repository and HTTP tests, offline provider/tool and runner tests, and the shared Settings browser scenarios. [Operator runbook](../runbooks/agent-billing.md) · [Repository tests](../../app/backend/tests/test_agent_jobs_repository.py) · [API tests](../../app/backend/tests/test_agent_jobs_api.py) · [Runner tests](../../app/backend/tests/test_agent_runner.py)

### WS-15 · Recreate the website through one unattended deployment (Proposed)

As the operator, after enrolling the repository, infrastructure identity and secret store once, I can issue one deployment command and obtain a healthy website without manually configuring its target machine or signing into desktop tools.

- GitHub Actions orchestrates the same versioned deployment entry point usable locally. Verification precedes publication, and only the trusted repository/environment can target a persistent deployment runner.
- Infrastructure, Linux configuration and application release are separate reproducible stages. The completed cloud path creates compute/network/DNS, configures dependencies, resolves machine credentials, starts services and checks the intended client-facing URL without interactive prompts.
- Website startup is independent of Chrome, a personal 1Password desktop login or Codex desktop pairing. Unattended workers use explicitly selected, separately provisioned service/API credentials; a healthy website alone does not pass worker acceptance.
- Credentials are resolved from the designated automation vault at the consuming step, never included in source/images/artifacts or printed. Existing database credentials are not silently rotated during a redeploy.
- Compute can be replaced without losing application records or original evidence. Durable storage, external backups and infrastructure state survive the disposable machine; a full rebuild and matched recovery are demonstrated with synthetic data first.
- Each run reports the source/image version, environment and health outcome. Failed or ambiguous operations retain recoverable state; migrations require their documented backup/recovery boundary.

Implementation status: **local development launcher and pipeline prepared; cloud/product acceptance open**. [deploy/app.py](../../deploy/app.py) starts and verifies a website on an existing Docker host. [Development deployment workflow](../../.github/workflows/deploy-development.yml) reuses [verification](../../.github/workflows/verify.yml) and scoped 1Password secret loading; it is not activated. [Tool choices and remaining stages](../runbooks/deployment-pipeline.md) select OpenTofu/Ansible for later cloud provisioning/configuration. [Launcher checks](../../app/backend/tests/test_app_deploy.py) use isolated credentials and mocked Docker. Existing production updates continue through their maintenance/recovery procedure. The separate [Mac generation controller](../../deploy/macos/pipeline.py) and [tests](../../app/backend/tests/test_macos_pipeline.py) do not satisfy the website's unattended criterion.
