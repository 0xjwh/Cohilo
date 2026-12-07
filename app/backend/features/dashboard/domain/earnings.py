"""Read an issuer's dated calendar entry and its published earnings release independently.

A source role can be calendar, results, or both. Optional literal event_anchor and
release_anchor narrow the matching entry. date_pattern may capture an ISO or
English date (named group "date", first group, or whole match). A date-only
entry remains date-only. Relative dates, timezone guesses and preannouncements
do not establish publication. A report_url is the publisher's link or its
identified HTML release page; the observation does not claim to have read a PDF.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from .sources import document_nodes, document_title, links_from_page, validate_url


_ORDINALS = ("first", "second", "third", "fourth")
_QUARTER = r"(?:q\s*[1-4]|[1-4]q|(?:first|second|third|fourth)\s+quarter)"
_YEAR = r"(?:(?:of\s+)?(?:fiscal\s+(?:year\s+)?|fy\s*)?|calendar\s+year\s+)"
_RESULTS = re.compile(r"\b(?:earnings(?:\s+(?:release|report|results))?|financial results|"
                      r"(?:quarterly|annual|full year) results|results|shareholder letter|press release)\b")
_UPCOMING = re.compile(r"\b(?:to (?:announce|report|release|host)|will (?:announce|report|release|host)|"
                       r"(?:to|will) be (?:released|published|announced|reported)|expects to|plans to|scheduled|schedule|preliminary|preview|pre announces?|"
                       r"pre announcement|earnings (?:release )?date|(?:results|release) date|"
                       r"date (?:for|of)|sets? (?:a |the )?date|save the date|upcoming)\b")
_PUBLISHED = re.compile(r"\b(?:results|earnings (?:release|report)|press release|shareholder letter|"
                        r"(?:reports|reported|announces|announced) .{0,70}earnings)\b")
_SCHEDULE = re.compile(r"\b(?:to (?:announce|report|release)|will (?:announce|report|release)|"
                       r"earnings (?:release|announcement|date)|results (?:announcement|release date)|"
                       r"announce(?:ment|s)? date|reporting date|scheduled|release date)\b")
_OTHER_MATERIAL = re.compile(r"\b(?:slides?|transcripts?|presentation|webcast|conference call|"
                             r"earnings call|replay|guidance|estimates?|consensus|calendar|"
                             r"registration|supplement|prepared remarks|add to|fact sheet)\b")
_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
          r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_DATE = re.compile(rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|{_MONTH}\.?\s+{_DAY},?\s+\d{{4}}|"
                   rf"{_DAY}\s+{_MONTH}\.?,?\s+\d{{4}})(?=\b|T\d)", re.I)
_TIME = re.compile(r"^(?:T|[\s,]*(?:at\s+)?)(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*"
                   r"(a\.?m\.?|p\.?m\.?)?\s*(Z|[+-]\d\d:?\d\d|UTC|GMT|BST|ET|EST|EDT|CT|CST|CDT|"
                   r"PT|PST|PDT|Eastern Time|Central Time|Pacific Time)\b", re.I)
_ZONES = {"ET": "America/New_York", "EASTERN TIME": "America/New_York",
          "CT": "America/Chicago", "CENTRAL TIME": "America/Chicago",
          "PT": "America/Los_Angeles", "PACIFIC TIME": "America/Los_Angeles"}
_OFFSETS = {"UTC": 0, "Z": 0, "GMT": 0, "BST": 1, "EST": -5, "EDT": -4,
            "CST": -6, "CDT": -5, "PST": -8, "PDT": -7}


def _words(text):
    return re.sub(r"[^\w]+", " ", text.casefold()).strip()


def _contains(text, phrase):
    return " " + _words(phrase) + " " in " " + _words(text) + " "


@dataclass(frozen=True)
class _Period:
    pattern: re.Pattern
    annual: bool = False


def _period_pattern(period):
    label = _words(period)
    year = re.search(r"(?:fy\s*)?((?:19|20)\d{2})\b", label)
    if not year:
        raise ValueError("Earnings period needs an explicit four-digit fiscal year")
    year = year.group(1)
    for index, ordinal in enumerate(_ORDINALS, 1):
        quarter = rf"(?:q\s*{index}|{index}q|{ordinal}\s+quarter)"
        if re.search(rf"\b{quarter}\b", label):
            # Q4 results are frequently released with the annual report.
            joint = r"(?:and (?:full|fiscal) year\s+)?" if index == 4 else ""
            return _Period(re.compile(rf"\b(?:{quarter}\s+{joint}{_YEAR}{year}|"
                                      rf"(?:fy\s*)?{year}\s+(?:fiscal\s+)?{quarter})\b"))
    if re.fullmatch(rf"(?:fy\s*|fiscal year\s+|full year\s+|annual\s+)?{year}", label):
        return _Period(re.compile(rf"\b(?:(?:full year|fiscal year|annual)\s+(?:fiscal\s+|fy\s*)?{year}|"
                          rf"(?:fy\s*)?{year}\s+(?:full year|annual)|fy\s*{year})\b"), annual=True)
    return _Period(re.compile(r"\b" + re.escape(label) + r"\b"))


def _issuer_match(company, text):
    name = re.sub(r"(?:\s+(?:inc|incorporated|corporation|corp|plc|ltd|limited|llc|co))+$",
                  "", _words(company))
    return bool(name and _contains(text, name))


def _date_value(match, text):
    raw = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", match[0], flags=re.I)
    raw = raw.replace(",", "").replace(".", "")
    raw = re.sub(r"\bSept\b", "Sep", raw, flags=re.I)
    parsed = None
    for fmt in ("%Y-%m-%d", "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            parsed = datetime.strptime(raw, fmt).date()
            break
        except ValueError:
            continue
    if parsed is None:
        raise ValueError(f"Invalid earnings date on source: {match[0]}")
    clock = _TIME.match(text[match.end():])
    if not clock:
        return parsed.isoformat()
    hour, minute, second, meridiem, zone = clock.groups()
    hour = int(hour)
    if meridiem:
        if not 1 <= hour <= 12:
            raise ValueError("Invalid earnings time in source")
        hour = hour % 12 + (12 if meridiem.casefold().startswith("p") else 0)
    zone = zone.upper()
    if zone in _ZONES:
        tz = ZoneInfo(_ZONES[zone])
    elif zone in _OFFSETS:
        tz = timezone(timedelta(hours=_OFFSETS[zone]))
    else:
        tz = datetime.fromisoformat("2000-01-01T00:00:00" + zone).tzinfo
    return datetime(parsed.year, parsed.month, parsed.day, hour, int(minute or 0),
                    int(second or 0), tzinfo=tz).isoformat()


def _event_dates(text, pattern):
    if not pattern:
        return {_date_value(m, text) for m in _DATE.finditer(text)}
    try:
        matches = re.finditer(pattern, text, flags=re.I)
        dates = set()
        for match in matches:
            group = (match.group("date") if "date" in match.groupdict() else
                     match.group(1) if match.groups() else match.group())
            if group:
                dates.update(_date_value(m, group) for m in _DATE.finditer(group))
        return dates
    except re.error as exc:
        raise ValueError(f"Invalid date_pattern: {exc}") from exc


def _period_matches(period, text):
    normalized = _words(text)
    if not period.pattern.search(normalized):
        return False
    # A container spanning other periods cannot associate a nearby date or link.
    quarter_labels = re.findall(r"\b" + _QUARTER + r"\b", normalized)

    def quarter_number(token):
        digits = re.search(r"\d", token)
        if digits:
            return int(digits[0])
        return _ORDINALS.index(token.split()[0]) + 1

    quarter_numbers = {quarter_number(q) for q in quarter_labels}
    fiscal_years = set(re.findall(r"\b(?:fy\s*|fiscal (?:year )?)(20\d\d)\b", normalized))
    fiscal_years.update(re.findall(r"\b" + _QUARTER + r"\s+(20\d\d)\b", normalized))
    # "FY2027" also appears in ordinary quarterly headlines.
    if period.annual and quarter_numbers and not re.search(r"\b(?:full year|annual)\b", normalized):
        return False
    return len(quarter_numbers) <= 1 and len(fiscal_years) <= 1


def _date_field(text):
    match = _DATE.search(text)
    if not match or _words(text[:match.start()]) not in {"", "on", "date", "release date"}:
        return False
    suffix = text[match.end():]
    clock = _TIME.match(suffix)
    if clock:
        suffix = suffix[clock.end():]
    return not _words(suffix)


def _calendar_evidence(nodes, period, company, issuer_page, anchor, date_pattern, role):
    entries = {}
    tags = {"tr", "li", "p", "article", "section", "div", "td", "h1", "h2", "h3", "h4"}
    for node in nodes:
        if node.tag not in tags:
            continue
        text = node.text
        if len(text) > 700 or not _period_matches(period, text):
            continue
        # A section can contain multiple unrelated event cards. Independent
        # dated blocks must identify the watched period or supply just the date.
        if node.tag in {"div", "section", "article"}:
            fields = [c for c in node.children if c.tag in tags or c.tag == "table"]
            if len(fields) > 1 and any(_DATE.search(c.text) and not
                    (_period_matches(period, c.text) or _date_field(c.text)) for c in fields):
                continue
        line = _words(text)
        if (not issuer_page and not _issuer_match(company, text)) or (anchor and not _contains(text, anchor)):
            continue
        if not _RESULTS.search(line) or not (_SCHEDULE.search(line) or role == "calendar"):
            continue
        if _OTHER_MATERIAL.search(line) and not _SCHEDULE.search(line):
            continue
        if not date_pattern and re.search(
                r"\b(?:(?:quarter|year|period) (?:ended|ending)|to be (?:confirmed|determined|announced)|"
                r"tbd|date (?:has )?not (?:yet )?(?:been )?(?:announced|confirmed))\b", line):
            continue
        for value in _event_dates(text, date_pattern):
            candidate = {"selector": node.selector, "excerpt": text}
            if value not in entries or len(text) < len(entries[value]["excerpt"]):
                entries[value] = candidate
    # The same entry may expose a date in its row and a full timestamp in its card.
    for value in list(entries):
        if len(value) == 10 and any(v.startswith(value + "T") for v in entries):
            del entries[value]
    if len(entries) > 1:
        raise ValueError("Multiple earnings dates match. Narrow event_anchor or date_pattern.")
    if not entries:
        return None
    value, evidence = next(iter(entries.items()))
    return dict(evidence, value=value)


def _release_evidence(page, headings, period, company, issuer_page, anchor):
    candidates = {}
    direct = next((node for node in headings if _period_matches(period, node.text)
                   and _PUBLISHED.search(_words(node.text)) and not _UPCOMING.search(_words(node.text))
                   and not _OTHER_MATERIAL.search(_words(node.text)) and issuer_page
                   and not re.search(r"\b(?:calendar|archive|estimates?|forecast|when)\b", _words(node.text))),
                  None)
    if direct and re.search(r"\b(?:reports?|reported|announces|announced)\b", _words(direct.text)) and (
            not anchor or _contains(direct.text, anchor)):
        candidates[page["url"]] = (1, {"selector": direct.selector, "excerpt": direct.text, "value": page["url"]})
    for link in links_from_page(page):
        label, context = link["text"], link["context"]
        path = urlsplit(link["url"]).path
        line = _words(label)
        if not line or _OTHER_MATERIAL.search(line) or _UPCOMING.search(line):
            continue
        # An explicit release title carries its own identity even inside a long listing.
        specific = bool(_period_matches(period, label) and _RESULTS.search(line))
        evidence = label if specific else context
        generic_download = re.fullmatch(r"(?:download(?: the)?(?: pdf| release| report)?|pdf(?: version)?|"
                                        r"view (?:pdf|report|release)|read (?:more|release))", line)
        if generic_download and direct and _words(context) == line and not _period_matches(period, evidence):
            evidence = direct.text + " — " + label
        # Some issuer indexes only display “Press release”. A descriptive
        # publisher href can carry the complete release title and fiscal period.
        if not _period_matches(period, evidence) and _PUBLISHED.search(line):
            parts = [part for part in path.split("/") if part]
            if parts and parts[-1].lower() in {"index.html", "default.aspx"}:
                parts.pop()
            slug = unquote(parts[-1]) if parts else ""
            if _period_matches(period, slug) and _PUBLISHED.search(_words(slug)):
                evidence = label + " — " + slug
        if not _period_matches(period, evidence) or not (issuer_page or _issuer_match(company, context)):
            continue
        if anchor and not _contains(evidence, anchor) and not _contains(label, anchor):
            continue
        if _UPCOMING.search(_words(context)) or _UPCOMING.search(_words(evidence)):
            continue
        if not _PUBLISHED.search(_words(evidence)) or not (_PUBLISHED.search(line) or generic_download):
            continue
        if generic_download and _OTHER_MATERIAL.search(_words(context)):
            continue
        # A dated notice, registration page, or unrelated financial link is not a report.
        if re.search(r"(?:webcast|presentation|transcript|preannounce|/events?/|calendar|release[-_]date|earnings[-_]date)", path, re.I):
            continue
        rank = 2 if (path.casefold().endswith(".pdf") or re.search(r"\bpdf\b", line)) else 1
        candidates[link["url"]] = (rank, {"selector": link.get("selector", "a"),
                                          "excerpt": evidence, "value": link["url"]})
    if not candidates:
        return None
    rank = max(score for score, _ in candidates.values())
    best = [entry for score, entry in candidates.values() if score == rank]
    if len(best) != 1:
        raise ValueError("Multiple earnings release links match. Narrow release_anchor or use a dedicated results page.")
    validate_url(best[0]["value"])
    return best[0]


def inspect_earnings(page, source, config, previous=None):
    """Return source-specific evidence; the store merges validated fields across pages."""
    role = source.get("role", "both")
    if role not in {"calendar", "results", "both"}:
        raise ValueError("Earnings source role must be calendar, results, or both")
    company = config["company"].strip()
    if not company or not config["period"].strip():
        raise ValueError("Company and fiscal period are required for an earnings watch")
    period = _period_pattern(config["period"])
    nodes = document_nodes(page["html"])
    headings = [n for n in nodes if n.tag == "h1"]
    page_title = document_title(page["html"])
    if page_title:
        headings.append(SimpleNamespace(text=page_title, selector="head > title"))
    host_parts = urlsplit(page["url"]).hostname.split(".")
    issuer_page = any(_issuer_match(company, n.text) for n in headings) or any(
        _issuer_match(company, part) for part in host_parts)
    date_evidence = None
    result_evidence = None
    if role != "results":
        date_evidence = _calendar_evidence(nodes, period, company, issuer_page, config.get("event_anchor"),
                                           config.get("date_pattern"), role)
    if role != "calendar":
        result_evidence = _release_evidence(page, headings, period, company, issuer_page, config.get("release_anchor"))
    found = [e for e in (result_evidence, date_evidence) if e]
    method = (f"Matched {company}, {config['period']} against {role} page"
              if found else f"Searched {role} page for {company}, {config['period']} (no verified match)")
    return ({
        "event_at": date_evidence["value"] if date_evidence else None,
        "report_url": result_evidence["value"] if result_evidence else None,
        "selector": "; ".join(e["selector"] for e in found) or None,
        "excerpt": " | ".join(e["excerpt"] for e in found) or None,
        "method": method,
        "event_evidence": date_evidence,
        "report_evidence": result_evidence,
        "url": page["url"], "fetched_at": page["fetched_at"], "sha256": page["sha256"],
    }, dict(source))
