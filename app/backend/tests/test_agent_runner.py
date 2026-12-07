"""Offline contract tests for the stage runner. The fixture process never contacts a model."""

import base64
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from unittest.mock import patch
import warnings
import zipfile

from research_workspace import agent_archives as archives
from research_workspace import agent_runner as runner


def zipped(entries):
    data = BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(data, "w") as archive:
        warnings.simplefilter("ignore", UserWarning)
        for name, value in entries:
            archive.writestr(name, value)
    return data.getvalue()


class FixtureAPI:
    origin = "https://fixture.test"

    def __init__(self, lease=15):
        self.calls = []
        self.responses = {}
        self.job = {"id": "job-1", "attempt_id": "attempt-1", "attempt_token": "private-attempt",
                    "lease_seconds": lease, "deadline": (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
                    "work_path": "ticker/stage"}
        self.bundle = zipped([("ticker/stage/request.json", "{}"), ("contracts/schema.json", "{}")])

    def post(self, path, body, **kwargs):
        self.calls.append((path, body))
        outcomes = self.responses.get(path, [])
        if outcomes:
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        if path == "claim":
            return {"job": self.job, "bundle_base64": base64.b64encode(self.bundle).decode(), "prompt": "Stage prompt"}
        return {}


FIXTURE = """
import json, os, sys
from pathlib import Path
job, prompt = map(Path, sys.argv[1:])
assert sys.stdin.read() == 'Stage prompt' == prompt.read_text()
assert not ({'WORKSPACE_RUNNER_TOKEN','DATABASE_URL','CUSTOM_JOB_SECRET'} & os.environ.keys())
assert Path('contracts/schema.json').exists()
(job / 'input.json').write_text('{"stage":"fixture"}')
(job / 'output.json').write_text('{"status":"complete"}')
(job / 'evidence').mkdir()
(job / 'evidence' / 'original.bin').write_bytes(b'original')
"""


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.api = FixtureAPI()
        self.command = [sys.executable, "-c", FIXTURE, "{job_dir}", "{prompt_file}"]
        self.shutdown = threading.Event()

    def worker(self, api_config=None):
        return runner.Runner(self.api, "test-worker", self.root, self.command, "CUSTOM_JOB_SECRET", self.shutdown,
                             api_config=api_config)

    def state(self):
        return json.loads(next(self.root.glob("**/attempt-1/attempt.json")).read_bytes())

    def test_subprocess_result_callback_and_secret_isolation(self):
        with patch.dict(os.environ, {"WORKSPACE_RUNNER_TOKEN": "private", "DATABASE_URL": "private",
                                     "CUSTOM_JOB_SECRET": "private"}):
            self.assertTrue(self.worker().step())
        self.assertEqual(self.api.calls[0], ("claim", {"worker_id": "test-worker", "billing_modes": ["codex"]}))
        path, body = self.api.calls[-1]
        self.assertEqual(path, "job-1/result", body)
        files = archives.read_archive(base64.b64decode(body["archive_base64"]))
        self.assertEqual(set(files), {"input.json", "output.json", "evidence/original.bin"})
        self.assertEqual(body["attempt_token"], "private-attempt")
        self.assertEqual(self.state()["outcome"], "result")
        self.assertNotIn("attempt_token", self.state())

    def test_ticker_punctuation_round_trips_in_callback_path(self):
        for number, (ticker, path) in enumerate((("BRK.B", "BRK.B"), ("USD=X", "USD%3DX"), ("A^B", "A%5EB"))):
            with self.subTest(ticker=ticker):
                self.api.job.update(id=ticker + "_stage_1", attempt_id=f"attempt-{number}")
                self.worker().step()
                self.assertEqual(self.api.calls[-1][0], path + "_stage_1/result")

    def test_offline_callback_resumes_identical_bytes_without_running_again(self):
        self.api.responses["job-1/result"] = [runner.APIError(None)]
        self.assertFalse(self.worker().step())
        self.assertEqual(self.state()["phase"], "result")
        self.command = ["must-never-run-again"]
        self.assertTrue(self.worker().step())
        results = [body for path, body in self.api.calls if path == "job-1/result"]
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0], results[1])
        self.assertEqual(sum(path == "claim" for path, _ in self.api.calls), 1)

    def test_result_validation_error_reports_failure_and_retains_evidence(self):
        self.api.responses["job-1/result"] = [runner.APIError(422)]
        self.worker().step()
        self.assertEqual([path for path, _ in self.api.calls], ["claim", "job-1/result", "job-1/fail"])
        self.assertIn("422", self.api.calls[-1][1]["error"])
        self.assertEqual(self.state()["outcome"], "fail")
        self.assertTrue(next(self.root.glob("**/attempt-1/result.zip")).is_file())

    def test_stale_callback_keeps_archive_and_scrubs_credentials(self):
        self.api.responses["job-1/result"] = [runner.APIError(409)]
        self.assertTrue(self.worker().step())
        self.assertEqual(self.state()["phase"], "rejected")
        self.assertNotIn("attempt_token", self.state())
        self.assertTrue(next(self.root.glob("**/attempt-1/result.zip")).is_file())

    def test_revoke_heartbeat_terminates_agent_and_reports_failure(self):
        self.api.job["lease_seconds"] = 0.6
        self.api.responses["job-1/heartbeat"] = [runner.APIError(409)]
        self.command = [sys.executable, "-c", "import time;time.sleep(30)"]
        start = time.monotonic()
        self.assertTrue(self.worker().step())
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(self.api.calls[-1][0], "job-1/fail")
        self.assertIn("revoked", self.api.calls[-1][1]["error"])

    def test_deadline_and_missing_outputs_report_safe_errors(self):
        self.api.job["deadline"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self.command = ["does-not-exist"]
        self.worker().step()
        self.assertIn("deadline", self.api.calls[-1][1]["error"])
        self.api.job["attempt_id"] = "attempt-2"
        self.api.job["deadline"] = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
        self.command = [sys.executable, "-c", "pass"]
        self.worker().step()
        self.assertIn("input.json", self.api.calls[-1][1]["error"])

    def test_restart_of_incomplete_attempt_reports_interruption(self):
        worker = self.worker()
        folder = worker.spool / self.api.job["attempt_id"]
        folder.mkdir()
        runner.Attempt(folder, self.api.job.copy()).save("running")
        self.command = ["does-not-exist"]
        self.worker().step()
        self.assertEqual([path for path, _ in self.api.calls], ["job-1/fail"])
        self.assertIn("restarted", self.api.calls[0][1]["error"])

    def test_http_client_forbids_remote_cleartext_and_redirects(self):
        for url in ("http://remote.test", "https://user:secret@host", "https://host/extra"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                runner.Client(url, "secret")
        with patch("http.client.HTTPConnection") as transport:
            client = runner.Client("http://127.0.0.1:8790", "secret")
            conn = transport.return_value
            conn.getresponse.return_value.status = 307
            with self.assertRaises(runner.APIError):
                client.post("claim", {"worker_id": "test"})
            self.assertEqual(conn.request.call_count, 1)
            self.assertEqual(conn.request.call_args.kwargs["headers"]["Authorization"], "Bearer secret")

    def test_default_codex_adapter_uses_prompt_stdin_and_sandbox(self):
        with patch("shutil.which", return_value="/tmp/codex"):
            command = runner.codex_command()
            self.assertEqual(command[-1], "-")
            self.assertIn('default_permissions="research_stage"', command)
            self.assertIn('cli_auth_credentials_store="file"', command)
            self.assertIn('forced_login_method="chatgpt"', command)
            self.assertIn("{filesystem_profile}", command)
            self.assertIn("--ephemeral", command)
            self.assertNotIn("--search", command)
            self.assertIn("--search", runner.codex_command(True))

    def test_model_filesystem_limits_writes_and_denies_broker_and_auth_files(self):
        spool = self.root / "private spool"
        workspace = spool / "attempt" / "workspace"
        auth = self.root / "signed-in-codex"
        with patch.dict(os.environ, {"CODEX_HOME": str(auth)}):
            table = tomllib.loads(runner.stage_filesystem(workspace, spool))
        permissions = table["permissions"]["research_stage"]["filesystem"]
        self.assertEqual(permissions[str(spool.resolve())], "deny")
        self.assertEqual(permissions[str(auth.resolve())], "deny")
        self.assertEqual(permissions[str(workspace.resolve())], "write")
        self.assertEqual(permissions[":minimal"], "read")
        self.assertEqual(permissions["/etc/research-worker"], "deny")

    def test_api_key_path_and_all_provider_environment_credentials_are_hidden_from_codex(self):
        key_file = self.root / "private-api-key"
        table = tomllib.loads(runner.stage_filesystem(self.root / "workspace", self.root / "spool",
                                                     secret_paths=(key_file,)))
        self.assertEqual(table["permissions"]["research_stage"]["filesystem"][str(key_file.resolve())], "deny")
        names = {"CODEX_API_KEY", "OPENAI_API_KEY", "CODEX_ACCESS_TOKEN", "OPENAI_BASE_URL",
                 "OPENAI_IDENTITY_TOKEN_FILE", "WORKSPACE_OPENAI_API_KEY_FILE", "WORKSPACE_RUNNER_TOKEN"}
        with patch.dict(os.environ, {name: "fictional-secret" for name in names}):
            self.assertFalse(names & runner.child_environment("WORKSPACE_RUNNER_TOKEN").keys())

    def test_standard_runner_routes_api_and_replays_callback_without_reexecuting(self):
        self.api.job["billing_mode"] = "api"
        self.api.responses["job-1/result"] = [runner.APIError(None)]

        def produce(workspace, job_dir, prompt, lease, **kwargs):
            self.assertEqual(prompt, "Stage prompt")
            (job_dir / "input.json").write_text('{}')
            (job_dir / "output.json").write_text('{}')

        config = runner.ApiConfig(key_file=self.root / "not-read-by-this-fixture")
        with patch.object(runner, "run_api", side_effect=produce) as api_call, patch.object(runner, "execute") as codex:
            self.assertFalse(self.worker(config).step())
            self.assertEqual(self.state()["billing_mode"], "api")
            self.command = ["must-never-run"]
            self.assertTrue(self.worker().step())
        api_call.assert_called_once()
        codex.assert_not_called()
        self.assertEqual(self.api.calls[0][1]["billing_modes"], ["codex", "api"])
        self.assertEqual(self.state()["billing_mode"], "api")

    def test_legacy_custom_command_refuses_api_job_without_any_execution(self):
        self.api.job["billing_mode"] = "api"
        with patch.object(runner, "execute") as codex, patch.object(runner, "run_api") as api_call:
            self.assertTrue(self.worker().step())
        codex.assert_not_called()
        api_call.assert_not_called()
        self.assertIn("legacy/custom", self.api.calls[-1][1]["error"])
        self.assertEqual(self.state()["billing_mode"], "api")

    def test_api_failure_never_switches_to_codex(self):
        self.api.job["billing_mode"] = "api"
        with patch.object(runner, "run_api", side_effect=runner.ApiFailure("API billing is not configured.")), \
                patch.object(runner, "execute") as codex:
            self.assertTrue(self.worker(runner.ApiConfig()).step())
        codex.assert_not_called()
        self.assertEqual(self.api.calls[-1][0], "job-1/fail")
        self.assertIn("not configured", self.api.calls[-1][1]["error"])

    def test_direct_api_real_file_tools_produce_the_existing_result_archive(self):
        from research_workspace.agent_api import ResponsesClient

        self.api.job["billing_mode"] = "api"
        self.api.bundle = zipped([("ticker/stage/request.json", '{"service":"financialsService"}')])
        key = self.root / "fixture-key"
        key.write_text("sk-fictional-not-a-real-provider-key")
        key.chmod(0o600)
        output = [{"type": "function_call", "name": "write_file", "call_id": "call-" + name,
                   "arguments": json.dumps({"path": "ticker/stage/" + name + ".json", "content": "{}"})}
                  for name in ("input", "output")]
        replies = [{"status": "completed", "output": output}, {"status": "completed", "output": []}]
        with patch.object(ResponsesClient, "post", side_effect=replies) as responses, \
                patch.object(runner, "execute") as codex:
            self.assertTrue(self.worker(runner.ApiConfig(key_file=key)).step())
        codex.assert_not_called()
        self.assertEqual(responses.call_count, 2)
        path, body = self.api.calls[-1]
        self.assertEqual(path, "job-1/result")
        self.assertEqual(archives.read_archive(base64.b64decode(body["archive_base64"])),
                         {"input.json": b"{}", "output.json": b"{}"})
        self.assertNotIn(key.read_text(), json.dumps(self.api.calls))

    def test_wrong_codex_auth_is_preserved_and_never_falls_back_to_api(self):
        auth_home = self.root / "codex-home"
        auth_home.mkdir(mode=0o700)
        auth_file = auth_home / "auth.json"
        original = '{"auth_mode":"apikey","OPENAI_API_KEY":"fictional-never-sent-secret"}'
        auth_file.write_text(original)
        auth_file.chmod(0o600)
        with patch.dict(os.environ, {"CODEX_HOME": str(auth_home)}), \
                patch.object(runner, "execute") as codex, patch.object(runner, "run_api") as api_call:
            self.assertTrue(self.worker(runner.ApiConfig()).step())
        self.assertEqual(auth_file.read_text(), original)
        codex.assert_not_called()
        api_call.assert_not_called()
        self.assertIn("authentication mode", self.api.calls[-1][1]["error"])

    def test_account_auth_preflight_accepts_only_private_oauth_cache(self):
        auth_home = self.root / "codex-home"
        auth_home.mkdir(mode=0o700)
        auth_file = auth_home / "auth.json"
        auth_file.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
            "access_token": "fake-access", "refresh_token": "fake-refresh", "id_token": "fake-id"}}))
        auth_file.chmod(0o600)
        with patch.dict(os.environ, {"CODEX_HOME": str(auth_home)}):
            runner.verify_codex_account_auth()
            auth_file.chmod(0o644)
            with self.assertRaises(runner.JobFailure):
                runner.verify_codex_account_auth()

    @unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid() != 0, "unprivileged Linux /proc")
    def test_worker_process_environment_is_private_to_same_account_peers(self):
        code = ("from research_workspace.agent_runner import protect_runner_process; "
                "protect_runner_process(); print('ready', flush=True); input()")
        with subprocess.Popen([sys.executable, "-c", code], cwd=runner.ROOT, env={"PATH": os.defpath},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as broker:
            try:
                self.assertEqual(broker.stdout.readline(), b"ready\n")
                with self.assertRaises(PermissionError):
                    (Path("/proc") / str(broker.pid) / "environ").read_bytes()
            finally:
                broker.stdin.close()

    def test_control_pipe_eof_after_worker_death_stops_child(self):
        marker = self.root / "late-output"
        pidfile = self.root / "pid"
        prompt = self.root / "prompt"
        prompt.write_text("fixture")
        script = ("import os, sys, time; from pathlib import Path; "
                  "Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(20); "
                  "Path(sys.argv[2]).touch()")
        owner = ("import subprocess, sys, time; "
                 "p=subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, start_new_session=True); time.sleep(30)")
        command = [sys.executable, "-m", "research_workspace.agent_runner", "--supervise", str(self.root),
                   str(prompt), sys.executable, "-c", script, str(pidfile), str(marker)]
        with subprocess.Popen([sys.executable, "-c", owner, *command], cwd=runner.ROOT) as process:
            try:
                stop = time.monotonic() + 5
                while not pidfile.exists() and time.monotonic() < stop:
                    time.sleep(.05)
                self.assertTrue(pidfile.exists())
                pid = int(pidfile.read_text())
            finally:
                process.kill()
        stop = time.monotonic() + 4
        while time.monotonic() < stop:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(.05)
        else:
            self.fail("Worker death left its fixture running.")
        self.assertFalse(marker.exists())


class ArchiveTests(unittest.TestCase):
    def test_rejects_unsafe_paths_modes_collisions_and_limits(self):
        link = zipfile.ZipInfo("link")
        link.external_attr = 0o120777 << 16
        cases = [
            [("../x", b"x")], [("/abs", b"x")], [(r"unsafe\x", b"x")],
            [("x", b"1"), ("x", b"2")], [("Same/file", b""), ("same/other", b"")],
            [("file", b""), ("file/child", b"")], [(link, b"target")],
        ]
        for entries in cases:
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                archives.read_archive(zipped(entries))
        with patch.object(archives, "MAX_EXPANDED_BYTES", 3), self.assertRaises(ValueError):
            archives.read_archive(zipped([("file", b"four")]))
        with patch.object(archives, "MAX_ENTRIES", 1), self.assertRaises(ValueError):
            archives.read_archive(zipped([("one", b""), ("two", b"")]))

    def test_collection_refuses_links_and_never_extracts_into_an_existing_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "key").write_bytes(b"private")
            (folder / "alias").symlink_to(folder / "key")
            with self.assertRaises((ValueError, OSError)):
                archives.pack_directory(folder)
            with self.assertRaises(ValueError):
                archives.unpack_archive(zipped([("key", b"other")]), folder)
            self.assertEqual((folder / "key").read_bytes(), b"private")
