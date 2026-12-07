"""The managed PostgreSQL socket alias survives independent desktop and CLI launches."""

import os
import tempfile
import unittest
from pathlib import Path

from research_workspace.desktop import cluster_alias


@unittest.skipUnless(os.name == "posix", "managed desktop storage uses POSIX sockets")
class DesktopSocketTests(unittest.TestCase):
    def test_long_checkout_path_has_a_stable_private_socket_alias(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            cluster = root / ("source folder " * 10) / "research 数据" / ".workspace-db"
            cluster.mkdir(parents=True)
            runtime = root / "sockets"
            alias = cluster_alias(cluster, runtime)
            self.assertEqual(alias.resolve(), cluster)
            self.assertRegex(alias.name, r"^[0-9a-f]{24}$")
            self.assertEqual(runtime.stat().st_mode & 0o777, 0o700)
            self.assertEqual(cluster_alias(cluster, runtime), alias)
            other = root / "another cluster"
            other.mkdir()
            self.assertNotEqual(cluster_alias(other, runtime), alias)

    def test_conflicting_alias_or_shared_socket_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            cluster = root / "cluster"
            cluster.mkdir()
            runtime = root / "sockets"
            alias = cluster_alias(cluster, runtime)
            alias.unlink()
            alias.symlink_to(root, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "different directory"):
                cluster_alias(cluster, runtime)
            runtime.chmod(0o755)
            with self.assertRaisesRegex(ValueError, "0700"):
                cluster_alias(cluster, runtime)
