"""Transactional storage shared by the chat CLI, browser, and timer worker."""
import hashlib
import json
import os
import sqlite3
import uuid
import zlib
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from research_workspace.paths import DATA

from .changes import numeric_changes


def default_db_path():
    override = os.environ.get("DASHBOARD_DB")
    return Path(override) if override else DATA / "dashboard" / "board.sqlite3"


def clock():
    return datetime.now(timezone.utc)


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def due_after(minutes, at):
    return stamp(at + timedelta(minutes=minutes)) if minutes else None


def check_interval(minutes):
    if minutes is not None and (type(minutes) is not int or not 1 <= minutes <= 525600):
        raise ValueError("interval_minutes must be null or a whole number from 1 to 525600")
    return minutes


def check_position(x, y):
    if any(type(v) is not int or not 0 <= v <= 100000 for v in (x, y)):
        raise ValueError("x and y must be whole pixels between 0 and 100000")


class ConfigurationConflict(ValueError):
    """The submitted version can no longer be applied to this watch."""


def monitor_definition(m):
    return {name: m[name] for name in ("kind", "title", "config", "sources")}


def configuration_revision(m):
    data = [m.get("config_version", 0), monitor_definition(m)]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


def notice_scope(m):
    if m.get("kind") != "earnings":
        return ""
    parts = [m["config"][name].strip().casefold() for name in ("company", "period")]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest() + ":"


class BoardRepository:
    """Board transactions shared by the SQLite and PostgreSQL stores."""

    def _get(self, db, key):
        row = db.execute("SELECT body FROM monitors WHERE id=?", (key,)).fetchone()
        if row is None:
            raise KeyError("Unknown monitor: " + str(key))
        return json.loads(row[0])

    def get(self, key):
        with self.connection() as db:
            return self._get(db, key)

    def _save(self, db, monitor):
        db.execute("UPDATE monitors SET body=? WHERE id=?", (json.dumps(monitor), monitor["id"]))

    def _new_monitor(self, db, kind, title, config, sources):
        count = db.execute("SELECT count(*) FROM monitors").fetchone()[0]
        monitor = dict(id=uuid.uuid4().hex[:12], kind=kind, title=title, config=config,
                       sources=sources, position=dict(x=count % 2 * 316, y=count // 2 * 264),
                       latest=None, status="new", last_checked=None, issues=[],
                       next_due=stamp(clock()) if config.get("interval_minutes") else None)
        db.execute("INSERT INTO monitors(id,body) VALUES(?,?)", (monitor["id"], json.dumps(monitor)))
        return monitor

    def create(self, kind, title, config, sources):
        with self.connection(True) as db:
            return self._new_monitor(db, kind, title, config, sources)

    def board(self):
        with self.connection() as db:
            monitors = [json.loads(row[0]) for row in db.execute("SELECT body FROM monitors ORDER BY rowid")]
            columns = ("id", "monitor_id", "title", "message", "report_url", "created_at", "read")
            notices = [dict(zip(columns, row)) for row in db.execute(
                "SELECT id, monitor_id, title, message, report_url, created_at, read FROM notices ORDER BY id DESC")]
            for notice in notices:
                notice["read"] = bool(notice["read"])
            return dict(monitors=monitors, notifications=notices)

    def move(self, key, x, y):
        check_position(x, y)
        with self.connection(True) as db:
            m = self._get(db, key)
            m["position"] = dict(x=x, y=y)
            self._save(db, m)
            return m["position"]

    def schedule(self, key, minutes):
        check_interval(minutes)
        with self.connection(True) as db:
            m = self._get(db, key)
            if m["config"].get("interval_minutes") != minutes:
                m["config_version"] = m.get("config_version", 0) + 1
            m["config"]["interval_minutes"] = minutes
            m["next_due"] = due_after(minutes, clock())
            self._save(db, m)
            return m

    def read_notice(self, key):
        with self.connection(True) as db:
            if not db.execute("UPDATE notices SET read=1 WHERE id=?", (key,)).rowcount:
                raise KeyError("Unknown notification")
            return {"read": True}

    def claim(self, key, due_only=False):
        now = clock()
        with self.connection(True) as db:
            m = self._get(db, key)
            if due_only and (not m["next_due"] or m["next_due"] > stamp(now)):
                return None, m
            token = uuid.uuid4().hex
            changed = db.execute("""UPDATE monitors SET lease=?,lease_until=? WHERE id=?
                    AND (lease IS NULL OR lease_until<=?)""",
                    (token, stamp(now + timedelta(minutes=20)), key, stamp(now))).rowcount
            return token if changed else None, m

    def release(self, key, token):
        with self.connection(True) as db:
            db.execute("UPDATE monitors SET lease=NULL,lease_until=NULL WHERE id=? AND lease=?", (key, token))

    def _write_result(self, db, m, now, observation, status, issues, attempts, evidence, operation):
        key = m["id"]
        m.update(status=status, issues=issues, last_checked=stamp(now),
                 next_due=due_after(m["config"].get("interval_minutes"), now))
        if observation is not None:
            m["latest"] = observation
        record = dict(at=stamp(now), operation=operation, status=status, issues=issues,
                      observation=observation, attempts=attempts)
        if operation == "save-configuration":
            record["definition"] = monitor_definition(m)
            record["revision"] = configuration_revision(m)
        db.execute("INSERT INTO history(monitor_id,body) VALUES(?,?)", (key, json.dumps(record)))
        for digest, data in evidence.items():
            db.execute("INSERT INTO evidence VALUES(?,?) ON CONFLICT (hash) DO NOTHING", (digest, zlib.compress(data)))
        if observation and observation.get("report_url"):
            release_key = m.get("notice_scope", "") + "release"
            self._notify(db, m, release_key, "Results available",
                         m["title"] + " · The publisher has linked the results.", observation["report_url"], now)
            db.execute("UPDATE notices SET report_url=? WHERE monitor_id=? AND dedup=?",
                       (observation["report_url"], key, release_key))
        self._save(db, m)
        db.execute("UPDATE monitors SET lease=NULL,lease_until=NULL WHERE id=?", (key,))
        return m

    def finish(self, key, token, sources, observation, status, issues, attempts, evidence):
        with self.connection(True) as db:
            if not db.execute("SELECT 1 FROM monitors WHERE id=? AND lease=?", (key, token)).fetchone():
                raise ValueError("Another refresh took over after the check timed out")
            m = self._get(db, key)
            if sources != m["sources"]:
                m["config_version"] = m.get("config_version", 0) + 1
            m["sources"] = sources
            return self._write_result(db, m, clock(), observation, status, issues, attempts, evidence, "refresh")

    def commit_configuration(self, key, token, revision, definition, observation, checks, evidence):
        """Commit validated settings, latest evidence and history in one transaction."""
        now = clock()
        with self.connection(True) as db:
            if key is None:
                m = self._new_monitor(db, **definition)
                m["notice_scope"] = notice_scope(m)
            else:
                m = self._get(db, key)
                lease = db.execute("SELECT lease FROM monitors WHERE id=?", (key,)).fetchone()[0]
                if lease != token or revision != configuration_revision(m):
                    raise ConfigurationConflict("The configuration changed during validation. Reload it and retry.")
                previous_scope = notice_scope(m)
                new_scope = notice_scope(definition)
                if previous_scope != new_scope:
                    # Keep historical alerts and their links when repurposing an older watch.
                    if previous_scope and not m.get("notice_scope"):
                        db.execute("""UPDATE notices SET dedup=? || dedup WHERE monitor_id=?
                                      AND (dedup='release' OR substr(dedup,1,4)='due:')""", (previous_scope, key))
                    m["notice_scope"] = new_scope
                m.update(definition)
            m["config_version"] = m.get("config_version", 0) + 1
            m["validation"] = {"at": stamp(now), "checks": checks, "revision": configuration_revision(m)}
            return self._write_result(db, m, now, observation, "ok", [], checks, evidence, "save-configuration")

    def install_source(self, key, token, source, observation, evidence):
        with self.connection(True) as db:
            if not db.execute("SELECT 1 FROM monitors WHERE id=? AND lease=?", (key, token)).fetchone():
                raise ValueError("Another check took over")
            m = self._get(db, key)
            m["config_version"] = m.get("config_version", 0) + 1
            for i, old in enumerate(m["sources"]):
                if old["url"] == source["url"] and old.get("role") == source.get("role"):
                    if old.get("discovered_from"):
                        source = {**source, "discovered_from": old["discovered_from"]}
                    m["sources"][i] = source
                    break
            else:
                if len(m["sources"]) >= 16:
                    raise ValueError("A watch can hold up to 16 sources")
                m["sources"].append(source)
            for digest, data in evidence.items():
                db.execute("INSERT INTO evidence VALUES(?,?) ON CONFLICT (hash) DO NOTHING", (digest, zlib.compress(data)))
            record = dict(at=stamp(clock()), operation="verify-source", status="ok", observation=observation,
                          issues=[], attempts=[dict(url=source["url"], outcome="verified candidate")])
            db.execute("INSERT INTO history(monitor_id,body) VALUES(?,?)", (key, json.dumps(record)))
            self._save(db, m)
            return m

    @staticmethod
    def _notify(db, m, dedup, title, message, url, now):
        db.execute("""INSERT INTO notices(monitor_id,dedup,title,message,report_url,created_at)
                      VALUES(?,?,?,?,?,?) ON CONFLICT (monitor_id,dedup) DO NOTHING""", (m["id"], dedup, title, message, url, stamp(now)))

    def check_calendar(self, now=None):
        now = now or clock()
        with self.connection(True) as db:
            for row in db.execute("SELECT body FROM monitors"):
                m = json.loads(row[0])
                latest = m.get("latest") or {}
                when = latest.get("event_at")
                if not when or latest.get("report_url") or latest.get("current_event_confirmed") is False:
                    continue
                if len(when) == 10:
                    due = now.astimezone().date().isoformat() >= when
                else:
                    moment = datetime.fromisoformat(when.replace("Z", "+00:00"))
                    due = moment.tzinfo is not None and moment <= now
                if due:
                    self._notify(db, m, m.get("notice_scope", "") + "due:" + when, "Earnings due",
                                 m["title"] + " · Scheduled for " + when, None, now)

    def history(self, key):
        with self.connection() as db:
            self._get(db, key)
            return [json.loads(row[0]) for row in db.execute(
                "SELECT body FROM history WHERE monitor_id=? ORDER BY seq DESC", (key,))]

    def changes(self, key):
        with self.connection() as db:
            self._get(db, key)
            rows = db.execute("SELECT body FROM history WHERE monitor_id=? ORDER BY seq", (key,))
            return numeric_changes(json.loads(row[0]) for row in rows)

    def snapshot(self, digest):
        with self.connection() as db:
            row = db.execute("SELECT compressed FROM evidence WHERE hash=?", (digest,)).fetchone()
            if row is None:
                raise KeyError("Unknown evidence hash")
            return zlib.decompress(row[0])


class Store(BoardRepository):
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS monitors (
                    id TEXT PRIMARY KEY, body TEXT NOT NULL,
                    lease TEXT, lease_until TEXT
                );
                CREATE TABLE IF NOT EXISTS history (
                    seq INTEGER PRIMARY KEY, monitor_id TEXT NOT NULL, body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS history_monitor ON history(monitor_id, seq);
                CREATE TABLE IF NOT EXISTS notices (
                    id INTEGER PRIMARY KEY, monitor_id TEXT NOT NULL, dedup TEXT NOT NULL,
                    title TEXT NOT NULL, message TEXT NOT NULL, report_url TEXT,
                    created_at TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(monitor_id, dedup)
                );
                CREATE TABLE IF NOT EXISTS evidence (
                    hash TEXT PRIMARY KEY, compressed BLOB NOT NULL
                );
            """)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(str(self.path), timeout=15)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db
        finally:
            db.close()
