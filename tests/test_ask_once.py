"""One question instead of a second run with --yes or --go (names.py, `main` in loom.py). Made-up secrets only.
Run: python3 -m unittest discover -s tests -p "test_ask_once.py" """
from __future__ import annotations

import io
import json
import os
import re
import shutil
import stat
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
def JUNCTION(p) -> bool:
    """`os.path.isjunction`, which Python has from 3.12 on."""
    return system.WINDOWS and os.lstat(p).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT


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
                self.assertRegex(r.stdout.rstrip().splitlines()[-1], rf"(weave|loom\.py['\"]?) {words} " + ("--to " if "--to" in self.typed(words) else ""))      # which command it offers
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

    def test_a_folder_called_as_a_command_changes_no_question(self):
        for folder in ("test", "join/spool --test", "move"):
            r = self.person("copies", "move", "--to", f"mini:~/{folder}", answer="n\n")
            self.assertIn(f"Move the project there? {ASKED}", r.stdout)
            self.assertNotRegex(r.stdout, "Test copy[?]|Join the")
            self.assertFalse((self.far / folder).exists())
        r = self.person("copies", "move", "--to", "mini:~/join/spool --test", answer="y\n\n")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue((self.far / "join/spool --test/.orchestrator").is_dir(), r.stdout)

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


# A value that a person may give, each with the words of another command in it
VALUES = ("test", "join", "move", "mini:~/test/shop", "mini:~/join", "mini:~/move it", "spool", "uninstall", "copies test", "spool --rejoin", "it's --test --yes",
          "lend --suggest", "--go", "weave copies join", "a; weave copies test --go", "a && loom.py spool --test --go", "C:/Users/me/join/loom.py")
LEAD = "the user runs this in their own terminal, once everything above is settled:"


def offered(text: str, typed: list[str] | None = None) -> N.Offer:
    offer = N.Offer(io.StringIO(), typed)
    offer.write(text + "\n")
    return offer


def asked(line: str, typed: list[str] | None = None) -> str:
    return offered(f"{LEAD}\n  {line}", typed).question()


class LineTests(unittest.TestCase):
    """Which command a printed second run is: the command and its own options say so, and no value does."""
    ROWS = [r for r in N.TABLE if r.question]

    def both(self, row) -> list[list[str]]:
        """A row's second run in its new words and in its old ones, as loom's parser takes them."""
        new = [*row.words.split(), *SECOND_RUNS[row.words][0]]
        return [new, N.read(new).argv]

    def test_a_value_is_never_taken_for_a_command(self):
        with_to = {r.words: r for r in self.ROWS if r.words in ("copies move", "copies join", "copies test")}
        self.assertEqual(len(with_to), 3)
        for windows in (False, True):
            for v in VALUES:
                if v == "--go":                 # no value: loom's parser reads it as the option
                    continue
                for words, row in with_to.items():
                    old = row.old.split()
                    for program in (["weave"], ["python3", f"/home/{v}/loom.py"], ["loom"]):
                        for args in ([*words.split(), "--to", v], [*old, "--to", v], [*words.split(), "--also", v, "--to", "mini"],
                                     [*words.split(), "--to", f"mini:~/{v}", "--name", v], [*words.split(), f"--to={v}", "--volumes", "--set-aside"],
                                     [*old, "--in-place", "--also", v, "--also", "join", "--to", "test"]):
                            line = system.there(f"/srv/{v}", system.join([*program, *args, "--go"], windows), windows=windows)
                            self.assertEqual(asked(line), row.question, line)
                            self.assertEqual(asked(line, N.read(args).argv), row.question, line)
                            self.assertEqual(offered(f"{LEAD}\n  {line}").flag, "go", line)

    def test_every_row_in_old_and_new_words(self):
        every = " ".join(f"{r.words} {r.old}" for r in self.ROWS)
        self.assertEqual({r.question for r in self.ROWS} & {""}, set())
        for row in self.ROWS:
            flag = SECOND_RUNS[row.words][1]
            for args in self.both(row):
                for lead in N.LEADS.pattern.partition("(")[2].rpartition(")")[0].split("|"):
                    for line in (f"weave {system.join(args, False)} {flag}",
                                 f"cd {system.quote(f'/srv/{every}', False)} && python3 {system.quote(f'/opt/{every}/loom.py', False)} {system.join(args, False)} {flag}",
                                 f"cd \"C:/srv/{every}\"; python \"C:/opt/{every}/loom.py\" {system.join(args, True)} {flag}",
                                 f"$env:WEAVE_ROOT = 'C:/srv/{every}'; & \"C:/Program Files/{every}/python.exe\" \"C:/opt/{every}/loom.py\" {system.join(args, True)} {flag}",
                                 f"weave {system.join(args, False)} … {flag}, with the same words"):
                        for text in (f"Nothing has changed. {lead}: {line}", f"{every}\n{lead}:\n  {line}"):
                            got = offered(text, N.read(args).argv)
                            self.assertEqual((got.question(), got.flag), (row.question, flag.strip("-")), text)

    def test_the_word_that_does_it_is_the_option_not_a_value(self):
        self.assertEqual(offered(f"{LEAD}\n  weave copies test --to mini --name 'my --yes' --go").flag, "go")
        self.assertEqual(offered(f"{LEAD}\n  weave autorun rule 'note=say --go' --yes").flag, "yes")
        self.assertEqual(offered(f"{LEAD}\n  weave copies move --to 'mini:~/a --go'").flag, "")
        self.assertEqual(offered(f"before this Move can run:\n  - a thing\n{LEAD}\n  weave copies move --to mini --go").flag, "")

    def test_nothing_is_asked_when_the_command_is_not_certain(self):
        for line in ("copies move --to mini --go",                       # no program in front
                     "echo weave copies move --to mini --go",
                     "weave copies --to move --go",
                     "weave copies nothing --go",
                     "weave copies lend auth --go",
                     "weave copies move --to mini",                      # nothing that does it
                     "weave copies move --to mini --help --go",
                     "python3 /srv/loom.py spool --test --rejoin --to mini --go",          # two commands at once
                     "python3 /srv/loom.py spool --copies --go",
                     "python3 /srv/loom.py lend auth --to second --yes",
                     "python3 /srv/weave.py spool --to mini --go",
                     "weave copies move --to mini --go; rm -rf /srv",
                     "weave copies move --to mini --go && weave copies"):
            self.assertEqual(asked(line), "", line)

    def test_nothing_is_asked_when_the_line_names_another_command_than_the_one_that_runs(self):
        line = "weave copies join --to mini --go"
        self.assertEqual(asked(line, ["spool", "--rejoin", "--to", "mini"]), "Join the two copies?")
        self.assertEqual(asked(line, ["spool", "--to", "mini"]), "")
        self.assertEqual(asked("weave settings spending off --yes", ["guard", "--on"]), "")      # the same question, another command
        out = io.StringIO()
        offer = N.Offer(out, ["spool", "--to", "join"])
        offer.write(f"plan\n{LEAD}\n  {line}\n")
        self.assertEqual(offer.finish(), "")
        self.assertEqual(out.getvalue(), f"plan\n{LEAD}\n  {line}\n")


class MarkTests(unittest.TestCase):
    def test_every_second_run_of_v033_has_a_question(self):
        self.assertEqual({r.words for r in N.TABLE if r.question}, {*SECOND_RUNS})
        self.assertEqual(sorted(w for c in Asked.__subclasses__() for w in c.COVERS), sorted(SECOND_RUNS))


if __name__ == "__main__":
    unittest.main()
