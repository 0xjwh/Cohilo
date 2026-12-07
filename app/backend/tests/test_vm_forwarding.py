"""Keep automatic Lima forwards restricted to the single configured HTTPS listener."""

import json
import runpy
import sys
import unittest
from unittest.mock import patch

from research_workspace.paths import ROOT


class VMForwardingTests(unittest.TestCase):
    def test_only_https_is_forwarded_even_when_other_guest_ports_bind_loopback(self):
        script = ROOT / "deploy/create_vm.py"
        with patch.object(sys, "argv", [str(script), "--listen-ip", "192.168.1.40"]), \
                patch("shutil.which", return_value="/bin/limactl"), patch("subprocess.run") as run:
            runpy.run_path(str(script), run_name="__main__")
        command = run.call_args.args[0]
        settings = command[command.index("--set") + 1]
        forwards = json.loads(settings.split(".portForwards = ", 1)[1])
        self.assertEqual(forwards, [
            {"guestPort": 8443, "hostIP": "192.168.1.40", "hostPort": 8443, "proto": "tcp"},
            {"guestIP": "0.0.0.0", "guestIPMustBeZero": False, "proto": "any", "ignore": True},
        ])
