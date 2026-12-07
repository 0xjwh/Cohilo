"""Dashboard persistence and an offline, transactionally consistent SQLite import."""

import hashlib
import json
import sqlite3
import zlib
from contextlib import closing, contextmanager
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from .domain.store import BoardRepository


class _BoardSession:
    """Translate parameter markers in the board's fixed SQL statements to psycopg format."""

    def __init__(self, connection):
        self.db = connection

    def execute(self, statement, values=()):
        return self.db.execute(statement.replace("?", "%s"), values)


class DashboardStore(BoardRepository):
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def transaction(self, *, write):
        with psycopg.connect(self.dsn) as db:
            if not write:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL search_path TO pg_catalog, dashboard")
            if write:
                # Domain transactions are short. Source acquisition happens outside the lock.
                db.execute("SELECT pg_advisory_xact_lock(hashtextextended('dashboard.board', 0))")
            yield db

    @contextmanager
    def connection(self, write=False):
        with self.transaction(write=write) as db:
            yield _BoardSession(db)


# Only business data migrates. A process's unfinished refresh lease expires at cutover.
_COLUMNS = {
    "monitors": ("rowid", "id", "body"),
    "history": ("seq", "monitor_id", "body"),
    "notices": ("id", "monitor_id", "dedup", "title", "message", "report_url", "created_at", "read"),
    "evidence": ("hash", "compressed"),
}


def _rows(source, table):
    columns = _COLUMNS[table]
    return source.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY {columns[0]}")


def import_legacy(dsn, source):
    """Load one SQLite snapshot into an empty board. Repeating the same import is a no-op."""
    uri = Path(source).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as reader:
        reader.execute("BEGIN")
        digest = hashlib.sha256()
        counts = {}
        for table in _COLUMNS:
            digest.update(table.encode())
            counts[table] = 0
            for row in _rows(reader, table):
                if table == "evidence":
                    try:
                        original = zlib.decompress(row[1])
                    except zlib.error as exc:
                        raise ValueError("Dashboard evidence contains invalid compressed data.") from exc
                    if hashlib.sha256(original).hexdigest() != row[0]:
                        raise ValueError("Dashboard evidence failed its SHA-256 check.")
                    row = (row[0], hashlib.sha256(row[1]).hexdigest())
                digest.update(json.dumps(row, separators=(",", ":")).encode() + b"\n")
                counts[table] += 1
        snapshot = digest.hexdigest()
        with DashboardStore(dsn).transaction(write=True) as db:
            previous = db.execute("SELECT digest FROM legacy_import").fetchone()
            if previous and previous[0] == snapshot:
                return counts
            for table in _COLUMNS:
                if previous or db.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(table))).fetchone():
                    raise ValueError("Import requires an empty dashboard or the identical previously imported snapshot.")
            for table, columns in _COLUMNS.items():
                insert = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                with db.cursor() as cursor:
                    cursor.executemany(insert, _rows(reader, table))
            for table, key in (("monitors", "rowid"), ("history", "seq"), ("notices", "id")):
                if counts[table]:
                    db.execute(sql.SQL("SELECT setval(pg_get_serial_sequence(%s, %s), max({})) FROM {}").format(
                        sql.Identifier(key), sql.Identifier(table)), ("dashboard." + table, key))
            db.execute("INSERT INTO legacy_import(digest, counts) VALUES (%s, %s)", (snapshot, Jsonb(counts)))
        return counts
