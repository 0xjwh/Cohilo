"""Local board API and due-watch scheduler."""
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from research_workspace.paths import FRONTEND

from .engine import ConfigurationConflict, ValidationError, check_fields, configurations, refresh, save_configuration
from .proposal import propose
from .store import clock, stamp

WEB = FRONTEND / "src/features/dashboard/web"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/configurations": ("configurations.html", "text/html"),
    "/board.css": ("board.css", "text/css"),
    "/configurations.css": ("configurations.css", "text/css"),
    "/api.js": ("api.js", "application/javascript"),
    "/board.js": ("board.js", "application/javascript"),
    "/configurations.js": ("configurations.js", "application/javascript"),
}
POLICY = ("default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
          "base-uri 'none'; style-src 'self' 'unsafe-inline'")
BODY_LIMITS = {"/api/configurations/save": 1024 * 1024, "/api/configurations/propose": 16384}


def refresh_many(store, keys, due_only=False):
    def run(key):
        try:
            return refresh(store, key, due_only)
        except (KeyError, ValueError) as exc:
            return {"id": key, "status": "error", "issues": [str(exc)]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(run, keys))


def tick(store):
    now = stamp(clock())
    store.check_calendar()
    keys = [m["id"] for m in store.board()["monitors"] if m["next_due"] and m["next_due"] <= now]
    results = refresh_many(store, keys, True) if keys else []
    store.check_calendar()
    return results


def worker(store, stop):
    while not stop.is_set():
        try:
            tick(store)
        except Exception as exc:
            print(f"Dashboard timer failed: {exc}", file=sys.stderr, flush=True)
        stop.wait(15)


def reply(http, status, body, media="application/json", location=None):
    if media == "application/json":
        body = json.dumps(body, ensure_ascii=False).encode("utf-8")
    http.send_response(status)
    http.send_header("Content-Type", media + "; charset=utf-8")
    http.send_header("Content-Length", str(len(body)))
    http.send_header("X-Content-Type-Options", "nosniff")
    http.send_header("Cache-Control", "no-store")
    http.send_header("Referrer-Policy", "no-referrer")
    http.send_header("Content-Security-Policy", POLICY)
    if location is not None:
        http.send_header("Location", location)
    http.end_headers()
    http.wfile.write(body)


def read_route(store, http, path, query, render_page):
    if path == "/configurations/":
        suffix = "?" + urlencode(query, doseq=True) if query else ""
        return reply(http, 308, b"", "text/plain", location="../configurations" + suffix)
    if path in ASSETS:
        filename, mime = ASSETS[path]
        file = WEB / filename
        if mime == "text/html" and render_page is not None:
            return render_page(http, file, policy=POLICY)
        return reply(http, 200, file.read_bytes(), mime)
    if path == "/api/board":
        store.check_calendar()
        return reply(http, 200, store.board())
    if path == "/api/configurations":
        return reply(http, 200, {"configurations": configurations(store)})
    key = query.get("id", [""])[0]
    if path == "/api/changes":
        return reply(http, 200, {"changes": store.changes(key)})
    if path == "/api/history":
        return reply(http, 200, {"history": store.history(key)})
    return reply(http, 404, {"error": "Unknown path"})


def write_route(store, http, path):
    origin = http.headers.get("Origin")
    if origin is not None and origin != "http://" + http.headers["Host"]:
        return reply(http, 403, {"error": "Cross-origin writes are unavailable"})
    if http.headers.get_content_type() != "application/json":
        return reply(http, 415, {"error": "Use application/json"})
    length = int(http.headers.get("Content-Length", "0"))
    if not 0 < length <= BODY_LIMITS.get(path, 4096):
        raise ValueError("Invalid request body size")
    data = json.loads(http.rfile.read(length))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")

    if path == "/api/configurations/propose":
        check_fields(data, {"url", "intent"})
        return reply(http, 200, propose(data.get("url"), data.get("intent")))
    if path == "/api/configurations/save":
        check_fields(data, {"definition", "id", "revision"})
        key, revision = data.get("id"), data.get("revision")
        if "id" in data and (not isinstance(key, str) or not key):
            raise ValueError("An existing configuration needs its monitor ID")
        if "revision" in data and (not key or not isinstance(revision, str) or not revision):
            raise ValueError("An edit needs its monitor ID and a nonempty revision")
        monitor = save_configuration(store, data.get("definition"), key=key, revision=revision)
        return reply(http, 200 if key else 201, {"monitor": monitor})
    if path == "/api/refresh":
        if set(data) - {"id"}:
            raise ValueError("Expected an id or an empty object")
        keys = [store.get(data["id"])["id"]] if "id" in data else [m["id"] for m in store.board()["monitors"]]
        results = refresh_many(store, keys)
        store.check_calendar()
        return reply(http, 200, {"results": results})
    if path == "/api/move":
        return reply(http, 200, store.move(data["id"], data["x"], data["y"]))
    if path == "/api/read":
        return reply(http, 200, store.read_notice(data["id"]))
    return reply(http, 404, {"error": "Unknown path"})


def routes_for(store, *, render_page=None):
    """Bind the board's HTTP routes to a store for either local server."""
    def dispatch(http, path, query):
        port = http.server.server_port
        if http.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return reply(http, 403, {"error": "Open the dashboard on its loopback address"})
        try:
            if http.command == "GET":
                return read_route(store, http, path, query, render_page)
            if http.command == "POST":
                return write_route(store, http, path)
            http.send_error(501, "Unsupported method")
        except ConfigurationConflict as exc:
            reply(http, 409, {"error": str(exc)})
        except ValidationError as exc:
            reply(http, 422, {"error": str(exc), "checks": exc.checks})
        except KeyError as exc:
            reply(http, 404, {"error": str(exc)})
        except (ValueError, TypeError) as exc:
            reply(http, 400, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass

    return dispatch


def handler_for(store):
    routes = routes_for(store)

    class Handler(BaseHTTPRequestHandler):
        def dispatch(self):
            target = urlsplit(self.path)
            routes(self, target.path, parse_qs(target.query))

        do_GET = do_POST = dispatch

    return Handler


@contextmanager
def running_scheduler(store):
    """Run due-watch checks for the lifetime of the serving application."""
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(store, stop), name="dashboard-timer", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def serve(store, port):
    with ThreadingHTTPServer(("127.0.0.1", port), handler_for(store)) as server, running_scheduler(store):
        print(f"Dashboard listening at http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
