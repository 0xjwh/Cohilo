"""Credential setup is tested with fake secrets and mocked sudo, never real accounts."""

import importlib.util
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from research_workspace.paths import ROOT


spec = importlib.util.spec_from_file_location('configure_worker_api', ROOT / 'deploy/configure_worker_api.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class WorkerAPISetupTests(TestCase):
    def test_key_uses_only_stdin_and_atomic_private_destination(self):
        secret = 'fictional-key-not-valid'
        with patch.object(setup.subprocess, 'run', return_value=Mock(returncode=0)) as run:
            setup.install_key(secret)
        args, kwargs = run.call_args
        self.assertNotIn(secret, repr(args))
        self.assertEqual(kwargs['input'], secret)
        program = args[0][-1]
        self.assertIn('0o640', program)
        self.assertIn('os.replace', program)
        self.assertIn("root / 'openai-api-key'", program)
        self.assertNotIn('auth.json', program)

    def test_failed_command_does_not_reflect_secret_output(self):
        with patch.object(setup.subprocess, 'run', return_value=Mock(returncode=1, stderr='fictional-secret-long-enough')):
            with self.assertRaises(RuntimeError) as error:
                setup.install_key('fictional-secret-long-enough')
        self.assertNotIn('fictional-secret-long-enough', str(error.exception))

    def test_malformed_keys_do_not_start_a_command(self):
        for value in ('', 'a\nb', 'key with spaces', 'x' * 8193, 'clé', 'short', '\x01' + 'x' * 25):
            with self.subTest(value=value[:20]), patch.object(setup.subprocess, 'run') as run:
                with self.assertRaises(ValueError):
                    setup.install_key(value)
                run.assert_not_called()
