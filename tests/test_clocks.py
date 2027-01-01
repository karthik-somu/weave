"""Computers whose clocks are hours apart, in other time zones (v0.33, ADR-0047). A wrong time may be shown; no work is lost, and the right copy
is live: what is newer follows from commits and hashes, never from a clock."""
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

import lend
import spool_far as F
from test_lend import LendCase
from test_loom import sh
from test_mark import MarkCase

APART = {"ahead": ((0, -8), (7, 9)), "behind": ((0, 5.5), (-7, -8))}             # (hours off, time zone) here, and on the other computer


class ClockCase:
    def clocks(self, here, far):
        self.env.update(TEST_CLOCKS=json.dumps({os.path.realpath(self.base): here, os.path.realpath(self.far): far}), PYTHONPATH=str(Path(__file__).parent / "clock"))

    def shown(self, off, zone) -> str:
        return time.strftime("%Y-%m-%d %H", time.gmtime(time.time() + 3600 * (off + zone)))


class CopyClockTests(ClockCase, MarkCase):
    def refresh(self, here, far):
        self.clocks(here, far)
        self.make()
        self.assertIn(F.load(str(self.test / ".orchestrator/copy.json"))["refreshed"][:13], (self.shown(*here), self.shown(here[0] - 1, here[1])))
        (self.test / "tried.txt").write_text("only there\n")
        (self.repo / "README.md").write_text("newest\n")
        self.assertIn("tried.txt", self.loom("spool", "--refresh", "mini", ok=False))
        self.assertTrue((self.test / "tried.txt").exists())
        (self.test / "tried.txt").unlink()
        self.loom("spool", "--refresh", "mini")
        self.assertEqual((self.test / "README.md").read_text(), "newest\n")
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "mini"))

    def test_a_refresh_with_a_clock_ahead(self):
        self.refresh(*APART["ahead"])

    def test_a_refresh_with_a_clock_behind(self):
        self.refresh(*APART["behind"])

    def switches(self, here, far):
        self.clocks(here, far)
        self.make()
        commit = "echo {0} > {0}.txt && git add {0}.txt && git commit -qm {0}"
        sh(commit.format("mac"), self.repo)
        sh(commit.format("pc"), self.test)
        self.switch("mini")
        self.assertEqual(self.kinds(), ("test", "live"))
        sh(commit.format("later"), self.test)
        self.far_switch("first", "--to", f"mac:{self.repo}")
        self.assertEqual(self.kinds(), ("live", "test"))
        for x in ("mac", "pc", "later"):
            self.assertEqual((self.repo / f"{x}.txt").read_text(), f"{x}\n")
        self.assertIn("no other copy", self.loom("spool", "--check-live"))
        self.assertEqual((self.pushes(self.repo), self.pushes(self.test)), (True, False))

    def test_switches_with_a_clock_ahead(self):
        self.switches(*APART["ahead"])

    def test_switches_with_a_clock_behind(self):
        self.switches(*APART["behind"])


class MarkClockTests(ClockCase, MarkCase):
    """A copy that became live while the repo was out of reach looks later whether another one is."""
    def without_the_repo(self, do):
        origin = Path(sh("git remote get-url origin", self.repo).strip())
        origin.rename(origin.with_name("away"))
        do()
        origin.with_name("away").rename(origin)

    def test_the_mark_of_the_lost_copy_is_older_though_its_clock_was_ahead(self):
        self.clocks(*APART["ahead"])
        self.make()
        self.far_switch("--to", f"mac:{self.repo}")              # started there, so the mark has that computer's time
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertGreater(int(sh(f"git --git-dir='{self.base / 'hub.git'}' show -s --format=%ct {self.mark()}", self.base)), time.time() + 6 * 3600)
        self.without_the_repo(lambda: self.tty("spool", "--live", "--lost", "--to", f"down:{self.test}", answers="y\ny\n"))
        self.assertIn("no other copy", self.loom("spool", "--check-live"))
        self.assertEqual(self.kind(self.repo), "live")

    def test_a_copy_that_became_live_meanwhile_counts_though_this_clock_is_ahead(self):
        self.clocks(*APART["ahead"])
        self.make()
        self.loom("spool", "--to", "mini:~/tests/second", "--test", "--name", "second", "--go")
        self.without_the_repo(lambda: self.tty("spool", "--live", "--lost", "--to", f"down:{self.repo}", cwd=self.test, home=self.far, answers="y\ny\n"))
        self.switch("second")                                    # it wasn't lost at all, and handed over to another copy
        theirs = self.mark()
        self.assertTrue(theirs)
        self.assertIn("another copy", self.far_loom("spool", "--check-live", cwd=self.test, ok=False))
        self.assertEqual((self.kind(self.test), self.kind(self.far / "tests/second")), ("test", "live"))
        self.assertEqual(self.mark(), theirs)


    def test_two_switches_without_the_repo_leave_a_mark_once_it_is_back(self):
        self.make()
        def both():
            self.switch("mini", answers="y\ny\nn\n")
            self.far_switch("first", "--to", f"mac:{self.repo}", answers="y\ny\nn\n")
        self.without_the_repo(both)
        self.assertEqual(self.mark(), "")
        self.assertIn("no other copy", self.loom("spool", "--check-live"))
        self.assertTrue(self.mark())

    def test_one_that_knew_too_little_asks_for_the_users_word_again(self):
        """It was refreshed before its Live copy had a mark, so it can't tell that mark from the one of a third copy."""
        self.make()
        self.loom("spool", "--to", "mini:~/tests/second", "--test", "--name", "second", "--go")
        second = self.far / "tests/second"
        self.switch("mini")
        self.far_switch("first", "--to", f"mac:{self.repo}")
        lost = lambda: self.tty("spool", "--live", "--lost", "--to", f"down:{self.repo}", cwd=second, home=self.far, answers="y\ny\n")
        self.without_the_repo(lost)
        self.assertIn("copies live --lost", self.far_loom("spool", "--check-live", cwd=second, ok=False))
        self.assertEqual(self.kind(second), "test")
        lost()
        self.assertIn("no other copy", self.far_loom("spool", "--check-live", cwd=second))
        self.assertEqual(self.kind(second), "live")
        self.assertEqual(len(self.known(second)), len(set(self.known(second))))
        self.assertIn("another copy", self.loom("spool", "--check-live", ok=False))         # and the lost one hears of it


class LoanClockTests(ClockCase, LendCase):
    def loan_comes_back(self, here, far):
        self.clocks(here, far)
        self.lend()
        self.build("shop/01")
        with self.there_now():
            self.build("auth/01")
            self.build("auth/02")
        self.loom("lend", "--back", "mini")
        self.assertEqual([self.state(x)["state"] for x in ("auth/01", "auth/02", "shop/01")], ["INTEGRATED"] * 3)
        self.assertIn("src/session_cookie.py", self.on("weave/auth"))
        self.assertIsNone(self.loan())

    def test_a_loan_with_a_clock_ahead(self):
        self.loan_comes_back(*APART["ahead"])

    def test_a_loan_with_a_clock_behind(self):
        self.loan_comes_back(*APART["behind"])

    def test_a_look_that_seems_to_be_in_the_future_doesnt_stop_the_next(self):
        """The new Live copy takes over when the last look was, by the clock of the old one."""
        looked = []
        for off in (-60, 7 * 3600):
            e = {"name": "mini", "to": "mini", "loan": {"id": "x", "got": {"looked": time.time() + off}}}
            with mock.patch.object(lend.W, "listed", lambda top: [e]), mock.patch.object(lend.S, "connect"), mock.patch.object(lend, "look", lambda *_: looked.append(off)):
                lend.look_at_all(None, quiet=True)
        self.assertEqual(looked, [7 * 3600])


if __name__ == "__main__":
    unittest.main()
