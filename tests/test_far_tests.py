"""far_tests.py (v0.34): a full test run on another computer counts, and this one doesn't repeat it (docs/proposals/v0-34.md, section 4).

Two homes on one computer play the main computer and the other one, as in test_helper.py, with a real shared folder, real git and real
signatures; a Test copy is reached through the fake `ssh` of test_spool.py. Run: python3 -m unittest discover -s tests -p test_far_tests.py"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import system
import test_copies
import test_helper
import test_treadle
from test_loom import L, sh

import far_tests as FT  # noqa: E402  (test_loom put the scripts folder on sys.path)
import learn  # noqa: E402
import limits  # noqa: E402
import mail  # noqa: E402


class Far(test_helper.Pair):
    """A project whose full tests note the home folder they ran in, and a paired computer `box` that the user ranked first."""

    def setUp(self):
        super().setUp()
        self.ran = self.base / "ran"
        self.suite = f"python3 {quick.slash(self.base)}/suite.py"
        self.suite_does("")
        self.set_config('suite = ["true"]', f"suite = [{json.dumps(self.suite)}]")

    def suite_does(self, more: str) -> None:
        (self.base / "suite.py").write_text(f"import os\nopen({str(self.ran)!r}, 'a').write(os.path.expanduser('~') + chr(10))\n{more}\n")

    def where(self) -> list[str]:
        """Where the full tests ran, in order."""
        rows = self.ran.read_text().splitlines() if self.ran.exists() else []
        return ["box" if Path(x) == self.far else "here" for x in rows]

    def first(self, *names):
        """The user's ranking."""
        mail.save(self.home / ".weave/fastest.json", {"order": list(names)})

    @contextlib.contextmanager
    def stepping(self):
        """The other computer's timer goes on meanwhile."""
        stop = threading.Event()

        def go():
            while not stop.is_set():
                self.heddle("--step")
                time.sleep(0.05)
        th = threading.Thread(target=go)
        th.start()
        try:
            yield
        finally:
            stop.set()
            th.join()

    def verified(self, tid="auth/01", name="login_form"):
        self.loom("shuttle", tid, "--no-launch")
        self.implement(tid, {f"src/{name}.py": "ok = True\n"})
        self.loom("inspect", tid)
        self.loom("inspect", tid, "--review", "pass")

    def ready(self, *titles):
        """A Ticket that was built here and waits for its merge, and then the other computer, paired and ranked first."""
        self.plan(*(titles or ("Login form",)))
        self.verified()
        self.pair()
        self.first("box", "main")
        self.ran.unlink(missing_ok=True)

    @contextlib.contextmanager
    def at_home(self):
        """This process as the main computer, with its home."""
        with mock.patch.dict(os.environ, {**self.env, "WEAVE_ROLE": "orchestrator"}, clear=True):
            yield self.lm()

    @property
    def iw(self) -> Path:
        return self.base / "proj.weave/auth--integration"

    def tip(self, ref="weave/auth") -> str:
        return sh(f"git rev-parse {ref}", self.repo).strip()

    def runs(self) -> list:
        with self.at_home() as lm:
            return FT.runs(lm, lm.repos()[0], self.tip())

    def times(self) -> dict:
        p = self.home / ".weave/learn/times.json"
        return json.loads(p.read_text()) if p.exists() else {}


class SameCodeTests(Far):
    def test_same_code_only(self):
        self.ready()
        with self.stepping():
            self.loom("bind", "auth/01")
        self.assertEqual(self.where(), ["box"])
        with self.at_home() as lm:
            repo = lm.repos()[0]
            self.assertTrue(FT.counted(lm, repo, self.tip(), [self.suite]))
            self.assertIsNone(FT.counted(lm, repo, self.tip("main"), [self.suite]), "another commit")
            self.assertIsNone(FT.counted(lm, repo, self.tip(), [self.suite, "more"]), "other tests")
            self.assertTrue(FT.elsewhere(lm, repo, self.iw, [self.suite]))
            (self.iw / "extra.txt").write_text("x\n")
            self.assertIsNone(FT.elsewhere(lm, repo, self.iw, [self.suite]), "an extra file")
            (self.iw / "extra.txt").unlink()
            (self.iw / "src/login_form.py").write_text("changed = 1\n")
            self.assertIsNone(FT.elsewhere(lm, repo, self.iw, [self.suite]), "a changed file")
            sh("git checkout -q src/login_form.py", self.iw)
            run = FT.counted(lm, repo, self.tip(), [self.suite])
            self.assertFalse(FT.keep(lm, repo, self.tip("main"), run), "a run isn't noted for a commit with other files")
        self.assertEqual(self.where(), ["box"])

    def test_files_that_change_while_it_runs_there(self):
        self.ready()
        self.suite_does(f"open({str(self.iw / 'late.txt')!r}, 'w').write('x')")
        with self.stepping():
            out = self.loom("bind", "auth/01")
        self.assertEqual(self.where(), ["box", "here"])
        self.assertIn("changed", out)


if __name__ == "__main__":
    unittest.main()
