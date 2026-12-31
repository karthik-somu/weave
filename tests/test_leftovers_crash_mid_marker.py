"""Breaking test: a crash mid-marker-write in folder() must still be cleared."""
from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import quick


class CrashMidMarkerWriteTest(unittest.TestCase):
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

    def test_crash_during_marker_write_is_still_cleared(self):
        p = self.dir / "crashed-mid-make"
        self.left.note("folder", p, "crash")
        e = next(iter(self.left._listed().values()))
        part = self.left._part(e)
        part.mkdir()
        # Crash after open(..., "w") created the marker file, before the id bytes were written.
        (part / self.left.MARKER).write_text("", encoding="utf-8")

        _, stayed = self.left.clear("crash")
        self.assertEqual(stayed, [])
        self.assertFalse(part.exists())


if __name__ == "__main__":
    unittest.main()
