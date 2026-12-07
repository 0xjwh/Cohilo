"""Immutable workbook snapshots and revisioned annual planning inputs."""

import hashlib
import json
import math
import re
from contextlib import nullcontext

import psycopg
from psycopg.types.json import Jsonb

from .domain.server import empty_snapshot


FINGERPRINT = re.compile(r"[0-9a-f]{64}")
MAX_INPUT = 10**15


class DraftConflict(Exception):
    """The snapshot or saved draft changed since the browser opened it."""


def validate_snapshot(snapshot):
    """Check identities used by the editor. Preserve every supplied source field."""
    if not isinstance(snapshot, dict):
        raise ValueError("Expected a portfolio snapshot object.")
    source = snapshot.get("source")
    fingerprint = source.get("sha256") if isinstance(source, dict) else None
    if not isinstance(fingerprint, str) or not FINGERPRINT.fullmatch(fingerprint):
        raise ValueError("The snapshot needs its original workbook SHA-256.")
    groups, years = snapshot.get("groups"), snapshot.get("planningYears")
    if not isinstance(years, list) or not years or any(type(year) is not int for year in years):
        raise ValueError("The snapshot needs its planning years.")
    if len(set(years)) != len(years) or not isinstance(groups, list):
        raise ValueError("Expected distinct planning years and asset groups.")
    row_ids = set()
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("rows"), list):
            raise ValueError("Each asset group needs its rows.")
        for row in group["rows"]:
            row_id = row.get("id") if isinstance(row, dict) else None
            if not isinstance(row_id, str) or not row_id or row_id in row_ids:
                raise ValueError("Each asset needs a unique row ID.")
            row_ids.add(row_id)
    return fingerprint


def validate_draft(draft, snapshot):
    years = {str(year) for year in snapshot["planningYears"]}
    rows = {row["id"]: row for group in snapshot["groups"] for row in group["rows"]}
    if not isinstance(draft, dict) or draft.keys() - years:
        raise ValueError("The draft contains an unknown planning year.")
    for entries in draft.values():
        if not isinstance(entries, dict) or entries.keys() - rows.keys():
            raise ValueError("The draft contains an unknown holding.")
        for rid, entry in entries.items():
            if not isinstance(entry, dict) or entry.keys() != {"quantity", "unit_price"}:
                raise ValueError("Each planned holding needs quantity and unit_price fields.")
            for name, value in entry.items():
                if value is None:
                    continue
                if type(value) not in (int, float) or abs(value) > MAX_INPUT or not math.isfinite(value):
                    raise ValueError("Each input must be blank or a finite number within the allowed range.")
                debt_price = name == "unit_price" and rows[rid].get("asset_class") == "debt"
                if (debt_price and value > 0) or (not debt_price and value < 0):
                    raise ValueError("Enter a nonpositive liability price and nonnegative asset inputs.")


class PortfolioRepository:
    def __init__(self, database_url):
        self.database_url = database_url

    def snapshot(self):
        with psycopg.connect(self.database_url) as connection:
            row = connection.execute("""
                SELECT s.payload FROM portfolio_current c
                JOIN portfolio_snapshots s USING (snapshot_id)
            """).fetchone()
        return row[0] if row else empty_snapshot()

    def import_snapshot(self, payload, *, connection=None):
        fingerprint = validate_snapshot(payload)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        snapshot_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with (nullcontext(connection) if connection is not None else psycopg.connect(self.database_url)) as db:
            inserted = db.execute("""
                INSERT INTO portfolio_snapshots (snapshot_id, workbook_sha256, payload)
                VALUES (%s, %s, %s) ON CONFLICT (snapshot_id) DO NOTHING RETURNING snapshot_id
            """, (snapshot_id, fingerprint, Jsonb(payload))).fetchone()
            if inserted:
                db.execute("""
                    INSERT INTO portfolio_current (singleton, snapshot_id) VALUES (true, %s)
                    ON CONFLICT (singleton) DO UPDATE SET snapshot_id = EXCLUDED.snapshot_id
                """, (snapshot_id,))
        return snapshot_id

    @staticmethod
    def _latest(connection, fingerprint):
        row = connection.execute("""
            SELECT revision, payload FROM portfolio_drafts WHERE workbook_sha256 = %s
            ORDER BY revision DESC LIMIT 1
        """, (fingerprint,)).fetchone()
        return {"fingerprint": fingerprint, "revision": row[0] if row else 0, "draft": row[1] if row else {}}

    def get_draft(self, fingerprint):
        with psycopg.connect(self.database_url) as connection:
            if not connection.execute(
                "SELECT 1 FROM portfolio_snapshots WHERE workbook_sha256 = %s LIMIT 1", (fingerprint,)
            ).fetchone():
                raise KeyError("Unknown workbook fingerprint.")
            return self._latest(connection, fingerprint)

    def save_draft(self, fingerprint, revision, draft):
        with psycopg.connect(self.database_url) as connection:
            current = connection.execute("""
                SELECT s.workbook_sha256, s.payload FROM portfolio_current c
                JOIN portfolio_snapshots s USING (snapshot_id) FOR UPDATE OF c
            """).fetchone()
            if current is None or current[0] != fingerprint:
                raise DraftConflict("The active workbook changed. Export your draft, then reload.")
            validate_draft(draft, current[1])
            saved = self._latest(connection, fingerprint)
            if revision != saved["revision"]:
                raise DraftConflict("A newer draft has been saved. Export your changes, then reload.")
            if saved["revision"] and saved["draft"] == draft:
                return saved
            next_revision = revision + 1
            connection.execute("""
                INSERT INTO portfolio_drafts (workbook_sha256, revision, payload) VALUES (%s, %s, %s)
            """, (fingerprint, next_revision, Jsonb(draft)))
            return {"fingerprint": fingerprint, "revision": next_revision, "draft": draft}
