"""Journal validation and transparent calculations adapted from the source workbook."""

from datetime import datetime, timezone
import hashlib
import json
import math
import re


def now():
    return datetime.now(timezone.utc).isoformat()


def fingerprint(trade, rules):
    fields = {k: v for k, v in trade.items() if k not in {
        "analysis", "agent_reviews", "calculations", "updated_at", "created_at", "revision"
    }}
    return hashlib.sha256(json.dumps([fields, rules], sort_keys=True, allow_nan=False).encode()).hexdigest()


DEFAULT_RULES = {
    "starting_balance": 10000.0,
    "max_risk_fraction": 0.01,
    "minimum_reward_risk": 2.0,
    "max_leverage": 10.0,
    "require_thesis": True,
    "require_stop_loss": True,
    "chart_context_days": 7,
    "revision": 1,
    "origin": "Starting balance from Journal!B2 when imported. Other thresholds are editable app defaults, not workbook rules.",
}

NUMERIC_FIELDS = {
    "entry_price", "stop_loss", "take_profit", "risk_fraction", "leverage_cap",
    "target_risk_override", "commission", "exit_price", "mae_price", "mfe_price",
    "future_extreme_price", "quantity",
}
TEXT_FIELDS = {
    "symbol", "direction", "status", "strategy", "pattern", "entry_time", "exit_time",
    "session", "mood", "mistake", "setup_url", "notes", "thesis", "invalidation", "review_notes",
    "timezone", "currency",
}


class ValidationError(ValueError):
    pass


class ConflictError(ValueError):
    pass


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValidationError("Use an ISO date or timestamp for trade times.") from exc


def validate_trade(data, original=None):
    if not isinstance(data, dict):
        raise ValidationError("Trade must be an object.")
    result = dict(original or {})
    for key in NUMERIC_FIELDS | TEXT_FIELDS:
        if key in data:
            result[key] = data[key]
    for key in TEXT_FIELDS:
        value = result.get(key)
        if value is not None and (not isinstance(value, str) or len(value) > 10000):
            raise ValidationError(f"{key} must be text of at most 10,000 characters.")
    result["symbol"] = (result.get("symbol") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9./:^_-]{0,29}", result["symbol"]):
        raise ValidationError("Enter a valid ticker or pair, such as BTC/USD.")
    if result.get("direction") not in {"long", "short"}:
        raise ValidationError("Direction must be long or short.")
    if result.get("status") not in {"planned", "open", "closed"}:
        raise ValidationError("Status must be planned, open or closed.")
    for key in NUMERIC_FIELDS:
        value = result.get(key)
        if value is None or value == "":
            result[key] = None
            continue
        if not numeric(value) or value < 0 or (key != "commission" and value == 0):
            raise ValidationError(f"{key} must be a positive finite number (commission may be zero).")
    if result.get("risk_fraction") is not None and result["risk_fraction"] > 1:
        raise ValidationError("Risk fraction must be at most 1 (100%).")
    if result.get("entry_price") is None and result["status"] != "planned":
        raise ValidationError("Entry price is required.")
    entry = parse_time(result.get("entry_time"))
    exit_time = parse_time(result.get("exit_time"))
    if not entry and result["status"] != "planned":
        raise ValidationError("Entry date or time is required.")
    if result["status"] == "closed" and (not exit_time or result.get("exit_price") is None):
        raise ValidationError("A closed trade needs an exit price and exit time.")
    if result["status"] != "closed" and (exit_time or result.get("exit_price") is not None):
        raise ValidationError("Only a closed trade can have an exit price or exit time.")
    if entry and exit_time:
        if bool(entry.tzinfo) != bool(exit_time.tzinfo):
            raise ValidationError("Entry and exit must use the same timezone convention.")
        if exit_time < entry:
            raise ValidationError("Exit time must be on or after entry time.")
    result.setdefault("timezone", "unspecified")
    result.setdefault("currency", "USD")
    if not re.fullmatch(r"[A-Z]{3}", result.get("currency") or ""):
        raise ValidationError("Account currency must be a three-letter code, such as USD.")
    return result


def validate_rules(data, current):
    if not isinstance(data, dict):
        raise ValidationError("Rules must be an object.")
    rules = dict(current)
    for key in ("starting_balance", "max_risk_fraction", "minimum_reward_risk", "max_leverage", "chart_context_days"):
        if key in data:
            if not numeric(data[key]) or data[key] <= 0:
                raise ValidationError(f"{key} must be a positive finite number.")
            rules[key] = data[key]
    if rules["max_risk_fraction"] > 1:
        raise ValidationError("Maximum risk must be at most 100%.")
    if not 1 <= rules["chart_context_days"] <= 90 or int(rules["chart_context_days"]) != rules["chart_context_days"]:
        raise ValidationError("Chart context must be a whole number from 1 to 90 days.")
    for key in ("require_thesis", "require_stop_loss"):
        if key in data:
            if not isinstance(data[key], bool):
                raise ValidationError(f"{key} must be true or false.")
            rules[key] = data[key]
    for key in ("strategies", "patterns", "sessions", "moods", "mistakes", "symbols"):
        if key in data:
            values = data[key]
            if not isinstance(values, list) or len(values) > 100 or any(
                not isinstance(item, str) or not item.strip() or len(item) > 100 for item in values
            ):
                raise ValidationError(f"{key} must contain up to 100 nonempty labels, at most 100 characters each.")
            rules[key] = list(dict.fromkeys(item.strip() for item in values))
    return rules


def calculations(trade, rules):
    """Workbook risk sizing. Null means an input is missing, never an assumed zero."""
    entry = trade.get("entry_price")
    stop = trade.get("stop_loss")
    target = trade.get("take_profit")
    sign = 1 if trade.get("direction") == "long" else -1
    balance = trade.get("sizing_balance") or rules["starting_balance"]
    risk = trade.get("target_risk_override")
    if risk is None and trade.get("risk_fraction") is not None:
        risk = balance * trade["risk_fraction"]
    stop_distance = abs(entry - stop) if entry and stop else None
    target_distance = sign * (target - entry) if entry and target else None
    size = risk / stop_distance if risk is not None and stop_distance else None
    notional = size * entry if size is not None and entry else None
    leverage = notional / balance if notional is not None and balance else None
    cap = trade.get("leverage_cap")
    # A leverage cap limits position size; do not infer a position from a zero stop distance.
    if size is not None and cap is not None:
        size = min(size, balance * cap / entry)
        notional = size * entry
        leverage = notional / balance
    if trade.get("quantity"):
        size = trade["quantity"]
        notional = size * entry if entry else None
        leverage = notional / balance if notional is not None else None
    required_leverage = entry / stop_distance if entry and stop_distance else None
    selected_leverage = min(required_leverage, cap) if required_leverage and cap else None
    actual_risk = size * stop_distance if size is not None and stop_distance is not None else None
    exit_price = trade.get("exit_price") if trade.get("status") == "closed" else None
    gross = sign * (exit_price - entry) * size if exit_price is not None and size is not None else None
    fee = trade.get("commission")
    net = gross - fee if gross is not None and fee is not None else None
    holding = None
    try:
        a, b = parse_time(trade.get("entry_time")), parse_time(trade.get("exit_time"))
        if a and b and bool(a.tzinfo) == bool(b.tzinfo):
            holding = (b - a).total_seconds() / 3600
    except ValidationError:
        pass
    def excursion(price, favorable):
        if price is None or not stop_distance:
            return None
        return sign * (price - entry) / stop_distance * (1 if favorable else -1)
    result = {
        "risk_budget": risk, "actual_risk": actual_risk, "stop_distance": stop_distance,
        "target_distance": target_distance, "position_size": size, "notional": notional,
        "effective_leverage": leverage,
        "required_leverage": required_leverage, "selected_leverage": selected_leverage,
        "margin": notional / selected_leverage if notional is not None and selected_leverage else None,
        "planned_reward_risk": target_distance / stop_distance if target_distance is not None and stop_distance else None,
        "gross_pnl": gross, "net_pnl": net,
        "realized_r": net / actual_risk if net is not None and actual_risk else None,
        "risk_budget_multiple": net / risk if net is not None and risk else None,
        "return_fraction": net / balance if net is not None and balance else None,
        "mae_r": excursion(trade.get("mae_price"), False),
        "mfe_r": excursion(trade.get("mfe_price"), True),
        "source_mae_fraction": trade.get("cached_calculations", {}).get("mae_fraction"),
        "source_mfe_fraction": trade.get("cached_calculations", {}).get("mfe_fraction"),
        "holding_hours": holding,
        "break_even_win_rate": stop_distance / (stop_distance + target_distance) if stop_distance and target_distance is not None and target_distance >= 0 else None,
        "sizing_balance": balance,
        "quantity_basis": "entered executed quantity" if trade.get("quantity") else "workbook risk-derived quantity",
        "risk_fraction": actual_risk / balance if actual_risk is not None and balance else None,
    }
    return {key: round(value, 10) if isinstance(value, float) else value for key, value in result.items()}
