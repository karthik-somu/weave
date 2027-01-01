"""One question instead of a second run with --yes or --go (names.py, `main` in loom.py). Made-up secrets only.
Run: python3 -m unittest discover -s tests -p "test_ask_once.py" """
from __future__ import annotations

import json
import os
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
    "settings spending on": ([], "--yes", "Nothing has changed. On the user's yes: weave settings spending on --yes"),
    "settings spending off": ([], "--yes", "Nothing has changed. On the user's yes: weave settings spending off --yes"),
    "settings spending allow": (["codex"], "--yes", "Nothing has changed. Only when the user asked for this in the conversation: weave settings spending allow codex --yes"),
    "settings secrets on": ([], "--yes", "To add one: --also NAME. To do it: weave settings secrets on --yes"),
    "settings secrets off": ([], "--yes", "Nothing has changed. To do it: weave settings secrets off --yes"),
    "settings secrets tests": (["--also", "make check"], "--yes", "To do it: weave settings secrets tests … --yes, with the same words"),
    "settings secrets try": ([], "--yes", "Nothing has changed. To do it: weave settings secrets try --yes"),
    "autorun now": (["auth"], "--yes", "Nothing has started. On the user's yes: weave autorun now auth --yes"),
    "autorun week": ([], "--yes", "Nothing has started. On the user's yes: weave autorun week --yes"),
    "autorun add": (["shop"], "--yes", "Nothing has changed. On the user's yes: weave autorun add shop --yes"),
    "autorun rule": (["builds=2"], "--yes", "Nothing has changed. On the user's yes: weave autorun rule builds=2 --yes"),
    "copies lend --suggest": ([], "--yes", "Nothing has changed. To lend them all: weave copies lend --suggest --yes"),
    "copies test": (["--to", "mini:~/tests/second", "--name", "second"], "--go", "--name second --go"),
    "copies move": (["--to", "mini"], "--go", "copies move --to mini --go"),
    "copies join": (["--to", "mini"], "--go", "copies join --to mini --go"),
    "update --remove": ([], "--go", "update --remove --go"),
}
ASKED = "[y/N]"
JUNCTION = getattr(os.path, "isjunction", lambda p: False)
CHANGES = ((r"\d{4}-\d\d-\d\d(?:[T ]\d\d[:.]\d\d(?:[:.]\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?", "TIME"), (r"\b\d{10}(?:\.\d+)?\b", "TIME"), (r"\b\d\d:\d\d\b", "TIME"), (r"[0-9a-f]{12,64}", "ID"),
           (r'("(?:pid|took|seconds|free|used)": )[\d.]+', r"\1N"),
           (r"(?<=\\)tmp\w{8}\.xml", "tmpID.xml"),               # the file that Windows' scheduler gets a timer from
           (r"\[\d+\.\d+, (true|false)\]", r"[N, \1]"))          # learn.py's measured times: how long, and whether it went through


def plain(text: str) -> str:
    """Without what differs between any two runs: times and random names."""
    for a, b in CHANGES:
        text = re.sub(a, b, text)
    return text


class Asked:
    """`top` holds all that a command here may change: the project, the home folder, the other computer."""
    COVERS: tuple[str, ...] = ()
    ODD: tuple[str, ...] = ()            # more answers that aren't a clear yes
    script = RUN_LOOM

    @property
    def top(self) -> Path:
        return self.base

    @property
    def place(self) -> Path:
        return self.repo

    def ready(self, words: str) -> None:
        """What this one command needs before it has something to do."""

    def typed(self, words: str) -> list[str]:
        return [*words.split(), *SECOND_RUNS[words][0]]

    def loom_(self, *args, answer=None, **env) -> subprocess.CompletedProcess:
        e = {k: v for k, v in self.env.items() if k not in (*hubs.SESSION_VARS, "CLAUDE_PID", "WEAVE_SESSION")}
        return subprocess.run([sys.executable, str(self.script), *args], cwd=self.place, env={**e, **env}, input=answer or "", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", timeout=180)

    def person(self, *args, answer="", **env) -> subprocess.CompletedProcess:
        return self.loom_(*args, answer=answer, TEST_TERMINAL="1", TEST_PERSON="1", **env)

    def state(self) -> dict:
        """Every file as it is now, but for git's own ones, compiled Python and the stand-in programs. Branches are listed apart."""
        out: dict[str, list[str]] = {}               # two files may differ only in their random names
        for p in sorted(self.top.rglob("*")):
            rel = p.relative_to(self.top).as_posix()
            if p.is_file() and not re.search(r"(^|/)(\.git|__pycache__|pycache)(/|$)|(^|/)(ssh-log|usage|calls)$|^bin/", rel):
                text = p.read_bytes().decode("utf-8", "replace")
                out.setdefault(plain(rel), []).append(plain(text.replace("--user show-environment\n", "")))       # only looks whether systemd is there
            elif p.name == ".git" and p.is_dir():
                out[plain(rel)] = [plain(sh("git for-each-ref --format='%(refname)'; git status --porcelain", p.parent))]
        return {k: sorted(v) for k, v in out.items()}

    def keep(self) -> Path:
        d = Path(self.enterContext(quick.tempfile.TemporaryDirectory())) / "kept"
        shutil.copytree(self.top, d, symlinks=True)
        self.joined = {p.relative_to(self.top): os.readlink(p) for p in self.top.rglob("*") if JUNCTION(p)}
        return d

    def back(self, kept: Path) -> None:
        for p in self.top.iterdir():
            p.unlink() if p.is_symlink() or p.is_file() else system.rmtree(p)
        shutil.copytree(kept, self.top, symlinks=True, dirs_exist_ok=True)
        for rel, to in self.joined.items():         # a copy makes folders of Windows' junctions
            system.rmtree(self.top / rel)
            quick.folder_link(self.top / rel, Path(to.removeprefix("\\\\?\\")))

    def each(self):
        """Every command of this class, each in a place where it has something to do."""
        first = self.keep() if len(self.COVERS) > 1 else None
        for words in self.COVERS:
            if words != self.COVERS[0]:
                self.back(first)
            self.ready(words)
            yield words

    def test_a_yes_does_the_second_run(self):
        for words in self.each():
            was, kept = self.state(), self.keep()
            r = self.person(*self.typed(words), SECOND_RUNS[words][1], answer="\n" * 9)
            done = self.state()
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertNotEqual(done, was, r.stdout)
            second = r.stdout
            self.back(kept)
            r = self.person(*self.typed(words), answer="y\n" + "\n" * 9)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn(ASKED, r.stdout)
            self.assertEqual(self.state(), done, r.stdout)
            self.assertTrue(plain(r.stdout).endswith(plain(second)), f"{r.stdout}\n--- and with {SECOND_RUNS[words][1]}:\n{second}")

    def test_no_or_nothing_changes_nothing(self):
        for words in self.each():
            self.loom_(*self.typed(words))                  # showing it may write down what was looked up, as in v0.33
            was = self.state()
            for answer in ("n\n", "\n", "", *self.ODD):
                r = self.person(*self.typed(words), answer=answer)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertEqual(r.stdout.count(ASKED), 1, r.stdout)
                self.assertTrue(r.stdout.endswith("Nothing was changed.\n"), r.stdout)
                self.assertNotRegex(r.stdout, r"Nothing has|--(yes|go)\b")      # the second run isn't offered beside the question
                self.assertEqual(self.state(), was, answer)

    def test_no_person_no_question(self):
        agent = {"TEST_TERMINAL": "1", "TEST_PERSON": "1", "CLAUDE_CODE_SESSION_ID": "s1"}
        for words in self.each():
            self.loom_(*self.typed(words))
            was = self.state()
            for env in ({}, agent):                         # a pipe; an agent that has a terminal
                r = self.loom_(*self.typed(words), answer="y\n", **env)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertNotIn(ASKED, r.stdout)
                self.assertTrue(r.stdout.rstrip().endswith(SECOND_RUNS[words][2]), r.stdout)
                self.assertNotIn("each app is tried", r.stdout)
                self.assertEqual(self.state(), was)

    def test_an_agent_cannot_answer_for_the_user(self):
        for words in self.each():
            row = next(r for r in N.TABLE if r.words == words)
            only_user = row.user or any(r.user for r in N.TABLE if r.words == f"{words} {SECOND_RUNS[words][1]}")
            if not only_user:
                continue
            self.loom_(*self.typed(words))
            was = self.state()
            for more in ([], [SECOND_RUNS[words][1]]):
                r = self.person(*self.typed(words), *more, answer="y\n" * 9, CLAUDE_CODE_SESSION_ID="s1")
                self.assertNotIn(ASKED, r.stdout)
                self.assertEqual(self.state(), was, r.stdout)
            self.assertEqual(r.returncode, 2, r.stdout)
            self.assertRegex(r.stdout, "(?i)only the user|for you to run in your own terminal")


class ComputerTests(Asked, LoomTestCase):
    COVERS = tuple(x for x in SECOND_RUNS if x.startswith("settings "))
    ODD = ("yeah sure\n", "yy\n")

    def setUp(self):
        super().setUp()
        (self.base / "ctl").mkdir()
        fake_scheduler(quick.bin_of(self.env), self.base / "ctl")
        quick.fake_bin(quick.bin_of(self.env), "codex", 'echo "9.9.9"')         # a trial of it is over at once, and unclear
        (self.repo / ".env").write_text("TOKEN=made-up\n")
        (self.repo / ".gitignore").write_text(".env\n")

    def ready(self, words):
        if words == "settings spending off":
            self.loom_("guard", "--on", "--yes")
        if words in ("settings secrets off", "settings secrets tests"):
            self.person("selvage", "--on", "--yes")


class RunTests(Asked, QueueCase):
    COVERS = ("autorun now", "autorun week", "autorun add", "autorun rule")

    def setUp(self):
        super().setUp()
        self.plan("Login form")
        self.usage()

    def ready(self, words):
        if words == "autorun add":
            self.start()
            self.plan("Cart page", feature="shop")


class CopyTests(Asked, LendCase):
    COVERS = ("copies test", "copies lend --suggest")

    def setUp(self):
        super().setUp()
        self.make()


class MoveTests(Asked, SpoolCase):
    COVERS = ("copies move",)

    def test_in_a_real_terminal(self):
        out = self.tty("copies", "move", "--to", "mini", answers="n\n")
        self.assertIn(f"Move the project there? {ASKED}", out)
        self.assertIn("Nothing was changed.", out)
        self.assertFalse(self.there.exists())
        self.tty("copies", "move", "--to", "mini", answers="y\n\n")
        self.assertTrue(self.there.exists())

    def test_nothing_is_asked_while_something_stands_in_the_way(self):
        (self.repo / ".git" / "MERGE_HEAD").write_text(sh("git rev-parse HEAD", self.repo))
        r = self.person("copies", "move", "--to", "mini", answer="y\n\n")
        self.assertIn("before this Move can run:", r.stdout)
        self.assertNotIn(ASKED, r.stdout)
        self.assertIn("--go", r.stdout)
        self.assertFalse(self.there.exists())


class JoinTests(Asked, RejoinCase):
    COVERS = ("copies join",)

    def setUp(self):
        super().setUp()
        self.do(self.repo, "auth/01", {"src/login_form.py": "here\n"})
        self.do(self.there, "auth/03", {"src/log_out.py": "there\n"})
        self.pause()


class RemoveTests(Asked, InstallCase):
    COVERS = ("update --remove",)
    top = place = None

    def setUp(self):
        super().setUp()
        self.install()
        self.script = self.app / "tests" / "run_loom.py"           # it takes the loom that lies beside it
        self.script.parent.mkdir()
        shutil.copy(RUN_LOOM, self.script)
        self.place = self.top


class MarkTests(unittest.TestCase):
    def test_every_second_run_of_v033_has_a_question(self):
        self.assertEqual({r.words for r in N.TABLE if r.question}, {*SECOND_RUNS})
        self.assertEqual(sorted(w for c in Asked.__subclasses__() for w in c.COVERS), sorted(SECOND_RUNS))


if __name__ == "__main__":
    unittest.main()
