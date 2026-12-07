"""Compose the research apps on one loopback origin. Each app owns its routes and data."""

import hashlib
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .features.dashboard.domain.server import routes_for as dashboard_routes
from .features.dashboard.domain.store import Store, default_db_path
from .features.hub.domain.library import Library, default_library_path
from .features.hub.domain.server import routes_for as hub_routes
from .features.valuation.domain.server import routes_for as valuation_routes
from .features.valuation.domain.workspace import Workspace
from .features.portfolio.domain.server import routes_for as portfolio_routes
from .features.trading.domain.server import routes_for as trading_routes
from .paths import DATA, FRONTEND


NAV_CSS = FRONTEND / "src/shared/navigation.css"
NAV_MARKER = "<!-- workspace-navigation -->"
POLICY = "default-src 'none'; style-src 'self'; base-uri 'none'; frame-ancestors 'none'"


@dataclass(frozen=True)
class Stores:
    board: Path
    library: Path
    valuation: Path

    @classmethod
    def defaults(cls):
        # Relative overrides follow the working directory of each original launcher.
        return cls(DATA / "dashboard" / default_db_path(),
                   DATA / "hub" / default_library_path(),
                   DATA / "valuation")

    def status(self):
        # Identify this combination of stores without publishing filesystem paths.
        paths = [str(path.resolve()) for path in (self.board, self.library, self.valuation)]
        key = hashlib.sha256(json.dumps(paths).encode()).hexdigest()
        return {"application": "Research Workspace", "workspace": key}


@dataclass(frozen=True)
class Section:
    label: str
    handle: Callable[[BaseHTTPRequestHandler, str, dict[str, list[str]]], None]


def sections_for(board, library, valuation, *, portfolio_data_path=None, trading_data_dir=None):
    render = WorkspaceHandler.workspace_page
    return {
        "dashboard": Section("Dashboard", dashboard_routes(board, render_page=render)),
        "hub": Section("Information Hub", hub_routes(library, render_page=render)),
        "valuation": Section("Valuation Desk", valuation_routes(valuation, render_page=render)),
        "portfolio": Section("Portfolio", portfolio_routes(render_page=render, data_path=portfolio_data_path)),
        "trading": Section("Trading Coach", trading_routes(render_page=render, data_dir=trading_data_dir)),
    }


class WorkspaceServer(ThreadingHTTPServer):
    def __init__(self, port, stores, *, codex_thread=None):
        # Reserve the port before opening any stores or starting the board timer.
        super().__init__(("127.0.0.1", port), WorkspaceHandler)
        try:
            self.board = Store(stores.board)
            self.status = stores.status()
            self.sections = sections_for(
                self.board, Library(stores.library), Workspace(stores.valuation, codex_thread)
            )
        except BaseException:
            self.server_close()
            raise


class WorkspaceHandler(BaseHTTPRequestHandler):
    server_version = "ResearchWorkspace"
    timeout = 30

    def log_message(self, fmt, *args):
        # Record IDs, search terms and local filenames can appear in request targets.
        pass

    def send_bytes(self, status, body, content_type, *, policy=POLICY, location=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", policy)
        if location is not None:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, status, payload):
        self.send_bytes(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

    def workspace_page(self, file_path, *, policy):
        """Add workspace navigation to an app-owned UI template."""
        links = []
        for slug, section in self.server.sections.items():
            current = ' aria-current="true"' if slug == self.section else ""
            links.append(f'<a href="/{slug}/"{current}>{escape(section.label)}</a>')
        navigation = (
            '<nav class="workspace-switcher" aria-label="Workspace sections">'
            '<span class="workspace-name">Cohilo</span>'
            + "".join(links) + "</nav>"
        )
        template = file_path.read_text(encoding="utf-8")
        if NAV_MARKER not in template:
            raise ValueError(f"Missing workspace navigation marker in {file_path.name}")
        page = template.replace("</head>", '<link rel="stylesheet" href="/navigation.css">\n</head>', 1)
        page = page.replace(NAV_MARKER, navigation, 1)
        self.send_bytes(200, page.encode("utf-8"), "text/html; charset=utf-8", policy=policy)

    def dispatch(self):
        port = self.server.server_port
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"} or (
            origin is not None and origin != "http://" + host
        ):
            return self.json(403, {"error": "Open the workspace at its local address."})

        try:
            target = urlsplit(self.path)
        except ValueError:
            return self.json(400, {"error": "Invalid local request path."})
        if target.scheme or target.netloc or not target.path.startswith("/"):
            return self.json(400, {"error": "Invalid local request path."})
        slug, slash, remaining = target.path[1:].partition("/")
        section = self.server.sections.get(slug)
        if self.command in {"GET", "HEAD"}:
            if target.path == "/api/status":
                return self.json(200, self.server.status)
            if target.path == "/navigation.css":
                return self.send_bytes(200, NAV_CSS.read_bytes(), "text/css; charset=utf-8")
            if target.path == "/" or (section is not None and not slash):
                location = "/" + (slug or "dashboard") + "/"
                if target.query:
                    location += "?" + target.query
                return self.send_bytes(308, b"", "text/plain", location=location)
        if section is None or not slash:
            return self.json(404, {"error": "Unknown workspace page."})
        self.section = slug
        section.handle(self, "/" + remaining, parse_qs(target.query))

    def handle_http(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception as exc:
            print(f"Workspace request failed ({type(exc).__name__}).", file=sys.stderr, flush=True)
            self.json(500, {"error": "The workspace could not complete the request."})

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = handle_http
