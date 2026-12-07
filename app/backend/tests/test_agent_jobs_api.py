"""Actual stage callbacks, durable reload and original result bytes on PostgreSQL."""

import base64
from dataclasses import replace
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient
import psycopg
from psycopg.conninfo import make_conninfo

from research_workspace.agent_archives import read_archive
from research_workspace.application import create_app
from research_workspace.features.valuation.paths import RESOURCE_ROOT
from research_workspace.features.valuation.tests.fixtures import service_output
from research_workspace.settings import ROOT, Settings
from research_workspace.features.valuation.execution import StageExecution
from research_workspace.features.valuation.repository import PostgresWorkspace
from research_workspace.features.valuation.domain.workspace import Conflict
from research_workspace.jobs.repository import JobRepository


@unittest.skipUnless(os.getenv('WORKSPACE_TEST_DSN'), 'requires disposable PostgreSQL')
class AgentJobAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin = os.environ['WORKSPACE_TEST_DSN']
        cls.name = 'jobs_api_' + uuid.uuid4().hex
        db = psycopg.connect(admin, autocommit=True)
        cls.addClassCleanup(db.close)
        db.execute(psycopg.sql.SQL('CREATE DATABASE {}').format(psycopg.sql.Identifier(cls.name)))
        cls.addClassCleanup(db.execute, psycopg.sql.SQL('DROP DATABASE {}').format(psycopg.sql.Identifier(cls.name)))
        cls.dsn = make_conninfo(admin, dbname=cls.name)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.settings = Settings(self.dsn, 'http://127.0.0.1:8790', root / 'files', root / 'valuation',
                                 ROOT / 'app/frontend/dist', password='test-browser', scheduler=False,
                                 runner_token='test-worker-token-' + 'x' * 32)
        self.app = create_app(self.settings)
        self.client = TestClient(self.app, base_url=self.settings.origin, headers={'Authorization': 'Basic ' + base64.b64encode(b'research:test-browser').decode()})
        self.addCleanup(self.client.close)
        self.worker = TestClient(self.app, base_url=self.settings.origin,
                                 headers={'Authorization': 'Bearer ' + self.settings.runner_token})
        self.addCleanup(self.worker.close)
        # Test-owned database shared by this class; every case starts with empty queue history.
        with psycopg.connect(self.dsn) as db:
            db.execute('TRUNCATE agent_jobs, agent_job_attempts CASCADE')
            db.execute('UPDATE agent_execution_preferences SET use_api=false, revision=0 WHERE singleton')

    def prepare(self):
        response = self.client.post('/valuation/api/requests', json={'ticker': 'EXAMPLE'})
        self.assertEqual(response.status_code, 201, response.text)
        self.rid = response.json()['record']['id']
        snap = self.client.post('/valuation/api/stages', json={
            'record': self.rid, 'stage': 'company_metadata', 'action': 'run', 'revision': 0})
        self.assertEqual(snap.status_code, 200, snap.text)
        self.prepared = next(s for s in snap.json()['stages'] if s['id'] == 'company_metadata')['job']
        self.jid = self.prepared['id']
        self.dispatch_body = {'record': self.rid, 'stage': 'company_metadata', 'job': self.jid}
        response = self.client.post('/valuation/api/stages/dispatch', json=self.dispatch_body)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def claim(self):
        response = self.worker.post('/internal/agent-jobs/claim', json={'worker_id': 'fixture-worker'})
        self.assertEqual(response.status_code, 200, response.text)
        self.claimed = response.json()['job']
        self.attempt = {key: self.claimed[key] for key in ('attempt_id', 'attempt_token')}
        self.bundle = read_archive(base64.b64decode(response.json()['bundle_base64']))
        return response.json()

    def result_bytes(self, *, ticker='EXAMPLE', extras=None, failed=False):
        inp = json.loads((RESOURCE_ROOT / 'services/companyMetaService/examples/input.json').read_text())
        inp.update(run_id=self.prepared['run_id'], as_of=self.prepared['as_of'])
        result = (json.loads((RESOURCE_ROOT / 'services/companyMetaService/examples/output.json').read_text())
                  if failed else service_output('companyMetaService'))
        result.update(run_id=self.prepared['run_id'], as_of=self.prepared['as_of'], artifacts=[])
        if result['data'].get('security'):
            result['data']['security']['ticker'] = ticker
        files = {'input.json': json.dumps(inp).encode(), 'output.json': json.dumps(result).encode(), **(extras or {})}
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return raw.getvalue()

    def complete(self, raw):
        return self.worker.post(f'/internal/agent-jobs/{self.jid}/result', json={
            **self.attempt, 'archive_base64': base64.b64encode(raw).decode()})

    def stage(self, client=None):
        response = (client or self.client).get('/valuation/api/stages', params={'record': self.rid})
        self.assertEqual(response.status_code, 200, response.text)
        return next(s for s in response.json()['stages'] if s['id'] == 'company_metadata')

    def test_callback_commit_reload_approval_and_missing_projection_recovery(self):
        queued = self.prepare()
        self.assertEqual(queued['job']['status'], 'queued')
        duplicate = self.client.post('/valuation/api/stages/dispatch', json=self.dispatch_body)
        self.assertEqual(duplicate.json()['job']['job_id'], self.jid)
        claimed = self.claim()
        self.assertIn(self.claimed['work_path'] + '/request.json', self.bundle)
        self.assertIn('app/backend/features/valuation/stage-instructions.md', self.bundle)
        self.assertIn('app/backend/features/valuation/orchestrator/tests/cases.json', self.bundle)
        self.assertIn('app/backend/features/valuation/services/companyMetaService/tests/cases.json', self.bundle)
        self.assertNotIn('app/backend/features/valuation/tests/test_stages.py', self.bundle)
        self.assertNotIn(self.settings.runner_token, claimed['prompt'])
        self.assertEqual(self.stage()['job']['status'], 'running')
        raw = self.result_bytes()
        response = self.complete(raw)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['job']['status'], 'succeeded')
        self.assertEqual(self.complete(raw).status_code, 200)
        self.assertNotIn('attempt_token', response.text)
        saved = self.settings.valuation_root / self.prepared['outputPath']
        expected = saved.read_bytes()
        saved.unlink()
        with TestClient(create_app(self.settings), base_url=self.settings.origin, headers={'Authorization': 'Basic ' + base64.b64encode(b'research:test-browser').decode()}) as restarted:
            stage = self.stage(restarted)
            self.assertEqual((stage['status'], stage['job']['status']), ('awaiting_review', 'completed'))
            self.assertEqual(saved.read_bytes(), expected)
            approval = restarted.post('/valuation/api/stages', json={
                'record': self.rid, 'stage': 'company_metadata', 'action': 'approve', 'revision': 1})
            self.assertEqual(approval.status_code, 200, approval.text)
        result = self.client.get(f'/valuation/api/jobs/{self.jid}/result').json()
        self.assertEqual(result['service_output']['data']['security']['ticker'], 'EXAMPLE')
        with psycopg.connect(self.dsn) as db:
            row = db.execute('SELECT status,result,attempt_count FROM agent_jobs WHERE job_id=%s', (self.jid,)).fetchone()
        self.assertEqual((row[0], row[2]), ('succeeded', 1))
        self.assertEqual(row[1]['service_output'], result['service_output'])

    def test_existing_worker_result_backfills_without_projected_documents_and_exposes_file_conflicts(self):
        self.prepare()
        self.claim()
        self.assertEqual(self.complete(self.result_bytes()).status_code, 200)
        approved = self.client.post('/valuation/api/stages', json={
            'record': self.rid, 'stage': 'company_metadata', 'action': 'approve', 'revision': 1})
        self.assertEqual(approved.status_code, 200, approved.text)
        workspace = PostgresWorkspace(self.dsn, self.settings.valuation_root)
        record = workspace.get(self.rid)
        directory = workspace.stage_workflow().directory(record)
        revisions = directory / 'revisions'
        revisions.mkdir()
        # Recreate exactly the pre-070 storage boundary, retaining accepted job JSONB and archive bytes.
        with psycopg.connect(self.dsn) as db:
            for revision, document in db.execute('SELECT revision, document FROM valuation_review_revisions '
                                                 'WHERE record_id=%s', (self.rid,)):
                (revisions / f'{revision:06d}.json').write_text(json.dumps(document))
            db.execute('DELETE FROM valuation_stage_documents WHERE record_id=%s', (self.rid,))
            db.execute('DELETE FROM valuation_review_revisions WHERE record_id=%s', (self.rid,))
            db.execute('DELETE FROM valuation_review_records WHERE record_id=%s', (self.rid,))
        output = self.settings.valuation_root / self.prepared['outputPath']
        output.with_name('input.json').unlink()
        output.unlink()
        workspace.index_records()
        self.assertFalse(output.exists())
        self.assertTrue(workspace.stage_workflow().snapshot(self.rid)['stages'][0]['review']['approved'])
        self.assertTrue(self.stage()['review']['approved'])
        output.write_text('[]')
        self.assertTrue(self.stage()['review']['approved'])
        response = self.client.get('/valuation/api/stages/artifact', params={
            'record': self.rid, 'stage': 'company_metadata', 'direction': 'output'})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn('differs from its committed document', response.text)
        self.assertEqual(output.read_text(), '[]')

    def test_valid_failed_research_result_is_saved_for_review_without_approval(self):
        self.prepare()
        self.claim()
        response = self.complete(self.result_bytes(failed=True))
        self.assertEqual(response.status_code, 200, response.text)
        stage = self.stage()
        self.assertEqual(stage['job']['execution']['status'], 'succeeded')
        self.assertEqual(stage['status'], 'blocked')
        self.assertFalse(stage['canApprove'])
        self.assertEqual(stage['output']['data']['status'], 'failed')
        self.assertTrue(any('unresolved' in issue for issue in stage['issues']))

    def test_invalid_and_malicious_results_do_not_publish(self):
        self.prepare()
        self.claim()
        for raw in (self.result_bytes(ticker='WRONG'), self.result_bytes(extras={'../outside.txt': b'bad'}),
                    self.result_bytes(extras={'request.json': b'{}'}),
                    self.result_bytes(extras={'REQUEST.JSON': b'{}'}),
                    self.result_bytes(extras={'Request.json/nested.txt': b'bad'})):
            response = self.complete(raw)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertFalse((self.settings.valuation_root / self.prepared['outputPath']).exists())
        self.assertEqual(self.stage()['job']['status'], 'running')

    def test_non_object_stage_documents_are_validation_errors_without_publication(self):
        self.prepare()
        self.claim()
        for name, value in (('input.json', []), ('output.json', 17), ('output.json', None)):
            with self.subTest(name=name, value=value):
                raw = self.result_bytes(extras={name: json.dumps(value).encode()})
                response = self.complete(raw)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn('must be a JSON object', response.text)
                self.assertEqual(self.stage()['job']['status'], 'running')
                self.assertFalse((self.settings.valuation_root / self.prepared['outputPath']).exists())

    def test_cancel_revokes_callback_and_prevents_approval(self):
        self.prepare()
        self.claim()
        cancel = self.client.post(f'/valuation/api/jobs/{self.jid}/cancel', json={})
        self.assertEqual(cancel.status_code, 200, cancel.text)
        self.assertEqual(self.stage()['job']['status'], 'cancelled')
        self.assertEqual(self.complete(self.result_bytes()).status_code, 409)
        self.assertFalse((self.settings.valuation_root / self.prepared['outputPath']).exists())
        self.assertFalse(self.stage()['canApprove'])

    def test_timeout_reload_and_explicit_retry_reject_old_attempt(self):
        self.prepare()
        self.claim()
        old_attempt = dict(self.attempt)
        with psycopg.connect(self.dsn) as db:
            db.execute("UPDATE agent_job_attempts SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE attempt_id=%s", (self.attempt['attempt_id'],))
        self.assertEqual(self.stage()['job']['status'], 'timed_out')
        retry = self.client.post(f'/valuation/api/jobs/{self.jid}/retry', json={})
        self.assertEqual(retry.status_code, 202, retry.text)
        self.assertEqual(retry.json()['job']['status'], 'queued')
        self.assertEqual(self.complete(self.result_bytes()).status_code, 409)
        self.claim()
        self.assertNotEqual(self.attempt['attempt_id'], old_attempt['attempt_id'])
        self.assertEqual(self.complete(self.result_bytes()).status_code, 200)
        self.assertEqual(self.stage()['job']['execution']['attempt_count'], 2)

    def test_enqueue_between_review_read_and_write_cannot_supersede_active_job(self):
        response = self.client.post('/valuation/api/requests', json={'ticker': 'EXAMPLE'})
        rid = response.json()['record']['id']
        snap = self.client.post('/valuation/api/stages', json={
            'record': rid, 'stage': 'company_metadata', 'action': 'run', 'revision': 0}).json()
        jid = next(s for s in snap['stages'] if s['id'] == 'company_metadata')['job']['id']
        execution = StageExecution(PostgresWorkspace(self.dsn, self.settings.valuation_root),
                                   JobRepository(self.dsn), enabled=True)
        original = execution.workflow.update

        def concurrent_enqueue(*args, **kwargs):
            execution.dispatch(rid, 'company_metadata', jid)
            return original(*args, **kwargs)

        with patch.object(execution.workflow, 'update', side_effect=concurrent_enqueue), self.assertRaises(Conflict):
            execution.update(rid, 'company_metadata', 'run', 1)
        current = execution.snapshot(rid)
        self.assertEqual(current['revision'], 1)
        self.assertEqual(next(s for s in current['stages'] if s['id'] == 'company_metadata')['job']['id'], jid)

    def test_billing_setting_and_job_mode_through_browser_and_worker_routes(self):
        path = '/api/settings/agent-execution'
        self.assertEqual(self.client.get(path).json(), {'use_api': False, 'revision': 0})
        self.assertEqual(self.worker.get(path).status_code, 401)
        for invalid in ({'use_api': 'true', 'expected_revision': 0}, {'use_api': True, 'expected_revision': -1},
                        {'use_api': True, 'expected_revision': True}, {'use_api': True, 'expected_revision': 0.0},
                        {'use_api': True, 'expected_revision': 0, 'api_key': 'fixture'}):
            self.assertEqual(self.client.put(path, json=invalid).status_code, 422)
        chosen = self.client.put(path, json={'use_api': True, 'expected_revision': 0})
        self.assertEqual(chosen.json(), {'use_api': True, 'revision': 1})
        queued = self.prepare()
        self.assertEqual(queued['job']['billing_mode'], 'api')
        with TestClient(create_app(self.settings), base_url=self.settings.origin, headers=self.client.headers) as restarted:
            self.assertEqual(restarted.get(path).json(), chosen.json())
            status = restarted.get(f'/valuation/api/jobs/{self.jid}')
            self.assertEqual(status.json()['job']['billing_mode'], 'api')
            stale = restarted.put(path, json={'use_api': False, 'expected_revision': 0})
            self.assertEqual(stale.status_code, 409, stale.text)
            self.assertEqual(restarted.get(path).json(), chosen.json())
            updated = restarted.put(path, json={'use_api': False, 'expected_revision': 1})
            self.assertEqual(updated.json(), {'use_api': False, 'revision': 2})
            duplicate = restarted.post('/valuation/api/stages/dispatch', json=self.dispatch_body)
            self.assertEqual(duplicate.json()['job']['billing_mode'], 'api')
        claim = '/internal/agent-jobs/claim'
        self.assertIsNone(self.worker.post(claim, json={'worker_id': 'old-runner'}).json()['job'])
        for invalid_modes in ([], ['unknown'], ['api', 'codex', 'extra'], 'api'):
            bad = self.worker.post(claim, json={'worker_id': 'invalid', 'billing_modes': invalid_modes})
            self.assertEqual(bad.status_code, 422, bad.text)
        leased = self.worker.post(claim, json={'worker_id': 'api-runner', 'billing_modes': ['api', 'codex']})
        self.assertEqual(leased.status_code, 200, leased.text)
        self.assertEqual(leased.json()['job']['billing_mode'], 'api')

    def test_worker_credentials_are_separate_and_host_exception_is_loopback_only(self):
        self.assertEqual(self.client.post('/internal/agent-jobs/claim', json={'worker_id': 'bad'}).status_code, 401)
        self.assertEqual(self.worker.get('/valuation/api/workspace').status_code, 401)
        remote = create_app(replace(self.settings, origin='https://research.example'))
        with TestClient(remote, base_url='http://127.0.0.1:8790', client=('127.0.0.1', 1234),
                        headers={'Authorization': 'Bearer ' + self.settings.runner_token}) as local:
            self.assertEqual(local.post('/internal/agent-jobs/claim', json={'worker_id': 'local'}).status_code, 200)
        with TestClient(remote, base_url='http://127.0.0.1:8790', client=('192.0.2.1', 1234),
                        headers={'Authorization': 'Bearer ' + self.settings.runner_token}) as other:
            self.assertEqual(other.post('/internal/agent-jobs/claim', json={'worker_id': 'other'}).status_code, 403)

    def test_disabling_worker_mode_does_not_redispatch_an_existing_job(self):
        self.prepare()
        app = create_app(replace(self.settings, runner_token=''))
        headers = {'Authorization': 'Basic ' + base64.b64encode(b'research:test-browser').decode()}
        with TestClient(app, base_url=self.settings.origin, headers=headers) as disabled, patch.object(
                PostgresWorkspace, 'send_to_codex', side_effect=AssertionError('Duplicate legacy dispatch')):
            response = disabled.post('/valuation/api/stages/dispatch', json=self.dispatch_body)
            self.assertEqual(response.status_code, 202, response.text)
            self.assertEqual(response.json()['job']['status'], 'queued')

    def test_callback_rejects_symlinked_immutable_archive_directory(self):
        self.prepare()
        self.claim()
        directory = (self.settings.valuation_root / self.prepared['path']).parent
        outside = self.settings.valuation_root.parent / 'outside'
        outside.mkdir()
        (directory / '.agent-results').symlink_to(outside, target_is_directory=True)
        response = self.complete(self.result_bytes())
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.stage()['job']['status'], 'running')

    def test_missing_retired_bundle_does_not_block_current_stage(self):
        self.prepare()
        self.claim()
        self.assertEqual(self.complete(self.result_bytes()).status_code, 200)
        result = JobRepository(self.dsn).get_result(self.jid)
        response = self.client.post('/valuation/api/stages', json={
            'record': self.rid, 'stage': 'company_metadata', 'action': 'rerun', 'revision': 1})
        self.assertEqual(response.status_code, 200, response.text)
        (self.settings.valuation_root / result['archive_path']).unlink()
        stage = self.stage()
        self.assertEqual(stage['job']['status'], 'ready')
        self.assertNotEqual(stage['job']['id'], self.jid)

    def test_changed_rerun_baseline_cannot_be_given_to_worker(self):
        self.prepare()
        self.claim()
        self.assertEqual(self.complete(self.result_bytes()).status_code, 200)
        baseline = self.settings.valuation_root / self.prepared['outputPath']
        response = self.client.post('/valuation/api/stages', json={
            'record': self.rid, 'stage': 'company_metadata', 'action': 'rerun', 'revision': 1})
        prepared = next(s for s in response.json()['stages'] if s['id'] == 'company_metadata')['job']
        sent = self.client.post('/valuation/api/stages/dispatch', json={
            'record': self.rid, 'stage': 'company_metadata', 'job': prepared['id']})
        self.assertEqual(sent.status_code, 202, sent.text)
        baseline.write_bytes(baseline.read_bytes() + b' ')
        response = self.worker.post('/internal/agent-jobs/claim', json={'worker_id': 'fixture-worker'})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(JobRepository(self.dsn).get(prepared['id'])['status'], 'failed')

    def test_deployed_cli_shares_job_status_and_active_review_guard(self):
        from research_workspace.data_cli import run_domain
        self.prepare()
        output = io.StringIO()
        with redirect_stdout(output):
            run_domain('valuation', ['stages', self.rid], self.settings)
        stage = next(s for s in json.loads(output.getvalue())['stages'] if s['id'] == 'company_metadata')
        self.assertEqual(stage['job']['status'], 'queued')
        request = self.settings.valuation_root.parent / 'review.json'
        request.write_text(json.dumps({'record': self.rid, 'stage': 'company_metadata', 'action': 'run', 'revision': 1}))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            run_domain('valuation', ['review', str(request)], self.settings)
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(self.stage()['job']['id'], self.jid)

    def test_active_review_changes_rejected_and_heartbeat_saved(self):
        self.prepare()
        self.claim()
        response = self.worker.post(f'/internal/agent-jobs/{self.jid}/heartbeat', json={**self.attempt, 'progress': 'Checking saved evidence'})
        self.assertEqual(response.status_code, 200, response.text)
        for action in ('run', 'save', 'approve'):
            response = self.client.post('/valuation/api/stages', json={
                'record': self.rid, 'stage': 'company_metadata', 'action': action, 'revision': 1})
            self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.stage()['job']['execution']['progress'], 'Checking saved evidence')


if __name__ == '__main__':
    unittest.main()
