"""Loopback HTTP routes shared by Valuation Desk and the combined workspace."""

import json
import mimetypes
import shutil
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from research_workspace.paths import FRONTEND

from . import chat
from .actions import chat_turn, dispatch_stage
from .workspace import Conflict


STATIC = FRONTEND / "src" / "features" / "valuation" / "web"
ASSETS = {
    "/": "index.html", "/styles.css": "styles.css", "/app.js": "app.js",
    "/review-tables.js": "review-tables.js", "/review-tables.css": "review-tables.css",
    "/forecast-review.js": "forecast-review.js", "/forecast-review.css": "forecast-review.css",
}
PAGE_POLICY = (
    "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
# Archived HTML runs its own controls in an opaque origin.
REPORT_POLICY = (
    "sandbox allow-scripts allow-downloads; default-src 'none'; style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; img-src data:; base-uri 'none'; frame-ancestors 'none'"
)


def send_headers(http, status, content_type, length, policy=PAGE_POLICY):
    http.send_response(status)
    http.send_header("Content-Type", content_type)
    http.send_header("Content-Length", str(length))
    http.send_header("Cache-Control", "no-store")
    http.send_header("X-Content-Type-Options", "nosniff")
    http.send_header("X-Frame-Options", "DENY")
    http.send_header("Referrer-Policy", "no-referrer")
    http.send_header("Content-Security-Policy", policy)
    http.end_headers()


def respond(http, payload, status=200):
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    send_headers(http, status, "application/json; charset=utf-8", len(body))
    http.wfile.write(body)


def local_origin(http):
    port = http.server.server_port
    allowed = {f"localhost:{port}", f"127.0.0.1:{port}"}
    host = http.headers.get("Host", "").lower()
    origin = http.headers.get("Origin")
    return (host in allowed and (not origin or origin == "http://" + host)
            and http.headers.get("Sec-Fetch-Site") != "cross-site")


def read_body(http, fields):
    if http.headers.get_content_type() != "application/json":
        raise ValueError("Send a JSON request.")
    length = int(http.headers.get("Content-Length", "0"))
    if not 0 < length <= 32_768:
        raise ValueError("The request is empty or too long.")
    data = json.loads(http.rfile.read(length))
    if not isinstance(data, dict) or data.keys() - fields:
        raise ValueError("The request contains an unknown field.")
    return data


def serve_file(http, path, attachment=False):
    suffix = path.suffix.lower()
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if suffix in {".html", ".js", ".css", ".json"}:
        mime += "; charset=utf-8"
    policy = REPORT_POLICY if attachment and suffix == ".html" else PAGE_POLICY
    with path.open("rb") as file:
        send_headers(http, 200, mime, path.stat().st_size, policy)
        shutil.copyfileobj(file, http.wfile)


def routes_for(workspace, *, render_page=None):
    """Bind a store once. Both servers pass a parsed request and a mount-relative path."""
    chat_available = chat.agent_available()

    def stage_workflow():
        return workspace.stage_workflow()

    def get(http, path, query):
        if path in ASSETS:
            asset = STATIC / ASSETS[path]
            if path == "/" and render_page is not None:
                return render_page(http, asset, policy=PAGE_POLICY)
            return serve_file(http, asset)
        if path == "/api/health":
            return respond(http, {"application": "EvaluationTool", "workspace": workspace.identifier})
        if path == "/api/workspace":
            return respond(http, {
                "records": workspace.records(), "chatAvailable": chat_available,
                "dispatchAvailable": workspace.dispatch_available,
            })
        if path == "/api/stages":
            return respond(http, stage_workflow().snapshot(query.get("record", [""])[0]))
        if path == "/api/stages/artifact":
            file = stage_workflow().artifact(
                query.get("record", [""])[0], query.get("stage", [""])[0],
                query.get("direction", [""])[0], query.get("document", [None])[0],
            )
            return serve_file(http, file, attachment=True)
        if path == "/api/chat":
            record = workspace.get(query.get("record", [""])[0])
            return respond(http, {"messages": workspace.messages(record["id"]), "chatAvailable": chat_available})
        if path == "/api/file":
            file = workspace.attachment(query.get("record", [""])[0], query.get("path", [""])[0])
            return serve_file(http, file, attachment=True)
        respond(http, {"error": "This page could not be found."}, 404)

    def post(http, path):
        if path == "/api/requests":
            data = read_body(http, {"ticker"})
            return respond(http, {"record": workspace.create(data.get("ticker"))}, HTTPStatus.CREATED)
        if path == "/api/dispatch":
            data = read_body(http, {"record"})
            record, message = workspace.dispatch(data.get("record"))
            return respond(http, {"record": record, "message": message})
        if path == "/api/stages":
            data = read_body(http, {"record", "stage", "action", "revision", "comment", "customization", "selections"})
            workflow = stage_workflow().update(
                data.get("record"), data.get("stage"), data.get("action"), data.get("revision"),
                comment=data.get("comment", ""), customization=data.get("customization"),
                selections=data.get("selections"),
            )
            return respond(http, workflow)
        if path == "/api/stages/dispatch":
            data = read_body(http, {"record", "stage", "job"})
            return respond(http, dispatch_stage(workspace, stage_workflow(), data.get("record"), data.get("stage"), data.get("job")))
        if path == "/api/chat":
            data = read_body(http, {"record", "message", "use_agent"})
            return respond(http, chat_turn(workspace, data.get("record"), data.get("message"),
                                           data.get("use_agent", False), chat_available))
        respond(http, {"error": "This page could not be found."}, 404)

    def dispatch(http, path, query):
        try:
            if not local_origin(http):
                return respond(http, {"error": "Open the app at its local address."}, 403)
            if http.command == "GET":
                return get(http, path, query)
            if http.command == "POST":
                return post(http, path)
            http.send_error(HTTPStatus.NOT_IMPLEMENTED)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except KeyError as exc:
            respond(http, {"error": exc.args[0]}, 404)
        except (UnicodeError, ValueError) as exc:
            respond(http, {"error": str(exc)}, 400)
        except Conflict as exc:
            respond(http, {"error": str(exc)}, 409)
        except RuntimeError as exc:
            respond(http, {"error": str(exc)}, 503)
        except Exception as exc:
            print(f"Request failed ({type(exc).__name__}).", file=sys.stderr, flush=True)
            respond(http, {"error": "The local workspace could not complete this request."}, 500)

    return dispatch


class Handler(BaseHTTPRequestHandler):
    server_version = "EvaluationTool"
    timeout = 30

    def log_message(self, fmt, *args):
        # Research details and query strings stay out of access logs.
        pass

    def handle_request(self):
        try:
            target = urlsplit(self.path)
        except ValueError as exc:
            return respond(self, {"error": str(exc)}, 400)
        self.server.routes(self, target.path, parse_qs(target.query))

    do_GET = do_POST = handle_request


class LocalServer(ThreadingHTTPServer):
    def __init__(self, port, workspace):
        super().__init__(("127.0.0.1", port), Handler)
        self.routes = routes_for(workspace)
