"""Loopback web interface for the same revisioned library used by chat."""

import errno
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import shutil
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import urlopen
import webbrowser

from research_workspace.paths import FRONTEND

from .acquisition import image_type
from .contracts import unique_keys
from .library import ItemNotFound, digest_file
from .taxonomy import tag_inventory
from .web_capture import capture_submission


WEB = FRONTEND / "src/features/hub/web"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/styles.css": ("styles.css", "text/css")}
RECORD = re.compile(r"/api/records/(ih_[0-9a-f]{24})(?:/attachments/(\d+))?")
MAX_BYTES = 32 * 1024 * 1024
PAGE_POLICY = (
    "default-src 'self'; img-src 'self' data:; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def library_status(lib):
    return {"app": "Information Hub", "library": hashlib.sha256(str(lib.root).encode()).hexdigest()}


def _headers_for(http, status, mime, size, disposition=None):
    http.send_response(status)
    http.send_header("Content-Type", mime)
    http.send_header("Content-Length", str(size))
    http.send_header("X-Content-Type-Options", "nosniff")
    http.send_header("Referrer-Policy", "no-referrer")
    http.send_header("Cache-Control", "no-store")
    http.send_header("Content-Security-Policy", PAGE_POLICY)
    if disposition is not None:
        http.send_header("Content-Disposition", disposition)
    http.end_headers()


def _output(http, status, value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
    _headers_for(http, status, "application/json; charset=utf-8", len(data))
    if http.command != "HEAD":
        http.wfile.write(data)


def _send_file(http, path, mime, disposition=None):
    with path.open("rb") as stream:
        _headers_for(http, 200, mime, path.stat().st_size, disposition)
        if http.command != "HEAD":
            shutil.copyfileobj(stream, http.wfile)


def _read_body(http):
    if http.headers.get_content_type() != "application/json":
        raise ValueError("Send application/json.")
    size = int(http.headers.get("Content-Length", "0"))
    if size <= 0 or size > MAX_BYTES:
        raise ValueError("Send a request smaller than 32 MiB, including encoded attachments.")
    raw = http.rfile.read(size)
    if len(raw) != size:
        raise ValueError("Incomplete request.")
    return json.loads(raw, object_pairs_hook=unique_keys)


def _get(http, lib, path, query, render_page):
    if path in ASSETS:
        name, mime = ASSETS[path]
        if path == "/" and render_page is not None:
            return render_page(http, WEB / name, policy=PAGE_POLICY)
        return _send_file(http, WEB / name, mime + "; charset=utf-8")
    if path == "/api/library":
        items = list(lib.items())
        return _output(http, 200, {"items": items, "taxonomy": tag_inventory(items)})
    if path == "/api/status":
        return _output(http, 200, library_status(lib))
    match = RECORD.fullmatch(path)
    if not match:
        raise ItemNotFound("Unknown route.")
    identity, attachment_index = match.groups()
    revision = query.get("revision", [None])[0]
    record = (lib.latest(identity, materialize=False) if revision is None else
              lib.revision(identity, int(revision), materialize=False))
    if attachment_index is None:
        return _output(http, 200, record)
    blob, mime, disposition = attachment_file(lib, record, int(attachment_index), query.get("download") == ["1"])
    return _send_file(http, blob, mime, disposition=disposition)


def attachment_file(lib, record, index, download):
    """Resolve a record-owned blob and choose a safe disposition for both HTTP entry points."""
    if not 0 <= index < len(record["attachments"]):
        raise ItemNotFound("Unknown attachment.")
    item = record["attachments"][index]
    if item["status"] != "available":
        raise ItemNotFound("This attachment has no local file.")
    blob = lib.root / item["blob_path"]
    if digest_file(blob) != item["sha256"]:
        raise ValueError("The saved attachment failed its content check.")
    with blob.open("rb") as stream:
        ext = image_type(stream.read(32))
        mime = mimetypes.guess_type("picture" + ext)[0] if ext else None
    disposition = "inline" if mime and not download else "attachment"
    basename = Path(item["name"].replace("\\", "/")).name
    filename = quote(basename, safe="")
    return blob, mime or "application/octet-stream", f"{disposition}; filename*=UTF-8''{filename}"


def _post(http, lib, path):
    origin = http.headers.get("Origin")
    if origin and origin != "http://" + http.headers.get("Host", ""):
        return _output(http, 403, {"error": "This operation requires the local Information Hub page."})
    if path not in ("/api/review", "/api/capture", "/api/search"):
        raise ItemNotFound("Unknown route.")
    payload = _read_body(http)
    if path == "/api/capture":
        return _output(http, 200, capture_submission(lib, payload))
    if path == "/api/review":
        return _output(http, 200, lib.review(payload))
    return _output(http, 200, lib.search(payload))


def routes_for(lib, *, render_page=None):
    """Bind the Hub API and UI to a library for standalone or mounted requests."""
    def route(http, path, query):
        try:
            port = http.server.server_port
            if http.headers.get("Host", "").lower() not in {f"localhost:{port}", f"127.0.0.1:{port}"}:
                return _output(http, 403, {"error": "Open the hub on its localhost address."})
            if http.command == "POST":
                return _post(http, lib, path)
            if http.command in {"GET", "HEAD"}:
                return _get(http, lib, path, query, render_page)
            return http.send_error(HTTPStatus.NOT_IMPLEMENTED)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ItemNotFound, FileNotFoundError) as exc:
            _output(http, 404, {"error": str(exc)})
        except (ValueError, UnicodeError) as exc:
            message = str(exc)
            conflict = message.startswith(("Expected revision", "Another ", "The review makes no changes",
                                           "This source is already saved"))
            _output(http, 409 if conflict else 400, {"error": message})
        except OSError as exc:
            _output(http, 500, {"error": str(exc)})
        except Exception:
            http.log_error("Unexpected error serving %s", path)
            _output(http, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "The hub could not complete this request."})

    return route


def handler_for(lib):
    route = routes_for(lib)

    class Handler(BaseHTTPRequestHandler):
        server_version = "InformationHub"

        def dispatch(self):
            try:
                target = urlsplit(self.path)
            except ValueError as exc:
                return _output(self, 400, {"error": str(exc)})
            return route(self, target.path, parse_qs(target.query))

        do_GET = dispatch
        do_HEAD = dispatch
        do_POST = dispatch

    return Handler


def serve(lib, port, open_page=False):
    if not 0 <= port <= 65535:
        raise ValueError("Choose a port between 0 and 65535.")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler_for(lib))
    except OSError as exc:
        if not open_page or exc.errno != errno.EADDRINUSE:
            raise
        address = f"http://127.0.0.1:{port}/"
        try:
            with urlopen(address + "api/status", timeout=2) as response:
                running = json.loads(response.read(2048))
        except (OSError, ValueError):
            running = {}
        if running != library_status(lib):
            raise ValueError(f"Port {port} is in use. Select another with serve --port.") from exc
        webbrowser.open(address)
        return
    with server:
        address = f"http://127.0.0.1:{server.server_port}/"
        print(f"Information Hub is running at {address}", flush=True)
        if open_page:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
