# macOS VM deployment files

Start with the [DIY VM lifecycle guide](../../design/runbooks/macos-vm.md), then the [guided app setup stage](../../design/runbooks/macos-gui-setup.md) and [native Codex remote-access guide](../../design/runbooks/macos-remote-access.md). The [verification record](../../design/runbooks/macos-vm-verification.md) reports actual rehearsal results separately. This directory adds a macOS development workstation alongside the existing Linux application server. The [complete deployment map](../README.md) still covers Docker, Lima, HTTPS, data recovery and the background worker.

## Files you maintain

| File | Runs where | Responsibility and side effects |
| --- | --- | --- |
| [prepare_utm.sh](prepare_utm.sh) | Physical Apple Silicon Mac | Previews by default. With `--apply`, downloads pinned UTM 5.0.9-2, checks SHA-256, mounts the DMG read-only, copies the app into a chosen cache, verifies its signature/notarization and detaches the DMG. Does not create a VM or replace `/Applications/UTM.app`. |
| [host_vm.py](host_vm.py) | Physical Mac, Python 3.9+ | Validates prerequisites and controls one owned Apple-backend VM through UTM AppleScript. Creates JSON ownership state; performs create/install/start/stop/delete only with `--apply`. No third-party Python packages. |
| [pipeline.py](pipeline.py) | Physical Mac, optional workstation controller | Sequences create/install/wait/boot, status, or guarded destruction for a named generation. `gui-setup` issues a request bound to the live owned guest and imports a manually transferred app-status report. Keeps receipts outside checkout/runner temporary storage. It is separate from website deployment. |
| [gui_setup.py](gui_setup.py) | macOS guest's logged-in desktop account | Previews without reading files or apps. Apply validates the requested virtual Mac/account/adapter, checks fixed bundle IDs, opens 1Password/Chrome/Outlook and records pending or explicit operator-confirmed states. Does not fetch/type credentials, install apps or prove an authenticated session. |
| [guest_setup.sh](guest_setup.sh) | macOS guest, normal desktop user | Previews by default. With `--apply --inside-guest`, installs Python 3.12/Node 24/Git, private pnpm 11.25.0, the project's `.venv` and locked dependencies, then builds the frontend. Optional `--apps` installs Chrome, 1Password and VS Code. Current Codex desktop installation/sign-in is manual. |
| [guest_verify.sh](guest_verify.sh) | Prepared macOS guest | Previews by default. With `--run --inside-guest`, starts native PostgreSQL using a fresh temporary directory, checks the app with synthetic data and cleans up. `--release` additionally runs the existing project release gate and requires the guest's private pnpm and native Chrome; it downloads no fallback browser. Does not pair Codex or establish network access. |
| [../package_source.py](../package_source.py) | Original source owner, then later guest developer | Builds an allowlisted archive outside the source tree. `--development` includes tests and design docs for the guest checkout. No private data, installed dependencies, hidden account state or Git history is copied. |
| [macos-vm.md](../../design/runbooks/macos-vm.md) | Operator instructions | Ordered host/guest procedure, prerequisites, transfer, lifecycle, verification boundaries and cleanup. |
| [macos-gui-setup.md](../../design/runbooks/macos-gui-setup.md) | Operator instructions | Request/report transfer, app installation prerequisites, manual sign-in checks, confirmations, rechecks and stale-report recovery. |
| [macos-remote-access.md](../../design/runbooks/macos-remote-access.md) | Operator instructions | Native Codex pairing first; separately documents human Screen Sharing, optional SSH projects and app access from another machine. |

The scripts contain comments beside commands, validation branches and state transitions. Markdown explains the workflow and rationale. JSON ownership records are generated runtime data; adding comments to them would make them invalid JSON. Application dependency lockfiles are generated inputs, not a place for explanatory edits.

## Host controller commands

Always supply the same `--utm-app` and `--state-file` for one VM. The app defaults to `/Applications/UTM.app`; `prepare_utm.sh` instead stages it by default under `data/deployment/macos-tools/UTM.app`.

| Command | Meaning |
| --- | --- |
| `plan` | Prints proposed paths, resources and isolation choices; does not launch UTM or reserve state. |
| `preflight` | Checks Apple Silicon/macOS prerequisites and the selected UTM bundle/version; no VM creation. |
| `create` | With `--apply`, reserves ownership metadata, creates a blank stopped VM and records its UUID. Default resources: 12,288 MiB RAM, 6 CPUs, 96 GiB disk. `--ipsw` optionally selects a retained restore image. |
| `install` | With `--apply`, starts macOS restoration. Records the attempt before sending the UTM request; refuses any second attempt. After failure, clean up and create a fresh VM instead of reinstalling that disk. |
| `status` | Reads actual power/install progress through UTM; records completion only when installation is inactive and progress is at least 1. Creates/uses the lifecycle lock. Does not need `--apply`. A stopped power state can coexist with an active installer. |
| `identity` | Checks exact ownership and returns the VM UUID, name, power state and first virtual adapter MAC for GUI-request binding. It does not return the ownership token or inspect guest account sessions. |
| `start` | With `--apply`, boots the owned VM. First boot checks restore completion. `--confirm-installed` is a manual recovery assertion only after UTM lost progress and you independently checked success. |
| `stop` | With `--apply`, requests graceful shutdown of an installed guest and refuses active/uncertain installation. Check actual status afterward. `--force` delegates an immediate stop to UTM, risks unsaved changes and is not a general download-cancellation command. |
| `delete` | With `--apply --confirm-delete EXACT-NAME`, deletes only a stopped VM with matching UUID, name, Notes ownership token and Apple backend, while also checking installer activity. Leaves a deletion receipt. `--confirm-installer-reset` only permits a missing/failed install query after the operator fully quits/reopens UTM; it cannot bypass an active installer. |

Without `--apply`, the five mutation commands print a plan. The helper serializes real lifecycle commands through a neighboring lock file. Renaming the VM, changing its ownership Notes, losing its manifest or starting with a different manifest can make ownership checks fail; inspect the situation rather than removing the guard. A manifest with no recorded UUID represents an interrupted creation, not a disposable file that should automatically be overwritten.

Before quitting UTM to reset an interrupted installer, confirm no unrelated UTM guests are running. Normal completed-restore cleanup uses status, stop and delete without a reset flag. See the lifecycle guide for the exact manual recovery sequence.

## Generated state: what to keep and what cleanup removes

The optional pipeline controller can preview a complete workstation generation:

```sh
# Use a persistent directory outside the source checkout; no files are created in this preview.
python3 deploy/macos/pipeline.py create --generation trial-01 --state-root "$HOME/Library/Application Support/ResearchVM/state" --utm-app "$PWD/data/deployment/macos-tools/UTM.app"
```

Add `--apply` to create/restore/boot it. `status` uses the same arguments; `destroy` additionally requires `--confirm-delete research-macos-trial-01 --apply`. A normal destroy requests shutdown first; `--force-stop` is an explicit power-off choice. Use a new generation for the next rebuild and retain old receipts. Deadlines/failures preserve the VM and metadata for investigation; no automatic destructive cleanup is attempted. Creation ends at `ready_for_manual_setup`; the controller remains separate from the [website pipeline](../../design/runbooks/deployment-pipeline.md).

After Setup Assistant and guest software installation, the optional `gui-setup` command continues tracking that pipeline-owned generation. The [GUI runbook](../../design/runbooks/macos-gui-setup.md) uses `--generation dev-01 --state-root "$HOME/ResearchWorkspaceState"` as its example; use your actual existing values. Apply issues `gui-request.json`; you transfer it into the guest, run `gui_setup.py`, complete the visible account checks, transfer the report back and import it with `--gui-report`. Outlook is a separate manual installation; `guest_setup.sh --apps` does not install it. Exit 2 means attention is needed, while exit 0 after apply means all operator confirmations were recorded, not that app sessions were independently verified. `--restart-gui` changes the request ID; retain the old guest report and choose a new report path. There is no automatic transport or login in this stage.

| Location | Contents / lifecycle |
| --- | --- |
| Host `data/deployment/macos-tools/` by default | Pinned UTM DMG and staged app. Keep after the rehearsal as requested; excluded from source transfer. |
| Host `data/deployment/macos-vm/` by default | Private ownership JSON, deletion receipt and lock. `--state-file` selects the exact record; this folder is not the virtual disk. Keep receipts. |
| Host pipeline `STATE_ROOT/GENERATION/` | Persistent `vm.json`, `pipeline.json`, optional `gui-request.json` and normalized `gui-result.json`. Request/report files contain only allowlisted identifiers/app state, not credentials. Old request IDs cannot satisfy a restarted stage. |
| Guest GUI report path chosen with `--report` | Mode-0600 per-app progress/confirmation JSON and adjacent lock in a private directory. Transfer the report manually; a new request needs a new report path or deliberate archival of the old file. |
| UTM-managed VM bundle | Guest operating system, virtual disk and configuration. The guarded `delete` operation removes the owned rehearsal VM and its data. |
| Apple IPSW / UTM download cache | macOS installation download. Keep for reuse; default automatic selection is latest compatible rather than OS-pinned. Record image identity/checksum when selecting `--ipsw`. |
| Guest `~/src/research-workspace/` | Independent development source. Not a mount of the physical Mac's original checkout. |
| Guest `.macos-guest-setup/` within that checkout | Ownership markers, private pnpm, `env.sh`, actual `versions.txt` and completion stamp. Keep while using/resuming that checkout. |
| Guest `.venv`, frontend `node_modules` and `dist` | Rebuilt development dependencies/output. Recreated from source and locks; not copied from the host. |
| Guest `/private/tmp/rwcheck-*` | Disposable test cluster/files. Verification removes its own tree only after shutdown; failure may deliberately retain it for inspection. |

The scripts install the project's supported runtime versions and locked package graph. They do not clone the physical Mac's entire environment, credentials, browser state or OS patch level. The GUI stage records human checks for three apps; personal authentication, macOS permissions, native Codex remote pairing and the eventual financial terminal remain explicit user setup and acceptance steps.

## Why these implementation languages?

Python makes the host's validation, ownership JSON, locking and error handling easier to inspect than a large shell script; it also avoids unsafe shell construction when invoking native tools. Bash suits the smaller installer/package/check sequences already expressed as system commands. UTM AppleScript is the supported bridge to the GUI hypervisor. Future hosted infrastructure can add declarative provisioning after a destination is chosen; a rewrite of these helpers is not required merely to obtain a desktop.
