"""Data paths and record identities survive the source and storage separation."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research_workspace.features.valuation.domain.workspace import Workspace
from research_workspace.paths import DATA, FRONTEND
from research_workspace.settings import Settings


class SourceLayoutTests(unittest.TestCase):
    def test_storage_defaults_use_the_dedicated_data_directory(self):
        with patch.dict(os.environ, {"DATABASE_URL": "dbname=layout_test"}, clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.frontend, FRONTEND / "dist")
        self.assertEqual(settings.valuation_root, DATA / "valuation")
        self.assertEqual(settings.file_root, DATA / "files")

    def test_existing_record_remains_readable_after_relocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp).resolve() / "old"
            original.mkdir()
            request = Workspace(original).create("TEST")
            saved = original / request["files"][0]["path"]
            before = saved.read_bytes()
            moved = original.with_name("new")
            original.rename(moved)
            workspace = Workspace(moved)
            record = workspace.get(request["id"])
            self.assertEqual(record["id"], request["id"])
            self.assertEqual(record["files"], request["files"])
            self.assertEqual(workspace.attachment(record["id"], record["files"][0]["path"]).read_bytes(), before)
