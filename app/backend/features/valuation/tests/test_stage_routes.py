"""Check stage review actions through both apps' shared HTTP entry point."""

import json
import unittest
from email.message import Message
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from research_workspace.features.valuation.domain.server import routes_for
from research_workspace.features.valuation.domain.workspace import Conflict


class HTTPRequest:
    def __init__(self, method, data=None):
        self.command = method
        self.server = SimpleNamespace(server_port=8740)
        self.headers = Message()
        self.headers['Host'] = '127.0.0.1:8740'
        self.headers['Content-Type'] = 'application/json'
        body = json.dumps(data).encode() if data is not None else b''
        self.headers['Content-Length'] = str(len(body))
        self.rfile, self.wfile = BytesIO(body), BytesIO()
        self.status = None

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        pass

    def end_headers(self):
        pass

    def result(self):
        return json.loads(self.wfile.getvalue())


class StageRouteTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Mock(dispatch_available=True)
        self.stage = Mock()
        self.stage.snapshot.return_value = {'revision': 0, 'stages': []}
        self.stage.update.return_value = {'revision': 1, 'stages': []}
        self.stage.claim_dispatch.return_value = {'id': 'job', 'prompt': 'Run only this stage.'}
        self.stage.finish_dispatch.return_value = {'revision': 2, 'stages': []}
        self.workspace.stage_workflow.return_value = self.stage
        with patch('research_workspace.features.valuation.domain.server.chat.agent_available', return_value=False):
            self.routes = routes_for(self.workspace)

    def test_saved_review_payload_and_conflict(self):
        data = {'record': 'record', 'stage': 'forecasts', 'action': 'save', 'revision': 0,
                'comment': 'Check the later fiscal periods.', 'selections': {'FY2027': {'eps': 'point'}}}
        request = HTTPRequest('POST', data)
        self.routes(request, '/api/stages', {})
        self.assertEqual(request.status, 200)
        self.stage.update.assert_called_once_with('record', 'forecasts', 'save', 0,
            comment=data['comment'], customization=None, selections=data['selections'])
        self.stage.update.side_effect = Conflict('Reload this stage.')
        request = HTTPRequest('POST', data)
        self.routes(request, '/api/stages', {})
        self.assertEqual(request.status, 409)
        self.assertIn('Reload', request.result()['error'])

    def test_dispatch_claims_once_before_sending_and_records_outcome(self):
        self.workspace.send_to_codex.return_value = {'status': 'uncertain', 'message': 'Check your chat.'}
        request = HTTPRequest('POST', {'record': 'record', 'stage': 'forecasts', 'job': 'job'})
        self.routes(request, '/api/stages/dispatch', {})
        self.assertEqual(request.status, 200)
        self.stage.claim_dispatch.assert_called_once_with('record', 'forecasts', 'job')
        self.workspace.send_to_codex.assert_called_once_with('Run only this stage.')
        self.stage.finish_dispatch.assert_called_once_with('record', 'forecasts', 'job', 'uncertain')
        self.assertEqual(request.result()['workflow']['revision'], 2)

    def test_unlinked_chat_leaves_the_prepared_job_untouched(self):
        self.workspace.dispatch_available = False
        request = HTTPRequest('POST', {'record': 'record', 'stage': 'forecasts', 'job': 'job'})
        self.routes(request, '/api/stages/dispatch', {})
        self.assertEqual(request.status, 409)
        self.stage.claim_dispatch.assert_not_called()
        self.workspace.send_to_codex.assert_not_called()

    def test_cross_site_write_and_unknown_fields_are_rejected(self):
        request = HTTPRequest('POST', {})
        request.headers['Origin'] = 'https://example.org'
        self.routes(request, '/api/stages', {})
        self.assertEqual(request.status, 403)
        request = HTTPRequest('POST', {'arbitrary_path': '/secret'})
        self.routes(request, '/api/stages', {})
        self.assertEqual(request.status, 400)
        self.stage.update.assert_not_called()
