"""Valuation records, conversations, dispatch claims and explicit research handoffs."""

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from itertools import groupby
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .domain.chat import codex_binary
from .domain.workspace import Conflict, Workspace, REQUEST_STAMP, request_id
from .domain.history import TICKER
from .reviews import restore_export
from .evidence import PinnedBundle


class PostgresWorkspace(Workspace):
    """Use the native contract-checked artifact workflow with PostgreSQL private state."""

    def __init__(self, dsn, valuation_root, thread_id=None):
        self.dsn = dsn
        self.root = Path(valuation_root).resolve()
        self.identifier = hashlib.sha256(str(self.root).encode()).hexdigest()[:24]
        self.codex = codex_binary()
        if thread_id:
            linked = str(uuid.UUID(str(thread_id)))
            with psycopg.connect(self.dsn) as db:
                db.execute("INSERT INTO valuation_settings VALUES ('thread', %s) "
                           "ON CONFLICT (name) DO UPDATE SET value=EXCLUDED.value", (linked,))

    def stage_workflow(self):
        from .reviews import PostgresStageWorkflow
        return PostgresStageWorkflow(self)

    @property
    def thread(self):
        with psycopg.connect(self.dsn) as db:
            row = db.execute("SELECT value FROM valuation_settings WHERE name='thread'").fetchone()
            return row[0] if row else None

    @staticmethod
    def _index(db, record):
        db.execute("INSERT INTO valuation_records (record_id, document) VALUES (%s,%s) "
                   "ON CONFLICT (record_id) DO UPDATE SET document=EXCLUDED.document "
                   "WHERE valuation_records.document IS DISTINCT FROM EXCLUDED.document",
                   (record["id"], Jsonb(record)))

    def _remember_request(self, db, path, value, body):
        name = path.relative_to(self.root)
        rid = request_id(name.with_name("output.json"))
        checksum = hashlib.sha256(body).hexdigest()
        if json.loads(body) != value:
            raise ValueError(f"The estimation request changed during import: {name}")
        db.execute("INSERT INTO valuation_run_requests(record_id,relative_path,document,source_bytes,sha256) "
                   "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (record_id) DO NOTHING",
                   (rid, name.as_posix(), Jsonb(value), body, checksum))
        saved = db.execute("SELECT sha256 FROM valuation_run_requests WHERE record_id=%s", (rid,)).fetchone()[0]
        if saved != checksum:
            raise ValueError(f"A different estimation request already occupies {name}.")

    def save_run_request(self, path, request):
        body = (json.dumps(request, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
        with psycopg.connect(self.dsn) as db:
            self._remember_request(db, path, request, body)
        restore_export(self.root, path.relative_to(self.root), body)

    def run_requests(self, library):
        # Index newly discovered legacy requests once. SQL always supplies committed requests.
        with psycopg.connect(self.dsn) as db:
            saved = dict(db.execute("SELECT relative_path,document FROM valuation_run_requests"))
            for path in library.glob("*/runs/*/input.json"):
                name = path.relative_to(self.root).as_posix()
                if name in saved or path != path.resolve() or not path.is_file():
                    continue
                ticker, run_id = path.parents[2].name, path.parent.name
                if not TICKER.fullmatch(ticker) or not run_id.startswith(ticker + "_") or not REQUEST_STAMP.fullmatch(run_id[len(ticker)+1:]):
                    continue
                body = path.read_bytes()
                try:
                    request = json.loads(body)
                    self.validate_request(request)
                    if request["inputs"] != {"ticker": ticker} or request["run_id"] != run_id:
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
                self._remember_request(db, path, request, body)
                saved[name] = request
        yield from ((self.root / name, request) for name, request in saved.items())

    def attachment(self, rid, relative):
        with psycopg.connect(self.dsn) as db:
            row = db.execute("SELECT source_bytes FROM valuation_run_requests "
                             "WHERE record_id=%s AND relative_path=%s", (rid, relative)).fetchone()
        if row:
            return restore_export(self.root, relative, row[0])
        return super().attachment(rid, relative)

    def index_records(self):
        records = self.records()
        known = {(record["ticker"], record["id"]) for record in records}
        library = self.root / "StockValution"
        for directory in library.glob("*/reviews/*"):
            key = (directory.parents[1].name, directory.name)
            if ((directory / "state.json").exists() or (directory / "revisions").is_dir()) and key not in known:
                raise ValueError(f"Review {directory.name} has no corresponding valuation record in {key[0]}.")
        stages = self.stage_workflow()
        for record in records:
            with stages.locked(record):
                pass
        return {"indexed_records": len(records)}

    def records(self):
        # Validate files on every listing; an index entry cannot release a stale result.
        records = super().records()
        with psycopg.connect(self.dsn) as db:
            for record in records:
                self._index(db, record)
        return records

    def messages(self, rid):
        with psycopg.connect(self.dsn) as db:
            rows = db.execute("SELECT role, content FROM valuation_messages WHERE record_id=%s ORDER BY position",
                              (rid,))
            return [{"role": role, "content": content} for role, content in rows]

    @staticmethod
    def _lock_chat(db, rid):
        # A conversation may have no rows yet; the lock still serializes its first turn.
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("valuation-chat:" + rid,))

    def save_turn(self, rid, before, question, reply):
        with psycopg.connect(self.dsn) as db:
            self._lock_chat(db, rid)
            count = db.execute("SELECT count(*) FROM valuation_messages WHERE record_id=%s", (rid,)).fetchone()[0]
            if count != before:
                raise Conflict("Another reply arrived first. Reopen the conversation and try again.")
            db.execute("INSERT INTO valuation_messages VALUES (%s,%s,'user',%s), (%s,%s,'assistant',%s)",
                       (rid, count, question, rid, count + 1, reply))

    def dispatch_statuses(self):
        with psycopg.connect(self.dsn) as db:
            return dict(db.execute("SELECT record_id, status FROM valuation_dispatches"))

    def mark_dispatch(self, rid, status):
        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE valuation_dispatches SET status=%s WHERE record_id=%s", (status, rid))

    def claim_dispatch(self, rid):
        with psycopg.connect(self.dsn) as db:
            result = db.execute("INSERT INTO valuation_dispatches VALUES (%s, 'sending') ON CONFLICT DO NOTHING",
                                (rid,))
            if not result.rowcount:
                raise Conflict("This request has already been handed off. Check the linked chat.")

    def release_dispatch(self, rid):
        with psycopg.connect(self.dsn) as db:
            db.execute("DELETE FROM valuation_dispatches WHERE record_id=%s", (rid,))

    def import_private_state(self, source_sqlite: Path):
        """Read one consistent SQLite snapshot; append matching history, preserve live settings."""
        source = Path(source_sqlite).resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Missing valuation state: {source}")
        inserted = {"settings": 0, "dispatches": 0, "messages": 0}
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as old, psycopg.connect(self.dsn) as db:
            old.execute("PRAGMA trusted_schema=OFF")
            old.execute("BEGIN")
            for name, value in old.execute("SELECT name, value FROM settings"):
                inserted["settings"] += db.execute("INSERT INTO valuation_settings VALUES (%s,%s) "
                                                   "ON CONFLICT DO NOTHING", (name, value)).rowcount
            for rid, status in old.execute("SELECT record, status FROM dispatches"):
                inserted["dispatches"] += db.execute("INSERT INTO valuation_dispatches VALUES (%s,%s) "
                                                     "ON CONFLICT DO NOTHING", (rid, status)).rowcount
            messages = old.execute("SELECT record, role, content FROM messages ORDER BY record, id")
            for rid, turns in groupby(messages, key=lambda row: row[0]):
                self._lock_chat(db, rid)
                existing = db.execute("SELECT role, content FROM valuation_messages WHERE record_id=%s "
                                      "ORDER BY position", (rid,)).fetchall()
                for position, (_, role, content) in enumerate(turns):
                    if position < len(existing):
                        if existing[position] != (role, content):
                            raise ValueError(f"Conflicting saved message {position} for {rid}.")
                        continue
                    db.execute("INSERT INTO valuation_messages VALUES (%s,%s,%s,%s)", (rid, position, role, content))
                    inserted["messages"] += 1
        return inserted


    @staticmethod
    def _pins(db, record_id):
        rows = db.execute("SELECT hub_id, revision, linked_at, bundle FROM valuation_hub_links "
                          "WHERE record_id=%s ORDER BY linked_at, hub_id, revision", (record_id,))
        return [PinnedBundle(*row) for row in rows]

    def linked_bundles(self, record_id):
        with psycopg.connect(self.dsn) as db:
            return self._pins(db, record_id)

    def pin_bundle(self, record_id, hub_id, revision, bundle):
        with psycopg.connect(self.dsn) as db:
            db.execute("INSERT INTO valuation_hub_links (record_id, hub_id, revision, bundle) VALUES (%s,%s,%s,%s) "
                       "ON CONFLICT DO NOTHING", (record_id, hub_id, revision, Jsonb(bundle)))
            return self._pins(db, record_id)

    def unpin_bundle(self, record_id, hub_id, revision):
        with psycopg.connect(self.dsn) as db:
            db.execute("DELETE FROM valuation_hub_links WHERE record_id=%s AND hub_id=%s AND revision=%s",
                       (record_id, hub_id, revision))
            return self._pins(db, record_id)
