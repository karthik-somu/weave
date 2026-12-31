"""Breaking test: clear(why, passed=False) must not crash when list.jsonl does not exist yet."""
from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import quick


class FailedClearBeforeNoteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.home = self.dir / "home"
        self.home.mkdir()
        env = dict(os.environ)
        env.update(quick.home(self.home))
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.left = importlib.import_module("leftovers")

    def test_clear_failed_before_anything_noted(self):
        gone, stayed = self.left.clear("failed before setup", passed=False)
        self.assertEqual((gone, stayed), ([], []))


if __name__ == "__main__":
    unittest.main()
