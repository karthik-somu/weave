"""fastest.py (v0.34): which computer runs a kind of work, and why. Made-up computers in a throwaway home."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import quick  # noqa: F401  (an empty home for the process, and the scripts on the path)
import creel
import fastest
import hidden
import learn
import limits
import loom as loom_py
import mail
import outpost
import spool
import spool_far
import system


class Case(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(Path.home() / ".weave", ignore_errors=True)
        limits.set_sessions(4)
        self.tmp = Path(tempfile.mkdtemp(dir=quick.scratch()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(hidden.forget)
        hidden.forget()
        (self.tmp / ".orchestrator").mkdir()
        self.running = 0
        self.loom = SimpleNamespace(cfg={"machine": {}}, orch=self.tmp / ".orchestrator", root=self.tmp,
                                    sessions_here=lambda: self.running,
                                    hc_lines=lambda: None)
        self.loom.top = self.loom                 # one repo, no Hub
        for p in (mock.patch.object(system, "WINDOWS", False), mock.patch.object(system, "NAME", "mac")):
            p.start()
            self.addCleanup(p.stop)

    # -- made-up computers
    def paired(self, name, os_="", busy="", off=False, heard=True):
        """A Helper paired through a folder, with what it last said."""
        code = mail.new_code()
        place = self.tmp / f"mail-{name}"
        place.mkdir(exist_ok=True)
        mail.save(outpost.paired_file(), {**outpost.paired(), name: {"code": code, "way": "folder", "place": str(place), "at": time.time()}})
        self.loom.cfg["machine"][name] = {"helper": True, **({"os": os_} if os_ else {})}
        if heard:
            keys = mail.Keys(code)
            data = keys.seal(mail.RESULTS, mail.STATE, {"at": time.time(), "busy": busy, "off": off, "sessions": 2, "jobs": {}})
            mail.Folder(str(place), keys.pair).write(mail.RESULTS, mail.STATE, data)

    def copy(self, name, secrets=(), system_="Linux", to=None, tests=()):
        """A Test copy in the project's list."""
        f = self.loom.orch / "copies.json"
        rows = spool_far.load(str(f)).get("copies", [])
        rows.append({"name": name, "to": to or f"me@{name}", "folder": "/x", "secrets": list(secrets), "system": system_, "tests": list(tests)})
        f.write_text(json.dumps({"copies": rows}), encoding="utf-8")

    def ran(self, computer, seconds, times=10, kind="full"):
        for _ in range(times):
            learn.took(kind, seconds, True, computer)

    def rank(self, *names, person=True):
        out = io.StringIO()
        with mock.patch.object(creel, "is_person", return_value=person), contextlib.redirect_stdout(out):
            fastest.command(self.loom, ["computers", "rank", *names])
        return out.getvalue()

    def choose(self, kind="full", **kw):
        return fastest.choose(self.loom, kind, **kw)

    def order(self):
        return fastest.ranking()


class Ranking(Case):
    def test_ranking_is_used_first(self):
        self.paired("alpha")
        self.paired("beta")
        self.rank("beta", "alpha", "here")
        a = self.choose()
        self.assertEqual("beta", a.computer)
        self.assertIn("your ranking", a.why)
        self.ran("alpha", 10, 30)             # measured faster, and still the user's order holds
        self.ran("beta", 500, 30)
        self.assertEqual("beta", self.choose().computer)
        self.assertEqual(["beta", "alpha", "main"], self.order())
        with self.assertRaises(Exception):
            self.rank("alpha", "beta", person=False)
        with self.assertRaises(Exception):
            self.rank("alpha", "nobody")
        with self.assertRaises(Exception):
            self.rank("alpha", "alpha")
        self.assertEqual(["beta", "alpha", "main"], self.order())
        shown = self.rank()                   # without names it only shows, to anyone
        self.assertLess(shown.index("beta"), shown.index("alpha"))

    def test_another_measured_order(self):
        self.paired("alpha")
        self.paired("beta")
        self.rank("alpha", "beta")
        self.ran("alpha", 500)
        self.ran("beta", 100, 9)
        self.assertEqual([], self.choose().notes)
        self.ran("beta", 100, 1)
        a = self.choose()
        self.assertEqual(1, len(a.notes))
        self.assertIn("beta, alpha", a.notes[0])
        self.assertIn("weave computers rank beta alpha", a.notes[0])
        self.assertEqual([], self.choose().notes)         # once
        self.assertEqual(["alpha", "beta"], self.order())
        self.assertEqual("alpha", a.computer)
        self.ran("beta", 900, 200)            # the order agrees again, then changes back
        self.assertEqual([], self.choose().notes)
        self.ran("beta", 100, 200)
        self.assertEqual(1, len(self.choose().notes))

    def test_a_note_that_cannot_be_kept(self):
        self.paired("alpha")
        self.paired("beta")
        self.rank("alpha", "beta")
        self.ran("alpha", 500)
        self.ran("beta", 100)
        real = mail.save

        def save(path, d):
            if path.name == "fastest.json":
                raise PermissionError(13, "no", str(path))
            real(path, d)

        with mock.patch.object(mail, "save", save):
            a = self.choose()
        self.assertEqual(("alpha", 1), (a.computer, len(a.notes)))

    def test_ranking_while_it_chooses(self):
        self.paired("alpha")
        self.paired("beta")
        self.rank("alpha", "beta")
        self.ran("alpha", 500)
        self.ran("beta", 100)
        real, user = mail.save, []

        def save(path, d):
            if path.name == "fastest.json" and not user:        # the user ranks just before weave writes its note
                user.append(threading.Thread(target=fastest.command, args=(self.loom, ["computers", "rank", "beta", "alpha"])))
                user[0].start()
                user[0].join(0.5)
            real(path, d)

        with mock.patch.object(creel, "is_person", return_value=True), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(mail, "save", save):
            self.choose()
            user[0].join(10)
        self.assertEqual(["beta", "alpha"], self.order())
        self.assertEqual([], self.choose().notes)


class Needs(Case):
    def test_needs_come_first(self):
        self.paired("winpc", os_="windows")
        self.paired("alpha")
        self.copy("spare", system_="Windows")
        self.copy("vault", secrets=["0/.env"])
        self.loom.cfg["machine"]["main"] = {"labels": ["computer-use"]}
        self.rank("alpha", "vault", "winpc", "spare", "here")
        self.ran("alpha", 10)
        self.ran("winpc", 9000)
        with mock.patch.object(spool, "connect", return_value=mock.MagicMock()):
            self.assertEqual("winpc", self.choose(needs=["windows"]).computer)
            a = self.choose(needs=["computer-use"])
            self.assertEqual("main", a.computer)
            self.assertIn("screen", a.why)
            with mock.patch.object(system, "NAME", "linux"):
                a = self.choose(needs=["computer-use"])
                self.assertIsNone(a.computer)
                self.assertIn("screen", a.why)
            hidden.save({"root": str(self.tmp), "repos": {}, "on": True, "commands": ["make e2e"], "files": []})
            a = self.choose(cmds=["make e2e"])
            self.assertEqual("vault", a.computer)
            self.assertIn("secrets", a.why)
            self.assertEqual("alpha", self.choose(cmds=["make other"]).computer)
            hidden.save({**hidden.of(self.tmp), "on": False})       # `loom selvage --off` keeps the approved commands
            a = self.choose(cmds=["make e2e"])
            self.assertEqual("vault", a.computer)
            self.assertIn("secrets", a.why)
            self.assertEqual("alpha", self.choose(cmds=["make other"]).computer)


class BusyOrOff(Case):
    def test_busy_or_off(self):
        self.paired("alpha", off=True)
        self.paired("beta")
        self.rank("alpha", "beta", "here")
        a = self.choose()
        self.assertEqual("beta", a.computer)
        self.assertIn("alpha", a.why)
        self.assertIn("off", a.why)
        self.assertFalse(a.wait)
        self.paired("alpha", busy="runs `make test`")     # on again, and busy
        self.ran("alpha", 100)
        self.ran("beta", 240)                             # waiting ends at 200: not a fifth sooner than 240
        a = self.choose()
        self.assertEqual(("beta", False), (a.computer, a.wait))
        self.assertIn("alpha is busy", a.why)
        self.ran("beta", 20, kind="setup")                # with the copy it is 260 there
        a = self.choose()
        self.assertEqual(("alpha", True), (a.computer, a.wait))
        self.assertIn("sooner", a.why)

    def test_busy_next_one_or_wait(self):
        self.paired("alpha", busy="runs `make test`")
        self.paired("beta")
        self.rank("alpha", "beta")
        self.ran("alpha", 100)
        self.ran("beta", 251)                 # waiting ends at 200, the next one at 251: a fifth sooner
        a = self.choose()
        self.assertEqual(("alpha", True), (a.computer, a.wait))
        self.assertIn("sooner", a.why)
        self.ran("beta", 249, 200)
        a = self.choose()
        self.assertEqual(("beta", False), (a.computer, a.wait))
        self.assertIn("alpha is busy", a.why)

    def test_copy_time_counts(self):
        self.paired("alpha", busy="runs `make test`")
        self.paired("beta")
        self.rank("alpha", "beta")
        self.ran("alpha", 100)
        self.ran("beta", 240)
        self.assertFalse(self.choose().wait)
        self.ran("beta", 20, kind="setup")    # 260 there with the copy, 200 by waiting
        self.assertTrue(self.choose().wait)
        self.ran("alpha", 20, kind="setup")   # and the copy to alpha counts too: 220
        self.assertFalse(self.choose().wait)

    def test_this_computer_busy(self):
        self.paired("alpha")
        self.rank("here", "alpha")
        self.running = 4
        a = self.choose()
        self.assertEqual("alpha", a.computer)
        self.assertIn("this computer is busy", a.why)

    def test_full_test_run_here(self):
        self.paired("alpha")
        self.rank("here", "alpha")
        with limits.suite_turn():
            limits._local.depth = 0               # as another program sees it
            try:
                self.assertEqual("alpha", self.choose().computer)
                self.assertEqual("main", self.choose("check").computer)
            finally:
                limits._local.depth = 1


class Nothing(Case):
    def test_nothing_known(self):
        self.paired("alpha")
        a = self.choose()
        self.assertEqual(("main", False), (a.computer, a.wait))
        self.assertIn("nothing is known yet", a.why)

    def test_numbers_without_ranking(self):
        self.paired("alpha")
        self.ran("alpha", 10)
        self.ran("main", 100)
        a = self.choose()
        self.assertEqual("alpha", a.computer)
        self.assertIn("measured", a.why)


class Words(Case):
    def test_words_reach_it(self):
        self.paired("alpha")
        cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)
        out = io.StringIO()
        with mock.patch.object(creel, "is_person", return_value=True), contextlib.redirect_stdout(out):
            code = loom_py.main(["computers", "rank", "alpha", "here"])
        self.assertEqual(0, code, out.getvalue())
        self.assertEqual(["alpha", "main"], self.order())


class Known(Case):
    def test_only_known_computers(self):
        self.paired("alpha")
        self.copy("spare")
        self.copy("near", to="here")
        self.loom.cfg["machine"]["unpaired"] = {"hc": "unpaired"}
        self.ran("unpaired", 1)
        self.ran("ghost", 1)
        self.ran("near", 1)
        reads, real = [], mail.Folder.read
        with mock.patch.object(spool, "connect", return_value=mock.MagicMock()) as connect, \
                mock.patch.object(mail.Folder, "read", lambda s, *a: reads.append(s.place.name) or real(s, *a)):
            a = self.choose()
        self.assertIn(a.computer, {"main", "alpha", "spare"})
        self.assertLessEqual(len(reads), 1)
        self.assertLessEqual(connect.call_count, 1)
        with mock.patch.object(spool, "connect", return_value=mock.MagicMock()) as connect, \
                mock.patch.object(mail.Folder, "read", lambda s, *a: reads.append(s.place.name) or real(s, *a)):
            reads.clear()
            self.rank("alpha", "spare", "here")
            shutil.rmtree(Path.home() / ".weave" / "outposts", ignore_errors=True)
            self.assertEqual("alpha", self.choose().computer)
        self.assertEqual(["mail-alpha"], reads)
        self.assertEqual(0, connect.call_count)         # the next one is asked only when it may get the work
        with self.assertRaises(Exception):
            self.rank("unpaired")

    def test_a_slow_one_is_asked_once(self):
        self.paired("alpha")
        self.rank("alpha", "here")
        real, now, reads = mail.Folder.read, [time.time()], []

        def slow(seconds, fails):
            def read(folder, *a):
                reads.append(folder.place.name)
                now[0] += seconds
                if fails:
                    raise mail.MailError("it took too long")
                return real(folder, *a)
            return read

        with mock.patch.object(time, "time", lambda: now[0]):
            for seconds, fails, gone, expected in ((outpost.FRESH + 1, False, 60, "alpha"), (20, True, 60, "alpha"), (20, True, 3600, "main")):
                with self.subTest(seconds=seconds, fails=fails, gone=gone), mock.patch.object(mail.Folder, "read", slow(seconds, fails)):
                    now[0] += gone
                    reads.clear()
                    self.assertEqual(expected, self.choose().computer)
                    self.assertEqual(["mail-alpha"], reads)


if __name__ == "__main__":
    unittest.main()
