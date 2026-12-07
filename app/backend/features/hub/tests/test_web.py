"""Exercise the browser HTTP contract against a real temporary chat library."""

import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research_workspace.features.hub.domain.library import Library
from research_workspace.features.hub.domain.server import handler_for


class LocalHTTPTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.library = Library(Path(temp.name))

    def request(self, method, path, body=None, origin=None):
        stream = BytesIO()
        payload = json.dumps(body).encode() if body is not None else b""
        head = [f"{method} {path} HTTP/1.0", "Host: 127.0.0.1:8787",
                "Content-Type: application/json", f"Content-Length: {len(payload)}"]
        if origin:
            head.append(f"Origin: {origin}")
        message = "\r\n".join(head).encode() + b"\r\n\r\n" + payload

        class LocalRequest(handler_for(self.library)):
            def setup(self):
                self.rfile, self.wfile = BytesIO(message), stream

            def finish(self):
                pass

            def log_message(self, *args):
                pass

        LocalRequest(None, ("127.0.0.1", 0), SimpleNamespace(server_port=8787))
        headers, data = stream.getvalue().split(b"\r\n\r\n", 1)
        status = int(headers.split()[1])
        if b"Content-Type: application/json" in headers:
            data = json.loads(data)
        return status, headers, data

    def test_capture_review_preview_and_download_share_chat_data(self):
        picture = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
                                   "AAAAC0lEQVR42mP8/x8AAwMCAO+a9gAAAABJRU5ErkJggg==")
        source = {"url": "https://example.org/notes", "text": "A reading note about Bitcoin.",
                  "files": [{"name": "photo.png", "content_base64": base64.b64encode(picture).decode()}]}
        status, _, saved = self.request("POST", "/api/capture", source)
        self.assertEqual(status, 200, saved)
        self.assertEqual(self.library.latest(saved["id"]), saved)
        self.assertIsNone(saved["reviewed_tags"])
        self.assertEqual(saved["suggested_tags"]["domain"], ["FINANCE"])
        record_path = f"/api/records/{saved['id']}"
        status, headers, contents = self.request("GET", record_path + "/attachments/0?revision=1&download=1")
        self.assertEqual((status, contents), (200, picture))
        self.assertIn(b"Content-Disposition: attachment", headers)
        self.assertIn(b"image/png", headers)
        _, preview_headers, _ = self.request("GET", record_path + "/attachments/0?revision=1")
        self.assertIn(b"Content-Disposition: inline", preview_headers)
        review = {"id": saved["id"], "expected_revision": 1, "tags": "accept", "weight": 1}
        status, _, updated = self.request("POST", "/api/review", review)
        self.assertEqual(status, 200, updated)
        self.assertEqual(self.library.latest(saved["id"])["reviewed_tags"], saved["suggested_tags"])
        self.assertEqual(self.request("POST", "/api/review", review)[0], 409)
        status, _, listing = self.request("GET", "/api/library")
        self.assertEqual(listing["items"], [updated])
        self.assertEqual(self.request("GET", record_path + "?revision=1")[2], saved)
        _, _, search = self.request("POST", "/api/search", {"path": ["Finance", "Digital assets"]})
        self.assertEqual(search["items"], [updated])

    def test_tag_groups_survive_the_browser_and_chat_round_trip(self):
        _, _, saved = self.request("POST", "/api/capture", {
            "url": "https://example.org/markets",
            "text": "Bitcoin and equities are discussed in this source.",
        })
        self.assertCountEqual(saved["suggested_tags"]["subject"], ["BITCOIN", "EQUITIES"])
        groups = {**saved["suggested_tags"], "focus": ["price trends", "Asset Performance", "bitcoin"]}
        status, _, updated = self.request("POST", "/api/review", {
            "id": saved["id"], "expected_revision": saved["revision"], "tags": groups,
        })
        self.assertEqual(status, 200, updated)
        self.assertEqual(self.library.latest(saved["id"])["reviewed_tags"],
                         {**groups, "focus": ["PRICE TRENDS", "ASSET PERFORMANCE", "BITCOIN"]})
        self.assertEqual(self.request("POST", "/api/search", {
            "level_tags": {"subject": ["Bitcoin"], "focus": ["Asset performance"]},
        })[2]["items"], [updated])
        _, _, listing = self.request("GET", "/api/library")
        self.assertIn({"label": "ASSET PERFORMANCE", "count": 1}, listing["taxonomy"]["tags_by_level"]["focus"])
        self.assertIn({"label": "BITCOIN", "levels": ["subject", "focus"], "count": 1},
                      listing["taxonomy"]["all_tags"])
        self.assertEqual(self.library.tags(), listing["taxonomy"])

    def test_capture_reuses_catalog_and_aliases_once_after_casing(self):
        _, _, first = self.request("POST", "/api/capture", {
            "url": "https://example.org/notes", "text": "BTC research on cost basis.",
        })
        groups = {**first["suggested_tags"], "focus": ["cohort cost basis"]}
        self.assertEqual(self.request("POST", "/api/review", {
            "id": first["id"], "expected_revision": first["revision"], "tags": groups,
        })[0], 200)
        source_text = "Finance researchers measure cohort cost basis for 比特币 using on-chain data."
        status, _, second = self.request("POST", "/api/capture", {
            "url": "https://example.org/cohort", "text": source_text,
        })
        self.assertEqual(status, 200, second)
        self.assertEqual(second["source"]["text"], source_text)
        self.assertEqual(second["suggested_tags"]["domain"], ["FINANCE"])
        self.assertEqual(second["suggested_tags"]["subject"], ["BITCOIN"])
        self.assertIn("ON-CHAIN ANALYSIS", second["suggested_tags"]["topic"])
        self.assertIn("COHORT COST BASIS", second["suggested_tags"]["focus"])

    def test_invalid_request_preserves_library(self):
        route = "/api/capture"
        self.assertEqual(self.request("POST", route, {"url": "", "text": "example"})[0], 400)
        self.assertEqual(self.request("POST", route, {"url": "https://example.org", "text": "Example.",
                                                       "files": [{"name": "x.png", "content_base64": "?"}]})[0], 400)
        self.assertEqual(self.request("POST", route, {}, origin="https://example.org")[0], 403)
        self.assertEqual(self.request("GET", "/api/library")[2]["items"], [])

    def test_uploaded_captions_can_supply_the_source_for_an_inaccessible_link(self):
        track = b"1\n00:00:01,000 --> 00:00:04,000\nA spoken line.\n"
        payload = {"url": "https://example.org/video",
                   "files": [{"name": "talk.srt", "content_base64": base64.b64encode(track).decode()}]}
        with patch("research_workspace.features.hub.domain.web_capture.acquire_url", side_effect=ValueError("No public captions.")):
            status, _, record = self.request("POST", "/api/capture", payload)
        self.assertEqual(status, 200, record)
        self.assertEqual(record["source"]["acquisition"], "user_provided")
        self.assertIn("A spoken line.", record["source"]["text"])
        self.assertEqual(record["attachments"][0]["status"], "available")
