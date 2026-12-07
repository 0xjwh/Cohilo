"""Loopback HTTP routes for journal state, setup checks, charts and agent reviews."""

import json

from research_workspace.paths import FRONTEND

from .coaching import agent_available, agent_review
from .model import ConflictError, ValidationError
from .store import Store


STATIC = FRONTEND / "src/features/trading/web"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"), "/styles.css": ("styles.css", "text/css; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8")}
PAGE_POLICY = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
MAX_BODY = 128 * 1024


def respond(http, status, body, content_type, allow=None):
    http.send_response(status)
    for key, value in {"Content-Type": content_type, "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Content-Security-Policy": PAGE_POLICY}.items():
        http.send_header(key, value)
    if allow:
        http.send_header("Allow", allow)
    http.end_headers()
    if http.command != "HEAD":
        http.wfile.write(body)


def json_response(http, status, payload, allow=None):
    respond(http, status, json.dumps(payload, ensure_ascii=False, allow_nan=False).encode(), "application/json; charset=utf-8", allow)


def local_origin(http):
    host = http.headers.get("Host", "").lower()
    origin = http.headers.get("Origin")
    port = http.server.server_port
    return host in {f"127.0.0.1:{port}", f"localhost:{port}"} and (origin is None or origin == "http://" + host) and http.headers.get("Sec-Fetch-Site") != "cross-site"


def request_json(http):
    if http.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise TypeError("Use application/json for this request.")
    if http.headers.get("Transfer-Encoding"):
        raise ValidationError("Chunked requests are not supported.")
    try:
        length = int(http.headers.get("Content-Length", "0"))
    except ValueError as exc:
        raise ValidationError("Invalid request length.") from exc
    if not 0 < length <= MAX_BODY:
        raise ValidationError("Request must contain JSON and be at most 128 KB.")
    try:
        payload = json.loads(http.rfile.read(length), parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Invalid JSON number")))
    except (ValueError, UnicodeError) as exc:
        raise ValidationError("Request is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValidationError("Request must be an object.")
    return payload


def routes_for(*, render_page=None, data_dir=None, store=None):
    store = Store(data_dir) if store is None else store

    def dispatch(http, path, query):
        if not local_origin(http):
            return json_response(http, 403, {"error": "Open Trading Coach at its local workspace address."})
        try:
            if path in ASSETS and http.command in {"GET", "HEAD"}:
                filename, content_type = ASSETS[path]
                if path == "/" and render_page:
                    return render_page(http, STATIC / filename, policy=PAGE_POLICY)
                return respond(http, 200, (STATIC / filename).read_bytes(), content_type)
            if http.command in {"GET", "HEAD"}:
                if path == "/api/state":
                    payload = store.state()
                    payload["agent_available"] = agent_available()
                    return json_response(http, 200, payload)
                if path == "/api/chart":
                    trade, rules = store.get((query.get("id") or [None])[0])
                    before = int((query.get("before_days") or [rules["chart_context_days"]])[0])
                    after = int((query.get("after_days") or [rules["chart_context_days"]])[0])
                    return json_response(http, 200, store.get_chart(trade, before, after))
                return json_response(http, 404, {"error": "Page not found."})
            if http.command != "POST":
                return json_response(http, 405, {"error": "Use GET or POST for this route."}, "GET, HEAD, POST")
            if path not in {"/api/trades", "/api/rules", "/api/preview", "/api/analyze", "/api/agent-review", "/api/chart", "/api/chart/refresh"}:
                return json_response(http, 404, {"error": "Page not found."})
            payload = request_json(http)
            if path == "/api/trades":
                return json_response(http, 200, {"trade": store.save_trade(payload.get("trade"), payload.get("revision"))})
            if path == "/api/rules":
                return json_response(http, 200, {"rules": store.save_rules(payload.get("rules"), payload.get("revision"))})
            if path == "/api/preview":
                trade = store.preview(payload.get("trade"), payload.get("mode"))
                return json_response(http, 200, {"trade": trade, "analysis": trade["analysis"]})
            identifier = payload.get("id")
            if not isinstance(identifier, str):
                raise ValidationError("Choose a saved trade.")
            if path == "/api/analyze":
                trade = store.save_analysis(identifier, mode=payload.get("mode"))
                return json_response(http, 200, {"trade": trade, "analysis": trade["analysis"]})
            trade, rules = store.get(identifier)
            if path == "/api/agent-review":
                if payload.get("consent") is not True:
                    return json_response(http, 400, {"error": "Confirm that this trade and your rules may be sent to your signed-in Codex account for an agent review. The review will be saved locally."})
                review = agent_review(trade, rules, payload.get("mode"))
                updated = store.save_analysis(identifier, review=review)
                public_review = {key: value for key, value in review.items() if key != "evidence"}
                return json_response(http, 200, {"trade": updated, "review": public_review})
            return json_response(http, 200, store.get_chart(trade, payload.get("before_days", rules["chart_context_days"]), payload.get("after_days", rules["chart_context_days"]), refresh=True))
        except ConflictError as exc:
            return json_response(http, 409, {"error": str(exc)})
        except (ValidationError, ValueError) as exc:
            return json_response(http, 400, {"error": str(exc)})
        except KeyError:
            return json_response(http, 404, {"error": "Trade not found."})
        except TypeError as exc:
            return json_response(http, 415, {"error": str(exc)})
        except RuntimeError as exc:
            return json_response(http, 503, {"error": str(exc)})
        except (OSError, UnicodeError):
            return json_response(http, 500, {"error": "The local journal could not be read or saved."})

    return dispatch
