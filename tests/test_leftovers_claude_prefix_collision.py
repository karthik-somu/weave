"""Breaking test: Claude Code record matching must not use split('.')[0] on filenames."""
from __future__ import annotations

import importlib
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import quick


class ClaudeRecordExactMatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.home = self.dir / "home"
        self.home.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "WEAVE_"))}
        env.update(quick.home(self.home))
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.left = importlib.import_module("leftovers")

    def _claude_dir(self, folder: Path) -> Path:
        d = self.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(folder))
        d.mkdir(parents=True, exist_ok=True)
        return d

    def test_dotted_session_of_other_folder_is_not_deleted(self):
        trial = self.left.folder(self.dir / "trial two", "t")
        real = self.dir / "trial-two"
        real.mkdir()

        proj = self._claude_dir(trial)
        (proj / "s1.jsonl").write_text(json.dumps({"cwd": str(trial)}) + "\n", encoding="utf-8")
        other = proj / "s1.backup.jsonl"
        content = json.dumps({"cwd": str(real)}) + "\n"
        other.write_text(content, encoding="utf-8")

        self.left.clear("t")

        self.assertFalse(trial.exists())
        self.assertTrue(other.exists(), "user session record for another folder was deleted")
        self.assertEqual(other.read_text(encoding="utf-8"), content)

    def test_dotted_session_of_trial_folder_is_removed(self):
        trial = self.left.folder(self.dir / "trial dot", "t")
        proj = self._claude_dir(trial)
        rec = proj / "sess.1.jsonl"
        rec.write_text(json.dumps({"cwd": str(trial)}) + "\n", encoding="utf-8")

        self.left.clear("t")

        self.assertFalse(trial.exists())
        self.assertFalse(rec.exists(), "trial session record with a dot in its id was left behind")


if __name__ == "__main__":
    unittest.main()
