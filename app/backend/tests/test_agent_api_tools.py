"""Exercise the local API agent tools against disposable workspaces without an API key or network."""

import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from research_workspace.agent_api_tools import FEATURE, MAX_READ_CHARS, WorkspaceTools
from research_workspace.features.valuation.paths import RESOURCE_ROOT


class WorkspaceToolTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.root = self.temp / "workspace"
        self.job = self.root / "data/valuation/StockValution/EXAMPLE/reviews/record/jobs/sample"
        self.job.mkdir(parents=True)
        self.relative = self.job.relative_to(self.root).as_posix()
        self.original = self.job / "original.txt"
        self.original.write_text("Original evidence")
        self.tools = self.setup_service("companyMetaService")

    def setup_service(self, service):
        self.request = {"service": service, "ticker": "EXAMPLE", "run_id": "fixture", "as_of": "2026-01-01T00:00:00Z"}
        (self.job / "request.json").write_text(json.dumps(self.request))
        source = RESOURCE_ROOT / "services" / service
        folder = self.root / FEATURE / "services" / service
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / "service.json", folder / "service.json")
        shutil.copytree(source / "schemas", folder / "schemas", dirs_exist_ok=True)
        return WorkspaceTools(self.root, self.job)

    def call(self, tool, **kwargs):
        return self.tools.call(tool, kwargs)

    def write(self, name, content):
        return self.call("write_file", path=self.relative + "/" + name, content=content)

    def test_strict_function_definitions_and_validated_arguments(self):
        for tool in self.tools.definitions():
            args = tool["parameters"]
            self.assertTrue(tool["strict"])
            self.assertFalse(args["additionalProperties"])
            self.assertCountEqual(args["properties"], args["required"])
        with self.assertRaisesRegex(ValueError, "Unknown workspace tool"):
            self.call("__dict__")
        self.assertIn("error", self.call("list_files", path=".", offset=False))
        self.assertIn("error", self.call("read_file", path="file", offset=0, max_chars=10, unexpected="x"))
        self.assertIn("error", self.call("read_file", path="file", offset=0, max_chars=MAX_READ_CHARS + 1))

    def test_text_paging_and_binary_metadata(self):
        name = self.relative + "/notes.txt"
        self.write("notes.txt", "A💡猫Z")
        self.assertEqual(self.call("read_file", path=name, offset=1, max_chars=2),
                         {"path": name, "text": "💡猫", "next_offset": 3})
        self.assertIsNone(self.call("read_file", path=name, offset=3, max_chars=2)["next_offset"])
        (self.job / "evidence.pdf").write_bytes(b"%PDF-synthetic")
        with patch("research_workspace.agent_api_tools.LIST_PAGE", 1):
            page = self.call("list_files", path=self.relative, offset=0)
            self.assertEqual(page["entries"], [{"type": "file", "path": self.relative + "/evidence.pdf",
                                                "size_bytes": len(b"%PDF-synthetic")}])
            self.assertEqual(page["next_offset"], 1)
        self.assertIn("binary", self.call("read_file", path=self.relative + "/evidence.pdf", offset=0, max_chars=9)["error"])
        self.assertIn("entries", self.call("list_files", path=".", offset=0))

    def test_originals_and_request_stay_immutable_and_writes_cannot_escape(self):
        outside = self.temp / "outside.txt"
        outside.write_text("Fictional external contents")
        (self.job / "link").symlink_to(self.temp, target_is_directory=True)
        os.link(outside, self.job / "hardlink")
        for path in (self.relative + "/link/outside.txt", self.relative + "/hardlink", "../outside.txt",
                     str(outside), "./file", "C:/file", ".private/secret"):
            with self.subTest(path=path):
                result = self.call("read_file", path=path, offset=0, max_chars=30)
                self.assertIn("error", result)
                self.assertNotIn(str(self.temp), repr(result))
                self.assertNotIn("Fictional external contents", repr(result))
        for name in ("link/written", "original.txt", "request.json", "REQUEST.JSON", "Request.json/injection", "../sibling"):
            self.assertIn("error", self.write(name, "changed"), name)
        self.assertIn("error", self.call("write_file", path=(FEATURE / "stage-instructions.md").as_posix(), content="x"))
        self.assertEqual(outside.read_text(), "Fictional external contents")
        self.assertEqual(self.original.read_text(), "Original evidence")
        self.assertFalse((self.temp / "written").exists())

    def test_chunked_text_is_bounded_and_replayed_offset_cannot_duplicate_content(self):
        name = self.relative + "/input.json"
        first = self.write("input.json", '{"text":"猫')
        self.assertIn("sha256", first)
        args = {"path": name, "content": '"}', "expected_size_bytes": first["size_bytes"]}
        final = self.call("append_file", **args)
        self.assertEqual(json.loads((self.job / "input.json").read_text()), {"text": "猫"})
        self.assertEqual(final["sha256"], hashlib.sha256((self.job / "input.json").read_bytes()).hexdigest())
        self.assertIn("error", self.call("append_file", **args))
        self.assertIn("error", self.call("append_file", path=self.relative + "/original.txt", content="x", expected_size_bytes=17))
        self.assertIn("error", self.write("INPUT.JSON", "x"))
        with patch("research_workspace.agent_api_tools.MAX_WRITE_BYTES", 4):
            self.assertIn("error", self.write("large", "猫猫"))
        with patch("research_workspace.agent_api_tools.MAX_NEW_FILES", 1):
            self.assertIn("error", self.write("another", "x"))
        with patch("research_workspace.agent_api_tools.MAX_RESULT_BYTES", 3):
            self.assertIn("error", self.write("over-budget", "xxxx"))
        self.assertFalse((self.job / "over-budget").exists())

    def test_real_service_examples_validate_offline_and_syntax_schema_and_identity_errors_are_visible(self):
        # Report additionally references report_view.schema.json, using a service-relative alias.
        for service in ("companyMetaService", "reportService", "forecastService"):
            self.tools = self.setup_service(service)
            for direction in ("input", "output"):
                path = RESOURCE_ROOT / "services" / service / "examples" / (direction + ".json")
                document = json.loads(path.read_text())
                document.update(run_id=self.request["run_id"], as_of=self.request["as_of"])
                self.write(direction + ".json", json.dumps(document))
                with self.subTest(service=service, direction=direction), patch("socket.getaddrinfo", side_effect=AssertionError("network")):
                    self.assertEqual(self.call("validate_stage", direction=direction), {"valid": True, "issues": []})
        document["run_id"] = "other"
        self.write("output.json", json.dumps(document))
        self.assertIn("/run_id: must match the prepared request.", self.call("validate_stage", direction="output")["issues"])
        self.write("output.json", "[]")
        self.assertFalse(self.call("validate_stage", direction="output")["valid"])
        self.write("output.json", "{")
        self.assertIn("error", self.call("validate_stage", direction="output"))
        self.assertIn("error", self.call("validate_stage", direction="../input"))
        schema_path = self.root / FEATURE / "services/forecastService/schemas/output.schema.json"
        schema = json.loads(schema_path.read_text())
        schema = {"$id": schema["$id"], "$schema": schema["$schema"], "$ref": "https://example.invalid/external-schema"}
        schema_path.write_text(json.dumps(schema))
        self.write("output.json", "{}")
        with patch("socket.getaddrinfo", side_effect=AssertionError("network")):
            self.assertIn("offline", self.call("validate_stage", direction="output")["error"])

    def test_responses_loop_creates_and_validates_real_stage_files_with_a_mocked_provider(self):
        from research_workspace.agent_api import ResponsesClient, run_api

        def call(identifier, name, **arguments):
            return {"type": "function_call", "name": name, "call_id": identifier, "arguments": json.dumps(arguments)}

        examples = RESOURCE_ROOT / "services/companyMetaService/examples"
        documents = {}
        operations = []
        for direction in ("input", "output"):
            document = json.loads((examples / (direction + ".json")).read_text())
            document.update(run_id=self.request["run_id"], as_of=self.request["as_of"])
            documents[direction] = document
            operations.append(call("write-" + direction, "write_file", path=self.relative + "/" + direction + ".json",
                                   content=json.dumps(document)))
            operations.append(call("check-" + direction, "validate_stage", direction=direction))

        def respond(payload, lease):
            self.assertTrue(all(tool["strict"] for tool in payload["tools"]))
            completed = [item for item in payload["input"] if item.get("type") == "function_call_output"]
            if completed and completed[-1]["call_id"].startswith("check-"):
                self.assertEqual(json.loads(completed[-1]["output"]), {"valid": True, "issues": []})
            return {"status": "completed", "output": operations[len(completed):len(completed) + 1]}

        keyfile = self.temp / "fixture-api-key"
        keyfile.write_text("synthetic-placeholder-with-no-live-credentials")
        keyfile.chmod(0o600)
        with patch.object(ResponsesClient, "post", side_effect=respond) as transport, patch("socket.getaddrinfo", side_effect=AssertionError("network")):
            run_api(self.root, self.job, "Run the fictional company identity job.", Mock(), key_file=keyfile)
        self.assertEqual(transport.call_count, 5)
        for direction, expected in documents.items():
            self.assertEqual(json.loads((self.job / (direction + ".json")).read_text()), expected)

    def test_download_preserves_original_bytes_provenance_and_read_only_evidence(self):
        body = b"%PDF-approved-public-source"
        metadata = {"url": "https://example.org/final", "method": "public_https_download", "content_type": "application/pdf"}
        with patch("research_workspace.agent_api_tools.fetch_public_source", return_value=(body, metadata)) as fetch:
            path = self.relative + "/evidence/report.pdf"
            result = self.call("download_source", url="https://example.org/start", path=path)
            self.assertEqual((result["url"], result["sha256"]), (metadata["url"], hashlib.sha256(body).hexdigest()))
            self.assertEqual((self.root / path).read_bytes(), body)
            self.assertIsNone(fetch.call_args.kwargs["allowed_urls"])
            for protected in ("output.json", "Request.json", "evidence/report.pdf", "original.txt"):
                self.assertIn("error", self.call("download_source", url=metadata["url"], path=self.relative + "/" + protected))
            self.assertEqual(fetch.call_count, 1)
            self.assertIn("error", self.write("evidence/report.pdf", "corrupt"))
            self.assertEqual((self.root / path).read_bytes(), body)

    def test_forecast_uses_exact_ticker_allowlist_and_missing_policy_fails_closed(self):
        self.tools = self.setup_service("forecastService")
        policy = self.root / FEATURE / "config/browser_access.json"
        args = {"url": "https://stockanalysis.com/stocks/example/forecast/", "path": self.relative + "/page.html"}
        with patch("research_workspace.agent_api_tools.fetch_public_source", return_value=(b"<html>fixture</html>", {})) as fetch:
            self.assertIn("error", self.call("download_source", **args))
            fetch.assert_not_called()
            policy.parent.mkdir(parents=True)
            shutil.copyfile(RESOURCE_ROOT / "config/browser_access.json", policy)
            self.assertIn("sha256", self.call("download_source", **args))
            allowed = fetch.call_args.kwargs["allowed_urls"]
            self.assertIn(args["url"], allowed)
            self.assertIn("https://www.chartmill.com/stock/quote/EXAMPLE/estimates", allowed)
            self.assertNotIn("https://stockanalysis.com/stocks/other/forecast/", allowed)
        # The unlisted request must be denied in the fetcher before DNS or any network operation.
        with patch("socket.getaddrinfo", side_effect=AssertionError("network")):
            denied = self.call("download_source", url="https://stockanalysis.com/stocks/other/forecast/",
                               path=self.relative + "/other.html")
            self.assertIn("outside the approved", denied["error"])


if __name__ == "__main__":
    unittest.main()
