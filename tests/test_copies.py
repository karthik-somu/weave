"""One Live copy and its Test copies (v0.33, ADR-0047), over the fake `ssh` of the Move tests."""
from __future__ import annotations

import json
import os
import subprocess
import unittest
from pathlib import Path

from quick import system
from test_loom import sh
from test_spool import SECRET, SpoolCase
import spool_far as F


class CopyCase(SpoolCase):
    def setUp(self):
        super().setUp()
        sh("git init -q --bare -b main ../hub.git && git remote add origin ../hub.git && git push -q origin main", self.repo)
        sh(f"git remote set-url origin '{(self.base / 'hub.git').as_posix()}'", self.repo)

    def note(self, repo: Path) -> str:
        return (repo / ".orchestrator/COPY.md").read_text(encoding="utf-8")

    def kind(self, repo: Path) -> str:
        return F.load(str(repo / ".orchestrator/copy.json")).get("kind", "")

    def pushes(self, repo: Path) -> bool:
        """An ordinary `git push`, as an app or a terminal does it."""
        return subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/tried"], cwd=repo, env=self.env, capture_output=True).returncode == 0


class KindTests(CopyCase):
    def test_a_project_that_was_never_copied_says_nothing_of_copies(self):
        self.loom("pattern")
        self.assertFalse((self.repo / ".orchestrator/copy.json").exists())
        self.assertFalse((self.repo / ".orchestrator/COPY.md").exists())
        self.assertTrue(self.pushes(self.repo))

    def test_after_a_move_the_new_copy_is_live_and_the_old_one_a_test_copy(self):
        self.go()
        self.assertEqual((self.kind(self.repo), self.kind(self.there)), ("test", "live"))
        self.assertIn("This is a Test copy", self.note(self.repo))
        self.assertIn("mini", self.note(self.repo))
        self.assertIn("This is the Live copy", self.note(self.there))
        said = self.loom("thread", "auth", "--approve", ok=False)
        self.assertIn("this is a Test copy", said)
        self.assertIn("mini", said)
        self.assertIn("Test copy", self.loom("pattern"))

    def test_only_the_live_copy_can_push(self):
        self.go()
        self.assertFalse(self.pushes(self.repo))
        self.assertTrue(self.pushes(self.there))
        sh("git fetch -q origin", self.repo)                  # reading still works
        self.assertEqual(sh("git ls-remote --heads origin tried", self.repo).count("tried"), 1)

    def test_every_remote_is_blocked_and_an_own_push_address_comes_back(self):
        sh("git remote add up ../hub.git && git remote set-url --push up ../elsewhere.git", self.repo)
        self.go()
        for name in ("origin", "up"):
            self.assertIn("weave-test-copy:", sh(f"git remote get-url --push {name}", self.repo))
        self.assertEqual(sh("git remote get-url --push up", self.there).strip(), "../elsewhere.git")

    def test_agents_md_sends_every_session_to_the_note(self):
        text = next(t for f in ("AGENTS.md", "CLAUDE.md") if (self.repo / f).exists() for t in [(self.repo / f).read_text()] if "weave:start" in t)
        self.assertIn(".orchestrator/COPY.md", text)

    def test_the_note_stays_out_of_git_and_is_never_copied_over(self):
        self.go()
        self.assertNotRegex(sh("git status --porcelain", self.repo).lower(), "copy")
        self.assertNotIn("This is a Test copy", self.note(self.there))


class OldCopyTests(CopyCase):
    """Copies that a Move from before v0.33 left behind."""

    def before(self, locked=True):
        self.go()
        for f in ("copy.json", "COPY.md"):
            (self.repo / ".orchestrator" / f).unlink()
        m = F.load(str(self.repo / ".orchestrator/move.json"))
        F.save(str(self.repo / ".orchestrator/move.json"), {**m, "locked": locked})
        F.pushing(str(self.repo), True)

    def test_a_locked_copy_becomes_a_test_copy_by_itself(self):
        self.before()
        self.assertIn("It is a Test copy now", self.loom("pattern"))
        self.assertNotIn("It is a Test copy now", self.loom("pattern"))       # said once
        self.assertEqual(self.kind(self.repo), "test")
        self.assertFalse(self.pushes(self.repo))
        self.assertTrue(self.locked())                 # so an older weave still accepts no work here
        self.assertIn("**Secrets:** none", self.note(self.repo))

    def test_one_with_secrets_is_closed_to_agents(self):
        sh("echo .env > .gitignore && git add . && git commit -qm i", self.repo)
        (self.repo / ".env").write_text(f"API_KEY={SECRET}\n")
        self.before()
        self.assertIn("no agent works here", self.loom("pattern"))
        self.assertIn("No agent works in this copy", self.note(self.repo))

    def test_one_that_was_unlocked_asks_which_is_live(self):
        self.before(locked=False)
        self.assertIn("which one is the Live copy", self.loom("pattern"))
        self.assertIn("loom spool --live", self.loom("thread", "auth", "--approve", ok=False))
        self.assertEqual(self.kind(self.repo), "")


if __name__ == "__main__":
    unittest.main()
