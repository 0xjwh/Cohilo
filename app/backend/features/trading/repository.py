"""PostgreSQL journal revisions, chart evidence and explicit local journal import."""

import hashlib
import json
import re
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .domain.store import Journal, initial_state


def _journal_lock(db):
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended('trading.journal', 0))")


def _latest(db):
    row = db.execute("SELECT body FROM trading.journal_versions ORDER BY revision DESC LIMIT 1").fetchone()
    return row[0] if row else initial_state()


class _ChartSession:
    def __init__(self, db):
        self.db = db

    def read_attempt(self, key):
        row = self.db.execute("SELECT attempt FROM trading.chart_attempts WHERE request_key=%s", (key,)).fetchone()
        if row is None:
            raise FileNotFoundError("No saved chart request")
        return row[0]

    def read_evidence(self, digest):
        row = self.db.execute("SELECT content FROM trading.chart_evidence WHERE hash=%s", (digest,)).fetchone()
        if row is None:
            raise FileNotFoundError("No saved candle response")
        return row[0]

    def save_attempt(self, key, attempt, raw):
        digest = attempt.get("raw_sha256")
        if raw is not None:
            self.db.execute("INSERT INTO trading.chart_evidence VALUES (%s, %s) ON CONFLICT DO NOTHING", (digest, raw))
        self.db.execute("""
            INSERT INTO trading.chart_attempts VALUES (%s, %s, %s)
            ON CONFLICT (request_key) DO UPDATE SET attempt=EXCLUDED.attempt, evidence_hash=EXCLUDED.evidence_hash
        """, (key, Jsonb(attempt), digest))


class ChartCache:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def transaction(self, key, refresh):
        with psycopg.connect(self.dsn) as db:
            if refresh:
                # Imports acquire this lock exclusively. Only identical chart windows wait for one another.
                db.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended('trading.import', 0))")
                db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("trading.chart." + key,))
            yield _ChartSession(db)


class TradingStore(Journal):
    def __init__(self, dsn):
        self.dsn = dsn
        self.chart_cache = ChartCache(dsn)

    def load(self, *, materialize=False):
        with psycopg.connect(self.dsn) as db:
            return _latest(db)

    @contextmanager
    def edit(self):
        with psycopg.connect(self.dsn) as db:
            _journal_lock(db)
            state = _latest(db)
            yield state
            db.execute("INSERT INTO trading.journal_versions VALUES (%s, %s)", (state["revision"], Jsonb(state)))


def _files(directory):
    if not directory.is_dir():
        raise ValueError("Trading import source must be an existing journal directory.")
    paths = []
    for name in ("journal.json", "workbook-source.json", "history", "market-cache"):
        path = directory / name
        if path.is_symlink():
            raise ValueError(f"A trading import source may not be a symlink: {name}")
        if path.is_dir() and name in {"history", "market-cache"}:
            paths.extend(path.glob("*.json"))
        elif path.is_file() and name in {"journal.json", "workbook-source.json"}:
            paths.append(path)
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular trading evidence file: {path.name}")
    if not paths:
        raise ValueError("No journal, workbook extraction, history or chart files were found.")
    return sorted(paths)


def _store_version(db, path, state):
    if (not isinstance(state, dict) or state.get("version") != 1 or type(state.get("revision")) is not int
            or state["revision"] < 1 or not isinstance(state.get("trades"), list) or not isinstance(state.get("rules"), dict)):
        raise ValueError(f"Invalid trading journal snapshot: {path}")
    revision = state["revision"]
    prior = db.execute("SELECT body FROM trading.journal_versions WHERE revision=%s", (revision,)).fetchone()
    if prior:
        if prior[0] != state:
            raise ValueError(f"Conflicting trading journal snapshots at revision {revision}.")
    else:
        db.execute("INSERT INTO trading.journal_versions VALUES (%s, %s)", (revision, Jsonb(state)))


def import_legacy(dsn, source):
    """Import a stopped standalone journal, its historical snapshots, original extraction and chart evidence."""
    directory = Path(source).resolve(strict=True)
    paths = _files(directory)
    hashes = {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    counts = {"files": len(hashes), "revisions": 0, "chart_requests": 0, "chart_responses": 0}
    with psycopg.connect(dsn) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('trading.import', 0))")
        _journal_lock(db)
        previous = db.execute("SELECT digest, counts FROM trading.legacy_import").fetchone()
        if previous and previous[0] == digest:
            return previous[1]
        occupied = db.execute("""SELECT EXISTS (SELECT 1 FROM trading.journal_versions)
                                      OR EXISTS (SELECT 1 FROM trading.chart_attempts)
                                      OR EXISTS (SELECT 1 FROM trading.chart_evidence)
                                      OR EXISTS (SELECT 1 FROM trading.import_files)""").fetchone()[0]
        if previous or occupied:
            raise ValueError("Import requires an empty trading store or the identical previously imported directory.")

        # Preserve bytes before interpreting documents. Use the staged bytes throughout the import.
        for rel, expected in hashes.items():
            raw = (directory / rel).read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError(f"Trading source changed during import: {rel}")
            db.execute("INSERT INTO trading.import_files VALUES (%s, %s, %s)", (rel, expected, raw))
            if rel.startswith("market-cache/") and rel.endswith(".raw.json"):
                if rel != f"market-cache/{expected}.raw.json":
                    raise ValueError(f"Trading chart evidence hash mismatch: {rel}")
                db.execute("INSERT INTO trading.chart_evidence VALUES (%s, %s)", (expected, raw))
                counts["chart_responses"] += 1

        current = None
        workbook = None
        for rel in hashes:
            if rel.endswith(".raw.json"):
                continue
            raw = db.execute("SELECT content FROM trading.import_files WHERE path=%s", (rel,)).fetchone()[0]
            document = json.loads(raw)
            if rel == "journal.json":
                current = document
            elif rel == "workbook-source.json":
                workbook = document
            elif rel.startswith("history/"):
                _store_version(db, rel, document)
            elif rel.startswith("market-cache/"):
                key = Path(rel).stem
                url = document.get("url") if isinstance(document, dict) else None
                if not isinstance(url, str) or not re.fullmatch(r"[0-9a-f]{64}", key) or hashlib.sha256(url.encode()).hexdigest() != key:
                    raise ValueError(f"Invalid trading chart request identity: {rel}")
                if not document.get("error") and not document.get("raw_sha256"):
                    raise ValueError(f"Missing original response for trading chart: {rel}")
                evidence = document.get("raw_sha256")
                if evidence is not None and f"market-cache/{evidence}.raw.json" not in hashes:
                    raise ValueError(f"Trading chart references a missing original response: {rel}")
                _ChartSession(db).save_attempt(key, document, None)
                counts["chart_requests"] += 1
        if current is None and workbook is not None:
            current = initial_state(workbook)
        latest = db.execute("SELECT max(revision) FROM trading.journal_versions").fetchone()[0]
        if current is not None:
            _store_version(db, "journal.json", current)
        if latest is not None and (current is None or current["revision"] < latest):
            raise ValueError("Trading history has a revision beyond the current journal.")
        counts["revisions"] = db.execute("SELECT count(*) FROM trading.journal_versions").fetchone()[0]
        db.execute("INSERT INTO trading.legacy_import(digest, counts) VALUES (%s, %s)", (digest, Jsonb(counts)))
    return counts
