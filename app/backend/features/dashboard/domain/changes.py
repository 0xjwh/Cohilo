"""Reconstruct numeric changes from accepted observations in commit order."""
from decimal import Decimal, InvalidOperation

from .sources import _NUMBER_VALUE, _unit_key


_SCALES = {"thousand": 3, "million": 6, "billion": 9, "trillion": 12}


def _quantity(observation):
    raw = observation.get("value")
    if isinstance(raw, str):
        raw = raw.strip().replace("−", "-")
        if not _NUMBER_VALUE.fullmatch(raw):
            return None
        raw = raw.replace(",", "")
    elif type(raw) not in (int, float):
        return None
    try:
        number = Decimal(str(raw))
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    unit = _unit_key(" ".join((observation.get("unit") or "").split())).strip()
    scale, _, denomination = unit.partition(" ")
    if scale in _SCALES:
        # Shift the exponent exactly, even for readings beyond Decimal's default precision.
        sign, digits, exponent = number.as_tuple()
        number = Decimal((sign, digits, exponent + _SCALES[scale]))
        unit = denomination
    return number, unit


def _rules(settings):
    anchor = " ".join((settings.get("anchor") or "").casefold().split())
    columns = tuple(" ".join((settings.get(key) or "").casefold().split())
                    for key in ("page_title", "date_column", "table_column"))
    return anchor, columns, settings.get("pattern") or "", settings.get("period_pattern") or ""


def _url(observation):
    return observation.get("configured_url") or observation.get("url")


def _same_series(previous, current, previous_definition, definition):
    # A different publisher can give the same series a different local label.
    # A different selection rule on the very same source can pick another figure.
    if _url(previous) and _url(previous) == _url(current) and _rules(previous) != _rules(current):
        return False
    if not definition or definition is previous_definition:
        return True
    links = {s["url"] for s in definition["sources"]}
    if previous_definition:
        if _rules(previous_definition["config"]) != _rules(definition["config"]):
            return False
        old_links = {s["url"] for s in previous_definition["sources"]}
        return _url(previous) in links or _url(current) in old_links
    # Older refresh records carry their observation but no full definition.
    return not _url(previous) or _url(previous) in links


def numeric_changes(records):
    """Accept a stream of oldest-first history records, return newest changes first."""
    events = []
    previous = previous_at = previous_quantity = previous_definition = None
    definition = None
    for record in records:
        if record.get("operation") not in (None, "refresh", "save-configuration"):
            continue
        if record.get("status") not in ("ok", "partial"):
            continue
        if record.get("definition"):
            definition = record["definition"]
        current = record.get("observation") or {}
        if (definition and definition.get("kind") != "metric") or "report_url" in current:
            # A card can be repurposed, including metric → earnings → metric.
            previous = None
            continue
        quantity = _quantity(current)
        if quantity is None:
            continue

        if previous is None or quantity[1] != previous_quantity[1] or not _same_series(
                previous, current, previous_definition, definition):
            kind = "new_series" if events else "initial"
            events.append(dict(at=record["at"], kind=kind, previous=None, previous_at=None, current=current))
        elif quantity[0] != previous_quantity[0]:
            events.append(dict(at=record["at"], kind="change", previous=previous,
                               previous_at=previous_at, current=current))

        previous, previous_at, previous_quantity = current, record["at"], quantity
        previous_definition = definition

    events.reverse()
    return events
