"""Offline Responses transport and tool-loop contracts; no real key or model calls."""

import copy
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from research_workspace import agent_api as api
from research_workspace import agent_api_tools


FAKE_KEY = "sk-fictional-key-never-sent-over-network"


class FakeLease:
    def __init__(self):
        self.deadline = time.monotonic() + 60
        self.checks = 0

    def check(self):
        self.checks += 1


def completed(*output):
    return {"status": "completed", "output": list(output)}


def function(name="write_file", call_id="call-1", arguments=None):
    return {"type": "function_call", "call_id": call_id, "name": name,
            "arguments": json.dumps(arguments if arguments is not None else {"path": "job/input.json", "content": "{}"})}


class ApiCredentialTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.key = self.root / "api-key"
        self.key.write_text(FAKE_KEY + "\n")
        self.key.chmod(0o600)

    def test_private_owner_or_group_readable_key_is_read_without_persistence(self):
        self.assertEqual(api.read_api_key(self.key), FAKE_KEY)
        self.key.chmod(0o640)
        metadata = self.key.stat()
        root_owned = SimpleNamespace(st_mode=metadata.st_mode, st_nlink=1, st_uid=0,
                                     st_gid=os.getegid(), st_size=metadata.st_size)
        with patch.object(api.os, "fstat", return_value=root_owned):
            self.assertEqual(api.read_api_key(self.key), FAKE_KEY)
        root_owned.st_gid = os.getegid() + 10001
        with patch.object(api.os, "fstat", return_value=root_owned), self.assertRaises(api.ApiFailure):
            api.read_api_key(self.key)
        if os.geteuid() != 0:
            with self.assertRaises(api.ApiFailure):
                api.read_api_key(self.key)
        self.assertEqual(list(self.root.iterdir()), [self.key])

    def test_missing_public_linked_or_oversized_key_fails_with_safe_message(self):
        link = self.root / "linked-key"
        link.symlink_to(self.key)
        for path in (None, self.root / "missing", link, self.root):
            with self.subTest(path=path), self.assertRaises(api.ApiFailure) as failure:
                api.read_api_key(path)
            self.assertNotIn(FAKE_KEY, str(failure.exception))
        for mode in (0o644, 0o660):
            self.key.chmod(mode)
            with self.assertRaises(api.ApiFailure):
                api.read_api_key(self.key)
        self.key.chmod(0o600)
        self.key.write_bytes(b"x" * 8193)
        with self.assertRaises(api.ApiFailure):
            api.read_api_key(self.key)


class ResponsesTransportTests(unittest.TestCase):
    def setUp(self):
        self.lease = FakeLease()

    def test_fixed_verified_https_endpoint_no_key_in_body_and_stateless_body_preserved(self):
        payload = {"model": "gpt-5.4", "store": False, "input": [{"role": "user", "content": "fixture"}]}
        with patch.object(api.http.client, "HTTPSConnection") as connection_type:
            connection = connection_type.return_value
            response = connection.getresponse.return_value
            response.status = 200
            response.read1.side_effect = [json.dumps(completed()).encode(), b""]
            self.assertEqual(api.ResponsesClient(FAKE_KEY).post(payload, self.lease), completed())
        self.assertEqual(connection_type.call_args.args, ("api.openai.com", 443))
        self.assertTrue(connection_type.call_args.kwargs["context"].check_hostname)
        request = connection.request.call_args
        self.assertEqual(request.args, ("POST", "/v1/responses"))
        self.assertEqual(json.loads(request.kwargs["body"]), payload)
        self.assertNotIn(FAKE_KEY.encode(), request.kwargs["body"])
        self.assertEqual(request.kwargs["headers"]["Authorization"], "Bearer " + FAKE_KEY)
        connection.close.assert_called_once()
        self.assertGreaterEqual(self.lease.checks, 2)

    def test_redirect_error_and_timeout_never_retry_or_disclose_provider_body(self):
        for status in (302, 400, 401, 403, 429, 500):
            with self.subTest(status=status), patch.object(api.http.client, "HTTPSConnection") as connection_type:
                response = connection_type.return_value.getresponse.return_value
                response.status = status
                response.read.return_value = (FAKE_KEY + " private provider message").encode()
                with self.assertRaises(api.ApiFailure) as failure:
                    api.ResponsesClient(FAKE_KEY).post({}, self.lease)
                self.assertNotIn(FAKE_KEY, str(failure.exception))
                response.read.assert_not_called()
                self.assertEqual(connection_type.return_value.request.call_count, 1)
        with patch.object(api.http.client, "HTTPSConnection") as connection_type:
            connection_type.return_value.getresponse.side_effect = TimeoutError("private transport detail")
            with self.assertRaisesRegex(api.ApiFailure, "may have been billed"):
                api.ResponsesClient(FAKE_KEY).post({}, self.lease)
            self.assertEqual(connection_type.return_value.request.call_count, 1)

    def test_body_and_response_limits_fail_without_an_extra_request(self):
        with patch.object(api.http.client, "HTTPSConnection") as connection_type:
            with self.assertRaisesRegex(api.ApiFailure, "size limit"):
                api.ResponsesClient(FAKE_KEY).post({"input": "x" * api.MAX_REQUEST_BYTES}, self.lease)
            connection_type.assert_not_called()
        with patch.object(api.http.client, "HTTPSConnection") as connection_type, patch.object(api, "MAX_RESPONSE_BYTES", 20):
            response = connection_type.return_value.getresponse.return_value
            response.status, response.read1.return_value = 200, b"x" * 21
            with self.assertRaisesRegex(api.ApiFailure, "size limit"):
                api.ResponsesClient(FAKE_KEY).post({}, self.lease)
            response.read1.assert_called_once_with(21)

    def test_absolute_timeout_stops_a_continuously_progressing_response(self):
        with patch.object(api.http.client, "HTTPSConnection") as connection_type, \
                patch.object(api, "HTTP_TIMEOUT_SECONDS", 0.15):
            connection = connection_type.return_value
            response = connection.getresponse.return_value
            response.status = 200

            def slowly_read(size):
                time.sleep(0.02)
                return b" "

            response.read1.side_effect = slowly_read
            start = time.monotonic()
            with self.assertRaisesRegex(api.ApiFailure, "time limit"):
                api.ResponsesClient(FAKE_KEY).post({}, self.lease)
            self.assertLess(time.monotonic() - start, 1)
            connection.sock.shutdown.assert_called()
            self.assertEqual(connection.request.call_count, 1)

    def test_cancelled_headers_release_worker_without_retry(self):
        cancelled = threading.Event()

        class Cancelled(Exception):
            pass

        def check():
            if cancelled.is_set():
                raise Cancelled()

        self.lease.check = check
        with patch.object(api.http.client, "HTTPSConnection") as connection_type:
            connection = connection_type.return_value
            interrupted = threading.Event()

            def headers():
                cancelled.set()
                interrupted.wait(2)
                raise OSError("fixture interrupted")

            connection.getresponse.side_effect = headers
            connection.sock.shutdown.side_effect = lambda direction: interrupted.set()
            start = time.monotonic()
            with self.assertRaises(Cancelled):
                api.ResponsesClient(FAKE_KEY).post({}, self.lease)
            self.assertLess(time.monotonic() - start, 1)
            self.assertEqual(connection.request.call_count, 1)

    def test_late_connection_after_cancel_never_dispatches_a_request(self):
        connected = threading.Event()
        released = threading.Event()

        class Cancelled(Exception):
            pass

        def check():
            if connected.is_set():
                raise Cancelled()

        self.lease.check = check
        with patch.object(api.http.client, "HTTPSConnection") as connection_type:
            connection = connection_type.return_value

            def connect():
                connected.set()
                released.wait(2)

            connection.connect.side_effect = connect
            connection.close.side_effect = lambda: released.set()
            with self.assertRaises(Cancelled):
                api.ResponsesClient(FAKE_KEY).post({}, self.lease)
            connection.request.assert_not_called()
            self.assertFalse(connection.auto_open)


class ResponsesLoopTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = self.root / "workspace"
        self.job = self.workspace / "job"
        self.job.mkdir(parents=True)
        self.key = self.root / "private-key"
        self.key.write_text(FAKE_KEY)
        self.key.chmod(0o600)
        self.lease = FakeLease()
        self.local = Mock(service="financialsService")
        self.local.definitions.return_value = [{"type": "function", "name": "write_file", "parameters": {}}]
        self.local.call.return_value = {"written": "job/input.json"}

    def execute(self, responses, **kwargs):
        requests = []

        def respond(payload, lease):
            requests.append(copy.deepcopy(payload))
            value = responses[len(requests) - 1]
            if isinstance(value, Exception):
                raise value
            return value

        with patch.object(agent_api_tools, "WorkspaceTools", return_value=self.local), \
                patch.object(api.ResponsesClient, "post", side_effect=respond):
            api.run_api(self.workspace, self.job, "Read the bundled stage contracts.", self.lease,
                        key_file=self.key, **kwargs)
        return requests

    def test_stateless_loop_preserves_reasoning_and_tool_results_without_serializing_key(self):
        reasoning = {"type": "reasoning", "id": "rs-fixture", "encrypted_content": "opaque-fixture", "summary": []}
        requests = self.execute([completed(reasoning, function()), completed({"type": "message", "content": []})])
        self.assertEqual(len(requests), 2)
        self.assertFalse(requests[0]["store"])
        self.assertEqual(requests[0]["include"], ["reasoning.encrypted_content"])
        self.assertEqual(requests[0]["max_output_tokens"], 8192)
        self.assertIn(reasoning, requests[1]["input"])
        self.assertEqual(requests[1]["input"][-1], {"type": "function_call_output", "call_id": "call-1",
                                                  "output": '{"written":"job/input.json"}'})
        self.assertNotIn(FAKE_KEY, json.dumps(requests))
        self.assertNotIn("previous_response_id", requests[1])
        self.local.call.assert_called_once_with("write_file", {"path": "job/input.json", "content": "{}"})
        self.assertGreaterEqual(self.lease.checks, 7)

    def test_search_is_opt_in_and_always_disabled_for_forecast(self):
        for service, requested, expected in (("financialsService", False, False), ("financialsService", True, True),
                                             ("forecastService", True, False)):
            with self.subTest(service=service, requested=requested):
                self.local.service = service
                request = self.execute([completed()], web_search=requested)[0]
                self.assertEqual(any(tool["type"] == "web_search" for tool in request["tools"]), expected)
                if service == "forecastService":
                    self.assertIn("mark that inspection unavailable", request["instructions"])

    def test_invalid_unknown_and_duplicate_calls_never_reach_unapproved_tools(self):
        cases = [completed(function(name="shell")), completed(function(arguments=[])),
                 completed(function(), function())]
        for response in cases:
            with self.subTest(response=response):
                self.local.call.reset_mock()
                with self.assertRaises(api.ApiFailure):
                    self.execute([response])
                self.assertLessEqual(self.local.call.call_count, 1)
        with self.assertRaisesRegex(api.ApiFailure, "duplicate"):
            self.execute([completed(function()), completed(function())])

    def test_limits_and_incomplete_responses_stop_without_automatic_paid_retry(self):
        with patch.object(api, "MAX_ROUNDS", 1), self.assertRaisesRegex(api.ApiFailure, "maximum response rounds"):
            self.execute([completed(function())])
        with self.assertRaisesRegex(api.ApiFailure, "did not complete"):
            self.execute([{"status": "incomplete", "output": []}])
        with self.assertRaisesRegex(api.ApiFailure, "interrupted"):
            self.execute([api.ApiFailure("API request interrupted; no retry.")])

    def test_explicit_refusal_after_writes_is_a_safe_failure(self):
        response = completed({"type": "message", "content": [{"type": "refusal", "refusal": "private-refusal-text"}]})
        with self.assertRaisesRegex(api.ApiFailure, "refused") as failure:
            self.execute([completed(function()), response])
        self.assertNotIn("private-refusal-text", str(failure.exception))
        self.local.call.assert_called_once()

    def test_missing_or_workspace_key_fails_before_any_model_request(self):
        with patch.object(api.http.client, "HTTPSConnection") as connection_type:
            with self.assertRaises(api.ApiFailure):
                api.run_api(self.workspace, self.job, "fixture", self.lease)
            with self.assertRaisesRegex(api.ApiFailure, "outside"):
                api.run_api(self.workspace, self.job, "fixture", self.lease, key_file=self.job / "key")
            connection_type.assert_not_called()

    def test_lost_lease_after_response_prevents_tool_execution(self):
        class Cancelled(Exception):
            pass

        def cancel_after_response(payload, lease):
            lease.check = Mock(side_effect=Cancelled())
            return completed(function())

        with patch.object(agent_api_tools, "WorkspaceTools", return_value=self.local), \
                patch.object(api.ResponsesClient, "post", side_effect=cancel_after_response):
            with self.assertRaises(Cancelled):
                api.run_api(self.workspace, self.job, "fixture", self.lease, key_file=self.key)
        self.local.call.assert_not_called()
