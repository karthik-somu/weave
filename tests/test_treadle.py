"""v0.29: the Queue script, its timer, and which subscription takes the work (ADR-0038, ADR-0039).
No model runs here: `claude`, `codex`, `hc`, `gh` and this computer's scheduler are small scripts.
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import ast
import datetime as dt
import json
import os
import plistlib
import re
import shlex
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

from quick import bin_of, home, roomy
from test_harness import fake_bin
from test_hubs import HubCase
from test_loom import sh
from test_pause_runtime import Case

import allowance as AL  # noqa: E402  (test_loom put the scripts folder on sys.path)
import harness as H  # noqa: E402
import names  # noqa: E402
import system  # noqa: E402
import treadle as Q  # noqa: E402

WEEK = dt.datetime.now() + dt.timedelta(days=5)      # from today, or these tests would stop working on a date
USAGE = ("Current session: {short}% used · resets in 3h 0m\nCurrent week (all models): {week}% used · resets "
         + f"{'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[WEEK.month - 1]} {WEEK.day}, {WEEK.year} at 2pm\n")

# Stands for a Harness: answers /usage, a judgement, or works one brief as its role would. `ctl` holds what it should do.
AGENT = r'''
import json, os, re, subprocess, sys, time
from pathlib import Path
for f in (sys.stdin, sys.stdout):
    f.reconfigure(encoding="utf-8")
ctl, name, argv = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
if argv[:2] == ["-p", "/usage"]:
    sys.exit(print((ctl / "usage").read_text()))
if argv[:1] == ["app-server"]:
    used = int((ctl / "codex").read_text())
    for line in sys.stdin:
        m = json.loads(line)
        says = {"account/rateLimits/read": {"rateLimits": {"primary": {"usedPercent": used, "windowDurationMins": 10080, "resetsAt": time.time() + 6 * 86400}}}}.get(m["method"], {})
        if "id" in m:
            print(json.dumps({"id": m["id"], "result": says}), flush=True)
    sys.exit(0)
if name == "codex" and argv[:1] != ["exec"]:
    sys.exit(1)
if "--bg" in argv:                    # its background sessions have their own tests, in test_shown.py
    sys.exit("no --bg here")
text = sys.stdin.read()
p = next((x for x in re.findall(r"((?:\b[A-Za-z]:)?[/\\].*?[/\\](?:[a-z-]+-)?issues[/\\-][^/\\\s]+\.md)", text) if Path(x).exists()), None)
if p:
    text += Path(p).read_text(encoding="utf-8")
judge = "--tools" in argv or "--skip-git-repo-check" in argv
role = "judge" if judge else "reviewer" if "VERDICT: pass  or" in text else "prover" if "PROOF: pass  or" in text else "implementer"
tid = "" if judge else re.search(r"\b[a-z][a-z-]*/\d\d\b", text)[0]
with open(ctl / "calls", "a") as f:
    f.write(json.dumps({"name": name, "role": role, "id": tid, "argv": argv, "env": sorted(os.environ), "cwd": os.getcwd(), "text": text}) + "\n")
def end(said, bad=False, denied=()):
    if name == "claude":
        cost = {"total_cost_usd": float((ctl / "cost").read_text())} if (ctl / "cost").exists() else {}
        print(json.dumps({"type": "result", "subtype": "success", "is_error": bad, "result": said, "permission_denials": list(denied), **cost}))
    else:
        print(said)
    sys.exit(1 if bad else 0)
if judge:
    sys.exit(print("JUDGED: the file is missing"))
if name == "claude" and (ctl / "init").exists():
    print(json.dumps({"type": "system", "subtype": "init", "apiKeySource": (ctl / "init").read_text()}), flush=True)
    time.sleep(1)
does = json.loads((ctl / "does").read_text()) if (ctl / "does").exists() else {}
now = (does.get(f"{name} {role}") or does.get(f"{tid} {role}") or does.get(name) or [""])
now = now.pop(0) if isinstance(now, list) and now else now if isinstance(now, str) else ""
(ctl / "does").write_text(json.dumps(does))
if now == "limit":
    if name == "claude":
        (ctl / "usage").write_text(re.sub(r"session: \d+%", "session: 100%", (ctl / "usage").read_text()))
    else:
        (ctl / "codex").write_text("100")
        end("ERROR: You\u2019ve hit your usage limit. Try again at 11:58 PM.", bad=True)
    end("You've hit your session limit \u00b7 resets 11:58pm", bad=True)
if now == "talk":
    end("I could not finish: the server says rate limit exceeded, and the usage limit test fails", bad=True)
if now == "claims":
    end("You've hit your session limit \u00b7 resets 11:58pm", bad=True)
if now == "silent":
    end("I stopped")
if now == "denied":
    end("I could not", denied=[{"tool_name": "Bash", "tool_input": {"command": "npm publish"}}])
while now == "wait" and not (ctl / "go").exists():
    time.sleep(0.05)
n = Path(".weave"); n.mkdir(exist_ok=True)
if now == "fix" or "You resolve a merge conflict" in text:      # both sides stay
    for f in subprocess.run(["git", "diff", "--name-only", "--diff-filter=U"], capture_output=True, text=True).stdout.split():
        Path(f).write_text("".join(l for l in Path(f).read_text().splitlines(True) if not l.startswith(("<<<<", "====", ">>>>"))))
    subprocess.run("git add -A && git commit -q --no-edit", shell=True)
    end("resolved")
if now == "badnote":
    (n / "handover.md").unlink(missing_ok=True); (n / "handover.md").mkdir(exist_ok=True)
    end("built")
if role == "reviewer":
    (n / "review.md").write_text("It is wrong: src/x.py:1\n\nVERDICT: fail\n" if now == "fail" else "Looks right\n\nVERDICT: pass\n")
    end("reviewed")
if now != "wrong":
    for p in re.findall(r"test -f ([\w/.-]+)", text):
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        Path(p).write_text(f"x = {len(open(ctl / 'calls').readlines())}\n")
else:
    p = Path(re.search(r"src/\w+\.py", text)[0]); q = Path("tests/test_" + p.name); q.parent.mkdir(exist_ok=True); q.write_text("y = 1\n")
subprocess.run("git add -A && git commit -qm work", shell=True)
(n / "handover.md").write_text("DONE\n\n## Summary\nok\n")
end("built")
'''


def timer_runs() -> tuple[list[str], dict]:
    if system.NAME == "mac":
        d = plistlib.loads(Path(system.timer_name()).read_bytes())
        return d["ProgramArguments"], d["EnvironmentVariables"]
    if system.WINDOWS:
        d = json.loads((Path.home() / ".weave/queue-timer.json").read_text(encoding="utf-8"))
        return d["argv"], d["env"]
    unit = Path(system.timer_name()).with_suffix(".service").read_text(encoding="utf-8")
    said = {k: [shlex.split(v.replace("$$", "$").replace("%%", "%")) for v in re.findall(rf"^{k}=(.*)$", unit, re.M)] for k in ("ExecStart", "Environment")}
    return said["ExecStart"][0], dict(x[0].split("=", 1) for x in said["Environment"])


def fake_scheduler(where: Path, ctl: Path) -> None:
    """launchctl, systemctl and schtasks that remember in `ctl/loaded` whether the timer runs. `ctl/off`: it is there, but disabled."""
    d = str(ctl).replace("\\", "/")
    fake_bin(where, "launchctl", f"""case "$1" in bootstrap) touch '{d}/loaded';; bootout) rm -f '{d}/loaded';; print) [ -e '{d}/loaded' ] || exit 113;; esac""")
    fake_bin(where, "systemctl", f"""case "$*" in *" restart "*) touch '{d}/loaded';; *" disable "*) rm -f '{d}/loaded';;
*" show "*) if [ -e '{d}/off' ]; then echo ActiveState=active; echo SubState=elapsed; elif [ -e '{d}/loaded' ]; then echo ActiveState=active; echo SubState=waiting
  else echo ActiveState=inactive; echo SubState=dead; fi;; esac""")
    fake_bin(where, "schtasks", f"""case "$*" in *Create*) touch '{d}/loaded';; *Delete*) rm -f '{d}/loaded';;
*Query*) [ -e '{d}/loaded' ] || exit 1; [ -e '{d}/off' ] && echo '<Settings><Enabled>false</Enabled></Settings>' || echo '<Settings></Settings>';; esac""")


class Fakes:
    """The programs a run needs, and one step at a time in place of the timer. `root` is the project or Hub."""

    def fakes(self, root):
        self.root = root
        self.bin = bin_of(self.env)
        self.home = self.base / "home"
        self.ctl = self.base / "ctl"
        self.home.mkdir()
        roomy(self.home)
        self.ctl.mkdir()
        self.env.update(**home(self.home), WEAVE_HARNESS="claude-code", ANTHROPIC_API_KEY="paid", CLAUDECODE="1", WEAVE_SESSION="s")
        (self.ctl / "agent.py").write_text(AGENT)
        for n in ("claude", "codex"):
            fake_bin(self.bin, n, f'exec "{sys.executable}" "{self.ctl}/agent.py" "{self.ctl}" {n} "$@"')
        self.env.pop("XDG_CONFIG_HOME", None)
        fake_bin(self.bin, {"mac": "launchctl", "linux": "systemctl", "windows": "schtasks"}[system.NAME], f'echo "$@" >> "{self.ctl}/timer"')
        if system.NAME == "mac":
            fake_bin(self.bin, "osascript", f'for x; do last="$prev"; prev="$x"; done; echo "$last" >> "{self.ctl}/said"')
        if system.WINDOWS:
            fake_bin(self.bin, "powershell", f'echo "$WEAVE_TEXT" >> "{self.ctl}/said"')
        fake_bin(self.bin, "hc", "exit 1")
        for x in ("sleep", "ps") if not system.WINDOWS else ():
            if not (self.bin / x).exists():
                (self.bin / x).symlink_to(next(p for d in ("/bin", "/usr/bin") if (p := Path(d) / x).exists()))
        self.usage()
        p = root / ".orchestrator/config.toml"
        p.write_text(p.read_text().replace("suite = []", 'suite = ["true"]').replace("breaking_review = true", "breaking_review = false") + '\n[harness.claude-code]\ncontext = 200000\nmodels = { deep = "big", standard = "mid", fast = "small" }\n'
                     '\n[harness.codex]\ncontext = 200000\nmodels = { deep = "gpt-big", standard = "gpt-mid", fast = "gpt-small" }\n\n[queue]\nmin_free_gb = 0\n')

    def usage(self, short=10, week=20):
        (self.ctl / "codex").write_text("10")
        (self.ctl / "usage").write_text(USAGE.format(short=short, week=week))
        (self.home / ".weave/allowances.json").unlink(missing_ok=True)

    def does(self, **k):
        (self.ctl / "does").write_text(json.dumps(k))

    def calls(self, role=None):
        p = self.ctl / "calls"
        rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
        return [c for c in rows if role in (None, c["role"])]

    def sessions_over(self):
        end = time.time() + 30
        while time.time() < end:
            logs = [f for f in self.base.rglob("sessions/*.log") if not f.with_suffix(".exit").exists()]
            if not logs:
                return
            time.sleep(0.1)
        self.fail(f"still running: {logs}")

    def step(self):
        out = self.loom("treadle", "--step")
        self.sessions_over()
        return out

    def steps(self, most=12):
        out = []
        for _ in range(most):
            out.append(self.step())
            if "the run is over" in out[-1] or "nothing is left" in out[-1]:
                break
        return "\n".join(out)

    def start(self, *more):
        return self.loom("treadle", "--start", "now", *more, "--yes")

    def timer(self) -> bool:
        with mock.patch.dict(os.environ, self.env, clear=True):
            return system.timer_there()

    def timer_runs(self) -> tuple[list[str], dict]:
        """(command, environment) of the timer, read from what its system was given."""
        with mock.patch.dict(os.environ, self.env, clear=True):
            return timer_runs()

    def told(self, *words):
        """The user got a notification with these words; Linux has none."""
        if system.NAME != "linux":
            for w in words:
                self.assertIn(w, (self.ctl / "said").read_text(encoding="utf-8"))


class QueueCase(Fakes, Case):
    def setUp(self):
        super().setUp()
        self.fakes(self.repo)

    def plan(self, *titles, blocked=None, risk="low", feature="auth"):
        for n, x in enumerate(titles, 1):
            self.ticket(feature, n, x, risk=risk, **({"blocked": blocked[n]} if blocked and n in blocked else {}))
        self.loom("thread", feature, "--approve")



# ---------------------------------------------------------------- what a person reads (v0.34, section 5)

OWNED = "treadle unattended allowance shown breaking pulls creel limits guard hidden blocks probe errand selvage".split()
ASKED = "names.Offer finds its question by the old command words on this line, and names.py isn't part of this change"
# (module, part of the text): why it may still name what it names
MAY_NAME = {
    ("treadle", "On the user's yes: loom treadle --start "): ASKED,
    ("treadle", "On the user's yes: loom treadle --rule "): ASKED,
    ("guard", "On the user's yes: loom guard --"): ASKED,
    ("guard", "Only when the user asked for this in the conversation: loom guard --paid "): ASKED,
    ("selvage", "To do it: loom selvage "): ASKED,
    ("unattended", "loom {}"): "the Ticket's `Planned with` field, which older versions read",
}
MAY_SAY = {
    ("unattended", r"^Parked \("): "reads the Ticket's `Snag` field, which older versions write and read",
    ("unattended", "Parked ({}): {} (was {})"): "writes that field",
    ("allowance", "allowances.json"): "a file's name",
}
OLD_WORDS = re.compile(r"\b(harness(es)?|hosts?|hubs?|unattended|provisional|parked|allowances?)\b", re.I)
KEYS = {"harness", "host", "hub", "provisional", "Provisional", "--harness", "WEAVE_HARNESS", "WEAVE_UNATTENDED", "unattended.md"}     # names inside the code
PROSE = set("adds can can't couldn't doesn't finds hasn't installs knows is hides leaves merges never only opens record runs starts then works".split())


def printed(module: str) -> list[tuple[int, str]]:
    """(line, text) of every string of a module but docstrings and what the brief functions make; `{}` stands for a value."""
    tree = ast.parse((Path(names.__file__).parent / f"{module}.py").read_text(encoding="utf-8"))
    out = []

    def walk(n):
        if isinstance(n, ast.FunctionDef) and (n.name in ("brief", "brief_lines") or n.name.endswith("_brief")):
            return
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            return                                                    # a docstring
        if isinstance(n, ast.JoinedStr):
            out.append((n.lineno, "".join(x.value if isinstance(x, ast.Constant) else "{}" for x in n.values)))
            for x in n.values:
                if isinstance(x, ast.FormattedValue):
                    walk(x.value)
            return
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append((n.lineno, n.value))
        if isinstance(n, ast.Call) and ast.unparse(n.func) == "system.loom":      # a command that is put together for the user
            out.extend((n.lineno, f"loom {a.value}") for a in n.args[1:2] if isinstance(a, ast.Constant))
        for c in ast.iter_child_nodes(n):
            walk(c)
    walk(tree)
    return out


def not_in_table(text: str) -> list[str]:
    """Each `weave …` of a text that the table of names.py doesn't have."""
    rows = [r for r in names.rows() if r.words and r.layer != names.CHAT]
    commands, bad = [r for r in rows if not r.option], []
    for m in re.finditer(r"(?<![\w/.-])weave +(?=[a-z])", text):
        words = re.split(r"[`;,()\n]| {2,}", text[m.end():])[0].split()
        first = words[0].rstrip(".:")
        if first not in {r.words.split()[0] for r in commands}:
            if first not in PROSE:
                bad.append(f"weave {first}")
            continue
        row = max((r for r in commands if words[:len(r.words.split())] == r.words.split()), key=lambda r: len(r.words.split()), default=None)
        if not row:
            bad.append("weave " + " ".join(words[:3]))
            continue
        rest = words[len(row.words.split()):]
        options = {r.words.split()[-1] for r in rows if r.option and r.words.rpartition(" ")[0] == row.words}
        if "`" in text[:m.start()][-1:] and rest and rest[0].isalpha() and rest[0].islower() and not names.takes_a_word(row):
            bad.append(f"weave {row.words} {rest[0]}")
        if "{}" not in rest:                                  # a value may name the command the option belongs to
            bad += [f"weave {row.words} {x}" for x in rest if x.startswith("--") and x.rstrip(".:") not in options]
    return bad


class WordsTests(unittest.TestCase):
    def test_named_commands_exist(self):
        old = "|".join(map(re.escape, sorted(names.OLD - {"help", "update", "unravel"})))
        new_options = {r.words.split()[-1] for r in names.rows() if r.option}
        gone = {r.old.split()[-1] for r in names.TABLE if r.option} | {w for r in names.TABLE for w in r.old.split()[1:] if w.startswith("--")}
        bad, used = [], set()
        for module in OWNED:
            for line, text in printed(module):
                found = [m[0] for m in re.finditer(rf"\bloom(?:\.py)? +(?:(?:{old})\b|\{{\}})", text)]
                if " " in text:                                       # not an argument handed to a program
                    found += [x for x in re.findall(r"(?<![\w-])--[a-z][a-z-]*", text) if x in gone - new_options]
                if found and (why := [k for k in MAY_NAME if k[0] == module and k[1] in text]):
                    used |= set(why)
                    found = []
                bad += [f"{module}.py:{line} {x} in {text!r}" for x in [*found, *not_in_table(text)]]
        self.assertEqual(bad, [])
        self.assertEqual(set(MAY_NAME) - used, set(), "an exception that nothing needs any more")

    def test_texts_use_the_new_words(self):
        bad, used = [], set()
        for module in OWNED:
            for line, text in printed(module):
                if text in KEYS or not OLD_WORDS.search(text):
                    continue
                if why := [k for k in MAY_SAY if k[0] == module and k[1] in text]:
                    used |= set(why)
                    continue
                bad.append(f"{module}.py:{line} {text!r}")
        self.assertEqual(bad, [])
        self.assertEqual(set(MAY_SAY) - used, set(), "an exception that nothing needs any more")
        # the first use of a new word in an answer has its explanation beside it, and only the first
        got = AL.explained(["autorun over", "`weave autorun stop` ends the autorun; /weave-autorun starts one", "x's plan limit, and the plan limit"])
        self.assertEqual(got, ["autorun (weave works through approved work with nobody there) over",
                               "`weave autorun stop` ends the autorun; /weave-autorun starts one",
                               "x's plan limit (what is left of your subscription until it resets), and the plan limit"])
        self.assertEqual(AL.explained(got), got)
        self.assertEqual(AL.explained(["Fix the app", "the agent's log"]), ["Fix the app", "the agent's log"])


class AnswerTests(QueueCase):
    def once(self, out: str, *words: str):
        for w in words:
            self.assertEqual(out.count(AL.PLAIN[w]), 1, f"{w}:\n{out}")

    def test_an_answer_explains_each_new_word_once(self):
        self.plan("Login form")
        self.once(self.loom("treadle", "--start", "now"), "autorun", "plan limit", "agent")
        self.start()
        self.once(self.loom("treadle"), "autorun", "plan limit", "agent")


class RunTests(QueueCase):
    def test_a_queue_runs_from_build_to_merge_with_nobody_there(self):
        self.plan("Login form", "Session cookie", blocked={2: "01"})
        self.assertIn("Nothing has started", self.loom("treadle", "--start", "now"))
        self.assertFalse(self.timer())
        self.assertIn("The run has begun", self.start())
        argv, env = self.timer_runs()
        self.assertEqual(argv[2:], ["treadle", "--step", "--root", str(self.repo.resolve())])
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        out = self.steps()
        self.assertIn("the run is over: every Ticket in the Queue is done", out)
        self.assertEqual([self.state(f"auth/0{n}")["state"] for n in (1, 2)], ["INTEGRATED"] * 2)
        self.assertEqual([c["role"] for c in self.calls()], ["implementer", "reviewer"] * 2, out)
        for c in self.calls():
            self.assertFalse({"ANTHROPIC_API_KEY", "CLAUDECODE"} & set(c["env"]))
            self.assertNotRegex(" ".join(c["argv"]), "dangerously|bypass|--yolo")
        build, review = self.calls()[:2]
        self.assertNotEqual(build["name"], review["name"])       # another Harness reviews
        self.assertIn("Unattended run: nobody can answer you", build["text"])
        self.assertFalse(self.timer())                 # it removed its own timer
        self.assertIn({"mac": "bootout", "linux": "disable --now", "windows": "/Delete"}[system.NAME], (self.ctl / "timer").read_text())
        self.told("Nothing waits for you")
        self.assertEqual(sh("git log --oneline main", self.repo).count("\n"), 1)     # nothing reached the base branch

    def test_a_run_doesnt_start_beside_secrets_that_agents_can_read(self):
        self.plan("Login form")
        (self.repo / ".env.example").write_text("API_KEY=\n")
        self.assertIn("Nothing has started", self.loom("treadle", "--start", "now"))        # an example holds no secret
        (self.repo / ".env").write_text("API_KEY=madeup-1234567890\n")
        out = self.loom("treadle", "--start", "now", "--yes", ok=False)
        for x in ("nobody there", ".env", "weave settings secrets on --yes", "weave settings secrets try --yes"):
            self.assertIn(x, out)
        self.assertNotIn("no subscription", out)
        self.assertNotIn("madeup", out)
        self.assertFalse(self.timer())

    def test_a_run_doesnt_start_with_a_check_that_may_not_run_beside_the_secrets(self):
        self.plan("Login form")
        root = os.path.realpath(self.repo)
        home = Path(self.env.get("HOME") or self.env["USERPROFILE"])
        (home / ".weave" / "secrets").mkdir(parents=True, exist_ok=True)
        (home / ".weave" / "secrets" / "x.json").write_text(json.dumps({"root": root, "repos": {}, "files": [".env"], "vars": [], "out": [], "commands": [], "setup": [], "on": True}))
        out = self.loom("treadle", "--start", "now", "--yes", ok=False)
        self.assertIn("weave settings secrets tests", out)
        self.assertFalse(self.timer())

    def test_computer_use_waits_for_a_person(self):
        """No Harness controls a screen in a run without one (ADR-0041), so loom says so and starts nothing for it."""
        for n, x in enumerate(("Login form", "Session cookie"), 1):
            self.ticket("auth", n, x)
        self.lm().ticket("auth/01").set_field("Needs", "computer-use")
        self.loom("thread", "auth", "--approve")
        self.assertIn("kept out: auth/01: it needs computer-use", self.start())
        out = self.steps()
        self.assertEqual([self.state(f"auth/0{n}")["state"] for n in (1, 2)], ["READY", "INTEGRATED"], out)

    def test_a_risky_ticket_goes_on_as_provisional(self):
        self.plan("Login form", "Session cookie", blocked={2: "01"}, risk="high")
        for n in (1, 2):
            self.lm().ticket(f"auth/0{n}").set_field("Tests by", "implementer")
        self.start()
        out = self.steps()
        self.assertEqual([self.state(f"auth/0{n}")["state"] for n in (1, 2)], ["INTEGRATED"] * 2, out)
        self.assertIn("your review (Risk: high)", out)

    def test_a_limit_moves_the_work_to_another_harness_and_is_no_crash(self):
        self.plan("Login form")
        self.does(claude=["limit"] * 9)
        self.start()
        out = self.steps()
        self.assertIn("claude-code reached a limit", out)
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual([c["name"] for c in self.calls() if c["name"] == "claude"], ["claude"])       # asked once, then left alone

    def test_with_every_limit_reached_it_waits_and_goes_on_by_itself(self):
        self.plan("Login form")
        self.does(claude=["limit"], codex=["limit"])
        self.start()
        for _ in range(3):
            out = self.step()
        self.assertRegex(out, r"waiting for (claude-code|codex)'s limit until")
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")
        self.assertFalse((self.ctl / "said").exists())          # nothing for the user to do yet
        ev = self.repo / ".orchestrator/events.jsonl"           # the reset passes
        ev.write_text("\n".join(re.sub(r'("until": )[\d.]+', r"\g<1>1", x) if '"limit"' in x else x for x in ev.read_text().splitlines()) + "\n")
        self.usage()
        self.assertIn("the run is over", self.steps())
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")

    def limited(self):
        """A run whose only Session was cut off by a limit, with no other subscription to go on with."""
        self.plan("Login form")
        self.loom("treadle", "--rule", "prefer.code=claude-code", "--yes")
        self.does(claude=["limit"], codex=["limit"])
        self.start()
        for _ in range(3):
            out = self.step()
        self.assertRegex(out, "waiting for claude-code's limit until")
        self.assertEqual(len(self.calls()), 2)

    def test_a_limit_that_lifts_early_is_noticed_at_the_next_start(self):
        self.limited()
        self.assertNotIn("lifted", self.step())                  # the Allowance is still used up
        self.assertEqual(len(self.calls()), 2)
        self.usage(short=0)                                      # an upgrade, or a reset by the provider
        (self.ctl / "codex").write_text("100")
        out = self.step()
        self.assertIn("claude-code's limit has lifted early", out)
        self.assertNotIn("codex's limit has lifted", out)
        self.assertEqual([c["name"] for c in self.calls()[2:]], ["claude"])
        (self.ctl / "usage").write_text("no answer")             # a later start that can't read it goes by what it said last, and doesn't wait again
        self.assertIn("the run is over", self.steps())
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")

    def test_a_limit_waits_as_before_when_the_allowance_cant_be_read(self):
        self.limited()
        (self.ctl / "usage").write_text("no answer")
        self.assertIn("waiting for claude-code's limit until", self.step())
        self.assertEqual(len(self.calls()), 2)

    def test_a_spent_allowance_is_not_used(self):
        self.usage(short=97)
        self.plan("Login form")
        self.start()
        self.steps()
        self.assertEqual({c["name"] for c in self.calls()}, {"codex"})
        build, review = self.calls()
        self.assertNotEqual(build["argv"][2], review["argv"][2])    # the same Harness, so another model

    def test_a_failed_check_is_judged_and_a_failed_review_goes_straight_back(self):
        self.plan("Login form")
        self.does(**{"auth/01 implementer": ["wrong", ""], "auth/01 reviewer": ["fail", ""]})
        self.start()
        self.steps()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual([c["role"] for c in self.calls()], ["implementer", "judge", "implementer", "reviewer", "implementer", "reviewer"])
        notes = "\n".join(p.read_text() for p in (self.repo / ".orchestrator/features").rglob("*.md"))
        self.assertIn("JUDGED: the file is missing", notes)
        self.assertIn("It is wrong: src/x.py:1", notes)

    def test_after_a_session_that_did_not_finish_another_harness_tries(self):
        self.plan("Login form")
        self.does(**{"auth/01 reviewer": ["silent"]})
        self.start()
        self.assertIn("the run is over", self.steps())
        first, second = self.calls("reviewer")
        self.assertNotEqual((first["name"], first["argv"][2]), (second["name"], second["argv"][2]))      # another Harness, or another model

    def test_three_silent_sessions_park_a_ticket_and_the_rest_goes_on(self):
        self.plan("Login form", "Footer")
        self.does(**{"auth/01 implementer": ["silent"] * 5})
        self.start()
        out = self.steps()
        self.assertIn("nothing is left that the Queue script can do without you", out)
        self.assertEqual((self.state("auth/01")["state"], self.state("auth/02")["state"]), ("BLOCKED", "INTEGRATED"))
        self.assertIn("Parked (crash): 3 Sessions in a row ended without finishing", self.lm().ticket("auth/01").text)
        self.step()
        if system.NAME != "linux":
            self.assertEqual((self.ctl / "said").read_text().count("\n"), 1)     # told once
        self.assertTrue(self.timer())                              # an answer lets it go on
        self.loom("snag", "auth/01", "--answer", "-", stdin="try again")
        self.does()
        self.assertIn("the run is over", self.steps())

    def test_when_only_answers_are_left_the_user_is_told_once(self):
        self.plan("Login form", "Session cookie", "Footer", blocked={2: "01"})
        self.does(**{"auth/01 implementer": ["denied"]})
        self.start()
        out = self.steps()
        self.assertIn("only your answers are left: auth/01\n", out)         # auth/02 waits behind it
        self.assertEqual(self.state("auth/03")["state"], "INTEGRATED")
        self.told("only your answers are left: auth/01")
        for _ in range(2):
            self.assertIn("only your answers are left: auth/01", self.step())
        if system.NAME != "linux":
            self.assertEqual((self.ctl / "said").read_text().count("\n"), 1)
        self.assertIn("only your answers are left: auth/01", self.loom("treadle"))
        self.loom("snag", "auth/01", "--answer", "-", stdin="leave it out")
        self.does()
        out = self.steps()
        self.assertNotIn("only your answers", out)
        self.assertIn("the run is over", out)

    def test_work_a_failed_merge_sent_back_is_reviewed_again_and_parked_the_third_time(self):
        self.plan("Login form")
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text().replace('suite = ["true"]', 'suite = ["false"]'))
        self.start()
        out = self.steps(20)
        self.assertEqual([c["role"] for c in self.calls()], ["implementer", "reviewer"] * 3, out)
        self.assertIn("Parked (merge): merging it failed 3 times", self.lm().ticket("auth/01").text)
        self.assertIn("nothing is left", out)

    def test_a_denied_permission_parks_the_ticket(self):
        self.plan("Login form")
        self.does(**{"auth/01 implementer": ["denied"]})
        self.start()
        self.steps()
        self.assertIn("Parked (permission): Bash", self.lm().ticket("auth/01").text)
        self.assertIn("npm publish", self.lm().ticket("auth/01").text)


class GuardTests(QueueCase):
    def test_a_timer_the_system_dropped_is_shown_and_started_again(self):
        self.plan("Login form")
        self.assertIn("no autorun", self.loom("treadle", "--timer", ok=False))
        fake_scheduler(self.bin, self.ctl)
        self.start()
        self.assertIn("timer: running, every 10 minutes", self.loom("treadle"))
        self.assertIn("runs already", self.loom("treadle", "--timer"))
        (self.ctl / "loaded").unlink()
        self.assertIn("timer: installed but not running, so nothing starts by itself. To start it: weave autorun timer", self.loom("treadle"))
        self.assertIn("The run's timer runs again", self.loom("treadle", "--timer"))
        self.assertIn("timer: running", self.loom("treadle"))
        self.assertIn("its timer is gone", self.loom("treadle", "--stop"))
        self.assertFalse(self.timer())

    def test_one_project_at_a_time(self):
        self.plan("Login form")
        self.start()
        self.assertIn("already goes on here", self.loom("treadle", "--start", "now", ok=False))
        other = self.base / "other"
        other.mkdir()
        self.first_repo(other)
        self.assertIn("has this computer's queue", self.loom("treadle", cwd=other))
        self.assertIn("its timer is gone", self.loom("treadle", "--stop"))
        self.assertNotIn("has this computer's queue", self.loom("treadle", cwd=other))
        self.assertFalse(self.timer())

    def test_a_pause_a_second_start_and_an_orchestrator_at_work_hold_it(self):
        self.plan("Login form")
        self.start()
        self.loom("tie", "--reason", "lunch")
        self.assertIn("only the user ends a pause", self.loom("treadle", "--step"))
        self.loom("rethread", "--resume")
        with open(self.home / ".weave/queue.lock", "a+") as f:
            self.assertTrue(system.lock(f))
            self.assertIn("still at work", self.loom("treadle", "--step"))
        self.lm().event("dispatch", "auth/01")
        self.assertIn("another Session worked on", self.loom("treadle", "--step"))
        self.assertEqual(self.calls(), [])

    def test_stopping_ends_the_run_and_what_runs_finishes(self):
        self.plan("Login form", "Footer")
        self.start()
        self.does(claude=["wait"])
        self.loom("treadle", "--step")
        self.assertIn("The run is over", self.loom("treadle", "--stop"))
        (self.ctl / "go").touch()
        self.sessions_over()
        self.assertIn("no autorun", self.loom("treadle", "--step"))
        self.assertEqual({c["role"] for c in self.calls()}, {"implementer"})
        self.loom("collect")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")

    def test_one_build_at_a_time_in_a_repo_without_a_map(self):
        self.plan("Login form", "Footer")
        self.start()
        self.does(claude=["wait"])
        self.assertIn("without a Weave map", self.loom("treadle", "--step"))
        (self.ctl / "go").touch()
        self.sessions_over()
        self.assertEqual(len(self.calls("implementer")), 1)

    def test_a_session_an_orchestrator_started_is_left_to_finish(self):
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--brief", "--no-launch")
        self.start()
        self.step()
        self.assertEqual(self.calls(), [])
        (self.wt("auth/01") / ".weave").mkdir(exist_ok=True)
        (self.wt("auth/01") / ".weave/review.md").write_text("ok\n\nVERDICT: pass\n")
        self.assertIn("the run is over", self.steps())
        self.assertEqual(self.calls(), [])

    def test_low_disk_starts_nothing(self):
        self.plan("Login form")
        self.start()
        self.loom("treadle", "--rule", "min_free_gb=99999999", "--yes")
        self.assertIn("for you: nothing new starts", self.loom("treadle", "--step"))
        self.told("GB of disk space is left")
        self.assertEqual(self.calls(), [])

    def test_a_rule_is_shown_before_it_changes(self):
        self.plan("Login form")
        self.start()
        self.assertIn("builds: 3 → 2", self.loom("treadle", "--rule", "builds=2"))
        self.assertIn("builds = 3", self.loom("treadle"))
        self.loom("treadle", "--rule", "builds=2", "--yes")
        self.assertIn("builds = 2", self.loom("treadle"))
        self.assertIn("builds = 2", (self.repo / ".orchestrator/config.toml").read_text())
        self.loom("treadle", "--rule", "prefer.code=codex,claude-code", "--yes")
        self.assertIn("prefer.code = codex then claude-code", self.loom("treadle"))
        self.assertIn("no agent profile for nope", self.loom("treadle", "--rule", "prefer.code=nope", ok=False))
        self.step()
        self.assertEqual(self.calls()[0]["name"], "codex")

    def test_held_and_unapproved_tickets_stay_out(self):
        self.plan("Login form", "Footer", "Header", blocked={2: "01"})
        self.lm().ticket("auth/01").set_field("Hold", "it sends mail")
        self.ticket("later", 1, "Search")
        out = self.loom("treadle", "--start", "now")
        self.assertIn("1 Ticket for the Queue: auth/03", out)
        self.assertIn("auth/01: it sends mail", out)
        self.assertIn("auth/02: it builds on one that is kept out", out)
        self.assertIn("later/01: its plan isn't approved", out)

    def test_the_end_of_the_week_waits_for_the_latest_useful_start(self):
        self.plan("Login form")
        self.assertIn("starts", self.loom("treadle", "--start", "week", "--yes"))
        lm = self.lm()
        run = Q.U.active(lm)
        self.assertEqual(run["mode"], "week")
        self.assertGreater(run["until"], time.time())
        import allowance as A
        now = time.time()
        reading = lambda days: A.Reading("claude-code", [A.Window(300, 0, now + 9000), A.Window(10080, 0, now + days * 86400)], at=now)  # noqa: E731
        with mock.patch.dict(os.environ, self.env):
            for days, want in ((6, "saved until"), (1, "")):
                turn = Q.Turn(lm, sys.modules["loom"], run)
                turn.readings = {"claude-code": reading(days)}
                self.assertIn(want, turn.out("claude-code", "mid"))
                self.assertEqual(bool(turn.out("claude-code", "mid")), bool(want))
            turn = Q.Turn(lm, sys.modules["loom"], run)       # nothing can be read now, and nothing was before
            turn.readings = {n: A.Reading(n, error="no answer") for n in ("claude-code", "codex")}
            self.assertIn("isn't known", turn.out("claude-code", "mid"))
            A.note(reading(1))
            A.note(A.Reading("codex", charges="credits", at=now - 9999))
            turn.readings = {}
            with mock.patch.object(A, "read", side_effect=lambda n, *_: A.Reading(n, error="no answer")):
                self.assertIn("not used in an autorun: credits", turn.out("codex", "mid"))     # what it said before still counts
        self.assertIn("weave can't check whether it costs money", turn.out("cursor", "x"))


class PaidTests(QueueCase):
    """Paid use inside a run (ADR-0044), with stand-ins: no key here is real, and nothing is ever billed."""

    def setUp(self):
        super().setUp()
        self.used_up()

    def used_up(self):
        self.usage(short=99)
        (self.ctl / "codex").write_text("99")

    def paid(self, key=True):
        self.loom("guard", "--paid", "claude-code", "--yes")
        if key:
            p = self.home / ".claude/settings.json"
            p.parent.mkdir(exist_ok=True)
            p.write_text(json.dumps({"env": {"ANTHROPIC_API_KEY": "sk-made-up-0000"}}))

    def cost(self, usd):
        (self.ctl / "cost").write_text(str(usd))

    def budgets(self):
        return [float(c["argv"][c["argv"].index("--max-budget-usd") + 1]) if "--max-budget-usd" in c["argv"] else 0 for c in self.calls()]

    def test_a_run_may_use_one_harness_alone(self):
        self.usage()
        (self.ctl / "codex").write_text("5")
        self.plan("Login form")
        self.assertIn("no agent called nobody", self.loom("treadle", "--start", "now", "--only", "nobody", ok=False))
        out = self.loom("treadle", "--start", "now", "--only", "codex")
        self.assertIn("It uses only codex", out)
        self.assertIn("--only codex --yes", out)
        self.loom("treadle", "--start", "now", "--only", "codex", "--yes")
        self.steps()
        self.assertEqual({c["name"] for c in self.calls()}, {"codex"})
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")

    def test_a_worker_starts_and_ends_no_run(self):
        self.usage()
        self.plan("Login form")
        (self.repo / ".weave").mkdir()
        (self.repo / ".weave/worker").write_text("x")
        for args in (("--start", "now", "--yes"), ("--stop",), ("--rule", "builds=9", "--yes")):
            self.assertIn("a worker's", self.loom("treadle", *args, ok=False))

    def test_no_amount_no_money_also_when_paid_use_is_allowed(self):
        self.plan("Login form")
        self.paid()
        self.assertIn("It spends no money", self.start())
        self.step()
        self.assertEqual(self.calls(), [])
        self.usage()                                # there is room again: the subscription, and the key left out
        self.steps()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        for c in self.calls():
            if c["name"] == "claude" and c["role"] != "judge":
                self.assertEqual(json.loads(c["argv"][c["argv"].index("--settings") + 1])["env"]["ANTHROPIC_API_KEY"], "")
        self.assertEqual(set(self.budgets()), {0})

    def test_an_amount_needs_the_users_word_first(self):
        self.plan("Login form")
        self.assertIn("paid use isn't allowed", self.loom("treadle", "--start", "now", "--spend", "5", "--yes", ok=False))
        self.assertIn("at least 0.5", self.loom("treadle", "--start", "now", "--spend", "0", "--yes", ok=False))
        self.assertIn("go with `weave autorun now`", self.loom("treadle", "--spend", "5", ok=False))

    def test_the_subscription_goes_first_and_the_amount_ends_it(self):
        self.plan("Login form", "Footer")
        self.paid()
        self.cost(1.8)
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text().replace("[queue]\n", "[queue]\nbuilds = 1\n"))
        out = self.start("--spend", "3")
        self.assertIn("It may cost up to $3, through claude-code, and only once every subscription here is used up", out)
        self.usage()
        self.step()
        self.assertEqual(set(self.budgets()), {0})              # room left, so no money
        self.used_up()
        out = self.step()
        self.assertEqual(max(self.budgets()), 3.0)
        paid = [c for c, b in zip(self.calls(), self.budgets()) if b]
        self.assertNotIn("--settings", paid[0]["argv"])         # the user's own key setup
        out = "\n".join(self.step() for _ in range(3))
        self.assertIn("of this run's $3 are spent", out)
        self.assertEqual([b for b in self.budgets() if b], [3.0, 1.2])       # the second gets only what is left
        self.assertIn("used up", out)
        self.assertIn("paid use: $3.60 of $3 spent", self.loom("treadle"))

    def test_sessions_at_once_share_it_and_one_that_says_no_cost_counts_whole(self):
        self.plan("Login form", "Footer")
        self.paid()
        run = {"at": "2020-01-01T00:00:00Z", "rules": {**Q.U.defaults(), "builds": 2}, "spend": 4, "mode": "now", "tickets": {}}
        with mock.patch.dict(os.environ, self.env):
            lm = self.lm()
            turn = Q.Turn(lm, sys.modules["loom"], run)
            self.assertTrue(turn.out("claude-code", "mid"))
            self.assertEqual(turn.fund("claude-code", "mid"), {"budget": 2.0, "pay": True})
            lm.event("spend", None, session=str(self.base / "a.exit"), usd=2.0, pay=True)
            self.assertEqual(turn.share(), 2.0)
            lm.event("spend", None, session=str(self.base / "b.exit"), usd=2.0, pay=True)
            self.assertEqual((turn.share(), turn.fund("claude-code", "mid")), (0.0, {}))
            turn.paid({"ref": str(self.base / "a.exit"), "harness": "claude-code"})       # no log, so no cost to read
            self.assertEqual(turn.spent(), (2.0, 2.0, 1))
            (self.base / "b.log").write_text(json.dumps({"type": "result", "total_cost_usd": 0.25}))
            turn.paid({"ref": str(self.base / "b.exit"), "harness": "claude-code"})
            self.assertEqual(turn.spent(), (2.25, 0, 0))
            self.assertEqual(turn.share(), 0.87)

    def test_with_paid_credits_on_the_subscription_costs_nothing_until_it_is_used_up(self):
        self.plan("Login form")
        self.usage()
        with open(self.ctl / "usage", "a") as f:
            f.write("Usage credits: $3.00 of $20.00 spent\n")
        (self.ctl / "codex").write_text("99")
        self.paid(key=False)
        self.cost(1)
        self.start("--spend", "4")
        self.steps()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertGreater(min(self.budgets()), 0)              # each could have run on into the credits
        self.assertEqual({e["data"]["usd"] for e in self.lm().events()[0] if e["ev"] == "spent"}, {0})

    def test_a_session_that_would_bill_a_key_is_ended(self):
        self.usage()
        self.plan("Login form")
        (self.ctl / "init").write_text("ANTHROPIC_API_KEY")
        self.does(claude=["silent"])
        self.start()
        self.step()
        logs = "".join(p.read_text() for p in self.base.rglob("sessions/*.log"))
        self.assertIn("weave ended this Session: it would have been billed to a key (ANTHROPIC_API_KEY)", logs)

    def test_a_project_that_sets_a_key_is_named_and_nothing_starts(self):
        self.usage()
        d = self.repo / ".claude"
        d.mkdir(exist_ok=True)
        (d / "settings.local.json").write_text(json.dumps({"env": {"ANTHROPIC_API_KEY": "sk-made-up-1111"}}))
        (self.ctl / "codex").write_text("99")
        self.plan("Login form")
        self.start()
        out = self.step()
        self.assertEqual(self.calls(), [])
        self.assertRegex(out, r"ANTHROPIC_API_KEY in .*settings\.local\.json")
        self.assertNotIn("sk-made-up", out)


# Stands for `gh`, with the bare repo as GitHub: a pull request is merged when its head is in its base, as there.
GH = r'''
import json, subprocess, sys
from pathlib import Path
ctl, bare, a = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
db = ctl / "prs"
prs = json.loads(db.read_text()) if db.exists() else []
git = lambda *x: subprocess.run(["git", "-C", bare, *x], capture_output=True, encoding="utf-8")
opt = lambda n: a[a.index(n) + 1]
with open(ctl / "gh-calls", "a") as f:
    f.write(" ".join(a[:3]) + (" --admin" if "--admin" in a else "") + "\\n")
if a[:2] == ["pr", "list"]:
    print(json.dumps([{"url": p["url"], "baseRefName": p["base"]} for p in prs if p["head"] == opt("--head")]))
elif a[:2] == ["pr", "create"]:
    for r in ("--head", "--base"):
        assert git("rev-parse", "--verify", opt(r)).returncode == 0, opt(r)
    p = {"url": f"https://github.com/acme/app/pull/{len(prs) + 1}", "head": opt("--head"), "base": opt("--base"), "title": opt("--title"), "body": Path(opt("--body-file")).read_text()}
    db.write_text(json.dumps(prs + [p]))
    print(p["url"])
elif a[:2] == ["repo", "view"]:
    print(json.dumps({"mergeCommitAllowed": True, "squashMergeAllowed": True}))
else:
    p = next(p for p in prs if p["url"] == a[2])
    head = git("rev-parse", p["head"]).stdout.strip()
    if a[1] == "view":
        merged = git("merge-base", "--is-ancestor", head, p["base"]).returncode == 0
        more = json.loads((ctl / "pr-state").read_text()) if (ctl / "pr-state").exists() else {}
        print(json.dumps({"state": "MERGED" if merged else "OPEN", "headRefOid": head, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "reviewDecision": "", "statusCheckRollup": [], **more}))
    else:
        assert opt("--match-head-commit") == head
        tree = git("merge-tree", "--write-tree", p["base"], head).stdout.split()[0]
        c = git("-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, "-p", p["base"], "-p", head, "-m", "merge").stdout.strip()
        git("update-ref", "refs/heads/" + p["base"], c)
'''


class PullTests(QueueCase):
    def setUp(self):
        super().setUp()
        self.bare = self.base / "gh/acme/app.git"
        self.bare.parent.mkdir(parents=True)
        sh(f"git clone -q --bare . '{self.bare}'", self.repo)
        ssh = fake_bin(self.bin, "fake-ssh", f'for x; do last="$x"; done; cd "{self.base}/gh" && eval "$last"')     # GitHub over ssh is a folder here
        self.env["GIT_SSH_COMMAND"] = system.quote(ssh)
        sh("git remote add origin git@github.com:acme/app.git", self.repo)
        (self.ctl / "gh.py").write_text(GH)
        fake_bin(self.bin, "gh", f'exec "{sys.executable}" "{self.ctl}/gh.py" "{self.ctl}" "{self.bare}" "$@"')

    def prs(self):
        return json.loads((self.ctl / "prs").read_text()) if (self.ctl / "prs").exists() else []

    def merged(self, n):
        p = self.prs()[n]
        return Q.subprocess.run(["git", "-C", str(self.bare), "merge-base", "--is-ancestor", p["head"], p["base"]]).returncode == 0

    def switch_on(self):
        """What `bind --base-merge on` writes after the user's yes in a terminal."""
        (self.home / ".weave").mkdir(exist_ok=True)
        (self.home / ".weave/base-merge.json").write_text(json.dumps({str(self.repo.resolve()): {"origin": "git@github.com:acme/app.git"}}))

    def minutes_pass(self, ev):
        p = self.repo / ".orchestrator/events.jsonl"
        rows = [json.loads(x) for x in p.read_text().splitlines()]
        p.write_text("\n".join(json.dumps(dict(e, ts="2026-01-01T00:00:00Z") if e["ev"] == ev else e, sort_keys=True) for e in rows) + "\n")

    def test_one_pull_request_per_ticket_and_a_last_one_that_waits_for_the_user(self):
        self.plan("Login form", "Session cookie", blocked={2: "01"})
        self.start()
        out = self.steps()
        self.assertIn("the run is over", out)
        self.assertEqual([(p["head"], p["base"]) for p in self.prs()], [("weave/auth-01", "weave/auth"), ("weave/auth-02", "weave/auth"), ("weave/auth", "main")])
        self.assertIn("- [ ] Login form works", self.prs()[0]["body"])
        self.assertIn("`test -f src/login_form.py`", self.prs()[0]["body"])
        self.assertEqual([self.merged(n) for n in range(3)], [True, True, False])
        self.assertNotIn("pr merge", (self.ctl / "gh-calls").read_text())
        self.assertIn("Finished Features to merge:", out)
        self.assertIn("- https://github.com/acme/app/pull/3", out)

    def test_a_single_ticket_has_one_pull_request(self):
        self.plan("Login form")
        self.start()
        self.steps()
        self.assertEqual([(p["head"], p["base"], p["title"]) for p in self.prs()], [("weave/auth", "main", "Login form")])

    def test_switched_on_it_merges_with_the_newest_base(self):
        self.plan("Login form")
        self.switch_on()
        other = self.base / "someone"
        sh(f"git clone -q '{self.bare}' '{other}' && cd '{other}' && git config user.name o && git config user.email o@o && echo x > new.txt && git add . && git commit -qm new && git push -q", self.base)
        self.start()
        for _ in range(4):
            out = self.step()
        self.assertIn("waiting for the checks on GitHub", out)       # none listed yet, but it was pushed a moment ago
        self.assertFalse(self.merged(0))
        self.minutes_pass("pushed")
        out = self.steps()
        self.assertIn("merged https://github.com/acme/app/pull/1 into main", out)
        self.assertTrue(self.merged(0))
        self.assertIn("new.txt", sh("git ls-tree --name-only weave/auth", self.repo))       # tested together
        self.assertNotIn("--admin", (self.ctl / "gh-calls").read_text())

    def test_it_waits_for_ci_and_never_merges_a_failed_one(self):
        self.plan("Login form")
        self.switch_on()
        (self.ctl / "pr-state").write_text(json.dumps({"statusCheckRollup": [{"status": "IN_PROGRESS"}]}))
        self.start()
        for _ in range(4):
            out = self.step()
        self.assertIn("waiting for the checks on GitHub", out)
        (self.ctl / "pr-state").write_text(json.dumps({"statusCheckRollup": [{"conclusion": "FAILURE"}]}))
        self.assertIn("1 of its checks on GitHub failed", self.step())
        self.assertFalse(self.merged(0))

    def test_a_conflict_with_the_base_stays_the_users(self):
        self.plan("Login form")
        self.switch_on()
        other = self.base / "someone"
        sh(f"git clone -q '{self.bare}' '{other}' && cd '{other}' && git config user.name o && git config user.email o@o && mkdir src && echo other > src/login_form.py && git add . && git commit -qm new && git push -q", self.base)
        self.start()
        self.assertIn("it conflicts with main", self.steps())
        self.assertFalse(self.merged(0))
        self.assertEqual(sh("git status --porcelain", self.base / "proj.weave/auth--integration").strip(), "")

    def test_provisional_work_never_reaches_the_base(self):
        self.plan("Login form", risk="high")
        self.lm().ticket("auth/01").set_field("Tests by", "implementer")
        self.switch_on()
        self.start()
        self.steps()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual(self.prs(), [])

    def test_only_a_person_in_a_terminal_switches_it_on(self):
        self.assertIn("for you to run in your own terminal", self.loom("bind", "--base-merge", "on", ok=False))
        self.assertFalse((self.home / ".weave/base-merge.json").exists())
        self.switch_on()
        self.assertIn("is off", self.loom("bind", "--base-merge", "off"))
        self.assertEqual(json.loads((self.home / ".weave/base-merge.json").read_text()), {})

    def test_commits_someone_else_pushed_are_never_overwritten(self):
        self.plan("Login form")
        other = self.base / "someone"
        sh(f"git clone -q '{self.bare}' '{other}' && cd '{other}' && git config user.name o && git config user.email o@o && git checkout -qb weave/auth && echo x > new.txt && git add . "
           "&& git commit -qm new && git push -q origin weave/auth", self.base)
        theirs = sh("git rev-parse weave/auth", self.bare)
        self.start()
        out = self.steps(5)
        self.assertIn("has commits that loom didn't push", out)
        self.assertEqual(sh("git rev-parse weave/auth", self.bare), theirs)


class HubRunTests(Fakes, HubCase):
    def setUp(self):
        super().setUp()
        self.fakes(self.hub)

    def in_state(self, repo, tid):
        return self.child_state(repo)["tickets"][tid]["state"]

    def test_a_queue_over_two_repos_builds_both_at_once_and_merges_each(self):
        self.plan_in(self.plan, "words", "Strategy", "docs/a.md", verify="test -f docs/a.md")
        self.plan_in(self.infra, "edge", "Proxy", "stacks/edge/b.yml", verify="test -f stacks/edge/b.yml")
        out = self.loom("treadle", "--start", "now", "--yes", cwd=self.plan)       # from a repo it is still the whole Hub
        self.assertIn("2 Tickets for the Queue", out)
        self.does(claude=["wait"] * 9, codex=["wait"] * 9)
        self.assertIn("at work: ", out := self.loom("treadle", "--step"))
        self.assertRegex(out, r"(?s)implementer of (plan|infra):.*implementer of (plan|infra):")       # neither has ended yet
        self.does()
        (self.ctl / "go").touch()
        self.sessions_over()
        self.assertIn("the run is over", self.steps())
        self.assertEqual((self.in_state(self.plan, "words/01"), self.in_state(self.infra, "edge/01")), ("INTEGRATED", "INTEGRATED"))
        self.assertIn("docs/a.md", sh("git ls-tree -r --name-only weave/words", self.plan))
        self.assertIn("stacks/edge/b.yml", sh("git ls-tree -r --name-only weave/edge", self.infra))

    def test_the_switch_does_not_make_a_terminal_the_managing_session(self):
        self.loom("bind", "--base-merge", "off", cwd=self.infra)
        self.assertEqual(list((self.infra / ".orchestrator/claims").glob("*.seat")), [])     # the script would wait 15 minutes for it

    def test_pausing_one_repo_does_not_end_the_run(self):
        self.env["CODEX_THREAD_ID"] = "t1"        # a Session of its own, whatever these tests were started from
        self.plan_in(self.plan, "words", "Strategy", "docs/a.md", verify="test -f docs/a.md")
        self.plan_in(self.infra, "edge", "Proxy", "stacks/edge/b.yml", verify="test -f stacks/edge/b.yml")
        self.loom("treadle", "--start", "now", "--yes")
        self.loom("tie", cwd=self.infra)
        for _ in range(4):
            out = self.step()
        self.assertIn("waiting for the pause of infra to end", out)
        self.assertEqual((self.in_state(self.plan, "words/01"), len(self.calls("implementer"))), ("INTEGRATED", 1))
        self.loom("rethread", "--resume", cwd=self.infra)
        self.assertIn("another Session manages infra", self.step())       # the one that just ended the pause
        self.loom("seat", "--leave", cwd=self.infra)
        self.assertIn("the run is over", self.steps())
        self.assertEqual(self.in_state(self.infra, "edge/01"), "INTEGRATED")

    def test_the_second_part_of_a_hub_task_waits_for_the_first_ones_merge(self):
        self.plan_in(self.plan, "words", "Strategy", "docs/a.md", verify="test -f docs/a.md")
        self.plan_in(self.infra, "edge", "Proxy", "stacks/edge/b.yml", verify="test -f stacks/edge/b.yml")
        self.loom("braid", "launch", "--title", "Launch", "--part", "plan=words", "--part", "infra=edge", "--after", "infra=plan")
        self.loom("treadle", "--start", "now", "--yes")
        out = self.steps()
        self.assertIn("nothing is left that the Queue script can do without you", out)
        self.assertEqual((self.in_state(self.plan, "words/01"), len(self.calls("implementer"))), ("INTEGRATED", 1))
        sh("git merge -q --no-edit weave/words", self.plan)          # the user merges the first part
        self.assertIn("the run is over", self.steps())
        self.assertEqual(self.in_state(self.infra, "edge/01"), "INTEGRATED")


class EnvironmentTests(QueueCase):
    def test_linked_t3_environments_are_listed_and_nothing_more(self):
        self.env["WEAVE_HOSTS"] = "t3"
        fake_bin(self.bin, "t3", f"""echo "$*" >> '{self.ctl}/t3'
case "$*" in "environment list --json") echo '[{{"id": "e1", "name": "studio"}}]';; *) exit 1;; esac""")
        self.assertIn("linked in T3 Code: studio. T3 has no command that starts work in one", self.loom("host"))
        self.assertNotRegex((self.ctl / "t3").read_text(), "thread start|link|add")


class CleanTests(QueueCase):
    def test_only_what_this_run_made_is_removed(self):
        body = f'''echo "$*" >> '{self.ctl}/docker'
case "$*" in
  "volume ls"*proj-auth-01) echo old; echo new;;
  "images"*proj-auth-01) echo img;;
  "volume inspect old"*) echo 2020-01-01T00:00:00Z;;
  *inspect*) echo 2099-01-01T00:00:00.123456789Z;;
esac'''
        fake_bin(self.bin, "docker", body)
        with mock.patch.dict(os.environ, self.env):
            out = Q.clean(self.lm(), ["proj-auth-01"], "2026-12-27T00:00:00Z")
        self.assertEqual(out, ["removed 1 test volume of proj-auth-01", "removed 1 test image of proj-auth-01"])
        gone = [x for x in (self.ctl / "docker").read_text().splitlines() if " rm " in x]
        self.assertEqual(gone, ["volume rm new", "image rm img"])


class BesideTests(QueueCase):
    def test_a_second_build_needs_a_map_that_shows_no_shared_service(self):
        self.plan("Login form", "Footer")
        lm = self.lm()
        lm.ticket("auth/01").set_field("State", "IN_PROGRESS")
        t = lm.ticket("auth/02")
        comps = {"components": [{"name": "Login", "paths": ["src/login_form.py"]}, {"name": "Foot", "paths": ["src/footer.py"]}]}
        uses = lambda *names: {"services": [{"name": "Stripe", "uses": [{"component": n} for n in names]}]}  # noqa: E731
        for data, want in ((None, "without a Weave map"), (uses("Login", "Foot"), "also uses Stripe"), (uses("Login"), "")):
            with mock.patch.object(type(lm), "lens_data", return_value=data), mock.patch.object(type(lm), "map_state", return_value=comps):
                why = Q.beside(lm, t)
            self.assertEqual(bool(why), bool(want), why)
            self.assertIn(want, why)


class LaunchTests(unittest.TestCase):
    def test_a_limit_is_read_from_when_it_was_said(self):
        with tempfile.TemporaryDirectory() as d:
            log, at = Path(d) / "s.log", time.time() - 86400
            log.write_text(json.dumps({"type": "result", "is_error": True, "result": "You've hit your session limit \u00b7 resets "
                                       + time.strftime("%I:%M%p", time.localtime(at + 600)).lower().lstrip("0")}) + "\n")
            os.utime(log, (at, at))
            hit, _, _ = Q.ended({"ref": str(log.with_suffix(".exit"))})
        self.assertLess(hit[1], time.time())

    def test_a_session_that_ends_during_a_step_starts_the_next_one_after_it(self):
        with tempfile.TemporaryDirectory() as d:
            home, held, freed, kicks = Path(d), threading.Event(), [], []

            def a_step():
                with Q.alone() as mine:
                    self.assertTrue(mine)
                    held.set()
                    time.sleep(1)
                    freed.append(bool(kicks))

            with mock.patch.object(Q, "home", lambda: home), mock.patch.object(system, "timer_there", lambda: True), \
                    mock.patch.object(system, "timer_start", lambda: kicks.append(1)):
                t = threading.Thread(target=a_step)
                t.start()
                held.wait(5)
                Q.kick()
                t.join()
            self.assertEqual(freed, [False])         # not while the step was at work: the scheduler would have ignored it
            self.assertEqual(len(kicks), 1)

    def test_a_process_is_known_again_from_a_shell_in_another_language(self):
        seen = set()
        for lang in ("C", "de_DE.UTF-8", "en_GB.UTF-8"):
            with mock.patch.dict(os.environ, {"LC_ALL": lang, "LANG": lang}):
                seen.add(system.born(os.getpid()))
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen.pop())

    def test_every_known_harness_keeps_its_safety_checks(self):
        for n in H.UNATTENDED:
            argv, _ = H.headless_argv(n, n, "m", Path("/wt"), Path("/b.md"), "/r/.git")
            self.assertNotRegex(" ".join(argv), r"dangerous|bypass|yolo|always-approve")
        with self.assertRaises(H.HarnessError):
            H.headless_argv("cursor", "cursor", "m", Path("/wt"), Path("/b.md"), "")


if __name__ == "__main__":
    unittest.main()
