# Connect to the macOS development VM

This guide implements the access part of [WS-12](../stories/workspace.md#ws-12--develop-and-research-inside-a-remote-desktop-vm-proposed). The intended daily workflow is **native Codex remote connections to Codex running inside the macOS VM**. Screen Sharing is a separate way for you to install software and use the guest desktop yourself. These are instructions and acceptance checks, not a claim that pairing, account sign-in or Computer Use has been verified in this guest.

Start with the [VM creation and guest setup guide](macos-vm.md). Use the [macOS workstation design](remote-workstation.md) for the overall arrangement and the [deployment file map](../../deploy/README.md) for the existing application infrastructure. The [verification record](macos-vm-verification.md) distinguishes actual results from remaining manual checks. Official interface labels were checked on 6 December 2026; installed releases can use different labels.

## Which connection does what?

| Connection | Purpose in this project | Where the work happens |
| --- | --- | --- |
| Native Codex remote connection — primary | Continue coding and ask Codex to use the guest's approved browser and desktop applications | Codex and the development checkout are in the macOS guest |
| UTM console / macOS Screen Sharing | Personally install Chrome, 1Password, Codex and an editor; complete sign-ins and permission prompts | The macOS guest desktop |
| Codex SSH project — optional | Code against the guest filesystem through SSH | Commands and files are in the SSH guest; this alone does not establish its graphical browser connection |
| Cohilo browser URL | Use Dashboard, Hub, Valuation, Portfolio and Trading | Application server and database, independently of the Codex connection |

After the one-time source transfer, edit `~/src/research-workspace` **inside the guest**. Do not continue editing the original host folder and expect the VM to update automatically. Native remote access and human desktop access should select this same guest account and checkout.

## 1. Set up the guest's tools

Use UTM's local console for the initial macOS setup. Give the guest a recognizable computer name, for example `research-mac-vm`, and create its development user. Install the desktop tools inside that user's macOS session. The guest has its own application installations, browser profile, settings and permissions; the physical Mac's existing setup is not automatically reproduced.

| Component | Source of truth / setup |
| --- | --- |
| Python | Python 3.12 and a new guest `.venv`, following the [root README](../../README.md#desktop-setup) |
| Frontend | Node.js 24, pnpm 11.25.0; exact dependencies in [package.json](../../app/frontend/package.json) and `pnpm-lock.yaml` |
| Backend | Install through [requirements-dev.txt](../../app/backend/requirements-dev.txt) constrained by [requirements.lock](../../app/backend/requirements.lock) |
| Database | The existing native macOS launcher manages a private PostgreSQL instance; Linux Compose remains the production-like service option |
| Desktop tools | Install Chrome, 1Password, Codex and your editor inside the guest; complete their account setup yourself |
| Financial application | Select later, then verify its macOS/Apple Silicon and VM support before moving that workflow |

Build dependencies and the virtual environment inside the guest; do not copy the host's `.venv` or `node_modules`. Transfer source without account tokens, browser profiles, private financial evidence or production database files. For a rehearsal, use the source-only development bundle and empty disposable data. The native launcher imports recognized local legacy stores on first managed start, so pointing it at the original host's data is not a harmless smoke test. [Native launcher](../../app/backend/__main__.py) · [Development procedure](development.md)

## 2. Enable the same native Codex remote experience

Inside the guest, open the Codex-capable desktop app and sign into the account/workspace used on the client. In **Settings → Connections → Control this Mac or PC**, choose **Set up/Add**. Pair the client: use the displayed QR flow on mobile, or **Control other devices** on a supported desktop. Select the VM as host. Client availability can depend on rollout. The connected host supplies its tools and browser through OpenAI's relay; keep its app running and host awake. [Official remote connection setup](https://learn.chatgpt.com/docs/remote-connections)

Inside the guest app, enable **Computer use → Any App** where available, and manually grant the requested macOS Screen Recording/Accessibility permissions. Configure the guest's Chrome integration and sign into the intended browser profile. Shell work uses command tools: Computer Use cannot automate shell terminal apps, ChatGPT itself, or approve macOS security prompts. A financial vendor's graphical “terminal” is a different application; test the chosen product. Locked use is an optional macOS feature requiring its own setup and test. [Official Computer Use setup and limits](https://learn.chatgpt.com/docs/computer-use) · [Chrome integration](https://learn.chatgpt.com/docs/chrome-extension)

### Prove that the VM is the selected host

Run this check from a **new chat on the connected VM**, accessed from your other device. Use a development directory you created inside the guest.

```sh
# Print the selected computer's name; it should identify the VM, not the physical Mac.
scutil --get ComputerName
# Print the account executing commands; it should be your guest development account.
whoami
# Enter the guest-owned project before asking Codex to modify it.
cd ~/src/research-workspace
# Show the absolute path used for this chat's project.
pwd
```

Then ask Codex to make a small disposable text file in that checkout and read it back. Confirm it appears in the guest's Finder. This establishes the command/file route, not the visual route.

For the visual route, manually open Calculator inside the guest and ask the remotely connected Codex to calculate `12 × 7` there. Confirm the result `84` is visible in the guest window and the physical Mac's Calculator is unaffected. Next open a harmless page in the guest Chrome profile and have Codex inspect it using the configured browser tool. A generic web-search result is not evidence that it reached your guest browser. Finally test an authorized, read-only page in a signed-in service, without asking Codex to reveal passwords or recovery keys.

Disconnect the client and reconnect. Repeat the harmless checks after a guest lock and after a guest reboot. Record whether manual guest login/unlock is needed. Keep both the physical Mac and VM running during this local pilot; the guest cannot outlive its host's sleep or shutdown.

**Manual checkpoint:** account sign-in, MFA, 1Password unlock and macOS permission grants remain yours to complete. Installation scripts should not copy the host's credentials or silently enable security permissions. Only call the native remote workflow accepted once both file and visual checks succeed from another device.

## 3. Reach the desktop yourself when needed

The UTM console already provides a GUI on this Mac. UTM's Shared Network gives host↔guest connectivity; another computer on the same LAN cannot generally connect directly to that guest IP. For this local pilot, the optional SSH jump in step 4 provides a concrete route through the physical Mac. Native Codex relay pairing above needs neither this jump nor a direct guest route. [UTM Apple virtualization networking](https://docs.getutm.app/settings-apple/devices/network/)

In the guest, open **System Settings → General → Sharing → Screen Sharing**, enable it and restrict access to the intended guest user. Remote Management and Screen Sharing cannot be enabled together. From the physical Mac itself, open **Screen Sharing**, enter the reachable guest IP and authenticate as that guest user. For another Mac behind the Shared Network boundary, first configure step 4 and then use the Screen Sharing tunnel below. [Apple Screen Sharing configuration](https://support.apple.com/guide/mac-help/turn-mac-screen-sharing-on-or-off-mh11848/mac)

Test login, display size, keyboard, disconnect/reconnect and reboot. If your client is not a Mac, choose and test a compatible desktop client before treating this path as complete. Keep router port forwarding out of this local pilot; selecting a private routing method is a manual infrastructure step, not something the source archive configures.

## 4. Optional same-LAN SSH route and Codex SSH projects

In the guest's **System Settings → General → Sharing → Remote Login**, enable access for the intended guest user. Record the displayed SSH identity and guest private address. This enables shell/file access, not graphical desktop control. [Apple Remote Login](https://support.apple.com/guide/mac-help/allow-a-remote-computer-to-access-your-mac-mchlp1066/mac)

For a second computer on the **same trusted LAN**, use this path: client → physical Mac's LAN address → guest's UTM Shared Network address. Keep both Macs/VM awake and the VM running. This route does not provide access from elsewhere on the internet.

This optional route also enables **Remote Login on the physical Mac**, a separate host setting the scripts do not change. In the physical Mac's **System Settings → General → Sharing → Remote Login**, allow only the intended host account. Record its LAN IP from Network settings. The host needs to allow SSH forwarding under its existing SSH policy. The guest's Remote Login from above remains necessary; authenticate both hops. When finished, turn host Remote Login back off if you enabled it solely for this rehearsal. [Apple Remote Login](https://support.apple.com/guide/mac-help/allow-a-remote-computer-to-access-your-mac-mchlp1066/mac)

Create dedicated SSH keys on the client if needed. Put the host key's **public** half in the intended physical Mac user's `~/.ssh/authorized_keys`, and the guest key's public half in the guest user's file. Keep both private keys on the client; no agent forwarding is needed. Verify each machine's SSH fingerprint from its own console before accepting its first connection. Add the following to the **client's** `~/.ssh/config`, replacing every angle-bracket value. `ProxyJump` makes the second connection through the first. [OpenSSH configuration](https://man.openbsd.org/ssh_config#ProxyJump)

```sshconfig
# The physical Mac is reachable from the other computer on the same private LAN.
Host research-mac-host
  # This is the physical Mac's LAN address, not its UTM guest address.
  HostName <physical-mac-lan-ip>
  # Authenticate to the host using the account allowed in its Remote Login settings.
  User <physical-mac-user>
  # The private key stays on the client; its public half is authorized on the host.
  IdentityFile ~/.ssh/id_ed25519_research_host
  # Offer this intended key without forwarding the client's authentication agent.
  IdentitiesOnly yes
  ForwardAgent no

# A recognizable guest alias used by ssh and the desktop app's SSH discovery.
Host research-mac-vm
  # The jump host can reach this UTM Shared Network address even when the client cannot.
  HostName <guest-utm-shared-network-ip>
  # This is the account created inside the VM.
  User <guest-user>
  # This private key stays on the client; only its public half goes to the VM.
  IdentityFile ~/.ssh/id_ed25519_research_vm
  # Offer the named key instead of unrelated keys loaded in an agent.
  IdentitiesOnly yes
  # Do not forward the client's SSH authentication agent into the guest.
  ForwardAgent no
  # Ask the authenticated physical Mac to carry the guest SSH connection.
  ProxyJump research-mac-host
```

If you are using Terminal on the physical Mac itself, omit the `ProxyJump` line and the host block: that Mac already has a direct guest route. With a separately verified direct guest VPN/bridged route, likewise use its reachable address and omit the jump. Do not change UTM networking merely to run native Codex remote connections.

On the **other computer**, test both hops before trying an app or desktop tunnel:

```sh
# Confirm that the first SSH connection reports the intended physical Mac.
ssh research-mac-host 'scutil --get ComputerName'
# Confirm that the connection through the host reports the intended VM instead.
ssh research-mac-vm 'scutil --get ComputerName'
```

If the first test fails, inspect the LAN address, host Remote Login/access and client authentication. If only the second fails, inspect the guest IP/Remote Login and guest key. Recheck addresses after a reboot or DHCP change. Do not replace either address with an unverified public endpoint.

For **Screen Sharing from another Mac**, after enabling it inside the guest, keep this SSH command running in client Terminal:

```sh
# Forward client loopback port 5901 through the two-hop SSH connection to guest TCP 5900.
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:5901:127.0.0.1:5900 research-mac-vm
```

In a second client Terminal, run `open vnc://127.0.0.1:5901`, or enter that address in Finder's **Go → Connect to Server**. Authenticate as the guest user in Screen Sharing. This is a proposed standard Screen Sharing tunnel to validate; it forwards TCP 5900 only, and does not claim High Performance mode. Close the window and press Ctrl+C in the tunnel Terminal when finished. [Apple VNC port reference](https://support.apple.com/en-za/guide/remote-desktop/apd5fcc5d03/mac)

For an optional SSH project, test `ssh research-mac-vm`; install/authenticate the Codex CLI in the guest and ensure `codex` is on its login-shell PATH. Add the host under **Settings → Connections**, then select the guest folder. Handoff additionally needs matching saved Git projects; a source archive has no Git history. [Official SSH project instructions](https://learn.chatgpt.com/docs/remote-connections#connect-to-an-ssh-host)

The reviewed source folder currently has no `.git` repository. Start a guest project normally for this pilot. Establish a private Git repository and backup deliberately before depending on branch history or cross-host chat handoff. This does not block native remote chats created directly on the VM.

## 5. Let another machine use the app

The native launcher binds `127.0.0.1`; another machine cannot use `http://<guest-ip>:8790` directly. For an initial private development check, use an SSH tunnel. With step 4's config, the command below automatically takes the physical-Mac jump route to the guest. This is independent of native Codex pairing. [Listener implementation](../../app/backend/__main__.py)

In a fresh **guest** Terminal, from the disposable prepared checkout, with no production `DATABASE_URL` or `WORKSPACE_*` settings loaded:

```sh
# Select the exact browser origin used on both ends of the SSH tunnel.
export WORKSPACE_ORIGIN=http://127.0.0.1:8790
# This disposable, loopback-only development app relies on SSH for remote access.
export WORKSPACE_LOCAL_DEVELOPMENT=1
# Keep scheduled data-refresh jobs off during the connectivity rehearsal.
export WORKSPACE_SCHEDULER=0
# Start the guest's native app on port 8790 using its own environment and data.
.venv/bin/python -m research_workspace --port 8790
```

In a Terminal on the **other machine**:

```sh
# Open only a local forwarding listener; transport its traffic through authenticated SSH.
# -N runs no remote command; ExitOnForwardFailure refuses a failed local bind.
# The right-hand 127.0.0.1:8790 means the VM's loopback app listener.
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8790:127.0.0.1:8790 research-mac-vm
```

Open `http://127.0.0.1:8790/dashboard/` in that other machine's browser. Keep the tunnel and guest app running; Ctrl+C stops each foreground command. Use the exact host spelling and port configured as `WORKSPACE_ORIGIN`. If port 8790 is occupied on the client, choose another unused port for **both** the guest launch and tunnel, and update `WORKSPACE_ORIGIN` to match. Changing only the client port can break origin validation. Close this dedicated guest Terminal after the check so these development settings do not carry into a later hosted setup.

This proves that another machine can use the development application. Persistent hosting for several users should use the existing Linux Compose/HTTPS procedure, browser authentication and a chosen private DNS/origin. Do not publish the native development listener or set `WORKSPACE_LOCAL_DEVELOPMENT=1` as a shortcut around hosted authentication. Native desktop Codex sign-in does not configure the separate Linux background worker. [Hosted application deployment](../deployment.md) · [Linux server/worker setup](local-vm.md)

## Record acceptance and remove the rehearsal

Record the guest macOS/app versions, date, client device, connection method and outcome of each check below; leave unperformed checks marked **not tested**.

- Native Codex connects from the other device and reports the guest computer/account/project path.
- Code editing, dependency installation and the project's appropriate disposable-data checks run in the guest or its explicitly selected development service.
- Native application interaction and the intended guest browser profile both work over native Codex remote access.
- Human desktop access works through the chosen client if needed; reconnect/reboot/lock behavior is recorded separately.
- Another machine can load the application through the tested tunnel or authenticated HTTPS endpoint.
- No source edits, test data or application credentials had to be written into the original host development environment.

For the temporary rehearsal, disconnect and remove the VM's remote pairing, sign out of any test accounts you configured, stop the guest, then delete **only the named rehearsal VM and its disposable data** using the [guarded lifecycle commands](macos-vm.md#9-host-stop-and-remove-the-disposable-rehearsal). Keep the setup scripts, documentation and downloaded installers as requested. Do not delete the existing Lima server, original source/data, or the physical Mac's Codex account configuration. Create the final VM by following the same instructions yourself; pair that new guest as its own host.
