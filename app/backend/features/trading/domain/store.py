"""Atomic, revisioned local records, separate from the immutable workbook extraction."""

from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import threading
from uuid import uuid4

from . import DEFAULT_DATA_DIR
from .coaching import analyze
from .market import FileChartCache, get_chart
from .model import DEFAULT_RULES, ConflictError, calculations, fingerprint, now, validate_rules, validate_trade


_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


def _read(path):
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Saved journal is too large.")
    return json.loads(path.read_text(), parse_constant=lambda v: (_ for _ in ()).throw(ValueError("Invalid JSON number")))


def initial_state(original=None):
    rules = deepcopy(DEFAULT_RULES)
    state = {"version": 1, "revision": 1, "rules": rules, "trades": [], "source": None, "issues": [], "formula_catalog": []}
    if original is None:
        return state
    config = original.get("config", {})
    rules["starting_balance"] = config.get("starting_balance", rules["starting_balance"])
    for key in ("strategies", "patterns", "sessions", "moods", "mistakes", "symbols", "leverage_caps"):
        rules[key] = config.get(key, [])
    state.update(source=original.get("source"), issues=original.get("issues", []), formula_catalog=original.get("formula_catalog", []))
    for row in original.get("trades", []):
        trade = deepcopy(row)
        trade.update(direction=trade["direction"].lower(), revision=1, sizing_balance=rules["starting_balance"],
                     currency="USD", currency_basis="Application assumption; workbook account currency is unspecified.",
                     created_at=now(), updated_at=now(), agent_reviews=[])
        trade.setdefault("thesis", "")
        trade.setdefault("invalidation", "")
        trade.setdefault("review_notes", "")
        trade["analysis"] = analyze(trade, rules)
        state["trades"].append(trade)
    return state


class Journal:
    """Business operations shared by the standalone and deployed journal stores."""

    def present(self, trade, rules):
        result = deepcopy(trade)
        result["calculations"] = calculations(trade, rules)
        key = fingerprint(trade, rules)
        result["analysis_stale"] = bool(result.get("analysis") and result["analysis"].get("fingerprint") != key)
        for review in result.get("agent_reviews", []):
            review.pop("evidence", None)
            review["stale"] = review.get("fingerprint") != key
        return result

    def state(self):
        state = self.load(materialize=True)
        presented = deepcopy(state)
        presented["trades"] = sorted((self.present(t, state["rules"]) for t in state["trades"]), key=lambda t: t.get("entry_time") or "", reverse=True)
        closed = [t for t in presented["trades"] if t.get("status") == "closed"]
        known = [t["calculations"]["net_pnl"] for t in closed if t["calculations"]["net_pnl"] is not None]
        currencies = sorted({t.get("currency") or "unspecified" for t in closed})
        comparable = len(currencies) <= 1
        presented["summary"] = {
            "trade_count": len(presented["trades"]), "closed_count": len(closed),
            "open_count": sum(t.get("status") == "open" for t in presented["trades"]),
            "planned_count": sum(t.get("status") == "planned" for t in presented["trades"]),
            "net_pnl": sum(known) if len(known) == len(closed) and comparable else None,
            "win_rate": sum(p > 0 for p in known) / len(known) if known and len(known) == len(closed) else None,
            "mean_trade_pnl": sum(known) / len(known) if known and len(known) == len(closed) and comparable else None,
            "incomplete_results": len(closed) - len(known),
            "currencies": currencies, "mixed_currencies": not comparable,
        }
        return presented

    def get(self, identifier):
        state = self.load()
        for trade in state["trades"]:
            if trade["id"] == identifier:
                return deepcopy(trade), deepcopy(state["rules"])
        raise KeyError("Trade not found.")

    def save_trade(self, data, revision=None):
        with self.edit() as state:
            identifier = data.get("id") if isinstance(data, dict) else None
            original = next((t for t in state["trades"] if t["id"] == identifier), None)
            if identifier and original is None:
                raise KeyError("Trade not found.")
            if original is not None and revision != original["revision"]:
                raise ConflictError("This trade changed. Reload it before saving your edits.")
            trade = validate_trade(data, original)
            trade.update(id=identifier or "trade-" + uuid4().hex, revision=(original["revision"] + 1 if original else 1), updated_at=now())
            trade.setdefault("created_at", now())
            trade.setdefault("agent_reviews", [])
            if trade["status"] != "planned" and not trade.get("sizing_balance"):
                trade["sizing_balance"] = state["rules"]["starting_balance"]
            trade["analysis"] = analyze(trade, state["rules"])
            if original is None:
                state["trades"].append(trade)
            else:
                state["trades"][state["trades"].index(original)] = trade
            state["revision"] += 1
            return self.present(trade, state["rules"])

    def save_rules(self, data, revision=None):
        with self.edit() as state:
            if revision != state["rules"]["revision"]:
                raise ConflictError("Rules changed in another view. Reload before saving.")
            rules = validate_rules(data, state["rules"])
            rules["revision"] += 1
            rules["updated_at"] = now()
            state["rules"] = rules
            for trade in state["trades"]:
                trade["analysis"] = analyze(trade, rules)
            state["revision"] += 1
            return rules

    def preview(self, data, mode=None):
        state = self.load()
        original = next((t for t in state["trades"] if isinstance(data, dict) and t["id"] == data.get("id")), None)
        trade = validate_trade(data, original)
        trade["analysis"] = analyze(trade, state["rules"], mode)
        trade["calculations"] = calculations(trade, state["rules"])
        return trade

    def save_analysis(self, identifier, *, mode=None, review=None):
        with self.edit() as state:
            trade = next((t for t in state["trades"] if t["id"] == identifier), None)
            if trade is None:
                raise KeyError("Trade not found.")
            if review is not None:
                if review["fingerprint"] != fingerprint(trade, state["rules"]):
                    raise ConflictError("The trade or rules changed while the agent was reviewing. Re-run the review for the current inputs.")
                trade.setdefault("agent_reviews", []).append(review)
            else:
                trade["analysis"] = analyze(trade, state["rules"], mode)
            state["revision"] += 1
            return self.present(trade, state["rules"])

    def get_chart(self, trade, before_days=7, after_days=7, *, refresh=False):
        return get_chart(trade, before_days, after_days, cache=self.chart_cache, refresh=refresh)


class Store(Journal):
    def __init__(self, data_dir=None):
        self.directory = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
        self.chart_cache = FileChartCache(self.directory)
        self.path = self.directory / "journal.json"
        self.source_path = self.directory / "workbook-source.json"
        with _LOCKS_GUARD:
            self.lock = _LOCKS.setdefault(str(self.directory.resolve()), threading.RLock())

    def _load(self):
        if self.path.exists():
            data = _read(self.path)
            if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("trades"), list):
                raise ValueError("Invalid saved trading journal.")
            return data
        return initial_state(_read(self.source_path) if self.source_path.exists() else None)

    def _save(self, state, previous=None):
        self.directory.mkdir(parents=True, exist_ok=True)
        if previous is not None and self.path.exists():
            history = self.directory / "history"
            history.mkdir(exist_ok=True)
            target = history / f"revision-{previous['revision']}-{uuid4().hex[:8]}.json"
            target.write_text(json.dumps(previous, indent=2, ensure_ascii=False, allow_nan=False))
        temporary = self.path.with_name("journal-" + uuid4().hex + ".tmp")
        temporary.write_text(json.dumps(state, indent=2, ensure_ascii=False, allow_nan=False))
        temporary.replace(self.path)

    def load(self, *, materialize=False):
        with self.lock:
            state = self._load()
            if materialize and not self.path.exists() and state["source"] is not None:
                self._save(state)
            return state

    @contextmanager
    def edit(self):
        with self.lock:
            state = self._load()
            previous = deepcopy(state)
            yield state
            self._save(state, previous)
