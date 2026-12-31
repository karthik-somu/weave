"""One Live copy, also when the two computers can't reach each other; and what stays true around a switch (v0.33, ADR-0047)."""
import unittest
from pathlib import Path

import test_loom  # noqa: F401  (puts the scripts folder on sys.path)
import spool_far as F
from test_live import LiveCase
from test_loom import sh
from test_spool import SECRET


class MarkCase(LiveCase):
    """No GitHub here: a folder stands in for it. weave can't ask whether that is private, so it asks the user, as for a public repo."""
    def mark(self) -> str:
        return sh("git ls-remote origin 'refs/weave/live/*'", self.repo).partition("\t")[0]



class MarkTests(MarkCase):
    def test_a_switch_leaves_a_mark_with_nothing_of_the_project_in_it(self):
        self.make()
        self.switch("mini")
        mark = self.mark()
        self.assertTrue(mark)
        said = sh(f"git fetch -q origin $(git ls-remote origin 'refs/weave/live/*' | cut -f2) && git show -s --format='%an %ae %B' {mark} && git ls-tree {mark}", self.repo)
        self.assertRegex(" ".join(said.split()), r"^weave weave@localhost weave: live [0-9a-f]{12} \d+$")
        self.assertNotIn("weave/live", sh("git branch -a", self.test))

    def test_without_a_yes_a_public_repo_gets_none(self):
        self.make()
        self.switch("mini", answers="y\nn\nn\n")
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertEqual(self.mark(), "")

    def test_a_copy_that_was_replaced_unseen_finds_out_before_it_pushes(self):
        self.make()
        self.switch("mini")                                   # both know the mark
        self.far_switch("first", "--to", f"mac:{self.repo}")
        old = {f: (self.repo / ".orchestrator" / f).read_text() for f in ("copy.json", "copies.json")}
        self.switch("mini")
        for f, text in old.items():                             # this computer was off then, and never heard of it
            (self.repo / ".orchestrator" / f).write_text(text)
        F.pushing(str(self.repo), True)
        out = self.loom("spool", "--check-live", ok=False)
        self.assertIn("another copy", out)
        self.assertEqual(self.kind(self.repo), "test")
        self.assertFalse(self.pushes(self.repo))


    def test_a_teammates_copies_of_the_same_repo_are_another_family(self):
        self.make()
        self.switch("mini", answers="y\ny\nn\n")
        mate = self.base / "mate"
        sh(f"git clone -q '{sh('git remote get-url origin', self.repo).strip()}' '{mate}'", self.base)
        F.set_copy(str(mate), [str(mate)], {"kind": "live", "id": "abcdefabcdef", "name": "first", "at": "2026-12-31"})
        self.assertIn("no other copy", self.loom("spool", "--check-live", cwd=mate))
        self.assertEqual(self.kind(mate), "live")

    def test_a_move_after_a_switch_leaves_a_live_copy_that_can_push(self):
        self.make()
        self.switch("mini", answers="y\ny\nn\n")
        self.switch("--to", f"mini:{self.test}", answers="y\ny\nn\n")
        self.assertEqual(self.kind(self.repo), "live")
        self.go(to="mini:~/moved/proj", answers="y\n" * 6)
        there = self.far / "moved/proj"
        self.assertEqual(self.kind(there), "live")
        self.assertIn("no other copy", self.loom("spool", "--check-live", cwd=there))

    def test_a_lost_copy_is_replaced_while_the_repo_cant_be_reached(self):
        self.make()
        self.switch("mini", answers="y\ny\nn\n")
        origin = Path(sh("git remote get-url origin", self.repo).strip())
        origin.rename(origin.with_name("away"))
        self.tty("spool", "--live", "--lost", "--to", f"down:{self.test}", answers="y\ny\n")
        origin.with_name("away").rename(origin)
        self.assertIn("no other copy", self.loom("spool", "--check-live"))
        self.assertEqual(self.kind(self.repo), "live")


    def test_a_switch_without_a_network_leaves_a_live_copy_that_stays_live(self):
        self.make()
        self.switch("mini", answers="y\ny\nn\n")
        self.far_switch("first", "--to", f"mac:{self.repo}", answers="y\ny\nn\n")
        origin = Path(sh("git remote get-url origin", self.repo).strip())
        origin.rename(origin.with_name("away"))
        self.switch("mini", answers="y\ny\nn\n")
        origin.with_name("away").rename(origin)
        self.assertIn("no other copy", self.far_loom("spool", "--check-live", cwd=self.test))
        self.assertEqual(self.kinds(), ("test", "live"))


class LostTests(MarkCase):
    def test_the_old_copy_of_a_move_can_take_over_and_join_later(self):
        self.go()
        self.tty("spool", "--live", "--lost", "--to", f"down:{self.there}", answers="y\ny\n")
        self.loom("tie", "--reason", "x")
        name = self.known(self.repo)[-1]
        self.tty("spool", "--bring", name, "--to", f"mini:{self.there}", answers="y\n" * 6)
        self.assertEqual((self.kind(self.repo), self.kind(self.there)), ("live", "test"))
        self.assertFalse(F.load(str(self.repo / ".orchestrator/copies.json"))["copies"][-1].get("lost"))         # it was seen again

    def test_a_live_copy_on_the_same_computer_isnt_lost(self):
        self.loom("spool", "--to", f"here:{self.base / 'other/proj'}", "--test", "--name", "beside", "--go")
        beside = self.base / "other/proj"
        self.assertIn("is on this computer", self.tty("spool", "--live", "--lost", cwd=beside, answers="y\ny\n", ok=False))
        self.assertEqual((self.kind(self.repo), self.kind(beside)), ("live", "test"))

    def test_only_when_it_is_out_of_reach_and_after_a_warning(self):
        self.make()
        out = self.tty("spool", "--live", "--lost", "--to", f"mac:{self.repo}", cwd=self.test, home=self.far, env={"FAR_HOME": str(self.base)}, answers="y\n", ok=False)
        self.assertIn("can be reached", out)
        self.assertEqual(self.kinds(), ("live", "test"))
        out = self.tty("spool", "--live", "--lost", "--to", f"down:{self.repo}", cwd=self.test, home=self.far, answers="y\ny\n")
        self.assertIn("last refreshed", out)
        self.assertEqual(self.kind(self.test), "live")
        self.assertTrue(self.pushes(self.test))

    def test_it_still_knows_the_others_and_calls_the_lost_one_by_its_name(self):
        self.make()
        self.loom("spool", "--to", "mini:~/tests/second", "--test", "--name", "second", "--go")
        self.switch("mini", answers="y\ny\nn\n")
        out = self.tty("spool", "--live", "--lost", "--to", f"down:{self.test}", answers="y\ny\n")
        self.assertIn("copies bring mini", out)
        self.assertEqual(self.known(self.repo), ["second", "mini"])

    def test_the_one_that_comes_back_becomes_a_test_copy_and_its_work_can_be_brought(self):
        self.make()
        self.tty("spool", "--live", "--lost", "--to", f"down:{self.repo}", cwd=self.test, home=self.far, answers="y\ny\n")
        sh("git add -A && echo x > only_here.txt && git add only_here.txt && git commit -qm 'only here'", self.repo)
        out = self.tty("spool", "--refresh", "first", "--to", f"mac:{self.repo}", cwd=self.test, home=self.far, env={"FAR_HOME": str(self.base)}, answers="n\n", ok=False)
        self.assertEqual(self.kinds(), ("test", "live"))
        self.assertIn("copies bring", out)
        self.assertTrue((self.repo / "only_here.txt").exists())


class BringTests(MarkCase):
    def test_edits_come_into_the_live_copy_without_a_switch(self):
        self.make()
        self.loom("spool", "--to", "mini:~/tests/second", "--test", "--name", "second", "--go")
        sh("git add -A && echo fix > fix.txt && git add fix.txt && git commit -qm 'a fix'", self.test)
        self.loom("tie", "--reason", "x")
        self.assertIn("in your own terminal", self.loom("spool", "--bring", "mini", ok=False))
        self.tty("spool", "--bring", "mini", answers="y\n" * 6)
        self.assertEqual((self.repo / "fix.txt").read_text(), "fix\n")
        self.assertEqual(self.kinds(), ("live", "test"))
        self.assertTrue(self.pushes(self.repo))
        self.assertEqual(self.known(self.repo), ["mini", "second"])
        self.assertEqual(sh("git rev-parse HEAD", self.test), sh("git rev-parse HEAD", self.repo))
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "second"))
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "mini"))


class SecretsLeftTests(MarkCase):
    def test_the_old_copy_loses_its_secrets_only_on_the_users_word(self):
        self.make()
        self.switch("mini", answers="y\ny\nn\n")
        self.assertTrue((self.repo / ".env").exists())

    def test_and_is_open_to_agents_then(self):
        self.make()
        self.switch("mini", answers="y\ny\ny\n")
        self.assertFalse((self.repo / ".env").exists())
        self.assertIn(SECRET, (self.test / ".env").read_text())
        self.assertIn("**Secrets:** none", self.note(self.repo))
        self.assertEqual(F.load(str(self.test / ".orchestrator/copies.json"))["copies"][0]["secrets"], [])     # a refresh doesn't bring them back

    def test_their_removal_isnt_work_that_comes_back_into_the_live_copy(self):
        self.make()
        self.switch("mini", answers="y\ny\ny\n")
        sh("git add -A && echo fix > fix.txt && git add fix.txt && git commit -qm 'a fix'", self.repo)
        env = {"FAR_HOME": str(self.base)}
        self.tty("tie", "--reason", "x", cwd=self.test, home=self.far, answers="")
        out = self.tty("spool", "--bring", "first", "--to", f"mac:{self.repo}", cwd=self.test, home=self.far, env=env, answers="y\n" * 6)
        self.assertTrue((self.test / "fix.txt").exists())
        self.assertIn(SECRET, (self.test / ".env").read_text())
        self.assertNotIn("Replace it?", out)                    # it was just brought in

    def test_a_lost_copy_gives_them_back(self):
        self.make()
        self.switch("mini", answers="y\ny\ny\n")
        out = self.tty("spool", "--live", "--lost", "--to", f"down:{self.test}", answers="y\ny\n")
        self.assertIn("missing here: .env", out)
        self.loom("tie", "--reason", "x")
        self.tty("spool", "--bring", "mini", "--to", f"mini:{self.test}", answers="y\n" * 6)
        self.assertIn(SECRET, (self.repo / ".env").read_text())
        self.assertEqual(F.load(str(self.test / ".orchestrator/copy.json"))["docker"], "mini")


class UnlockedTests(MarkCase):
    def test_the_user_says_which_of_two_old_copies_is_live(self):
        self.go()
        for r in (self.repo, self.there):
            for f in ("copy.json", "COPY.md", "copies.json"):
                (r / ".orchestrator" / f).unlink(missing_ok=True)
            F.pushing(str(r), True)
        m = F.load(str(self.repo / ".orchestrator/move.json"))
        F.save(str(self.repo / ".orchestrator/move.json"), {**m, "locked": False})
        self.tty("spool", "--live", answers="y\n")
        self.assertEqual((self.kind(self.repo), self.kind(self.there)), ("live", "test"))
        self.assertEqual((self.pushes(self.repo), self.pushes(self.there)), (True, False))
        self.assertEqual(self.known(self.repo), ["mini"])


class AroundTests(MarkCase):
    def test_a_pause_offers_a_refresh_and_does_it_where_the_user_said_so(self):
        self.make()
        (self.repo / "later.txt").write_text("x")
        self.assertIn("weave copies refresh mini", self.loom("tie", "--reason", "x"))
        self.assertFalse((self.test / "later.txt").exists())
        self.loom("spool", "--auto", "on")
        self.loom("rethread", "--resume")
        self.loom("tie", "--reason", "x")
        self.assertTrue((self.test / "later.txt").exists())

    def test_a_copy_that_cant_be_reached_doesnt_stop_a_pause(self):
        self.make()
        self.loom("spool", "--auto", "on")
        self.trouble("look", "before")
        self.assertIn("wasn't refreshed", self.loom("tie", "--reason", "x"))

    def test_two_copies_on_one_computer_have_docker_names_of_their_own(self):
        self.make()
        self.loom("spool", "--to", f"here:{self.base / 'other/proj'}", "--test", "--name", "beside", "--go")
        import loom as L
        a, b = L.Loom(root=self.repo), L.Loom(root=self.base / "other/proj")
        self.assertEqual(a.repo_label(None), b.repo_label(None))
        self.assertNotEqual(a.docker_label(None), b.docker_label(None))


if __name__ == "__main__":
    unittest.main()
