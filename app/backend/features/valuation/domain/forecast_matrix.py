"""Present the saved provider decisions for each annual EPS and revenue observation."""

from urllib.parse import quote, urlsplit


GAP_STATES = {"access_restricted", "not_attempted", "not_returned", "unknown"}


def manual_pages(profiles, ticker, security_id):
    pages = {}
    for profile in profiles:
        if profile.get("access_method") != "manual_website" or not isinstance(profile.get("id"), str):
            continue
        template = profile.get("forecast_url")
        if not isinstance(template, str) or not isinstance(profile.get("setup_url"), str):
            continue
        url = template.replace("{ticker}", quote(ticker, safe="")).replace("{ticker_lower}", quote(ticker.lower(), safe=""))
        if any(c in "{}\\" or c.isspace() or ord(c) < 32 for c in url):
            continue
        try:
            target, official = urlsplit(url), urlsplit(profile["setup_url"])
            if (target.scheme != "https" or official.scheme != "https" or not target.hostname
                    or target.username is not None or target.password is not None or target.port not in (None, 443)
                    or target.hostname.removeprefix("www.") != (official.hostname or "").removeprefix("www.")):
                continue
        except ValueError:
            continue
        if "/us/" in target.path and security_id.split(":", 1)[0] not in {"NYSE", "NASDAQ", "AMEX", "NYSEAMERICAN", "NYSEARCA", "OTC"}:
            continue
        pages[profile["id"]] = {"publicPage": url, "accountOptional": profile.get("credential_required") is False}
    return pages


def _gap(status, reason):
    return {"status": status, "value": None, "reason": reason}


def _missing_cell(audit, period, metric, website_notes, manual_page):
    diagnostics = [d for d in audit.get("metric_diagnostics", [])
                   if d.get("period_id") == period and d.get("metric") == metric]
    if diagnostics:
        decisions = {(d.get("status"), d.get("reason")) for d in diagnostics}
        if len(decisions) == 1:
            status, reason = decisions.pop()
            if status in GAP_STATES and reason:
                return _gap(status, reason)
        return _gap("unknown", "The saved diagnostic entries do not give a consistent outcome for this figure.")

    note = website_notes.get((audit["provider_id"], period, metric))
    if note:
        return _gap(*note)
    state = audit.get("attempt_status")
    reason = audit.get("reason") or "The saved run gives no further detail."
    if state in {"not_attempted", "not_configured"}:
        if audit.get("transport") == "web" and state == "not_attempted":
            if manual_page and manual_page.get("accountOptional"):
                # This older note concerns paid registration, separate from reading the public page.
                reason = reason.removeprefix("The user reported that account creation required payment. ")
                reason = "You can open the page signed out. This run did not inspect it. " + reason
            else:
                reason = "The run did not check the signed-out page. " + reason
        return _gap("not_attempted", reason)
    if state == "not_entitled":
        return _gap("access_restricted", reason)
    if state == "no_coverage":
        return _gap("not_returned", reason)
    if state == "available" and audit.get("transport") == "api" and period not in audit.get("available_period_ids", []):
        available = ", ".join(audit.get("available_period_ids", []))
        if available:
            return _gap("not_returned", f"The API returned annual estimates for {available}. No {period} figure was recorded.")
    # An inaccessible endpoint, a mixed horizon, or a publisher's separate lists of
    # available metrics and years cannot establish what happened to this specific cell.
    return _gap("unknown", "No figure or individual outcome was recorded for this cell. " + reason)


def _observed_cell(audit, coverage, period_points, values, owners):
    accepted = []
    compared = []
    accepted_ids = set(audit.get("accepted_point_ids", [])) & set(coverage.get("point_ids", []))
    compatible = coverage.get("status") == "available" and coverage.get("compatible") is True
    for point in period_points:
        linked = set(point["source_ids"]).intersection(audit.get("source_ids", []))
        if not linked:
            continue
        if point["id"] not in audit.get("accepted_point_ids", []) and not any(owners[source] == {audit["provider_id"]} for source in linked):
            continue
        value = values.get(point["id"])
        if not value:
            continue
        used = compatible and point["status"] == "available" and point["id"] in accepted_ids
        reason = point.get("rationale") or point.get("basis") or ""
        if point.get("raw_value_text"):
            unit = f"{point['currency']} per share" if point.get("unit") == "currency_per_share" else point['currency']
            reason = f"Source figure {point['raw_value_text']} {unit}. {reason}".strip()
        (accepted if used else compared).append((value, reason))
    selected = accepted or compared
    if not selected:
        return None
    reasons = list(dict.fromkeys(reason for _, reason in selected if reason))
    if compared and accepted:
        reasons.extend(f"Additional comparison figure {value}. {reason or ''}".strip() for value, reason in compared)
    return {"status": "accepted" if accepted else "comparison_only",
            "value": " / ".join(dict.fromkeys(value for value, _ in selected)),
            "reason": " ".join(reasons) or "The run recorded this provider's published observation."}


def provider_matrix(period_ids, audits, requested_ids, provider_names, points, values, coverage, website_notes, pages):
    """A publisher's presence elsewhere in a run never establishes a missing year's estimate."""
    by_id = {a["provider_id"]: a for a in audits}
    ids = list(dict.fromkeys([*requested_ids, *by_id]))
    owners = {}
    for audit in audits:
        for source in audit.get("source_ids", []):
            owners.setdefault(source, set()).add(audit["provider_id"])
    by_period = {}
    for point in points.values():
        if point.get("origin") == "published_estimate":
            by_period.setdefault((point["period_id"], point["metric"]), []).append(point)
    rows = []
    for period in period_ids:
        for provider_id in ids:
            audit = by_id.get(provider_id)
            row = {"year": period, "providerId": provider_id, "provider": provider_names.get(provider_id, provider_id)}
            row.update(pages.get(provider_id, {}))
            for metric in ("eps", "revenue"):
                if audit is None:
                    row[metric] = _gap("unknown", "The request selected this provider, but its outcome was not recorded.")
                    continue
                cell = coverage.get(period, {}).get(metric) or {}
                row[metric] = (_observed_cell(audit, cell, by_period.get((period, metric), []), values, owners)
                               or _missing_cell(audit, period, metric, website_notes, pages.get(provider_id)))
            rows.append(row)
    return rows
