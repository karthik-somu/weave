"""v0.31: work on other computers through weave's own Helper (ADR-0043).

Two homes on one computer play the main computer and the other one, with a real shared folder, real git and real signatures
between them. `t3`, `orca`, `hc`, `gh`, the Harnesses and this computer's scheduler are small scripts, and no model runs.
What only two real computers show is in docs/proposals/v0-31-tested.md. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from quick import RUN_LOOM, bin_of, home, slash
from test_harness import fake_bin
from test_loom import L, sh
from test_treadle import QueueCase, fake_scheduler

import harness as H  # noqa: E402  (test_loom put the scripts folder on sys.path)
import guard as G  # noqa: E402
import helper  # noqa: E402
import install  # noqa: E402
import machines as MA  # noqa: E402
import mail  # noqa: E402
import outpost  # noqa: E402
import shown  # noqa: E402
import system  # noqa: E402

# Stands for T3 Code, Orca and herdr's `hc`: it runs the stand-in Harness on the brief it is given, then says that it ended.
APP = r'''
import json, os, subprocess, sys, uuid
from pathlib import Path
ctl, app, argv = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
for f in (sys.stdin, sys.stdout):
    f.reconfigure(encoding="utf-8")
if (ctl / f"{app}-closed").exists():
    sys.exit("No running T3 Code server")
with open(ctl / "apps", "a") as f:
    f.write(json.dumps({"app": app, "argv": argv, "cwd": os.getcwd()}) + "\n")
def work(brief, wt):
    ref = uuid.uuid4().hex
    p = subprocess.Popen([sys.executable, str(ctl / "agent.py"), str(ctl), app], cwd=wt, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    p.stdin.write(brief.encode()); p.stdin.close()
    (ctl / f"pid-{ref}").write_text(str(p.pid))
    if not (ctl / "slow").exists():
        p.wait()
        (ctl / f"over-{ref}").touch()
    return ref
over = lambda ref: (ctl / f"over-{ref}").exists() or (ctl / "go").exists()
v = argv[:2]
if app == "t3":
    if v == ["thread", "start"]:
        print(json.dumps({"threadId": work(sys.stdin.read(), argv[-2])}))
    elif v == ["thread", "show"]:
        print(json.dumps({"thread": {"status": "completed" if over(argv[2]) else "running"}}))
    else:
        print("{}")
elif app == "orca":
    at = lambda k: argv[argv.index(k) + 1]
    if v == ["agent", "launch"]:
        print(json.dumps({"result": {"outcome": {"kind": "structured", "sessionId": work(at("--prompt"), at("--worktree").removeprefix("path:"))}}}))
    elif v == ["agent", "show"]:
        print(json.dumps({"result": {"places": [{"state": "idle" if over(argv[2]) else "working"}]}}))
    elif v == ["worktree", "ps"]:
        root = Path.home() / ".weave/worktrees"
        print(json.dumps({"result": {"worktrees": [{"path": str(p)} for p in root.glob("*/*")]}}))
    else:
        print(json.dumps({"result": {"agents": [], "running": True, "runtime": {"reachable": True}, "app": {"running": True}}}))
else:
    f = ctl / "terminals.json"
    d = json.loads(f.read_text()) if f.exists() else {}
    if v[0] == "run":
        d[argv[argv.index("--name") + 1]] = {"cwd": argv[argv.index("--cwd") + 1]}
        print(json.dumps({"address": "t1"}))
    elif v[0] == "wait":
        print(json.dumps({"reason": "ready"}))
    elif v[0] == "send":
        d[argv[1]]["ref"] = work(argv[2], d[argv[1]]["cwd"])
        print("{}")
    elif v[0] == "get":
        ref = d.get(argv[1], {}).get("ref")
        print(json.dumps({"state": "finished", "exit_code": 0} if ref and over(ref) else {"state": "live", "agent": {"state": "working"}}))
    elif v[0] in ("kill", "rm"):
        d.pop(argv[1], None)
        print("{}")
    else:
        print("{}")
    f.write_text(json.dumps(d))
'''

TYPED = r'''
import builtins, json, sys
sys.path.insert(0, sys.argv[1])
import helper, loom, spool
answers = json.loads(sys.argv[2])
spool.terminal = lambda: True
builtins.input = lambda q="": (print(q), answers.pop(0))[1]
helper.ask_code = lambda: answers.pop(0)
sys.exit(loom.main(sys.argv[3:]))
'''


class Pair(QueueCase):
    """A main computer and a Helper called `box`, with `share` as the folder both see."""
    app = "t3"

    def setUp(self):
        super().setUp()
        self.far, self.share = self.base / "far home", self.base / "share"
        for d in (self.far, self.share):
            d.mkdir()
        (self.ctl / "app.py").write_text(APP)
        self.apps = self.base / "apps"
        self.apps.mkdir()
        for n in ("t3", "orca", "hc"):
            fake_bin(self.apps, n, f'exec "{sys.executable}" "{self.ctl}/app.py" "{self.ctl}" {n} "$@"')
        if system.NAME == "linux":
            fake_bin(self.apps, "orca-ide", f'exec "{sys.executable}" "{self.ctl}/app.py" "{self.ctl}" orca "$@"')
        self.env["WEAVE_WAIT_POLL"] = "0.05"
        self.far_env = {k: v for k, v in self.env.items() if not k.startswith("WEAVE_") and k not in ("CLAUDECODE", "ANTHROPIC_API_KEY", "T3CODE_HOME")}
        (self.far / ".t3/userdata").mkdir(parents=True, exist_ok=True)
        (self.far / ".t3/userdata/settings.json").write_text('{"defaultRuntimeMode": "auto"}')
        self.far_env.update(home(self.far), PATH=os.pathsep.join([str(self.apps), self.env["PATH"]]))

    # -- what each computer is told
    def typed(self, *args, answers=(), env=None, cwd=None, ok=True) -> str:
        """A command the user types in their own terminal."""
        r = subprocess.run([sys.executable, "-c", TYPED, str(Path(L.__file__).parent), json.dumps(list(answers)), *args], cwd=cwd or self.repo,
                           env=env or self.env, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def heddle(self, *args, ok=True) -> str:
        r = subprocess.run([sys.executable, str(RUN_LOOM), "heddle", *args], cwd=self.far, env=self.far_env, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def beat(self) -> str:
        """One step of the Helper, as its timer would start it, and the main computer looks again."""
        out = self.heddle("--step")
        self.look()
        return out

    def beats(self, most=8) -> str:
        """Steps until the Helper has nothing under way."""
        out = [self.beat()]
        while list((self.far / ".weave/helper/jobs").glob("*.json")) and len(out) < most:
            out.append(self.beat())
        return "".join(out)

    def look(self):
        for f in self.home.glob(".weave/outposts/*/state.json"):
            d = json.loads(f.read_text())
            f.write_text(json.dumps({**d, "read": 0}))

    def pair(self, go=True, through=None, join=None, app=None):
        out = self.typed("frame", "box", "--pair", "--through", through or f"folder:{self.share}")
        self.code = re.search(r"(?:[A-Z2-7]{4}-){6}[A-Z2-7]{4}", out)[0]
        app = app or self.app
        self.typed("heddle", "--join", join or str(self.share), *(["--app", app] if app else []), answers=[self.code, "y"], env=self.far_env, cwd=self.far)
        self.beat()
        self.loom("frame", "box")
        if system.WINDOWS:              # the tests run on a PC, which would take only Tickets chosen for it; WindowsTests has that
            p = self.repo / ".orchestrator/config.toml"
            p.write_text(re.sub(r'os = "windows".*\n', "", p.read_text()))
        if go:
            self.typed("frame", "box", "--go", answers=["y"])
            self.beat()
        return out

    def keys(self) -> mail.Keys:
        return mail.Keys(self.code)

    def box(self, which: str) -> Path:
        return self.share / "weave-mail" / self.keys().pair / which

    def put(self, name: str, data: bytes) -> None:
        self.box(mail.JOBS).mkdir(parents=True, exist_ok=True)
        (self.box(mail.JOBS) / name).write_bytes(data)

    def far_file(self, name: str) -> dict:
        return mail.load(self.far / ".weave/helper" / name)

    def results(self) -> list[dict]:
        return [self.keys().unseal(mail.RESULTS, f.name, f.read_bytes()) for f in sorted(self.box(mail.RESULTS).glob("result-*"))]


class CodeTests(unittest.TestCase):
    def test_a_code_shows_a_typing_mistake_and_never_says_which(self):
        code = mail.new_code()
        self.assertEqual(mail.read_code(code.lower().replace("-", " ")), code.replace("-", ""))
        wrong = ("A" if code[0] != "A" else "B") + code[1:]
        for bad in (wrong, code[:-1], ""):
            with self.assertRaises(mail.MailError) as e:
                mail.read_code(bad)
            self.assertNotIn(bad or "\0", str(e.exception))

    def test_a_message_counts_only_whole_in_its_place_and_from_the_pair(self):
        k = mail.Keys(mail.new_code())
        data = k.seal(mail.JOBS, "job-1", {"id": "1"})
        self.assertEqual(k.unseal(mail.JOBS, "job-1", data), {"id": "1"})
        d = json.loads(data)
        bad = [(mail.JOBS, "job-2", data), (mail.RESULTS, "job-1", data), (mail.JOBS, "job-1", data[:-4]), (mail.JOBS, "job-1", b"[]"), (mail.JOBS, "job-1", b"[" * 200_000),
               (mail.JOBS, "job-1", json.dumps({**d, "body": '{"id": "2"}'}).encode()), (mail.JOBS, "job-1", json.dumps({**d, "mac": None}).encode()),
               (mail.JOBS, "job-1", mail.Keys(mail.new_code()).seal(mail.JOBS, "job-1", {"id": "1"}))]
        for box, name, x in bad:
            with self.assertRaises(mail.Refused):
                k.unseal(box, name, x)


class Built(Pair):
    """A Ticket that the Helper has built, checked and sent back."""

    def build(self, *titles, **kw):
        self.plan(*(titles or ("Login form",)), **kw)
        self.loom("shuttle", "auth/01")
        out = self.beats()
        return out + self.loom("wait", "auth/01", "--timeout", "5")

    def session(self, tid="auth/01", role="implementer") -> dict:
        lm = self.lm()
        return L.session_of(lm, lm.ticket(tid), role)

    def runs_of(self, role="implementer") -> int:
        return len(self.calls(role))

    def finish(self, tid="auth/01") -> str:
        self.loom("inspect", tid)
        self.loom("inspect", tid, "--review", "pass")
        return self.loom("bind", tid)


class WorkTests(Built):
    def test_a_ticket_is_built_and_checked_there_and_merged_here(self):
        self.pair()
        self.plan("Login form")
        self.assertIn("\tbox (headless, default)", self.loom("shuttle", "--frontier"))
        self.assertIn("to the Helper on box", self.loom("shuttle", "auth/01"))
        said = self.beats()
        self.assertIn("started proj — auth/01 — Implementer in T3 Code", said)
        out = self.loom("wait", "auth/01", "--timeout", "5")
        self.assertIn("ready to be checked", out)
        s = next(json.loads(f.read_text()) for f in self.repo.rglob("sessions/*.json"))
        self.assertEqual([(c["cmd"], c["rc"], c["on"]) for c in s["checks"]], [("test -f src/login_form.py", 0, "box")])
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.assertIn("told its Helper to remove the worktree", self.loom("bind", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertTrue(list((self.far / ".weave/worktrees").glob("*/auth-01")))
        self.beat()
        self.assertFalse(list((self.far / ".weave/worktrees").glob("*/auth-01")))
        self.assertEqual([f.name for f in self.box(mail.JOBS).iterdir()], [])

    def test_orca_and_herdr_start_it_too(self):
        for app, title in (("orca", "Orca"), ("herdr", "herdr")):
            with self.subTest(app):
                if app == "herdr":
                    self.typed("heddle", "--app", "herdr", env=self.far_env, cwd=self.far)
                    self.ticket("auth", 2, "Session cookie")
                    self.loom("thread", "auth", "--approve")
                else:
                    self.app = app
                    self.pair()
                    self.plan("Login form")
                tid = "auth/01" if app == "orca" else "auth/02"
                self.loom("shuttle", tid)
                said, end = self.beats(), time.time() + 20
                while "sent the result" not in said and time.time() < end:       # herdr's launch waits in the background
                    time.sleep(0.2)
                    said += self.beats()
                self.assertIn(f"Implementer in {title}", said)
                self.assertIn("ready to be checked", self.loom("wait", tid, "--timeout", "5"))
                self.assertIn("INTEGRATED", self.finish(tid))

    def test_a_check_is_what_the_helper_measured_and_not_what_a_session_said(self):
        self.pair()
        self.does(**{"t3": ["wrong"]})              # it says DONE, and the file its Ticket asks for isn't there
        self.build()
        c = self.session()["checks"]
        self.assertEqual([(x["rc"], x["on"]) for x in c], [(1, "box")])
        self.assertIn("DONE", sh("cat .weave/handover.md 2>/dev/null || cat .orchestrator/features/auth/handovers/*/*", self.repo))
        self.assertIn("FAILED", self.loom("inspect", "auth/01"))

    def test_a_failed_check_there_fails_it_here_too(self):
        """The main computer runs every check again; one that passes only here isn't enough."""
        self.pair()
        self.ticket("auth", 1, "Login form", verify='test -f src/login_form.py && test "$(basename "$HOME")" = home')
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        out = self.loom("inspect", "auth/01")
        self.assertIn("FAILED", out)
        self.assertEqual([(c["rc"], c.get("on")) for c in L.Loom.round(self.lm(), self.lm().ticket("auth/01"))["machine"]["checks"]], [(0, None), (1, "box")])

    def test_two_finished_tickets_are_merged_one_after_the_other(self):
        subprocess.run([sys.executable, str(RUN_LOOM), "limits", "--sessions", "1"], cwd=self.far, env=self.far_env, check=True, capture_output=True)
        self.pair()
        self.ticket("auth", 1, "Login form")
        self.ticket("auth", 2, "Session cookie")
        self.loom("thread", "auth", "--approve")
        self.assertEqual([x.split("\t")[-1].split(" ")[0] for x in self.loom("shuttle", "--frontier").splitlines() if x.startswith("auth/")], ["box", "main"])
        self.loom("shuttle", "auth/01")
        self.cap_main(0)
        self.assertIn("box is at its cap (1)", self.loom("shuttle", "auth/02", ok=False))
        self.beats()
        self.loom("collect")
        self.loom("shuttle", "auth/02")
        self.beats()
        self.loom("collect")
        for t in ("auth/01", "auth/02"):
            self.loom("inspect", t)
            self.loom("inspect", t, "--review", "pass")
        self.set_config('suite = ["true"]', 'suite = ["ls src >> ../../suite.log"]')
        self.loom("bind", "auth/01")
        self.loom("bind", "auth/02")
        logs = [f for f in self.base.rglob("suite.log")]
        self.assertEqual(logs[0].read_text().split(), ["login_form.py", "login_form.py", "session_cookie.py"])     # each with what was merged before it

    def cap_main(self, n) -> None:
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text() + f"\n[machine.main]\ncap = {n}\n")

    def test_the_newest_work_is_brought_in_before_the_checks(self):
        self.pair()
        self.ticket("auth", 1, "Login form", owns="src/login_form.py, note.txt")
        self.ticket("auth", 2, "Session cookie", owns="src/session_cookie.py, other.txt")
        self.loom("thread", "auth", "--approve")
        (self.ctl / "slow").touch()
        self.loom("shuttle", "auth/01")
        self.beat()
        self.loom("shuttle", "auth/02", "--no-launch")
        self.implement("auth/02", {"src/session_cookie.py": "x = 1\n"})
        self.finish("auth/02")                       # merged while the Helper's Session is at work
        (self.ctl / "go").touch()
        time.sleep(0.5)
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        self.assertTrue((self.wt("auth/01") / "src/session_cookie.py").exists())
        self.assertIn("weave: weave/auth into", sh("git log --oneline -3", self.wt("auth/01")))
        self.assertIn("INTEGRATED", self.finish("auth/01"))

    def test_a_conflict_gets_one_more_session_there(self):
        self.pair()
        for n, x in ((1, "Login form"), (2, "Session cookie")):
            self.ticket("auth", n, x, owns="src/login_form.py, src/session_cookie.py", blocked="None")
        self.loom("thread", "auth", "--approve")
        (self.ctl / "slow").touch()
        self.loom("shuttle", "auth/01")
        self.beat()
        wt = self.wt("auth/01").with_name("auth-02")
        sh(f'git worktree add -q "{wt}" -b other weave/auth && cd "{wt}" && mkdir -p src && echo "other = 1" > src/login_form.py && git add -A && git commit -qm other', self.repo)
        sh("git branch -f weave/auth other", self.repo)
        lm = self.lm()
        with mock.patch.dict(os.environ, self.env):
            outpost.send_latest(lm, L, lm.ticket("auth/02"))
        (self.ctl / "go").touch()
        time.sleep(0.5)
        self.does(**{"auth/01 implementer": ["fix"]})
        said = self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        self.assertEqual(self.runs_of(), 2, said)
        fix = self.calls("implementer")[1]["text"]
        self.assertIn("You resolve a merge conflict for Ticket auth/01", fix)
        self.assertIn("src/login_form.py", fix)
        self.assertIn("other = 1", (self.wt("auth/01") / "src/login_form.py").read_text())
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")

    def test_files_git_ignores_come_from_the_keep_folder_there(self):
        sh("echo local.cfg >> .gitignore && git add -A && git commit -qm ignore", self.repo)
        self.pair()
        keep = next((self.far / ".weave/keep").iterdir())
        (keep / "local.cfg").write_text("port = 1\n")
        self.ticket("auth", 1, "Login form", verify="test -f src/login_form.py && grep -q port local.cfg || test -d /nowhere")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        self.assertEqual([c["rc"] for c in self.session()["checks"]], [0])
        self.assertFalse((self.wt("auth/01") / "local.cfg").exists())

    def test_a_session_that_ends_without_a_note_is_paused(self):
        self.pair()
        self.does(t3=["silent"])
        out = self.build()
        self.assertIn("Look at it in its app", out)             # the user may go on with it there
        f = next((self.far / ".weave/helper/jobs").glob("*.json"))
        f.write_text(json.dumps({**json.loads(f.read_text()), "still": time.time() - helper.STOPPED - 1}))
        self.beats()
        self.assertIn("stopped without finishing", self.loom("wait", "auth/01", "--timeout", "5"))
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")
        self.does()
        self.loom("shuttle", "auth/01")              # it may go there again, in the same worktree
        self.beats()
        self.assertIn("ready to be checked", self.loom("wait", "auth/01", "--timeout", "5"))

    def test_an_app_that_is_closed_is_waited_for(self):
        self.pair()
        (self.ctl / "t3-closed").touch()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        self.beat()
        self.beat()
        lm = self.lm()
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(L.live_session(lm, lm.ticket("auth/01")), ("implementer", "working", "T3 Code isn't open on box"))
        (self.ctl / "t3-closed").unlink()
        self.beats()
        self.assertIn("ready to be checked", self.loom("wait", "auth/01", "--timeout", "5"))


class ObeyTests(Built):
    """The Helper takes work from its own main computer only, and only what the user approved."""

    def test_a_job_somebody_else_put_there_is_refused(self):
        self.pair()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        job = next(self.box(mail.JOBS).glob("job-*"))
        good, body = job.read_bytes(), json.loads(json.loads(job.read_bytes())["body"])
        job.unlink()
        other, evil = mail.Keys(mail.new_code()), "0" * 20
        self.put("job-" + evil, other.seal(mail.JOBS, "job-" + evil, {**body, "id": evil}))       # another pair's key
        self.put("job-" + "1" * 20, good)                                                         # a real one under another name
        d = json.loads(good)
        self.put("job-" + "2" * 20, json.dumps({**d, "body": json.dumps({**body, "id": "2" * 20, "brief": "do harm"})}).encode())
        self.put("job-" + "3" * 20, b"not json")
        out = self.beats(2)
        self.assertEqual(out.count("isn't signed by the computer this one is paired with"), 4, out)
        self.assertEqual((self.runs_of(), list((self.far / ".weave/helper/jobs").glob("*"))), (0, []))
        self.assertIn("it refused job-" + evil, self.loom("frame", "box"))
        self.put(job.name, good)                     # and the real one still counts
        self.beats()
        self.assertEqual(self.runs_of(), 1)

    def test_a_result_somebody_else_put_there_is_refused_here(self):
        self.pair()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        self.beat()
        job = self.session()["ref"]
        (self.box(mail.RESULTS) / f"result-{job}").write_bytes(mail.Keys(mail.new_code()).seal(mail.RESULTS, f"result-{job}", {"note": "DONE", "final": True}))
        self.assertIn("isn't signed", self.loom("collect") + self.loom("collect", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")

    def test_the_same_job_twice_starts_one_session(self):
        self.pair()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        job = next(self.box(mail.JOBS).glob("job-*"))
        data = job.read_bytes()
        self.beats()
        for _ in range(2):
            self.put(job.name, data)
            self.beats()
        self.assertEqual(self.runs_of(), 1)
        self.assertFalse(job.exists())

    def test_a_crash_while_a_session_starts_never_starts_a_second(self):
        self.pair()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        self.beat()
        f = next((self.far / ".weave/helper/jobs").glob("*.json"))
        f.write_text(json.dumps({**json.loads(f.read_text()), "phase": "starting", "ref": ""}))      # as it stood when the power went
        self.beats()
        self.assertEqual(self.runs_of(), 1)
        self.assertIn("paused", self.loom("wait", "auth/01", "--timeout", "5"))
        self.assertIn("one may be running there", sh("cat .orchestrator/features/auth/checkpoints/*/*", self.repo))

    def signed(self, kind: str, at=None, **body) -> str:
        job = mail.job_id()
        self.put(f"job-{job}", self.keys().seal(mail.JOBS, f"job-{job}", {"id": job, "kind": kind, "at": at or time.time(), **body}))
        return job

    def test_a_command_nobody_approved_isnt_run(self):
        self.pair()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        name = next(self.box(mail.JOBS).glob("job-*")).name
        body = self.keys().unseal(mail.JOBS, name, (self.box(mail.JOBS) / name).read_bytes())
        (self.box(mail.JOBS) / name).unlink()
        mark = self.base / "ran"
        self.signed("session", **{k: v for k, v in body.items() if k not in ("id", "at", "kind")} | {"checks": [f'touch "{slash(mark)}"']})
        self.signed("check", project=body["project"], ticket="auth/01", ticket_text=body["ticket_text"], cmds=[f'touch "{slash(mark)}"'], ref=body["ref"],
                    worktree="auth-01", commits=body["commits"])
        self.beats()
        self.assertEqual([("isn't a command that was approved" in r["error"], r.get("checks")) for r in self.results()], [(True, None)] * 2)
        self.assertEqual((self.runs_of(), mark.exists()), (0, False))

    def test_commands_that_changed_need_a_new_yes(self):
        self.pair()
        self.plan("Login form")
        self.set_config('suite = ["true"]', 'suite = ["true", "echo new"]')
        self.assertIn("box may not run `echo new`: it changed since you approved it", self.loom("pattern") + self.place_line())
        self.assertIn("\tmain", self.loom("shuttle", "--frontier"))
        self.typed("frame", "box", "--go", answers=["y"])
        self.beat()
        self.assertIn("\tbox", self.loom("shuttle", "--frontier"))

    def place_line(self) -> str:
        lm = self.lm()
        with mock.patch.dict(os.environ, self.env):
            return "; ".join(lm.place(lm.ticket("auth/01"), "implementer").skipped)

    def test_nothing_happens_once_it_is_off(self):
        self.pair()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        self.assertIn("Off", self.heddle("--off"))
        with mock.patch.dict(os.environ, self.far_env, clear=True):
            self.assertFalse(system.timer_there("helper"))
        out = self.beats(3)
        self.assertEqual((out, self.runs_of(), len(list(self.box(mail.JOBS).glob("job-*")))), ("", 0, 1))
        self.typed("heddle", "--on", env=self.far_env, cwd=self.far)
        self.beats()
        self.assertEqual(self.runs_of(), 1)

    def test_a_timer_the_system_dropped_is_shown(self):
        self.pair()
        fake_scheduler(bin_of(self.far_env), self.far)
        with mock.patch.dict(os.environ, self.far_env, clear=True):
            self.assertEqual(system.timer_state("helper"), "stopped")
        self.assertIn("timer: installed but not running, so nothing starts by itself. To start it: weave computers this on", self.heddle())
        self.typed("heddle", "--on", env=self.far_env, cwd=self.far)
        self.assertIn("timer: running, every minute", self.heddle())

    def test_a_step_at_work_stops_when_it_is_turned_off(self):
        mark = self.base / "ran"
        cmds = ["touch ../../../started; sleep 3", f'touch "{slash(mark)}"']
        self.set_config('suite = ["true"]', f"suite = {json.dumps(cmds)}")
        self.pair()
        head = sh("git rev-parse HEAD", self.repo).strip()
        project = MA.clone_name(self.repo.resolve())
        self.signed("check", project=project, cmds=cmds, ref="refs/weave/check/x", worktree="x", commits=mail.pack_for(self.repo, {"refs/weave/check/x": head}, []))
        p = subprocess.Popen([sys.executable, str(RUN_LOOM), "heddle", "--step"], cwd=self.far, env=self.far_env, stdout=subprocess.DEVNULL)
        end = time.time() + 20
        while time.time() < end and not (self.far / ".weave/started").exists():
            time.sleep(0.05)
        self.heddle("--off")
        self.assertEqual(p.wait(30), 0)
        self.assertEqual((mark.exists(), self.results()), (False, []))
        self.typed("heddle", "--on", env=self.far_env, cwd=self.far)
        self.beat()                                  # what it left is done then
        self.assertEqual((mark.exists(), len(self.results())), (True, 1))

    def test_a_name_that_leaves_its_folder_is_refused(self):
        self.pair()
        for bad in ("../../x", "/tmp/x", "a/b", ".git", ""):
            self.signed("clean", project="x", worktree=bad)
        self.assertEqual(self.beat().count("its worktree can't be a name here"), 5)

    def test_the_main_computer_turns_it_off_and_cant_turn_it_on(self):
        self.pair()
        self.loom("frame", "box", "--off")
        self.assertIn("turned this Helper off", self.beat())
        self.assertTrue(self.far_file("pair.json")["off"])
        self.assertIn("turned off", self.loom("frame", "box", ok=False))
        self.loom("frame", "box", "--on")
        self.assertIn("is turned off (`weave computers this on` there)", self.loom("frame", "box", ok=False))
        self.plan("Login form")
        self.assertIn("\tmain", self.loom("shuttle", "--frontier"))

    def test_a_file_made_to_break_it_stops_nothing(self):
        self.pair()
        self.plan("Login form")
        self.put("job-aaa", b"[" * 200_000)
        (self.box(mail.RESULTS) / mail.STATE).write_bytes(b"[" * 200_000)
        self.look()
        self.loom("pattern")
        self.assertIn("refused job-aaa", self.beat())
        self.loom("shuttle", "auth/01")
        self.beats()
        self.assertIn("ready to be checked", self.loom("wait", "auth/01", "--timeout", "5"))

    def test_the_users_on_beats_an_off_that_was_sent_before_it(self):
        self.pair()
        self.loom("frame", "box", "--off")
        self.heddle("--off")
        self.typed("heddle", "--on", env=self.far_env, cwd=self.far)
        self.assertNotIn("turned this Helper off", self.beat())
        self.assertFalse(self.far_file("pair.json")["off"])

    def test_an_off_that_comes_while_a_step_is_at_work_stops_its_next_command(self):
        api = mock.Mock(LOOM_VERSION="0")
        mark = self.base / "ran"
        self.pair()
        with mock.patch.dict(os.environ, self.far_env, clear=True):
            s = helper.Step(api, mail.load(helper.pair_file()))
            name = next(iter(s.projects))
            s.projects[name]["setup"] = [["one", f'touch "{slash(mark)}"']]
            helper.switch(False, dict(s.p))
            with self.assertRaises(helper.Off):
                s.worktree({"project": name}, "x", "main")
            with self.assertRaises(helper.Off):
                s.advance({"phase": "finishing"})
        self.assertFalse(mark.exists())

    def test_weave_isnt_replaced_under_a_job(self):
        self.pair()
        self.plan("Login form")
        with mock.patch.dict(os.environ, self.far_env, clear=True):
            install.refuse_if_busy("updated")
            (self.ctl / "slow").touch()
            self.loom("shuttle", "auth/01")
            self.beat()
            with self.assertRaisesRegex(install.InstallError, "Helper has a job for your main computer"):
                install.refuse_if_busy("removed")
            self.heddle("--off")
            install.refuse_if_busy("removed")
        (self.ctl / "go").touch()

    def test_an_old_job_is_refused(self):
        self.pair()
        self.signed("clean", at=time.time() - 8 * 86400, project="x", worktree="y")
        self.signed("clean", at=time.time() + 2 * 86400, project="x", worktree="y")
        self.assertEqual(self.beat().count("too far from this computer's clock"), 2)

    def test_an_agent_cant_pair_or_approve_and_a_wrong_code_pairs_nothing(self):
        self.assertIn("in your own terminal", self.loom("frame", "box", "--pair", "--through", f"folder:{self.share}", ok=False))
        self.assertIn("in your own terminal", self.heddle("--join", str(self.share), ok=False))
        self.typed("frame", "box", "--pair", "--through", f"folder:{self.share}")
        out = self.typed("heddle", "--join", str(self.share), answers=[mail.new_code(), "y"], env=self.far_env, cwd=self.far, ok=False)
        self.assertIn("nothing from your main computer", out)
        self.assertFalse((self.far / ".weave/helper/pair.json").exists())
        self.pair_again()
        self.assertIn("in your own terminal", self.loom("frame", "box", "--go", ok=False))
        self.assertIn("in your own terminal", self.heddle("--leave", ok=False))

    def pair_again(self):
        out = self.typed("frame", "box", "--pair", "--through", f"folder:{self.share}", answers=["y"])
        self.code = re.search(r"(?:[A-Z2-7]{4}-){6}[A-Z2-7]{4}", out)[0]
        self.typed("heddle", "--join", str(self.share), answers=[self.code, "y"], env=self.far_env, cwd=self.far)
        self.beat()

    def test_it_works_for_one_main_computer_and_leaves_on_the_users_word(self):
        self.pair(go=False)
        self.assertIn("already works for", self.typed("heddle", "--join", str(self.share), answers=[self.code, "y"], env=self.far_env, cwd=self.far, ok=False))
        self.typed("heddle", "--leave", env=self.far_env, cwd=self.far)
        self.assertIn("is no Helper", self.heddle())
        self.assertEqual(self.beat(), "")

    def test_the_code_is_in_no_file_of_the_project_and_only_the_user_reads_it(self):
        self.pair()
        self.plan("Login form")
        self.build_more()
        raw = self.code.replace("-", "")
        for top in (self.repo, self.share):
            for f in top.rglob("*"):
                if f.is_file():
                    self.assertNotIn(raw.encode(), f.read_bytes().replace(b"-", b""), f)
        if not system.WINDOWS:
            for f in (self.home / ".weave/paired.json", self.far / ".weave/helper/pair.json"):
                self.assertEqual(f.stat().st_mode & 0o077, 0)

    def build_more(self):
        self.loom("shuttle", "auth/01")
        self.beats()


class SecretTests(Built):
    def everything_sent(self) -> bytes:
        """What went through the folder, opened as far as anyone could: each message, its files, and the names in its commits."""
        out = []
        for data in self.sent:
            body = json.loads(json.loads(data)["body"])
            out.append(data)
            out += [base64.b64decode(x) for x in (body.get("files") or {}).values() if isinstance(x, str)] if isinstance(body.get("files"), dict) else []
        return b"\n".join(out)

    def watch(self):
        """Keep a copy of every message: the Helper deletes the ones it took."""
        self.sent, real = [], self.beat

        def beat():
            self.sent += [f.read_bytes() for f in self.share.rglob("*") if f.is_file()]
            out = real()
            self.sent += [f.read_bytes() for f in self.share.rglob("*") if f.is_file()]
            return out
        self.beat = beat

    def test_no_secret_is_in_any_job_or_result(self):
        self.watch()
        sh("echo .env >> .gitignore && git add -A && git commit -qm ignore && echo 'API_TOKEN=hunter2-zebra-9f8e7d' > .env", self.repo)
        self.pair()
        keep = next((self.far / ".weave/keep").iterdir())
        (keep / ".env").write_text("API_TOKEN=far-secret-77aa88bb\n")
        self.ticket("auth", 1, "Login form", verify="cat .env; test -f src/login_form.py")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        self.assertIn("[redacted: API_TOKEN]", self.session()["checks"][0]["tail"])
        everything = self.everything_sent()
        self.assertNotIn(b"hunter2", everything)
        self.assertNotIn(b"far-secret", everything)

    def test_a_project_that_tracks_an_env_file_never_goes(self):
        sh("echo A=1 > .env && git add -f .env && git commit -qm env && git rm -q --cached .env && git commit -qm gone", self.repo)
        self.pair(go=False)
        before = set(self.box(mail.JOBS).iterdir())
        self.assertIn("git tracks .env or did in the past", self.typed("frame", "box", "--go", answers=["y"], ok=False))
        self.assertEqual(set(self.box(mail.JOBS).iterdir()), before)

    def test_an_env_file_is_found_under_every_name_it_had(self):
        for i, then in enumerate(("git mv .env .env.example && echo KEY= > .env.example", "cp .env notes.txt && git rm -q .env")):
            with self.subTest(then):
                repo = self.base / f"r{i}"
                repo.mkdir()
                sh("git init -q -b main . && git config user.email a@b.invalid && git config user.name a && echo KEY=real > .env && git add -A && git commit -qm one "
                   f"&& {then} && git add -A && git commit -qm two", repo)
                self.assertEqual(helper.secrets_in(repo, ["main"], []), [".env"])
        sh("git checkout -q -b side HEAD~1 && echo x > x && git add -A && git commit -qm x && git checkout -q main && git merge -q --no-commit side "
           "&& echo K=1 > in-merge.env && git add -A && git commit -qm merged", repo)
        self.assertEqual(helper.secrets_in(repo, ["main"], [sh("git rev-parse main~1", repo).strip(), sh("git rev-parse side", repo).strip()]), ["in-merge.env"])

    def test_a_command_with_a_secret_in_it_never_goes(self):
        sh("echo .env >> .gitignore && git add -A && git commit -qm ignore && echo 'API_TOKEN=hunter2-zebra-9f8e7d' > .env", self.repo)
        self.pair()
        self.ticket("auth", 1, "Login form", verify="test hunter2-zebra-9f8e7d")
        self.loom("thread", "auth", "--approve")
        self.assertIn("has a secret in it, so it never goes to box", self.loom("shuttle", "auth/01", ok=False))
        self.assertEqual(list(self.box(mail.JOBS).glob("job-*")), [])

    def test_a_file_the_user_said_is_no_secret_comes_back_too(self):
        sh("echo test > ca.pem && git add -A && git commit -qm key", self.repo)
        self.pair(go=False)
        self.typed("frame", "box", "--go", answers=["y", "y"])
        self.beat()
        self.plan("Login form")
        (self.ctl / "slow").touch()
        self.loom("shuttle", "auth/01")
        self.beat()
        time.sleep(0.5)
        sh("echo newer > ca.pem && git commit -qam 'new test key'", next((self.far / ".weave/worktrees").glob("*/auth-01")))
        (self.ctl / "go").touch()
        self.beats()
        self.assertIn("ready to be checked", self.loom("wait", "auth/01", "--timeout", "5"))

    def test_a_key_goes_only_when_the_user_says_it_is_no_secret(self):
        sh("echo test > ca.pem && git add -A && git commit -qm key", self.repo)
        self.pair(go=False)
        self.assertIn("nothing was sent", self.typed("frame", "box", "--go", answers=["n"]))
        self.assertIn("sent", self.typed("frame", "box", "--go", answers=["y", "y"]))

    def test_an_env_file_a_session_committed_stays_there(self):
        self.watch()
        self.pair()
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        (self.ctl / "slow").touch()
        self.beat()
        wt = next((self.far / ".weave/worktrees").glob("*/auth-01"))
        time.sleep(0.5)
        sh("echo TOKEN=committed-by-mistake-1 > .env && git add -f .env && git commit -qm oops && git rm -q .env && git commit -qm 'take it out'", wt)
        (self.ctl / "go").touch()
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        self.assertIn("its commits hold .env", sh("cat .orchestrator/features/auth/checkpoints/*/*", self.repo))
        self.assertNotIn(b"committed-by-mistake", self.everything_sent())
        self.assertNotIn("commits", self.last_result())

    def last_result(self) -> dict:
        return json.loads(sorted(self.home.glob(".weave/outposts/*/result-*.json"), key=lambda f: f.stat().st_mtime)[-1].read_text())


class AwayTests(Built):
    """A computer that goes offline keeps its Ticket."""

    def gone(self, hours: float):
        """As if it had last been heard of that long ago, on both sides."""
        name = mail.STATE
        f = self.box(mail.RESULTS) / name
        body = self.keys().unseal(mail.RESULTS, name, f.read_bytes())
        body["at"] = time.time() - 3600 * hours
        f.write_bytes(self.keys().seal(mail.RESULTS, name, body))
        for c in self.home.glob(".weave/outposts/*/state.json"):
            c.write_text(json.dumps({**json.loads(c.read_text()), "at": body["at"], "read": 0}))
        for s in self.repo.rglob("sessions/*.json"):
            d = json.loads(s.read_text())
            s.write_text(json.dumps({**d, "dispatched": L.iso(L.dt.datetime.fromtimestamp(body["at"], L.dt.timezone.utc))}))
        self.set_config("session_timeout = 240", "session_timeout = 1")       # never a reason to give it up

    def setUp(self):
        super().setUp()
        self.pair()
        self.plan("Login form", "Session cookie")
        (self.ctl / "slow").touch()
        self.loom("shuttle", "auth/01")
        self.beat()

    def test_it_keeps_its_ticket_and_others_go_on(self):
        self.gone(1.5)
        self.assertNotIn("Parked", self.loom("rethread"))
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")
        self.assertIn("auth/02", self.loom("shuttle", "--frontier"))
        self.assertIn("doesn't start a second one", self.loom("shuttle", "auth/01", "--force", ok=False))

    def test_it_is_parked_after_two_hours_and_goes_on_when_it_is_back(self):
        self.gone(2.1)
        out = self.loom("rethread")
        self.assertIn("auth/01 is waiting for your answer: box was last heard of at", out)
        self.assertEqual(self.state("auth/01")["state"], "BLOCKED")
        for args in (("shuttle", "auth/01"), ("shuttle", "auth/01", "--force"), ("snag", "auth/01", "--clear")):
            self.loom(*args, ok=False)
        self.assertIn("goes on by itself once that is back", self.loom("snag", "auth/01", "--answer", "-", stdin="go ahead", ok=False))
        self.assertEqual(self.runs_of(), 1)
        (self.ctl / "go").touch()
        time.sleep(0.3)
        self.beats()
        self.assertIn("box is back", self.loom("rethread"))
        self.loom("collect")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")
        self.assertEqual(self.runs_of(), 1)

    def test_only_the_users_yes_starts_it_elsewhere_and_the_old_result_no_longer_counts(self):
        self.gone(3)
        self.loom("rethread")
        self.assertIn("no longer counts", self.loom("snag", "auth/01", "--answer", "-", stdin="elsewhere\n"))
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")
        self.assertIn("auth/01", self.loom("shuttle", "--frontier"))
        self.assertIn("\tmain", next(x for x in self.loom("shuttle", "--frontier").splitlines() if x.startswith("auth/01")))
        (self.ctl / "go").touch()
        self.assertIn("dropped", self.beats())
        self.assertEqual(self.loom("collect").strip(), "nothing to collect")
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")

    def test_a_job_it_hasnt_looked_for_yet_isnt_lost(self):
        """It says every minute that it is there, also while a long check keeps it from looking for jobs."""
        s = {"ref": "0" * 20, "dispatched": L.iso(L.dt.datetime.now(L.dt.timezone.utc) - L.dt.timedelta(hours=1))}
        with mock.patch.dict(os.environ, self.env):
            lm = self.lm()
            m = lm.machines["box"]
            for received, want in ((time.time() - 3601, "working"), (time.time() - 3000, "working"), (time.time(), "lost")):
                with mock.patch.object(m.post, "state", lambda fresh=False, r=received: {"at": time.time(), "received": r, "jobs": {}}):
                    self.assertEqual(m.post.session(s, lm.repo_of(lm.ticket("auth/01")))[0], want)

    def test_what_couldnt_be_cleaned_up_is_said(self):
        (self.ctl / "go").touch()
        time.sleep(0.5)
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        (next((self.far / ".weave/worktrees").glob("*/auth-01")) / "mine.txt").write_text("x")
        self.finish()
        self.beats()
        self.assertIn("couldn't clean up after auth-01", self.loom("frame", "box"))

    def test_a_line_that_is_down_loses_no_result(self):
        self.share.rename(self.base / "unplugged")
        (self.ctl / "go").touch()
        time.sleep(0.3)
        out = self.beats(3)
        self.assertIn("isn't there now", out)
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")
        (self.base / "unplugged").rename(self.share)
        self.beat()
        self.assertIn("ready to be checked", self.loom("wait", "auth/01", "--timeout", "5"))


class GitHubTests(Built):
    """Through hidden refs in the project's own private repo. A bare repo here plays GitHub, and `gh` is a small script."""

    def setUp(self):
        super().setUp()
        self.hub = self.base / "hub/me/proj.git"
        sh(f'git init -q --bare "{self.hub}"', self.base)
        (self.ctl / "visibility").write_text("PRIVATE")
        for d in (self.bin, self.apps):
            fake_bin(d, "gh", f"""case "$1 $2" in
"repo view") printf '{{"visibility": "%s"}}' "$(cat "{self.ctl}/visibility")";;
"pr create") echo "$@" >> "{self.ctl}/prs"; cat >> "{self.ctl}/prs"; echo https://github.com/me/proj/pull/7;;
*) exit 1;; esac""")
        n = int(self.env.get("GIT_CONFIG_COUNT", 0))
        here = f"url.{slash(self.hub.parent.parent)}/"
        more = {f"GIT_CONFIG_KEY_{n}": f"{here}.insteadOf", f"GIT_CONFIG_VALUE_{n}": "https://github.com/",
                f"GIT_CONFIG_KEY_{n + 1}": f"{here}.pushInsteadOf", f"GIT_CONFIG_VALUE_{n + 1}": "git@github.com:", "GIT_CONFIG_COUNT": str(n + 2)}
        self.env.update(more)
        self.far_env.update(more)
        sh("git remote add origin git@github.com:me/proj.git", self.repo)

    def refs(self) -> list[str]:
        return sh("git for-each-ref --format='%(refname)'", self.hub).split()

    def test_a_private_project_goes_through_it_and_leaves_nothing(self):
        self.pair(through="github", join="github:me/proj")
        self.assertIn("ready to be checked", self.build())
        self.finish()
        self.beats()
        self.assertEqual([r for r in self.refs() if not r.endswith(("/state", "/hello"))], [])

    def test_a_public_project_never_does(self):
        (self.ctl / "visibility").write_text("PUBLIC")
        out = self.typed("frame", "box", "--pair", "--through", "github", ok=False)
        self.assertIn("me/proj is public on GitHub, and a public project's jobs and results never go there", out)
        self.assertEqual((self.refs(), (self.home / ".weave/paired.json").exists()), ([], False))

    def test_github_is_asked_before_every_write(self):
        said = iter(["private", "internal", "private", "public"])
        g = mail.GitHub("a/b", "p", self.base / "g")
        with mock.patch.object(mail, "visibility", lambda slug: next(said)), mock.patch.object(g, "_git", lambda *a, stdin=None: b"x"):
            for good in (True, False, True, False):
                with self.subTest(good) if good else self.assertRaises(mail.MailError):
                    g.write("box", "name", b"x")
                self.assertEqual(g._private, good)

    def test_one_made_public_later_stops_there(self):
        self.pair(through="github", join="github:me/proj")
        self.plan("Login form", "Session cookie")
        self.loom("shuttle", "auth/01")
        self.beat()
        before = self.refs()
        (self.ctl / "visibility").write_text("PUBLIC")
        self.assertIn("never go there", self.beats(3))             # no result
        self.set_config("cap = 1", "cap = 9")
        for f in self.repo.rglob("claims/*.json"):
            f.unlink()
        self.lm().ticket("auth/01").set_field("State", "READY")
        self.assertIn("never go there", self.loom("shuttle", "auth/02", "--force"))     # and no job
        self.assertEqual(self.state("auth/02")["state"], "READY")
        self.assertLessEqual({r for r in self.refs()}, {*before})

    def test_its_pull_request_is_opened_there_in_a_run(self):
        self.pair(through="github", join="github:me/proj")
        self.cap()
        self.plan("Login form", "Session cookie", blocked={2: "01"})
        self.start()
        self.loom("treadle", "--step")
        self.beat()
        self.far_over()
        self.beats()
        out = self.loom("treadle", "--step")
        self.assertIn("pull request https://github.com/me/proj/pull/7", out)
        prs = (self.ctl / "prs").read_text()
        self.assertEqual(prs.count("pr create"), 1)
        self.assertIn("## What it must do", prs)
        self.assertIn("refs/heads/weave/auth-01", self.refs())

    def cap(self):
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text() + '\n[placement]\nimplementer = "box"\nreviewer = "box"\n')

    def far_over(self):
        end = time.time() + 30
        while time.time() < end and any(not f.with_suffix(".exit").exists() for f in (self.far / ".weave/helper/sessions").glob("*.log")):
            time.sleep(0.1)


class RunTests(GitHubTests):
    """An Unattended run gives a Helper work, which shows there in the app the run was started from."""
    test_a_private_project_goes_through_it_and_leaves_nothing = test_a_public_project_never_does = None
    test_github_is_asked_before_every_write = test_one_made_public_later_stops_there = test_its_pull_request_is_opened_there_in_a_run = None

    def test_it_shows_there_in_the_app_the_run_was_started_from(self):
        sh("git remote remove origin", self.repo)
        self.pair()
        self.cap()
        self.plan("Login form")
        self.env[H.HOSTS["t3"]["env"][0]] = "1"
        self.start()
        del self.env[H.HOSTS["t3"]["env"][0]]
        for on in (False, True):                # without weave's lock there: in the background, and it says why
            (self.far / ".claude").mkdir(exist_ok=True)
            (self.far / ".claude/settings.json").write_text(json.dumps(G._with({})[0] if on else {}))
            (self.far / ".t3/userdata").mkdir(parents=True, exist_ok=True)
            (self.far / ".t3/userdata/settings.json").write_text('{"defaultRuntimeMode": "auto"}')
            with mock.patch.dict(os.environ, self.far_env, clear=True):
                self.assertEqual(bool(shown.why_not("t3", "claude-code")), not on)
        self.loom("treadle", "--step")
        out = self.beat()
        self.assertRegex(out, "started .*auth/01.* in T3 Code")
        starts = [json.loads(x)["argv"] for x in (self.ctl / "apps").read_text().splitlines() if '"thread", "start"' in x]
        self.assertEqual(len(starts), 1)
        self.far_over()                          # Windows deletes no folder that a program still writes in

    def test_with_no_app_it_runs_there_in_the_background(self):
        sh("git remote remove origin", self.repo)
        self.pair()
        self.cap()
        self.plan("Login form")
        self.start()
        out = ""
        for _ in range(8):
            out += self.loom("treadle", "--step")
            self.beat()
            self.far_over()
            self.beats()
            if "the run is over" in out:
                break
        self.assertIn("the run is over: every Ticket in the Queue is done", out)
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual([c["name"] for c in self.calls() if c["name"] in ("t3", "orca", "hc")], [])
        apps = [json.loads(x)["argv"][:2] for x in (self.ctl / "apps").read_text().splitlines()]
        self.assertNotIn(["thread", "start"], apps)
        for c in self.calls():
            self.assertNotIn("ANTHROPIC_API_KEY", c["env"])
            self.assertIn(str(self.far.resolve()), str(Path(c["cwd"]).resolve()))
            self.assertRegex(" ".join(c["argv"]), "--permission-mode auto --permission-prompts none|--approve-for-me")

    def test_no_more_builds_at_once_than_the_user_allowed(self):
        """`queue.builds` is for all computers together."""
        sh("git remote remove origin", self.repo)
        self.pair()
        self.loom("treadle", "--rule", "builds=1", "--yes")
        self.plan("Login form", "Session cookie")
        self.start()
        self.loom("treadle", "--step")
        self.assertEqual(sum(self.state(f"auth/0{n}")["state"] == "IN_PROGRESS" for n in (1, 2)), 1)

    def test_an_unattended_session_ends_when_it_is_turned_off(self):
        sh("git remote remove origin", self.repo)
        self.pair()
        self.cap()
        self.plan("Login form")
        self.start()
        (self.ctl / "slow").touch()
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        ref = self.base / "s.exit"
        ref.with_suffix(".pid").write_text(json.dumps({"pid": p.pid, "born": system.born(p.pid)}))
        d = self.far / ".weave/helper/jobs"
        d.mkdir(parents=True, exist_ok=True)
        (d / "x.json").write_text(json.dumps({"id": "x", "at": 0, "kind": "session", "route": "background", "ref": str(ref), "phase": "running"}))
        self.heddle("--off")
        self.assertNotEqual(p.wait(10), None)

    def test_a_computer_that_would_cost_money_isnt_used(self):
        sh("git remote remove origin", self.repo)
        self.pair()
        self.cap()
        self.plan("Login form")
        self.start()
        self.loom("treadle", "--step")
        with open(self.ctl / "usage", "a") as f:         # what its own Claude Code says, asked there right before the start
            f.write("Usage credits: $3.00 of $20.00 spent\n")
        self.beat()
        self.assertIn("isn't used in an autorun: paid usage credits look switched on", self.results()[0]["error"])
        self.assertEqual(self.calls(), [])


class WindowsTests(Built):
    """A Ticket that only works on Windows, with a PC that has a Helper. The PC is played by this computer."""

    def setUp(self):
        super().setUp()
        self.pair()
        self.set_config("helper = true", 'os = "windows"\nhelper = true')
        self.ticket("auth", 1, "Login form")
        self.lm().ticket("auth/01").set_field("Needs", "windows")
        self.loom("thread", "auth", "--approve")

    def while_it_steps(self, *args, **kw) -> str:
        """A command here that waits for the Helper, with the Helper's timer going on beside it."""
        import threading
        stop, said = threading.Event(), []

        def go():
            while not stop.is_set():
                said.append(self.heddle("--step"))
                time.sleep(0.05)
        th = threading.Thread(target=go)
        th.start()
        try:
            return self.loom(*args, **kw)
        finally:
            stop.set()
            th.join()

    @unittest.skipIf(system.WINDOWS, "this computer is a PC itself, so it checks the Ticket")
    def test_it_is_checked_and_reviewed_there_by_another_session(self):
        self.loom("shuttle", "auth/01")
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        out = self.while_it_steps("inspect", "auth/01")
        self.assertIn("needs Reviewer", out)
        checks = L.Loom.round(self.lm(), self.lm().ticket("auth/01"))["machine"]["checks"]
        self.assertEqual({(c["rc"], c["on"]) for c in checks}, {(0, "box")})
        self.look()
        self.assertIn("to the Helper on box", self.loom("inspect", "auth/01", "--brief"))
        self.assertIn("may still run there", self.loom("inspect", "auth/01", "--brief", ok=False))
        self.beats()
        self.loom("collect", "auth/01")
        self.assertEqual([c["role"] for c in self.calls()], ["implementer", "reviewer"])
        self.assertEqual(self.state("auth/01")["state"], "VERIFIED")

    @unittest.skipIf(system.WINDOWS, "this computer is a PC itself")
    def test_without_the_pc_it_waits(self):
        self.loom("shuttle", "auth/01")
        self.beats()
        self.loom("wait", "auth/01", "--timeout", "5")
        self.heddle("--off")
        self.loom("frame", "box", "--off")
        out = self.loom("inspect", "auth/01", ok=False)
        self.assertIn("turned off", out)
        self.assertIn("waits for a Machine", self.loom("inspect", "auth/01", "--brief", ok=False))
        self.assertEqual(self.runs_of("reviewer"), 0)


class AloneTests(QueueCase):
    def test_with_no_other_computer_nothing_changes(self):
        self.plan("Login form")
        self.assertNotIn("Machine", self.loom("shuttle", "--frontier"))
        out = self.start() + self.steps()
        self.assertIn("the run is over: every Ticket in the Queue is done", out)
        self.assertNotIn("Helper", out)
        self.assertEqual([p for n in ("helper", "paired.json", "outposts", "mail") if (p := self.home / ".weave" / n).exists()], [])

    def test_a_helper_command_needs_no_repo(self):
        r = subprocess.run([sys.executable, str(RUN_LOOM), "heddle"], cwd=self.home, env=self.env, capture_output=True, encoding="utf-8")
        self.assertEqual((r.returncode, "is no Helper" in r.stdout), (0, True))


class LimitTests(Pair):
    def far_limit(self, n: int | str) -> None:
        r = subprocess.run([sys.executable, str(RUN_LOOM), "limits", "--sessions", str(n)], cwd=self.far, env=self.far_env,
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_helper_reports_its_limit_and_runs_multiple_jobs_at_once(self):
        self.far_limit(2)
        self.pair()
        self.set_config("concurrency = 3", "concurrency = 5")
        self.loom("limits", "--sessions", "2")
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text(encoding="utf-8") + "\n[machine.main]\ncap = 0\n", encoding="utf-8")
        self.assertIn("machine box · its Helper answers · 0/2 Sessions", self.loom("pattern"))

        self.ticket("auth", 1, "Login form")
        self.ticket("auth", 2, "Session cookie")
        self.ticket("auth", 3, "Logout route")
        self.loom("thread", "auth", "--approve")
        (self.ctl / "slow").touch()

        self.loom("shuttle", "auth/01")
        self.loom("shuttle", "auth/02")
        self.assertIn("box is at its cap (2)", self.loom("shuttle", "auth/03", ok=False))

        # One Helper step starts BOTH jobs at once
        self.beat()
        jobs = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((self.far / ".weave/helper/jobs").glob("*.json"))]
        running = [j for j in jobs if j["kind"] == "session" and j["phase"] == "running"]
        self.assertEqual(len(running), 2)

        # A third job placed on disk while 2 are running waits in phase "got" until one finishes
        third = dict(running[0], id="extrajob00000001", worktree="auth-03", ticket="auth/03", phase="got", at=time.time() + 10)
        (self.far / ".weave/helper/jobs" / f"{third['id']}.json").write_text(json.dumps(third), encoding="utf-8")
        self.beat()
        self.assertEqual(json.loads((self.far / ".weave/helper/jobs" / f"{third['id']}.json").read_text(encoding="utf-8"))["phase"], "got")
        (self.far / ".weave/helper/jobs" / f"{third['id']}.json").unlink()

        (self.ctl / "go").touch()
        self.beats()
        self.loom("collect")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")
        self.assertEqual(self.state("auth/02")["state"], "AWAITING_VERIFICATION")

    def test_older_helper_without_sessions_stays_at_cap_one(self):
        self.far_limit(4)
        self.pair()
        with mock.patch.dict(os.environ, home(self.home)):
            post = self.lm().machines["box"].post
            old_state = {k: v for k, v in post.state(fresh=True).items() if k != "sessions"}
            old_state["at"] = time.time() + 60
            post.way().write(mail.RESULTS, mail.STATE, post.keys.seal(mail.RESULTS, mail.STATE, old_state))
            (outpost.cache(post.keys.pair) / "state.json").unlink(missing_ok=True)
            self.assertEqual(self.lm().machines["box"].cap, 1)

    def test_changing_helper_limit_and_project_cap_override(self):
        self.far_limit(1)
        self.pair()
        with mock.patch.dict(os.environ, home(self.home)):
            self.assertEqual(self.lm().machines["box"].cap, 1)
            self.far_limit(3)
            self.beat()
            post = self.lm().machines["box"].post
            (outpost.cache(post.keys.pair) / "state.json").unlink(missing_ok=True)
            self.assertEqual(self.lm().machines["box"].cap, 3)

            p = self.repo / ".orchestrator/config.toml"
            orig = p.read_text(encoding="utf-8")
            p.write_text(orig.replace("helper = true", "helper = true\ncap = 2"), encoding="utf-8")
            self.assertEqual(self.lm().machines["box"].cap, 2)
            p.write_text(orig.replace("helper = true", "helper = true\ncap = 0"), encoding="utf-8")
            self.assertEqual(self.lm().machines["box"].cap, 0)
