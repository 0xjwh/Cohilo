"""Public Coinbase daily candles, acquired only by an explicit refresh.

Original responses are retained by SHA-256 beside normalized caches. No account,
credentials or trading endpoints are used. Chart data describes Coinbase's venue,
not the venue on which a journaled trade necessarily executed.
"""

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

from . import DEFAULT_DATA_DIR


DOCUMENTATION = "https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles"
ORIGIN = "https://api.exchange.coinbase.com"
MAX_BYTES = 2 * 1024 * 1024
_KNOWN_BARE_SYMBOLS = {"BTC", "ETH", "SOL", "ADA", "DOGE", "XRP", "LTC", "BCH", "AVAX", "LINK", "DOT", "ATOM"}


def _symbol(raw):
    symbol = str(raw or "").strip().upper().replace("/", "-")
    if symbol in _KNOWN_BARE_SYMBOLS:
        symbol += "-USD"
    if not re.fullmatch(r"[A-Z0-9]{2,12}-(USD|EUR|GBP|USDC|USDT|BTC)", symbol):
        raise ValueError("The current chart source supports Coinbase crypto pairs such as BTC/USD. A stock-price source is not connected.")
    return symbol


def _day(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Add {label} to load the chart.")
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise ValueError(f"{label.capitalize()} must start with a valid YYYY-MM-DD date.") from exc


def _window(trade, before_days, after_days):
    for name, value in (("before_days", before_days), ("after_days", after_days)):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 90:
            raise ValueError(f"{name} must be an integer between 0 and 90.")
    start = _day(trade.get("entry_time"), "an entry date")
    today = datetime.now(timezone.utc).date()
    closed = trade.get("status") == "closed" or bool(trade.get("exit_time"))
    end = _day(trade.get("exit_time"), "an exit date") if closed else today
    if end < start:
        raise ValueError("The exit date is before the entry date.")
    requested_end = end + timedelta(days=after_days)
    start -= timedelta(days=before_days)
    end = min(requested_end, today)
    if start > today:
        raise ValueError("The entry is in the future; historical prices are not available yet.")
    # One Coinbase request is capped at 300 candles, including an inclusive endpoint.
    if (end - start).days > 298:
        raise ValueError("This chart window exceeds 299 daily bars. Use a more recent entry or a shorter window.")
    return start, end, requested_end


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


class FileChartCache:
    def __init__(self, directory):
        self.directory = Path(directory) / "market-cache"

    @contextmanager
    def transaction(self, key, refresh):
        yield self

    def read_attempt(self, key):
        return json.loads((self.directory / (key + ".json")).read_text(encoding="utf-8"))

    def read_evidence(self, digest):
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid saved evidence hash.")
        return (self.directory / (digest + ".raw.json")).read_bytes()

    def save_attempt(self, key, attempt, raw):
        if raw is not None:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.directory / (attempt["raw_sha256"] + ".raw.json")
            if not path.exists():
                path.write_bytes(raw)
        _write_json(self.directory / (key + ".json"), attempt)


def _normalize(payload, start, end):
    if not isinstance(payload, list):
        raise ValueError("Coinbase did not return a candle array.")
    bars = {}
    for row in payload:
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError("Coinbase returned an unexpected candle shape.")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in row):
            raise ValueError("Coinbase returned a nonnumeric or nonfinite candle.")
        timestamp, low, high, opening, closing, volume = row
        if timestamp % 86400 != 0 or timestamp < 0:
            raise ValueError("Coinbase returned an unexpected daily candle timestamp.")
        candle_day = datetime.fromtimestamp(timestamp, timezone.utc).date()
        if min(low, high, opening, closing) <= 0 or volume < 0 or low > min(opening, closing) or high < max(opening, closing):
            raise ValueError("Coinbase returned inconsistent candle prices.")
        if start <= candle_day <= end:
            key = candle_day.isoformat()
            item = dict(time=key, open=opening, high=high, low=low, close=closing, volume=volume)
            if key in bars and bars[key] != item:
                raise ValueError("Coinbase returned conflicting candles for one day.")
            bars[key] = item
    return [bars[key] for key in sorted(bars)]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "Unexpected chart-source redirect", headers, fp)


def _fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "TradingCoach/1.0", "Accept": "application/json"})
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=15) as response:
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("The candle response exceeded the size limit.")
        return raw


def get_chart(trade, before_days=7, after_days=7, *, data_dir=None, refresh=False, cache=None):
    """Return saved candles; only ``refresh=True`` may perform a public request.

    Callers must bind data_dir server-side. No request-supplied path or URL is used.
    Exact same-day success/error requests are reused even on repeated refresh.
    """
    result = {"status": "unavailable", "bars": [], "source": None, "window": None, "issues": []}
    try:
        symbol = _symbol(trade.get("symbol") or trade.get("ticker"))
        start, end, requested_end = _window(trade, before_days, after_days)
    except ValueError as exc:
        result["issues"].append(str(exc))
        return result
    result["window"] = {"start": start.isoformat(), "end": end.isoformat(), "requested_end": requested_end.isoformat()}
    query = urllib.parse.urlencode({"granularity": 86400, "start": start.isoformat() + "T00:00:00Z", "end": (end + timedelta(days=1)).isoformat() + "T00:00:00Z"})
    url = f"{ORIGIN}/products/{symbol}/candles?{query}"
    key = hashlib.sha256(url.encode()).hexdigest()
    cache = cache if cache is not None else FileChartCache(DEFAULT_DATA_DIR if data_dir is None else data_dir)
    with cache.transaction(key, refresh) as storage:
        now = datetime.now(timezone.utc)
        cached, cache_issue = _chart_attempt(storage, key, url, symbol, start, end, now, refresh)
    if cached is None:
        result["issues"].append(cache_issue or "No saved prices for this window. Choose Refresh prices to request public daily candles.")
        return result
    result["source"] = {
        "provider": "Coinbase Exchange", "symbol": symbol, "url": url,
        "documentation_url": DOCUMENTATION, "retrieved_at": cached.get("retrieved_at"),
        "currency": symbol.rsplit("-", 1)[1], "timezone": "UTC", "interval": "1d",
        "sha256": cached.get("raw_sha256"), "venue": "Coinbase Exchange",
    }
    if cached.get("error"):
        result["issues"].append(cached["error"])
        return result
    result["bars"] = cached.get("bars", [])
    result["status"] = "ready" if result["bars"] else "unavailable"
    result["issues"].append("Daily candles are UTC and describe Coinbase prices. The trading venue and exact execution timezone are not established by this chart.")
    observed = {bar["time"] for bar in result["bars"]}
    missing = [(start + timedelta(days=i)).isoformat() for i in range((end-start).days + 1) if (start + timedelta(days=i)).isoformat() not in observed]
    if missing:
        result["issues"].append("Missing daily candles: " + ", ".join(missing) + ".")
    if requested_end > end:
        result["issues"].append("Prices after today are not available; the after-trade window extends only to today.")
    if end == now.date():
        result["issues"].append("Today's daily candle is incomplete and may change.")
    return result


def _chart_attempt(cache, key, url, symbol, start, end, now, refresh):
    cached = None
    cache_issue = None
    try:
        cached = cache.read_attempt(key)
        if cached.get("url") != url:
            raise ValueError("Cached chart request identity does not match.")
        if cached.get("raw_sha256"):
            evidence = cache.read_evidence(cached["raw_sha256"])
            if hashlib.sha256(evidence).hexdigest() != cached["raw_sha256"]:
                raise ValueError("Cached chart evidence hash does not match.")
            # Invalid upstream payloads remain saved errors. Revalidating their
            # malformed body here would erase the error and repeat its request.
            if not cached.get("error"):
                cached["bars"] = _normalize(json.loads(evidence), start, end)
    except FileNotFoundError:
        if cached is not None:
            cached = None
            cache_issue = "The cached chart evidence is missing. Refresh the chart to recover it."
    except (OSError, ValueError, TypeError, KeyError):
        cached = None
        cache_issue = "The cached chart evidence could not be verified. Refresh the chart to recover it."

    if refresh and (cached is None or cached.get("retrieved_at", "")[:10] != now.date().isoformat()):
        attempt = {"url": url, "symbol": symbol, "retrieved_at": now.isoformat(), "bars": [], "error": None}
        raw = None
        try:
            raw = _fetch(url)
            digest = hashlib.sha256(raw).hexdigest()
            attempt["raw_sha256"] = digest
            attempt["bars"] = _normalize(json.loads(raw), start, end)
            if not attempt["bars"]:
                attempt["error"] = "Coinbase returned no daily candles in this window."
        except (OSError, ValueError, urllib.error.URLError) as exc:
            attempt["error"] = f"Public chart request failed: {type(exc).__name__}: {exc}"
        cache.save_attempt(key, attempt, raw)
        cached = attempt
        cache_issue = None
    return cached, cache_issue
