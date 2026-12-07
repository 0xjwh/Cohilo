import hashlib
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from research_workspace.features.hub.domain.acquisition import acquire_url, pinned_connection, public_address, public_url
from research_workspace.features.hub.domain.record_files import filename_for_attachment, materialize_record_files


def official(pid="25", handle="Example", text="Words from the requested post"):
    return {"id_str": pid, "text": text, "user": {"screen_name": handle, "name": "Example Author"}}


def media(url):
    return {"type": "photo", "media_url_https": url}


class AcquisitionTests(unittest.TestCase):
    def setup_acquire(self, routes):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.stage = Path(work.name)
        def get(url, limit, deadline):
            value = routes.get(url, ValueError("HTTP 404"))
            if isinstance(value, ValueError):
                raise value
            if isinstance(value, dict):
                return json.dumps(value).encode(), "application/json", url
            return *value, url
        mock = patch("research_workspace.features.hub.domain.acquisition.fetch", side_effect=get)
        mock.start()
        self.addCleanup(mock.stop)

    def test_keeps_main_and_quote_charts_attributed_when_quote_file_unavailable(self):
        post = official()
        post["mediaDetails"] = [media("https://pbs.twimg.com/media/a.jpg")]
        quote = official("20", "Friend", "The quoted author's words")
        quote["photos"] = [{"url": "https://pbs.twimg.com/media/b.jpg"}]
        post["quoted_tweet"] = quote
        self.setup_acquire({
            "https://cdn.syndication.twimg.com/tweet-result?id=25&lang=en&token=0": post,
            "https://pbs.twimg.com/media/a.jpg?name=orig": (b"\xff\xd8\xffsaved", "image/jpeg"),
        })
        src, items = acquire_url("https://x.com/i/web/status/25", self.stage)
        self.assertEqual(src["author"], "Example Author (@Example)")
        self.assertIn("https://x.com/Friend/status/20", src["text"])
        self.assertEqual("complete", src["coverage"])
        self.assertEqual([a["status"] for a in items], ["available", "unavailable"])
        self.assertIn("Quoted post", items[1]["note"])
        self.assertIn("404", items[1]["note"])
        self.assertEqual((self.stage / items[0]["local_file"]).read_bytes(), b"\xff\xd8\xffsaved")

    def test_wrong_x_author_or_id_rejected(self):
        self.setup_acquire({
            "https://cdn.syndication.twimg.com/tweet-result?id=25&lang=en&token=0": official("30"),
            "https://api.fxtwitter.com/Example/status/25": {
                "tweet": {"id": "25", "author": {"screen_name": "Other"}, "text": "wrong"}},
        })
        with self.assertRaisesRegex(ValueError, "identity"):
            acquire_url("https://x.com/Example/status/25", self.stage)

    def test_long_post_falls_back_to_full_note_or_marks_partial(self):
        value = dict(official(), isNoteTweet=True)
        self.setup_acquire({
            "https://cdn.syndication.twimg.com/tweet-result?id=25&lang=en&token=0": value,
            "https://api.fxtwitter.com/Example/status/25": {
                "tweet": {"id": "25", "author": {"screen_name": "Example"}, "text": "Full long-form note."}},
        })
        src, _ = acquire_url("https://twitter.com/Example/status/25", self.stage)
        self.assertEqual(src["text"], "Full long-form note.")
        self.assertEqual(src["coverage"], "complete")

    def test_video_webvtt(self):
        url = "https://example.org/watch"
        self.setup_acquire({
            url: (b'<title>Sample</title><video><track kind="captions" src="/track.vtt"></video>', "text/html"),
            "https://example.org/track.vtt": (b"WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\n<v Maria>Hello viewers.\n", "text/vtt"),
        })
        src, _ = acquire_url(url, self.stage)
        self.assertEqual(src["acquisition"], "transcript")
        self.assertIn("[00:00:01.000] Maria: Hello viewers.", src["text"])

    def test_article_prefers_article_body_and_downloads_inline_image(self):
        url = "https://example.org/read"
        self.setup_acquire({
            url: (b'<title>Sample</title><main><p>Generic landing page</p><article><p>' + b'An observation. ' * 8
                  + b'</p><img src="figure.png" alt="Fig. 1"></article></main>', "text/html"),
            "https://example.org/figure.png": (b'\x89PNG\r\n\x1a\ndata', "image/png"),
        })
        src, items = acquire_url(url, self.stage)
        self.assertNotIn("Generic", src["text"])
        self.assertEqual(src["coverage"], "partial")
        self.assertEqual(items[0]["status"], "available")

    def test_body_article_keeps_photos_lazy_figures_and_picture_while_excluding_chrome(self):
        url = "https://example.org/story"
        html = b"""<html><body>
            <header><img src="banner.jpg"></header><nav><img src="home.jpg"></nav>
            <div class="site-logo"><img src="brand.jpg"></div><img src="share-icon.png">
            <p>A field visit documented the condition of the wetland, with photographs of the reeds and of returning birds.</p>
            <img width="1" height="1" src="count.gif">
            <img src="body.jpg" alt="The wetland">
            <figure><img data-lazy-src="reeds.jpg" src="pixel.gif" alt="Reeds"><figcaption>Reeds in June.</figcaption></figure>
            <picture><source srcset="small.jpg 400w, heron.jpg 800w"><img src="fallback.jpg" alt="Heron"></picture>
            <aside><img src="ad.jpg"></aside><footer><img src="other.jpg"></footer>
            <img alt="Gallery view" data-gallery-id="x">
            </body></html>"""
        routes = {url: (html, "text/html")}
        for name in ("body.jpg", "reeds.jpg", "heron.jpg"):
            routes["https://example.org/" + name] = (b"\xff\xd8\xffdata", "image/jpeg")
        self.setup_acquire(routes)
        source, items = acquire_url(url, self.stage)
        self.assertEqual([a["name"] for a in items],
                         ["The wetland.jpg", "Reeds.jpg", "Heron.jpg", "Gallery view"])
        self.assertEqual([a["status"] for a in items], ["available"] * 3 + ["unavailable"])
        self.assertEqual(items[-1]["url"], None)
        self.assertIn("JavaScript galleries", source["limitations"][0])

    def test_inaccessible_page_asks_for_text(self):
        self.setup_acquire({"https://example.org/read": (b"<title>Just a moment...</title>", "text/html")})
        with self.assertRaisesRegex(ValueError, "Paste"):
            acquire_url("https://example.org/read", self.stage)

    def test_does_not_connect_if_dns_mixes_public_and_private(self):
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
                     for ip in ("1.1.1.1", "127.0.0.1")]
        with patch("research_workspace.features.hub.domain.acquisition.socket.getaddrinfo", return_value=addresses), \
                patch("research_workspace.features.hub.domain.acquisition.socket.socket") as connect:
            with self.assertRaisesRegex(ValueError, "publicly routed"):
                pinned_connection(urlsplit("https://example.org"), time.monotonic() + 2)
            connect.assert_not_called()
        for ip in ("::1", "fe80::1", "224.0.0.1", "64:ff9b::7f00:1", "::ffff:127.0.0.1"):
            self.assertFalse(public_address(ip))
        for url in ("file:///tmp/source", "https://user:token@example.org", "https://example.org:8443"):
            with self.assertRaises(ValueError):
                public_url(url)


class RecordFolderTests(unittest.TestCase):
    def test_distinct_files_repair_copy_and_preserve_original_and_old_revision(self):
        with TemporaryDirectory() as temp:
            lib = SimpleNamespace(root=Path(temp))
            folder = lib.root / "blobs"
            folder.mkdir()
            def info(data):
                key = hashlib.sha256(data).hexdigest()
                (folder / key).write_bytes(data)
                return {"name": "Price chart.png", "status": "available", "sha256": key,
                        "blob_path": "blobs/" + key, "url": None}
            old, new = info(b"sample"), info(b"another")
            record = {"id": "ih_" + "a" * 24, "attachments": [old]}
            materialize_record_files(lib, record)
            dest = lib.root / "records" / record["id"] / "attachments"
            first = dest / filename_for_attachment(0, old)
            self.assertFalse(first.samefile(folder / old["sha256"]))
            first.write_bytes(b"changed copy")
            self.assertEqual((folder / old["sha256"]).read_bytes(), b"sample")
            materialize_record_files(lib, record)
            self.assertEqual(first.read_bytes(), b"sample")
            record["attachments"] = [new]
            materialize_record_files(lib, record)
            self.assertEqual((dest / filename_for_attachment(0, new)).read_bytes(), b"another")
            self.assertTrue(first.is_file())
