"""A refresh reads public evidence and commits one result per watch."""
import hashlib
import re
from datetime import datetime
from urllib.parse import urlsplit

from .earnings import inspect_earnings, _issuer_match, _period_pattern, _period_matches
from .report_links import verify_report_link
from .sources import (extract_metric, fetch_page, links_from_page, validate_url, document_nodes,
                      document_title, _capture, _unit_key)
from .store import (check_interval, configuration_revision, monitor_definition, ConfigurationConflict)


SOURCE_FIELDS = {"url", "label", "role", "selector", "anchor", "unit", "pattern", "period_pattern", "page_title", "table_column", "date_column",
                 "event_anchor", "release_anchor", "date_pattern"}
CONFIG_FIELDS = {"metric": {"anchor", "unit", "pattern", "period_pattern"},
                 "earnings": {"company", "period", "event_anchor", "release_anchor", "date_pattern"}}


def checked_text(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 4096:
        raise ValueError(f"{name} must be nonempty text (up to 4096 characters)")
    return value.strip()


def check_fields(obj, fields):
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    unexpected = set(obj) - fields
    if unexpected:
        raise ValueError("Unknown fields: " + ", ".join(sorted(unexpected)))


def clean_source(source, kind):
    check_fields(source, SOURCE_FIELDS if kind == "metric" else SOURCE_FIELDS - {"page_title", "table_column", "date_column"})
    obj = {k: checked_text(v, k) for k, v in source.items()}
    obj["url"] = validate_url(obj.get("url"))
    if ("date_column" in obj or "table_column" in obj) and not all(
            key in obj for key in ("page_title", "date_column", "table_column")):
        raise ValueError("A dated table requires page_title, date_column and table_column.")
    if "role" in obj and (kind != "earnings" or obj["role"] not in {"calendar", "results", "both"}):
        raise ValueError("Earnings source role must be calendar, results or both")
    return obj


def _definition(spec, previous_sources=()):
    check_fields(spec, {"kind", "title", "config", "sources"})
    kind = spec.get("kind")
    if not isinstance(kind, str) or kind not in CONFIG_FIELDS:
        raise ValueError("kind must be metric or earnings")
    title = checked_text(spec.get("title"), "title")
    config = spec.get("config", {})
    check_fields(config, CONFIG_FIELDS[kind] | {"interval_minutes"})
    interval = check_interval(config.get("interval_minutes"))
    cfg = {k: checked_text(v, k) for k, v in config.items() if k != "interval_minutes"}
    cfg["interval_minutes"] = interval
    for key in (["anchor"] if kind == "metric" else ["company", "period"]):
        cfg[key] = checked_text(cfg.get(key, title if key == "anchor" else None), key)
    sources = spec.get("sources")
    if not isinstance(sources, list) or not 1 <= len(sources) <= 16:
        raise ValueError("Supply one to sixteen ordered sources")
    origins = {(s["url"], s.get("role", "both")): s.get("discovered_from") for s in previous_sources}
    cleaned = []
    for item in sources:
        if not isinstance(item, dict):
            raise ValueError("Each source must be an object")
        entry = dict(item)
        claimed_origin = entry.pop("discovered_from", None)
        try:
            source = clean_source(entry, kind)
        except ValueError as exc:
            raise ValueError(f"Source {entry.get('url', '(missing URL)')}: {exc}") from exc
        origin = origins.get((source["url"], source.get("role", "both")))
        if claimed_origin and claimed_origin != origin:
            raise ValueError(f"{source['url']}: discovered_from records the actual discovery page")
        if origin:
            source["discovered_from"] = origin
        cleaned.append(source)
    sources = cleaned
    identities = {(s["url"], s.get("role", "both")) for s in sources}
    if len(identities) != len(sources):
        raise ValueError("Duplicate source URL and role")
    return dict(kind=kind, title=title, config=cfg, sources=sources)


def create(store, spec):
    return store.create(**_definition(spec))


def _inspect(m, s, page, probe):
    config = dict(m["config"], title=m["title"])
    if m["kind"] == "metric":
        obs, learned = extract_metric(page, s, config)
        return obs, learned, {}, None
    for name in ("event_anchor", "release_anchor", "date_pattern"):
        if name in s:
            config[name] = s[name]
    obs, learned = inspect_earnings(page, s, config)
    obs, extra, issue = verify_report_link(page, obs, config, probe)
    return obs, learned, extra, issue


def _proof(observation, source, kind):
    observation.update(label=source.get("label") or urlsplit(observation["url"]).hostname,
                       source_type=kind, configured_url=source["url"])
    return observation


def _candidates(m, page, source):
    """Follow a relevant local link or an external citation explicitly naming the watched series."""
    term = m["config"].get("anchor") or m["config"].get("company") or m["title"]
    tokens = set(re.findall(r"[^\W_]+", term.casefold())) - {"a", "the", "of", "in", "for", "and"}
    hostname = urlsplit(page["url"]).hostname
    scored = []
    for link in links_from_page(page):
        parts = urlsplit(link["url"])
        if parts.path.lower().endswith((".pdf", ".zip", ".xls", ".xlsx")):
            continue
        words = set(re.findall(r"[^\W_]+", link["text"].casefold()))
        score = len(words & tokens)
        if m["kind"] == "earnings" and words & {"earnings", "financial", "results", "events"}:
            score += 2
        external = parts.hostname != hostname
        if external and (not tokens or not tokens.issubset(words)):
            continue
        if score and (m["kind"] == "earnings" or score >= min(2, len(tokens))):
            scored.append((external, -score, link["url"], link["text"]))
    seen = set()
    for _, _, url, label in sorted(scored):
        if url not in seen:
            seen.add(url)
            candidate = {"url": url, "label": label or hostname, "discovered_from": page["url"]}
            if source.get("page_title"):
                # Derived links must still identify the product/issuer and measure we followed.
                for key in ("page_title", "anchor", "pattern", "period_pattern", "unit", "table_column", "date_column"):
                    if key in source:
                        candidate[key] = source[key]
            yield candidate


def _source_type(sources, index, metric):
    s = sources[index]
    if s.get("discovered_from"):
        return "discovered"
    primary = index == 0 or (not metric and not any(
        prev.get("role", "both") in {s.get("role", "both"), "both"} for prev in sources[:index]))
    return "primary" if primary else "fallback"


def _raw_evidence(page):
    raw = page["raw"] if "raw" in page else page["html"].encode("utf-8")
    if hashlib.sha256(raw).hexdigest() != page["sha256"]:
        raise ValueError("Source bytes did not match their evidence hash")
    return raw


def _agreed_calendar(candidates):
    if not candidates:
        return None
    dates = {o["event_at"] for o in candidates if len(o["event_at"]) == 10}
    timed = [o for o in candidates if len(o["event_at"]) > 10]
    moments = {datetime.fromisoformat(o["event_at"].replace("Z", "+00:00")) for o in timed}
    if len(dates) > 1 or len(moments) > 1:
        raise ValueError("Sources disagree about the earnings date or time. Check the issuer calendar.")
    if dates and timed and not any(o["event_at"][:10] in dates for o in timed):
        raise ValueError("The announced date conflicts with the dated event time.")
    return timed[0] if timed else candidates[0]


def _period_key(label):
    if not label:
        return None
    for fmt in ("%B %Y", "%b %Y", "%Y %b", "%Y-%m", "%Y-%m-%d", "%Y"):
        try:
            return datetime.strptime(label.strip(), fmt).date()
        except ValueError:
            pass
    fiscal = re.fullmatch(r"(?:FY\s*)?(\d{4})\s*Q([1-4])|Q([1-4])\s*(?:FY\s*)?(\d{4})", label, re.I)
    if fiscal:
        year, q = (fiscal[1], fiscal[2]) if fiscal[1] else (fiscal[4], fiscal[3])
        return datetime(int(year), 3 * int(q), 1).date()
    return None


def _merge_earnings(m, observations, issues):
    previous = m["latest"] or {}
    found = {}
    current_event_confirmed = False
    evidence = dict(previous.get("evidence", {}))
    for field in ("event_at", "report_url"):
        candidates = [obs for obs in observations if obs.get(field)]
        try:
            winner = _agreed_calendar(candidates) if field == "event_at" else next(iter(candidates), None)
        except ValueError as exc:
            issues.append(str(exc))
            winner = None
        if winner:
            if field == "event_at":
                current_event_confirmed = True
            # A localized excerpt and selector for each field, if the extractor supplies them.
            detail = winner.get("event_evidence" if field == "event_at" else "report_evidence") or {}
            evidence[field] = {k: winner.get(k) for k in
                               ("url", "configured_url", "source_type", "label", "method", "fetched_at", "sha256")}
            evidence[field].update({k: v for k, v in detail.items() if k != "value"})
            evidence[field].setdefault("selector", winner.get("selector"))
            evidence[field].setdefault("excerpt", winner.get("excerpt"))
            found[field] = winner[field]
        else:
            found[field] = previous.get(field)
            if found[field]:
                issues.append(f"No current confirmation for {field}. Showing the last verified source and time.")
    # Keep the date's own observation time if a later check only returns a release (or vice versa).
    focus = evidence.get("report_url") or evidence.get("event_at") or observations[0]
    return {**focus, **found, "period": m["config"]["period"], "evidence": evidence,
            "current_event_confirmed": current_event_confirmed}


def refresh(store, key, due_only=False, fetch=fetch_page, probe=None):
    token, m = store.claim(key, due_only)
    if not token:
        return {"id": key, "status": "skipped", "reason": "already checking or no longer due"}
    try:
        sources = list(m["sources"])
        issues, attempts, observations, candidates = [], [], [], []
        evidence, pages = {}, {}
        seen_urls = {s["url"] for s in sources}
        metric = m["kind"] == "metric"

        def attempt(s, source_type, discover):
            record = dict(url=s["url"], source_type=source_type)
            attempts.append(record)
            try:
                if s["url"] not in pages:
                    pages[s["url"]] = fetch(s["url"])
                page = pages[s["url"]]
                record.update(final_url=page["url"], fetched_at=page["fetched_at"], sha256=page["sha256"])
                evidence[page["sha256"]] = _raw_evidence(page)
                obs, learned, extra, issue = _inspect(m, s, page, probe)
                evidence.update(extra)
                if issue:
                    issues.append(issue)
                    record["reason"] = issue
                if metric:
                    previous = _period_key((m["latest"] or {}).get("period"))
                    current = _period_key(obs.get("period"))
                    if previous and current and current < previous:
                        raise ValueError(f"Source period {obs['period']} predates the last verified reading")
                obs = _proof(obs, s, source_type)
                record["outcome"] = "found" if metric or obs.get("event_at") or obs.get("report_url") else "pending"
                observations.append(obs)
                return learned, record["outcome"]
            except ValueError as exc:
                record.update(outcome="failed", reason=str(exc))
                issues.append(s["url"] + " — " + str(exc))
                return s, "failed"
            finally:
                if discover and s["url"] in pages and (not metric or record.get("outcome") != "found"):
                    try:
                        candidates.extend(_candidates(m, pages[s["url"]], s))
                    except ValueError:
                        pass

        for index, s in enumerate(sources):
            origin = _source_type(sources, index, metric)
            sources[index], outcome = attempt(s, origin, True)
            if metric and outcome == "found":
                break

        need_more = not observations if metric else not any(o.get("report_url") for o in observations)
        if need_more:
            tried = 0
            for s in candidates:
                if s["url"] in seen_urls:
                    continue
                if tried >= 3 or len(sources) >= 16:
                    break
                tried += 1
                seen_urls.add(s["url"])
                learned, outcome = attempt(s, "discovered", False)
                if outcome == "found":
                    sources.append(learned)
                    if metric or observations[-1].get("report_url"):
                        break

        if observations:
            latest = observations[0] if metric else _merge_earnings(m, observations, issues)
            status = "partial" if issues else "ok"
        else:
            latest = None
            status = "error"
            issues.append("No verified reading. A chat refresh can search additional public publishers.")
        return store.finish(key, token, sources, latest, status, issues, attempts, evidence)
    finally:
        store.release(key, token)


def verify_source(store, key, candidate, fetch=fetch_page, probe=None):
    """Add or repair a fallback only after replaying its extraction successfully."""
    token, m = store.claim(key)
    if not token:
        raise ValueError("A refresh is already running; retry after it finishes")
    try:
        s = clean_source(candidate, m["kind"])
        definition = {**monitor_definition(m), "sources": [s]}
        validated, _, checks, evidence = _validate_configuration(definition, fetch, probe, m)
        check = checks[0]
        if check["outcome"] == "pending":
            raise ValueError(f"{s['url']}: no matching date or published results for the watched period")
        learned = validated["sources"][0]
        obs = _proof(check["observation"], s, "verified candidate")
        store.install_source(key, token, learned, obs, evidence)
        return {"id": key, "source": learned, "observation": obs, "issues": []}
    finally:
        store.release(key, token)


class ValidationError(ValueError):
    def __init__(self, message, checks):
        super().__init__(message)
        self.checks = checks


def configurations(store):
    rows = []
    for m in store.board()["monitors"]:
        revision = configuration_revision(m)
        validation = m.get("validation")
        if validation:
            validation = {**validation, "current": validation.get("revision") == revision}
        rows.append(dict(id=m["id"], definition=monitor_definition(m), revision=revision,
                         last_checked=m["last_checked"], status=m["status"], validation=validation))
    return rows


def _validate_rules(settings, kind):
    if kind == "metric":
        _capture(settings.get("pattern"), "value")
        _capture(settings.get("period_pattern"), "period")
    elif settings.get("date_pattern"):
        pattern = settings["date_pattern"]
        if len(pattern) > 800:
            raise ValueError("date_pattern exceeds 800 characters")
        try:
            re.compile(pattern, re.I)
        except re.error as exc:
            raise ValueError(f"Invalid date_pattern: {exc}") from exc


def _earnings_pending(page, config):
    """Recognize an issuer's rolling calendar or an identified upcoming release."""
    nodes = document_nodes(page["html"])
    headings = [document_title(page["html"])] + [n.text for n in nodes if n.tag in {"h1", "h2"}]
    company, period = config["company"], _period_pattern(config["period"])
    host = urlsplit(page["url"]).hostname
    issuer = any(_issuer_match(company, text) for text in headings + host.split("."))
    topic = re.compile(r"\b(?:earnings|financial results|quarterly results|financial calendar|investor events)\b", re.I)
    upcoming = re.compile(r"\b(?:pending|tbd|to be|coming soon|upcoming|scheduled|will|not yet|to report|to announce)\b", re.I)
    for n in nodes:
        if n.tag not in {"p", "li", "tr", "div", "section", "h1", "h2", "article"} or n.text_size > 720:
            continue
        if topic.search(n.text) and _period_matches(period, n.text) and upcoming.search(n.text):
            if issuer or _issuer_match(company, n.text):
                return n.selector, n.text
    # A general issuer index can be monitored before it lists the next quarter.
    # A release headed with some other specific period is a fixed, unsuitable source.
    primary = [(n.selector, n.text) for n in nodes if n.tag == "h1" and topic.search(n.text)]
    if not primary and topic.search(headings[0]):
        primary = [("head > title", headings[0])]
    if not primary:
        primary = [(n.selector, n.text) for n in nodes if n.tag == "h2" and topic.search(n.text)]
    dated = re.compile(r"\b(?:Q[1-4]|(?:first|second|third|fourth) quarter|FY\s*\d{4}|20\d{2})\b", re.I)
    if issuer and primary and not any(dated.search(t) for _, t in primary):
        return primary[0]
    raise ValueError(f"Could not identify an earnings calendar, results index or pending release for {company}, {config['period']}")


def _validate_earnings_observation(m, s, page, obs):
    cfg = {**m["config"], **s}
    role = s.get("role", "both")
    if role != "results" and (cfg.get("date_pattern") or cfg.get("event_anchor")) and not obs.get("event_at"):
        raise ValueError("The configured calendar anchor or date_pattern did not reproduce a date")
    if role != "calendar" and cfg.get("release_anchor") and not obs.get("report_url"):
        raise ValueError("The configured release_anchor did not reproduce a report link")
    if not obs.get("event_at") and not obs.get("report_url"):
        obs["selector"], obs["excerpt"] = _earnings_pending(page, cfg)
        obs["method"] = "Identified the issuer's earnings source; date or report is pending"
        return "pending"
    return "verified"


def _validate_configuration(definition, fetch, probe, previous=None):
    checks, observations, learned_sources, evidence, pages = [], [], [], {}, {}
    metric = definition["kind"] == "metric"
    _validate_rules(definition["config"], definition["kind"])
    if not metric:
        _period_pattern(definition["config"]["period"])
    last_period = None
    if metric and previous and previous["kind"] == "metric":
        # Retain the current-series freshness check when changing a title,
        # timer or source. A new series has its own reporting calendar.
        same_series = all(previous["config"].get(k) == definition["config"].get(k)
                          for k in CONFIG_FIELDS["metric"])
        last = previous.get("latest") or {}
        prior_url = last.get("configured_url") or last.get("url")
        def source_identity(source):
            return tuple(" ".join((source.get(k) or "").casefold().split())
                         for k in ("page_title", "date_column", "table_column"))
        changed_identity = any(s["url"] == prior_url and source_identity(s) != source_identity(last)
                               for s in definition["sources"])
        if same_series and not changed_identity:
            last_period = _period_key(last.get("period"))
    for index, s in enumerate(definition["sources"]):
        source_type = _source_type(definition["sources"], index, metric)
        check = dict(url=s["url"], source_type=source_type)
        if not metric:
            check["role"] = s.get("role", "both")
        checks.append(check)
        try:
            allowed = {"url", "label", "discovered_from"} | (
                {"selector", "anchor", "pattern", "unit", "period_pattern", "page_title", "table_column", "date_column"} if metric else
                {"role", "event_anchor", "release_anchor", "date_pattern"})
            check_fields(s, allowed)
            _validate_rules(s, definition["kind"])
            if s["url"] not in pages:
                pages[s["url"]] = fetch(s["url"])
            page = pages[s["url"]]
            evidence[page["sha256"]] = _raw_evidence(page)
            obs, learned, extra, issue = _inspect(definition, s, page, probe)
            if issue:
                raise ValueError(issue)
            if metric and s.get("selector") and learned.get("selector") != s["selector"]:
                raise ValueError(f"HTML selector {s['selector']} did not reproduce this figure. Clear the locator to rediscover it.")
            if metric and last_period:
                period = _period_key(obs.get("period"))
                if period and period < last_period:
                    raise ValueError(f"Source period {obs['period']} predates the last verified reading")
            outcome = "verified" if metric else _validate_earnings_observation(definition, s, page, obs)
            evidence.update(extra)
            observations.append(_proof(obs, s, source_type))
            learned_sources.append(learned)
            check.update(observation=obs, outcome=outcome)
        except ValueError as exc:
            check.update(outcome="failed", error=str(exc))
    errors = [f"{c['url']} — {c['error']}" for c in checks if c["outcome"] == "failed"]
    if errors:
        raise ValidationError("\n".join(errors), checks)
    issues = []
    if metric:
        units = {_unit_key(o["unit"]) for o in observations if o.get("unit")}
        if definition["config"].get("unit"):
            units.add(_unit_key(definition["config"]["unit"]))
        if len(units) > 1:
            raise ValidationError("Sources returned incompatible units. Check each source's unit and metric rule.", checks)
        latest = observations[0]
    else:
        latest = _merge_earnings({**definition, "latest": None}, observations, issues)
    if issues:
        raise ValidationError(" ".join(issues), checks)
    return {**definition, "sources": learned_sources}, latest, checks, evidence


def save_configuration(store, definition, key=None, revision=None, fetch=fetch_page, probe=None):
    """Replay every configured source before registering or replacing a monitor."""
    token = None
    try:
        old = None
        if key is not None:
            token, old = store.claim(key)
            if not token:
                raise ConfigurationConflict("A check is already running. Retry when it finishes.")
            if not revision or revision != configuration_revision(old):
                raise ConfigurationConflict("This configuration changed. Reload the current settings before saving.")
        elif revision is not None:
            raise ValueError("A new monitor must not include an existing revision")
        normalized = _definition(definition, old["sources"] if old else ())
        validated, observation, checks, evidence = _validate_configuration(normalized, fetch, probe, old)
        return store.commit_configuration(key, token, revision, validated, observation, checks, evidence)
    finally:
        if token:
            store.release(key, token)
