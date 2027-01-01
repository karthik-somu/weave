"""Which copy is the Live one, and changing it (v0.33, ADR-0047)."""
import unittest
from unittest import mock
from pathlib import Path

import quick
import spool_far as F
from test_copies import TestCopyCase
from test_loom import LOOM, sh
from test_spool import SECRET


class LiveCase(TestCopyCase):
    def setUp(self):
        super().setUp()
        (self.base / ".claude/skills").mkdir(parents=True, exist_ok=True)
        quick.folder_link(self.base / ".claude/skills/weave", LOOM.parent.parent)          # weave is installed on this computer too

    def switch(self, *args, answers="y\n" * 8, **kw):
        return self.tty("spool", "--live", *args, answers=answers, **kw)

    def far_switch(self, *args, answers="y\n" * 8, **kw):
        """The same from the other computer, which reaches this one as `mac`."""
        return self.tty("spool", "--live", *args, answers=answers, cwd=self.test, home=self.far, env={"FAR_HOME": str(self.base)}, **kw)

    def kinds(self):
        return self.kind(self.repo), self.kind(self.test)

    def known(self, repo: Path) -> list[str]:
        return [c["name"] for c in F.load(str(repo / ".orchestrator/copies.json")).get("copies", [])]


class SwitchTests(LiveCase):
    def test_the_test_copy_becomes_the_live_one_with_everything(self):
        self.make()
        sh("git add -A && git commit -qm later && git branch idea && echo loose > loose.txt", self.repo)
        out = self.switch("mini", answers="y\ny\nn\n")
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertEqual(sh("git rev-parse HEAD idea", self.test), sh("git rev-parse HEAD idea", self.repo))
        self.assertTrue((self.test / "loose.txt").exists())
        self.assertIn(SECRET, (self.test / ".env").read_text())         # asked for by name
        self.assertTrue((self.test / "out/log.txt").exists())
        self.assertIn(".env", out)
        self.assertEqual((self.pushes(self.repo), self.pushes(self.test)), (False, True))
        self.assertEqual((self.known(self.repo), self.known(self.test)), ([], ["first"]))
        self.assertIn("No agent works in this copy", self.note(self.repo))
        self.assertIn("safe to delete", out)

    def test_a_file_git_ignores_that_is_only_in_the_test_copy_is_never_lost(self):
        self.make()
        (self.test / "out").mkdir(exist_ok=True)
        (self.test / "out/dev.db").write_text("my data")            # `out/` is ignored
        out = self.switch("mini", answers="n\n" * 8)
        self.assertEqual(self.kinds(), ("test", "live"))
        kept = [p for p in self.test.parent.glob("*.before-*/out/dev.db")]
        self.assertEqual([p.read_text() for p in kept], ["my data"], out)
        self.assertIn(".before-", out)
        # `.env` was declined, so the old copy has the only one, and removing that copy asks
        no = self.tty("spool", "--remove", "first", "--to", f"mac:{self.repo}", cwd=self.test, home=self.far, env={"FAR_HOME": str(self.base)}, answers="n\n", ok=False)
        self.assertIn(".env", no)
        self.assertTrue((self.repo / ".env").exists())

    def test_a_switch_that_was_finished_later_is_forgotten(self):
        self.make()
        self.trouble("turn", "before")
        self.switch("mini", ok=False)
        self.switch("mini")
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertNotIn("handed", F.load(str(self.repo / ".orchestrator/copy.json")))
        self.far_loom("spool", "--to", f"here:{self.far / 'tests/extra'}", "--test", "--name", "extra", "--go", cwd=self.test)
        self.switch("--to", f"mini:{self.test}")
        self.assertEqual(self.kinds(), ("live", "test"))
        self.assertIn("extra", self.known(self.repo))

    def test_a_break_just_after_the_files_went_over(self):
        self.make()
        (self.test / "there.txt").write_text("there\n")            # an edit that wasn't committed goes on a branch of its own
        self.trouble("finish", "after")
        self.switch("mini", ok=False)
        self.assertEqual(self.kinds(), ("live", "test"))
        (self.repo / "here.txt").write_text("here\n")
        self.switch("mini")
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertEqual((self.test / "here.txt").read_text(), "here\n")
        saved = [b for b in sh("git for-each-ref --format='%(refname)' refs/heads/weave-saved", self.test).split() if sh(f"git show {b}:there.txt || true", self.test).strip() == "there"]
        self.assertTrue(saved)

    def test_secret_files_that_wait_to_be_put_back_come_first(self):
        self.make()
        d = self.repo / ".orchestrator/carried/files"
        d.mkdir(parents=True)
        (d / "0").write_text("x")
        F.save(str(self.repo / ".orchestrator/carried.json"), {"id": "old", "files": [{"n": 0, "path": "~/.made/up", "mode": 0o600, "answer": None}]})
        self.assertIn("copies unpack", self.switch("mini", ok=False))
        self.assertEqual(self.kinds(), ("live", "test"))

    def test_a_session_with_a_terminal_isnt_the_user(self):
        self.make()
        out = self.switch("mini", env={"CODEX_THREAD_ID": "x"}, ok=False)
        self.assertIn("in your own terminal", out)
        self.assertEqual(self.kinds(), ("live", "test"))

    def test_every_kind_of_docker_volume_is_named_as_missing(self):
        import live
        import spool
        vols = {"take": [{"name": "p_db"}], "external": ["shared"], "other": ["nfs"], "unnamed": 2, "running": {}, "projects": []}
        here = mock.Mock(outside=[], special=[])
        with mock.patch.object(spool, "volumes_here", return_value=vols):
            self.assertEqual(live.missing(None, here, []), ["the Docker volume p_db", "the Docker volume shared", "the Docker volume nfs", "2 Docker volumes without a name"])

    def test_only_the_user_switches(self):
        self.make()
        self.assertIn("in your own terminal", self.loom("spool", "--live", "mini", ok=False))
        self.assertEqual(self.kinds(), ("live", "test"))

    def test_work_of_both_copies_is_joined(self):
        self.make()
        sh("git add -A && git commit -qm 'here' && echo a > here.txt", self.repo)
        sh("git add -A && echo b > there.txt && git add there.txt && git commit -qm 'there' && echo c > loose.txt", self.test)
        self.switch("mini")
        self.assertEqual(self.kinds(), ("test", "live"))
        log = sh("git log --format=%s", self.test)
        self.assertIn("here", log)
        self.assertIn("there", log + sh("git branch -a", self.test))
        self.assertTrue((self.test / "here.txt").exists())
        self.assertIn("weave-saved/", sh("git branch", self.test))      # edits nobody committed there
        self.assertFalse((self.repo / "there.txt").exists())            # the old Live copy keeps what it had

    def test_from_the_other_computer(self):
        self.make()
        sh("git add -A && git commit -qm later", self.repo)
        (self.test / "found.txt").write_text("a bug\n")
        out = self.far_switch("--to", f"mac:{self.repo}")
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertEqual(sh("git rev-parse HEAD", self.test), sh("git rev-parse HEAD", self.repo))
        self.assertIn(SECRET, (self.test / ".env").read_text())
        self.assertIn("weave-saved/", sh("git branch", self.test))
        self.assertEqual(self.known(self.test), ["first"])
        self.assertIn("safe to delete", out)

    def test_it_works_every_time(self):
        self.make()
        self.switch("mini")
        sh("git add -A && git commit -qm second", self.test)
        self.far_switch("first", "--to", f"mac:{self.repo}")
        self.assertEqual(self.kinds(), ("live", "test"))
        self.assertEqual(sh("git rev-parse HEAD", self.test), sh("git rev-parse HEAD", self.repo))
        self.assertEqual((self.known(self.repo), self.known(self.test)), (["mini"], []))
        (self.repo / "third.txt").write_text("3")
        self.switch("mini")
        self.assertTrue((self.test / "third.txt").exists())
        self.assertEqual((self.pushes(self.repo), self.pushes(self.test)), (False, True))

    def test_a_break_leaves_one_live_copy_and_a_rerun_goes_on(self):
        self.make()
        for op, how in (("recv", "half"), ("place", "after"), ("finish", "after")):
            with self.subTest(op):
                self.trouble(op, how)
                self.switch("mini", ok=False)
                self.assertEqual(self.kinds(), ("live", "test"))
                self.assertTrue(self.pushes(self.repo))
        self.trouble("turn", "before")                          # the old one has let go, the new one doesn't know yet
        self.switch("mini", ok=False)
        self.assertEqual(self.kinds(), ("test", "test"))
        self.switch("mini")
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertEqual(self.known(self.test), ["first"])

    def test_both_have_an_env_file_and_the_user_picks_by_name(self):
        self.make()
        (self.test / ".env").write_text(f"API_KEY={SECRET}9\nONLY_THERE=1\n")
        out = self.switch("mini", answers="y\nk\ni\n" + "y\n" * 6)
        self.assertIn("API_KEY", out)
        self.assertEqual((self.test / ".env").read_text(), f"API_KEY={SECRET}\nONLY_THERE=1\n")

    def test_a_secret_that_stays_is_named_as_missing(self):
        self.make()
        out = self.switch("mini", answers="n\n" + "y\n" * 6)
        self.assertFalse((self.test / ".env").exists())
        self.assertNotIn("safe to delete", out)
        self.assertIn(".env", out.partition("only here")[2])

    def test_the_other_test_copies_are_known_to_the_new_live_copy(self):
        self.make()
        self.loom("spool", "--to", "mini:~/tests/second", "--test", "--name", "second", "--go")
        self.switch("mini")
        self.assertEqual(self.known(self.test), ["second", "first"])
        (self.test / "newest.txt").write_text("x")
        self.far_loom("spool", "--refresh", "second", cwd=self.test)
        self.assertTrue((self.far / "tests/second/newest.txt").exists())

    def test_a_refresh_keeps_the_note_right_about_secrets(self):
        self.make()
        (self.test / ".env").write_text(f"API_KEY={SECRET}\n")
        self.tty("spool", "--refresh", "mini", answers="y\n")
        self.assertIn("it holds some", self.note(self.test))


class MoveTests(LiveCase):
    def test_a_move_lists_the_old_copy_as_a_test_copy(self):
        self.go()
        self.assertEqual(self.known(self.there), ["first"])


if __name__ == "__main__":
    unittest.main()
