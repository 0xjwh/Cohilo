"""Common request boundary for browser pages, APIs and private files."""

import base64
import hmac
import json
import math
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .features.dashboard.domain.server import BODY_LIMITS
from .agent_archives import MAX_ARCHIVE_BYTES
from .features.hub.domain.contracts import unique_keys
from .features.hub.domain.server import MAX_BYTES
from .features.trading.domain.server import MAX_BODY


PAGE_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
               "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
               "object-src 'none'; base-uri 'none'; form-action 'self'")


def finite_float(text):
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def body_limit(path):
    if path.startswith("/internal/agent-jobs/") and path.endswith("/result"):
        return ((MAX_ARCHIVE_BYTES + 2) // 3) * 4 + 4096
    if path.startswith("/hub/api/"):
        return MAX_BYTES
    if path.startswith("/dashboard/api/"):
        return BODY_LIMITS.get(path.removeprefix("/dashboard"), 4096)
    if path.startswith("/trading/api/"):
        return MAX_BODY
    if path == "/portfolio/api/draft":
        return 1024 * 1024
    return 32768


class BrowserPolicy:
    def __init__(self, app, settings):
        self.app = app
        self.origin = settings.origin
        self.host = urlsplit(self.origin).netloc.lower()
        self.credentials = None
        self.runner_token = settings.runner_token
        if settings.password and not settings.local_development:
            self.credentials = b"Basic " + base64.b64encode(f"{settings.username}:{settings.password}".encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        path = scope["path"]

        async def secure_send(message):
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out.setdefault("Content-Security-Policy", PAGE_POLICY)
                out.setdefault("Cache-Control", "no-store")
                out["X-Content-Type-Options"] = "nosniff"
                out["Referrer-Policy"] = "no-referrer"
                out["X-Frame-Options"] = "DENY"
            await send(message)

        async def reject(status, error, extra=None):
            await JSONResponse({"error": error}, status_code=status, headers=extra)(scope, receive, secure_send)

        if path in {"/health/live", "/health/ready"} and scope["method"] == "GET":
            return await self.app(scope, receive, secure_send)
        internal = path.startswith("/internal/agent-jobs/")
        worker_authorized = bool(internal and self.runner_token and hmac.compare_digest(
            headers.get("authorization", "").encode(), ("Bearer " + self.runner_token).encode()))
        peer = (scope.get("client") or ("", 0))[0]
        host = headers.get("host", "").lower()
        local_worker = worker_authorized and peer in {"127.0.0.1", "::1"} and host in {
            "127.0.0.1:8790", "localhost:8790", "[::1]:8790"}
        if internal and not worker_authorized:
            return await reject(401, "A worker credential is required.")
        if host != self.host and not local_worker:
            return await reject(403, "Use the configured workspace address.")
        if not internal and self.credentials and not hmac.compare_digest(headers.get("authorization", "").encode(), self.credentials):
            return await reject(401, "Sign in to the workspace.", {"WWW-Authenticate": 'Basic realm="Cohilo"'})
        if headers.get("origin", self.origin) != self.origin or (
            headers.get("sec-fetch-site") == "cross-site" and
            ("/api/" in path or scope["method"] not in {"GET", "HEAD"})
        ):
            return await reject(403, "Use the workspace origin for this request.")

        if scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, secure_send)
        if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return await reject(415, "Send application/json.")
        limit = body_limit(path)
        length = headers.get("content-length")
        if length is not None:
            if not length.isascii() or not length.isdecimal() or len(length) > 20:
                return await reject(400, "Invalid Content-Length.")
            if int(length) > limit:
                return await reject(413, "Request body exceeds this operation's size limit.")
        payload = bytearray()
        while True:
            chunk = await receive()
            if chunk["type"] == "http.disconnect":
                return
            data = chunk.get("body", b"")
            if len(payload) + len(data) > limit:
                return await reject(413, "Request body exceeds this operation's size limit.")
            payload.extend(data)
            if not chunk.get("more_body"):
                break
        try:
            decoded = json.loads(payload, object_pairs_hook=unique_keys, parse_constant=finite_float,
                                 parse_float=finite_float)
            if not isinstance(decoded, dict):
                raise ValueError("Expected object")
        except (ValueError, RecursionError):
            return await reject(400, "Send a JSON object with unique keys and finite numbers.")

        async def replay():
            nonlocal payload
            if payload is not None:
                body, payload = bytes(payload), None
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, secure_send)
