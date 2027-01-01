"""One Live copy and its Test copies (v0.33, ADR-0047), over the fake `ssh` of the Move tests."""
from __future__ import annotations

import json
import os
import shutil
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
        # The git of the test's PATH: Windows would take the one of this process, and Git Bash's own finds no `sh` with that PATH
        r = subprocess.run([shutil.which("git", path=self.env["PATH"]), "push", "-q", "origin", "HEAD:refs/heads/tried"], cwd=repo, env=self.env, capture_output=True, encoding="utf-8", errors="replace")
        if r.returncode and F.NO_PUSH.partition(":")[0] not in r.stderr:           # it failed, but weave's block isn't why
            self.fail(f"git push failed in {repo}: {r.stderr}")
        return r.returncode == 0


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
            self.assertIn("this-is-a-test-copy", sh(f"git remote get-url --push {name}", self.repo))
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
        self.assertIn("weave copies live", self.loom("thread", "auth", "--approve", ok=False))
        self.assertEqual(self.kind(self.repo), "")


class TestCopyCase(CopyCase):
    def setUp(self):
        super().setUp()
        sh("printf '.env\\nout/\\n' > .gitignore && git add . && git commit -qm i", self.repo)
        (self.repo / ".env").write_text(f"API_KEY={SECRET}\n")
        (self.repo / "out").mkdir()
        (self.repo / "out/log.txt").write_text("built\n")
        sh("echo edited >> README.md && echo new > new.txt", self.repo)
        self.loom("spool", "--folder", "mini:~/tests")

    @property
    def test(self) -> Path:
        return self.far / "tests/proj"

    def make(self, *args, **kw):
        return self.loom("spool", "--to", "mini", "--test", *args, "--go", **kw)

    def copies(self) -> list[dict]:
        return F.load(str(self.repo / ".orchestrator/copies.json")).get("copies", [])


class MakeTests(TestCopyCase):
    def test_an_agent_makes_one_without_secrets_and_work_here_goes_on(self):
        plan = self.loom("spool", "--to", "mini", "--test")
        self.assertIn("stays behind: .env", plan)
        self.assertFalse(self.test.exists())
        out = self.make()
        self.assertIn("Test copy", out)
        self.assertEqual((self.kind(self.repo), self.kind(self.test)), ("live", "test"))
        # what git tracks, with uncommitted edits; ignored files stay behind
        self.assertIn("edited", (self.test / "README.md").read_text())
        self.assertTrue((self.test / "new.txt").exists())
        self.assertFalse((self.test / ".env").exists())
        self.assertFalse((self.test / "out").exists())
        self.assertIn("**Secrets:** none", self.note(self.test))
        # the Live copy goes on at once
        self.assertTrue(self.pushes(self.repo))
        self.loom("tie", "--reason", "x")
        self.assertFalse(self.pushes(self.test))
        self.assertIn("only in the Live copy", self.far_loom("tie", cwd=self.test, ok=False))
        self.assertIn("mini", self.loom("spool", "--copies"))

    def test_it_needs_a_folder_the_user_named(self):
        self.assertIn("copies folder", self.loom("spool", "--to", "other", "--test", ok=False))

    def test_a_folder_that_is_there_is_never_touched(self):
        self.test.mkdir(parents=True)
        (self.test / "mine.txt").write_text("x")
        self.assertIn("already", self.make(ok=False))
        self.assertEqual([p.name for p in self.test.iterdir()], ["mine.txt"])

    def test_several_on_one_computer_also_beside_the_live_one(self):
        self.make()
        self.assertIn("already", self.make(ok=False))
        self.loom("spool", "--to", "mini:~/tests/second", "--test", "--name", "second", "--go")
        self.loom("spool", "--to", f"here:{self.base / 'beside'}", "--test", "--name", "beside", "--go")
        self.assertEqual([c["name"] for c in self.copies()], ["mini", "second", "beside"])
        self.assertEqual(self.kind(self.base / "beside"), "test")
        self.assertTrue(self.pushes(self.repo))

    def test_a_secret_goes_only_when_the_user_chose_it_by_name(self):
        self.assertIn("in your own terminal", self.make("--secrets", ok=False))
        out = self.tty("spool", "--to", "mini", "--test", "--secrets", "--go", answers="y\n")
        self.assertIn(".env", out)
        self.assertIn(SECRET, (self.test / ".env").read_text())
        self.assertIn("No agent works in this copy", self.note(self.test))
        self.assertFalse((self.test / "out").exists())

    def test_a_secret_that_git_tracks_isnt_no_secret(self):
        (self.repo / "prod.pem").write_text("x")
        sh("git add prod.pem && git commit -qm key && git rm -q prod.pem && git commit -qm gone", self.repo)
        self.assertIn("prod.pem", self.make(ok=False))
        self.assertFalse(self.test.exists())

    def test_a_secret_git_has_not_seen_yet_stays_here_too(self):
        (self.repo / "app").mkdir()
        (self.repo / "app/server.key").write_text(SECRET)
        self.make()
        self.assertFalse((self.test / "app/server.key").exists())
        sh("git add app/server.key", self.repo)                         # git holds it from here on
        self.assertIn("server.key", self.loom("spool", "--refresh", "mini", ok=False))

    def test_a_token_in_a_remotes_address_stays_here(self):
        sh("git remote add gh https://ghp_madeUp1234567890madeUp1234567890@github.com/a/b.git", self.repo)
        self.assertIn("password or token", self.make(ok=False))
        self.assertFalse(self.test.exists())

    def test_an_approved_secret_counts_for_every_copy_on_that_computer(self):
        self.tty("spool", "--to", "mini", "--test", "--secrets", "--go", answers="y\n" * 6)
        out = self.tty("spool", "--to", "mini:~/tests/second", "--test", "--name", "second", "--secrets", "--go", answers="n\n" * 6)
        self.assertNotIn("Copy .env", out)
        self.assertIn(SECRET, (self.far / "tests/second/.env").read_text())

    def test_a_secret_with_a_name_in_capitals_is_one_too(self):
        for n in (".ENV.local", "prod.KEY", "cert.PEM"):
            (self.repo / n).write_text(SECRET)
        self.make()
        self.assertEqual([n for n in (".ENV.local", "prod.KEY", "cert.PEM") if (self.test / n).exists()], [])

    def test_a_proxy_password_in_gits_settings_stays_here(self):
        sh(f"git config http.proxy http://user:{SECRET}@proxy.invalid:8080", self.repo)
        self.assertIn("http.proxy", self.make(ok=False))
        self.assertFalse(self.test.exists())

    def test_a_connection_that_breaks_after_the_last_step_leaves_a_copy_that_is_known(self):
        self.trouble("finish", "after")
        self.make(ok=False)
        self.assertTrue(self.test.exists())
        self.assertEqual([c["name"] for c in self.copies()], ["mini"])
        (self.repo / "later.txt").write_text("x")
        self.trouble("finish", "after")
        self.loom("spool", "--refresh", "mini", ok=False)
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "mini"))

    def test_a_password_in_a_remotes_address_stays_here(self):
        sh(f"git remote add other https://user:{SECRET}@example.invalid/x.git", self.repo)
        self.assertIn("other", self.make(ok=False))
        self.assertFalse(self.test.exists())


class RefreshTests(TestCopyCase):
    def test_a_refresh_brings_the_newest_work(self):
        self.make()
        sh("git add -A && git commit -qm more && echo later > later.txt", self.repo)
        (self.test / "out").mkdir()
        (self.test / "out/run.txt").write_text("test output\n")
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "mini"))
        self.assertTrue((self.test / "later.txt").exists())
        self.assertEqual(sh("git rev-parse HEAD", self.test), sh("git rev-parse HEAD", self.repo))
        self.assertTrue((self.test / "out/run.txt").exists())          # what git ignores there stays there
        self.assertFalse(self.pushes(self.test))
        self.assertEqual(len(list((self.repo / ".orchestrator/moves").glob("*.json"))), 1)
        self.assertEqual([p.name for p in self.test.parent.iterdir()], ["proj"])        # nothing was its own, so nothing is kept beside it

    def test_a_stash_there_counts_as_work(self):
        self.make()
        sh("git stash -q -u", self.test)
        sh("git stash apply -q", self.test)
        self.assertIn("stashes", self.loom("spool", "--refresh", "mini", ok=False))

    def test_it_shows_what_was_changed_there_and_only_the_user_replaces_it(self):
        self.make()
        (self.test / "README.md").write_text("tried this\n")
        self.assertIn("README.md", self.loom("spool", "--refresh", "mini", ok=False))
        self.assertEqual((self.test / "README.md").read_text(), "tried this\n")
        self.assertIn("README.md", self.tty("spool", "--refresh", "mini", answers="y\n"))
        self.assertIn("edited", (self.test / "README.md").read_text())
        kept = next(p for p in self.test.parent.iterdir() if ".before-" in p.name)
        self.assertEqual((kept / "README.md").read_text(), "tried this\n")

    def test_approved_secrets_stay_and_a_new_one_asks_again(self):
        self.tty("spool", "--to", "mini", "--test", "--secrets", "--go", answers="y\n")
        self.loom("spool", "--refresh", "mini")
        self.assertIn(SECRET, (self.test / ".env").read_text())
        self.assertIn("**Secrets:** it holds some", self.note(self.test))


class RunTests(TestCopyCase):
    """The Live copy has the project's tests run in a Test copy."""
    SHOW = "python3 show.py"

    def setUp(self):
        super().setUp()
        (self.repo / "show.py").write_text("import os,pathlib\np = pathlib.Path('.env')\nprint('saw', p.read_text().strip() if p.exists() else 'nothing', os.path.basename(os.getcwd()))\n")
        cfg = self.repo / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text().replace("suite = []", f'suite = ["{self.SHOW}"]'))
        sh("git add -A && git commit -qm show", self.repo)

    def with_secrets(self):
        self.tty("spool", "--to", "mini", "--test", "--secrets", "--go", answers="y\n" * 6)

    def test_an_agent_has_the_projects_own_tests_run_where_nothing_is_secret(self):
        self.make()
        out = self.loom("spool", "--run", "mini")
        self.assertIn("saw nothing", out)
        self.assertIn("refreshed", out)                     # newer work here isn't in it
        self.assertIn("in your own terminal", self.loom("spool", "--run", "mini", "--command", "echo hi", ok=False))

    def test_with_secrets_only_what_the_user_said_yes_to_and_no_value_comes_back(self):
        self.with_secrets()
        self.assertIn("in your own terminal", self.loom("spool", "--run", "mini", ok=False))
        self.assertNotIn("saw", self.tty("spool", "--run", "mini", answers="n\n", ok=False))
        out = self.tty("spool", "--run", "mini", answers="y\n")
        self.assertIn("saw", out)
        self.assertNotIn(SECRET, out)
        out = self.loom("spool", "--run", "mini")           # the yes holds for this copy and this command
        self.assertIn("[redacted", out)
        self.assertNotIn(SECRET, out)

    def test_a_test_that_fails_there_fails_here(self):
        (self.repo / "show.py").write_text("print('broken'); raise SystemExit(3)\n")
        sh("git commit -qam broken", self.repo)
        self.make()
        out = self.loom("spool", "--run", "mini", ok=False)
        self.assertIn("broken", out)
        self.assertIn("exit 3", out)


class AfterTestRunTests(TestCopyCase):
    """What weave's own test run leaves in a Test copy isn't the user's change."""
    # a test run that writes a cache git doesn't ignore, a report, and output git ignores; `edit` names a file it also writes
    SUITE = ("import os,pathlib\n"
             "for d in ('__pycache__', 'out'): os.makedirs(d, exist_ok=True)\n"
             "for f in ('__pycache__/run.pyc', 'report.txt', 'out/run.txt'):\n"
             "    pathlib.Path(f).write_text('made by the run\\n')\n"
             "if os.path.exists('out/edit'):\n"
             "    with open(pathlib.Path('out/edit').read_text(), 'a') as fh: fh.write('written while the run went on\\n')\n")

    def setUp(self):
        super().setUp()
        (self.repo / "suite.py").write_text(self.SUITE)
        cfg = self.repo / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text().replace("suite = []", 'suite = ["python3 suite.py"]'))
        sh("git add -A && git commit -qm suite", self.repo)
        self.make()

    def tests_run(self):
        self.loom("spool", "--run", "mini")

    def refused(self, name: str):
        said = self.loom("spool", "--refresh", "mini", ok=False)
        self.assertIn(name, said)
        self.assertIn("Only the user", said)

    def test_refresh_after_our_own_test_run(self):
        self.tests_run()
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "mini"))
        # what the run made is still known after a refresh, also to a second run and a removal
        self.tests_run()
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "mini"))
        self.loom("spool", "--remove", "mini")
        self.assertFalse(self.test.exists())

    def test_removal_straight_after_a_test_run(self):
        self.tests_run()
        self.tests_run()
        self.loom("spool", "--remove", "mini")
        self.assertFalse(self.test.exists())

    def test_compared_before_and_after(self):
        self.tests_run()
        (self.test / "report.txt").write_text("my notes\n")
        self.refused("report.txt")
        self.tests_run()                    # it writes over the user's notes: still the user's, since they were there before
        self.refused("report.txt")

    def test_the_live_copy_later_sends_what_the_run_made(self):
        self.tests_run()
        (self.repo / "report.txt").write_text("made by the run\n")
        sh("git add report.txt && git commit -qm report", self.repo)
        self.loom("spool", "--refresh", "mini")
        self.assertIn("nothing was changed there", self.loom("spool", "--refresh", "mini"))
        self.loom("spool", "--remove", "mini")
        self.assertFalse(self.test.exists())

    def test_an_ignored_file_of_the_users_stays_theirs(self):
        (self.test / "out").mkdir()
        (self.test / "out/run.txt").write_text("my own\n")
        self.tests_run()
        self.assertIn("out/run.txt", self.loom("spool", "--remove", "mini", ok=False))

    def test_the_users_change_still_stops_it(self):
        readme = self.test / "README.md"
        was = readme.read_text()
        readme.write_text(was + "before the run\n")
        (self.test / "out").mkdir()
        (self.test / "out/edit").write_text("README.md")
        self.tests_run()                    # the run writes it too
        self.refused("README.md")
        readme.write_text(was)
        self.tests_run()                    # only while the run goes on
        self.refused("README.md")
        readme.write_text(was)
        (self.test / "out/edit").unlink()
        self.tests_run()
        readme.write_text(was + "after the run\n")
        self.refused("README.md")

    def test_a_new_file_from_while_the_run_went_on_is_never_thrown_away(self):
        (self.test / "out").mkdir()
        (self.test / "out/edit").write_text("idea.txt")         # weave can't tell this from a file the tests wrote
        self.tests_run()
        self.loom("spool", "--refresh", "mini")
        kept = next(p for p in self.test.parent.iterdir() if ".before-" in p.name)
        self.assertIn("while the run", (kept / "idea.txt").read_text())

    def test_foreign_pycache_counts(self):
        (self.test / "__pycache__").mkdir()
        (self.test / "__pycache__/mine.pyc").write_text("by hand\n")
        self.refused("__pycache__/mine.pyc")
        self.tests_run()                    # the run adds to the folder, and what was there stays the user's
        self.refused("__pycache__/mine.pyc")


class RemoveTests(TestCopyCase):
    def test_only_what_weave_made_goes(self):
        self.make()
        (self.test.parent / "other project").mkdir()
        self.loom("spool", "--remove", "mini")
        self.assertEqual([p.name for p in self.test.parent.iterdir()], ["other project"])
        self.assertEqual(self.copies(), [])

    def test_a_changed_one_asks_first(self):
        self.make()
        (self.test / "found.txt").write_text("a bug\n")
        self.assertIn("found.txt", self.loom("spool", "--remove", "mini", ok=False))
        self.assertTrue(self.test.exists())
        self.tty("spool", "--remove", "mini", answers="n\n", ok=False)
        self.assertTrue(self.test.exists())
        self.tty("spool", "--remove", "mini", answers="y\n")
        self.assertFalse(self.test.exists())

    def test_a_folder_that_isnt_this_copy_stays(self):
        self.make()
        system.rmtree(self.test)
        self.test.mkdir()
        (self.test / "mine.txt").write_text("x")
        self.tty("spool", "--remove", "mini", answers="y\n", ok=False)
        self.assertTrue((self.test / "mine.txt").exists())


if __name__ == "__main__":
    unittest.main()
