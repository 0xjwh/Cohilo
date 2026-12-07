"""Prepare an editable watch from a public URL and a description. No board writes."""
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .discovery import discover
from .earnings import _DATE, _issuer_match, inspect_earnings
from .report_links import verify_report_link
from .sources import document_nodes, document_title, extract_metric, fetch_page, validate_url
from .store import check_interval


_PREFIX = re.compile(
    r"^(?:(?:please|can you|could you|i (?:want|would like) to)\s+)*"
    r"(?:(?:keep (?:an eye|tabs) on|track|watch|monitor|follow|show(?: me)?|check|what (?:is|are)|what[’']s|when is|how much is|how high is)\s+)?"
    r"(?:(?:the|current|latest|value of|figure for)\s+)*", re.I)
_TAIL = re.compile(r"\s+(?:on|from|in) (?:this|the) (?:web)?(?:page|site|link)\b", re.I)
_STOP = set("a an the of on in at from for to and is me current latest figure value given please track monitor watch".split())
_ALIASES = (
    (r"\b(?:year[ -]over[ -]year|year[ -]on[ -]year|yoy|yearly|annually|12[ -]months?|twelve[ -]months?)\b", "annual"),
    (r"\b(?:month[ -]over[ -]month|month[ -]on[ -]month|mom)\b", "monthly"),
    (r"\bconsumer prices? index\b", "cpi"),
    (r"\b(?:united kingdom|u\.k\.?)\b", "uk"),
    (r"\bgross domestic product\b", "gdp"),
    (r"\bearnings per share\b", "eps"),
    (r"\bper cent\b", "percent"),
    (r"\bstock price\b", "share price"),
)
_NUM = re.compile(r"(?<![\w.])[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\w)")
_LABEL_TAGS = {"th", "td", "dt", "label", "strong", "b", "span", "p", "div", "tr", "li", "h2", "h3", "h4"}
_QUARTER = re.compile(r"\b(?:Q([1-4])\s*(?:FY\s*)?(20\d{2})|(?:FY\s*)?(20\d{2})\s*Q([1-4]))\b", re.I)
_YEAR = re.compile(r"\b(?:FY\s*|fiscal year\s+|full year\s+)(20\d{2})\b", re.I)
_EARNINGS = re.compile(r"\b(?:earnings(?!\s+(?:per share|growth|yield|margin|ratio|multiple|estimate))|financial results)\b", re.I)


def _tokens(text):
    text = text.casefold()
    for pattern, canonical in _ALIASES:
        text = re.sub(pattern, canonical, text)
    return set(re.findall(r"[\w]+", text)) - _STOP


def _request_parts(intent):
    text = _TAIL.sub("", _PREFIX.sub("", intent)).strip(" .?!")
    count_words = {"one": 1, "two": 2, "three": 3, "four": 4, "six": 6, "twelve": 12}
    cadence = re.search(
        r"(?:[,;]\s*|\s+)(?:(?:checked|refreshed|check|refresh)\s+)?(?:every\s+(?:(\d+|one|two|three|four|six|twelve)\s+)?(minute|hour|day|week)s?|"
        r"(hourly|daily|weekly))\s*$", text, re.I)
    interval = None
    if cadence:
        count, unit, simple = cadence.groups()
        unit = (unit or {"hourly": "hour", "daily": "day", "weekly": "week"}[simple.lower()]).lower()
        count = (count or "1").lower()
        interval = check_interval((int(count) if count.isdigit() else count_words[count]) *
                                  {"minute": 1, "hour": 60, "day": 1440, "week": 10080}[unit])
        text = text[:cadence.start()].strip(" ,;.")
    text = re.sub(r"\s+(?:right now|at (?:the )?moment|currently|today)$", "", text, flags=re.I).strip(" ,.?")
    upcoming = re.fullmatch(r"when (?:will|does) (.+?) (?:next )?(?:report|announce|release) (?:its |their )?(?:next )?earnings(?: next)?", text, re.I)
    if upcoming:
        text = upcoming[1] + " next earnings"
    return text, interval


def _earnings_definition(target, interval, source):
    match = _QUARTER.search(target) or _YEAR.search(target)
    period = ""
    if match:
        if match.re is _QUARTER:
            first_quarter, first_year, second_year, second_quarter = match.groups()
            period = "Q" + (first_quarter or second_quarter) + " FY" + (first_year or second_year)
        else:
            period = "FY" + match[1]
        target = target[:match.start()] + " " + target[match.end():]
    # Read common phrasings on either side of “earnings” without guessing the
    # company from a hostname, or defaulting to the first period on the page.
    before, after = _EARNINGS.split(target, maxsplit=1)
    before = re.sub(r"\b(?:the|next|upcoming|latest|quarterly|annual|fiscal)\b", " ", before, flags=re.I)
    before = re.sub(r"(?:['’]s)?\s*$", "", before.strip(" ,:-"))
    after = re.split(r"\s+(?:and|when|once)\b", after, maxsplit=1, flags=re.I)[0]
    after = re.sub(r"^(?:\s*(?:release|report|date|results|for|of|from)\b)+", "", after, flags=re.I)
    company = " ".join((before.strip() or after.strip(" ,:-")).split())
    if company.casefold() in {"next", "upcoming", "calendar", "when", "for", "report", "date", "results"}:
        company = ""
    return {"kind": "earnings", "title": " ".join(filter(None, [company, period, "earnings"])),
            "config": {"company": company, "period": period, "interval_minutes": interval},
            "sources": [dict(source, role="both")]}


def _next_period(page, company):
    # A third-party calendar can be monitored for an explicit period. Only an
    # issuer-hosted calendar can identify the next period on the user's behalf.
    if not any(_issuer_match(company, part) for part in urlsplit(page["url"]).hostname.split(".")):
        raise ValueError("Enter the fiscal period or use the company’s own earnings calendar.")
    checked = datetime.fromisoformat(page["fetched_at"].replace("Z", "+00:00"))
    cutoff = checked.date()
    named = ("first", "second", "third", "fourth")
    named_quarter = re.compile(r"\b(first|second|third|fourth)[ -]quarter\s+(?:of\s+)?(?:fiscal(?: year)?\s+|FY\s*)?(20\d{2})\b", re.I)
    possible = set()
    nodes = document_nodes(page["html"])
    for node in nodes:
        if node.tag not in {"li", "tr", "article", "section", "div", "p", "td", "h2", "h3"} or node.text_size > 2800:
            continue
        line = node.text
        if len(line) > 700 or not _DATE.search(line) or not re.search(r"earnings|results", line, re.I):
            continue
        for match in _QUARTER.finditer(line):
            q1, y1, y2, q2 = match.groups()
            possible.add("Q" + (q1 or q2) + " FY" + (y1 or y2))
        for match in named_quarter.finditer(line):
            possible.add(f"Q{named.index(match[1].lower()) + 1} FY{match[2]}")
        if not (_QUARTER.search(line) or named_quarter.search(line)):
            possible.update("FY" + m[1] for m in _YEAR.finditer(line))
    possible = {p for p in possible if int(p[-4:]) >= cutoff.year - 1}
    if len(possible) > 24:
        raise ValueError("Too many fiscal periods to identify the next release. Use the upcoming events page or enter a period.")
    heading = " ".join([document_title(page["html"])] + [n.text for n in nodes if n.tag == "h1"])
    role = "calendar" if re.search(r"calendar|upcoming events|events and presentations", heading, re.I) else "both"
    events = []
    for period in sorted(possible):
        obs, _ = inspect_earnings(page, {"url": page["url"], "role": role}, {"company": company, "period": period})
        when = obs.get("event_at")
        if not when or obs.get("report_url"):
            continue
        timestamp = datetime.fromisoformat(when).astimezone(timezone.utc) if len(when) > 10 else None
        day = timestamp.date() if timestamp else date.fromisoformat(when)
        if (timestamp and timestamp >= checked) or (not timestamp and day >= cutoff):
            events.append((day, timestamp, period))
    if not events:
        raise ValueError("No upcoming issuer-confirmed earnings date and fiscal period were found. Enter the fiscal period.")
    first_day = min(item[0] for item in events)
    same_day = [item for item in events if item[0] == first_day]
    if len(same_day) > 1:
        if not all(item[1] for item in same_day):
            raise ValueError("Multiple fiscal periods share the next announced date. Specify which period to watch.")
        first_time = min(item[1] for item in same_day)
        same_day = [item for item in same_day if item[1] == first_time]
        if len(same_day) > 1:
            raise ValueError("Multiple fiscal periods share the next announced time. Specify which period to watch.")
    return same_day[0][2], role


def _ons_bulletin(url):
    parts = urlsplit(url)
    return (parts.hostname in {"www.ons.gov.uk", "ons.gov.uk"} and
            parts.path.startswith("/economy/inflationandpriceindices/bulletins/consumerpriceinflation/"))


def _metric_preview(page, definition, config):
    observation, learned = extract_metric(page, definition["sources"][0], config)
    definition["sources"] = [learned]
    definition["config"] = config
    if observation["unit"]:
        config["unit"] = observation["unit"]
    return observation


def _possible_labels(page, wanted):
    """Suggest literal labels present on the page, retaining series qualifiers."""
    candidates = {}
    for node in document_nodes(page["html"]):
        if node.tag not in _LABEL_TAGS or node.text_size > 720:
            continue
        line = node.text.strip()
        if not line or len(line) > 240:
            continue
        # The numeric part of a label such as “10-year yield” is followed by
        # a dash or a word. Keep it when identifying the first measured value.
        numbers = (m for m in _NUM.finditer(line) if not re.match(r"[-–][A-Za-z]", line[m.end():]))
        number = next(numbers, None)
        label = line[:number.start()] if number else line
        label = re.sub(r"(?:\s+(?:was|is|stood at|reached))?\s*[:=·|$£€]*\s*$", "", label, flags=re.I).strip()
        if not label or len(label) > 110:
            continue
        actual = _tokens(label)
        if wanted and wanted <= actual:
            candidates.setdefault(label.casefold(), label)
            if len(candidates) > 12:
                return []
    return sorted(candidates.values(), key=lambda label: (len(_tokens(label) - wanted), len(label)))


def _metric(page, definition, target):
    source = definition["sources"][0]
    config = definition["config"]
    wanted = _tokens(target)
    if _ons_bulletin(source["url"]) and _ons_bulletin(page["url"]) and "cpi" in wanted:
        supported = {"uk", "cpi", "annual", "headline", "inflation", "rate", "change", "percent", "percentage"}
        if "annual" in wanted and wanted <= supported:
            stored = Path(__file__).resolve().parents[1] / "examples" / "uk-cpi.json"
            recipe = json.loads(stored.read_text(encoding="utf-8"))
            config = {**recipe["config"], "interval_minutes": config["interval_minutes"]}
            source["label"] = recipe["sources"][0]["label"]
            definition["config"] = config
            return _metric_preview(page, definition, config)
        if wanted <= supported:
            raise ValueError("Specify the annual change, monthly change or index level, and whether you mean headline CPI.")

    if not wanted:
        raise ValueError("Name the series, price or figure shown on the page.")
    # The description itself can be a verbatim anchor, e.g. “10-year yield”.
    # Include the publisher's actual label where it uses different word order.
    labels = _possible_labels(page, wanted)
    plausible = [target] + [label for label in labels if label.casefold() != target.casefold()]
    matches, errors = {}, []
    ambiguous_target = False
    for label in plausible[:12]:
        recipe = dict(config, anchor=label)
        try:
            obs, learned = extract_metric(page, source, recipe)
        except ValueError as exc:
            errors.append(str(exc))
            if label == target and "ambiguous" in str(exc).lower():
                ambiguous_target = True
            continue
        if "cpi" in wanted and re.search(r"\bcore\b", obs["excerpt"], re.I) and "core" not in wanted:
            continue
        matches.setdefault(obs["selector"], (obs, learned, recipe))
    if len(matches) != 1 or ambiguous_target:
        if len(matches) > 1 or any("ambiguous" in e.lower() or "multiple values" in e.lower() for e in errors):
            raise ValueError("Several readings could match. Specify the exact row label, series and comparison period.")
        raise ValueError("Could not isolate a reading for this description. Use the publisher’s exact label or edit the extraction rule.")
    obs, learned, recipe = next(iter(matches.values()))
    definition["config"] = recipe
    if obs["unit"]:
        recipe["unit"] = obs["unit"]
    definition["sources"] = [learned]
    return obs


def _from_source(url, target, interval, fetch, probe, candidate=None, related_pages=()):
    source = {"url": url, "label": urlsplit(url).hostname}
    if candidate and candidate.get("label"):
        source["label"] = candidate["label"]
    if _EARNINGS.search(target):
        definition = _earnings_definition(target, interval, source)
    else:
        definition = {"kind": "metric", "title": target, "config": {"anchor": target, "interval_minutes": interval},
                      "sources": [source]}
    result = {"definition": definition, "preview": None, "message": ""}
    try:
        page = fetch(url)
        issue = None
        if definition["kind"] == "earnings":
            config = definition["config"]
            if not config["company"]:
                raise ValueError("Enter the company and a specific fiscal period, for example Q2 FY2027.")
            if not config["period"]:
                if not re.search(r"\b(?:upcoming|next)\b", target, re.I):
                    raise ValueError("Specify a fiscal period, for example Q2 FY2027, or ask for the next earnings release.")
                period, role = _next_period(page, config["company"])
                definition["title"] = f"{config['company']} {period} earnings"
                definition["sources"][0]["role"] = role
                config["period"] = period
            obs, _ = inspect_earnings(page, definition["sources"][0], config)
            obs, _, issue = verify_report_link(page, obs, config, probe)
            if not obs.get("report_url") and not obs.get("event_at"):
                raise ValueError(issue or "No confirmed date or results for this company and period on this page.")
        else:
            try:
                obs = _metric(page, definition, target)
            except ValueError:
                if not candidate or _ons_bulletin(url):
                    raise
                obs, learned = _read_candidate_recipe(target, page, source, definition["config"], candidate, related_pages)
                definition["sources"] = [learned]
                if obs.get("unit"):
                    definition["config"]["unit"] = obs["unit"]
        result.update(preview=obs, message=issue or "Found a matching reading. Review the source and settings before saving.")
    except ValueError as exc:
        result["message"] = str(exc)
    return result

def _scope_tokens(text):
    text = re.sub(r"['’]s\b", "", text)
    text = re.sub(r"\b(?:United States(?: of America)?|U\.S\.A?\.?|American)\b", "us", text, flags=re.I)
    text = re.sub(r"\b(?:British|Britain)\b", "uk", text, flags=re.I)
    text = re.sub(r"\bCanadian\b", "Canada", text, flags=re.I)
    text = re.sub(r"\bBank of England\b|\bBoE\b", "UK Bank of England", text, flags=re.I)
    text = re.sub(r"\bbase rate\b", "bank rate", text, flags=re.I)
    text = re.sub(r"\b(?:persons|people)\b", "people", text, flags=re.I)
    return _tokens(text) - {"what", "how", "many", "much", "are", "does", "per", "measure", "currently", "today"}


def _read_candidate_recipe(target, page, source, config, candidate, related_pages):
    """Reproduce a suggested literal label or dated column from publisher HTML."""
    anchor = candidate.get("anchor")
    value_column = candidate.get("table_column")
    date_column = candidate.get("date_column")
    if value_column and date_column:
        if re.search(r"\b(?:change|growth|difference)\b", value_column, re.I) and not re.search(
                r"\b(?:change|growth|difference|delta|movement|increase|decrease)\b", target, re.I):
            raise ValueError("The suggested table column reports a change rather than the requested level.")
        headings = [n.text for n in document_nodes(page["html"]) if n.tag == "h1" and 0 < n.text_size < 500]
        title = next(iter(headings), None) or document_title(page["html"])
        if not title:
            raise ValueError("The suggested table has no identifying page title.")
        source = {**source, "page_title": title, "table_column": value_column, "date_column": date_column}
    elif anchor:
        source = {**source, "anchor": anchor}
    else:
        raise ValueError("Could not identify a matching value on the publisher’s page.")
    obs, learned = extract_metric(page, source, config)
    identity = _validate_source_scope(target, page, obs, related_pages, table=bool(value_column and date_column))
    learned.setdefault("page_title", identity)
    return obs, learned


_SCOPE_ERROR = "The HTML label matched a number, but the publisher did not confirm the requested series and scope."


def _validate_source_scope(target, page, obs, related_pages, table=False):
    """Ground an agent-suggested label in the publisher's own words."""
    nodes = document_nodes(page["html"])
    headings = [document_title(page["html"])] + [n.text for n in nodes if n.tag == "h1" and n.text_size < 500]
    wanted = _scope_tokens(target)
    identity = max((h for h in headings if h), key=lambda h: len(wanted & _scope_tokens(h)), default="")
    if not identity:
        raise ValueError("The suggested label matched a number but the page had no identifying title or heading.")
    context = _scope_tokens(" ".join(headings + [obs["excerpt"], urlsplit(page["url"]).path]))
    if wanted and wanted <= context:
        return identity

    # A publisher can define its indicator on a separate page from the live
    # reading. Only use a passage tied to this precise label and publisher.
    for ref in related_pages:
        if urlsplit(ref["url"]).hostname != urlsplit(page["url"]).hostname:
            continue
        ref_title = document_title(ref["html"])
        anchor = (obs.get("anchor") or obs.get("table_column") or target).casefold()
        for n in document_nodes(ref["html"]):
            if n.tag not in {"p", "li"} or n.text_size > 700:
                continue
            excerpt = n.text
            table_context = table and ref["url"] == page["url"] and len(wanted & _scope_tokens(ref_title)) >= 2
            if not table_context and anchor not in ref_title.casefold() and anchor not in excerpt.casefold():
                continue
            if wanted and wanted <= context | _scope_tokens(excerpt):
                obs.update(scope_url=ref["url"], scope_excerpt=excerpt)
                return identity
    raise ValueError(_SCOPE_ERROR)


def propose(url, intent, fetch=fetch_page, probe=None, finder=discover):
    """Read an explicit source or resolve a question to a verified publisher page."""
    if not isinstance(intent, str) or not intent.strip() or len(intent) > 1000:
        raise ValueError("Describe what to monitor in 1–1000 characters.")
    target, interval = _request_parts(" ".join(intent.split()))
    if not target:
        raise ValueError("Name the figure or earnings release to monitor.")
    if url is not None and not isinstance(url, str):
        raise ValueError("The optional source link must be a URL.")
    if url and url.strip():
        return _from_source(validate_url(url.strip()), target, interval, fetch, probe)

    return _search_pages(target, interval, fetch, probe, finder)


def _search_pages(target, interval, fetch, probe, finder):
    attempts, seen, pending_context = [], set(), []
    trail = {"candidates": attempts}
    result = {"definition": None, "preview": None, "message": "", "discovery": trail}
    methods = {"official": "Official publisher lookup", "ai": "AI source lookup", "web_search": "Public web search"}
    pages = {}

    def read_candidate(address):
        if address not in pages:
            pages[address] = fetch(address)
        return pages[address]

    def check_candidate(candidate, check):
        trail["method"] = methods.get(candidate.get("method"), "Source lookup")
        try:
            page_url = validate_url(candidate["url"])
            draft = _from_source(page_url, target, interval, read_candidate, probe, candidate, pages.values())
        except ValueError as exc:
            check.update(status="failed", error=str(exc))
            return None
        if draft["preview"] is None:
            check.update(status="failed", error=draft["message"])
            return None
        check.pop("error", None)
        check["status"] = "verified"
        draft["discovery"] = trail
        return draft

    try:
        candidates = finder(target)
        refined = False
        while candidates:
            for candidate in candidates[:4]:
                raw = candidate.get("url")
                recipe_key = (raw, candidate.get("anchor"), candidate.get("table_column"), candidate.get("date_column"))
                if not raw or recipe_key in seen:
                    continue
                seen.add(recipe_key)
                check = {k: candidate[k] for k in ("url", "label", "reason", "method") if k in candidate}
                attempts.append(check)
                draft = check_candidate(candidate, check)
                if draft:
                    return draft
                if check.get("error") == _SCOPE_ERROR:
                    pending_context.append((candidate, check, len(pages)))
            # A later page from the same publisher may explain an earlier
            # indicator label. Repeat its check against the cached pages.
            for candidate, check, count in pending_context:
                if len(pages) > count:
                    draft = check_candidate(candidate, check)
                    if draft:
                        return draft
            if all(c.get("method") == "official" for c in candidates) and not refined:
                candidates = finder(target, skip_known=True)
                if candidates and all(c.get("method") == "official" for c in candidates):
                    break
            elif any(c.get("method") == "ai" for c in candidates) and not refined:
                refined = True
                candidates = finder(target, skip_known=True, rejected=attempts)
            else:
                break
    except ValueError as exc:
        result["message"] = str(exc)
        return result
    result["message"] = ("Could not verify a reading for this question on the pages found. "
                         "Refine the question with the series, location, or reporting period.")
    return result
