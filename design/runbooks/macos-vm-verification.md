# macOS VM rehearsal · 6 December 2026

This records the temporary local rehearsal for [WS-12](../stories/workspace.md#ws-12--develop-and-research-inside-a-remote-desktop-vm-proposed). Use the [DIY guide](macos-vm.md) to build your own VM; this record distinguishes observed results from instructions and unperformed checks.

## Scope and host

The operator authorized a disposable local macOS VM, followed by removal of its VM/test data while keeping setup scripts, documentation and installer downloads. The existing Lima application server, source data and host account credentials were outside the rehearsal.

| Item | Observed value |
| --- | --- |
| Physical Mac | Apple Silicon Mac15,10; 14 CPU cores; 36 GiB RAM |
| Host macOS | 26.7.3, build 25G342 |
| Initial free disk | Approximately 192 GiB |
| UTM release | 5.0.9-2; application 5.0.9, build 132 |
| UTM installer SHA-256 | `1a76ddcf61ab424a5ae1d1b68a16a9b2e84b748716afce905ee77740d8e86127` |
| Temporary VM | `research-macos-verification-20261206`; Apple backend; 6 CPUs; 12,288 MiB RAM; 96 GiB disk capacity |
| Isolation configuration | Shared NAT network; clipboard sharing false; no shared host directory; no attached host USB device |
| Console configuration | 1920×1200 display, dynamic resolution, keyboard and trackpad |

## Live infrastructure checks

- Downloaded the pinned official UTM release. Its bytes matched the SHA-256 above. `codesign --verify --deep --strict` passed; `spctl` accepted the notarized Developer ID application. Signing identity was Turing Software, LLC (`WDNLXAD4W8`). Ran the maintained `prepare_utm.sh --apply` against the retained installer/app successfully.
- Staged UTM under `data/deployment/macos-tools/UTM.app`. No `/Applications` installation was made. The read-only installer disk image was detached after preparation.
- UTM initially listed no registered VMs. The maintained Python helper created the named temporary VM and persisted its UUID/ownership token. Inspected its actual configuration to confirm the isolation and console settings above.
- The first real lifecycle attempt exposed AppleScript's requirement to materialize a returned configuration record before reading its Notes field. Fixed the helper and regression coverage; the corrected ownership check and installation command succeeded.
- UTM accepted the installation request, downloaded Apple's compatible restore image and completed restoration. The installer reports zero restore progress during the download; this was not a failed installation. Final status reported `installation: installed` and `power_status: stopped` before first boot.
- Read-only checks against the active installer confirmed that deletion is refused even while VM power is reported as stopped. The explicit installer-reset recovery flag does not bypass a known active installation.

- The maintained `start --apply` command booted the guest and opened its graphical console. A screenshot captured through UTM's supported VM-display API showed macOS's welcome screen; a pointer click on Continue advanced to the Language screen. This verifies actual graphical output and pointer input in this guest. It does **not** verify the Codex app or its Computer Use integration.
- Stopped before account creation, app installation or sign-in. The separate host Computer Use helper was unavailable in this session, so the visual check used UTM's supported capture/input commands and image inspection, not Codex running inside the guest.

## Cleanup completed

Setup Assistant did not respond to the normal shutdown request. Because this guest contained no account, application data or unsaved work, used the documented explicit `stop --force --apply`. Waited for that command to finish and confirmed actual `power_status: stopped`; a concurrent status request correctly refused the held lifecycle lock.

Ran guarded deletion with the exact rehearsal name and ownership manifest. The receipt now records `stage: deleted`. UTM's final VM list contained no entries, and an exact filesystem check confirmed that `research-macos-verification-20261206.utm` no longer exists. Quit the UTM instance started for this trial. Removed the temporary boot screenshot and source-archive check files. No guest account, provider session or remote pairing was created, so there was nothing to sign out or unpair.

Kept the requested setup material:

- Commented source scripts and all guides/tests.
- `data/deployment/macos-tools/UTM-5.0.9-2.dmg` and its verified staged `UTM.app`.
- `data/deployment/macos-vm-verification/state.json` and lock as the small deletion receipt; the receipt is not a VM disk.
- UTM's Apple installer cache was left intact for reuse. macOS prevented listing the protected cache directory from this automation session, so no particular cached IPSW filename/checksum is claimed here. The next automatic restore can reuse UTM's cache; select and record a retained IPSW explicitly if an exact guest OS is required.

The existing Lima deployment and original financial records were not operated on by this rehearsal. The lasting development VM has deliberately **not** been left installed; create it yourself with a new name/state path using the guide.

## Script verification

The host lifecycle, guest setup/verification and source/update suites pass **56 tests**, using isolated fixtures and mocked package/lifecycle commands. They cover preview behavior, host/guest guards, ownership collisions, identity checks, install/start/delete restrictions, temporary-data isolation and explicit release-tool selection. All three shell entry points pass `bash -n`. Documentation validation checked 243 local links, balanced fences and 15 shell examples; the example SSH configuration was inspected with `ssh -G` without connecting.

Built and inspected an actual development source archive. It contains the new helpers, guides, tests, native launcher and explicitly allowed developer documentation/workflow. Only the public `data/README.md` enters from `data/`; private runtime data, credentials and installed dependencies remain excluded. Removed the temporary archive after inspection.

The guest verifier was reviewed against the installed `pgserver` API without starting a host database. It calls the public factory for a fresh random temporary path, clears inherited live credentials/settings, disables scheduling, checks readiness/pages/assets/status, and stops its database before deleting its own data. `--release` requires the prepared private pnpm and native Chrome.

These checks do not stand in for running Homebrew or the application inside a fully configured guest. No guest package installation, application release gate, provider/model job or source-data import was performed during the infrastructure rehearsal.

## Manual acceptance still required

| Check | Status and reason |
| --- | --- |
| Guest account and development installation | Not tested; complete Setup Assistant, Homebrew and guest setup yourself |
| Current Codex desktop account and plugins | Not tested; fresh guest sign-in and chosen configuration required |
| Native Codex remote connection from another device | Not tested; pair the VM as a new host using the [remote guide](macos-remote-access.md) |
| Computer Use inside the VM | Not tested; grant guest permissions and perform the harmless native-app/browser checks |
| Signed-in browser and 1Password integration | Not tested; guest account/MFA/vault setup remains manual |
| Financial terminal | Pending product selection and macOS/VM compatibility check |
| Another machine opening the guest development app | Not tested; the guide provides the private SSH route/tunnel procedure |
| Reconnect, screen lock, reboot and unattended availability | Not tested beyond the recorded infrastructure boot; verify after guest account setup |
| Cloud hosting, pipeline and publishing from the guest | Deferred; the current production updater remains Lima-host-specific |
| Independence from this physical Mac | Not met by design: this local pilot stops when its host is unavailable |

The full WS-12 story remains Proposed until its workstation and migration acceptance criteria pass. The setup scripts recreate supported runtimes and locked project dependencies, not a copy of the host's passwords, browser profiles, every application setting or exact OS/runtime patch versions.
