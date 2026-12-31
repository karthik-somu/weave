"""One question instead of a second run with --yes or --go (names.py, `main` in loom.py). Made-up secrets only.
Run: python3 -m unittest discover -s tests -p "test_ask_once.py" """
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import quick
from quick import RUN_LOOM, system
from test_install import InstallCase
from test_lend import LendCase
from test_loom import LoomTestCase, sh
from test_rejoin import RejoinCase
from test_spool import SpoolCase
from test_treadle import QueueCase, fake_scheduler
import hubs

import names as N  # noqa: E402  (test_loom put the scripts folder on sys.path)

# Every command of v0.33 that showed its change first, by its new name: what followed it there, the word that did it, and v0.33's last line
SECOND_RUNS = {
    "settings spending on": ([], "--yes", "Nothing has changed. On the user's yes: loom guard --on --yes"),
    "settings spending off": ([], "--yes", "Nothing has changed. On the user's yes: loom guard --off --yes"),
    "settings spending allow": (["codex"], "--yes", "Nothing has changed. Only when the user asked for this in the conversation: loom guard --paid codex --yes"),
    "settings secrets on": ([], "--yes", "To add one: --also NAME. To do it: loom selvage --on --yes"),
    "settings secrets off": ([], "--yes", "Nothing has changed. To do it: loom selvage --off --yes"),
    "settings secrets tests": (["--also", "make check"], "--yes", "To do it: loom selvage --approve … --yes, with the same words"),
    "settings secrets try": ([], "--yes", "Nothing has changed. To do it: loom selvage --try --yes"),
    "autorun now": (["auth"], "--yes", "Nothing has started. On the user's yes: loom treadle --start now auth --yes"),
    "autorun week": ([], "--yes", "Nothing has started. On the user's yes: loom treadle --start week --yes"),
    "autorun add": (["shop"], "--yes", "Nothing has changed. On the user's yes: loom treadle --add shop --yes"),
    "autorun rule": (["builds=2"], "--yes", "Nothing has changed. On the user's yes: loom treadle --rule builds=2 --yes"),
    "copies lend --suggest": ([], "--yes", "Nothing has changed. To lend them all: loom lend --suggest --yes"),
    "copies test": (["--to", "mini:~/tests/second", "--name", "second"], "--go", "--test --name second --go"),
    "copies move": (["--to", "mini"], "--go", "--to mini --go"),
    "copies join": (["--to", "mini"], "--go", "--to mini --rejoin --go"),
    "update --remove": ([], "--go", "uninstall --go"),
}
ASKED = "[y/N]"
CHANGES = ((r"\d{4}-\d\d-\d\d(?:[T ]\d\d[:.]\d\d(?:[:.]\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?", "TIME"), (r"\b\d{10}(?:\.\d+)?\b", "TIME"), (r"[0-9a-f]{12,64}", "ID"),
           (r'("(?:pid|took|seconds|free|used)": )[\d.]+', r"\1N"))


def plain(text: str) -> str:
    """Without what differs between any two runs: times and random names."""
    for a, b in CHANGES:
        text = re.sub(a, b, text)
    return text


class Asked:
    """`top` holds all that a command here may change: the project, the home folder, the other computer."""
    COVERS: tuple[str, ...] = ()
    script = RUN_LOOM

    @property
    def top(self) -> Path:
        return self.base

    @property
    def place(self) -> Path:
        return self.repo

    def ready(self, words: str) -> None:
        """What this one command needs before it has something to do."""

    def run_(self, *args, answer=None, **env) -> subprocess.CompletedProcess:
        e = {k: v for k, v in self.env.items() if k not in (*hubs.SESSION_VARS, "CLAUDE_PID", "WEAVE_SESSION")}
        return subprocess.run([sys.executable, str(self.script), *args], cwd=self.place, env={**e, **env}, input=answer or "", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", timeout=180)

    def person(self, *args, answer="", **env) -> subprocess.CompletedProcess:
        return self.run_(*args, answer=answer, TEST_TERMINAL="1", TEST_PERSON="1", **env)

    def state(self) -> dict:
        """Every file as it is now, but for git's own ones and compiled Python. Branches are listed apart."""
        out = {}
        for p in sorted(self.top.rglob("*")):
            rel = p.relative_to(self.top).as_posix()
            if p.is_file() and not re.search(r"(^|/)(\.git|__pycache__|pycache)(/|$)|(^|/)(ssh-log|usage|calls)$", rel):
                out[plain(rel)] = plain(p.read_bytes().decode("utf-8", "replace"))
            elif p.name == ".git" and p.is_dir():
                out[plain(rel)] = plain(sh("git for-each-ref --format='%(refname)'; git status --porcelain", p.parent))
        return out

    def keep(self) -> Path:
        d = Path(self.enterContext(quick.tempfile.TemporaryDirectory())) / "kept"
        shutil.copytree(self.top, d, symlinks=True)
        return d

    def back(self, kept: Path) -> None:
        for p in self.top.iterdir():
            p.unlink() if p.is_symlink() or p.is_file() else system.rmtree(p)
        shutil.copytree(kept, self.top, symlinks=True, dirs_exist_ok=True)

    def test_a_yes_does_the_second_run(self):
        first = self.keep()
        for words in self.COVERS:
            more, flag, _ = SECOND_RUNS[words]
            with self.subTest(words):
                self.back(first)
                self.ready(words)
                was, kept = self.state(), self.keep()
                r = self.person(*words.split(), *more, flag, answer="\n" * 9)
                done = self.state()
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertNotEqual(done, was, r.stdout)
                self.back(kept)
                r = self.person(*words.split(), *more, answer="y\n" + "\n" * 9)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertIn(ASKED, r.stdout)
                self.assertEqual(self.state(), done, r.stdout)


class ComputerTests(Asked, LoomTestCase):
    COVERS = ("settings spending on", "settings spending off", "settings spending allow")

    def setUp(self):
        super().setUp()
        (self.base / "ctl").mkdir()
        fake_scheduler(quick.bin_of(self.env), self.base / "ctl")

    def ready(self, words):
        if words == "settings spending off":
            self.run_("guard", "--on", "--yes")


if __name__ == "__main__":
    unittest.main()
