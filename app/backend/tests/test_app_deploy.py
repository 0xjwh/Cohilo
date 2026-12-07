"""Exercise the local website command without Docker, services or real credentials."""

# Load the standalone deployment script without changing the normal import search path.
import importlib.util
# Capture CLI messages so tests can check that fixture credentials never enter output.
import io
# Supply controlled environment mappings and inspect owner-only fixture permissions.
import os
import stat
# Simulate failed container commands without starting a process or daemon.
import subprocess
# Give every test a private disposable installation directory.
import tempfile
# Use the repository's existing standard-library test runner and mocking tools.
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

# Resolve the helper from this test's location, independent of the current working directory.
ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("website_deploy", ROOT / "deploy/app.py")
deploy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(deploy)


def fixture_environment(local=False):
    """Use recognizable fake values so accidental secret output can be detected."""
    lines = ["WORKSPACE_LOCAL_DEVELOPMENT=" + ("1" if local else "0"),
             "POSTGRES_ADMIN_PASSWORD=fake-admin-credential",
             "POSTGRES_PASSWORD=fake-app-credential",
             "WORKSPACE_RUNNER_TOKEN=" + "fixture-worker-token-" * 2]
    if not local:
        lines.append("WORKSPACE_PASSWORD=fake-browser-credential")
    return ("\n".join(lines) + "\n").encode()


class AppDeploymentTests(unittest.TestCase):
    """Check non-destructive reuse, explicit mode and selected-project readiness."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="website-deploy-test-")
        self.addCleanup(temporary.cleanup)
        # Resolve macOS's /var alias so the fixture obeys the production no-symlink-parent rule.
        self.directory = Path(temporary.name).resolve()
        self.env_file = self.directory / "deploy.env"
        self.calls = []
        self.generator_calls = []

    def run_command(self, command, **kwargs):
        # Record commands/environment for later assertions instead of invoking Docker.
        self.calls.append((command, kwargs))
        if len(command) > 1 and command[1] == str(ROOT / "deploy/create_env.py"):
            self.generator_calls.append(command)
            path = Path(kwargs["cwd"]) / "deploy.env"
            path.write_bytes(fixture_environment(local="--require-login" not in command))
            path.chmod(0o600)
        # Fresh-install fixtures have no project volumes unless a test supplies that condition.
        stdout = "" if command[1:3] == ["volume", "ls"] else "ready\n"
        return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

    def invoke(self, *arguments, runner=None, source=None):
        # Credentials in the parent process must not enter the Docker child environment.
        environment = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""),
                       "OP_SERVICE_ACCOUNT_TOKEN": "private-service-token",
                       "GITHUB_TOKEN": "private-github-token", "POSTGRES_PASSWORD": "wrong-override",
                       "WORKSPACE_LOCAL_DEVELOPMENT": "1", "COMPOSE_FILE": "wrong-compose.yaml"}
        if source is not None:
            environment["WORKSPACE_DEPLOY_ENV"] = source
        output, errors = io.StringIO(), io.StringIO()
        with patch.dict(deploy.os.environ, environment, clear=True), \
                patch.object(deploy.shutil, "which", return_value="/test/docker"), \
                patch.object(deploy.subprocess, "run", side_effect=runner or self.run_command), \
                redirect_stdout(output), redirect_stderr(errors):
            status = deploy.main(["--env-file", str(self.env_file), *arguments])
        return status, output.getvalue(), errors.getvalue()

    def write_existing(self, local=False):
        self.env_file.write_bytes(fixture_environment(local))
        self.env_file.chmod(0o600)

    def test_preview_never_reads_secret_or_invokes_tools(self):
        class UnreadableSecret(dict):
            def get(self, key, default=None):
                if key == "WORKSPACE_DEPLOY_ENV":
                    raise AssertionError("Preview read the deployment secret")
                return super().get(key, default)

        output = io.StringIO()
        with patch.object(deploy.os, "environ", UnreadableSecret(os.environ)), \
                patch.object(deploy.shutil, "which") as docker, \
                patch.object(deploy.subprocess, "run") as run, redirect_stdout(output):
            self.assertEqual(deploy.main(["--env-file", str(self.env_file), "--env-source", "WORKSPACE_DEPLOY_ENV"]), 0)
        docker.assert_not_called()
        run.assert_not_called()
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assertIn('"apply": false', output.getvalue())

    def test_default_creates_hosted_credentials_and_checks_exact_container(self):
        status, output, error = self.invoke("--apply")
        self.assertEqual(status, 0, error)
        self.assertEqual(self.generator_calls[0][-1], "--require-login")
        self.assertEqual(self.env_file.read_bytes(), fixture_environment())
        self.assertEqual(stat.S_IMODE(self.env_file.stat().st_mode), 0o600)
        self.assertIn("http://127.0.0.1:8790/dashboard/", output)
        self.assertIn(str(self.env_file), output)
        base = ["/test/docker", "compose", "--project-name", "research-dev", "--env-file", str(self.env_file), "-f", str(ROOT / "compose.yaml")]
        self.assertEqual(self.calls[-2][0], base + ["up", "--build", "-d", "--wait", "--wait-timeout", "180"])
        self.assertEqual(self.calls[-1][0], base + ["exec", "-T", "app", "python", "-c", deploy.READY])
        self.assertEqual(self.calls[-2][1]["timeout"], 1800)
        self.assertNotIn("fake-browser-credential", output + error)
        self.assertFalse(any(path.name.startswith((".deployment-env-", ".create-app-env-")) for path in self.directory.iterdir()))

    def test_explicit_local_mode_creates_no_browser_password(self):
        status, output, error = self.invoke("--apply", "--local-development")
        self.assertEqual(status, 0, error)
        self.assertNotIn("--require-login", self.generator_calls[0])
        self.assertNotIn(b"WORKSPACE_PASSWORD", self.env_file.read_bytes())
        self.assertIn("disabled for explicit local development", output)

    def test_existing_credentials_reused_without_rotation(self):
        self.write_existing()
        original = self.env_file.stat()
        status, _, error = self.invoke("--apply")
        self.assertEqual(status, 0, error)
        self.assertEqual(self.generator_calls, [])
        self.assertEqual(self.env_file.read_bytes(), fixture_environment())
        self.assertEqual(self.env_file.stat().st_ino, original.st_ino)
        self.assertEqual(self.env_file.stat().st_mtime_ns, original.st_mtime_ns)

    def test_existing_mode_mismatch_refuses_to_start_or_change_file(self):
        self.write_existing(local=True)
        status, _, error = self.invoke("--apply")
        self.assertEqual(status, 1)
        self.assertIn("mode does not match", error)
        self.assertEqual(self.env_file.read_bytes(), fixture_environment(local=True))
        self.assertEqual(self.generator_calls, [])
        self.assertFalse(any("up" in command for command, _ in self.calls))

    def test_secret_source_is_saved_exactly_and_removed_from_children(self):
        content = fixture_environment().decode()
        status, output, error = self.invoke("--apply", "--env-source", "WORKSPACE_DEPLOY_ENV", source=content)
        self.assertEqual(status, 0, error)
        self.assertEqual(self.env_file.read_bytes(), content.encode())
        self.assertEqual(self.generator_calls, [])
        for _, kwargs in self.calls:
            keys = kwargs["env"]
            self.assertNotIn("WORKSPACE_DEPLOY_ENV", keys)
            self.assertNotIn("OP_SERVICE_ACCOUNT_TOKEN", keys)
            self.assertNotIn("GITHUB_TOKEN", keys)
            self.assertNotIn("POSTGRES_PASSWORD", keys)
            self.assertNotIn("COMPOSE_FILE", keys)
            self.assertNotIn("WORKSPACE_LOCAL_DEVELOPMENT", keys)
        self.assertNotIn(content, output + error)
        self.assertNotIn("fake-browser-credential", output + error)

    def test_changed_secret_source_does_not_rotate_existing_credentials(self):
        self.write_existing()
        changed = fixture_environment().decode().replace("fake-app-credential", "different-credential")
        status, _, error = self.invoke("--apply", "--env-source", "WORKSPACE_DEPLOY_ENV", source=changed)
        self.assertEqual(status, 1)
        self.assertIn("Refusing credential rotation", error)
        self.assertEqual(self.env_file.read_bytes(), fixture_environment())
        self.assertFalse(any("up" in command for command, _ in self.calls))

    def test_selected_secret_variable_is_removed_even_if_otherwise_allowed(self):
        output = io.StringIO()
        with patch.dict(deploy.os.environ, {"DOCKER_CONFIG": fixture_environment().decode()}), \
                patch.object(deploy.shutil, "which", return_value="/test/docker"), \
                patch.object(deploy.subprocess, "run", side_effect=self.run_command), redirect_stdout(output):
            status = deploy.main(["--env-file", str(self.env_file), "--env-source", "DOCKER_CONFIG", "--apply"])
        self.assertEqual(status, 0)
        self.assertTrue(all("DOCKER_CONFIG" not in kwargs["env"] for _, kwargs in self.calls))

    def test_identical_secret_source_can_reuse_existing_file(self):
        self.write_existing()
        status, _, error = self.invoke("--apply", "--env-source", "WORKSPACE_DEPLOY_ENV", source=fixture_environment().decode())
        self.assertEqual(status, 0, error)
        self.assertEqual(self.generator_calls, [])

    def test_invalid_source_fails_without_persisting_secret_or_starting(self):
        invalid = [fixture_environment().decode().replace("fake-app-credential", "${UNRELATED_PASSWORD}"),
                   fixture_environment().decode().replace("WORKSPACE_PASSWORD=fake-browser-credential\n", ""),
                   fixture_environment().decode() + "COMPOSE_FILE=unexpected.yaml\n"]
        for content in invalid:
            with self.subTest(content_length=len(content)):
                self.calls.clear()
                status, output, error = self.invoke("--apply", "--env-source", "WORKSPACE_DEPLOY_ENV", source=content)
                self.assertEqual(status, 1)
                self.assertFalse(self.env_file.exists())
                self.assertFalse(any("up" in command for command, _ in self.calls))
                self.assertNotIn("fake-browser-credential", output + error)

    def test_symlink_or_public_environment_is_refused(self):
        target = self.directory / "unrelated.env"
        target.write_bytes(fixture_environment())
        target.chmod(0o600)
        self.env_file.symlink_to(target)
        status, _, _ = self.invoke("--apply")
        self.assertEqual(status, 1)
        self.assertEqual(target.read_bytes(), fixture_environment())
        self.env_file.unlink()
        self.write_existing()
        self.env_file.chmod(0o644)
        status, _, error = self.invoke("--apply")
        self.assertEqual(status, 1)
        self.assertIn("mode-0600", error)

    def test_failure_preserves_credentials_and_never_destroys_volumes(self):
        def fail_build(command, **kwargs):
            result = self.run_command(command, **kwargs)
            if "up" in command:
                raise subprocess.CalledProcessError(1, command)
            return result

        status, _, error = self.invoke("--apply", runner=fail_build)
        self.assertEqual(status, 1)
        self.assertIn("no automatic rollback", error)
        self.assertEqual(self.env_file.read_bytes(), fixture_environment())
        self.assertFalse(any("down" in command or "--volumes" in command for command, _ in self.calls))
        self.assertFalse(any("exec" in command for command, _ in self.calls))

    def test_missing_docker_does_not_create_credentials(self):
        error = io.StringIO()
        with patch.object(deploy.shutil, "which", return_value=None), \
                patch.object(deploy.subprocess, "run") as run, redirect_stderr(error):
            status = deploy.main(["--env-file", str(self.env_file), "--apply"])
        self.assertEqual(status, 1)
        run.assert_not_called()
        self.assertFalse(self.env_file.exists())
        self.assertIn("Docker is unavailable", error.getvalue())

    def test_existing_volumes_without_credentials_refuse_new_passwords(self):
        def existing_volumes(command, **kwargs):
            result = self.run_command(command, **kwargs)
            if command[1:3] == ["volume", "ls"]:
                result.stdout = "research-dev_database\n"
            return result

        status, _, error = self.invoke("--apply", runner=existing_volumes)
        self.assertEqual(status, 1)
        self.assertIn("persistent volumes", error)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assertEqual(self.generator_calls, [])
        self.assertFalse(any("up" in command for command, _ in self.calls))
        query = next(command for command, _ in self.calls if command[1:3] == ["volume", "ls"])
        self.assertIn("label=com.docker.compose.project=research-dev", query)

    def test_explicit_vault_copy_can_restore_a_missing_environment(self):
        # A vault-supplied original file is explicit authority to reconnect to persistent state.
        status, _, error = self.invoke("--apply", "--env-source", "WORKSPACE_DEPLOY_ENV", source=fixture_environment().decode())
        self.assertEqual(status, 0, error)
        self.assertEqual(self.env_file.read_bytes(), fixture_environment())
        self.assertEqual(self.generator_calls, [])
        self.assertFalse(any(command[1:3] == ["volume", "ls"] for command, _ in self.calls))

    def test_parent_symlink_is_rejected_before_creating_directories(self):
        target = self.directory / "another-location"
        target.mkdir(mode=0o700)
        link = self.directory / "redirect"
        link.symlink_to(target, target_is_directory=True)
        self.env_file = link / "new-installation/deploy.env"
        status, _, error = self.invoke("--apply")
        self.assertEqual(status, 1)
        self.assertIn("must not contain symlinks", error)
        self.assertEqual(list(target.iterdir()), [])

    def test_nonregular_environment_is_rejected_without_blocking(self):
        os.mkfifo(self.env_file, 0o600)
        status, _, error = self.invoke("--apply")
        self.assertEqual(status, 1)
        self.assertIn("regular mode-0600", error)

    def test_source_tree_build_inputs_cannot_hold_credentials(self):
        with self.assertRaises(Exception):
            deploy.environment_path(str(ROOT / "app/backend/credentials.txt"))
        self.assertEqual(deploy.environment_path(str(ROOT / "data/deployment/local-app/deploy.env")), deploy.DEFAULT_ENV)

    def test_exclusive_publication_never_overwrites_a_concurrent_file(self):
        self.write_existing()
        with self.assertRaises(FileExistsError):
            deploy.publish_credentials(self.env_file, b"replacement")
        self.assertEqual(self.env_file.read_bytes(), fixture_environment())
        self.assertFalse(any(path.name.startswith(".deployment-env-") for path in self.directory.iterdir()))


if __name__ == "__main__":
    unittest.main()
