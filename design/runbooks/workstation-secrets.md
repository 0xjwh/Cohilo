# Recreating the workstation: secrets and graphical setup

Use GitHub Actions to run the repeatable machine setup, and use 1Password to supply narrowly scoped machine credentials when a step needs them. Treat personal application sign-in as a separate stage of the rebuild. A saved password can fill a login field; it does not establish a trusted new device, satisfy every MFA/passkey challenge, grant macOS permissions or pair a remote client.

This guide records the supported integration choices checked on **6 December 2026**. No vault, service account, credentials, browser profile or device-management enrollment was created by this documentation. The [local VM guide](macos-vm.md), [guided app setup stage](macos-gui-setup.md) and [native Codex remote-access guide](macos-remote-access.md) cover the machine and its manual acceptance checks.

## What can be repeated automatically?

| Part of a rebuild | Suitable mechanism | Remaining boundary |
| --- | --- | --- |
| VM disk, CPU, RAM, network and power | The guarded UTM lifecycle helper | Initial macOS account setup on the current host requires the documented GUI step |
| Developer tools and desktop applications | Package installers, Homebrew and the guest setup script | Installation does not sign a person into the apps |
| GUI setup progress for 1Password, Chrome and Outlook | Host `pipeline.py gui-setup` request, guest `gui_setup.py`, manual report import | Opens validated installed apps and records human assertions; no secret retrieval or automatic login |
| Project source and dependencies | Git/source archive, Python constraints and frozen pnpm lockfile | Preserve development work before deleting a guest |
| Nonsecret application settings | Supported preference files, Chrome initial preferences, managed policies where appropriate | Choose supported settings for the exact application/version |
| API tokens and infrastructure credentials | 1Password service account or eligible OIDC integration | Give each consuming step only the credentials it needs |
| Your 1Password desktop account | Supported app/browser setup flow | Account authentication, new-device approval and vault unlock remain interactive |
| Your Chrome account and financial websites | Their supported sign-in flows | Browser account sign-in and individual website sessions are separate |
| Codex desktop account and remote devices | Official desktop sign-in and pairing flow | Guest permissions, account/MFA and device pairing need acceptance in the recreated guest |
| Sensitive macOS permissions | User consent; supported MDM policy for permitted settings | A shell script is not a general permission-grant mechanism |

These stages make repeated teardown practical while making the result explicit: the automated stage produces a prepared machine; the account stage makes it your authenticated workstation. The [verification record](macos-vm-verification.md) currently proves a graphical macOS boot and input, not a fully signed-in workstation.

## Use a separate automation vault

Create a dedicated vault such as `ResearchAutomation` containing deployment credentials only. Give the pipeline a service account with read access to the needed items and no item-writing or vault-creation rights. Keep personal browser, email, financial-site and 1Password account credentials in their existing human vaults. Built-in Personal, Private, Employee and default Shared vaults cannot be granted to service accounts. The relevant account must offer service-account creation and the operator must have permission to use it. [1Password service-account setup and limits](https://www.1password.dev/service-accounts/get-started)

Examples of appropriate machine items are a dedicated guest SSH key, an application API token for a specific environment, or a later cloud deployment identity. The normal VM creation/install stage needs none of your financial-site passwords. A service account authenticates the CLI or API to selected secrets; it does not log the 1Password desktop app into your personal account. [Service-account purpose](https://www.1password.dev/service-accounts)

Keep three different things distinct:

| Value | Where it belongs | What it permits |
| --- | --- | --- |
| Secret reference, for example `op://ResearchAutomation/Guest SSH/private key` | Reviewed configuration; it contains a locator, not the private key | Identifies which field an authorized process should request |
| `OP_SERVICE_ACCOUNT_TOKEN` | A GitHub deployment Environment secret, scoped to the provisioning job | Lets that job authenticate to the selected automation vault |
| Resolved secret value | Only the consuming process, or a private temporary file when a tool requires a filename | Authenticates the actual SSH/API operation |

The service-account token is the bootstrap credential: a freshly recreated VM does not need an already-unlocked 1Password desktop app to fetch automation secrets. GitHub supplies the token to the selected job. Set it through GitHub's secret-entry UI; do not paste it into YAML, command arguments or a checked-in `.env` file. The current official integration supports service accounts and step-scoped secret loading. [1Password GitHub Actions integration](https://www.1password.dev/ci-cd/github-actions)

Do not pass the vault token to arbitrary dependency installers or the project's tests. Resolve deployment secrets immediately before the specific provisioning operation. Avoid shell tracing around that operation, do not print resolved values, and do not upload secret-bearing files or the VM disk as ordinary workflow artifacts. Secret masking helps with accidental output; it does not constrain what an authorized process can read.

## CLI use inside an already prepared guest

Install 1Password CLI if a guest-side command actually needs it. It is a separate component from the desktop password manager; the existing `--apps` option installs the desktop app. Service-account authentication requires CLI 2.18.0 or newer. For interactive development, the CLI can use the signed-in desktop app and its authentication prompts instead. [CLI installation and app integration](https://www.1password.dev/cli/get-started)

```sh
# Run in the guest, after its Homebrew setup; install the command-line client.
brew install 1password-cli
# Record the installed version before depending on a particular integration.
op --version
```

For an application that accepts an API token through an environment variable, `op run` can resolve a reference and give the value to that process. The following is an explanatory example, **not** a project command or an instruction to sign into Chrome. Configure a scoped service account through the execution environment, or complete the interactive CLI authentication first.

```sh
# Store a reference in the current shell; this string is not the token value.
export RESEARCH_DATA_TOKEN='op://ResearchAutomation/Data provider/token'
# Replace this illustrative program with the actual provider client that consumes the variable.
op run -- /absolute/path/to/your-data-client
# Remove the reference from this shell when the operation is complete.
unset RESEARCH_DATA_TOKEN
```

`op run` gives the child process resolved environment variables and masks secret output by default. It avoids writing plaintext `.env` files, but a process receiving a secret can still use or disclose it. Other processes running as the same user may also access process environments; use this deliberately for the intended tool, not as an isolation boundary. [Runtime injection](https://www.1password.dev/cli/secrets-environment-variables) · [`op run` reference](https://www.1password.dev/cli/reference/commands/run)

For SSH, a private key may need a temporary mode-0600 file. Use a unique temporary directory, remove that exact directory in cleanup, and keep host-key verification enabled. Store the public key in the guest; the host/runner keeps the private key. The vault's bootstrap token should not be copied into the guest merely to perform SSH.

## OIDC is an option if the account supports it

1Password Credential Broker can accept a GitHub Actions workload identity rather than a service-account token. As checked on this date, it is a **public preview** offered to Enterprise Password Manager customers; the announcement describes EPM Business availability. Confirm entitlement in your account before selecting it. A personal 1Password subscription should not be assumed to include it. [Current product availability](https://1password.com/product/credential-broker) · [Public-preview announcement](https://1password.com/blog/1password-credential-broker-public-preview)

The current official `load-secrets-action` README uses version 5. Its workload-identity mode requires `id-token: write` for the job and all three values below. It cannot be mixed with service-account or Connect authentication in the same action call. Configure trust for the intended repository, workflow and deployment context. Pin the reviewed action revision when enabling the production workflow. [Current action contract](https://github.com/1Password/load-secrets-action)

| Workload-identity setting | Kind |
| --- | --- |
| `OP_WORKLOAD_ID` | GitHub variable identifying the configured workload |
| `OP_ENVIRONMENT_ID` | GitHub variable selecting the 1Password Environment |
| `OP_INTEGRATION_KEY` | GitHub secret required by the current action integration |

This mode loads **all secrets in that selected 1Password Environment**. Make that Environment contain only this job's required credentials. Although it removes the service-account token, the current action still requires an integration key; do not describe the configuration as having no bootstrap secret. The service-account approach remains the simpler starting point when preview entitlement or trust configuration is unavailable. [Action workload-identity configuration](https://raw.githubusercontent.com/1Password/load-secrets-action/main/README.md)

## Graphical setup without recording every mouse click

The implemented [GUI stage](macos-gui-setup.md) now provides this boundary explicitly. It checks the intended virtual Mac and fixed app bundles, opens 1Password, Chrome and Outlook, and records `needs_installation`, `needs_user_authentication`, `launch_failed` or `operator_confirmed`. You transfer the request/report and complete the supported sign-in flows yourself. `guest_setup.sh --apps` installs Chrome and 1Password but not Outlook; the runbook links Microsoft's separate installer.

The stage neither calls 1Password CLI nor receives vault tokens or passwords. Its private report has only generation/request/VM identifiers, the guest's local username, app versions, states and confirmation times. A confirmation is your assertion after a previous successful launch of the same version; it is not proof that the session remains signed in. A fresh request invalidates prior reports. Remote transport and app-specific session checks are later work, separate from the automation-vault examples in this document.

Prefer the application's configuration mechanism over mouse automation. Chrome supports an initial-preferences JSON file for settings applied when a new profile first opens, and managed policies for settings that administrators enforce. On macOS the documented user location is `~/Library/Application Support/Google/Chrome/Google Chrome Initial Preferences`. This can establish homepages and initial choices; it is not an authentication token. [Chrome initial preferences](https://support.google.com/chrome/a/answer/187948?hl=en)

Chrome's `BrowserSignin` policy controls whether sign-in is allowed or required; the required-sign-in flow still asks the user to authenticate. Signing into Chrome also does not establish an authenticated session at each financial website. Choose each site's supported API or account flow separately. [Google's managed browser sign-in procedure](https://support.google.com/chrome/a/answer/7572556?hl=en)

For the 1Password desktop app, use its supported account-addition flow. An existing authenticated browser on the same guest can help connect the app, but a new blank guest does not have that session. New-device authentication may require the account password, Secret Key and configured second factor. A pipeline's service account is a different identity. [Add a 1Password account](https://support.1password.com/add-account/) · [New-device two-factor authentication](https://support.1password.com/two-factor-authentication/)

AppleScript, Accessibility automation, UTM's virtual-display input and browser test tools can automate selected visible interactions after their prerequisites are available. They can be useful for first-run navigation and harmless verification. They do not provide a stable universal API for personal sign-in screens. UI changes, consent prompts, account risk checks and MFA make password-typing recordings unreliable as the sole rebuild mechanism. Treat that assessment as the design decision for this project, not a claim that every UI action is technically impossible to script.

For this macOS 26 pilot, keep Screen Recording and other required consent as explicit user steps. Apple's PPPC definition permits managed controls for some services, but its ScreenCapture entry says a profile cannot grant capture access. `AllowStandardUserToSetSystemService` lets a standard user make the choice; it does not silently make it for them. Do not edit the TCC database or disable platform protections to make an image appear unattended. Newer macOS device-management capabilities require a separate compatibility review before use. [Apple PPPC schema](https://github.com/apple/device-management/blob/release/mdm/profiles/com.apple.TCC.configuration-profile-policy.yaml)

## What survives teardown?

Keep source, declarative configuration, installer identities and secret references outside the disposable VM. Keep the secrets in their vault and application data in an explicit backup/storage plan. Recreate package state from the scripts, reconnect machine credentials at runtime, then complete the personal sign-ins and permissions required by that new guest.

A clean base image can reduce repeated operating-system and tool installation. If used later, create it before personal sign-in and keep its provenance, patch level and account/SSH bootstrap procedure explicit. A base image containing an authenticated browser, keychain or password-manager account is a sensitive backup of a person's device state. Restoring it is a different operational choice from rebuilding a clean machine; it may still need reauthentication and should not become a shared CI artifact.

For the present local pilot, use **repeatable infrastructure/software setup plus the guided account-setup stage**. First prove the complete sequence twice with disposable application data. Record which manual prompts remain; neither package installation nor an operator-report import proves native Codex remote access or a continuously authenticated workstation.
