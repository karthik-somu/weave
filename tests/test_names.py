"""The plain name of every command (names.py). Run: python3 -m unittest discover -s tests -p "test_names.py" """
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import RUN_LOOM
from test_loom import LOOM, L, LoomTestCase

import names as N  # noqa: E402  (test_loom put the scripts folder on sys.path)

V033 = json.loads((Path(__file__).resolve().parent / "v033-commands.json").read_text(encoding="utf-8"))["commands"]
SPEC = {c["command"]: c for c in V033}
NEW_OPTIONS = {"treadle --start now --on": ["build=mini"]}       # v0.33 had the command without this option: what to type after it
OLD_ROWS = [r for r in N.TABLE if r.old and r.old not in NEW_OPTIONS]


class TableTests(unittest.TestCase):
    def test_every_v033_command_has_a_new_name(self):
        olds = [r.old.split() for r in OLD_ROWS]
        missing = []
        for c in V033:
            mine = [o for o in olds if o[0] == c["command"]]
            if not any(all(x in ("*", *(w for p in c["words"] for w in p.get("choices", []))) or x.startswith("--") for x in o[1:]) for o in mine):
                missing.append(c["command"])
            for p in [p for p in c["words"] if "choices" in p]:
                missing += [f"{c['command']} {v}" for v in p["choices"] if not any(v in o for o in mine)]
            for opt in c["options"]:
                has = [o for o in mine if opt["name"] in o]
                left = [v for v in opt.get("choices", []) if not any(o[-1] == opt["name"] or v == o[o.index(opt["name"]) + 1] for o in has)]
                if not has or left:
                    missing.append(f"{c['command']} {opt['name']} {' '.join(left)}")
        self.assertEqual(missing, [])

    def test_the_table_names_nothing_that_is_not_there(self):
        for r in OLD_ROWS:
            cmd, *rest = r.old.split()
            opts = {o["name"]: o for o in SPEC[cmd]["options"]}
            words = {v for p in SPEC[cmd]["words"] for v in p.get("choices", [])} | {"*"} | {v for o in opts.values() for v in o.get("choices", [])}
            self.assertEqual([x for x in rest if x not in opts and x not in words], [], r)
            self.assertTrue(r.help, r)

    def test_only_what_weaves_own_scripts_call_has_no_new_name(self):
        self.assertEqual({r.old for r in N.TABLE if r.layer == N.SCRIPTS}, {"treadle --step", "treadle --root", "heddle --step"})
        self.assertEqual([r for r in N.TABLE if not r.words and r.layer != N.SCRIPTS], [])

    def test_no_new_words_stand_for_two_things(self):
        words = [r.words for r in N.TABLE if r.words]
        self.assertEqual(sorted({w for w in words if words.count(w) > 1}), [])


def value(d: dict) -> list[str]:
    """What a person might type for an option or a word: nothing for a switch."""
    if d["values"] == 0:
        return []
    return [d["choices"][-1] if "choices" in d else "3" if "type" in d else f"some {d['name'].strip('-')}"]


def typed(row) -> tuple[list[str], list[str]]:
    """The same call in new words and in old ones, with something for each word that has to follow."""
    cmd, *fixed = (row.old.rpartition(" ")[0] if row.option else row.old).split()
    spec = SPEC[cmd]
    opts = {o["name"]: o for o in spec["options"]}
    words = [x for p in spec["words"] if p["values"] != "?" and p["values"] != "*" and not any(c in fixed for c in p.get("choices", [])) for x in value(p)]
    of = next(r for r in N.TABLE if r.words == (row.words.rpartition(" ")[0] if row.option else row.words))
    last = value(opts[fixed[-1]]) if fixed and fixed[-1] in opts else []
    if spec["words"] and re.match(r"[A-Za-z]", of.args) and not words and not last:
        words = ["T1"]          # the old parser let it be left out, though the command then stopped
    new = row.words.split()
    tail = [x for o in spec["options"] if o.get("required") and not row.old.endswith(o["name"]) for x in (o["name"], *value(o))]
    if row.option:
        o = row.old.split()[-1]
        tail += [o, *value(opts[o])]
    if "*" in fixed:            # the first word that is typed is the Ticket or task
        what = words or ["T1"]
        return [*new, *what, *last, *tail], [cmd, *what, fixed[-1], *last, *tail]
    extra = [*last, *words]
    if row.option:
        new, tail_new = new[:-1], [*tail[:-1 - len(value(opts[o]))], new[-1], *value(opts[o])]
        return [*new, *extra, *tail_new], [cmd, *fixed, *extra, *tail]
    return [*new, *extra, *tail], [cmd, *fixed, *extra, *tail]


class CallTests(unittest.TestCase):
    def parsed(self, argv: list[str] | None) -> dict:
        self.assertIsNotNone(argv)
        return vars(L.build_parser().parse_args(argv))

    def test_an_option_that_v034_added_has_both_names_too(self):
        rows = {r.old: r for r in N.TABLE}
        for old, args in NEW_OPTIONS.items():
            new = self.parsed(N.read([*rows[old].words.split(), *args]).argv)
            self.assertEqual(new, self.parsed([*old.split(), *args]))
            self.assertNotEqual(new, self.parsed(old.split()[:-1]))

    def test_both_names_reach_the_same_call(self):
        for r in OLD_ROWS:
            if r.layer == N.SCRIPTS:
                continue
            new, old = typed(r)
            with self.subTest(new=new, old=old):
                self.assertEqual(self.parsed(N.read(new).argv), self.parsed(old))
                self.assertEqual(N.read(old).argv, old)            # an old name goes on as it was typed

    def test_examples_from_the_plan(self):
        for new, old in (("status", "pattern"), ("status usage", "skein"), ("pause", "tie"), ("resume", "rethread --resume"), ("tasks T1 --json", "creel T1 --json"),
                         ("review plan auth --approve", "thread auth --approve"), ("review accept auth/01", "inspect auth/01 --human pass"),
                         ("review reject auth/01 --note f --undo", "inspect auth/01 --human fail --note f --undo"),
                         ("review answer auth/01 -", "snag auth/01 --answer -"), ("autorun week auth --until 07:00 --yes", "treadle --start week auth --until 07:00 --yes"),
                         ("autorun stop", "treadle --stop"), ("copies lend auth.2 --to mini", "lend auth.2 --to mini"), ("copies undo", "spool --undo-rejoin"),
                         ("computers mini --go", "frame mini --go"), ("computers this", "heddle"), ("settings secrets on --yes", "selvage --on --yes"),
                         ("settings detail high", "warp --token-mode high"), ("settings merging off", "bind --base-merge off"), ("settings repos add web=site", "warp --repo web=site"),
                         ("dispatch --no-launch --ready", "shuttle --no-launch --frontier"), ("claim auth/01 --alive", "pick auth/01 --beat"), ("merge auth/01", "bind auth/01"),
                         ("update --remove --go", "uninstall --go"), ("help --open modes", "welcome modes"), ("unravel impact Core", "unravel impact Core")):
            with self.subTest(new):
                self.assertEqual(self.parsed(N.read(new.split()).argv), self.parsed(old.split()))

    def test_what_a_person_wrote_is_left_alone(self):
        self.assertEqual(N.read(["tasks", "add", "--ready"]).argv, ["creel", "--add", "--ready"])
        self.assertEqual(N.read(["share-fact", "review accept", "is new"]).argv, ["ply", "review accept", "is new"])


ELEVEN = ["status", "map", "tasks", "review", "autorun", "pause", "copies", "computers", "settings", "update", "help"]      # `resume` shares a line with `pause`


class NamesCase(LoomTestCase):
    SCRIPT = RUN_LOOM

    def run_(self, *args, script=None, cwd=None, **env) -> subprocess.CompletedProcess:
        """As in the terminal of whoever types it: with no Session of an agent around it."""
        return subprocess.run([sys.executable, str(script or self.SCRIPT), *args], cwd=cwd or self.repo, env={**self.env, **env}, capture_output=True, encoding="utf-8",
                              stdin=subprocess.DEVNULL)

    def person(self, *args, **more) -> subprocess.CompletedProcess:
        return self.run_(*args, **{"TEST_TERMINAL": "1", "TEST_PERSON": "1", **more})


class HelpTests(NamesCase):
    def test_help_shows_eleven(self):
        for args in (["help"], [], ["--help"]):
            r = self.run_(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(re.findall(r"^  weave ([a-z]+)", r.stdout, re.M), ELEVEN)
            self.assertIn("weave pause, weave resume", r.stdout)
            self.assertNotRegex(r.stdout, r"\b(loom|treadle|pattern|spool|Harness|Hub)\b")
        full = {f"{r.words or 'loom ' + r.old} {r.args}".strip(): r for r in N.TABLE if not r.option}
        listed, top = set(), ""
        for line in self.run_("help", "--all").stdout.splitlines():
            if m := re.match(r"  (?:weave )?(\S.*?)(?:   |$)", line):
                top = m[1]
                listed.add(top)
            elif m := re.match(r"      (--.*?)(?:   |$)", line):
                listed.add(f"{full[top].words} {m[1]}")
        self.assertEqual({f"{r.words or 'loom ' + r.old} {r.args}".strip() for r in N.TABLE} - listed, set())

    def test_the_old_list_is_still_there_for_the_welcome_page(self):
        self.assertRegex(L.HELP, r"(?m)^  treadle --start now\|week")

    def test_a_group_shows_what_is_in_it(self):
        for args in (["settings"], ["settings", "secrets", "--help"]):
            out = self.run_(*args)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("weave settings secrets on", out.stdout)
        self.assertNotIn("settings spending", self.run_("settings", "secrets", "-h").stdout)
        self.assertNotIn("--also NAME", self.run_("settings").stdout)          # its options come with `--help`

    def test_a_word_that_is_missing_is_named_in_new_words(self):
        r = self.run_("settings", "repos", "add")
        self.assertEqual(r.returncode, 2)
        self.assertIn("weave settings repos add NAME=FOLDER", r.stderr)


class MentionTests(NamesCase):
    def test_old_name_is_mentioned_once(self):
        first = self.person("treadle")
        self.assertIn("weave autorun", first.stderr)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertNotIn("weave autorun", self.person("treadle").stderr)
        self.assertIn("weave review plan", self.person("thread", "auth").stderr)             # each name has its own first time
        self.assertIn("weave tasks add", self.person("creel", "--add", "Call the bank").stderr)
        self.assertEqual(self.person("autorun").stderr, "")

    def test_nobody_else_sees_it(self):
        for env in ({}, {"TEST_TERMINAL": "1", "TEST_PERSON": "1", "CLAUDE_CODE_SESSION_ID": "s1"}):          # a pipe; an agent that has a terminal
            self.assertEqual(self.run_("treadle", **env).stderr, "")
        self.assertIn("weave autorun", self.person("treadle").stderr)       # and that didn't use up the user's first time

    def test_it_never_stops_the_command(self):
        locks = self.base / "a home" / ".weave" / "locks"
        shutil.rmtree(locks, ignore_errors=True)
        locks.parent.mkdir(parents=True, exist_ok=True)
        locks.write_text("in the way")
        self.assertEqual(self.person("treadle").returncode, 0)
        locks.unlink()
        locks.mkdir()
        (locks / "names-shown.json").write_text("[broken")
        self.assertEqual(self.person("treadle").returncode, 0)

    def test_the_new_name_that_is_given(self):
        for old, new in (("inspect auth/01 --human pass", "review accept"), ("inspect auth/01", "check"), ("spool --live --lost", "copies live"), ("spool --to mini --go", "copies move"),
                         ("spool --to mini --test --go", "copies test"), ("bind --base-merge=on", "settings merging on"), ("rethread --resume", "resume"),
                         ("rethread", "recover"), ("snag auth/01 --answer -", "review answer"), ("workspace records --apply", "settings repos records"), ("uninstall", "update --remove"),
                         ("compare a b", ""), ("treadle --step", "")):
            self.assertEqual(N.new_name(old.split()), new, old)


class UnknownTests(NamesCase):
    def test_unknown_words(self):
        for typed_, near in (("autorn", "weave autorun"), ("statsu", "weave status"), ("treadel", "weave autorun"), ("settings secrts on", "weave settings secrets on"),
                             ("status featurs", "weave status features"), ("autorun stp", "weave autorun stop"), ("setings", "weave settings"), ("unravel impct Core", "weave unravel impact"),
                             ("pause now", "weave pause"), ("zzzzzz", "weave help")):
            r = self.run_(*typed_.split())
            self.assertEqual(r.returncode, 2, typed_)
            self.assertIn(f"`{near}`", r.stderr, typed_)
            self.assertEqual(r.stdout, "")


STAND_IN = """
import names
ROWS = [("settings phone", "", "news on your phone", 3, False), ("settings phone on", "[--quiet]", "type the token", 3, True), ("beep", "WORD", "make a noise", 3, False),
        ("settings limits", "", "from the module", 3, False)]
def command(loom, args):
    if args[-1] == "stop":
        raise names.Problem("no noise today")
    print("phone:", loom and loom.root.name, args)
"""


class ModuleTests(NamesCase):
    def test_a_module_brings_its_own_commands(self):
        scripts = self.base / "app" / "skills" / "weave" / "scripts"
        needed, look = set(), ["loom"]          # the modules that weave can't start without stay: what loom.py imports in its first lines, and so on
        while look:
            m = look.pop()
            if m not in needed and (LOOM.parent / f"{m}.py").exists():
                needed.add(m)
                look += re.findall(r"(?m)^import (\w+)", (LOOM.parent / f"{m}.py").read_text(encoding="utf-8"))
        shutil.copytree(LOOM.parent, scripts, ignore=shutil.ignore_patterns("__pycache__", *(f"{m}.py" for m in N.MODULES if m not in needed)))
        own = {"script": scripts / "loom.py"}
        before = self.run_("help", "--all", **own)
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertNotIn("phone", before.stdout)
        self.assertEqual(self.run_("settings", "phone", **own).returncode, 2)
        (scripts / "phone.py").write_text(STAND_IN, encoding="utf-8")

        out = self.run_("help", "--all", **own).stdout
        for line in ("weave settings phone  ", "weave settings phone on [--quiet]", "weave beep WORD"):
            self.assertIn(line, out)
        self.assertEqual(self.run_("help", **own).stdout, self.run_("help").stdout)
        self.assertEqual(self.run_("settings", "phone", **own).stdout, "phone: proj ['settings', 'phone']\n")
        self.assertEqual(self.run_("beep", "a", "--loud", **own).stdout, "phone: proj ['beep', 'a', '--loud']\n")
        self.assertEqual(self.run_("beep", "a", cwd=self.base, **own).stdout, "phone: None ['beep', 'a']\n")
        self.assertIn("['settings', 'limits']", self.run_("settings", "limits", **own).stdout)             # its row wins over the table's
        r = self.run_("beep", "stop", **own)
        self.assertEqual((r.returncode, r.stderr), (2, "loom: no noise today\n"))
        r = self.run_("settings", "phone", "on", **own)
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("only the user", r.stderr)
        self.assertEqual(self.run_("pattern", **own).returncode, 0)


class UserOnlyTests(NamesCase):
    """What only the user may run: the command that has the guard says no, whichever name was typed."""
    MORE = {"settings secrets on": ["--yes"], "settings secrets off": ["--yes"], "settings secrets try": ["--yes"], "settings secrets tests": ["--also", "make check", "--yes"],
            "copies move --go": ["--to", "mini"], "copies join --go": ["--to", "mini"], "computers --pair": ["--through", "herdr"]}

    def ready(self) -> None:
        """A project in which each of these commands has something to do, so that only the guard is in its way."""
        quick.fake_bin(quick.bin_of(self.env), "claude")
        (self.repo / ".env").write_text("TOKEN=made-up\n")
        (self.repo / ".gitignore").write_text(".env\n")
        cfg = self.repo / ".orchestrator" / "config.toml"
        cfg.write_text(cfg.read_text() + "\n[machine.mini]\nhelper = true\n")
        (self.repo / ".orchestrator" / "copies.json").write_text(json.dumps({"copies": [{"name": "mini", "to": "mini", "folder": "/x", "id": "1", "refreshed": "today"}]}))
        pair = self.base / "a home" / ".weave" / "helper" / "pair.json"
        pair.parent.mkdir(parents=True, exist_ok=True)
        pair.write_text(json.dumps({"code": "made-up", "way": "folder", "places": ["/x"], "name": "this computer"}))

    def hidden(self, on: bool) -> None:
        with mock.patch.dict(os.environ, {**quick.home(self.base / "a home"), "WEAVE_ROLE": "orchestrator"}):
            d = L.selvage.project(L.Loom(self.repo))
            L.hidden.save({**d, "on": on, "files": [".env"], "commands": []})

    def tail(self, r) -> tuple[list[str], list[str]]:
        new, old = typed(r)
        more = self.MORE.get(r.words, [])
        if r.words.startswith("computers -"):
            new, old = [x.replace("some machine", "mini") for x in new], [x.replace("some machine", "mini") for x in old]
        if r.words == "copies remove --gone":
            new, old = [x.replace("some remove", "mini") for x in new], [x.replace("some remove", "mini") for x in old]
        new, old = (["claude-code" if x == "some try" else x for x in y] for y in (new, old))
        return new + more, old + more

    def test_user_only_refuses_an_agent_under_both(self):
        self.ready()
        rows = [r for r in OLD_ROWS if r.user]
        self.assertGreater(len(rows), 20)
        for r in rows:
            self.hidden(r.words in ("settings secrets off", "settings secrets tests"))
            new, old = self.tail(r)
            with self.subTest(new=new, old=old):
                said = [self.run_(*argv, TEST_TERMINAL="1", TEST_PERSON="1", CLAUDE_CODE_SESSION_ID="s1") for argv in (new, old)]
                self.assertEqual([x.returncode for x in said], [2, 2], said[0].stdout + said[0].stderr)
                self.assertRegex(said[0].stderr, r"(?i)only the user|for you to run in your own terminal")
                self.assertEqual(said[0].stderr, said[1].stderr)

    def test_every_guard_of_v033_is_marked(self):
        """The ones that v0.33's own help and tests give to the user alone."""
        want = """creel --done; creel --drop; creel --in-git; creel --merged; bind --base-merge on; selvage --on; selvage --off; selvage --approve; selvage --try;
            spool --go; spool --rejoin --go; spool --unpack; spool --undo-rejoin; spool --live; spool --bring; spool --remove --gone; frame --pair; frame --go;
            heddle --join; heddle --also; heddle --leave; heddle --on; heddle --app"""
        self.assertEqual({r.old for r in OLD_ROWS if r.user}, {" ".join(x.split()) for x in want.split(";")})


class ShownTests(NamesCase):
    """The two of the eleven that had no command of their own."""

    def test_review_shows_what_waits_for_the_user(self):
        self.assertIn("Nothing waits for you", self.run_("review").stdout)
        self.ticket("auth", 1, "Login form")
        self.person("tasks", "add", "Call the bank")
        out = self.run_("review").stdout
        self.assertIn("Approve the plan of 'auth'", out)
        self.assertNotIn("Call the bank", out)          # that is in `weave tasks`
        self.assertEqual(self.run_("review", cwd=self.base).returncode, 2)

    def test_computers_shows_the_others(self):
        self.assertIn("only this computer", self.run_("computers").stdout)
        cfg = self.repo / ".orchestrator" / "config.toml"
        cfg.write_text(cfg.read_text() + "\n[machine.mini]\nhelper = true\n")
        self.assertRegex(self.run_("computers").stdout, r"^machine mini · ")
        for words, want in ((("computers", "mini"), "mini isn't paired from this computer"), (("settings", "apps"), "guards on mini: not known")):       # it was never paired
            r = self.run_(*words)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn(want, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
