"""Public page acquisition and replayable, source-attributed HTML observations.

A source may override the monitor's literal anchor, pattern, unit, and
period_pattern. Regexes operate on one whitespace-normalized element. Capture
the value in (?P<value>...) or one unnamed group. A period pattern similarly
captures "period". Discovery saves a CSS ID or an absolute nth-of-type path.
"""
import codecs
import hashlib
import http.client
import ipaddress
import re
import socket
import ssl
from datetime import datetime, timezone
from functools import cached_property
from html.parser import HTMLParser
from itertools import takewhile
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit, urlunsplit


MAX_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 20
MAX_CONTEXT = 900
SAFE_ID = re.compile(r"[-_a-zA-Z][-_a-zA-Z0-9]*\Z")


def validate_url(url):
    """Validate and normalize an HTTP(S) URL without making a DNS request."""
    if not isinstance(url, str) or not url or len(url) > 4096:
        raise ValueError("Supply a public HTTP(S) URL.")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in url):
        raise ValueError("Invalid characters in URL.")
    parsed = urlsplit(url)
    host = parsed.hostname
    if parsed.scheme not in {"http", "https"} or not host or parsed.username is not None or parsed.password is not None:
        raise ValueError("Use a public HTTP(S) URL without credentials.")
    try:
        port = parsed.port
        hostname = host.rstrip(".").encode("idna").decode("ascii").lower()
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid source hostname or port.") from exc
    if port == 0 or "%" in hostname or hostname in {"localhost", "local"} or hostname.endswith((".localhost", ".local")):
        raise ValueError("Use a public source hostname.")
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        if "." not in hostname or not re.fullmatch(r"[a-z0-9.-]+", hostname):
            raise ValueError("Use a public source hostname.")
    else:
        if not _public_ip(ip):
            raise ValueError("Local, private and special-purpose addresses are unavailable.")
    netloc = "[" + hostname + "]" if ":" in hostname else hostname
    if port is not None:
        netloc += ":" + str(port)
    path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parsed.query, safe="/?%:@!$&'()*+,;=-._~[]")
    return urlunsplit((parsed.scheme, netloc, path, query, ""))


def _public_ip(address):
    # is_global alone includes multicast ranges on some Python releases.
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        return _public_ip(mapped)
    if address.version == 6:
        # Local translation and IPv4 relay addresses can reach another endpoint.
        if any(address in prefix for prefix in _TRANSLATION):
            return False
    return address.is_global and not (address.is_multicast or address.is_reserved or address.is_loopback or address.is_link_local)


_TRANSLATION = tuple(ipaddress.ip_network(net) for net in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32"))


def _resolved(host, port):
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not records or any(not _public_ip(ipaddress.ip_address(record[4][0])) for record in records):
        raise ValueError("Source DNS must resolve exclusively to public addresses.")
    return records


def _remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise ValueError("Source fetch timed out.")
    return seconds


def _connect(parsed, deadline):
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    records = _resolved(host, port)
    last_error = None
    for family, kind, proto, _, address in records:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(_remaining(deadline))
            # Connect to the already checked address; TLS still verifies host.
            sock.connect(address)
            if parsed.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            conn = http.client.HTTPConnection(host, port, timeout=_remaining(deadline))
            conn.sock = sock
            return conn
        except (OSError, ValueError) as exc:
            sock.close()
            last_error = exc
    raise ValueError(f"Could not connect to source: {last_error}")


def fetch_page(url):
    """Read one public HTML page. Recheck every redirect and bound the body."""
    return _fetch(url, allow_pdf=False)


def probe_document(url):
    """Verify a publisher-linked PDF header, or fetch HTML for content validation.

    For PDF, "kind" identifies a confirmed file signature. Only its header
    was read. HTML results include the complete bounded body and digest.
    """
    return _fetch(url, allow_pdf=True)


def _fetch(url, allow_pdf):
    effective = validate_url(url)
    seen = set()
    deadline = monotonic() + MAX_SECONDS
    try:
        for _ in range(6):
            if effective in seen:
                raise ValueError("Source redirected in a loop.")
            seen.add(effective)
            parsed = urlsplit(effective)
            conn = _connect(parsed, deadline)
            try:
                target = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
                conn.request("GET", target, headers={
                    "Host": parsed.netloc, "User-Agent": "Dashboard/1.0 (public-source monitor)",
                    "Accept": "text/html, application/xhtml+xml" + (", application/pdf, application/octet-stream" if allow_pdf else ""),
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                })
                with conn.getresponse() as response:
                    if response.status in {301, 302, 303, 307, 308}:
                        location = response.getheader("Location")
                        if not location:
                            raise ValueError("Source redirect had no location.")
                        effective = validate_url(urljoin(effective, location))
                        continue
                    if not 200 <= response.status < 300:
                        raise ValueError(f"Source returned HTTP {response.status}.")
                    media_type = response.headers.get_content_type().lower()
                    if response.getheader("Content-Encoding", "identity").lower() != "identity":
                        raise ValueError("Source returned unsupported compressed content.")
                    if allow_pdf and media_type in {"application/pdf", "application/x-pdf", "application/octet-stream", "binary/octet-stream"}:
                        _remaining(deadline)
                        signature = response.read(16)
                        if not re.match(br"%PDF-[12]\.[0-9]\b", signature):
                            raise ValueError("Linked document lacks a PDF file signature.")
                        return {"url": effective, "kind": "pdf", "media_type": media_type,
                                "fetched_at": datetime.now(timezone.utc).isoformat()}
                    if media_type not in {"text/html", "application/xhtml+xml"}:
                        raise ValueError("Source did not return a supported document type.")
                    body = bytearray()
                    while True:
                        _remaining(deadline)
                        chunk = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
                        if not chunk:
                            break
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            raise ValueError("Source HTML exceeded the 4 MiB limit.")
                    encoding = response.headers.get_content_charset()
                    if body.startswith(codecs.BOM_UTF8):
                        encoding = "utf-8-sig"
                    if not encoding:
                        meta = re.search(br'<meta\b[^>]*charset\s*=\s*["\']?([\w-]+)', body[:4096], re.I)
                        encoding = meta.group(1).decode("ascii") if meta else "utf-8"
                    try:
                        html = body.decode(encoding, errors="replace")
                    except LookupError as exc:
                        raise ValueError("Source returned an unknown character encoding.") from exc
                    if not html.strip():
                        raise ValueError("Source returned an empty HTML document.")
                    return {"url": effective, "kind": "html", "media_type": media_type,
                            "html": html, "fetched_at": datetime.now(timezone.utc).isoformat(),
                            "sha256": hashlib.sha256(body).hexdigest(), "raw": bytes(body)}
            finally:
                conn.close()
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(f"Could not read source: {exc}") from exc
    raise ValueError("Too many source redirects.")


class Node:
    def __init__(self, tag, attrs, parent, index):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.index = index
        self.parts = []
        self.children = []
        self.counts = {}
        self.hidden = bool(parent and parent.hidden) or tag in {"head", "script", "style", "template", "noscript", "svg"} or (
            "hidden" in self.attrs or (self.attrs.get("aria-hidden") or "").lower() == "true" or
            bool(re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", self.attrs.get("style") or "", re.I))
        )

    @cached_property
    def text(self):
        return " ".join(" ".join(part.text if isinstance(part, Node) else part for part in self.parts).split())

    @cached_property
    def selector(self):
        node_id = self.attrs.get("id") or ""
        if SAFE_ID.fullmatch(node_id):
            return "#" + node_id
        return (self.parent.selector + " > " if self.parent and self.parent.tag else "") + f"{self.tag}:nth-of-type({self.index})"


class _Tree(HTMLParser):
    void = set("area base br col embed hr img input link meta param source track wbr".split())
    # HTMLParser does not emit end tags for optional-end-tag HTML.
    auto_close = {"td": {"td", "th"}, "th": {"td", "th"}, "tr": {"tr"}, "li": {"li"}, "p": {"p"},
                  "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "option": {"option"}}
    boundaries = {"td": {"tr"}, "th": {"tr"}, "tr": {"table"}, "li": {"ul", "ol"},
                  "dt": {"dl"}, "dd": {"dl"}, "option": {"select"}}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = [Node("", [], None, 1)]
        self.nodes = []
        self.title_parts = []
        self.count = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.auto_close:
            for index in range(len(self.stack) - 1, 0, -1):
                ancestor = self.stack[index].tag
                if ancestor in self.boundaries.get(tag, ()):
                    break
                if ancestor in self.auto_close[tag]:
                    del self.stack[index:]
                    break
        parent = self.stack[-1]
        parent.counts[tag] = parent.counts.get(tag, 0) + 1
        node = Node(tag, attrs, parent, parent.counts[tag])
        self.count += 1
        if self.count > 90000 or len(self.stack) > 128:
            raise ValueError("Source HTML exceeds the parser's element or nesting limit.")
        if not node.hidden:
            self.nodes.append(node)
            parent.parts.append(node)
            parent.children.append(node)
        if tag not in self.void:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        node = self.stack[-1]
        if not node.hidden:
            node.parts.append(data)
        if node.tag == "title" and node.parent.tag in {"head", "html", ""}:
            self.title_parts.append(data)


def document_title(html):
    """Read the document's HTML head title separately from visible evidence."""
    parser = _Tree()
    parser.feed(html)
    parser.close()
    return " ".join(" ".join(parser.title_parts).split())


def _document_content(html):
    parser = _Tree()
    parser.feed(html)
    parser.close()
    total_size = 0
    for node in reversed(parser.nodes):
        node.text_size = sum(part.text_size if isinstance(part, Node) else len(part) for part in node.parts)
        total_size += node.text_size
        if total_size > 48 * 1024 * 1024:
            raise ValueError("Source text exceeds the parser's nested text limit.")
    return parser.nodes, " ".join(" ".join(parser.title_parts).split())


def document_nodes(html):
    return _document_content(html)[0]


def _ancestors(node):
    while node.parent and node.parent.tag:
        node = node.parent
        yield node


def links_from_page(page):
    """Return visible links, their resolved URL and their nearest local context."""
    nodes = document_nodes(page["html"])
    links = []
    for node in nodes:
        if node.tag != "a" or not node.attrs.get("href") or node.attrs["href"].startswith("#"):
            continue
        try:
            url = validate_url(urljoin(page["url"], node.attrs["href"]))
        except ValueError:
            continue
        text = node.text or node.attrs.get("aria-label") or node.attrs.get("title") or ""
        if not text:
            text = " ".join(c.attrs["alt"] for c in node.children if c.tag == "img" and c.attrs.get("alt"))
        context = text
        for parent in takewhile(lambda n: n.tag not in {"body", "html", "main", "table", "ul", "ol"}, _ancestors(node)):
            if len(parent.text) > 640:
                break
            if any(c.tag in {"table", "ul", "ol", "article", "li", "tr"} for c in parent.children):
                break
            if parent.tag in {"div", "section"} and sum(c.tag in {"div", "p", "section"} for c in parent.children) >= 2:
                # Adjacent sections may describe different periods. Never concatenate those cards.
                break
            if parent.tag in {"li", "p", "tr", "article", "div", "section", "dd"} and parent.text != node.text:
                context = parent.text
                break
        links.append({"text": text, "url": url, "context": context, "selector": node.selector})
    return links


_MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
_DAY = r"(?:0?[1-9]|[12][0-9]|3[01])"
_PERIOD = re.compile(
    r"(?<![$£€¥])\b(?:\d{4}-\d{2}(?:-\d{2})?|Q[1-4]\s+(?:FY\s*)?\d{4}|(?:FY\s*)?\d{4}\s+Q[1-4]|"
    + _MONTH + r"\s+(?:" + _DAY + r",?\s+)?\d{4}|" + _DAY + r"\s+" + _MONTH
    + r"\s+\d{4}|(?:19|20)\d{2})\b", re.I)
_NUMBER = re.compile(r"(?<![\w.])[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\w|\.\d|,\d)")
_NUMERIC_TEXT = r"[+\-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
_NUMBER_VALUE = re.compile(_NUMERIC_TEXT + r"\Z")
_UNIT = re.compile(r"\s*(%|percentage points?\b|percent(?:age)?\b|basis points?\b|bps\b|index points?\b|points?\b|USD\b|GBP\b|EUR\b)", re.I)

_SCALE = r"(?:thousand|million|billion|trillion)s?"
_CURRENCY = r"(?:US\$|CA?\$|AU?\$|NZ\$|HK\$|USD|CAD|AUD|NZD|HKD|GBP|EUR|JPY|CNY|[$£€¥])"
_CURRENCY_BEFORE = re.compile(r"(?<![A-Za-z])(" + _CURRENCY + r")\s*$", re.I)
_SCALED_AFTER = re.compile(r"\s*(" + _SCALE + r")\b(?:\s+(" + _CURRENCY + r"|shares|dollars|euros|pounds)(?!\w))?", re.I)
_CURRENCY_AFTER = re.compile(r"\s*(" + _CURRENCY + r")(?!\w)(?:\s+(" + _SCALE + r")\b)?", re.I)


def _capture(expression, name):
    if not expression:
        return None
    if not isinstance(expression, str) or len(expression) > 800:
        raise ValueError(f"Invalid {name} pattern length.")
    try:
        compiled = re.compile(expression, re.I)
    except re.error as exc:
        raise ValueError(f"Invalid {name} pattern: {exc}") from exc
    if name not in compiled.groupindex and compiled.groups != 1:
        raise ValueError(f"The {name} pattern requires one capture or a named '{name}' capture.")
    return compiled, name if name in compiled.groupindex else 1


def _observed_unit(text, start, end):
    prefix = _CURRENCY_BEFORE.search(text[:start])
    scale = _SCALED_AFTER.match(text, end)
    if scale:
        denomination = (prefix[1] if prefix else None) or scale[2]
        return " ".join(filter(None, [scale[1], denomination]))
    suffix = _CURRENCY_AFTER.match(text, end)
    if suffix:
        return " ".join(filter(None, [suffix[2], suffix[1]]))
    match = _UNIT.match(text, end)
    if match:
        return match.group(1)
    return prefix[1] if prefix else None


def _unit_key(unit):
    key = unit.strip().casefold()
    aliases = {"percent": "%", "percentage": "%", "$": "usd", "us$": "usd", "£": "gbp", "€": "eur",
               "a$": "aud", "au$": "aud", "c$": "cad", "ca$": "cad", "nz$": "nzd", "hk$": "hkd",
               "basis points": "bps", "basis point": "bps", "percentage point": "percentage points"}
    scale = re.search(r"\b(" + _SCALE + r")\b", key)
    if scale:
        denomination = (key[:scale.start()] + " " + key[scale.end():]).strip()
        return scale[1].rstrip("s") + " " + aliases.get(denomination, denomination)
    return aliases.get(key, key)


_TABLE_CELL = re.compile(r"(?P<prefix>" + _CURRENCY + r")?\s*(?P<value>" + _NUMERIC_TEXT + r")\s*(?P<suffix>.*)", re.I)
_TABLE_UNIT = re.compile(
    r"(?<!\w)(?:" + _SCALE + r"|percentage points?|basis points?|percent(?:age)?|index points?|points?|bps|"
    r"shares|dollars|pounds|euros|" + _CURRENCY + r"|%)(?!\w)", re.I)


def _table_unit(text, cell=False):
    units, scales = {}, set()
    for match in _TABLE_UNIT.finditer(text):
        token = match[0]
        if re.fullmatch(_SCALE, token, re.I):
            scales.add(token.casefold().rstrip("s"))
        else:
            units.setdefault(_unit_key(token), token)
    if len(units) > 1 or len(scales) > 1:
        raise ValueError(f"Conflicting units in table text '{text}'.")
    if cell and re.sub(r"\bof\b|\s+", "", _TABLE_UNIT.sub("", text), flags=re.I):
        raise ValueError("The latest table cell contains an unsupported unit or annotation.")
    return " ".join(filter(None, [next(iter(scales), ""), next(iter(units.values()), "")])) or None


def _table_date(text):
    text = re.sub(r"\bSept\.?(?=\s)", "Sep", text, flags=re.I).replace(".", "").replace(",", "")
    for fmt in ("%Y-%m-%d", "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def _column_rows(table):
    """Enumerate this table's own rows, excluding footers and nested tables."""
    rows = []
    for child in table.children:
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in {"thead", "tbody"}:
            rows.extend(row for row in child.children if row.tag == "tr")
    return rows


def _table_metric(page, source, config, nodes, page_title):
    names = [source.get(k) for k in ("date_column", "table_column")]
    if not page_title or not all(names):
        raise ValueError("A dated table requires page_title, date_column and table_column.")
    if source.get("pattern") or source.get("period_pattern"):
        raise ValueError("Use the table columns or source-specific text patterns as the extraction rule.")
    date_name, value_name = (" ".join(n.casefold().split()) for n in names)
    if date_name == value_name:
        raise ValueError("The date column and metric column must be distinct.")

    candidates = []
    for table in (node for node in nodes if node.tag == "table"):
        rows = _column_rows(table)
        for i, row in enumerate(rows):
            cells = [item for item in row.children if item.tag in {"th", "td"}]
            if row.parent.tag != "thead" and not any(c.tag == "th" for c in cells):
                continue
            headings = [c.text.casefold() for c in cells]
            if date_name not in headings or value_name not in headings:
                continue
            if (headings.count(date_name) != 1 or headings.count(value_name) != 1 or
                    any(c.attrs.get("colspan", "1") != "1" or c.attrs.get("rowspan", "1") != "1" for c in cells)):
                raise ValueError("The table has ambiguous or spanning column headers.")
            if any(c.attrs.get("rowspan", "1") != "1" for prior in rows[:i] for c in prior.children):
                raise ValueError("Spanning header rows prevent an unambiguous column lookup.")
            candidates.append((table, rows[i + 1:], headings.index(date_name), headings.index(value_name)))
    if len(candidates) != 1:
        raise ValueError(f"Expected one table header with columns {names!r}; found {len(candidates)}.")
    table, data_rows, date_index, value_index = candidates[0]
    if sum(1 for n in nodes if n.selector == table.selector) != 1:
        raise ValueError("The matching table has a duplicated HTML locator.")

    cutoff = datetime.fromisoformat(page["fetched_at"].replace("Z", "+00:00")).date()
    latest = None
    matches = []
    for row in data_rows:
        cells = [item for item in row.children if item.tag in {"th", "td"}]
        if not cells or row.parent.tag == "thead":
            continue
        if any(c.attrs.get("rowspan", "1") != "1" or c.attrs.get("colspan", "1") != "1" for c in cells):
            raise ValueError("Spanning cells prevent an unambiguous date and value lookup.")
        observed_date = _table_date(cells[date_index].text) if len(cells) > date_index else None
        if observed_date is None:
            date_text = cells[date_index].text if len(cells) > date_index else ""
            if re.search(r"\d{4}", date_text):
                raise ValueError(f"Cannot rank the table date '{date_text}'. Use an explicit full publisher date.")
            continue
        if observed_date > cutoff:
            continue
        if latest is None or observed_date > latest:
            latest, matches = observed_date, []
        if observed_date == latest:
            matches.append((row, cells[value_index] if len(cells) > value_index else None))
    if not matches:
        raise ValueError("No full publisher date up to the retrieval date appears in the requested table.")
    if len(matches) != 1:
        raise ValueError(f"Multiple rows match the latest table date {latest}.")
    row, cell = matches[0]
    text = cell.text if cell else ""
    numeric = _TABLE_CELL.fullmatch(text)
    if not numeric:
        raise ValueError(f"No numeric value in '{names[1]}' for the latest table date {latest}.")
    header_unit = _table_unit(names[1])
    cell_unit = _table_unit(" ".join(filter(None, [numeric["prefix"], numeric["suffix"]])), cell=True)
    expected_unit = source.get("unit") or config.get("unit")
    if len({_unit_key(u) for u in (expected_unit, cell_unit, header_unit) if u}) > 1:
        raise ValueError("The configured, header and cell units for the latest table value do not agree.")

    saved_selector = source.get("selector")
    locator_method = ("saved table" if saved_selector == table.selector else
                      "relearned table" if saved_selector else "discovered table")
    obs = dict(value=numeric["value"], unit=expected_unit or cell_unit or header_unit,
               unit_basis="source text" if cell_unit or header_unit else "configured" if expected_unit else None,
               period=latest.isoformat(), excerpt=f"{names[0]} / {names[1]} — {row.text}",
               selector=table.selector, html_tag=table.tag, cell_selector=cell.selector,
               page_title=page_title, date_column=names[0], table_column=names[1],
               method=f"Latest dated row in {locator_method}", url=page["url"],
               fetched_at=page["fetched_at"], sha256=page["sha256"])
    return obs, dict(source, selector=table.selector)


def extract_metric(page, source, config):
    """Locate a unique anchored figure and return its evidence and updated source."""
    def setting(name):
        return source.get(name) or config.get(name)

    nodes, document_name = _document_content(page["html"])
    page_title = " ".join((source.get("page_title") or "").split())
    if page_title:
        required = re.compile((r"(?<!\w)" if page_title[0].isalnum() else "") + re.escape(page_title.casefold())
                              + (r"(?!\w)" if page_title[-1].isalnum() else ""))
        names = [document_name] + [node.text for node in nodes if node.tag == "h1"]
        if not any(required.search(name.casefold()) for name in names):
            raise ValueError(f"The page title or visible H1 must contain '{page_title}'.")
    if source.get("date_column") or source.get("table_column"):
        return _table_metric(page, source, config, nodes, page_title)
    anchor = " ".join((setting("anchor") or config.get("title") or "").split())
    if not anchor:
        raise ValueError("A metric needs an identifying text anchor.")
    literal = re.compile((r"(?<!\w)" if anchor[0].isalnum() else "") + re.escape(anchor)
                         + (r"(?!\w)" if anchor[-1].isalnum() else ""), re.I)
    value_re = _capture(setting("pattern"), "value")
    period_re = _capture(setting("period_pattern"), "period")
    expected_unit = setting("unit")
    saved = source.get("selector")
    reasons = set()

    def read(node):
        if node.text_size > MAX_CONTEXT * 4:
            return None
        text = node.text
        if not text or len(text) > MAX_CONTEXT or not literal.search(text):
            return None
        if value_re:
            rx, group = value_re
            values = [(m.group(group), m.span(group)) for m in rx.finditer(text) if m.group(group)]
        else:
            # The label itself, e.g. "10-year yield", and obvious periods are not values.
            masked = literal.sub(lambda m: " " * len(m.group()), text)
            masked = _PERIOD.sub(lambda m: " " * len(m.group()), masked)
            if period_re:
                rx, group = period_re
                chars = list(masked)
                for match in rx.finditer(text):
                    start, end = match.span(group)
                    if start >= 0:
                        chars[start:end] = " " * (end - start)
                masked = "".join(chars)
            values = [(m.group(), m.span()) for m in _NUMBER.finditer(masked)]
        if len(values) != 1:
            if values:
                reasons.add("multiple values")
            return None
        value, (start, end) = values[0]
        if not _NUMBER_VALUE.fullmatch(value):
            reasons.add("value capture is not a number")
            return None
        # An unlabeled value cell can share its row/card with a label. Do
        # not take a different, independently labeled child as that value.
        if not value_re:
            for child in node.children:
                child_text = child.text
                if not child_text or literal.search(child_text) or value not in child_text:
                    continue
                child_prefix = child_text.split(value, 1)[0]
                if re.search(r"[A-Za-z]", _PERIOD.sub("", child_prefix)):
                    reasons.add("value belongs to a separately labeled element")
                    return None
        observed_unit = _observed_unit(text, start, end)
        if observed_unit and expected_unit and _unit_key(observed_unit) != _unit_key(expected_unit):
            reasons.add("unit mismatch")
            return None
        if period_re:
            rx, group = period_re
            periods = list(dict.fromkeys(m.group(group) for m in rx.finditer(text) if m.group(group)))
            if len(periods) != 1:
                reasons.add("period capture is missing or ambiguous")
                return None
        else:
            periods = list(dict.fromkeys(m.group() for m in _PERIOD.finditer(text) if m.end() <= start or m.start() >= end))
        return {"value": value, "unit": expected_unit or observed_unit,
                "unit_basis": "source text" if observed_unit else "configured" if expected_unit else None,
                "period": periods[0] if len(periods) == 1 else None, "excerpt": text}

    def result(node, observation, selector, method):
        if page_title:
            observation["page_title"] = page_title
        observation.update({"selector": selector, "html_tag": node.tag, "method": method, "url": page["url"],
                            "fetched_at": page["fetched_at"], "sha256": page["sha256"],
                            "anchor": anchor, "pattern": setting("pattern"), "period_pattern": setting("period_pattern")})
        return observation, dict(source, selector=selector)

    # A unique ID with a matching label is independent of page order. A
    # positional locator can still point at a newly inserted lookalike row.
    # Check positional matches against their peers before accepting them.
    cached_node = cached_observation = None
    if saved:
        located = [node for node in nodes if node.selector == saved]
        if len(located) == 1:
            cached_node = located[0]
            cached_observation = read(cached_node)
            if cached_observation and saved.startswith("#") and " > " not in saved:
                return result(cached_node, cached_observation, saved, "saved selector")

    matches = []
    covered = set()
    structural = {"html", "body", "main", "nav", "footer", "ul", "ol", "table", "tbody", "thead", "form"}
    for node in reversed(nodes):
        if node in covered or node.tag in structural:
            continue
        observation = cached_observation if node is cached_node else read(node)
        if observation:
            matches.append((node, observation))
            covered.update(_ancestors(node))
    if not matches:
        detail = ", ".join(sorted(reasons)) or "no unique numeric match"
        raise ValueError(f"Could not read the figure for anchor '{anchor}': {detail}.")
    if len(matches) > 1:
        # Bulletins sometimes repeat the exact dated sentence in the highlights
        # and the narrative. Distinct excerpts or undated lookalikes still need
        # a more precise rule. Prefer the original locus when it is present.
        first = matches[0][1]
        if not first["period"] or any(observation != first for _, observation in matches[1:]):
            raise ValueError(f"Ambiguous figure: {len(matches)} HTML elements match '{anchor}'. Refine the anchor or pattern.")
    node, observation = next(((n, obs) for n, obs in matches if n is cached_node), matches[-1])
    if len(matches) > 1:
        observation["matching_selectors"] = [n.selector for n, _ in reversed(matches)]
    selector = node.selector
    if sum(1 for other in nodes if other.selector == selector) != 1:
        raise ValueError("Matched HTML locator is duplicated; the page needs a more specific source.")
    method = "saved selector" if node is cached_node else "relearned selector" if saved else "discovered selector"
    return result(node, observation, selector, method)
