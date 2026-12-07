# A remote desktop VM for research and development

Status: **local macOS pilot tooling implemented; full workstation acceptance remains open**. Start with the [DIY setup guide](macos-vm.md), [native Codex remote access](macos-remote-access.md) and [actual verification record](macos-vm-verification.md). **Required: native Computer Use plus access to the operator's signed-in browser. A Linux-only workstation does not meet this requirement.** This records the direction on 6 December 2026 and remaining work for [WS-12](../stories/workspace.md#ws-12--develop-and-research-inside-a-remote-desktop-vm-proposed). The existing [server installation](local-vm.md) and [update/recovery procedures](development.md) remain applicable to the Linux VM. [Complete deployment file map](../../deploy/README.md)

## What exists today

The current design is a headless Ubuntu application server inside Lima on the Mac. Docker runs the web application, PostgreSQL and HTTPS proxy, with an optional pgAdmin browser. A native Linux service runs background Codex jobs when separately signed in and enabled. None of those components supplies an interactive operating-system desktop.

The creation script selects 4 CPUs, 5 GiB RAM and a 32 GiB disk, disables Mac folder mounts, and automatically forwards the application's HTTPS port. The installed configuration inspected on 6 December identifies an ARM64 VZ Linux guest with `video.display: none` and no X11 forwarding. This confirms the configured headless design. A restricted-session `limactl list` could not read the host boot-session ID, so its reported `Broken` status is not sufficient evidence of an actual VM failure; current live health was not established by this review.

The [existing development guide](development.md) assumes source editing on the Mac, source archives copied into Linux, and a Mac command to publish updates. It offers a separate guest development directory and VS Code Remote SSH, but those do not install a full remote desktop. A VS Code UI on the Mac with remote execution is useful, but the requested outcome is an editor and all tools inside the remote computer.

There are three distinct interfaces:

| Interface | What you can do | Current support |
| --- | --- | --- |
| Workspace website / pgAdmin | Use the research application or inspect database tables | Implemented; pgAdmin is optional |
| SSH or `limactl shell` | Manage Linux, run scripts, edit text, inspect containers | Documented |
| macOS workstation | See a desktop, install Chrome, a password manager, financial tools and editor | UTM lifecycle and guest setup scripts available; account and remote acceptance pending |

A container-management GUI would manage containers. It would not create the desktop session you want. Installing Chrome in the app container would also be the wrong persistence/lifecycle boundary: desktop tools belong to the workstation user's operating system and home directory.

## Target arrangement

```mermaid
flowchart LR
    Client[Your Mac or another computer] -->|Native Codex remote connection| Desktop[macOS desktop VM in UTM]
    Client -->|UTM console or private Screen Sharing| Desktop
    Desktop --> Tools[Chrome, password manager, financial tools]
    Desktop --> Dev[Editor, Codex, Git, source and tests]
    Dev --> Test[Native Mac tests with disposable PostgreSQL]
    Dev -->|Optional private connection| Linux[Linux development containers]
    Dev -->|Reviewed release| App[Application server containers]
    App --> Saved[Persistent database and evidence]
```

The client supplies the screen, keyboard and mouse. Your editor, source, builds, browser profiles and downloads live on the VM. A disconnected remote-desktop client should leave work available when you reconnect; test the chosen remote-desktop session's behavior rather than assuming it preserves every application. The unattended worker must continue as its own service independently of the interactive desktop.

Use a **macOS VM in UTM on this Apple Silicon Mac** for the first interactive-workstation pilot, and retain Linux for the Docker application and native worker. Initially the existing Lima guest can remain that Linux server. Source editing and Codex run inside the macOS guest; Linux development builds/tests can run on a separate private development environment. Docker inside the macOS guest would require another supported virtualization layer; neither nested virtualization nor Docker Desktop inside this guest is assumed. The workstation can later move to compatible hosted Apple hardware or a dedicated Mac, with Linux services hosted separately.

## Choose the operating system around the required tools

The password manager is **1Password**; the financial terminal is not yet selected. **Codex must be able to inspect and operate native application windows and use the operator's authenticated browser session.** The operator wants graphical installation and everyday setup, with this Mac acceptable as the initial VM host and inexpensive off-machine hosting also under consideration. Verify the eventual terminal's native OS/CPU requirements, browser/Excel integration and permission to run in a VM or remote session before committing to it. A terminal emulator such as GNOME Terminal is different from a licensed financial-data terminal; neither the application's shell nor a browser automatically substitutes for a vendor desktop client.

| Candidate | When it fits | Remaining checks |
| --- | --- | --- |
| Ubuntu/Linux server | Application hosting, worker jobs and development builds/tests | Does not currently meet the native Computer Use workstation requirement |
| macOS VM in UTM on this Mac | **Preferred first pilot:** familiar desktop, native macOS Computer Use, Chrome and 1Password | Verify automation inside the actual guest, Screen Recording/Accessibility permissions, remote access and availability of the eventual financial terminal |
| Windows desktop VM | Fallback only if the eventual financial terminal requires Windows | Verify the exact terminal on ARM64 for a Mac-hosted guest, or x64 on a hosted machine; verify active desktop and remote-session behavior |

The operator prefers macOS and is already familiar with it. **Pilot a macOS VM in UTM on this Mac**, with the ChatGPT/Codex desktop app, Chrome, 1Password and editor installed inside the guest. UTM documents macOS guests on Apple Silicon, and OpenAI documents macOS Computer Use; those two support statements do not establish that every permission, display and remote-access behavior works in this exact guest. Prove them together before migrating work. There is no requirement to switch to Windows while the financial terminal remains undecided. Use Windows only if the selected terminal requires it, then choose its supported architecture and verify that application. [UTM macOS guests](https://docs.getutm.app/guest-support/macos/) · [Computer Use](https://learn.chatgpt.com/docs/computer-use)

Keep the current native worker on its rehearsed Ubuntu 26.04 environment and connect the macOS workstation to Linux development/server services privately. If a Windows-only terminal later requires the fallback, OpenAI supplies ARM64 and x64 Windows app packages. Parallels documents no nested virtualization/WSL2 inside Windows ARM on Apple Silicon, and current Codex no longer supports WSL1; use its Windows-native agent with separate Linux services in that case. [Windows app packages](https://learn.chatgpt.com/docs/enterprise/windows-deployment) · [Parallels limitations](https://kb.parallels.com/en/129497) · [Codex Windows modes](https://learn.chatgpt.com/docs/windows/windows-app)

The current Apple VZ VM on Apple Silicon is ARM64. Switching a setting does not make it a native x86 Windows/Linux machine: VZ does not virtualize Intel guests on ARM hosts. That is a host/architecture decision. [Lima VZ limitations](https://lima-vm.io/docs/config/vmtype/vz/)

OpenAI documents native Computer Use on **macOS and Windows**. For the macOS pilot, grant the app Screen Recording and Accessibility permissions **inside the guest**, then test native-app inspection and interaction there. Separately test guest login, screen lock, disconnect/reconnect and any locked-use feature; host macOS support does not prove those behaviors in a virtual guest. If Windows is later required, its visual operation needs an active, unlocked desktop and must be tested across remote disconnection too. [Computer Use](https://learn.chatgpt.com/docs/computer-use)

Browser control is separate: the browser extension can work with sites where the operator is already signed in. Install Chrome and its extension **inside the workstation VM**, sign into the intended profile, and connect it to the desktop app there. A browser-only financial terminal might only need this capability, but it does not provide native desktop control. The Linux desktop preview explicitly lacks native Computer Use. [Browser integration](https://learn.chatgpt.com/docs/chrome-extension) · [Linux limitation](https://learn.chatgpt.com/docs/linux/linux-app)

Install 1Password and its browser extension in the same guest session as Chrome. The operator completes account sign-in, MFA and vault unlock as needed; then Codex can use the permitted signed-in browser. Verify the chosen OS/CPU package and remote-session integration; do not assume the host Mac's Touch ID passes through to the guest. [1Password requirements](https://support.1password.com/system-requirements/) · [Browser integration](https://support.1password.com/connect-1password-browser-app/)

## Earlier Linux hosting estimates and the revised hosted target

**The prices below are Linux server estimates, not macOS workstation quotes.** They remain useful for the backend. For an off-Mac workstation that preserves the preferred macOS workflow, evaluate compatible hosted Apple hardware or a dedicated Mac, including remote access and the actual Computer Use workflow. A generic low-cost Linux VPS is not a substitute for that Mac workstation. Obtain a separate quote for the Apple-hardware option; no macOS hosting price is established here.

Official advertised Linux prices checked on **6 December 2026**. These are unmanaged VMs; setup, remote access, updates and application backups need configuration. The estimates exclude software subscriptions and the eventual financial terminal.

| Option | Resources | Advertised cost and conditions |
| --- | --- | --- |
| [OVHcloud VPS-2](https://www.ovhcloud.com/en-gb/vps/) | 4 vCores, 8 GB RAM, 75 GB NVMe | From **£7.55/month including VAT**; a small trial machine |
| [OVHcloud VPS-3](https://www.ovhcloud.com/en-gb/vps/) | 6 vCores, 12 GB RAM, 100 GB NVMe | From **£10.81/month including VAT**; a useful budget starting point |
| [OVHcloud VPS-4](https://www.ovhcloud.com/en-gb/vps/) | 8 vCores, 24 GB RAM, 200 GB NVMe | From **£20.81/month including VAT**; more room for backend services and Linux development containers |
| [Contabo Core 4](https://contabo.com/en/vps/cloud-vps-core-4/) | 4 vCPU, 8 GB RAM, 100 GB SSD | Displayed one-month configuration **€5.50/month + €2 setup**; confirm UK tax and region charges |
| [Contabo Core 8](https://contabo.com/en/vps/cloud-vps-core-8/) | 8 vCPU, 24 GB RAM, 300 GB SSD | Displayed one-month configuration **€14/month**; 150 GB NVMe option adds €1.50/month; backups extra; confirm UK tax/region charges |

OVH's advertised plans include IPv4 and a daily backup, but the “from” prices can depend on commitment and location. Confirm the final UK quote and renewal term; these are not confirmed cancel-any-month totals. Contabo's lower headline figures can require a 24-month commitment, which the one-month figures above avoid. A provider disk backup still needs application-consistent recovery checks.

Keep the initial macOS pilot on this Mac. Consider hosted Apple hardware or a dedicated Mac only after the guest automation and remote-access checks succeed and off-machine access justifies the separate cost. Evaluate Windows hosting only if the eventual financial terminal requires Windows. The earlier OVH Linux recommendation is withdrawn for the workstation; it can still host backend services. This table implies no macOS or Windows workstation price or compatibility guarantee. No hosting account, order or subscription was created.

## Where the VM lives matters

Keeping a VM on this Mac moves development files into a guest, but still depends on this Mac being powered, awake and connected. It does not make development independent of this hardware. A dedicated always-on Mac or compatible hosted Apple hardware is the preferred destination if this Mac should only be a client. Select its location, budget, available RAM/disk and vendor access requirements before provisioning it.

As a planning estimate rather than a measured minimum, start with roughly 4–8 vCPUs, 16 GiB RAM and 100–200 GiB SSD for a desktop, browsers, editor, builds and containers; adjust for the vendor terminal and data history. The existing 5 GiB/32 GiB server allocation is not a demonstrated workstation capacity. Keep backups on storage independent of the chosen host.

Lima can remain for the existing Mac-hosted Linux server. Adding RDP to Linux would allow a human to view its desktop, but would not supply the missing native Codex Computer Use support. A separate macOS workstation VM avoids altering that running application guest. The hypervisor console helps during installation; access from another computer still needs private remote desktop and an explicitly configured network path.

## Gaps and implementation work

| Need | Current state | Work to complete |
| --- | --- | --- |
| Graphical login and automation | Ubuntu server image, no configured desktop | Create the macOS guest in UTM; prove Codex can read and operate a native application inside it, not only open a shell |
| Remote desktop | Only web HTTPS is deliberately forwarded | Configure authenticated remote login, stable private address, client software and firewall/VPN path |
| Session continuity | SSH management exists | Prove guest remote login after reboot and separately test native GUI automation during lock/disconnect |
| Tools | Worker Codex CLI is separately installed | Install Chrome, chosen password manager, exact financial tools, editor and graphical Codex as the desktop user; complete interactive sign-ins |
| Development in VM | Mac checkout is primary; guest dev copy is optional | Move source ownership to a dedicated guest development checkout, install development dependencies and establish a private Git remote/backup |
| Guest-native release publishing | `update_vm.py` enters the guest through Lima on the Mac | Refactor/expose the existing guest update path as a reviewed on-VM command or add an explicit SSH transport; retain backup/locking/recovery checks |
| Data migration | Persistent Docker volumes in current guest | Restore a matched backup onto the chosen destination; compare records and artifact hashes before cutover |
| Isolation | App service and worker are separated | Keep desktop user, development data and unattended worker credentials distinct; never use production DB for tests |
| Capacity and continuity | Laptop-backed VM, small server disk | Size the desktop host, configure startup/sleep behavior, monitor storage, schedule durable backups |
| Acceptance evidence | Prior server rehearsals exist | Complete a real second-machine desktop test, development/test cycle, vendor workflow and restore/reboot checks |

Configure private remote access for the macOS guest and a private connection to the Linux server. Today's HTTPS-only Lima rules do not forward workstation desktop traffic, and its Mac loopback SSH address is not directly reachable from another computer. Keep database, Docker socket and remote-desktop listeners off the public internet. Do not confuse successful remote login with proof that native GUI automation survives disconnect.

## Migration sequence

1. **Pilot macOS in UTM before choosing hosting.** Native application control and signed-in browser use are mandatory. Create a macOS guest on this Apple Silicon Mac; install Codex inside it, grant the guest permissions, and prove both capabilities. The exact financial terminal can remain undecided for this general pilot. Check its macOS support when selected; consider Windows only if that terminal requires it.
2. **Create the desktop alongside the existing installation.** Configure the chosen OS, interactive user, encrypted storage where supported, resource allocation and boot/recovery access. Keep the current server available during preparation.
3. **Prove remote access first.** Connect from a real second machine over the intended private network, log in from the login screen, lock/unlock, disconnect/reconnect, reboot and reconnect. Confirm keyboard, clipboard and display scaling meet the workflow.
4. **Install and sign into tools inside that desktop.** Download native installers from vendors, install browser/password-manager integration, editor, Codex and financial software. Test one actual authorized data export. Manual account sign-in is expected. Signing into graphical Codex does not automatically sign in the dedicated background worker.
5. **Move development.** Create `~/src/research-workspace` inside the macOS guest as the primary development checkout. Transfer the source-only development archive once or clone a verified private repository; the reviewed local folder currently has no `.git` repository, and an archive does not contain Git history. Keep original private data outside the source tree. Install the documented Python 3.12, Node 24 and pnpm 11.25.0 toolchain and dependencies; run the release gate against disposable data.
6. **Create independent development services on Linux.** Connect to a separate Linux dev environment from the desktop VM; keep project `research-dev`, an unused loopback port such as 8791, its own `deploy.env` and its own volumes. The [guest development procedure](development.md#6-optional-edit-inside-a-separate-vm-development-checkout) already documents this isolation. Access the dev app through an explicit private tunnel or approved private endpoint in Chrome inside the desktop VM; Linux loopback is not the desktop VM's loopback. For production-like testing, use the matching authentication/TLS settings deliberately.
7. **Complete VM-native publishing.** Implement and verify a supported release command launched from the VM checkout. Keep `~/src/research-workspace` separate from the installed `~/research-workspace` release; the current updater replaces the latter directory. Do not simply run `update_vm.py` inside Linux and expect it to discover a local deployment without Lima. No native deployment entry point is implemented by this proposal.
8. **Migrate the application if its host is changing.** Stop writers for a matched final backup; preserve source/image, database, both evidence trees, TLS configuration and worker spool. Rehearse restoration into fresh volumes. An ARM64-to-x64 move needs a destination-native image build and worker binary installation; the old architecture's image is not assumed runnable. Recovery backs up worker spool, not its provider sign-in cache: reinstall and sign in the replacement `research-worker` account separately using the [worker procedure](local-vm.md#6-install-and-sign-in-to-the-valuation-worker-inside-linux). Compare IDs/counts and sample artifact bytes; check the five tabs and only then switch the private endpoint. Keep the former installation available for matched recovery.
9. **Accept the workstation.** Use the checklist below and establish independent backups for application data and development source. Do subsequent source editing in the macOS guest. During the local pilot, the physical Mac remains its host and a desktop client; after a later off-machine move, it can serve only as a client.

## Acceptance procedure

- A second physical machine can log into the VM desktop, including after a VM reboot without first opening an interactive session on the host.
- Codex inside the guest reads and operates a native application window and uses the operator's signed-in Chrome profile through the connected browser. The eventual financial terminal passes an actual visual inspection/export task. Launching apps or running a CLI alone does not pass this criterion. Verify 1Password integration and record MFA/hardware-key limits.
- Source editing and browser verification run in the desktop VM; builds/tests run there or in its explicitly connected Linux development VM. No source checkout or editor/build process on the macOS host is required after initial transfer.
- Development tests use disposable stores. Existing production records, credentials and original evidence remain intact.
- A reviewed VM-side release update has been tested with its matching backup/recovery path. The development checkout survives release replacement.
- Test GUI automation before and after lock and remote-client disconnection. Record any requirement to retain an unlocked, rendered session; do not claim unattended Computer Use until proven. Check background API worker jobs separately from desktop automation.
- Recovery works after reboot, and a backup on separate storage can restore the selected application and development state.
- For a separate host, the workstation remains usable from another client with the old Mac shut down. For a Mac-hosted trial, explicitly record that this independence criterion is not met.

The local implementation provides repeatable VM lifecycle commands, a guarded guest installer and disposable checks. The [verification record](macos-vm-verification.md) distinguishes the temporary VM trial from unperformed guest sign-in, remote pairing, Computer Use and second-machine acceptance. No cloud purchase or application-data migration is part of this local setup work.
