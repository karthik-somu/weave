"""v0.34: restoring a project from a backup (docs/proposals/v0-34.md, section 2). Every secret here is made up.
Run: python3 -m unittest discover -s tests -p "test_backup_restore.py"
"""
from __future__ import annotations

import fnmatch
import os
import unittest
from pathlib import Path
from unittest import mock

import quick
from test_loom import LoomTestCase, sh

import allowance  # noqa: E402
import backup  # noqa: E402
import hidden  # noqa: E402
import loom as L  # noqa: E402
import system  # noqa: E402


class BackupRestoreTests(LoomTestCase):
    def setUp(self):
        super().setUp()
        import backup_restore
        self.restore_mod = backup_restore
        self.base = Path(os.path.realpath(self.base))
        self.repo = self.base / "proj"
        self.place = self.base / "disk"
        self.origin = self.base / "origin.git"
        self.wt1 = self.base / "proj.weave" / "auth-01"
        self.place.mkdir()
        agents = (*allowance.SESSION_ENV, "GROK_*", "WEAVE_*", "OPENCODE", "HERMES_AGENT")
        self.env = {k: v for k, v in self.env.items() if not any(fnmatch.fnmatch(k, g) for g in agents)}
        self.env["GIT_ALLOW_PROTOCOL"] = "file"
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))

    def put(self, rel: str, text: str, top: Path | None = None) -> Path:
        p = (top or self.repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def commit(self, rel: str, text: str, top: Path | None = None) -> str:
        self.put(rel, text, top)
        sh(f"git add -f -- {system.quote(rel)} && git commit -qm {system.quote('add ' + rel)}", top or self.repo)
        return sh("git rev-parse HEAD", top or self.repo).strip()

    def pushed(self) -> None:
        sh("git add -A && git commit -qm weave", self.repo)
        sh(f"git init -q --bare -b main {system.quote(self.origin)} && git remote add origin {system.quote(self.origin)} && git push -q origin main", self.repo)

    def make_backup(self, **kw) -> backup.Backup:
        hidden.forget()
        return backup.make(L.Loom(root=self.repo), self.place, **kw)

    def test_new_folder_only(self):
        self.pushed()
        bk = self.make_backup()

        # A folder that exists and isn't empty is refused, and its files stay intact
        full = self.base / "existing"
        full.mkdir()
        keep = full / "keep.txt"
        keep.write_text("don't touch me\n", encoding="utf-8")
        before_siblings = set(os.listdir(self.base))

        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bk, full)

        self.assertEqual(keep.read_text(encoding="utf-8"), "don't touch me\n")
        self.assertEqual(os.listdir(full), ["keep.txt"])
        self.assertEqual(set(os.listdir(self.base)), before_siblings)

        # A regular file at the destination is also refused
        a_file = self.base / "not-a-dir"
        a_file.write_text("file\n", encoding="utf-8")
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bk, a_file)
        self.assertEqual(a_file.read_text(encoding="utf-8"), "file\n")

        # A new folder works, and nothing outside it is written
        dest = self.base / "restored"
        before_siblings = set(os.listdir(self.base))
        res = self.restore_mod.restore(bk, dest)
        self.assertEqual(res.folder, dest)
        self.assertTrue((dest / ".git").is_dir())
        self.assertEqual(set(os.listdir(self.base)) - before_siblings, {"restored"})


if __name__ == "__main__":
    unittest.main()
