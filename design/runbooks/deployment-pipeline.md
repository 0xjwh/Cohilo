# One-command website deployment: tool choices and prepared pipeline

The target is **one command that creates or updates the website without interactive setup on the target machine**. The macOS research desktop is a separate development tool. Website startup must not depend on signing into Chrome, unlocking a personal password-manager app, operating a desktop window or pairing Codex.

This is prepared locally only. No repository, runner, vault, cloud resource or deployment has been activated by this change. The current local implementation starts the website on an **existing Docker host**. Provisioning a new cloud machine, DNS, public HTTPS and the production release/recovery path remain to be assembled when the destination is chosen.

## Selected tools

| Responsibility | Choice | Why it fits / current status |
| --- | --- | --- |
| Source, reviews and pipeline orchestration | **GitHub + GitHub Actions** | Existing CI is retained and made reusable by the development deployment workflow. No separate CI service is needed. |
| Website runtime | **Linux + Docker Compose** | Reuses the current application/PostgreSQL definition. Appropriate for the initial single-server deployment; no Kubernetes layer is needed. |
| Create cloud compute, network, DNS and persistent volumes | **OpenTofu**, when the cloud destination is selected | Declarative infrastructure with plan/apply and recorded resource state. Provider configuration is deliberately deferred. |
| Configure the Linux host and native worker | **Ansible**, in the cloud phase | Repeatable packages, Docker, service users, directories, systemd and deployment configuration over SSH. Avoid manual host commands. |
| Machine secrets | **1Password dedicated automation vault + scoped service account** | Supplies deployment credentials without a signed-in 1Password desktop app. Eligible OIDC integration can replace this later. |
| HTTPS | **Caddy**, reusing the existing proxy design | Automates certificate issuance/renewal once DNS and validation requirements are met. Public-domain configuration differs from today's private CA. |
| Database and evidence | **PostgreSQL plus durable file/object storage and independent backups** | State must outlive replacement of an application container or VM. Garage remains a separate proposed storage change. |
| Image publication | **GitHub Container Registry**, for the later production path | Build/test once, publish an immutable image digest, deploy that exact digest. The prepared development workflow currently builds on its target. |
| Mac research workstation | **UTM plus the existing scripts** | Optional workstation lifecycle. It is not the website deployment substrate or a website startup prerequisite. |

These choices follow the tools' documented responsibilities: [OpenTofu infrastructure lifecycle](https://opentofu.org/docs/intro/), [Ansible desired-state configuration](https://docs.ansible.com/projects/ansible/latest/getting_started/index.html), [Compose on a single production server](https://docs.docker.com/compose/how-tos/production/) and [Caddy automatic HTTPS requirements](https://caddyserver.com/docs/automatic-https). Terraform would serve the same infrastructure role; choose one implementation rather than maintaining both. Packer/image baking is optional later if measured rebuild time warrants it.

For the eventual cloud account, prefer GitHub OIDC and short-lived provider credentials where supported. Establish that provider trust once; use 1Password for application/runtime secrets that still need storage. The prepared workflow currently uses a 1Password service-account token and makes no claim that the future cloud identity has been configured. [GitHub OIDC](https://docs.github.com/en/actions/concepts/security/openid-connect)

## What “no manual setup” means

After the control plane is enrolled once, a deployment must run without a human logging into the target, answering `sudo`, editing configuration, accepting an SSH fingerprint or typing application passwords. A failed precondition should fail the pipeline with an actionable message; it should not hang at a hidden prompt.

The one-time enrollment establishes the GitHub repository, deployment identity, secret-store access, cloud subscription/billing and ownership of the chosen domain. Those accounts and trust relationships cannot be created from no authority at all. Their credentials remain outside replaceable VMs. Normal subsequent create/update/rebuild runs should need only the selected environment and source version.

```mermaid
flowchart LR
    Command[One command or Run workflow] --> Actions[GitHub Actions]
    Actions --> Tests[Build and disposable tests]
    Tests --> Infra[OpenTofu: host, network, DNS, durable disks]
    Infra --> Configure[Ansible: Linux, Docker, services]
    Vault[1Password automation vault] --> Configure
    Configure --> App[Compose: website, PostgreSQL, Caddy]
    App --> Checks[Health, HTTPS and browser checks]
    Data[Persistent data and independent backups] --- App
```

OpenTofu/Ansible/public HTTPS/image publication in this diagram are the **target design**, not implemented cloud resources. Keep the same deployment entry point beneath the workflow so local diagnosis and CI do not use different deployment logic.

## What is implemented now

| File | Role |
| --- | --- |
| [deploy/app.py](../../deploy/app.py) | One-command website startup on an existing Docker host: prepare or reuse private credentials, build/start Compose, wait for health and verify readiness inside the selected app container. Preview by default. |
| [verify.yml](../../.github/workflows/verify.yml) | Hosted Ubuntu safety tests and full application build/browser/database/Compose checks. Also callable by another workflow. |
| [deploy-development.yml](../../.github/workflows/deploy-development.yml) | Prepared manual deployment from a private repository's default branch. Runs verification first, resolves a scoped 1Password secret, then invokes the same launcher on a labelled Linux development runner. |
| [deploy/macos/pipeline.py](../../deploy/macos/pipeline.py) | Separate optional local Mac generation lifecycle. Creation ends at manual macOS account setup; the later `gui-setup` command tracks guest-bound requests and manually imported operator reports. |
| [deploy/macos/gui_setup.py](../../deploy/macos/gui_setup.py) | Guest-side scaffold opening validated 1Password/Chrome/Outlook bundles and recording attention/operator-confirmed states. No automatic transport, secret retrieval or personal login. |
| [Secrets and graphical setup](workstation-secrets.md) | Explains runtime secret injection, desktop sign-in boundaries and the current 1Password OIDC option. |

The development workflow is for fresh/disposable development installations. It is **not a replacement for the existing production maintenance/backup/recovery procedure**. Before enabling production CD, move that coordinated procedure behind a provider-independent release command and rehearse rollback with its matching database/evidence backup. Swapping an old image back after a schema migration is not by itself a safe rollback. [Current update/recovery boundaries](development.md)

## The local one-command entry point

Docker Engine and the Compose plugin must already be available to the selected shell. The current physical Mac's UTM installation does not provide Docker; run this on the prepared Linux development host, or an intentionally configured Docker context. Cloud provisioning will later install these prerequisites through Ansible.

```sh
# From the source root, preview the intended project and credential location; make no changes.
python3 deploy/app.py --local-development
# Bring up the local development website with generated machine credentials and fresh/reused volumes.
python3 deploy/app.py --local-development --apply
```

The local mode opens `http://127.0.0.1:8790/dashboard/` on the Docker host. The default Compose publication is loopback; this does not claim another computer can reach that URL without the [existing private route/tunnel](macos-remote-access.md#5-let-another-machine-use-the-app). The command does not install Docker, provision a VM or publish a public website.

Omit `--local-development` for browser authentication. Default username is `research`; the private env file contains the generated password, which is not printed. In the automated workflow the same credential document comes from 1Password instead of fresh random generation. A normal website sign-in is use of the product, not a deployment setup prompt.

Keep a stable `--project` and `--env-file` for one installation. Reruns preserve that project's database/evidence volumes and credentials. The launcher rejects a mismatch between the requested mode and existing configuration, and rejects changed supplied secret bytes rather than silently rotating PostgreSQL passwords. It never runs `down --volumes`. A failed build/readiness check leaves state available for inspection.

## Prepared GitHub Actions flow

No activation is required now. When the product is ready to assemble:

1. Put the reviewed source-only development tree in the chosen **private** repository. Use the allowlisted development archive for the initial transfer; do not upload the original `data/`, cached VM disks, browser state or account folders. Retain `.gitignore` and review staged files.
2. Register a runner on the intended **Linux development Docker host** with label `research-dev-deploy`, using GitHub's current runner instructions. It also needs Python 3.9+. This is distinct from a runner on the physical Mac that would control UTM. [GitHub runner setup](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/add-runners)
3. Create GitHub Environment `research-development` and limit its deployment branch to the trusted default branch. The workflow itself also checks that branch and private-repository status. Configure environment variables/secrets below. No PR job targets this persistent runner.
4. Dispatch **Deploy development website**. It runs the complete reusable verification workflow before the deployment job. The job resolves its env document, runs the launcher and reports success only after readiness succeeds. [GitHub manual workflow dispatch](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)

| GitHub Environment value | Example / purpose |
| --- | --- |
| Variable `APP_PROJECT` | `research-dev`; stable Docker volume/project identity |
| Variable `APP_ENV_FILE` | `/home/deployer/research-runtime/deploy.env`; absolute, outside the runner checkout, retained between jobs |
| Variable `APP_ENV_REFERENCE` | `op://ResearchAutomation/Development website/deploy.env`; nonsecret locator of the full generated env document |
| Secret `OP_SERVICE_ACCOUNT_TOKEN` | Scoped read-only automation-vault identity; never the personal 1Password account password |

Create that credential document once with the existing `create_env.py --require-login` in a fresh private directory, then store its contents in the selected 1Password field through the vault UI. This is initial secret enrollment, not an action repeated on every rebuilt target. The deploy workflow consumes the field through the action's step output, passes it only to the launcher and persists it as mode 0600 on the target. It does not print the contents or upload them as artifacts. [1Password action](https://github.com/1Password/load-secrets-action)

That manual seed is the preparation path for the current scaffold, **not the finished product's first-environment automation**. The complete cloud pipeline should generate missing machine credentials and persist them through a separately scoped bootstrap identity, then use a read-only identity for ordinary deployments. It must retrieve existing credentials on rebuild instead of regenerating them. Automating this initial vault-item creation is still outstanding; the present workflow expects the item to exist. Human account/domain enrollment remains the one-time trust prerequisite.

Once activated, a single command starts the prepared development pipeline:

```sh
# Run from an authenticated clone of the chosen repository; select its default branch.
gh workflow run deploy-development.yml
```

This command is a future activation example: the workflow has not run on GitHub yet. No runner is registered by the local implementation. It assumes its existing Docker host; the cloud phase adds infrastructure creation ahead of this application stage.

## State that must survive a rebuild

Separate **replaceable compute** from **durable state**. Rebuilding a container on the same Docker host preserves its named volumes; deleting that host VM does not. The cloud design therefore needs durable disks/object storage retained independently of the VM, plus backups stored separately and a tested restore command. OpenTofu resource lifecycle rules and state storage must reflect that retention policy before a destroy/recreate command is enabled.

Keep Git source, versioned infrastructure/configuration, image digests, secret references and backup metadata outside the guest. Keep secrets in 1Password and infrastructure state in a private, locked/encrypted backend supported by the eventual provider. Never bake the live database, private financial evidence, password-manager vault or signed-in Chrome profile into a public image or workflow artifact.

The repeatability acceptance test is: create a fresh target, bring up the website with one command, verify it from another machine, replace only compute, run the same command again, and confirm that restored/preserved data and the five application sections still work. Also verify a failed deployment and a matched recovery. This end-to-end test remains open until the actual hosting and persistence choices are assembled.

## UI automation and background agents

The workstation now has a separate [guided app setup stage](macos-gui-setup.md). Host `pipeline.py gui-setup` binds a request to a running owned VM; you copy it to the guest, run the GUI helper, complete personal sign-in and import its allowlisted report. It returns attention until all three human confirmations are recorded. This is a staged workstation scaffold, not the website's one-command deployment and not proof of authenticated app sessions. GitHub activation and remote guest execution are not added by this stage.

Use package/configuration interfaces for setup: Ansible, Homebrew, installers, preference files and supported policies. Use Playwright for website verification. Use AppleScript/UTM input only for narrow workstation GUI steps that have no supported configuration mechanism; avoid making production deployment depend on recorded personal login clicks.

Machine/API credentials can authenticate unattended services. A personal Chrome, 1Password or Codex desktop session can require MFA, new-device trust, consent and pairing even when its password is stored in a vault. The website must start independently of those sessions. Financial GUI integrations can remain optional workstation workflows until a provider's supported unattended/API route is selected.

The existing native worker also has a separate identity. For an unattended API worker, provision its API credential and explicitly select the API execution mode; a website being healthy does not establish that research jobs can run. The current default Codex-account mode requires its own sign-in and should not be advertised as zero-touch merely because an API key exists. Worker provisioning, execution-mode initialization and a harmless job acceptance test belong in the later complete product pipeline. [Worker billing/configuration](agent-billing.md)

## Current verification boundary

Local verification on 6 December 2026 passed 88 focused lifecycle, guest, pipeline, application-deployment and source-transfer tests using mocked Docker/UTM operations and isolated files. YAML parsing, workflow/documentation shell syntax and a real development-archive content check also passed. The archive check confirmed the two workflows, launcher, guides, tests and ignore rules are included while private runtime data is excluded; its temporary archive was removed.

Existing live evidence proves the earlier temporary Mac boot and cleanup; it does not prove this new Actions workflow. No GitHub workflow, cloud deployment, new VM, live database, 1Password login or paid model request was started during this pipeline preparation. Record actual pipeline results when the components are assembled, rather than labeling the full product deployment complete now.
