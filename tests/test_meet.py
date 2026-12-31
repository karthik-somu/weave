"""Where Test copies meet hidden secrets (v0.33: ADR-0047, and section 3 of the ticket)."""
import json
import unittest
from unittest import mock

import test_loom  # noqa: F401  (puts the scripts folder on sys.path)
import blocks
import helper
import hidden
import limits
import quick
from test_lend import LendCase
from test_live import LiveCase


class BlockedReadTests(LendCase):
    """An agent runs loom and can't read `.env`, as after `loom selvage --on`."""

    def test_it_makes_and_refreshes_a_copy(self):
        (self.repo / ".env").chmod(0)
        self.assertIn("stays behind: .env", self.make())
        self.assertFalse((self.test / ".env").exists())
        (self.repo / "more.txt").write_text("x")
        self.loom("spool", "--refresh", "mini")
        self.assertTrue((self.test / "more.txt").exists())

    def test_it_lends_a_change_and_brings_it_back(self):
        self.lend()
        with self.there_now():
            self.build("auth/01")
            self.build("auth/02")
        (self.repo / ".env").chmod(0)
        self.loom("lend")
        self.loom("lend", "--back")
        self.assertIsNone(self.loan())


class UnattendedTests(LendCase):
    def open_to(self, repo, home):
        with mock.patch.dict("os.environ", quick.home(home)):
            hidden.forget()
            try:
                return hidden.readable(repo)
            finally:
                hidden.forget()

    def test_a_copy_without_secrets_needs_no_switch_and_one_that_got_some_does(self):
        self.lend()
        self.assertEqual(self.open_to(self.repo, self.base), [".env"])
        self.assertEqual(self.open_to(self.test, self.far), [])
        (self.test / ".env").write_text("A=1\n")
        self.assertEqual(self.open_to(self.test, self.far), [".env"])


class SwitchTests(LiveCase):
    """The blocking belongs to one computer, and its settings lie in the project's folder."""
    MINE = {"permissions": {"allow": ["Bash(ls *)"]}}

    def block(self):
        f = self.repo / blocks.LOCAL
        f.parent.mkdir(exist_ok=True)
        f.write_text(json.dumps(self.MINE))
        with mock.patch.dict("os.environ", quick.home(self.base)):
            d = {"root": str(self.repo), "repos": {"": {"path": str(self.repo), "trees": str(self.repo) + ".weave"}}, "files": [".env"], "out": [], "vars": [],
                 "commands": [], "setup": [], "on": True}
            blocks.put(d, ("claude-code",))
            hidden.forget()
        self.assertIn(".env", f.read_text())

    def settled(self, there, out):
        self.assertEqual(json.loads((there / blocks.LOCAL).read_text()), self.MINE)         # the user's own came along, weave's didn't
        self.assertEqual([p.name for p in (there / ".claude").glob("settings*")], ["settings.local.json"])
        self.assertIn(".env", (self.repo / blocks.LOCAL).read_text())                        # here it is still blocked
        self.assertIn("settings secrets", out)

    def test_a_switch_leaves_the_blocking_of_the_old_computer_behind(self):
        self.make()
        self.block()
        self.settled(self.test, self.switch("mini"))

    def test_the_blocking_here_is_back_when_the_live_copy_is(self):
        self.make()
        self.block()
        was = json.loads((self.repo / blocks.LOCAL).read_text())
        self.switch("mini", answers="y\nn\nn\n")
        self.switch("--to", f"mini:{self.test}", answers="y\nn\nn\n")
        self.assertEqual(self.kinds(), ("live", "test"))
        self.assertEqual(json.loads((self.repo / blocks.LOCAL).read_text()), was)
        with mock.patch.dict("os.environ", quick.home(self.base)):             # and it can still be taken out
            hidden.forget()
            blocks.take(hidden.of(self.repo))
            hidden.forget()
        self.assertEqual(json.loads((self.repo / blocks.LOCAL).read_text()), self.MINE)

    def test_so_does_a_switch_that_the_test_copy_starts(self):
        self.make()
        self.block()
        out = self.tty("spool", "--live", "--to", f"mac:{self.repo}", cwd=self.test, home=self.far, env={"FAR_HOME": str(self.base)}, answers="y\n" * 6)
        self.settled(self.test, out)

    def test_so_does_a_move(self):
        self.block()
        self.settled(self.there, self.go())


class HelperTests(unittest.TestCase):
    def test_a_session_refused_for_secrets_leaves_its_place_to_the_next(self):
        jobs = [{"id": n, "kind": "session", "phase": "got", "project": n, "worktree": n} for n in ("one", "two", "three")]
        said = []

        def advance(j):
            if j["id"] == "one":
                raise hidden.HiddenError("this project has secret files that agents can read")
            j["phase"] = "running"
        step = mock.Mock(jobs=lambda: list(jobs), advance=advance, forget=jobs.remove, failed=lambda j, why: said.append((j["id"], why)))
        with mock.patch.object(limits, "sessions", return_value=1), mock.patch.object(limits, "elsewhere", return_value=0), mock.patch.object(limits, "note") as note:
            helper.Step.each(step)
        self.assertEqual([(j["id"], j["phase"]) for j in jobs], [("two", "running"), ("three", "got")])
        self.assertEqual(said[0][0], "one")
        self.assertEqual(note.call_args[0][1], 1)


if __name__ == "__main__":
    unittest.main()
