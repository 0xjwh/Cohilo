"""Verify the linked report before a watch can announce that results are available."""
import hashlib
import re
from urllib.parse import unquote, urlsplit

from . import sources
from .earnings import (_PUBLISHED, _QUARTER, _UPCOMING, _issuer_match, _period_matches,
                       _period_pattern, _words, inspect_earnings)


_PLACEHOLDER = re.compile(r"\b(?:coming soon|check back|not (?:yet )?(?:available|published)|"
                          r"(?:will be|to be) (?:posted|available|published)|page not found|"
                          r"access denied|placeholder|under construction)\b")
_ACCOUNTS = re.compile(r"\b(?:revenue|net (?:income|loss|sales)|earnings per share|diluted EPS|"
                       r"operating (?:profit|income|loss)|adjusted EBITDA)\b", re.I)


def _release_page(page, config):
    """Confirm the destination itself names the issuer and requested period."""
    nodes = sources.document_nodes(page["html"])
    title = sources.document_title(page["html"])
    headings = [(n.text, n.selector) for n in nodes if n.tag == "h1"]
    if title:
        headings.append((title, "head > title"))
    if any(_PLACEHOLDER.search(_words(t)) or _UPCOMING.search(_words(t)) for t, _ in headings):
        raise ValueError("The destination is a notice or a placeholder for future results")
    period = _period_pattern(config["period"])
    issuer = config["company"]
    host = urlsplit(page["url"]).hostname.split(".")
    if not any(_issuer_match(issuer, name) for name in host + [t for t, _ in headings]):
        raise ValueError("The destination does not identify the watched company")
    match = next(((t, s) for t, s in headings if _period_matches(period, t)
                  and _PUBLISHED.search(_words(t))), None)
    if not match:
        raise ValueError("The destination does not identify this fiscal period's release")
    for n in nodes:
        if n.tag in {"p", "div", "main", "article", "section", "h2", "h3"} and len(n.text) <= 240:
            if _PLACEHOLDER.search(_words(n.text)):
                raise ValueError("The publisher still marks the destination unavailable")
    # Named financial figures distinguish an actual HTML report from an empty event page.
    content = next((n for n in nodes if n.tag in {"p", "tr", "li", "div", "section", "article"}
                    and 0 < len(n.text) <= 1500 and _ACCOUNTS.search(n.text)
                    and re.search(r"(?:[$£€]\s*[-(]?\s*\d|\d[\d,.]*\s*(?:million|billion|%|percent)|"
                                  r"(?:revenue|sales|income|loss|EPS)\s+[-(]?\d)", n.text, re.I)), None)
    heading, selector = match
    detail = {"selector": selector, "excerpt": heading}
    if content:
        start = max(0, _ACCOUNTS.search(content.text).start() - 50)
        detail["figure_selector"] = content.selector
        detail["figure_excerpt"] = content.text[start:start + 300]
    return detail, content


def _check_info(doc, requested_url):
    kind = doc.get("kind", "html")
    info = {"requested_url": requested_url, "url": doc["url"], "kind": kind,
            "fetched_at": doc.get("fetched_at"), "media_type": doc.get("media_type")}
    if kind == "html":
        info["sha256"] = doc["sha256"]
    return info


def verify_report_link(page, observation, config, probe=None):
    """Return (updated observation, HTML evidence by hash, optional diagnostic).

    The bounded probe verifies a PDF signature or returns an HTML page. Fiscal
    identity for a PDF is attributed to its publisher's source anchor. HTML
    destinations independently identify the report and may supply one PDF link.
    """
    report_url = observation.get("report_url")
    if not report_url:
        return observation, {}, None
    probe = probe or sources.probe_document
    checked, blobs = [], {}
    last_url = report_url
    original_evidence = observation["report_evidence"]
    origin = dict(url=page["url"], fetched_at=page["fetched_at"], sha256=page["sha256"],
                  selector=original_evidence["selector"], excerpt=original_evidence["excerpt"],
                  linked_url=report_url)

    def check(url):
        nonlocal last_url
        last_url = url
        if url == page["url"]:
            doc = page
        else:
            doc = probe(url)
        kind = doc.get("kind", "html")
        if kind == "html":
            data = doc.get("raw", doc["html"].encode("utf-8"))
            if hashlib.sha256(data).hexdigest() != doc["sha256"]:
                raise ValueError("Release page bytes do not match its evidence hash")
            blobs[doc["sha256"]] = data
        elif kind == "pdf":
            path = _words(unquote(urlsplit(doc["url"]).path))
            explicit = re.search(r"\b(?:" + _QUARTER + r"\s+(?:fy\s*)?20\d\d|"
                                 r"(?:fy\s*)?20\d\d\s+" + _QUARTER + r")\b", path)
            if explicit and not _period_matches(_period_pattern(config["period"]), path):
                raise ValueError("The PDF address identifies a different fiscal period")
        else:
            raise ValueError("The linked document is neither a PDF nor an HTML release")
        checked.append(_check_info(doc, url))
        return kind, doc

    def accepted(url, evidence_page, detail, method, issue=None):
        proof = {**detail, "value": url, "url": evidence_page["url"], "sha256": evidence_page["sha256"],
                 "fetched_at": evidence_page["fetched_at"], "method": method,
                 "source_link": origin, "link_checks": checked}
        return {**observation, "report_url": url, "report_evidence": proof}, blobs, issue

    fallback = None
    try:
        # If the current page is the release itself, a broken PDF needn't hide
        # the publisher's complete HTML edition.
        if report_url != page["url"]:
            try:
                headline, figures = _release_page(page, config)
                if figures:
                    fallback = page, headline
            except ValueError:
                pass
        kind, doc = check(report_url)
        if kind == "pdf":
            return accepted(doc["url"], page, original_evidence, "Checked the publisher's PDF signature")
        headline, figures = _release_page(doc, config)
        if figures:
            fallback = doc, headline
        target_config = {k: v for k, v in config.items() if k != "release_anchor"}
        linked, _ = inspect_earnings(doc, {"url": doc["url"], "role": "results"}, target_config)
        next_url = linked.get("report_url")
        if next_url and next_url not in {doc["url"], page["url"], report_url}:
            kind, download = check(next_url)
            if kind == "pdf":
                return accepted(download["url"], doc, linked["report_evidence"],
                                "Matched the publisher's release page and checked its PDF signature")
        if figures:
            return accepted(doc["url"], doc, headline, "Verified the HTML release and its reported figures")
        raise ValueError("The matching page has neither a verified PDF nor reported financial figures")
    except ValueError as exc:
        if not checked or checked[-1]["requested_url"] != last_url:
            checked.append({"requested_url": last_url, "error": str(exc)})
        issue = f"Could not confirm the report download at {last_url} ({exc})"
        if fallback:
            original, detail = fallback
            return accepted(original["url"], original, detail, "Verified the HTML release and its reported figures", issue)
        date = observation.get("event_evidence") or {}
        pending = {**observation, "report_url": None, "report_evidence": None,
                   "selector": date.get("selector"), "excerpt": date.get("excerpt"),
                   "method": "The publisher's linked report could not be verified"}
        return pending, blobs, issue
