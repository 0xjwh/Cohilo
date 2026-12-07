# Run the workspace on a Mac VM and open it from another machine

This installs a headless server that another machine opens through a web browser. It does not provide a remote Linux desktop or install interactive research/development tools. For that requested next stage, use the [remote workstation proposal](remote-workstation.md). The [deployment file map](../../deploy/README.md) explains every maintained deployment entry point.

The [verification record](local-vm-verification.md) lists the actual local rehearsal and its limits.

Use the Apple Silicon Mac as the server. This runbook creates an Ubuntu Linux VM, runs FastAPI, PostgreSQL and Caddy in Docker, and installs the Codex valuation worker as an unprivileged Linux service in that VM. Once the worker is signed in, a browser on another machine can start a supported valuation stage and disconnect. The VM needs to stay awake and connected while work runs. [Tested versions and rehearsal results](local-vm-verification.md)

## Choose the address and storage before installing

| Write down | Example used here | What to enter on your network |
| --- | --- | --- |
| Mac private IPv4 | `192.168.1.40` | The Mac’s address on the trusted home LAN. Reserve it in the router’s DHCP settings so it survives a reboot. |
| Browser hostname | `research.home.arpa` | A private name you can map to the Mac on each client. The same name appears in the certificate, browser URL and worker configuration. |
| URL | `https://research.home.arpa:8443` | Keep the scheme, name and port identical on every browser. The server checks the request origin. |
| VM and Compose project | `research` | Keep this name through upgrades. Compose uses it when naming the persistent volumes. |
| Backup destination | Encrypted disk or private backup storage | It must survive loss of the Mac. Provide capacity for the original attachments, financial evidence and database. |

The assumed server has an ARM64 CPU, 4 available cores, 5 GiB available RAM for the guest, and a 32 GiB virtual disk for an initial installation. The disk grows with use. Allow additional room for the base image, Docker build caches, evidence and backups. Larger historical imports may need a larger virtual disk from the outset. Connect power for an unattended run. macOS sleep, a closed laptop lid or a suspended VM pauses the server and its worker.

The browser connects to Caddy on the Mac’s chosen interface through Lima’s TCP forward. Caddy terminates TLS and forwards requests to the application on its private Docker network. FastAPI authenticates the browser, applies its trusted host/origin rules, and stores records in PostgreSQL. Two file volumes hold original attachments and financial artifacts. The worker polls FastAPI over authenticated HTTPS. It receives the input bundle for one leased attempt and returns a result for validation. The worker has a separate token and state directory and needs no database account, Docker socket, source-data mount or user folder from the Mac. [Component architecture](../architecture.md) · [Data and storage](../data-model.md)

## Why these technologies fit this installation

| Choice | Reason for this deployment | When an alternative would fit |
| --- | --- | --- |
| Lima with Apple VZ | Boots an ARM64 Linux guest from a text command. The guest owns the server, credentials and a single explicitly forwarded port; no shared Mac folders are needed. | Docker Desktop offers a familiar GUI and managed engine for interactive development. A full graphical VM is useful when Linux desktop applications are part of the workflow. |
| Ubuntu 26.04 LTS | Provides systemd service management, native ARM64/AMD64 packages, and a distribution bubblewrap profile and JSON Schema library exercised by this worker. | A maintained Debian/cloud distribution can host the same stack after verifying its package versions, sandbox access and service setup. |
| Docker Compose | Runs the API, database and TLS proxy together with service health checks, private networking and named volumes. One operator can reproduce and back up one host. | Kubernetes adds scheduling across hosts, rollout controllers and managed ingress when availability or operational scale calls for those capabilities. |
| Native dedicated Linux worker | In testing, Ubuntu’s unprivileged service account ran Codex’s real sandbox. Stock rootless Docker rejected its nested user-namespace creation. The VM worker persists its own login and keeps the backend and other credentials separate. | A hardened container platform with tested nested sandbox support can host the same HTTP worker. Other trusted executables can use the adapter interface. |
| PostgreSQL for records and jobs | Job claims, lease expiry, attempts, validated results and browser-visible progress share the existing transactional database. One backup captures the related state. | Redis/Celery or a managed message queue adds separate workers and broker operations for larger throughput or multi-service routing. |
| Caddy and a private CA | Issues and renews a matching certificate on a home LAN. Each authorised client can explicitly trust its public root. The same proxy handles the five features under one HTTPS origin. | A public ACME issuer suits an owned public domain. A managed cloud load balancer can terminate TLS when infrastructure is already available. |
| File volumes for originals | Retain exact attachments, input bundles, financial outputs and checksums in persistent directories. PostgreSQL records their identities. The recovery script captures both at one recovery point. | A versioned object store such as S3 is useful for multi-host access and durable off-machine copies. Moving production reads/writes there requires an explicit storage implementation and migration. |
| Native Linux builds | Official dependencies and the pinned Codex release provide ARM64 and AMD64 variants. ARM64 was exercised on this Mac. | Build and validate natively on the candidate AMD64 cloud instance before accepting that architecture for production. |

## 1. Install Lima on the Mac

Run commands in this section in **Terminal on the Mac**. Confirm the machine and available resources.

```sh
uname -m
sw_vers -productVersion
df -h .
command -v python3
command -v brew
```

Expect `arm64`. Python 3 runs the setup utilities. This workspace already has Homebrew on the original Mac. On a different Mac install Homebrew using its official installer, following its on-screen instructions to add `brew` to your shell. Its installation may prompt for the administrator password. Then install Lima. The VM’s Docker template installs Docker Engine and Compose inside Linux. [Homebrew installation](https://docs.brew.sh/Installation) · [Lima installation](https://lima-vm.io/docs/installation/) · [Lima Docker template](https://lima-vm.io/docs/examples/containers/docker/)

```sh
brew install lima
limactl --version
```

The rehearsal used Lima 2.3.0. For the exact archived binary choose `lima-2.3.0-Darwin-arm64.tar.gz` from the official release, compare its SHA-256 against the published digest, extract its complete distribution including `share/lima`, and put the extracted `bin` directory on PATH. Homebrew handles the distribution layout automatically. [Official Lima release](https://github.com/lima-vm/lima/releases/tag/v2.3.0)

Find the Mac’s active interface and IPv4 address. On many Macs Wi-Fi is `en0`. A VPN may own the default route, so confirm the hardware-port mapping.

```sh
networksetup -listallhardwareports
ipconfig getifaddr en0
```

Use the IPv4 of the actual Wi-Fi/Ethernet interface. In the following example substitute it for `192.168.1.40`. For a Mac-only rehearsal choose `127.0.0.1`. The setup binds a single host address. Private VPN addresses in the shared 100.64.0.0/10 range are also accepted when that address belongs to the Mac.

## 2. Create a clean Linux VM

Still on the Mac, change to the Cohilo repository, the directory containing `compose.yaml`. The original installation is in `~/Downloads/Chat`.

```sh
cd ~/Downloads/Cohilo
python3 deploy/create_vm.py --listen-ip 192.168.1.40
LIMA_SSH_PORT_FORWARDER=true limactl start research
limactl list
limactl shell --workdir=/tmp research docker version
limactl shell --workdir=/tmp research docker compose version
```

Set the forwarding variable on the Mac at **every VM start**. On the live Lima 2.3 installation, its default gRPC forwarder accepted TCP but stalled during the TLS handshake. Scoped-CA HTTPS checks passed with SSH forwarding. [Lima forwarding modes](https://lima-vm.io/docs/config/port/)

The create command is for the first installation. On a later boot run only `LIMA_SSH_PORT_FORWARDER=true limactl start research`. Creation uses Apple Virtualization, the official Lima Docker template and a private guest disk. The first run downloads Linux, verifies its release digest and provisions Docker. Allow several minutes. The helper disables host directory mounts and forwarding of the Mac SSH agent. Its network rule forwards only application TCP port 8443. Lima also maintains its own local management connection. A successful start reports `READY`; Docker should print both client and server versions. The app build targets native Linux and requires no Rosetta translation. [VM driver](https://lima-vm.io/docs/config/vmtype/vz/) · [Port forwarding](https://lima-vm.io/docs/config/port/)

## 3. Transfer source and generate credentials

On the Mac, make the source-only transfer. The helper includes the application, immutable contracts, frontend build inputs and deployment files. Its destination must be new. It skips the workspace’s data, archive, dependencies and environment files. Keep the release archive and checksum for the matching backup.

```sh
release_dir=$(mktemp -d)
python3 deploy/package_source.py "$release_dir/workspace.tar.gz"
shasum -a 256 "$release_dir/workspace.tar.gz"
limactl copy "$release_dir/workspace.tar.gz" research:/tmp/workspace-release.tar.gz
limactl shell --workdir=/tmp research
```

You are now at a **Linux VM shell**. Compare the following hash with the value from the Mac. Then unpack into an owner-only directory and create the initial database, web login, and worker credentials.

```sh
sha256sum /tmp/workspace-release.tar.gz
umask 077
install -d -m 0700 ~/research-workspace
cd ~/research-workspace
tar --same-permissions --no-same-owner -xzf /tmp/workspace-release.tar.gz
python3 deploy/create_env.py --require-login
printf '%s\n' 'WORKSPACE_TLS_HOST=research.home.arpa' >> deploy.env
chmod 600 deploy.env
```

The archive supplies permissions for the container identities. `--same-permissions` restores them under the private guest umask, and `--no-same-owner` keeps the guest deployment user as file owner. The enclosing release directory stays private. Check these modes **before starting Compose**:

```sh
stat -c '%a %n' . deploy deploy/init-database.sh app/backend deploy.env
```

Expect 700 for `.`, 755 for `deploy` and `app/backend`, 644 for the database initialization script, and 600 for `deploy.env`. The database entrypoint reads its bind-mounted script as the PostgreSQL account and the API image reads copied code as UID 10001. If the modes differ, repackage with the current transfer helper and extract it with the command above. The archive excludes the credential file.

This runbook uses `--require-login` for hosted access. For local development without a browser login, set `WORKSPACE_LOCAL_DEVELOPMENT=1` in the existing `deploy.env` and recreate the app with `dc up -d --no-deps app` after defining `dc` below. Keep the database and worker credentials unchanged. In this mode, opening the workspace and its APIs needs no browser credential; worker sign-in/token requirements remain independent. Set the flag back to `0` to restore the saved browser credential.

Run the credential generator only once per installation. It refuses to replace an existing file. Keep a private encrypted backup of `deploy.env`. It holds separate random database administrator, application database, browser and worker credentials. The browser login is `research`; the password is the `WORKSPACE_PASSWORD` entry. Transfer just that credential to an authorised client through your password manager. Docker’s rendered configuration and an unfiltered environment dump contain credentials. Use `config --quiet` or `config --services` below to inspect configuration without printing values.

If upgrading an earlier deployment, retain its existing `deploy.env`. Add a missing runner token exactly once before recreating the app. Run the following in the VM only if it is absent.

```sh
python3 - <<'PY'
from pathlib import Path
import secrets
p = Path("deploy.env")
if not any(line.startswith("WORKSPACE_RUNNER_TOKEN=") for line in p.read_text().splitlines()):
    with p.open("a") as handle:
        handle.write("\nWORKSPACE_RUNNER_TOKEN=" + secrets.token_hex(32) + "\n")
PY
```

## 4. Start the HTTPS application

In the VM, from `~/research-workspace`, define the following command. Repeat it when opening a new VM shell. `-p research` fixes the Compose project/volume identity. The two files together remove the host publication of the backend and add the TLS proxy. Compose must understand the `!reset` merge directive; the Docker template supplied Compose v5.8.1 in the rehearsal. [Compose merge rules](https://docs.docker.com/reference/compose-file/merge/) · [TLS overlay](../../deploy/compose.https.yaml)

```sh
dc() { docker compose --env-file deploy.env -p research -f compose.yaml -f deploy/compose.https.yaml "$@"; }
dc config --quiet
dc config --services
dc up --build -d --wait
dc ps
```

Expect healthy `db` and `app`, a running `proxy`, and a single published mapping of `127.0.0.1:8443->8443/tcp` inside the VM. The bare container port numbers printed by `ps` identify internal ports. On startup the app applies its versioned PostgreSQL migrations. Caddy issues a certificate for the configured name from its private CA and renews it while its data volume exists. It keeps the request’s original Host and credentials when proxying to FastAPI. [Caddy HTTPS](https://caddyserver.com/docs/automatic-https) · [Reverse proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

Export **only the public root certificate** and record its fingerprint. The CA’s private key remains in the `tls_data` volume.

```sh
dc cp proxy:/data/caddy/pki/authorities/local/root.crt ./workspace-root.crt
openssl x509 -in workspace-root.crt -noout -fingerprint -sha256
curl --fail --noproxy '*' --cacert workspace-root.crt \
  --resolve research.home.arpa:8443:127.0.0.1 https://research.home.arpa:8443/health/ready
```

Expect `{"status":"ready"}`. Make the name resolve to the guest loopback **inside this VM** for its worker. Use the following on a fresh guest. If the name already has a guest hosts entry, edit that entry instead of adding a conflicting address.

```sh
getent hosts research.home.arpa
sudoedit /etc/hosts
```

Add `127.0.0.1 research.home.arpa` on a separate line. Save, then run `getent hosts research.home.arpa` and the same curl again without `--resolve`. DNS on the client machines maps the same hostname to the **Mac’s LAN address**. The VM’s local mapping avoids routing its own worker traffic through the router.

## 5. Connect from a second machine

Open another Terminal window **on the Mac**. Copy out the public root certificate. Lima’s guest home can differ from the Mac home; the command queries it explicitly.

```sh
client_dir=$(mktemp -d)
guest_home=$(limactl shell --workdir=/tmp research printenv HOME | tr -d '\r')
limactl copy "research:$guest_home/research-workspace/workspace-root.crt" "$client_dir/workspace-root.crt"
openssl x509 -in "$client_dir/workspace-root.crt" -noout -fingerprint -sha256
```

Send the certificate to the authorised second machine by a known private transfer channel. Compare the SHA-256 fingerprint against the value obtained in the VM over a separate trusted channel. A CA certificate lets its issuer vouch for identities, so scope trust to this app where your tooling permits.

1. Connect the second machine to the same home LAN or an authorised private network. Guest Wi-Fi may isolate devices. Reserve the Mac’s DHCP address in the router. In the router’s local DNS, add an A record mapping `research.home.arpa` to `192.168.1.40`. For a single client, a hosts entry `192.168.1.40 research.home.arpa` also works. On macOS/Linux the file is `/etc/hosts`; on Windows it is `C:\Windows\System32\drivers\etc\hosts` and editing requires Administrator permission.
2. Before changing browser trust, run the scoped curl below on the second machine. Substitute the Mac’s actual address and the downloaded CA location. A pass establishes routing, TLS, certificate identity and database readiness without installing any CA.
3. For a browser, import the verified public certificate using the client’s certificate settings. On a Mac, open Keychain Access, import it in the login keychain, open its Trust section and trust it for SSL. On Windows, use the **Current User** Trusted Root Certification Authorities store. A browser with its own certificate store may require importing the public CA there. Keep a record of where you added trust for later removal. An enterprise-managed client may require its administrator to approve this.
4. Open `https://research.home.arpa:8443/dashboard/`. Enter the shared operator username and password from the password manager. Navigate Dashboard, Information Hub, Valuation Desk, Portfolio and Trading Coach. Empty sections are expected on a fresh installation. On the next page load confirm the same secure hostname stays in the address bar.

```sh
curl --fail --noproxy '*' --cacert workspace-root.crt \
  --resolve research.home.arpa:8443:192.168.1.40 https://research.home.arpa:8443/health/ready
curl --cacert workspace-root.crt --user research https://research.home.arpa:8443/api/status
```

The second curl prompts for the browser password. A protected page without a credential returns 401. A mismatched certificate, hostname or origin needs correction before signing in. Newer macOS versions may request Local Network access for a client app. If the Mac firewall asks whether Lima may receive connections, authorise only the intended private setup. [Apple certificate trust](https://support.apple.com/guide/keychain-access/change-the-trust-settings-of-a-certificate-kyca11871/mac)

## 6. Install and sign in to the valuation worker inside Linux

Use the **VM shell** in `~/research-workspace`. The installer is for Ubuntu with systemd. It installs distribution packages and the pinned official npm CLI only on Linux. It creates the dedicated non-login `research-worker` user, root-owned executable code, a private spool, a protected runner configuration and a systemd unit. The runner uses Python’s standard library. The installer adds Ubuntu’s JSON Schema and referencing packages for the financial validation tools. The service can read its own CA and receives only its runner credential. No browser/database password is provisioned to it. [Installer](../../deploy/install_worker.sh) · [Systemd unit](../../deploy/research-worker.service) · [Codex authentication](https://developers.openai.com/codex/auth)

```sh
bash deploy/install_worker.sh
sudo -u research-worker -H /usr/local/lib/research-agent-tools/node_modules/.bin/codex --version
(cd /tmp && sudo -u research-worker -H /usr/local/lib/research-agent-tools/node_modules/.bin/codex sandbox -- /bin/echo sandbox-ok)
```

Expect `codex-cli 0.172.0` and `sandbox-ok`. Check the stage dependencies with `sudo -u research-worker /usr/bin/python3 -c "from jsonschema import Draft202012Validator; from referencing import Registry; Draft202012Validator({}, registry=Registry()).validate({})"`. The system Ubuntu bubblewrap package integrates with its user-namespace/AppArmor policy. In the tested stock rootless Docker setup, nesting the Codex workspace sandbox returned a bubblewrap namespace-permission error. Running the worker under a dedicated unprivileged Linux account gave it a working sandbox and kept the server containers separate.

As the dedicated user, start the official device login. From a browser you control visit the verification address printed by **that command** and complete account authorisation. Treat its short-lived code as private. This login persists in the VM; the Mac’s existing Codex sign-in is independent. Check status before enabling work.

```sh
(cd /tmp && sudo -u research-worker -H env CODEX_HOME=/var/lib/research-worker/.codex \
  /usr/local/lib/research-agent-tools/node_modules/.bin/codex -c 'cli_auth_credentials_store="file"' login --device-auth)
sudo -u research-worker -H env CODEX_HOME=/var/lib/research-worker/.codex \
  /usr/local/lib/research-agent-tools/node_modules/.bin/codex -c 'cli_auth_credentials_store="file"' login status
sudo systemctl enable --now research-worker
systemctl is-enabled research-worker
systemctl is-active research-worker
sudo -u research-worker test -s /var/lib/research-worker/.codex/auth.json
sudo -u research-worker tail -n 30 /var/lib/research-worker/spool/runner.log
sudo journalctl -u research-worker -n 30 --no-pager
```

Device authentication availability can depend on account or organisation settings. Enable the official device-code option if the account requires it; use the supported account flow in the linked guide if the organisation controls sign-in. Authenticate only through the official flow. Keep the credential directory mode 0700. Never upload the worker’s auth directory or browser credential file to a job bundle.

In Valuation Desk choose **New estimation**, enter the intended ticker, open **Stages**, and select the first eligible **Company identity** stage. Choose **Queue stage** (or **Queue new run** on an existing stage). The queued job persists in PostgreSQL. A worker claims it, reports progress, and delivers its result for service/schema, run ID, security and cutoff validation. Reopen the same dated request to see the status and review a valid result. Stage dispatch can use the account’s model quota. Financial sourcing permissions, evidence requirements and approval gates still apply. Missing mandatory coverage stops downstream work. The default command does not opt into live web search. [Valuation stories](../stories/valuation.md)

For authorised live public web research, first confirm the account plan, source policy and requested stage permit it. In the VM use `sudo systemctl edit research-worker` and enter the following drop-in. Save it, run `sudo systemctl daemon-reload`, then `sudo systemctl restart research-worker`. To return to the default, remove only this drop-in and repeat those two commands. The worker leaves unrestricted shell networking and private provider/browser credentials outside the job environment.

```ini
[Service]
ExecStart=
ExecStart=/usr/bin/python3 -m research_workspace.agent_runner --url ${WORKSPACE_AGENT_URL} --ca-file /etc/research-worker/ca.crt --worker-id vm-worker --work-dir /var/lib/research-worker/spool --adapter codex --web-search
```

The service can be stopped or restarted with `sudo systemctl stop research-worker` and `sudo systemctl restart research-worker`. Review attempt lifecycle in `/var/lib/research-worker/spool/runner.log` and service/process errors with `sudo journalctl -u research-worker --since today`. An interrupted attempt may need explicit retry after its lease expires. The defaults are a 120-second lease, a 1,800-second running deadline and a 3,600-second queue deadline. Inspect status before submitting another attempt. The desktop browser may close while the VM continues running. Stop the service before backing up or upgrading.

## 7. Restart, back up and rehearse a restore

A normal app restart keeps PostgreSQL, Hub files, valuation artifacts and the TLS issuer in their named volumes. The worker keeps its spool and sign-in on the VM disk. Use `dc restart app`, wait for readiness and reopen the same record. To shut down for travel, first drain work, then run `sudo systemctl stop research-worker` and `dc stop` in the VM. From the Mac run `limactl stop research`. After `LIMA_SSH_PORT_FORWARDER=true limactl start research`, enter the guest, return to the release directory, redefine `dc`, run `dc up -d --wait` and `sudo systemctl start research-worker`. On guest boot systemd starts an enabled worker, which can retry its connection while the API becomes ready.

Use the supplied helper inside the VM. Finish or cancel queued/running attempts first, wait for any authorised external writers, and choose a **new** destination. The helper stops the worker, proxy and API, keeps PostgreSQL online for its consistent dump, copies both file trees, TLS state, matching credentials and the worker spool, then hashes the files and restarts services that were in use. The resulting directory includes private credentials and the CA’s signing key. Protect it like a password vault. [Backup and recovery script](../../deploy/recovery.sh)

```sh
cd ~/research-workspace
install -d -m 0700 ~/backups
backup_dir="$HOME/backups/$(date -u +%Y%m%dT%H%M%SZ)"
bash deploy/recovery.sh save "$backup_dir" research
(cd "$backup_dir" && sha256sum --check SHA256SUMS)
```

Archive the exact matching application source release and its SHA-256 with the backup. Transfer the backup to encrypted independent storage through an authenticated channel and confirm the copied checksums. Accounts used by the operator and Codex stay distinct. The default backup excludes the provider’s sign-in cache; sign in again on a replacement VM. The spool can contain pending result bytes and attempt credentials. Restore it only after taking the original worker offline. Backup errors stop execution before declaring success. Keep incomplete files separate, correct the error and take a complete backup.

For a recovery drill on the **same isolated VM**, stop the source proxy/app and worker to free the exposed port. Keep its database and volumes intact. On a separate VM install the matching source release and image versions, transfer the backup privately, and use the same hostname and CA for verification. Select a new project name, even during a drill. The helper checks for existing project volumes, verifies hashes, restores PostgreSQL into its new initialized database, restores files and the TLS issuer, and starts the recovery app with dashboard checks disabled.

```sh
sudo systemctl stop research-worker
dc stop proxy app
bash deploy/recovery.sh restore "$backup_dir" research-recovery
curl --fail --cacert workspace-root.crt https://research.home.arpa:8443/health/ready
```

Sign in from the second client. Check an original Hub attachment against its saved hash, its historical pinned revision in Valuation Desk, the corresponding saved valuation output, and any portfolio draft or trading revision in your installation. The same CA fingerprint and browser login should work. On a new machine, configure the private DNS/client hosts entries, reinstall the worker using this backup’s credentials/CA, and sign in to Codex under the dedicated user. When you intend to resume incomplete attempts, restore the backed-up spool into the stopped replacement worker’s empty `/var/lib/research-worker/spool` before starting it. For example, on that **fresh replacement installation**:

```sh
sudo -u research-worker tar --no-same-owner -C /var/lib/research-worker -xf - < "$backup_dir/worker-spool.tar"
```

That archive is present when a worker spool existed at backup time. After a successful drill on the original VM, stop the recovery proxy/app using its own project and credentials, then return to the original project. Retain the recovery volumes until the results are accepted.

```sh
docker compose --env-file "$backup_dir/deploy.env" -p research-recovery \
  -f compose.yaml -f deploy/compose.https.yaml stop proxy app
dc up -d --wait
sudo systemctl start research-worker
```

For an upgrade, save a matched backup, test the new release on a recovered copy, stop writers, deploy the tested image and update the native worker files by rerunning the installer from the matching release. Reuse the chosen production project name and credential file. Check migrations, login, readiness and a representative saved record before resuming work. After a schema-changing upgrade, a rollback requires the prior source **and** its matched pre-upgrade data. Removing a VM or using `docker compose down --volumes` deletes live storage; ordinary restart and stop commands preserve it.

## 8. Access outside the home

**Private access first.** The same HTTPS configuration works across a private VPN once the client can reach the Mac’s selected listening address. This keeps the router’s public ingress closed. Configure private DNS for the same hostname or have each trusted client map the name to the private VPN address. If changing the Mac interface used for Lima, stop the VM and update the first HTTPS port-forward rule’s `hostIP` with `limactl edit research`, then start it with `LIMA_SSH_PORT_FORWARDER=true limactl start research`. Running `create_vm.py` a second time is unnecessary.

**Reserved public IPv4 with managed clients.** The existing private CA also works over the internet for clients that explicitly trust it. A reserved IPv4 supplies the routing address. It supplies neither TLS trust nor DNS. The following is a separate operator decision after the LAN setup works. The rehearsal left the home router untouched.

1. In the router’s status page, check its **WAN IPv4** against the public IPv4 observed from that broadband connection with any VPN disabled. A provider static-IP plan alone does not prove inbound IPv4 works. An upstream ISP modem in router mode can introduce a second NAT. WAN addresses in private ranges or `100.64.0.0/10` generally require ISP/upstream routing changes or private VPN access. Confirm the ISP permits hosting and inbound TCP.
2. Keep the Mac’s DHCP reservation. In the router’s NAT or port-forward section, add a single **TCP** rule from WAN **8443** to the Mac’s private address **8443**. Restrict permitted source addresses where the router supports it. The application requires no forwarding for PostgreSQL, SSH, the backend API port or a Docker socket.
3. For a managed remote client using the private CA, keep the browser URL `https://research.home.arpa:8443` and map `research.home.arpa` on that client to `PUBLIC_IPV4`. The same name still maps to the Mac’s private address on the LAN and to loopback in the VM. The certificate name remains valid. You can substitute a privately managed DNS name you control. A public domain is optional for this managed-client approach. A random external browser will not trust your private issuer by default.
4. From a genuinely different network, e.g. cellular tethering, run the second-client scoped curl with `--resolve research.home.arpa:8443:PUBLIC_IPV4` and the verified CA file. Then try the protected browser page. Testing the WAN address while still on home Wi-Fi depends on the router’s NAT loopback behavior. Record the observed result and remove the forwarding rule if the service should no longer accept internet connections.

**Publicly trusted domain.** If you obtain a domain, create an A record pointing at the actual WAN/cloud IPv4 and allow DNS to propagate. Add an AAAA record only when IPv6 reaches the same TLS service. Caddy can use public ACME certificates when the domain and challenge route are configured. For a conventional public service install a proxy configured for that DNS name, arrange public challenge ports 80/443 as required by the chosen issuer (or an authorised DNS challenge), and set FastAPI’s origin to the exact resulting HTTPS URL. Update the worker URL and CA trust to match. The supplied private-CA overlay and installer are the tested :8443 path. Migrating to a new issuer or port also changes client trust/origin and needs a separate external validation before cutover. [Caddy certificate challenges and requirements](https://caddyserver.com/docs/automatic-https#requirements) · [Reverse-proxy header handling](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#headers)

## 9. Move the installation to a cloud VM

Choose Ubuntu **26.04 LTS** with systemd for ARM64 or AMD64, persistent encrypted storage, sufficient free disk for both evidence trees plus database, and regular off-machine backups. Install Docker Engine and the Compose plugin using Docker’s Ubuntu instructions. Run the same two Compose files on the cloud VM and the same worker installer there. The Dockerfile builds its frontend, Python and database for that host’s architecture. The pinned official npm package selects its native Linux architecture at install time. Ubuntu 26.04’s system package satisfies the financial validator’s jsonschema >=4.18 requirement. Older Ubuntu 24.04’s default jsonschema package predates its registry API. The installer probes that API. [Ubuntu 26.04 package](https://packages.ubuntu.com/resolute/python3-jsonschema) · [Ubuntu 24.04 package](https://packages.ubuntu.com/noble/python3-jsonschema)

The physical rehearsal was ARM64. Build and exercise the same checks on the chosen AMD64 instance before switching production traffic. [Docker Engine on Ubuntu](https://docs.docker.com/engine/install/ubuntu/) · [Official Codex CLI distribution](https://github.com/openai/codex/releases/tag/rust-v0.172.0)

For a new Ubuntu cloud server, create its SSH key and instance using the provider’s console. Accept its verified SSH host-key fingerprint on the first connection. The following examples use a placeholder IP, login and a local private key. Substitute those issued for your instance. Start with SSH allowed only from your trusted administrator address. The cloud path does not require Lima. On the source machine, from the directory containing `compose.yaml`, run `release_dir=$(mktemp -d)`, `python3 deploy/package_source.py "$release_dir/workspace.tar.gz"` and `shasum -a 256 "$release_dir/workspace.tar.gz"`. Keep that shell open for the transfer commands. If step 3 already ran in this shell, reuse its archive.

```sh
ssh -i "$HOME/.ssh/YOUR_CLOUD_KEY" ubuntu@CLOUD_ADDRESS
# Inside Ubuntu, verify which native architecture is running.
uname -m
dpkg --print-architecture
exit
scp -i "$HOME/.ssh/YOUR_CLOUD_KEY" "$release_dir/workspace.tar.gz" ubuntu@CLOUD_ADDRESS:/tmp/workspace-release.tar.gz
ssh -i "$HOME/.ssh/YOUR_CLOUD_KEY" ubuntu@CLOUD_ADDRESS
```

In the cloud shell, install the Compose plugin with Docker Engine as directed by the linked Ubuntu guide. Choose its supported rootless installation or a dedicated deployment account authorised to reach the Docker daemon. Membership in the Docker group grants control equivalent to root on a conventional rootful daemon. Check `docker version` and `docker compose version`. Continue at step 3’s **Linux VM shell** instructions (compare the transfer checksum), then steps 4–6 for TLS, CA verification and worker login. To copy the public root certificate to the client, use `scp -i "$HOME/.ssh/YOUR_CLOUD_KEY" ubuntu@CLOUD_ADDRESS:research-workspace/workspace-root.crt ./workspace-root.crt` in a client terminal. For an SSH-only cloud installation leave the overlay’s proxy bound to loopback and map `research.home.arpa` to `127.0.0.1` on the client. From a **separate client terminal**, open a local tunnel:

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8443:127.0.0.1:8443 \
  -i "$HOME/.ssh/YOUR_CLOUD_KEY" ubuntu@CLOUD_ADDRESS
```

Keep that terminal open while browsing `https://research.home.arpa:8443`. This path needs only SSH in the cloud firewall. Close the tunnel and SSH shell after dispatch; the enabled Linux services keep running. Reopen the tunnel and the same URL to check a saved job. When testing on the same Mac as the Lima installation, stop its overlapping HTTPS forward or choose a separate client machine.

Lima supplies host forwarding only on the Mac. On a cloud VM the shipped overlay binds its TLS listener to the VM’s own loopback. For cloud access, reach it through a private tunnel or change only the HTTPS mapping in `deploy/compose.https.yaml` from `127.0.0.1:8443:8443` to the VM’s **assigned private interface address** with the same ports. A public cloud IP is commonly implemented by NAT and may not appear on the VM interface. Permit TCP 8443 from the intended clients or VPN subnet in the cloud firewall. Keep both the database and app port unpublished. Supply the external hostname through `WORKSPACE_TLS_HOST` and map it to loopback on the VM if needed. Restore the matched backup, recheck trusted HTTPS, sign in to the worker in Linux and confirm a job completes before redirecting clients. The previous server must remain quiescent during cutover so only one worker/installation writes to the active store.

## Troubleshooting

| Observation | Check |
| --- | --- |
| `limactl` not found | Run `brew --prefix`, check the Homebrew shell setup and open a fresh Terminal. |
| VM creation or startup hangs | Check disk space, `limactl list`, the VM’s console output and network access to Ubuntu/Docker registries. Confirm virtualization is available and inspect the exact error before retrying. |
| `dc config` reports an unknown tag or missing variable | Check `docker compose version`, use both Compose files in the documented order, and look for missing key names in the protected env file. |
| PostgreSQL reports `Permission denied` on the init script, or the API reports `role "workspace" does not exist` | Check the source permissions in step 3 and inspect `dc logs --tail=100 db app`. A server accepting connections can still lack its application role. Verify the account with `dc exec -T db sh -ec 'PGPASSWORD="$WORKSPACE_DB_PASSWORD" psql -h 127.0.0.1 -U workspace -d workspace -v ON_ERROR_STOP=1 -c "SELECT 1"'`. Re-extract corrected source and rebuild. An already initialized PostgreSQL volume skips first-start scripts. Preserve that volume and its credentials; inspect role/database ownership and use a deliberate repair or the matched restore procedure before resuming. |
| 502, 503 or failed readiness | Use `dc ps`, `dc logs --tail=80 app db proxy`. Check volume free space and application startup/migrations. The DB’s 5432 and app’s 8790 stay on the Docker network. |
| Guest HTTPS works and the Mac opens TCP 8443, but TLS stalls | Check the hostname and listening address with the scoped-CA curl in step 5. If the VM started with the default gRPC forwarder, drain jobs, stop the VM as in step 7, then run `LIMA_SSH_PORT_FORWARDER=true limactl start research` on the Mac and repeat the HTTPS check. |
| VM curl works but another machine times out | Confirm Mac interface/IP, Lima’s forwarding rule, Mac firewall, same network/VPN, DNS and guest Wi-Fi client isolation. Confirm the Mac and VM are awake. |
| Certificate warning or 403 | Verify the public CA fingerprint, client clock, hostname/port in URL, `WORKSPACE_TLS_HOST` and DNS. Use `curl --resolve` to isolate name resolution without bypassing certificate checks. |
| Browser returns 401 | Check the browser login in the password manager. The runner token is for the Linux service. |
| Worker is inactive or jobs stay queued | Inspect `systemctl status research-worker`, worker logs, name resolution from Linux, trusted CA and `codex login status` under the worker account. Confirm the app was recreated after setting its runner token. |
| Worker reports sandbox permission error | Verify `command -v bwrap` and run the offline sandbox probe under `research-worker`. Keep the worker in its Ubuntu service account with the distribution’s bubblewrap package. |
| Stage has failed, timed out or awaits review | Inspect the persisted stage and attempt in Valuation Desk. Review the saved diagnostic; use the explicit retry or review controls when appropriate. The system stops for missing coverage or invalid outputs. |
| A restore starts with empty data | Confirm the Compose project name and matched backup. Verify the database, Hub and valuation hashes together before enabling writers or accepting the cutover. |
