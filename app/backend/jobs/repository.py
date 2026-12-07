"""PostgreSQL job ownership, attempt leases and idempotent result commits.

A worker receives its attempt token only when claiming a job. The database stores
its hash and retains attempt history after retries. Expiry is reconciled on reads
and claims, so process restarts and inactive browser sessions cannot hide a lost
worker indefinitely. Retries are explicit: an uncertain agent run is never
silently executed twice.
"""

import hashlib
import hmac
import json
import re
import secrets
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Literal, get_args

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ACTIVE = frozenset({'queued', 'running'})
RETRYABLE = frozenset({'failed', 'timed_out'})
DIGEST = re.compile(r'^[a-f0-9]{64}$')
BillingMode = Literal['codex', 'api']


class JobNotFound(KeyError):
    """The selected durable job does not exist."""


class JobConflict(Exception):
    """The job or attempt has changed; the operation must not be repeated blindly."""


@dataclass(frozen=True)
class Claim:
    job: dict
    attempt_id: str
    token: str


_SELECT = """
    SELECT j.job_id, j.feature, j.record_id, j.stage, j.request, j.request_hash, j.billing_mode,
           j.status, j.created_at, j.updated_at, j.queue_expires_at, j.attempt_id,
           j.attempt_count, j.finished_at, j.result_digest, j.error,
           a.worker_id, a.started_at, a.heartbeat_at, a.lease_expires_at,
           a.deadline, a.progress, a.token_hash
    FROM agent_jobs j
    LEFT JOIN agent_job_attempts a ON a.attempt_id = j.attempt_id
"""


def _document(value):
    if not isinstance(value, dict):
        raise ValueError('A job document must be a JSON object.')
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _text(value, name, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f'{name} must contain between 1 and {limit} characters.')
    return value


def _public(row):
    result = {key: value for key, value in row.items() if key not in {'token_hash', 'request_hash', 'result'}}
    for key, value in result.items():
        if isinstance(value, datetime):
            result[key] = value.isoformat().replace('+00:00', 'Z')
        elif isinstance(value, uuid.UUID):
            result[key] = str(value)
    return result


def public_job(job):
    """Serialize execution status without frozen internal paths or input documents."""
    return {key: value for key, value in job.items() if key != 'request'}


class JobRepository:
    def __init__(self, dsn, *, lease_seconds=120, run_timeout_seconds=1800, queue_timeout_seconds=3600):
        self.dsn = dsn
        for name, value in (('lease_seconds', lease_seconds), ('run_timeout_seconds', run_timeout_seconds),
                            ('queue_timeout_seconds', queue_timeout_seconds)):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f'{name} must be a positive integer.')
            setattr(self, name, value)

    def _connect(self):
        return psycopg.connect(self.dsn, row_factory=dict_row)

    @staticmethod
    def _now(db):
        return db.execute('SELECT clock_timestamp() AS value').fetchone()['value']

    @staticmethod
    def _row(db, job_id, *, lock=False):
        row = db.execute(_SELECT + ' WHERE j.job_id = %s' + (' FOR UPDATE OF j' if lock else ''),
                         (job_id,)).fetchone()
        if row is None:
            raise JobNotFound('This agent job could not be found.')
        return row

    def _expire(self, db, job_id=None):
        """Lock job before attempt everywhere, and avoid waiting on another claim."""
        condition = ' AND j.job_id = %s' if job_id is not None else ''
        rows = db.execute(_SELECT + """
            WHERE ((j.status = 'queued' AND j.queue_expires_at <= clock_timestamp())
                OR (j.status = 'running' AND
                    (a.lease_expires_at <= clock_timestamp() OR a.deadline <= clock_timestamp())))
        """ + condition + ' FOR UPDATE OF j SKIP LOCKED', (job_id,) if job_id is not None else ()).fetchall()
        for row in rows:
            if row['status'] == 'queued':
                reason = 'No worker claimed this job before its queue deadline. Retry when a worker is available.'
            elif row['deadline'] <= self._now(db):
                reason = 'The agent exceeded the allowed execution time. Review the attempt before retrying.'
            else:
                reason = 'The worker heartbeat expired. Its result is unconfirmed; review the attempt before retrying.'
            self._terminal(db, row, 'timed_out', error=reason)

    @staticmethod
    def _terminal(db, row, status, *, error=None, result=None, result_digest=None):
        db.execute("""
            UPDATE agent_jobs SET status=%s, error=%s, result=%s, result_digest=%s,
                updated_at=clock_timestamp(), finished_at=clock_timestamp()
            WHERE job_id=%s
        """, (status, error, Jsonb(result) if result is not None else None, result_digest, row['job_id']))
        if row['attempt_id'] is not None:
            db.execute("""
                UPDATE agent_job_attempts SET status=%s, error=%s, result_digest=%s,
                    finished_at=clock_timestamp() WHERE attempt_id=%s
            """, (status, error, result_digest, row['attempt_id']))

    def execution_preferences(self):
        with self._connect() as db:
            return db.execute("SELECT use_api, revision FROM agent_execution_preferences WHERE singleton").fetchone()

    def set_execution_preferences(self, use_api, expected_revision):
        if type(use_api) is not bool or type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("Supply a boolean billing preference and a nonnegative revision.")
        with self._connect() as db:
            updated = db.execute("""
                UPDATE agent_execution_preferences
                SET use_api=%s, revision=revision + (use_api IS DISTINCT FROM %s)::integer
                WHERE singleton AND revision=%s RETURNING use_api, revision
            """, (use_api, use_api, expected_revision)).fetchone()
            if updated is None:
                raise JobConflict("The agent billing preference changed in another session. Reload before saving.")
            return updated

    def enqueue(self, job_id, record_id, stage, request, *, feature='valuation'):
        _text(job_id, 'Job ID', 200)
        _text(record_id, 'Record ID', 200)
        _text(stage, 'Stage', 100)
        _text(feature, 'Feature', 100)
        digest = _document(request)
        try:
            with self._connect() as db:
                self._expire(db)
                db.execute("""
                    INSERT INTO agent_jobs (job_id, feature, record_id, stage, request, request_hash,
                                            status, queue_expires_at, billing_mode)
                    SELECT %s,%s,%s,%s,%s,%s,'queued',clock_timestamp() + %s,
                           CASE WHEN use_api THEN 'api' ELSE 'codex' END
                    FROM agent_execution_preferences WHERE singleton FOR SHARE
                    ON CONFLICT (job_id) DO NOTHING
                """, (job_id, feature, record_id, stage, Jsonb(request), digest,
                      timedelta(seconds=self.queue_timeout_seconds)))
                row = self._row(db, job_id, lock=True)
                if (row['request_hash'] != digest or row['record_id'] != record_id
                        or row['stage'] != stage or row['feature'] != feature):
                    raise JobConflict('This job ID already belongs to a different immutable request.')
                return _public(row)
        except psycopg.errors.UniqueViolation as error:
            raise JobConflict('This stage already has an active job. Cancel or finish it before starting another.') from error

    def get(self, job_id):
        with self._connect() as db:
            self._expire(db, job_id)
            return _public(self._row(db, job_id))

    def get_result(self, job_id):
        """Load the validated result separately from lightweight job status."""
        with self._connect() as db:
            row = self._row(db, job_id)
            if row['status'] != 'succeeded':
                raise JobConflict('This job has no completed result.')
            return db.execute('SELECT result FROM agent_jobs WHERE job_id=%s', (job_id,)).fetchone()['result']

    def for_record(self, record_id, *, feature='valuation'):
        with self._connect() as db:
            self._expire(db)
            return [_public(row) for row in db.execute(
                _SELECT + ' WHERE j.record_id=%s AND j.feature=%s ORDER BY j.created_at,j.job_id',
                (record_id, feature))]

    def claim(self, worker_id, *, feature='valuation', billing_modes=('codex',)):
        _text(worker_id, 'Worker ID', 200)
        if (not isinstance(billing_modes, (tuple, list)) or not 1 <= len(billing_modes) <= 2
                or any(mode not in get_args(BillingMode) for mode in billing_modes)):
            raise ValueError("Choose the billing modes supported by this worker.")
        with self._connect() as db:
            self._expire(db)
            row = db.execute("""
                SELECT * FROM agent_jobs WHERE status='queued' AND feature=%s AND billing_mode=ANY(%s::text[])
                ORDER BY created_at,job_id FOR UPDATE SKIP LOCKED LIMIT 1
            """, (feature, list(billing_modes))).fetchone()
            if row is None:
                return None
            attempt_id, token = uuid.uuid4(), secrets.token_urlsafe(32)
            timestamp = self._now(db)
            deadline = timestamp + timedelta(seconds=self.run_timeout_seconds)
            lease = min(deadline, timestamp + timedelta(seconds=self.lease_seconds))
            db.execute("""
                INSERT INTO agent_job_attempts
                    (attempt_id, job_id, ordinal, worker_id, token_hash, status, started_at,
                     heartbeat_at, lease_expires_at, deadline)
                VALUES (%s,%s,%s,%s,%s,'running',%s,%s,%s,%s)
            """, (attempt_id, row['job_id'], row['attempt_count'] + 1, worker_id,
                  hashlib.sha256(token.encode()).hexdigest(), timestamp, timestamp, lease, deadline))
            db.execute("""
                UPDATE agent_jobs SET status='running', attempt_id=%s, attempt_count=attempt_count+1,
                    updated_at=%s, finished_at=NULL, error=NULL WHERE job_id=%s
            """, (attempt_id, timestamp, row['job_id']))
            return Claim(_public(self._row(db, row['job_id'])), str(attempt_id), token)

    @staticmethod
    def _authenticate(row, attempt_id, token):
        if (not isinstance(token, str) or not 1 <= len(token) <= 512
                or str(row['attempt_id']) != str(attempt_id)
                or not row['token_hash']
                or not hmac.compare_digest(row['token_hash'], hashlib.sha256(token.encode()).hexdigest())):
            raise JobConflict('This worker attempt is invalid or has been replaced.')

    @contextmanager
    def locked_attempt(self, job_id, attempt_id, token, *, allowed_statuses=('running',)):
        """Yield (connection, raw row) under the job lock for a checked worker attempt.

        The row contains the token hash; callers must never serialize it. Expiry
        is committed before rejecting a stale worker. An exception raised by the
        caller inside this context rolls back that caller's SQL changes.
        """
        error = None
        with self._connect() as db:
            self._expire(db, job_id)
            row = self._row(db, job_id, lock=True)
            # A concurrent transaction may have owned the row during the sweep.
            # Reconcile again once we own it, before accepting a worker message.
            self._expire(db, job_id)
            row = self._row(db, job_id)
            try:
                self._authenticate(row, attempt_id, token)
                if row['status'] not in allowed_statuses:
                    raise JobConflict(f'This job is {row["status"]}; this attempt cannot update it.')
            except JobConflict as exc:
                error = exc
            else:
                yield db, row
        if error is not None:
            raise error

    def heartbeat(self, job_id, attempt_id, token, progress=None):
        if progress is not None:
            _text(progress, 'Progress', 1000)
        with self.locked_attempt(job_id, attempt_id, token) as (db, row):
            timestamp = self._now(db)
            lease = min(row['deadline'], timestamp + timedelta(seconds=self.lease_seconds))
            db.execute("""
                UPDATE agent_job_attempts SET heartbeat_at=%s, lease_expires_at=%s,
                    progress=COALESCE(%s,progress) WHERE attempt_id=%s
            """, (timestamp, lease, progress, row['attempt_id']))
            db.execute('UPDATE agent_jobs SET updated_at=%s WHERE job_id=%s', (timestamp, job_id))
            return _public(self._row(db, job_id))

    def complete(self, job_id, attempt_id, token, result, result_digest, *, validate: Callable[[], None] | None = None):
        _document(result)
        if not isinstance(result_digest, str) or not DIGEST.fullmatch(result_digest):
            raise ValueError('A result must include its SHA-256 digest.')
        with self.locked_attempt(job_id, attempt_id, token, allowed_statuses=('running', 'succeeded')) as (db, row):
            if row['status'] == 'succeeded':
                saved = db.execute('SELECT result FROM agent_jobs WHERE job_id=%s', (job_id,)).fetchone()['result']
                if row['result_digest'] != result_digest or saved != result:
                    raise JobConflict('This attempt already completed with a different result.')
                return _public(row)
            if validate is not None:
                validate()
            # Validation may take time. A late result must not commit merely
            # because the request acquired the lock before its deadline.
            timestamp = self._now(db)
            if row['deadline'] <= timestamp or row['lease_expires_at'] <= timestamp:
                raise JobConflict('This attempt expired while validating its result.')
            self._terminal(db, row, 'succeeded', result=result, result_digest=result_digest)
            return _public(self._row(db, job_id))

    def fail(self, job_id, attempt_id, token, error):
        _text(error, 'Failure reason', 4000)
        with self.locked_attempt(job_id, attempt_id, token, allowed_statuses=('running', 'failed')) as (db, row):
            if row['status'] == 'failed':
                if row['error'] != error:
                    raise JobConflict('This attempt already failed with a different recorded reason.')
                return _public(row)
            self._terminal(db, row, 'failed', error=error)
            return _public(self._row(db, job_id))

    def cancel(self, job_id):
        with self._connect() as db:
            row = self._row(db, job_id, lock=True)
            if row['status'] == 'cancelled':
                return _public(row)
            if row['status'] not in ACTIVE:
                raise JobConflict(f'This job is already {row["status"]}; its terminal outcome cannot be cancelled.')
            self._terminal(db, row, 'cancelled', error='Cancelled by the operator.')
            return _public(self._row(db, job_id))

    def retry(self, job_id):
        try:
            with self._connect() as db:
                self._expire(db, job_id)
                row = self._row(db, job_id, lock=True)
                self._expire(db, job_id)
                row = self._row(db, job_id)
                if row['status'] not in RETRYABLE:
                    raise JobConflict('Only a failed or timed-out job can be retried explicitly.')
                db.execute("""
                    UPDATE agent_jobs SET status='queued', attempt_id=NULL, error=NULL,
                        result=NULL, result_digest=NULL, finished_at=NULL, updated_at=clock_timestamp(),
                        queue_expires_at=clock_timestamp() + %s WHERE job_id=%s
                """, (timedelta(seconds=self.queue_timeout_seconds), job_id))
                return _public(self._row(db, job_id))
        except psycopg.errors.UniqueViolation as error:
            raise JobConflict('This stage already has another active job.') from error
