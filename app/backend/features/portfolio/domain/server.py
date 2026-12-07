"""Read-only routes for the portfolio section of Cohilo."""

import json
from pathlib import Path

from research_workspace.paths import DATA, FRONTEND

STATIC = FRONTEND / "src/features/portfolio/web"
DEFAULT_DATA_PATH = DATA / "portfolio" / "snapshot.json"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/model.mjs": ("model.mjs", "text/javascript; charset=utf-8"),
}
PAGE_POLICY = (
    "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


def respond(http, status, body, content_type, *, allow=None):
    http.send_response(status)
    http.send_header("Content-Type", content_type)
    http.send_header("Content-Length", str(len(body)))
    http.send_header("Cache-Control", "no-store")
    http.send_header("X-Content-Type-Options", "nosniff")
    http.send_header("X-Frame-Options", "DENY")
    http.send_header("Referrer-Policy", "no-referrer")
    http.send_header("Content-Security-Policy", PAGE_POLICY)
    if allow is not None:
        http.send_header("Allow", allow)
    http.end_headers()
    if http.command != "HEAD":
        http.wfile.write(body)


def json_response(http, status, payload, *, allow=None):
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    respond(http, status, body, "application/json; charset=utf-8", allow=allow)


def local_origin(http, *, document_navigation=False):
    port = http.server.server_port
    host = http.headers.get("Host", "").lower()
    origin = http.headers.get("Origin")
    return (
        host in {f"localhost:{port}", f"127.0.0.1:{port}"}
        and (origin is None or origin == "http://" + host)
        and (
            http.headers.get("Sec-Fetch-Site") != "cross-site"
            or (
                document_navigation
                and http.headers.get("Sec-Fetch-Mode") == "navigate"
                and http.headers.get("Sec-Fetch-Dest") == "document"
            )
        )
    )


def _invalid_constant(value):
    raise ValueError(f"Invalid JSON number: {value}")


def empty_snapshot():
    return {
        "status": "empty", "source": None, "groups": [],
        "issues": [{
            "id": "no-source", "title": "No portfolio snapshot saved",
            "detail": "Add a workbook snapshot to view your portfolio.",
        }],
    }


def read_snapshot(data_path):
    """Read the configured snapshot verbatim in meaning, without financial calculations."""
    try:
        with data_path.open("rb") as source:
            content = source.read(MAX_SNAPSHOT_BYTES + 1)
    except FileNotFoundError:
        return empty_snapshot()
    if len(content) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Portfolio snapshot is too large.")
    payload = json.loads(content, parse_constant=_invalid_constant)
    if not isinstance(payload, dict):
        raise ValueError("Portfolio snapshot must be a JSON object.")
    return payload


def routes_for(*, render_page=None, data_path=None):
    """Bind one trusted snapshot path; request paths never select local files."""
    snapshot_path = Path(data_path) if data_path is not None else DEFAULT_DATA_PATH

    def dispatch(http, path, query):
        # A link may open the static entry page; cross-site data reads stay denied.
        if not local_origin(http, document_navigation=path == "/" and http.command in {"GET", "HEAD"}):
            return json_response(http, 403, {"error": "Open the portfolio at its local address."})
        if http.command not in {"GET", "HEAD"}:
            return json_response(
                http, 405, {"error": "The portfolio is read-only."}, allow="GET, HEAD"
            )
        if path in ASSETS:
            filename, content_type = ASSETS[path]
            asset = STATIC / filename
            try:
                if path == "/" and render_page is not None:
                    return render_page(http, asset, policy=PAGE_POLICY)
                return respond(http, 200, asset.read_bytes(), content_type)
            except FileNotFoundError:
                return json_response(http, 404, {"error": "This portfolio page could not be found."})
        if path == "/api/portfolio":
            try:
                return json_response(http, 200, read_snapshot(snapshot_path))
            except (OSError, ValueError, UnicodeError):
                return json_response(http, 500, {"error": "The saved portfolio snapshot could not be read."})
        return json_response(http, 404, {"error": "This portfolio page could not be found."})

    return dispatch
