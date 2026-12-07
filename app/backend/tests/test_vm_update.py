"""Release transfer safety without starting a VM or touching deployment credentials."""

from contextlib import contextmanager
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from research_workspace.paths import ROOT


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


update = module('vm_update', ROOT / 'deploy/update_vm.py')
package = module('source_package', ROOT / 'deploy/package_source.py')


class SourceTransferTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.archive = self.root / 'source.tar.gz'
        self.destination = self.root / 'destination'
        self.destination.mkdir(mode=0o700)

    def archive_with(self, extra=None):
        with tarfile.open(self.archive, 'w:gz') as archive:
            for name in sorted(update.REQUIRED):
                value = tarfile.TarInfo(name)
                value.size, value.mode = 2, 0o644
                archive.addfile(value, io.BytesIO(b'{}'))
            if extra:
                archive.addfile(extra, io.BytesIO(b'x') if extra.isfile() else None)

    def test_valid_transfer_preserves_private_root_and_readable_source(self):
        self.archive_with()
        update.extract_source(self.archive, self.destination, update.checksum(self.archive))
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.destination / 'Dockerfile').stat().st_mode & 0o777, 0o644)
        self.assertEqual({p.relative_to(self.destination).as_posix() for p in self.destination.rglob('*') if p.is_file()}, update.REQUIRED)

    def test_checksum_failure_writes_nothing(self):
        self.archive_with()
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            update.extract_source(self.archive, self.destination, '0' * 64)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_links_traversal_private_state_and_duplicate_members_rejected_before_extracting(self):
        invalid = ['../escape', '/escape', 'app/../escape', 'deploy.env', 'data/valuation/private.json',
                   '.codex/auth.json', 'deploy/pgpass', 'Dockerfile']
        for name in invalid:
            with self.subTest(name=name):
                member = tarfile.TarInfo(name)
                member.size = 1
                self.archive_with(member)
                with self.assertRaisesRegex(ValueError, 'Unsafe'):
                    update.extract_source(self.archive, self.destination, update.checksum(self.archive))
                self.assertEqual(list(self.destination.iterdir()), [])
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE):
            member = tarfile.TarInfo('app/link')
            member.type, member.linkname = kind, '/tmp/outside'
            self.archive_with(member)
            with self.assertRaisesRegex(ValueError, 'Unsafe'):
                update.extract_source(self.archive, self.destination, update.checksum(self.archive))
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_real_release_archive_is_deterministic_and_includes_new_deployment_helpers(self):
        outputs = [io.BytesIO(), io.BytesIO()]
        for output in outputs:
            package.write_archive(output)
        self.assertEqual(outputs[0].getvalue(), outputs[1].getvalue())
        self.archive.write_bytes(outputs[0].getvalue())
        update.extract_source(self.archive, self.destination, update.checksum(self.archive))
        self.assertTrue((self.destination / 'deploy/update_vm.py').is_file())
        self.assertTrue((self.destination / 'deploy/package_source.py').is_file())
        self.assertFalse((self.destination / 'app/backend/tests').exists())
        self.assertFalse((self.destination / 'deploy.env').exists())
        self.assertFalse((self.destination / 'data').exists())
        # Production archives remain limited to application/deployment inputs, excluding developer conveniences.
        for relative in ('app/README.md', 'Open Cohilo.command', 'Open Research Workspace.command', '.github/workflows/verify.yml', 'data/README.md'):
            self.assertFalse((self.destination / relative).exists(), relative)

    def test_development_transfer_adds_tests_and_docs_without_private_data(self):
        output = io.BytesIO()
        package.write_archive(output, development=True)
        with tarfile.open(fileobj=io.BytesIO(output.getvalue()), mode='r:gz') as archive:
            names = archive.getnames()
        self.assertIn('app/backend/tests/test_vm_update.py', names)
        self.assertIn('design/architecture.md', names)
        self.assertIn('README.md', names)
        # A complete remote development checkout includes its public docs, native launcher and CI recipe.
        for relative in ('app/README.md', 'Open Cohilo.command', 'Open Research Workspace.command', '.github/workflows/verify.yml', 'data/README.md'):
            self.assertIn(relative, names)
        # The single public storage README is the only permitted descendant of the private data tree.
        self.assertFalse(any((name.startswith('data/') and name != 'data/README.md') or name.endswith('deploy.env') for name in names))
        self.assertFalse(any(name.startswith('.codex/') for name in names))

    def test_public_development_exceptions_do_not_include_private_neighbors(self):
        # Build a tiny synthetic source tree, including tempting private files beside the allowlisted docs.
        source = self.root / 'source'
        allowed = (*package.ENTRIES, *package.DEVELOPMENT_ENTRIES)
        private = ('data/private.json', 'data/deployment/credentials.txt', '.github/workflows/private.yml',
                   '.github/private-token.txt', '.codex/auth.json', 'deploy/.runtime/private.md')
        for relative in (*allowed, *private):
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('synthetic fixture\n')
        # Exercise the real archive writer so explicit entries and recursive traversal share the same check.
        output = io.BytesIO()
        with patch.object(package, 'ROOT', source):
            package.write_archive(output, development=True)
        with tarfile.open(fileobj=io.BytesIO(output.getvalue()), mode='r:gz') as archive:
            names = set(archive.getnames())
            # The graphical launcher must remain executable when the archive is extracted in the VM.
            for launcher in ('Open Cohilo.command', 'Open Research Workspace.command'):
                self.assertEqual(archive.getmember(launcher).mode, 0o755)
        self.assertTrue(set(allowed) <= names)
        self.assertFalse(set(private) & names)


class LimaSelectionTests(unittest.TestCase):
    def test_explicit_then_bundled_then_path_and_invalid_override(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundled = root / 'data/deployment/runtime/lima/bin/limactl'
            bundled.parent.mkdir(parents=True)
            bundled.write_text('bundled executable')
            bundled.chmod(0o700)
            explicit = root / 'selected-limactl'
            explicit.write_text('explicit executable')
            explicit.chmod(0o700)
            with patch.object(update, 'ROOT', root), patch.object(update.shutil, 'which', return_value='/installed/limactl'):
                self.assertEqual(update.lima_executable(str(explicit)), str(explicit.resolve()))
                self.assertEqual(update.lima_executable(), str(bundled))
                with self.assertRaisesRegex(ValueError, 'explicit'):
                    update.lima_executable(str(root / 'missing'))
                bundled.unlink()
                self.assertEqual(update.lima_executable(), '/installed/limactl')
            with patch.object(update, 'ROOT', root), patch.object(update.shutil, 'which', return_value=None):
                with self.assertRaisesRegex(ValueError, 'Install Lima'):
                    update.lima_executable()


class DeploymentLockTests(unittest.TestCase):
    def test_same_project_is_excluded_until_lock_released_even_on_failure(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(update.Path, 'home', return_value=Path(temporary)):
            with self.assertRaisesRegex(ValueError, 'interrupted'):
                with update.deployment_lock('research'):
                    with self.assertRaisesRegex(RuntimeError, 'already running'):
                        with update.deployment_lock('research'):
                            self.fail('Concurrent update acquired the same project lock')
                    with update.deployment_lock('development'):
                        pass
                    raise ValueError('interrupted')
            with update.deployment_lock('research'):
                pass


class ApplicationImageTests(unittest.TestCase):
    def test_current_build_only_compose_uses_verified_generated_image_among_dependencies(self):
        rendered = json.dumps({'name': 'research', 'services': {
            'app': {'build': {'context': '/release', 'dockerfile': 'Dockerfile'},
                    'depends_on': {'db': {'condition': 'service_healthy'}},
                    'environment': {'WORKSPACE_PASSWORD': 'fictional-secret'}},
            'db': {'image': 'postgres:16-bookworm'}, 'proxy': {'image': 'caddy:2.11.9-alpine'}}})
        with patch.object(update, 'run', side_effect=[rendered, 'postgres:16-bookworm\nresearch-app\n']) as render:
            self.assertEqual(update.application_image(Path('/release'), 'research'), 'research-app')
        self.assertEqual(render.call_args_list[-1].args[0][-3:], ['config', '--images', 'app'])

    def test_generated_image_is_rejected_when_compose_does_not_confirm_it(self):
        rendered = json.dumps({'services': {'app': {'build': {'context': '/release'}}}})
        with patch.object(update, 'run', side_effect=[rendered, 'postgres:16-bookworm\nsome-other-app\n']):
            with self.assertRaisesRegex(RuntimeError, 'verify the generated'):
                update.application_image(Path('/release'), 'research')

    def test_dependency_images_do_not_ambiguous_target_or_print_configuration(self):
        rendered = json.dumps({'services': {
            'app': {'image': 'research-app', 'environment': {'WORKSPACE_PASSWORD': 'fictional-secret'}},
            'db': {'image': 'postgres:16-bookworm'}, 'proxy': {'image': 'caddy:2.11.9-alpine'}}})
        output = io.StringIO()
        with patch.object(update, 'run', return_value=rendered) as render, patch.object(update.sys, 'stdout', output):
            self.assertEqual(update.application_image(Path('/release'), 'research'), 'research-app')
        self.assertEqual(render.call_args.args[0][-3:], ['config', '--format', 'json'])
        self.assertTrue(render.call_args.kwargs['capture'])
        self.assertEqual(output.getvalue(), '')

    def test_invalid_application_image_is_rejected_without_echoing_configuration(self):
        for services in ({'db': {'image': 'postgres:16'}}, {'app': {'image': ['research-app']}},
                         {'app': {'image': 'research-app\npostgres:16'}}):
            with self.subTest(services=services), patch.object(update, 'run', return_value=json.dumps({'services': services})):
                with self.assertRaises(RuntimeError):
                    update.application_image(Path('/release'), 'research')


class MaintenanceContainerTests(unittest.TestCase):
    def test_interruption_removes_named_writer_and_verifies_absence(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append([str(value) for value in argv])
            if 'compose' in argv:
                raise KeyboardInterrupt('interrupted migration')
            return ''

        with patch.object(update, 'run', side_effect=fake_run), patch.object(update.subprocess, 'run') as remove:
            with self.assertRaises(KeyboardInterrupt):
                update.run_maintenance(Path('/release'), 'research', 'migrate', ['python', 'migration'])
        writer = calls[0][calls[0].index('--name') + 1]
        self.assertTrue(writer.startswith('research-update-migrate-'))
        self.assertEqual(remove.call_args.args[0], ['docker', 'rm', '-f', writer])
        self.assertEqual(calls[-1], ['docker', 'ps', '-a', '-q', '--filter', 'name=^/' + writer + '$'])

    def test_remaining_container_is_reported_as_unconfirmed_cleanup(self):
        with patch.object(update.subprocess, 'run'), patch.object(update, 'run', return_value='still-running-id\n'):
            with self.assertRaisesRegex(update.MaintenanceCleanupError, 'still be running'):
                update.remove_maintenance_container('research-update-migrate-example')


class WorkerBackupTests(unittest.TestCase):
    def test_partial_backup_never_arms_restore_or_overwrites_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            unit = root / 'research-worker.service'
            unit.write_text('unit')
            armed = Mock()
            commands = []

            def failing_tar(argv, **kwargs):
                commands.append(argv)
                if '-cf' not in argv:
                    return
                Path(argv[argv.index('-cf') + 1]).write_bytes(b'partial archive')
                raise RuntimeError('tar interrupted')

            with patch.object(update, 'WORKER_UNIT', unit), patch.object(update, 'run', side_effect=failing_tar):
                with self.assertRaisesRegex(RuntimeError, 'tar interrupted'):
                    update.update_worker(root, root, root, before_install=armed)
            armed.assert_not_called()
            self.assertFalse((root / 'worker-program.tar').exists())
            self.assertFalse(any('install' in command for command in commands))

    def test_missing_worker_dependency_stops_before_backup_or_file_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            unit = root / 'research-worker.service'
            unit.write_text('unit')
            armed = Mock()
            with patch.object(update, 'WORKER_UNIT', unit), patch.object(update, 'run', side_effect=RuntimeError('dependency unavailable')) as run:
                with self.assertRaisesRegex(RuntimeError, 'dependency unavailable'):
                    update.update_worker(root, root, root, before_install=armed)
            armed.assert_not_called()
            self.assertEqual(run.call_count, 1)
            self.assertIn('Draft202012Validator', run.call_args.args[0][-1])
            self.assertFalse((root / 'worker-program.tar').exists())

    def test_complete_backup_arms_restore_before_first_install(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            unit = root / 'research-worker.service'
            unit.write_text('unit')
            armed = Mock()

            def fake_run(argv, **kwargs):
                if 'tar' in argv:
                    with tarfile.open(Path(argv[argv.index('-cf') + 1]), 'w:') as archive:
                        member = tarfile.TarInfo('opt/research-worker/program.py')
                        member.size = 3
                        archive.addfile(member, io.BytesIO(b'old'))
                if 'install' in argv:
                    armed.assert_called_once_with()
                    self.assertTrue((root / 'worker-program.tar').is_file())
                    raise RuntimeError('first install interrupted')

            with patch.object(update, 'WORKER_UNIT', unit), patch.object(update, 'run', side_effect=fake_run):
                with self.assertRaisesRegex(RuntimeError, 'first install interrupted'):
                    update.update_worker(root, root, root, before_install=armed)
            self.assertEqual((root / 'worker-program.tar').stat().st_mode & 0o777, 0o600)


class PublicationBoundaryTests(unittest.TestCase):
    def simulate(self, *, private_failure=False, public_failure=False, lock_cleanup_failure=False, shutdown_failure=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        release = root / 'release'
        release.mkdir()
        (release / 'deploy.env').write_text('PRIVATE=value\n')
        (release / 'workspace-root.crt').write_text('public CA')
        archive = root / 'source.tar.gz'
        archive.write_bytes(b'placeholder')
        commands = []
        args = SimpleNamespace(project='research', release_dir=str(release), archive=str(archive), sha256='c' * 64)

        def extract(archive, target, digest):
            for name in update.REQUIRED | {'app/backend/features/valuation/backfill.py'}:
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('new source')

        def fake_run(argv, **kwargs):
            command = [str(value) for value in argv]
            commands.append((command, kwargs.get('env'), (root / 'publication.json').exists()))
            if 'ps' in command:
                return 'existing-container\n' if 'compose' in command else ''
            if 'inspect' in command:
                return 'sha256:old-image\n'
            if 'config' in command:
                if '--images' in command:
                    return 'postgres:16-bookworm\nresearch-app\n'
                return '{"services": {"app": {"build": {"context": "/release"}}, "db": {"image": "postgres:16-bookworm"}, "proxy": {"image": "caddy:2.11.9-alpine"}}}'
            if command[0] == 'bash':
                backup = Path(command[-2])
                backup.mkdir(parents=True)
                (backup / 'SHA256SUMS').write_text('')
            if command[0] == 'tar':
                Path(command[command.index('-czf') + 1]).write_bytes(b'old-source-archive')
            if update._PRIVATE_HTTPS_PROBE in command and private_failure:
                raise RuntimeError('private qualification failed')
            return ''

        @contextmanager
        def idle(*args):
            yield
            if lock_cleanup_failure:
                raise update.MaintenanceCleanupError('lock removal unconfirmed')

        def process_status(argv, **kwargs):
            return SimpleNamespace(returncode=3 if 'is-active' in argv or shutdown_failure else 0)

        error = io.StringIO()
        verify = Mock(side_effect=RuntimeError('public qualification failed') if public_failure else None,
                      return_value='https://example.invalid:8443')
        with patch.object(update, 'extract_source', side_effect=extract), \
                patch.object(update, 'run', side_effect=fake_run), patch.object(update, 'idle_lock', idle), \
                patch.object(update, 'update_worker'), patch.object(update, 'verify_https', verify), \
                patch.object(update.subprocess, 'run', side_effect=process_status), \
                patch.object(update.Path, 'home', return_value=root), patch.object(update.sys, 'stderr', error):
            if private_failure or public_failure or lock_cleanup_failure:
                with self.assertRaises(RuntimeError):
                    update.guest_update(args)
            else:
                update.guest_update(args)
        return root, commands, error.getvalue(), verify

    def test_private_failure_never_publishes_or_enables_scheduler(self):
        root, commands, error, verify = self.simulate(private_failure=True)
        self.assertFalse((root / 'publication.json').exists())
        startups = [(command, env) for command, env, published in commands if 'up' in command]
        self.assertEqual(len(startups), 2)
        self.assertTrue(all(env.get('WORKSPACE_SCHEDULER') == '0' for command, env in startups))
        self.assertTrue(any('unpublished-proxy.yaml' in argument for argument in startups[-1][0]))
        self.assertIn('ports: !reset []', (root / 'unpublished-proxy.yaml').read_text())
        verify.assert_not_called()
        self.assertIn('maintenance', error)

    def test_publication_is_recorded_before_normal_scheduler_and_failure_preserves_current_state(self):
        root, commands, error, verify = self.simulate(public_failure=True)
        normal_startups = [(command, published) for command, env, published in commands if 'up' in command and env is None]
        self.assertEqual(len(normal_startups), 2)
        self.assertTrue(all(published for command, published in normal_startups))
        self.assertIn('could discard accepted work', error)
        self.assertNotIn('previous app and original worker state were restored', error)
        self.assertFalse((root / 'result.json').exists())

    def test_success_names_every_maintenance_container_and_keeps_inactive_worker_inactive(self):
        root, commands, error, verify = self.simulate()
        maintenance = [command for command, env, published in commands if 'run' in command]
        self.assertEqual(len(maintenance), 3)
        for phase, command in zip(('migrate', 'backfill', 'probe'), maintenance):
            self.assertTrue(command[command.index('--name') + 1].startswith('research-update-' + phase))
        self.assertTrue((root / 'result.json').is_file())
        self.assertFalse(any('systemctl' in command and 'start' in command for command, env, published in commands))

    def test_uncertain_queue_lock_cleanup_does_not_restart_original_writers(self):
        root, commands, error, verify = self.simulate(lock_cleanup_failure=True)
        self.assertFalse(any('up' in command or 'start' in command for command, env, published in commands))
        self.assertIn('termination is unconfirmed', error)

    def test_failed_shutdown_does_not_claim_writers_are_stopped(self):
        root, commands, error, verify = self.simulate(public_failure=True, shutdown_failure=True)
        self.assertIn('Stopping application writers could not be confirmed', error)
        self.assertNotIn('writers remain stopped', error)
        self.assertIn('could discard accepted work', error)


class MaintenanceOrderingTests(unittest.TestCase):
    def test_migration_failure_retains_backup_prior_source_and_stops_writers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            release = root / 'release'
            release.mkdir()
            (release / 'old-source.txt').write_text('previous source')
            (release / 'deploy.env').write_text('PRIVATE=value\n')
            (release / 'workspace-root.crt').write_text('public CA')
            archive = root / 'source.tar.gz'
            archive.write_bytes(b'placeholder')
            args = SimpleNamespace(project='research', release_dir=str(release), archive=str(archive), sha256='b' * 64)
            commands = []

            def extract(archive, target, digest):
                for name in update.REQUIRED:
                    path = target / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('new source')

            def fake_run(argv, **kwargs):
                command = [str(value) for value in argv]
                commands.append(command)
                if 'ps' in command:
                    return 'existing-container\n' if 'compose' in command else ''
                if 'inspect' in command:
                    return 'sha256:old-image\n'
                if 'config' in command:
                    if '--images' in command:
                        return 'postgres:16-bookworm\nresearch-app\n'
                    return '{"services": {"app": {"build": {"context": "/release"}}, "db": {"image": "postgres:16-bookworm"}, "proxy": {"image": "caddy:2.11.9-alpine"}}}'
                if command[0] == 'bash':
                    backup = Path(command[-2])
                    backup.mkdir(parents=True)
                    (backup / 'SHA256SUMS').write_text('')
                if command[0] == 'tar':
                    Path(command[command.index('-czf') + 1]).write_bytes(b'old-source-archive')
                if 'research_workspace.manage' in command:
                    raise RuntimeError('Synthetic migration failure')
                return ''

            @contextmanager
            def idle(*args):
                yield

            with patch.object(update, 'extract_source', side_effect=extract), \
                    patch.object(update, 'run', side_effect=fake_run), patch.object(update, 'idle_lock', idle), \
                    patch.object(update, 'update_worker'), \
                    patch.object(update.subprocess, 'run', return_value=SimpleNamespace(returncode=3)), \
                    patch.object(update.Path, 'home', return_value=root):
                with self.assertRaisesRegex(RuntimeError, 'Synthetic migration failure'):
                    update.guest_update(args)
            self.assertEqual((release / 'deploy.env').read_text(), 'PRIVATE=value\n')
            self.assertFalse((release / 'old-source.txt').exists())
            previous = list(root.glob('release.previous-*'))
            self.assertEqual(len(previous), 1)
            self.assertEqual((previous[0] / 'old-source.txt').read_text(), 'previous source')
            self.assertEqual(len(list((root / 'backups').glob('update-*/update.json'))), 1)
            self.assertFalse(any('up' in command or 'start' in command for command in commands))

    def test_busy_queue_never_stops_services_or_changes_release(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            release = root / 'release'
            release.mkdir()
            (release / 'deploy.env').write_text('PRIVATE=value\n')
            (release / 'workspace-root.crt').write_text('public CA')
            archive = root / 'source.tar.gz'
            archive.write_bytes(b'placeholder')
            args = SimpleNamespace(project='research', release_dir=str(release), archive=str(archive), sha256='a' * 64)
            commands = []

            def fake_run(argv, **kwargs):
                commands.append([str(value) for value in argv])
                if 'ps' in argv:
                    return 'existing-container\n'
                if 'inspect' in argv:
                    return 'sha256:old-image\n'
                if 'config' in argv:
                    if '--images' in argv:
                        return 'postgres:16-bookworm\nresearch-app\n'
                    return '{"services": {"app": {"build": {"context": "/release"}}, "db": {"image": "postgres:16-bookworm"}, "proxy": {"image": "caddy:2.11.9-alpine"}}}'
                return ''

            @contextmanager
            def busy(*args):
                raise RuntimeError('There are active jobs.')
                yield

            with patch.object(update, 'extract_source'), patch.object(update, 'run', side_effect=fake_run), \
                    patch.object(update, 'idle_lock', busy), patch.object(update.subprocess, 'run', return_value=SimpleNamespace(returncode=3)), \
                    patch.object(update.Path, 'home', return_value=root):
                with self.assertRaisesRegex(RuntimeError, 'active jobs'):
                    update.guest_update(args)
            self.assertTrue(release.is_dir())
            self.assertEqual((release / 'deploy.env').read_text(), 'PRIVATE=value\n')
            self.assertFalse(any('stop' in command or 'migrate' in command for command in commands))
            self.assertFalse((root / 'backups').exists())


if __name__ == '__main__':
    unittest.main()
