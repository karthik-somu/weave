"""v0.34: the backup runs by itself: choosing the place, the occasions, restoring (docs/proposals/v0-34.md, section 2).
Run: python3 -m unittest discover -s tests -p "test_backup_run.py"
"""
from __future__ import annotations

import contextlib
import dataclasses
import io
import os
import shutil
import sys
import time
import tokenize
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import system
from test_loom import LoomTestCase
from test_spool import SpoolCase

import backup  # noqa: E402  (quick put the scripts folder on sys.path)
import backup_far  # noqa: E402
import backup_when  # noqa: E402
import loom as L  # noqa: E402
import names as N  # noqa: E402
import settings as S  # noqa: E402
import treadle as Q  # noqa: E402

VALUE = "madeup-51c0ffee77"


def not_for_python_3_11(path: Path) -> list[str]:
    """The f-strings in this file that only Python 3.12 or later can read, as "name:line". An older Python tries the file itself."""
    if sys.version_info < (3, 12):
        try:
            compile(path.read_bytes(), str(path), "exec")
        except SyntaxError as exc:
            return [f"{path.name}:{exc.lineno}"]
        return []
    bad, open_quotes = [], []
    with open(path, "rb") as f:
        for t in tokenize.tokenize(f.readline):
            if t.type == tokenize.FSTRING_END:
                open_quotes.pop()
                continue
            if open_quotes and t.type != tokenize.FSTRING_MIDDLE:
                new_line = t.type == tokenize.NL and len(open_quotes[-1]) == 1
                if "\\" in t.string or open_quotes[-1] in t.string or t.type == tokenize.COMMENT or new_line:
                    bad.append(f"{path.name}:{t.start[0]}")
            if t.type == tokenize.FSTRING_START:
                open_quotes.append(t.string.lstrip("rRfFbB"))
    return bad


class OldestPythonTests(unittest.TestCase):
    def test_every_script_can_be_read_by_python_3_11(self):
        """settings.py is loaded for every command, so one f-string that 3.11 can't read stops them all."""
        scripts = sorted(Path(S.__file__).parent.glob("*.py"))
        self.assertIn("settings.py", [p.name for p in scripts])
        self.assertEqual([at for p in scripts for at in not_for_python_3_11(p)], [])


class BackupRunTests(LoomTestCase):
    def setUp(self):
        super().setUp()
        self.base = Path(os.path.realpath(self.base))
        self.repo = self.base / "proj"
        self.disk = self.base / "disk"
        self.home_dir = self.base / "home"
        for d in (self.disk, self.home_dir):
            d.mkdir()
        self.env = {**self.env, **quick.home(self.home_dir), "GIT_ALLOW_PROTOCOL": "file"}
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))
        (self.repo / ".git" / "info" / "exclude").write_text(".env\n", encoding="utf-8")
        (self.repo / ".env").write_text(f"API_TOKEN={VALUE}\n", encoding="utf-8")
        (self.repo / "work.txt").write_text("under way\n", encoding="utf-8")
        self.was = os.getcwd()
        os.chdir(self.repo)

    def tearDown(self):
        os.chdir(self.was)          # before the folders go: Windows removes none that a program is in
        super().tearDown()

    def lm(self):
        return L.Loom(root=self.repo)

    def said(self, fn, *args, **kw) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            fn(*args, **kw)
        return out.getvalue()

    def made(self) -> list:
        return backup.listed(self.disk)

    def choose(self, place: Path | str | None = None) -> str:
        return self.said(S.command, self.lm(), ["settings", "backup", str(place or self.disk)])

    def test_choose_show_and_off(self):
        self.assertIn("No place is chosen", self.loom("settings", "backup"))
        self.assertIn(str(self.disk), self.loom("settings", "backup", str(self.disk)))
        self.assertIn("No backup yet", self.loom("settings", "backup"))
        Q.back_up(self.lm(), "pause")
        out = self.loom("settings", "backup")
        self.assertIn(str(self.disk), out)
        self.assertRegex(out, r"less than a minute old")
        self.assertIn("1 backup", out)
        self.assertIn(".env", out)
        self.assertNotIn(VALUE, out)
        self.assertIn("off", self.loom("settings", "backup", "off"))
        self.assertIn("No place is chosen", self.loom("settings", "backup"))
        self.assertIn("there is no folder", self.loom("settings", "backup", str(self.base / "nowhere"), ok=False))
        self.assertIn("inside the project", self.loom("settings", "backup", str(self.repo / ".orchestrator"), ok=False))

    def test_made_at_each_occasion(self):
        self.choose()
        calls = []
        with mock.patch.object(Q, "back_up", lambda loom, occasion: calls.append(occasion)):
            self.said(self.lm_pause)
            lm = self.lm()
            with lm.lock():
                lm.event("queue-start", None, run={"tickets": [], "at": "2027-01-01T00:00:00", "until": 0, "mode": "now", "rules": {}})
            self.said(Q.stop, self.lm(), "you stopped it")
        self.assertEqual(calls, ["pause", "end"])
        # the real thing: a pause makes one, work within the hour none, and an end one
        Q.back_up(self.lm(), "pause")
        first = self.made()
        self.assertEqual(len(first), 1)
        (self.repo / "work.txt").write_text("more\n", encoding="utf-8")
        Q.back_up(self.lm(), "work")
        self.assertEqual(len(self.made()), 1)
        Q.back_up(self.lm(), "end")
        self.assertEqual(len(self.made()), 2)

    def test_made_by_a_step_and_at_the_end_of_a_run(self):
        self.choose()
        calls = []
        patches = [mock.patch.object(Q, "back_up", lambda loom, occasion: calls.append(occasion)), mock.patch.object(Q, "work", lambda *a: None),
                   mock.patch.object(Q, "take_orders", lambda *a: None), mock.patch.object(Q, "after_step", lambda loom: None),
                   mock.patch.object(Q.U, "active", lambda loom: {"rules": {}}), mock.patch.object(system, "notify", lambda *a: None),
                   mock.patch.object(system, "timer_remove", lambda *a: None)]
        for p in patches:
            self.enterContext(p)
        Q.step(self.lm(), L)
        self.assertEqual(calls, ["work"])
        with mock.patch.object(Q.U, "return_lines", lambda loom: []), mock.patch("spool.switch.keep_up", lambda *a: []):
            self.said(Q.finish, self.lm(), "every Ticket in the Queue is done", [])
        self.assertEqual(calls, ["work", "end"])

    def lm_pause(self):
        L.start_pause(self.lm(), "")

    def test_does_not_hold_up(self):
        self.choose()
        done = self.base / "done"
        slow = [sys.executable, "-c", "import sys, time; time.sleep(3); open(sys.argv[1], 'w').close()", str(done)]
        self.assertEqual(Q.BACKUP_WAIT, 60)
        with mock.patch.object(Q, "BACKUP_WAIT", 0.5), mock.patch.object(Q, "backup_argv", lambda *a: slow):
            began = time.monotonic()
            out = self.said(L.start_pause, self.lm(), "")
            self.assertLess(time.monotonic() - began, 2.9)
        self.assertIn("goes on by itself", out)
        self.assertTrue(self.lm().paused())
        end = time.time() + 20
        while not done.exists() and time.time() < end:
            time.sleep(0.1)
        self.assertTrue(done.exists())

    def test_a_slow_place_does_not_hold_up_a_step(self):
        self.choose()
        done = self.base / "done"
        slow = [sys.executable, "-c", "import sys, time; time.sleep(3); open(sys.argv[1], 'w').close()", str(done)]
        real = backup.listed

        def unanswering(place):                     # as a network disk that stopped answering
            time.sleep(4)
            return real(place)

        for p in (mock.patch.object(Q, "work", lambda *a: None), mock.patch.object(Q, "take_orders", lambda *a: None),
                  mock.patch.object(Q, "after_step", lambda loom: None), mock.patch.object(Q.U, "active", lambda loom: {"rules": {}}),
                  mock.patch.object(backup, "listed", unanswering), mock.patch.object(Q, "BACKUP_WAIT", 0.5),
                  mock.patch.object(Q, "backup_argv", lambda *a: slow)):
            self.enterContext(p)
        began = time.monotonic()
        out = self.said(Q.step, self.lm(), L)
        self.assertLess(time.monotonic() - began, 2.9)
        self.assertIn("goes on by itself", out)
        end = time.time() + 20
        while not done.exists() and time.time() < end:
            time.sleep(0.1)
        self.assertTrue(done.exists())

    def test_one_project_never_says_what_another_projects_backup_said(self):
        self.choose()
        twin = self.base / "elsewhere" / "proj"
        shutil.copytree(self.repo, twin, symlinks=True)
        start, other = system.start, []

        def meanwhile(argv, **kw):                  # the other project backs up while this one's backup runs
            p = start(argv, **kw)
            if not other:
                other.append("")
                other[0] = self.said(Q.back_up, L.Loom(root=twin), "pause")
            return p

        says = lambda loom, occasion: [sys.executable, "-c", "import sys; print(sys.argv[1])", f"said by {loom.root.parent.name}"]  # noqa: E731
        with mock.patch.object(Q, "backup_argv", says), mock.patch.object(system, "start", meanwhile):
            out = self.said(Q.back_up, self.lm(), "pause")
        self.assertEqual((out.strip(), other[0].strip()), (f"said by {self.base.name}", "said by elsewhere"))

    def test_a_run_started_while_the_end_backs_up_keeps_its_claim_and_timer(self):
        other = self.base / "other"
        removed, during = [], []
        for p in (mock.patch.object(system, "notify", lambda *a: None), mock.patch.object(system, "timer_remove", lambda *a: removed.append(1)),
                  mock.patch.object(Q, "after_step", lambda loom: None), mock.patch.object(Q.U, "return_lines", lambda loom: []),
                  mock.patch("spool.switch.keep_up", lambda *a: [])):
            self.enterContext(p)

        def end_of_run():
            self.said(Q.finish, self.lm(), "every Ticket in the Queue is done", [])

        def stopped():
            lm = self.lm()
            with lm.lock():
                lm.event("queue-start", None, run={"tickets": [], "at": "2027-01-01T00:00:00", "until": 0, "mode": "now", "rules": {}})
            self.said(Q.stop, self.lm(), "you stopped it")

        for over in (end_of_run, stopped):
            for root in (other, self.repo):             # another project, and this one again
                Q.write_claim({"root": str(self.repo), "since": 1.0})
                newer = {"root": str(root), "since": 2.0}
                removed.clear()
                with mock.patch.object(Q, "back_up", lambda *a: (during.append(Q.claimed()), Q.write_claim(newer))):
                    over()
                self.assertEqual((Q.claimed(), removed), (newer, []), (over.__name__, root))
                self.assertEqual(during.pop().get("since"), 1.0)            # the queue stays taken while the backup is made
            Q.write_claim({"root": str(self.repo), "since": 1.0})
            with mock.patch.object(Q, "back_up", lambda *a: None):
                over()
            self.assertEqual((Q.claimed(), removed), ({}, [1]), over.__name__)

    def test_show_warns_about_the_last_backup(self):
        self.choose()
        Q.back_up(self.lm(), "pause")
        bad = dataclasses.replace(self.made()[0], private=False, in_commits=("old.key (commit 123456789)",), uncertain=("busy.log",))
        with mock.patch.object(backup_far, "listed", lambda place: [bad]):
            out = self.said(S.command, self.lm(), ["settings", "backup"])
        self.assertIn("Others can read", out)
        self.assertIn("inside commits: old.key", out)
        self.assertIn("older text of: busy.log", out)

    def test_restore(self):
        self.choose()
        Q.back_up(self.lm(), "pause")
        out = self.loom("copies", "restore", str(self.disk), cwd=self.base)
        self.assertIn("1.", out)
        self.assertIn("proj", out)
        out = self.loom("copies", "restore", str(self.disk), "1", str(self.base / "back"), cwd=self.base)
        self.assertEqual((self.base / "back" / "work.txt").read_text(encoding="utf-8"), "under way\n")
        self.assertIn("weave copies", out)
        self.loom("copies", "restore", str(self.disk), "1", cwd=self.base)      # no folder named: one beside, after the project
        self.assertEqual((self.base / "proj-restored" / "work.txt").read_text(encoding="utf-8"), "under way\n")
        with mock.patch.dict(self.env, {"TEST_TERMINAL": "1", "TEST_PERSON": "1"}):       # the user, in the restored folder
            live = self.loom("copies", "live", "--lost", cwd=self.base / "back", stdin="y\nyes\n")
        self.assertIn("this is the Live copy now", live)
        self.assertIn("no backup", self.loom("copies", "restore", str(self.disk), "7", cwd=self.base, ok=False))

    def test_secrets_only_by_the_user(self):
        self.choose()
        self.assertIn("only the user", self.loom("settings", "backup", "add", ".env", ok=False))
        self.assertEqual(self.made(), [])
        with mock.patch.object(backup, "_is_user", lambda: False):
            with self.assertRaises(N.Problem):
                self.said(S.command, self.lm(), ["settings", "backup", "add", str(self.repo / ".env")])
        self.assertEqual(self.made(), [])
        with mock.patch.object(backup, "_is_user", lambda: True):
            self.said(S.command, self.lm(), ["settings", "backup", "add", str(self.repo / ".env")])
        self.assertEqual(self.made()[0].chosen, (".env",))

    def test_removing_weave_leaves_them(self):
        app = self.home_dir / ".weave" / "app"
        app.mkdir(parents=True)
        (app / "install.json").write_text('{"version": "0.34.0", "links": {}}', encoding="utf-8")
        self.choose()
        Q.back_up(self.lm(), "pause")
        import install
        out = self.said(install.uninstall, False)
        self.assertIn(str(self.disk), out)
        self.assertIn("Backups of your projects stay", out)
        with mock.patch.object(system, "timer_there", lambda *a: False):
            out = self.said(install.uninstall, True)
        self.assertIn(str(self.disk), out)
        self.assertEqual(len(self.made()), 1)

    def test_not_in_a_test_copy(self):
        self.choose()
        with mock.patch.object(Q.copies, "test_copy", lambda loom: {"kind": "test"}):
            for occasion in ("end", "pause", "work"):
                Q.back_up(self.lm(), occasion)
            self.said(Q.backup_now, self.lm(), "pause")
        self.assertEqual(self.made(), [])


class FarPlaceTests(SpoolCase):
    """A place on another computer: a second home folder behind the stand-in `ssh` of test_spool.py."""

    def test_chosen_backed_up_listed_and_restored(self):
        (self.repo / "not committed.txt").write_text("work under way\n", encoding="utf-8")
        (self.far / "backups").mkdir()
        self.assertIn("mini:backups", self.loom("settings", "backup", "mini:backups"))
        self.loom("pause")
        shown = self.loom("settings", "backup")
        self.assertIn("1 backup", shown)
        self.assertIn("1. proj", self.loom("copies", "restore", "mini:backups", cwd=self.base))
        self.loom("copies", "restore", "mini:backups", "1", str(self.base / "back"), cwd=self.base)
        self.assertEqual((self.base / "back" / "not committed.txt").read_text(encoding="utf-8"), "work under way\n")

    def test_projects_of_one_name_never_touch_each_others_backups(self):
        (self.far / "backups").mkdir()
        twin = self.base / "elsewhere" / "proj"
        shutil.copytree(self.repo, twin, symlinks=True)
        here, unseen = self.far.as_posix(), (self.base / "not on this disk").as_posix()
        real = backup_far._Far.ask

        def ask(far, op, feed=None, **req):             # as on a real other computer: its paths lead nowhere here
            if op == "drop":
                req["backup"] = req["backup"].replace(unseen, here)
            got = real(far, op, feed, **req)
            return [[where.replace(here, unseen), m] for where, m in got] if op == "list" else got

        for root in (self.repo, twin):
            self.loom("settings", "backup", "mini:backups", cwd=root)
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))
        self.enterContext(mock.patch.object(backup_far._Far, "ask", ask))
        a, b = L.Loom(root=self.repo), L.Loom(root=twin)
        for loom, times in ((a, 1), (b, backup_when.KEEP + 1)):
            for i in range(times):
                (loom.root / "work.txt").write_text(f"{i}\n", encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    Q.backup_now(loom, "pause")
                self.assertEqual(out.getvalue(), "")
        self.assertEqual(len(backup_far.listed("mini:backups")), backup_when.KEEP + 1)
        for loom, said in ((a, "is 1 backup"), (b, f"are {backup_when.KEEP} backups")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                S.command(loom, ["settings", "backup"])
            self.assertIn(said, out.getvalue())


if __name__ == "__main__":
    unittest.main()
