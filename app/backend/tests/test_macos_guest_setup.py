"""Guest-script safety checks: never install packages or start PostgreSQL on the host."""

# Compile only pure helper definitions from the embedded Python, excluding its service-starting statements.
import ast
# Copy the test runner environment without changing its HOME or system configuration.
import os
# Find repository scripts independently of the caller's current directory.
from pathlib import Path
# Execute the real shell argument parser and guards with controlled external commands.
import subprocess
# Place fixtures and command mocks in directories removed after each test.
import tempfile
# Use the standard-library runner already used by the backend release gate.
import unittest


# This test is app/backend/tests/test_macos_guest_setup.py, three levels below the root.
ROOT = Path(__file__).resolve().parents[3]
# Both scripts have the same opt-in boundary but use action names suited to their task.
SCRIPTS = {"guest_setup.sh": "--apply", "guest_verify.sh": "--run"}


class GuestScriptSafetyTests(unittest.TestCase):
    """Exercise refusal paths against harmless source fixtures and command traps."""

    def setUp(self):
        # Keep this fixture isolated from the real checkout, toolchain and database.
        temporary = tempfile.TemporaryDirectory(prefix="macos-guest-safety-")
        self.addCleanup(temporary.cleanup)
        self.scratch = Path(temporary.name).resolve()
        # A space in the path also checks shell quoting for a common user folder name.
        self.workspace = self.scratch / "guest source"
        self.workspace.mkdir()
        # These files identify a checkout; no dependency installation reads their contents here.
        for name in ("research_workspace/__init__.py", "app/backend/requirements-dev.txt",
                     "app/backend/requirements.lock", "app/frontend/package.json",
                     "app/frontend/pnpm-lock.yaml"):
            path = self.workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n")
        # Prepending mocks makes the tests independent of the machine running the suite.
        self.bin = self.scratch / "commands"
        self.bin.mkdir()
        self.marker = self.scratch / "unexpected-installer-call"
        self.env = {**os.environ, "PATH": f"{self.bin}:{os.environ.get('PATH', '')}",
                    "GUEST_TEST_MARKER": str(self.marker)}
        # If a guard regresses, a trap records it and fails without invoking Homebrew.
        self.command("brew", 'printf called > "$GUEST_TEST_MARKER"; exit 91')
        self.command("xcode-select", "exit 0")
        # The default fixture models a genuine ARM macOS VM; individual tests override it.
        self.hardware()

    def command(self, name, body):
        # A tiny executable is sufficient to replace one PATH-resolved system command.
        target = self.bin / name
        target.write_text("#!/bin/bash\n" + body + "\n")
        target.chmod(0o700)

    def hardware(self, *, system="Darwin", architecture="arm64", model="VirtualMac2,1"):
        # Values come only from test literals, never from untrusted input.
        self.command("uname", f'case "$1" in -s) printf "%s\\n" "{system}" ;; -m) printf "%s\\n" "{architecture}" ;; esac')
        self.command("sysctl", f'printf "%s\\n" "{model}"')

    def invoke(self, script, *args):
        # Use the production script, a fixture destination, and a bounded subprocess lifetime.
        result = subprocess.run(["/bin/bash", str(ROOT / "deploy/macos" / script),
                                 "--workspace", str(self.workspace), *args],
                                env=self.env, cwd=self.scratch, capture_output=True,
                                text=True, timeout=10)
        # Every test in this class should stop before the first package-manager call.
        self.assertFalse(self.marker.exists(), result.stdout + result.stderr)
        return result

    def test_preview_changes_nothing_even_with_guest_and_apps_flags(self):
        # A preview may be run from the physical Mac and must create no setup files.
        before = sorted(str(path.relative_to(self.workspace)) for path in self.workspace.rglob("*"))
        for script in SCRIPTS:
            with self.subTest(script=script):
                options = ["--inside-guest"] + (["--apps"] if script == "guest_setup.sh" else ["--release"])
                result = self.invoke(script, *options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Preview only", result.stdout)
                self.assertEqual(sorted(str(path.relative_to(self.workspace)) for path in self.workspace.rglob("*")), before)

    def test_no_arguments_displays_help(self):
        # Someone opening the script directly should learn the flags without changing anything.
        for script in SCRIPTS:
            with self.subTest(script=script):
                result = subprocess.run(["/bin/bash", str(ROOT / "deploy/macos" / script)],
                                        env=self.env, cwd=self.scratch, capture_output=True,
                                        text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Usage:", result.stdout)
                self.assertFalse(self.marker.exists())

    def test_action_requires_explicit_guest_acknowledgement(self):
        # An action flag alone must never start an installation or a service.
        for script, action in SCRIPTS.items():
            with self.subTest(script=script):
                result = self.invoke(script, action)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("requires --inside-guest", result.stderr)

    def test_guest_flag_does_not_allow_physical_mac_execution(self):
        # The opt-in flag cannot override the actual VirtualMac hardware check.
        self.hardware(model="Mac16,1")
        for script, action in SCRIPTS.items():
            with self.subTest(script=script):
                result = self.invoke(script, action, "--inside-guest")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("No VirtualMac hardware identity", result.stderr)

    def test_unsupported_platforms_stop_before_package_commands(self):
        # Linux and Intel macOS both require a different provisioning design.
        for system, architecture in (("Linux", "arm64"), ("Darwin", "x86_64")):
            self.hardware(system=system, architecture=architecture)
            for script, action in SCRIPTS.items():
                with self.subTest(script=script, system=system, architecture=architecture):
                    result = self.invoke(script, action, "--inside-guest")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("ARM64 macOS guest", result.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root is refused before checking workspace ownership")
    def test_unowned_virtualenv_is_preserved(self):
        # A copied host environment must not be silently converted into a guest environment.
        environment = self.workspace / ".venv"
        environment.mkdir()
        sentinel = environment / "host-environment"
        sentinel.write_text("keep this untouched\n")
        result = self.invoke("guest_setup.sh", "--apply", "--inside-guest")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not owned by this setup", result.stderr)
        self.assertEqual(sentinel.read_text(), "keep this untouched\n")
        self.assertFalse((self.workspace / ".macos-guest-setup").exists())

    @unittest.skipIf(os.geteuid() == 0, "root is refused before checking workspace ownership")
    def test_mismatched_virtualenv_marker_is_rejected(self):
        # A marker copied from a different checkout does not authorize modifications here.
        state = self.workspace / ".macos-guest-setup"
        state.mkdir()
        (state / "workspace").write_text(str(self.workspace) + "\n")
        (state / "managed-venv").write_text("/different/checkout\n")
        (self.workspace / ".venv").mkdir()
        result = self.invoke("guest_setup.sh", "--apply", "--inside-guest")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ownership marker does not match", result.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root is refused before checking workspace ownership")
    def test_output_symlink_cannot_redirect_installer_writes(self):
        # A dangling symlink is still dangerous because a later shell redirect would follow it.
        state = self.workspace / ".macos-guest-setup"
        state.mkdir()
        (state / "workspace").write_text(str(self.workspace) + "\n")
        outside = self.scratch / "unrelated-file"
        (state / "env.sh").symlink_to(outside)
        result = self.invoke("guest_setup.sh", "--apply", "--inside-guest")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must not be a symbolic link", result.stderr)
        self.assertFalse(outside.exists())

    def test_misspelled_option_is_an_error(self):
        # A typo should not fall through to a surprising default action.
        for script in SCRIPTS:
            with self.subTest(script=script):
                result = self.invoke(script, "--aply")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Unknown option", result.stderr)


class GuestVerificationPreludeTests(unittest.TestCase):
    """Check the actual verification preflight without importing pgserver or application code."""

    @classmethod
    def setUpClass(cls):
        # Read the Python heredoc, selecting only the two side-effect-free helper definitions for execution.
        source = (ROOT / "deploy/macos/guest_verify.sh").read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
        parsed = ast.parse(source)
        functions = [node for node in parsed.body if isinstance(node, ast.FunctionDef)]
        namespace = {"os": os, "Path": Path}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "guest_verify helpers", "exec"), namespace)
        # staticmethod avoids Python treating these plain helper functions as test-instance methods.
        cls.clean_environment = staticmethod(namespace["verification_environment"])
        cls.release_tools = staticmethod(namespace["release_tools"])

    def test_credentials_private_sources_and_tool_overrides_are_not_inherited(self):
        # These strings are fictional; no real credentials or configuration files are read.
        source = {"HOME": "/Users/guest", "PATH": "/private/tools", "LANG": "en_GB.UTF-8",
                  "OPENAI_API_KEY": "fictional", "FMP_API_KEY": "fictional",
                  "PGHOST": "live-database", "DATABASE_URL": "live-database",
                  "INFORMATION_HUB_STORE": "/private/reading", "DASHBOARD_DB": "/private/board",
                  "TRADING_TEST_WORKBOOK_SOURCE": "/private/trades.xlsx", "WORKSPACE_TEST_DSN": "live-db",
                  "PNPM": "/different/pnpm", "CHROMIUM_PATH": "/different/browser",
                  "PYTHONPATH": "/different/code", "NODE_OPTIONS": "--require=/different/code"}
        self.assertEqual(self.clean_environment(source), {"HOME": "/Users/guest", "PATH": "/private/tools", "LANG": "en_GB.UTF-8"})
        # Filtering creates a new mapping and leaves the caller's environment unchanged.
        self.assertEqual(source["OPENAI_API_KEY"], "fictional")

    def test_release_requires_and_selects_explicit_guest_tools(self):
        # Executables are empty fixture files; the helper checks their identity without launching them.
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            chrome = workspace / "Chrome"
            with self.assertRaisesRegex(RuntimeError, "private pnpm"):
                self.release_tools(workspace, chrome)
            pnpm = workspace / ".macos-guest-setup/npm/bin/pnpm"
            pnpm.parent.mkdir(parents=True)
            pnpm.write_text("")
            pnpm.chmod(0o700)
            with self.assertRaisesRegex(RuntimeError, "Google Chrome.app"):
                self.release_tools(workspace, chrome)
            chrome.write_text("")
            chrome.chmod(0o700)
            self.assertEqual(self.release_tools(workspace, chrome), {"PNPM": str(pnpm), "CHROMIUM_PATH": str(chrome)})


# Support both direct invocation and the existing unittest discovery release gate.
if __name__ == "__main__":
    unittest.main()
