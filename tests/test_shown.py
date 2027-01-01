"""v0.32: an Unattended run shows its Sessions in the app it was started from (ADR-0044). The apps and Claude Code are stand-ins.
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from test_harness import fake_bin
from test_treadle import QueueCase

import guard as G  # noqa: E402  (test_loom put the scripts folder on sys.path)
import harness as H  # noqa: E402
import shown as S  # noqa: E402
import system  # noqa: E402

# T3 Code, Orca, herdr's `hc` and Claude Code's background sessions. Each works a brief with the stand-in Harness of test_treadle.
APPS = r'''
import json, os, shlex, subprocess, sys
from pathlib import Path
ctl, app, argv = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
for f in (sys.stdin, sys.stdout):
    f.reconfigure(encoding="utf-8")
agent = [sys.executable, str(ctl / "agent.py"), str(ctl)]
if app == "claude" and argv[:1] not in (["--bg"], ["agents"], ["stop"]):
    sys.exit(subprocess.run([*agent, "claude", *argv]).returncode)
if (ctl / f"{app}-closed").exists():
    sys.exit("No running T3 Code server")
with open(ctl / "apps", "a") as f:
    f.write(json.dumps({"app": app, "argv": argv}) + "\n")
at = lambda k: argv[argv.index(k) + 1]
kept = ctl / f"{app}.json"
seen = json.loads(kept.read_text()) if kept.exists() else {}
def work(name, brief, wt):
    r = subprocess.run([*agent, name, "exec" if name == "codex" else "-p"], cwd=wt, input=brief, capture_output=True, encoding="utf-8")
    ref = f"abcdef{len(seen):02d}"
    last = r.stdout.strip().splitlines()[-1]
    seen[ref] = {"cwd": str(wt), "rc": r.returncode, "said": json.loads(last)["result"] if name == "claude" else last}
    kept.write_text(json.dumps(seen))
    return ref
v = argv[:2]
if v in (["environment", "list"], ["host", "list"], ["machine", "ls"]) and (ctl / f"{app}-linked").exists():
    print((ctl / f"{app}-linked").read_text())
    sys.exit()
if app == "claude":
    if argv[0] == "--bg":
        if (ctl / "untrusted").exists():
            sys.exit("Workspace not trusted. Run `claude` in it once and accept the trust prompt")
        print("backgrounded \u00b7", work("claude", Path(".weave/session.md").read_text(encoding="utf-8"), os.getcwd()), "\u00b7 x")
    elif argv[0] == "agents":
        print(json.dumps([{"id": k, "sessionId": k, "cwd": s["cwd"], "state": "blocked" if (ctl / "asks").exists() else "done"} for k, s in seen.items()]))
elif app == "t3":
    if v == ["thread", "start"]:
        print(json.dumps({"threadId": work("claude" if at("--provider") == "claudeAgent" else "codex", sys.stdin.read(), argv[-2])}))
    elif v == ["thread", "show"]:
        s = seen[argv[2]]
        mode = (ctl / "mode").read_text() if (ctl / "mode").exists() else "auto"
        print(json.dumps({"thread": {"title": "a thread", "status": "running" if (ctl / "asks").exists() else "completed" if not s["rc"] else "failed", "runtimeMode": mode, "pendingRequestCount": int((ctl / "asks").exists())},
                          "messages": [{"role": "assistant", "text": s["said"]}]}))
    else:
        print("{}")
elif app == "orca":
    if v == ["worktree", "ps"]:
        print(json.dumps({"result": {"worktrees": [{"path": str(p)} for p in (Path(os.environ["WEAVE_TEST_BASE"])).glob("*") if p.is_dir()]}}))
    elif v == ["repo", "list"] and (ctl / "orca-repos").exists():
        print(json.dumps({"result": {"repos": json.loads((ctl / "orca-repos").read_text())}}))
    elif v == ["terminal", "create"]:
        c = at("--command")
        subprocess.Popen(c if os.name == "nt" else shlex.split(c), cwd=at("--worktree").removeprefix("path:"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        print(json.dumps({"result": {"terminal": {"handle": "term-1"}}}))
    else:
        print(json.dumps({"result": {"running": True, "runtime": {"reachable": True}, "app": {"running": True}}}))
else:
    if v[0] == "run":
        subprocess.Popen(argv[argv.index("--outlive-parent") + 1:], cwd=at("--cwd"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    print("{}")
'''


def stand_ins(where: Path, ctl: Path) -> None:
    """The apps, in a folder of a test's PATH. What each is asked goes into `ctl/apps`."""
    (ctl / "apps.py").write_text(APPS, encoding="utf-8")
    for n in ("t3", "orca", "hc", "claude"):
        fake_bin(where, n, f'exec "{sys.executable}" "{ctl}/apps.py" "{ctl}" {n} "$@"')
    if system.NAME == "linux":
        fake_bin(where, "orca-ide", f'exec "{sys.executable}" "{ctl}/apps.py" "{ctl}" orca "$@"')


class Shown(QueueCase):
    def setUp(self):
        super().setUp()
        stand_ins(self.bin, self.ctl)
        for var in (v for h in H.HOSTS.values() for v in h["env"]):          # whoever runs the tests may do so inside one of these apps
            self.env.pop(var, None)
        self.env.update(WEAVE_LOOK="0.05", WEAVE_TEST_BASE=str(self.lm().wt_root()))
        self.lock()
        self.env.pop("T3CODE_HOME")
        p = self.home / ".t3/userdata/settings.json"
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"defaultRuntimeMode": "auto"}))

    def lock(self, on=True):
        f = self.home / ".claude/settings.json"
        f.parent.mkdir(exist_ok=True)
        f.write_text(json.dumps(G._with({})[0] if on else {}))

    def begin(self, app=""):
        var = H.HOSTS[app]["env"][0] if app else ""
        self.env.update({var: "1"} if var else {})
        out = self.start()
        self.env.pop(var, None)
        return out

    def apps(self, *starts):
        f = self.ctl / "apps"
        rows = [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []
        return [r["argv"] for r in rows if r["argv"][:len(starts)] == list(starts)]


class RunTests(Shown):
    def test_a_run_started_in_t3_code_works_there(self):
        self.plan("Login form")
        self.assertIn("show in T3 Code, where you start it", self.begin("t3"))
        out = self.steps()
        self.assertIn("the run is over: every Ticket in the Queue is done", out)
        self.assertIn("in T3 Code", out)
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        starts = self.apps("thread", "start")
        self.assertEqual([x[x.index("--provider") + 1] for x in starts], ["claudeAgent", "codex"])

    def test_codex_builds_beside_t3_code_and_reviews_in_it(self):
        self.usage(short=97)
        self.plan("Login form")
        self.begin("t3")
        out = self.steps()
        self.assertIn("Codex's sandbox can't commit there", out)
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED", out)
        self.assertEqual(len(self.apps("thread", "start")), 1)
        build = self.calls("implementer")[0]["argv"]
        dirs = [build[i + 1] for i, x in enumerate(build) if x == "--add-dir"]
        self.assertEqual([Path(d).name for d in dirs], [".git", "auth-01"])       # or its sandbox refuses `git commit`

    def test_a_run_started_in_orca_or_herdr_has_a_terminal_there(self):
        for app, what in (("orca", ("terminal", "create")), ("herdr", ("run", "--bg"))):
            with self.subTest(app):
                f = f"f{app}"
                self.plan(f"Login {app}", feature=f)
                self.begin(app)
                out = self.steps()
                self.assertEqual(self.state(f"{f}/01")["state"], "INTEGRATED", out)
                self.assertEqual(len(self.apps(*what)), 2, out)

    @unittest.skipUnless(system.NAME in S.HOLDS["claude"], "Claude Code's background sessions weren't tried on this system yet")
    def test_a_run_started_in_claude_code_alone_shows_in_its_own_list(self):
        self.plan("Login form")
        self.assertIn("show in `claude agents`", self.begin())
        out = self.steps()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED", out)
        bg = self.apps("--bg")
        self.assertEqual(len(bg), 1)
        s = json.loads(bg[0][bg[0].index("--settings") + 1])
        self.assertEqual((s["env"]["ANTHROPIC_API_KEY"], s["env"][G.NOBODY], s["worktree"]["bgIsolation"]), ("", "1", "none"))
        self.assertEqual(bg[0][bg[0].index("--permission-mode") + 1], "auto")

    def test_where_the_app_cannot_be_used_it_goes_on_in_the_background_and_says_why(self):
        for n, (app, broken, why) in enumerate((
                ("t3", lambda: (self.ctl / "t3-closed").touch(), "T3 Code isn't open"),
                ("t3", lambda: self.lock(False), "needs weave's lock"),
                ("t3", lambda: (self.home / ".t3/userdata/settings.json").unlink(), "default permission is full-access, not Auto"),
                ("orca", lambda: self.lock(False), "needs weave's lock"),
                ("", lambda: (self.ctl / "untrusted").touch(), "isn't trusted in Claude Code yet" if system.NAME in S.HOLDS["claude"] else "hasn't passed weave's test on"))):
            with self.subTest(why):
                broken()
                self.plan(f"Login {n}", feature=f"f{n}")
                self.begin(app)
                out = self.steps()
                self.assertIn(why, out)
                self.assertEqual(self.state(f"f{n}/01")["state"], "INTEGRATED", out)
                self.assertEqual(self.apps("thread", "start") + self.apps("terminal", "create"), [])
                (self.ctl / "t3-closed").unlink(missing_ok=True)
                (self.ctl / "t3.json").unlink(missing_ok=True)
                self.lock()
                (self.home / ".t3/userdata/settings.json").write_text(json.dumps({"defaultRuntimeMode": "auto"}))

    def test_a_question_there_parks_the_ticket_and_nothing_answers_it(self):
        self.plan("Login form")
        self.does(**{"auth/01 implementer": ["silent"]})
        (self.ctl / "asks").touch()
        self.begin("t3")
        out = self.steps()
        self.assertEqual(self.state("auth/01")["state"], "BLOCKED", out)
        self.assertIn("it asks something in T3 Code, in the thread", self.lm().ticket("auth/01").text)
        self.assertEqual(self.apps("thread", "send"), [])

    def test_a_thread_in_full_access_parks_the_ticket(self):
        self.plan("Login form")
        self.does(**{"auth/01 implementer": ["silent"]})
        (self.ctl / "mode").write_text("full-access")
        self.begin("t3")
        self.steps()
        self.assertEqual(self.state("auth/01")["state"], "BLOCKED")
        self.assertIn("runs in full-access, not in Auto", self.lm().ticket("auth/01").text)

    def test_a_limit_in_the_app_is_a_limit(self):
        self.plan("Login form")
        self.does(claude=["limit"] * 5)
        self.begin("t3")
        out = self.steps()
        self.assertIn("claude-code reached a limit", out)
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")


    def test_an_app_that_gives_no_answer_gets_no_second_session(self):
        slow = H.HarnessError("no answer in 60 s")
        slow.__cause__ = subprocess.TimeoutExpired("t3", 60)
        log = Path(self.base) / "slow.log"
        with mock.patch.object(S, "why_not", return_value=""), mock.patch.object(S, "in_t3", side_effect=slow), \
                mock.patch.object(H, "launch_headless", return_value={"ok": True}) as second:
            res = S.launch("t3", H.Profile("claude-code"), "", self.repo, log, log, {}, 5, "", "x", "x")
            self.assertEqual(second.call_count, 0)
            self.assertIn("didn't say whether it started", log.read_text())
            self.assertEqual(Path(res["ref"]).read_text().strip(), "0")
            slow.__cause__ = None                       # a plain refusal: nothing started, so it works in the background
            self.assertEqual(S.launch("t3", H.Profile("claude-code"), "", self.repo, log, log, {}, 5, "", "x", "x")["why"], "no answer in 60 s")
            self.assertEqual(second.call_count, 1)


class NamedTests(Shown):
    """`--in APP`: the user says where the Sessions show (v0.34), so the run may be started from anywhere."""

    def refused(self, *more):
        """What a start that doesn't happen says; nothing of it may be left."""
        out = self.loom("treadle", "--start", "now", *more, ok=False)
        self.assertFalse(self.timer())
        self.assertRegex(self.loom("treadle"), "^no autorun .*goes on here")
        return out

    def test_named_app_wins(self):
        self.plan("Login form")
        said = self.loom("treadle", "--start", "now", "--in", "t3")
        self.assertIn("claude-code: its Sessions show in T3 Code", said)
        self.assertRegex(said, "codex: only its reviews show in T3 Code.* background: Codex's sandbox can't commit there")
        self.assertIn("On the user's yes: weave autorun now --in t3 --yes", said)
        self.assertEqual((self.timer(), self.apps("thread", "start")), (False, []))
        self.start("--in", "t3")                    # as over ssh: nothing in the environment names an app
        out = self.steps()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED", out)
        self.assertIn("claudeAgent", self.apps("thread", "start")[0])

        self.plan("Session cookie", feature="shop")
        said = self.begin()                         # without it: what v0.33 found
        self.assertNotIn("T3 Code", said)
        self.assertNotIn("show in T3 Code", self.steps())
        self.plan("Cart page", feature="cart")
        self.assertIn("show in T3 Code, where you start it", self.begin("t3"))

    def test_background_only_when_asked(self):
        self.plan("Login form")
        auto = self.home / ".t3/userdata/settings.json"
        for app, broken, mended, words in (
                ("t3", lambda: (self.ctl / "t3-closed").touch(), lambda: (self.ctl / "t3-closed").unlink(), ("T3 Code isn't open. Open it, then start again", "--in background")),
                ("t3", lambda: auto.write_text("{}"), lambda: auto.write_text('{"defaultRuntimeMode": "auto"}'), ("is full-access, not Auto. Set it to Auto in T3 Code's Settings",)),
                ("orca", lambda: self.lock(False), self.lock, ("Orca needs weave's lock", "weave settings spending on")),
                ("orca", lambda: (self.ctl / "orca-repos").write_text("[]"), lambda: (self.ctl / "orca-repos").unlink(), ("Orca doesn't have this project", "weave settings apps orca --allow")),
                ("herdr", lambda: (self.ctl / "hc-closed").touch(), lambda: (self.ctl / "hc-closed").unlink(), ("herdr isn't open",))):
            with self.subTest(words[0]):
                broken()
                for more in ((), ("--yes",)):
                    out = self.refused("--in", app, *more)
                    for w in ("nothing has started", *words):
                        self.assertIn(w, out)
                mended()
        for f in self.bin.glob("orca*"):
            f.unlink()
        with mock.patch.object(H, "HOSTS", {**H.HOSTS, "orca": {**H.HOSTS["orca"], "bundle": [], "bundle_windows": []}}), \
                mock.patch.dict(os.environ, {**self.env, "PATH": str(self.bin)}, clear=True):
            self.assertEqual(S.unready("orca", self.repo), ("Orca isn't installed", "Install it and open it"))

        for f in self.bin.glob("hc*"):              # herdr has no other place than PATH, so a real one is never found here
            f.unlink()
        for more in ((), ("--yes",)):
            self.assertIn("nothing has started: herdr isn't installed. Install it and open it, then start again", self.refused("--in", "herdr", *more))

        (self.ctl / "t3-closed").touch()
        self.assertIn("Its Sessions run in the background", self.start("--in", "background"))
        out = self.steps()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED", out)
        self.assertEqual(self.apps("thread", "start"), [])

    def test_app_closes_during_a_run(self):
        self.plan("Login form", "Session cookie", blocked={2: "01"})
        self.start("--in", "t3")
        self.step()
        self.assertEqual(len(self.apps("thread", "start")), 1)
        said = self.loom("treadle")
        self.assertIn("Its Sessions show in T3 Code", said)
        self.assertNotIn("isn't open", said)
        (self.ctl / "t3-closed").touch()
        self.step()                                 # the review goes to the background
        said = self.loom("treadle")
        self.assertRegex(said, r"auth/01 \(reviewer\) ran in the background, or still does: T3 Code isn't open")
        self.assertIn("is over: every Ticket in the Queue is done", self.steps())
        self.assertEqual([self.state(f"auth/0{n}")["state"] for n in (1, 2)], ["INTEGRATED"] * 2)

    def test_a_session_file_without_its_start_doesnt_stop_the_state(self):
        self.plan("Login form")
        self.start("--in", "t3")
        d = self.repo / ".orchestrator/features/auth/sessions"
        d.mkdir(exist_ok=True)
        (d / "01-reviewer.json").write_text(json.dumps({"role": "reviewer", "why": "T3 Code isn't open", "started": None}))
        self.assertIn("Its Sessions show in T3 Code.", self.loom("treadle"))

    def test_an_app_or_a_copy_goes_only_with_a_start(self):
        self.plan("Login form")
        self.start("--in", "t3")
        for what in (["--stop"], ["--timer"], ["--attack"], ["--add"], ["--rule", "pull_requests=true"]):
            for more in (["--copy", "mini"], ["--in", "t3"]):
                with self.subTest(what + more):
                    self.assertIn("these go with `weave autorun now`", self.loom("treadle", *what, *more, ok=False))
        self.assertRegex(self.loom("treadle"), "^autorun .*since ")           # and the run here goes on

    def test_connected_or_not_known(self):
        rows = {"orca": lambda *names: {"result": {"hosts": [{"kind": "local", "name": "this machine", "id": "h0"}] + [{"kind": "ssh", "name": n, "id": "h1", "selector": "ssh:h1", "platform": "linux"} for n in names]}},
                "herdr": lambda *names: {"machines": [{"name": n, "target": f"me@{n}", "state": "connected", "via": False} for n in names]}}      # the shapes of both: read from the real ones, 2027-01-01
        for app, how in (("orca", "Orca's Settings"), ("herdr", "hc machine add")):
            with self.subTest(app), mock.patch.dict(os.environ, self.env, clear=True):
                f, title = self.ctl / f"{'hc' if app == 'herdr' else app}-linked", H.HOSTS[app]["title"]
                f.write_text(json.dumps(rows[app]("studio", "Mini.local")))
                for at, host in (("me@mini", ""), ("box-7", "mini")):
                    self.assertEqual(S.connected(app, "mini", at, host), f"{title} here lists mini, so look for its Sessions there.")
                f.write_text(json.dumps(rows[app]("studio", "minister")))
                said = S.connected(app, "mini", "mini", "box-7")
                self.assertIn(f"{title} here isn't connected to mini: it lists studio, minister.", said)
                self.assertIn(how, said)
                f.write_text(json.dumps(rows[app]()))
                self.assertIn("isn't connected to mini: it lists no other computer.", S.connected(app, "mini", "mini", "mini"))
                for broken in ("no such command", "{}"):
                    f.write_text(broken)
                    said = S.connected(app, "mini", "mini", "mini")
                    self.assertIn(f"weave can't see whether {title} here is connected to mini.", said)
                    self.assertIn(how, said)
                    self.assertNotIn("\n", said)
        with mock.patch.dict(os.environ, self.env, clear=True):
            (self.ctl / "hc-linked").write_text(json.dumps({"machines": [{"name": "mini", "state": "needs_login"}]}))
            self.assertIn("herdr here lists mini, but isn't connected to it now (needs_login)", S.connected("herdr", "mini", "mini", ""))

    def test_t3_codes_links_say_nothing_about_what_the_user_sees(self):
        """`t3 environment list` holds the links that let agents here work elsewhere. The computers whose Sessions the user sees are others."""
        link = {"environmentId": "e1", "label": "mini", "urls": [], "access": "full", "lastError": None, "status": "reachable"}         # as the real `t3` has it, 2027-01-01
        with mock.patch.dict(os.environ, self.env, clear=True):
            for links in ([], [link], [{**link, "label": "studio"}]):
                (self.ctl / "t3-linked").write_text(json.dumps(links))
                said = S.connected("t3", "mini", "mini", "mini")
                self.assertIn("weave can't see whether T3 Code here is connected to mini.", said)
                for w in ("`t3 pair` there", "Settings, Connections, Environments, Add environment"):
                    self.assertIn(w, said)
                self.assertNotIn("\n", said)
        self.assertEqual(self.apps("environment"), [])

    def test_another_computer_isnt_taken_for_the_copys(self):
        """Only how ssh reaches the copy, and then what that computer calls itself, say which one it is."""
        lists = lambda *rows: (self.ctl / "hc-linked").write_text(json.dumps({"machines": [{"state": "connected", **r} for r in rows]}))  # noqa: E731
        with mock.patch.dict(os.environ, self.env, clear=True):
            lists({"name": "work", "target": "me@office"})
            self.assertIn("isn't connected to work: it lists work.", S.connected("herdr", "work", "me@mini", "mini"))          # the user's own name for the copy
            lists({"name": "pc", "target": "me@10.0.11.2"})
            self.assertIn("isn't connected to wsl", S.connected("herdr", "wsl", "me@10.0.1.12", ""))
            lists({"name": "box-7", "target": "me@box-7", "state": "offline"}, {"name": "pc", "target": "me@mini"})
            self.assertEqual(S.connected("herdr", "work", "me@mini", "box-7"), "herdr here lists work as pc, so look for its Sessions there.")


class LookTests(unittest.TestCase):
    """What a Session's app says, read into: working, done, asks, failed, away."""

    def look(self, app, says, record=("", ""), rc=0):
        with mock.patch.object(H, "_run", return_value=subprocess.CompletedProcess([], rc, says if isinstance(says, str) else json.dumps(says), "")), \
                mock.patch.object(S, "transcript", return_value=record):
            return S.look(app, "a1", "claude-code", Path("/w"))

    def test_t3_code(self):
        th = lambda **k: {"thread": {"title": "x", "runtimeMode": "auto", **k}, "messages": [{"role": "assistant", "text": "said"}]}  # noqa: E731
        self.assertEqual(self.look("t3", th(status="running")), ("working", "said"))
        self.assertEqual(self.look("t3", th(status="completed")), ("done", "said"))
        self.assertEqual(self.look("t3", th(status="running", pendingRequestCount=1))[0], "asks")
        self.assertEqual(self.look("t3", th(status="completed"), ("hit your limit", "usage_limit_reached")), ("failed", "hit your limit"))
        self.assertEqual(self.look("t3", {**th(status="failed"), "error": {"message": "boom"}}), ("failed", "boom"))
        self.assertEqual(self.look("t3", "No running server", rc=1)[0], "away")

    def test_claude_codes_own_list(self):
        x = lambda s: [{"id": "a1", "sessionId": "a1b", "state": s}]  # noqa: E731
        self.assertEqual(self.look("claude", x("working"))[0], "working")
        self.assertEqual(self.look("claude", x("done"), ("fine", "")), ("done", "fine"))
        self.assertEqual(self.look("claude", x("blocked"), ("Which one?", ""))[0], "asks")
        self.assertEqual(self.look("claude", x("blocked"), ("hit your limit", "usage_limit_reached")), ("failed", "hit your limit"))
        self.assertEqual(self.look("claude", x("stopped"))[0], "failed")
        self.assertEqual(self.look("claude", [])[0], "away")

    def test_the_record_gives_the_last_words_and_the_error(self):
        with tempfile.TemporaryDirectory() as t:
            wt = Path(t) / "a b"
            wt.mkdir()
            d = Path(t) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(wt))
            d.mkdir(parents=True)
            say = lambda text, **k: json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}, **k})  # noqa: E731
            (d / "s1.jsonl").write_text("\n".join([say("first"), "not json", say("You've hit your limit", apiError="usage_limit_reached"), say("a helper's", isSidechain=True)]))
            with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=t):
                self.assertEqual(S.transcript(wt, "s1"), ("You've hit your limit", "usage_limit_reached"))
                self.assertEqual(S.transcript(wt, "other"), ("", ""))


class WatchTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.log = Path(t.name) / "s.log"

    def test_a_log_is_shown_as_a_person_reads_it(self):
        self.log.write_text("\n".join([json.dumps(x) for x in (
            {"type": "shown", "app": "t3", "id": "x"},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "I look"}, {"type": "tool_use", "name": "Bash", "input": {"command": "ls -l\nsecond"}}]}},
            {"type": "result", "result": "built"})] + ["\x1b[31mplain words\x1b[0m"]) + "\n")
        self.log.with_suffix(".exit").write_text("0")
        out = io.StringIO()
        with redirect_stdout(out):
            S.command([("auth/01 implementer", self.log)], "01", str)
        self.assertEqual(out.getvalue().splitlines()[1:], ["it shows in T3 Code", "I look", "  \u2192 Bash ls -l", "ended: built", "plain words"])

    def test_one_of_several_has_to_be_named(self):
        out = io.StringIO()
        with redirect_stdout(out):
            S.command([("auth/01 implementer", self.log), ("auth/02 implementer", self.log)], "", str)
            S.command([], "", str)
        self.assertIn("Name one of these: auth/01 implementer, auth/02 implementer", out.getvalue())
        self.assertIn("Nothing runs in the background here", out.getvalue())


if __name__ == "__main__":
    unittest.main()
