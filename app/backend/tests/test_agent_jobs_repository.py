"""Real PostgreSQL races, lease recovery and idempotent worker result commits."""

import hashlib
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from research_workspace.jobs.repository import JobConflict, JobNotFound, JobRepository
from research_workspace.paths import BACKEND


DSN = os.environ.get('WORKSPACE_TEST_DSN')


@unittest.skipUnless(DSN, 'requires disposable WORKSPACE_TEST_DSN')
class AgentJobRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.schema = 'agent_job_test_' + uuid.uuid4().hex
        with psycopg.connect(DSN, autocommit=True) as db:
            db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        self.dsn = make_conninfo(DSN, options=f'-c search_path={self.schema}')
        with psycopg.connect(self.dsn) as db:
            for migration in ('060_agent_jobs.sql', '080_agent_billing.sql'):
                db.execute((BACKEND / 'migrations' / migration).read_text())
        self.repo = JobRepository(self.dsn)
        self.request = {'ticker': 'EXAMPLE', 'stage_id': 'company_metadata', 'run_id': 'job1'}
        self.result = {'service_input': {'ticker': 'EXAMPLE'}, 'service_output': {'status': 'complete'},
                       'artifact_hashes': {}}
        self.digest = hashlib.sha256(b'fictional result archive').hexdigest()

    def drop_schema(self):
        with psycopg.connect(DSN, autocommit=True) as db:
            db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    def enqueue(self, job='job1', record='record1', stage='company_metadata'):
        return self.repo.enqueue(job, record, stage, self.request)

    def claim(self):
        self.enqueue()
        return self.repo.claim('worker1')

    def expire(self, kind='lease'):
        with psycopg.connect(self.dsn) as db:
            if kind == 'queue':
                db.execute("UPDATE agent_jobs SET queue_expires_at=clock_timestamp()-interval '1 second'")
            elif kind == 'deadline':
                db.execute("UPDATE agent_job_attempts SET deadline=clock_timestamp()-interval '1 second', "
                           "lease_expires_at=clock_timestamp()-interval '2 seconds'")
            else:
                db.execute("UPDATE agent_job_attempts SET lease_expires_at=clock_timestamp()-interval '1 second'")

    def test_enqueue_is_immutable_idempotent_and_does_not_restart_terminal_work(self):
        first = self.enqueue()
        same = self.repo.enqueue('job1', 'record1', 'company_metadata', dict(reversed(list(self.request.items()))))
        self.assertEqual(first, same)
        with self.assertRaises(JobConflict):
            self.repo.enqueue('job1', 'record1', 'company_metadata', {**self.request, 'ticker': 'OTHER'})
        with self.assertRaises(JobConflict):
            self.enqueue('job2')
        claim = self.repo.claim('worker1')
        done = self.repo.complete('job1', claim.attempt_id, claim.token, self.result, self.digest)
        self.assertEqual(self.enqueue()['status'], 'succeeded')
        self.assertEqual(self.repo.get_result('job1'), self.result)
        self.assertNotIn('result', done)
        self.assertNotIn('token_hash', done)
        self.assertNotIn('token', done)

    def test_billing_preference_is_durable_and_concurrent_updates_have_one_winner(self):
        initial = {'use_api': False, 'revision': 0}
        self.assertEqual(self.repo.execution_preferences(), initial)
        self.assertEqual(self.repo.set_execution_preferences(False, 0), initial)
        barrier = Barrier(2)

        def switch():
            barrier.wait()
            try:
                return JobRepository(self.dsn).set_execution_preferences(True, 0)
            except JobConflict:
                return None

        with ThreadPoolExecutor(2) as pool:
            updates = [pool.submit(switch) for _ in range(2)]
            results = [update.result() for update in updates]
        chosen = {'use_api': True, 'revision': 1}
        self.assertCountEqual(results, [chosen, None])
        self.assertEqual(JobRepository(self.dsn).execution_preferences(), chosen)

    def test_workers_claim_only_supported_billing_modes_and_retries_keep_original(self):
        self.repo.set_execution_preferences(True, 0)
        first = self.enqueue()
        self.assertEqual(first['billing_mode'], 'api')
        self.assertEqual(first['request'], self.request)
        self.repo.set_execution_preferences(False, 1)
        self.assertEqual(self.enqueue(), first)
        second = self.enqueue('job2', 'record2')
        self.assertEqual(second['billing_mode'], 'codex')
        legacy = self.repo.claim('old-worker')
        self.assertEqual(legacy.job['job_id'], 'job2')
        self.assertIsNone(self.repo.claim('old-worker'))
        api = self.repo.claim('api-worker', billing_modes=['api'])
        self.assertEqual((api.job['job_id'], api.job['billing_mode']), ('job1', 'api'))
        self.repo.fail('job1', api.attempt_id, api.token, 'Fixture failure')
        self.assertEqual(self.repo.retry('job1')['billing_mode'], 'api')
        self.assertIsNone(self.repo.claim('old-worker'))
        retry = self.repo.claim('new-worker', billing_modes=['codex', 'api'])
        self.assertEqual(retry.job['billing_mode'], 'api')
        self.assertNotEqual(api.attempt_id, retry.attempt_id)

    def test_existing_job_survives_migration_with_its_original_billing_path(self):
        schema = sql.Identifier('before_billing_' + uuid.uuid4().hex)
        with psycopg.connect(self.dsn) as db, db.transaction(force_rollback=True):
            db.execute(sql.SQL('CREATE SCHEMA {}').format(schema))
            db.execute(sql.SQL('SET LOCAL search_path TO {}').format(schema))
            db.execute((BACKEND / 'migrations/060_agent_jobs.sql').read_text())
            db.execute("""INSERT INTO agent_jobs(job_id,record_id,stage,request,request_hash,status,queue_expires_at)
                        VALUES ('old','record','company_metadata','{"ticker":"DEMO"}',%s,'queued',now()+interval '1 hour')""",
                       ('1' * 64,))
            db.execute((BACKEND / 'migrations/080_agent_billing.sql').read_text())
            self.assertEqual(db.execute("SELECT billing_mode, request FROM agent_jobs WHERE job_id='old'").fetchone(),
                             ('codex', {'ticker': 'DEMO'}))
            self.assertEqual(db.execute("SELECT use_api,revision FROM agent_execution_preferences").fetchone(), (False, 0))

    def test_concurrent_claims_have_exactly_one_owner(self):
        self.enqueue()
        barrier = Barrier(2)

        def claim(worker):
            barrier.wait()
            return JobRepository(self.dsn).claim(worker)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(claim, ['workerA', 'workerB']))
        owners = [result for result in results if result is not None]
        self.assertEqual(len(owners), 1)
        self.assertEqual(self.repo.get('job1')['attempt_count'], 1)
        with psycopg.connect(self.dsn) as db:
            hashed = db.execute('SELECT token_hash FROM agent_job_attempts').fetchone()[0]
        self.assertEqual(hashed, hashlib.sha256(owners[0].token.encode()).hexdigest())
        self.assertNotEqual(hashed, owners[0].token)

    def test_heartbeat_is_authenticated_and_never_extends_execution_deadline(self):
        short = JobRepository(self.dsn, lease_seconds=120, run_timeout_seconds=30)
        self.enqueue()
        claim = short.claim('worker1')
        with self.assertRaises(JobConflict):
            short.heartbeat('job1', claim.attempt_id, 'wrong-token')
        status = short.heartbeat('job1', claim.attempt_id, claim.token, 'Reading saved evidence')
        self.assertEqual(status['deadline'], claim.job['deadline'])
        self.assertEqual(status['lease_expires_at'], status['deadline'])
        self.assertEqual(status['progress'], 'Reading saved evidence')
        restarted = JobRepository(self.dsn)
        self.assertEqual(restarted.get('job1')['attempt_id'], claim.attempt_id)

    def test_completion_validates_once_and_rejects_conflicting_or_unauthenticated_replays(self):
        claim = self.claim()
        validate = Mock()
        first = self.repo.complete('job1', claim.attempt_id, claim.token, self.result, self.digest, validate=validate)
        repeat = self.repo.complete('job1', claim.attempt_id, claim.token, self.result, self.digest, validate=validate)
        self.assertEqual(first, repeat)
        validate.assert_called_once_with()
        with self.assertRaises(JobConflict):
            self.repo.complete('job1', claim.attempt_id, 'wrong', self.result, self.digest)
        with self.assertRaises(JobConflict):
            self.repo.complete('job1', claim.attempt_id, claim.token, self.result, '0' * 64)
        with self.assertRaises(JobConflict):
            self.repo.complete('job1', claim.attempt_id, claim.token, {'different': True}, self.digest)
        with self.assertRaises(JobConflict):
            self.repo.retry('job1')
        with self.assertRaises(JobConflict):
            self.repo.cancel('job1')

    def test_validation_failure_rolls_back_success_and_preserves_retryable_callback(self):
        claim = self.claim()
        with self.assertRaisesRegex(ValueError, 'Invalid source'):
            self.repo.complete('job1', claim.attempt_id, claim.token, self.result, self.digest,
                               validate=Mock(side_effect=ValueError('Invalid source')))
        self.assertEqual(self.repo.get('job1')['status'], 'running')
        with self.assertRaises(JobConflict):
            self.repo.get_result('job1')
        self.repo.complete('job1', claim.attempt_id, claim.token, self.result, self.digest)
        self.assertEqual(self.repo.get('job1')['status'], 'succeeded')

    def test_expired_heartbeat_persists_timeout_and_retry_rejects_old_attempt(self):
        first = self.claim()
        self.expire()
        with self.assertRaises(JobConflict):
            self.repo.heartbeat('job1', first.attempt_id, first.token)
        with psycopg.connect(self.dsn) as db:
            self.assertEqual(db.execute('SELECT status FROM agent_jobs').fetchone()[0], 'timed_out')
        self.assertIsNone(self.repo.claim('worker2'))
        self.assertEqual(self.repo.retry('job1')['status'], 'queued')
        second = self.repo.claim('worker2')
        self.assertNotEqual(first.attempt_id, second.attempt_id)
        self.assertNotEqual(first.token, second.token)
        self.assertEqual(second.job['attempt_count'], 2)
        with self.assertRaises(JobConflict):
            self.repo.complete('job1', first.attempt_id, first.token, self.result, self.digest)
        self.repo.complete('job1', second.attempt_id, second.token, self.result, self.digest)
        with psycopg.connect(self.dsn) as db:
            attempts = db.execute('SELECT status FROM agent_job_attempts ORDER BY ordinal').fetchall()
        self.assertEqual(attempts, [('timed_out',), ('succeeded',)])

    def test_queue_and_execution_timeouts_survive_new_repository_instances(self):
        self.enqueue()
        self.expire('queue')
        restarted = JobRepository(self.dsn)
        self.assertEqual(restarted.for_record('record1')[0]['status'], 'timed_out')
        self.assertIsNone(restarted.claim('worker1'))
        restarted.retry('job1')
        claim = restarted.claim('worker1')
        self.expire('deadline')
        with self.assertRaises(JobConflict):
            restarted.complete('job1', claim.attempt_id, claim.token, self.result, self.digest)
        result = restarted.get('job1')
        self.assertEqual(result['status'], 'timed_out')
        self.assertIn('execution time', result['error'])

    def test_cancellation_fences_late_callbacks_and_repeats_without_change(self):
        claim = self.claim()
        cancelled = self.repo.cancel('job1')
        self.assertEqual(cancelled['status'], 'cancelled')
        self.assertEqual(self.repo.cancel('job1'), cancelled)
        with self.assertRaises(JobConflict):
            self.repo.heartbeat('job1', claim.attempt_id, claim.token)
        with self.assertRaises(JobConflict):
            self.repo.complete('job1', claim.attempt_id, claim.token, self.result, self.digest)
        with self.assertRaises(JobConflict):
            self.repo.retry('job1')
        self.assertEqual(self.enqueue('job2')['status'], 'queued')

    def test_failure_is_durable_and_requires_explicit_retry(self):
        claim = self.claim()
        failed = self.repo.fail('job1', claim.attempt_id, claim.token, 'The configured runner exited with code 1.')
        self.assertEqual(self.repo.fail('job1', claim.attempt_id, claim.token, failed['error']), failed)
        self.assertEqual(JobRepository(self.dsn).get('job1')['status'], 'failed')
        self.assertIsNone(self.repo.claim('worker2'))
        self.assertEqual(self.repo.retry('job1')['status'], 'queued')
        with self.assertRaises(JobNotFound):
            self.repo.get('missing')


if __name__ == '__main__':
    unittest.main()
