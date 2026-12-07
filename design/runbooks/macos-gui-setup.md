# Track 1Password, Chrome and Outlook setup inside the VM

This stage opens the three supported applications in the intended macOS guest and records your explicit setup confirmations. It is a **guided manual authentication stage**: requests and reports are transferred by you, and you complete each app's sign-in. It does not fetch secrets, fill login fields, infer login from a window opening, grant macOS permissions or activate a GitHub workflow.

Use this after [creating a Mac generation](../../deploy/macos/README.md#generated-state-what-to-keep-and-what-cleanup-removes), completing macOS Setup Assistant and preparing the [guest toolchain](macos-vm.md#6-guest-install-prerequisites-and-development-tools). [WS-12](../stories/workspace.md#ws-12--develop-and-research-inside-a-remote-desktop-vm-proposed) still requires separate native Codex, browser, remote-device and financial-tool acceptance. The [website pipeline](deployment-pipeline.md) does not depend on this personal desktop setup.

## Prerequisites and fixed scope

The host controller needs an existing **pipeline-owned generation**, with its retained `pipeline.json` and `vm.json`, successfully installed and currently started. Complete Setup Assistant and log into the guest's normal desktop account. A VM created directly with `host_vm.py` is not automatically enrolled in a pipeline generation; do not fabricate receipts or point a generation at another VM.

The guest must contain the current source tree, including `deploy/macos/gui_setup.py`, and Python 3.9 or newer; the prepared Python 3.12 environment is suitable. Run the guest command in Terminal inside its logged-in GUI session, without `sudo`. The program requires ARM64 macOS, `VirtualMac` hardware, the console user and the requested virtual network adapter identity.

| CLI app name | Expected installation | What you check yourself before confirming |
| --- | --- | --- |
| `onepassword` | `/Applications/1Password.app`; bundle ID `com.1password.1password` | The intended account is added and its vault is usable. Do not print, copy or reveal a secret as a test. |
| `chrome` | `/Applications/Google Chrome.app`; bundle ID `com.google.Chrome` | The intended Chrome profile is signed in. Individual website logins and the Codex browser connection require their own checks. |
| `outlook` | `/Applications/Microsoft Outlook.app`; bundle ID `com.microsoft.Outlook` | The intended account is added and its inbox loads. No test email needs to be sent. |

`guest_setup.sh --apps` installs **Chrome, 1Password and VS Code**. It does not install Outlook. Install Outlook separately inside the guest using [Microsoft's Outlook for Mac download](https://www.microsoft.com/en-us/microsoft-365/outlook/outlook-for-mac/). The GUI stage checks the fixed paths and bundle identities above; it does not download apps or accept arbitrary executable paths.

## 1. Host: issue a request for the exact VM

In **Terminal on the physical Mac**, from the current source tree, set these paths to the values used when you created the generation:

```sh
# Enter the source tree containing the workstation controller.
cd ~/Downloads/Cohilo
# Keep generation receipts outside the source checkout and temporary runner folders.
gui_state_root="$HOME/ResearchWorkspaceState"
# Select the existing generation; this command does not create it.
gui_generation=dev-01
# Select the same verified UTM bundle used to create this generation.
gui_utm_app="$PWD/data/deployment/macos-tools/UTM.app"
# Preview the stage without opening UTM, reading guest reports or writing receipts.
python3 deploy/macos/pipeline.py gui-setup --generation "$gui_generation" --state-root "$gui_state_root" --utm-app "$gui_utm_app"
# Verify the live owned VM and issue or resume its private GUI setup request.
python3 deploy/macos/pipeline.py gui-setup --generation "$gui_generation" --state-root "$gui_state_root" --utm-app "$gui_utm_app" --apply
```

The first apply normally returns **exit 2**, meaning attention is required. It creates `~/ResearchWorkspaceState/dev-01/gui-request.json`. The request binds a new random `request_id` to the generation, VM UUID and current first virtual adapter's MAC address. The lifecycle ownership checks still apply. The same request is reused on a normal resume; `--restart-gui` deliberately issues a new one.

These identifiers help reject the wrong guest and stale reports. They are correlation checks, not cryptographic proof that an application is authenticated. The host command does not remotely execute the guest stage.

## 2. Transfer the request into the guest

Use the guest SSH connection already tested in the [remote-access guide](macos-remote-access.md#4-optional-same-lan-ssh-route-and-codex-ssh-projects). From the physical Mac, a UTM Shared Network guest is directly reachable. Replace the example user/address; preserve normal SSH host-key verification.

In **host Terminal**:

```sh
# Replace this example with the actual guest account and its Shared Network IP.
gui_guest_login='developer@192.168.64.2'
# Copy only the nonsecret request, not vm.json, the ownership token or account files.
scp "$gui_state_root/$gui_generation/gui-request.json" "$gui_guest_login:~/Downloads/gui-request-dev-01.json"
```

The `dev-01` filenames here correspond to the example generation; use consistent filenames when choosing another generation. Source transfer is separate: if the guest has an older checkout, transfer the current allowlisted development archive before running this new helper. Do not use a shared host source folder for ongoing development.

## 3. Guest: inspect and open the supported apps

In **Terminal inside the logged-in VM desktop**:

```sh
# Use the guest-owned checkout, not the original physical Mac's folder.
cd ~/src/research-workspace
# Point to the exact request you copied from the host.
gui_request="$HOME/Downloads/gui-request-dev-01.json"
# Keep the report in its own private guest directory, outside source and Downloads.
gui_report="$HOME/ResearchWorkspaceGui/dev-01/gui-report.json"
# Preview checks without reading the request/report, inspecting apps or changing files.
python3 deploy/macos/gui_setup.py --request "$gui_request" --report "$gui_report"
# Check this guest/account/adapter, inspect fixed app bundles, open available apps and save progress.
python3 deploy/macos/gui_setup.py --request "$gui_request" --report "$gui_report" --inside-guest --apply
```

The helper creates a private mode-0700 report directory and mode-0600 JSON report, plus a neighboring lock file. If that directory already exists with unsuitable ownership/permissions or a redirected path, it refuses; select a new private directory rather than suppressing the check. Native app helpers receive only a small allowlist of ordinary process environment variables, not inherited vault/API tokens.

| Report state | Meaning and next action |
| --- | --- |
| `needs_installation` | The expected application bundle is absent. Install it in the guest and rerun without confirmation. |
| `needs_user_authentication` | The installed bundle passed identity/version checks and `open` succeeded. Complete the app's normal account setup and check it yourself. This state does not determine whether you were already signed in. |
| `launch_failed` | Bundle validation or launching failed. Inspect the installed app/guest desktop, correct the problem and rerun. A renamed unrelated app is not accepted. |
| `operator_confirmed` | You explicitly asserted that the app passed the documented check at its recorded version. It is not an automated session test. |

Complete authentication in the app itself: passwords, 1Password Secret Key, MFA, passkeys and account approvals stay in the vendor flow. Do not put them in CLI flags, request/report JSON or chat instructions. The stage opens apps using macOS `open`; it does not inspect their windows or control the sign-in UI.

## 4. Guest: record only the checks you completed

A confirmation is accepted only on a **subsequent invocation**, after a successful launch was recorded for the same request, guest user and unchanged app version. You cannot confirm an absent app or pass `--confirm-app` on the first run to skip the account checkpoint.

```sh
# After manually checking 1Password, record that single human assertion.
python3 deploy/macos/gui_setup.py --request "$gui_request" --report "$gui_report" --inside-guest --apply --confirm-app onepassword
# After independently checking Chrome and Outlook, record both assertions in one subsequent run.
python3 deploy/macos/gui_setup.py --request "$gui_request" --report "$gui_report" --inside-guest --apply --confirm-app chrome --confirm-app outlook
```

The second command is an example to run **only after both checks succeed**. Confirm just one app if the other remains pending. Confirmations for other unchanged apps are retained. Opening all three apps still produces exit 2 until all three have explicit confirmations.

If an app signs out or you want to repeat its check:

```sh
# Clear Chrome's prior confirmation and reopen it; then manually verify it again.
python3 deploy/macos/gui_setup.py --request "$gui_request" --report "$gui_report" --inside-guest --apply --recheck-app chrome
# Record a fresh assertion only after completing the requested check.
python3 deploy/macos/gui_setup.py --request "$gui_request" --report "$gui_report" --inside-guest --apply --confirm-app chrome
```

An app version change also requires a new unconfirmed run/check; a stale confirmation cannot be applied to the updated version. `--confirm-app` and `--recheck-app` cannot name the same app in one invocation.

## 5. Host: import the report

You can import a partial report to record outstanding work. In the **original host Terminal**:

```sh
# Copy the guest report back into this generation's private host directory.
scp "$gui_guest_login:~/ResearchWorkspaceGui/dev-01/gui-report.json" "$gui_state_root/$gui_generation/gui-report.from-guest.json"
# Recheck the owned started VM and validate/import the exact current request's report.
python3 deploy/macos/pipeline.py gui-setup --generation "$gui_generation" --state-root "$gui_state_root" --utm-app "$gui_utm_app" --gui-report "$gui_state_root/$gui_generation/gui-report.from-guest.json" --apply
```

The normalized imported result is retained as `dev-01/gui-result.json`; the generation's `pipeline.json` summarizes app states with evidence labelled `operator_report_only`. Unknown or missing fields, a different generation/UUID/MAC, or a superseded request ID are rejected. A normal host rerun without `--gui-report` uses its **last imported report**; it does not inspect current guest sessions.

Every successful guest run increases the report's `revision`. The host rejects a lower revision, or different contents at the same revision, so an older confirmation cannot overwrite a newer imported recheck. Importing an identical report again is allowed. Keep one guest report history for each request; if it is lost, use `--restart-gui` and start a new report rather than inventing a revision. These ordering checks do not prove account authentication or detect a newer guest report that has not yet been transferred.

| Exit code / stage | Interpretation |
| --- | --- |
| `0` from preview | The plan printed; nothing was applied or verified. |
| `2` / `gui_setup_needs_attention` | A request was issued or one or more apps still need installation, launch repair or your confirmation. This is a manual checkpoint, not deployment success. |
| `0` / `gui_setup_operator_confirmed` after apply | All three operator assertions are recorded. Native Codex pairing, actual browser access and later session validity are not established by this result. |
| `1` | Runtime/validation error; inspect the explanation and retained state. Do not manufacture a passing JSON report. Invalid CLI syntax can also return argparse's exit 2, so read the printed stage/message. |

## Restarting a GUI setup request

To invalidate all earlier confirmations, run this on the **host**, using the same generation and UTM app:

```sh
# Issue a fresh request ID; old guest reports cannot advance this new request.
python3 deploy/macos/pipeline.py gui-setup --generation "$gui_generation" --state-root "$gui_state_root" --utm-app "$gui_utm_app" --restart-gui --apply
```

Copy the new request into the guest and use a **new guest report filename/directory**, or archive the former report first. An old report at the same path is correctly rejected as belonging to the earlier request. Run the launch/check/confirm/import sequence again. Restart and report import are separate host commands; do not combine `--restart-gui` with `--gui-report`. A changed virtual adapter identity also needs a fresh request after you verify the intended VM.

After replacing the guest's request with the newly transferred copy, an example in **guest Terminal** is:

```sh
# Keep the original report; give this new request a separate report location.
gui_report="$HOME/ResearchWorkspaceGui/dev-01/recheck-01/gui-report.json"
# Launch/check the apps for the new request before any new confirmation.
python3 deploy/macos/gui_setup.py --request "$gui_request" --report "$gui_report" --inside-guest --apply
```

When copying the report back, update the `scp` source to this new guest path. Reuse the original path only after deliberately moving or removing that specific prior report; the helper does not erase it automatically.

## What is saved, and what remains

The allowlisted report contains only its schema kind, request/generation/VM identifiers, expected MAC, guest's local account name, increasing revision and each app's state, bundle version and confirmation timestamp. It has no free-form notes, account email/password fields, browser cookies, tokens, screenshots or inbox contents. Keep requests and reports private and out of ordinary source/workflow artifacts even though they contain no credential values.

This implementation is the tracking and launch scaffold. Automated request/report transport, remote guest execution and app-specific authentication/session checks remain later work. Any future secret integration must keep the distinction between a machine credential and a person's account session described in [workstation secrets](workstation-secrets.md). No new account flow, live UI login or GitHub activation is part of implementing this scaffold; the earlier [VM verification record](macos-vm-verification.md) remains historical evidence, not proof of these app checks.

## Current verification

The focused suite passes **130 tests**: 27 new guest-stage cases, 15 new host/pipeline cases and 88 prior deployment checks. The new cases use isolated files and mocked guest identity, installed applications, launches and UTM responses; they exercise pending/confirmation transitions, version changes, request binding, stale-revision rejection and report validation without authenticating any real account. Both real CLI preview commands were also run on the physical host and created no files. [Guest-stage tests](../../app/backend/tests/test_macos_gui_setup.py) · [Host/pipeline tests](../../app/backend/tests/test_macos_pipeline.py)

No new VM, application login, secret retrieval or GitHub workflow was started for this GUI-stage change. Actual guest launches, manual sign-ins, report transport and the intended remote workflow still need their separate operator acceptance; passing mocked tests is not evidence of a signed-in workstation.
