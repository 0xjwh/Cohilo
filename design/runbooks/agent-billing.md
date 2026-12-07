# Choose API billing or the Codex allowance

The shared Settings dialog contains **Use API billing**. Off selects the worker's ChatGPT-signed-in Codex account; on selects the direct OpenAI Responses API adapter. Both paths receive the same frozen stage request, instructions, schemas and approved dependencies, and submit artifacts through the same authenticated callback. This setting applies to background agent jobs, currently Valuation stages. It does not change financial-data provider subscriptions or conversation-mode handoffs.

## Billing and persistence

The API uses an ordinary OpenAI API key for the intended API organization/project. Promotional and purchased credits are balances in that API billing account; there is no separate promotional key. Eligibility and activation are managed by OpenAI. Eligible direct API calls can use the promotional grant; the benefit excludes Codex usage authenticated with API keys. This application therefore does not implement API mode by logging Codex in with a key. [Official benefit terms](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions)

The toggle is a saved workspace preference, not a browser-only setting. The backend records `billing_mode` on every newly queued job. Queued/running jobs, repeated submissions, explicit retries and pending callback delivery retain that mode. To use a different mode after a failure, change the preference and prepare a new job. A preference change never retries work or starts a paid request by itself. Old workers that do not advertise API support cannot claim API jobs.

The toggle selects the execution route; it does not check the account's promotional balance, guarantee free execution or prevent normal account billing after credits are consumed. Missing credentials, provider rejection and limits produce explicit job failure without switching billing sources. An interrupted provider request may have incurred usage; it is not automatically reissued. Pending result callbacks can be retried without another provider call.

## Configure the API key privately

Create a project API key in the intended OpenAI API account, using the organization's current access controls. The [official quickstart](https://developers.openai.com/api/docs/quickstart) explains API account/key setup. The optional OpenAI Developers plugin provides access to further API documentation during development; it is not a runtime dependency.

Enter the installed Linux VM from a **Mac terminal**:

```sh
/Users/jiaweihuo/Downloads/Cohilo/data/deployment/runtime/lima/bin/limactl shell --workdir=/tmp research
```

Then run **inside the VM**:

```sh
cd ~/research-workspace
python3 deploy/configure_worker_api.py
```

Paste the API key into the hidden terminal prompt. It is sent to the privileged file installer through stdin, never a shell argument. The helper atomically writes `/etc/research-worker/openai-api-key` as `root:research-worker`, mode `0640`, so the worker can read it. It does not contact OpenAI, change the UI setting, alter the Codex login or start a service. Do not put the key in chat, frontend code, browser storage, `deploy.env`, a job request or source control. Re-running the helper rotates the key; future API jobs read the new file.

The worker's default path is that installed key file. A different native installation can select its private path with `WORKSPACE_OPENAI_API_KEY_FILE` or `--api-key-file`. The key must be a bounded regular file with restricted permissions, outside the execution workspace. The signed-in Codex tool sandbox explicitly denies the worker configuration directory and configured API key path; its child environment omits API secrets.

The default API model is `gpt-5.4`, which supports Responses function calls and web search. The operator can configure `WORKSPACE_OPENAI_MODEL` / `--api-model` for a supported model available to the intended API project. Model access is verified by the provider when a real job runs; a successful installation alone does not establish that access. [Model capabilities](https://developers.openai.com/api/docs/models/gpt-5.4)

## Select and run

1. Open any workspace tab, then **Settings**.
2. Turn **Use API billing** on and wait for the saved confirmation. Changes are confirmed by the backend. If another browser changed the preference, reload it before saving again.
3. If the worker is stopped, start it inside the VM with `sudo systemctl enable --now research-worker`. This is an explicit operator step; credential setup and deployment updates preserve a previously stopped worker.
4. Prepare and dispatch a new Valuation stage. Its execution details show **API billing**. Follow the saved job status through completion and inspect/approve the financial result as usual.
5. To use the subscription allowance, turn the setting off before preparing/queueing subsequent work. That path requires a completed ChatGPT sign-in for the separate `research-worker` service account, as described in the [VM runbook](local-vm.md). The worker checks for the expected account-auth mode before invoking Codex and cannot silently use an API key instead.

The existing installation's deferred Codex login is not completed by adding an API key. An API-only job can run with its key even while that separate account login is unfinished.

## Direct API tools and limits

The adapter calls `https://api.openai.com/v1/responses` directly with TLS verification. It uses function calls to list/read supplied workspace files, write stage artifacts, download public HTTPS evidence and validate stage schemas. Tool paths cannot escape the supplied workspace; writes are limited to the assigned job directory and preserve the frozen request and original dependencies. Downloads reject private network addresses, credential-bearing URLs and disallowed forecast destinations. The text reader supports UTF-8 files. PDF and ZIP downloads retain original bytes and hashes, but this adapter does not extract PDF text, perform OCR or render report pages; unavailable inspection must be recorded. No arbitrary local shell command or model-written Python is executed by this adapter.

The loop has bounded request/response sizes, output tokens and rounds. Provider response storage is disabled (`store: false`); stateless continuation includes the returned reasoning material when supported. The API conversation is not a database-backed research session: the application's job/attempt and callback protocol remain responsible for persistence and recovery. [Responses function calling](https://developers.openai.com/api/docs/guides/function-calling)

The existing runner `--web-search` option enables hosted search for supported stages. It is off in the supplied service command. Forecast website inspection retains its exact approved-page policy; hosted search is omitted for `forecastService` and source downloads must match the configured ticker URLs, including redirect destinations. This API adapter has no signed-in Chrome session, computer-use connection or authenticated financial-provider credentials. It must record those unavailable methods and any missing coverage explicitly; it cannot claim that a public download satisfied a required connected-browser inspection or bypass financial readiness. These capabilities also differ from the tools available in an interactive desktop Codex chat.

## Verify and recover

Use the generated settings API and SQL to inspect the saved preference and each job's mode. Credentials never appear in those responses. API errors are summarized without exposing provider response bodies or key values. Both adapters still require `input.json` and `output.json`; backend schema, identity, cutoff and evidence checks determine whether a submitted result can be accepted.

Backups of application data include the preference and saved modes. The API key is a separately provisioned worker credential: retain it in the operator's password manager/secret store and provision it again after restoring to another host. It is not bundled into source or application data archives.

Offline tests use synthetic API responses and file fixtures, including successful tool-driven outputs, malformed responses, missing credentials, mode isolation, callback replay and provider failure without fallback. PostgreSQL tests exercise persisted settings, conflicting saves, mode pinning and old-worker compatibility. Browser tests verify the control and reload/error behavior. A live provider run requires the operator's key and an explicitly submitted research job; do not claim one occurred from these tests alone.
