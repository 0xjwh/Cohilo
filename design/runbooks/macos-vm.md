# Build your local macOS development VM

Follow this guide to create an independent macOS desktop, install the project's development tools inside it, and connect through native Codex remote connections. The physical Mac initially hosts UTM; the guest owns the checkout, applications, browser profiles and development data. The [guided app stage](macos-gui-setup.md) records manual 1Password/Chrome/Outlook setup for pipeline-owned generations. The [remote-access guide](macos-remote-access.md) covers pairing, graphical access and another machine opening the app. The [script map](../../deploy/macos/README.md) explains the implementation.

This is a repeatable setup procedure, not a statement that every step has passed in a live guest. The [verification record](macos-vm-verification.md) lists actual results and remaining checks. Keep installation, dependency checks, native Computer Use and second-device access as separate acceptance results. Cloud hosting, production migration and a deployment pipeline are later work under [WS-12](../stories/workspace.md#ws-12--develop-and-research-inside-a-remote-desktop-vm-proposed).

## What you are creating

| Item | Initial choice | Reason / boundary |
| --- | --- | --- |
| Hypervisor | UTM 5.0.9-2, Apple Virtualization backend | A macOS GUI and a scriptable VM lifecycle on Apple Silicon |
| Guest resources | 6 CPUs, 12 GiB RAM, 96 GiB disk capacity | Starting allocation, adjustable before creation |
| Network | UTM Shared Network | Guest internet access and physical Mac↔guest connectivity; see the separate guide for another client |
| Host sharing | No shared folders; leave shared clipboard disabled | Source is transferred once into guest-owned storage |
| Development | Python 3.12, Node 24, pnpm 11.25.0, repository dependency locks | Rebuild the supported project environment inside the guest |
| Desktop applications | Chrome, 1Password, editor, current Codex-capable desktop app | Install and sign into these inside the guest |
| Application services | Native macOS development stack first; existing Linux server remains separate | Nested Docker inside the macOS guest is not a prerequisite or verified capability |

The initial host inventory was 36 GiB RAM, 14 CPU cores and approximately 192 GiB free disk. Recheck before allocating: available disk changes, and restore images, VM growth and build caches consume additional space. Keep capacity for the physical Mac and any existing Lima VM. The local guest still depends on this Mac remaining powered and awake.

The result reproduces the **supported toolchain and locked application dependencies**, not a byte-for-byte copy of this Mac. Homebrew supplies current patch releases, GUI apps update, and account settings are configured separately. `guest_setup.sh` records actual versions so differences are visible. An undecided financial terminal cannot yet be included in that reproducibility promise.

Run commands one at a time and resolve an error before continuing. Comments above commands explain their purpose. “Host” means Terminal on the physical Mac; “guest” means Terminal inside the VM. Do not run guest installation on the host.

## 1. Host: choose explicit paths and preview

Use an ordinary Mac account and Python 3.9 or newer. These host helpers use the Python standard library; installing the project environment on the host is unnecessary.

If `python3 --version` is missing or opens a developer-tools prompt, complete Apple's Command Line Tools installation on the **host** first. Run `xcode-select --install` in host Terminal, finish the graphical installer, then check `python3 --version` again. This prerequisite modifies host developer tools; the VM helper does not install them automatically. Continue only with Python 3.9 or newer. The guest will get its own separate Python 3.12 environment later.

```sh
# Enter the original source folder containing deploy/.
cd ~/Downloads/Cohilo
# Save an absolute source path for the remaining commands in this host Terminal.
mac_vm_root="$PWD"
# Keep the downloaded hypervisor and installer in the excluded runtime-data area.
mac_vm_tools="$mac_vm_root/data/deployment/macos-tools"
# Address the staged UTM app explicitly rather than an unrelated /Applications copy.
mac_vm_utm="$mac_vm_tools/UTM.app"
# Give this disposable rehearsal its own ownership record.
mac_vm_state="$mac_vm_root/data/deployment/macos-vm/rehearsal.json"
# Use the exact same name when confirming deletion of this rehearsal.
mac_vm_name=research-macos-rehearsal
# Confirm this is the native Apple Silicon architecture, expected to print arm64.
uname -m
# Record the host operating-system version.
sw_vers
# Confirm an available Python interpreter; the host helper needs 3.9 or newer.
python3 --version
# Check free capacity on the volume where the source/runtime cache lives.
df -h "$mac_vm_root"
# Show the UTM version, download URL and destination without downloading anything.
bash deploy/macos/prepare_utm.sh --cache "$mac_vm_tools"
# Show resources and isolation choices without opening UTM or creating metadata.
python3 deploy/macos/host_vm.py plan --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --name "$mac_vm_name"
```

Keep these variables in the same host Terminal, or set them again before later lifecycle commands. **Every command must use the same `--utm-app` and `--state-file`.** The helper's default app path is `/Applications/UTM.app`; omitting the explicit path would select a different location from this guide. The state file identifies a VM; changing `--name` later does not select another existing VM.

## 2. Host: prepare UTM

```sh
# Download the pinned DMG, verify its SHA-256, copy its app locally, and verify signatures.
bash deploy/macos/prepare_utm.sh --cache "$mac_vm_tools" --apply
# Open the verified staged application once to complete any normal macOS launch prompt.
open -a "$mac_vm_utm"
# Read platform and UTM version prerequisites without creating a VM.
python3 deploy/macos/host_vm.py preflight --utm-app "$mac_vm_utm" --state-file "$mac_vm_state"
```

The download script pins release **5.0.9-2** and its SHA-256 in source. UTM reports application version `5.0.9`; the release suffix identifies its packaging revision. The script retains the DMG and staged `UTM.app`, never replaces `/Applications/UTM.app`, and refuses an invalid existing download. Signature/notarization checks need normal access to macOS security services. If an automation sandbox prevents them, run the displayed command yourself in host Terminal; do not remove the checks or disable Gatekeeper. [UTM official release](https://github.com/utmapp/UTM/releases/tag/v5.0.9-2)

## 3. Host: create, restore and start the guest

```sh
# Preview allocation of one stopped, uninstalled VM; no --apply means no creation.
python3 deploy/macos/host_vm.py create --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --name "$mac_vm_name" --memory-mib 12288 --cpus 6 --disk-gib 96
# Create it, recording its UUID and a random ownership token before subsequent operations.
python3 deploy/macos/host_vm.py create --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --name "$mac_vm_name" --memory-mib 12288 --cpus 6 --disk-gib 96 --apply
# Preview installation, which is separate because the Apple restore download is large.
python3 deploy/macos/host_vm.py install --utm-app "$mac_vm_utm" --state-file "$mac_vm_state"
# Start the macOS restore onto this newly created guest disk.
python3 deploy/macos/host_vm.py install --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --apply
# Read power/install progress; repeat periodically until restoration finishes successfully.
python3 deploy/macos/host_vm.py status --utm-app "$mac_vm_utm" --state-file "$mac_vm_state"
# Boot the restored guest and open its desktop window.
python3 deploy/macos/host_vm.py start --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --apply
```

Approve the host's normal Automation request for the Terminal/script runner to control this UTM application if prompted. This permission only enables the lifecycle API; it does not configure guest account passwords or guest Computer Use permissions.

Creation allocates a blank disk and records ownership. Installation restores macOS onto that disk. The helper records the attempt **before** sending UTM the request and permits only one attempt per created VM, even if the reply is lost. A successful install command means installation **started**, not that it finished. `status` records success only when installation is inactive and progress reaches 1. A VM can report power `stopped` while its download/installer is active. Check install progress as well as power before proceeding. `status` may save the completed-install flag. [UTM lifecycle API](https://docs.getutm.app/scripting/reference/)

By default UTM selects Apple's **latest compatible** restore image; the guest OS is therefore not pinned. To reproduce a specific guest OS, retain its Apple IPSW, record its checksum and pass `--ipsw /absolute/path/to/restore.ipsw` to **create** before `--apply`. Keep that same option in the create preview. This selects the restore source; it does not bypass Apple's hardware/OS compatibility checks. Retain the image after rehearsal cleanup. [UTM macOS restore images](https://docs.getutm.app/guest-support/macos/)

Do not repeat `install`; it will refuse a second attempt. After a failed restore, use the cleanup procedure in step 9 and create a fresh VM/state record. If UTM was restarted and lost its progress record **after a successful restore**, inspect success in the UTM window first. Only after that manual verification may the first `start` add `--confirm-installed`; that flag is a recovery assertion, not an installation command. If creation was interrupted before recording a UUID, retain the manifest and inspect UTM before recovery; creating another VM blindly can leave an orphan.

## 4. Guest GUI: complete initial macOS setup

Complete Setup Assistant in the UTM window: language/keyboard, required agreements, a new development user and password, and a recognizable computer name such as `research-mac-vm`. Do not use Migration Assistant to copy the physical Mac. The current host is macOS 26; UTM's unattended account-provisioning API requires macOS 27 or newer on both host and guest, so this procedure deliberately uses the graphical setup. [UTM provisioning requirements](https://docs.getutm.app/scripting/reference/)

Leave shared directories and clipboard sharing disabled. Install applications in the guest and enter account credentials there yourself. An Apple account is a separate choice from the local development account; the setup scripts neither create nor copy one.

For the one-time source transfer, enable **System Settings → General → Sharing → Remote Login** inside the guest and restrict it to your guest user. Find its private IP in **System Settings → Network → the connected interface → Details → TCP/IP**. The physical Mac can reach a UTM Shared Network guest; a second computer needs the routing or native-relay procedure described separately. [Apple Remote Login](https://support.apple.com/guide/mac-help/allow-a-remote-computer-to-access-your-mac-mchlp1066/mac) · [Remote-access guide](macos-remote-access.md)

## 5. Host then guest: transfer source once

The development archive includes application code, tests, design documents and deployment helpers. It excludes private data, installed dependencies, hidden runtime state and account configuration. Its output must be **outside the source tree** and must not already exist. It contains no Git history; the reviewed local source folder is not currently a Git repository. A later private Git remote is a separate setup step.

In **host Terminal**:

```sh
# Create a unique transfer directory outside the source tree.
mac_vm_transfer=$(mktemp -d /private/tmp/research-macos-source.XXXXXX)
# Package source plus tests/documentation; omit --development only for a deployment release.
python3 "$mac_vm_root/deploy/package_source.py" "$mac_vm_transfer/workspace-development.tar.gz" --development
# Record this checksum and compare it with the guest's copy before extraction.
shasum -a 256 "$mac_vm_transfer/workspace-development.tar.gz"
# Replace both parts of this example with the actual guest user and Shared Network IP.
mac_vm_login='developer@192.168.64.2'
# Transfer the one archive through the guest's authenticated SSH service.
scp "$mac_vm_transfer/workspace-development.tar.gz" "$mac_vm_login:~/Downloads/workspace-development.tar.gz"
```

On first connection, verify the SSH fingerprint against the intended VM before accepting it; then authenticate using that guest account. This transfers source, not the host's SSH keys or authentication agent. The example address is a placeholder, not a discovered guest address.

In **guest Terminal**:

```sh
# Compare this hash with the value printed in host Terminal; stop if they differ.
shasum -a 256 ~/Downloads/workspace-development.tar.gz
# Keep new checkout-parent directories private to the guest account by default.
umask 077
# Create a conventional source parent inside the guest's home directory.
mkdir -p ~/src
# Create a fresh checkout directory; an existing directory is a reason to stop and inspect.
mkdir -m 700 ~/src/research-workspace
# Extract only into that newly created guest directory.
tar -xzf ~/Downloads/workspace-development.tar.gz -C ~/src/research-workspace
# Make the guest-owned source your working directory for all development commands.
cd ~/src/research-workspace
```

After this transfer, the guest checkout becomes the development source of truth. Editing the physical Mac's original folder does not synchronize changes. Keep original production data in its existing storage until a separate, backed-up migration is requested. The initial guest checks use fresh synthetic stores.

## 6. Guest: install prerequisites and development tools

Open Terminal **inside the VM**, then:

```sh
# Ask macOS to present its developer-command-line-tools installer; finish the GUI prompts.
xcode-select --install
# After installation finishes, confirm that macOS can locate the developer tools.
xcode-select -p
```

Install Homebrew inside the guest using the current [official installation instructions](https://docs.brew.sh/Installation). The official `.pkg` is an option for graphical installation. On Apple Silicon its prefix must be `/opt/homebrew`; follow the installer's instructions for making `brew` available in the guest's shell. This initial operating-system setup can request the guest administrator password. Routine project setup below runs as the normal guest user, without `sudo`.

```sh
# Confirm this resolves to the guest's Apple Silicon Homebrew installation.
brew --prefix
# Print the installation plan without modifying packages or source.
bash deploy/macos/guest_setup.sh --workspace "$PWD" --apps
# Install the toolchain, locked project dependencies and optional desktop applications.
bash deploy/macos/guest_setup.sh --workspace "$PWD" --apps --apply --inside-guest
# Select this checkout's Python, Node and pnpm for the current guest Terminal.
source .macos-guest-setup/env.sh
# Inspect the versions actually installed rather than assuming patch versions stayed fixed.
cat .macos-guest-setup/versions.txt
```

`--apps` installs Chrome, 1Password and Visual Studio Code; omit it if you prefer downloading those installers yourself. Outlook is not included; install it separately if using the [guided GUI setup stage](macos-gui-setup.md). **Install the current Codex-capable desktop app separately from OpenAI's official download/guide**, then select Codex and complete sign-in inside the guest. The script deliberately does not assume that a Homebrew package named `chatgpt` is the required desktop product. [OpenAI desktop setup](https://learn.chatgpt.com/docs/app) · [Official download](https://chatgpt.com/download/)

The setup installs Homebrew `python@3.12`, `node@24` and Git; pnpm 11.25.0 goes into `.macos-guest-setup/npm`. It creates an owned `.venv`, applies Python constraints from `requirements.lock`, performs a frozen frontend install and builds the frontend. It does not edit your shell profile; source `env.sh` again in new development terminals. It refuses physical Macs, root, shared `/Volumes` checkouts and an existing virtual environment it did not create. These guards make a wrong-terminal paste fail before package installation.

The `.macos-guest-setup` marker tracks this exact checkout; retain it when resuming a partial install. Inspect an unexpected pre-existing directory rather than deleting it to bypass a refusal. Completing this step does not start the app, import financial records, pair Codex, or sign into desktop applications.

## 7. Guest: verify native development against disposable data

```sh
# Show the isolated check plan without starting PostgreSQL.
bash deploy/macos/guest_verify.sh --workspace "$PWD"
# Start a temporary native database, check readiness/pages, then remove its temporary data.
bash deploy/macos/guest_verify.sh --workspace "$PWD" --run --inside-guest
# Run the broader existing project release gate against a fresh disposable database too.
bash deploy/macos/guest_verify.sh --workspace "$PWD" --run --inside-guest --release
```

The smoke check creates schema and storage under a new `/private/tmp/rwcheck-*` directory, disables scheduling and exercises the app through FastAPI's test client. It clears inherited deployment connection settings. It does **not** prove a listening network server, the GUI, native Codex remote pairing or Computer Use. The release gate adds the repository's build, browser, contract and Python checks; it **requires** the guest-installed private pnpm and `/Applications/Google Chrome.app`, failing early if either is absent. `--apps` supplies Chrome; the check does not download a fallback browser. If startup or shutdown fails, inspect any reported retained temporary path/process before removal. Do not substitute a production database to make a test pass.

For daily app launch and another machine's browser, use [the development app/tunnel steps](macos-remote-access.md#5-let-another-machine-use-the-app). The native launcher binds loopback and can import recognized stores on first managed start, which is why this rehearsal uses a source-only checkout and empty data.

## 8. Guest and second device: accept the intended workflow

If you created the VM with the optional generation controller, continue with [its GUI setup stage](macos-gui-setup.md): issue the host request, copy it into the guest, launch/check the three supported apps and import the nonsecret report. That stage keeps manual authentication visible and resumable. It does not adopt a VM made directly by the lower-level commands in this guide, transfer files automatically or prove a live account session. For a directly created VM, perform the app checks manually or use a fresh pipeline-owned generation when you next rebuild; do not invent ownership receipts.

Follow [native Codex remote setup and its acceptance checks](macos-remote-access.md#2-enable-the-same-native-codex-remote-experience). Pair the VM as its own host. Prove a remote chat edits the guest checkout, operates a harmless native app there, and uses the guest's browser profile. Complete account/MFA and Screen Recording/Accessibility prompts yourself. Test reconnect, lock and reboot separately.

Screen Sharing is available for your own graphical access; it is not a substitute for the native Codex connection you requested. For another machine on the same LAN, the remote guide supplies an optional **SSH jump through the physical Mac** to reach the Shared Network guest, plus desktop/app tunnels. This requires manually enabling host Remote Login and authenticating both hops. Native Codex relay pairing does not require host SSH. A successful SSH command does not prove that Codex's visual tools target the VM. Record which checks actually passed. Keep the selected financial terminal pending until its exact product and architecture requirements are known.

The existing Linux server and worker remain separate. After development works in macOS, a later release/pipeline change must provide an explicit guest-originated deployment route, disposable CI databases, a matching backup/restore rehearsal and reviewed publication to the Linux service. The present `update_vm.py` assumes Lima management from the physical Mac; do not treat it as a cloud deployment command or run it inside the guest expecting it to find the host's Lima instance. [Current development/release procedure](development.md)

## 9. Host: stop and remove the disposable rehearsal

When the rehearsal is complete, remove its Codex remote pairing and sign out of any test accounts you personally configured. Save only the verification notes and source changes you intend to keep. Guest deletion permanently removes its local files and application settings.

In the original **host Terminal**, with the same path variables:

```sh
# Ask this exact owned guest to shut down normally; save guest work first.
python3 deploy/macos/host_vm.py stop --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --apply
# Confirm power_status is stopped; shutdown_requested alone is not proof of completion.
python3 deploy/macos/host_vm.py status --utm-app "$mac_vm_utm" --state-file "$mac_vm_state"
# Preview deletion of the owned guest, retaining downloads and source scripts.
python3 deploy/macos/host_vm.py delete --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --confirm-delete "$mac_vm_name"
# Delete only the stopped VM whose UUID, name and Notes token match its ownership record.
python3 deploy/macos/host_vm.py delete --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --confirm-delete "$mac_vm_name" --apply
# Read the retained receipt; its stage should be deleted after successful removal.
cat "$mac_vm_state"
```

If graceful stop of an installed guest is ignored, shut down from its Apple menu and check status again. `stop --force --apply` is available only when you deliberately accept losing unsaved guest changes; it is not the normal shutdown path. The default stop also refuses an active/uncertain installer. Never use `stop --force` as a general download-cancellation command: UTM behaves differently while downloading and while restoring.

**Interrupted installer cleanup:** a stopped power state alone does not establish that download/restore has ended. Delete refuses an active installer, and refuses an unknown/failed install query after an attempt. If you need to abandon that rehearsal, first check that **no unrelated UTM guests are running**. Fully quit UTM to cancel its asynchronous task, reopen the same staged app, and verify the rehearsal is stopped. Only then repeat the deletion command with the additional `--confirm-installer-reset` flag. This flag asserts that you performed the quit/reopen; it permits a missing/failed installer query but **never overrides a reported active installer**. Normal completed-installation cleanup needs no reset flag.

```sh
# Use only after the manual full UTM quit/reopen and stopped-VM checks described above.
python3 deploy/macos/host_vm.py delete --utm-app "$mac_vm_utm" --state-file "$mac_vm_state" --confirm-delete "$mac_vm_name" --confirm-installer-reset --apply
```

Never replace these commands with a recursive deletion of an inferred VM directory. The helper refuses another VM's identity, a renamed/reused machine, and deletion while running.

Keep the deletion receipt and lock file, source scripts/docs, staged UTM application, its DMG and any retained IPSW/downloads. The owned guest disk and its disposable data are removed. Do not delete the existing Lima server, original source/data or unrelated virtual machines. UTM owns the actual VM bundle location; the state directory stores metadata, not the guest disk.

To build your lasting development VM yourself, return to step 1 with a **new** state filename such as `data/deployment/macos-vm/development.json` and name `research-macos-dev`. A deleted rehearsal's receipt intentionally prevents reusing its state path. Reuse the verified UTM download and selected IPSW, then repeat guest setup and pairing. Back up the lasting guest's source and application data independently of this physical Mac before relying on it for daily work.

## Why Python and shell are both used

The host controller uses Python 3.9+ standard-library code because validation, JSON ownership records, file locking, subprocess errors and refusal to delete the wrong VM are clearer there. It calls UTM's supported AppleScript interface rather than editing UTM's internal bundle format. The shell scripts express short package-install/download sequences and make their individual operating-system commands visible. Neither language supplies or limits the graphical desktop.

Future cloud infrastructure can use a provider's declarative tooling once the compatible hosted Apple hardware and backend destination are selected. Configuration management can then reuse the guest prerequisites and verification commands. A local script is useful now without pretending that hosting, unattended account setup, secrets management, production release and rollback are already implemented.
