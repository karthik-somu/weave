"""v0.34, section 6: weave clears what it made where it makes it: a trial of an app, and the end of an autorun.
Run: python3 -m unittest discover -s tests -p "test_cleanup_run.py"

No model runs here: the apps and `gh` are small scripts, and every home folder is a throwaway one."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

import quick
import system
import test_treadle as TT
from test_loom import sh

SCRIPTS = Path(system.__file__).resolve().parent

# A stand-in for Claude Code. Unless it is told not to, it keeps a record of the Session, as the real one does.
APP = r'''
import datetime, json, os, re, sys, time
from pathlib import Path
ctl = Path(sys.argv[1])
(ctl / "argv").write_text(json.dumps(sys.argv[2:]))
if "--no-session-persistence" not in sys.argv:
    d = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.getcwd())
    d.mkdir(parents=True)
    (d / "one.jsonl").write_text(json.dumps({"cwd": os.getcwd(), "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()}) + "\n")
(ctl / "pid").write_text(str(os.getpid()))
if (ctl / "hang").exists():
    time.sleep(120)
print("done")
'''

# weave trying that app, as `weave settings secrets try` does, without looking up a plan limit first
TRY = r'''
import signal, sys
from types import SimpleNamespace
signal.signal(signal.SIGINT, signal.default_int_handler)      # also where the tests run with it ignored, as a job in the background
sys.path.insert(0, sys.argv[1])
import probe
probe.attempt = lambda p, model: probe.session(p, model)
got = probe.attempts([(SimpleNamespace(name="claude-code", bin=sys.argv[2]), "small")])
print("tried", sorted(got))
'''


class TrialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.home, self.ctl = self.dir / "home", self.dir / "ctl"
        self.home.mkdir()
        self.ctl.mkdir()
        (self.ctl / "app.py").write_text(APP)
        (self.ctl / "try.py").write_text(TRY)
        (self.dir / "bin").mkdir()
        self.app = quick.fake_bin(self.dir / "bin", "claude", f'exec "{quick.slash(sys.executable)}" "{quick.slash(self.ctl)}/app.py" "{quick.slash(self.ctl)}" "$@"')
        self.env = {**os.environ, **quick.home(self.home), "CLAUDE_CONFIG_DIR": str(self.home / ".claude")}

    def trial(self) -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, str(self.ctl / "try.py"), str(SCRIPTS), str(self.app)], env=self.env, cwd=self.dir,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(self.end, p)
        return p

    def end(self, p):
        if p.poll() is None:
            p.kill()
        p.communicate()

    def app_runs(self) -> int:
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if (self.ctl / "pid").exists() and (said := (self.ctl / "pid").read_text()):
                pid = int(said)
                self.addCleanup(lambda: system.alive(pid) and os.kill(pid, signal.SIGTERM))
                return pid
            time.sleep(0.05)
        self.fail("the app didn't start")

    def assert_no_trace(self, pid: int):
        end = time.monotonic() + 10
        while system.alive(pid) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertFalse(system.alive(pid), "the app still runs")
        self.assertEqual(list((self.home / ".weave" / "trials").iterdir()), [])
        self.assertEqual(list((self.home / ".claude").rglob("*.jsonl")), [])
        listed = self.home / ".weave" / "leftovers" / "list.jsonl"
        self.assertEqual(listed.read_text().strip() if listed.exists() else "", "")

    def test_trial_leaves_nothing(self):
        with self.subTest("finished"):
            out = self.trial().communicate(timeout=60)[0]
            self.assertIn("tried ['claude-code']", out)
            self.assertIn("--no-session-persistence", json.loads((self.ctl / "argv").read_text()))
            self.assert_no_trace(self.app_runs())
        (self.ctl / "hang").touch()
        if not system.WINDOWS:                  # there a program that is stopped from outside runs nothing more
            for name in ("SIGINT", "SIGTERM", "SIGHUP"):
                with self.subTest(name):
                    (self.ctl / "pid").unlink()
                    p = self.trial()
                    pid = self.app_runs()
                    p.send_signal(getattr(signal, name))
                    p.communicate(timeout=30)
                    self.assert_no_trace(pid)
        with self.subTest("killed outright, and cleared by the next trial"):
            (self.ctl / "pid").unlink()
            p = self.trial()
            pid = self.app_runs()
            p.kill()
            p.communicate(timeout=30)
            (self.ctl / "hang").unlink()
            (self.ctl / "pid").unlink()
            self.trial().communicate(timeout=60)
            self.assert_no_trace(pid)


# What the build's own checks do, in the worktree where weave runs them: they make things for a test and note them, as a
# trial script does. `scratch-*` can go; `work-*` holds work that isn't committed, so it has to stay.
NOTE = r'''
import subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import leftovers
made, here = Path(sys.argv[2]), Path.cwd().name
for kind in ("scratch", "work"):
    p = made / f"{kind}-{here}"
    if not p.exists():
        leftovers.folder(p, f"a test in {here}")
        (p / "a file").write_text("x")
        if kind == "work":
            subprocess.run(["git", "init", "-q", str(p)], check=True)
'''


class EndTests(TT.QueueCase):
    """An autorun whose checks leave things behind, with a stand-in for GitHub."""

    def setUp(self):
        super().setUp()
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.made = Path(os.path.realpath(self.base)) / "made"      # as weave writes it down
        self.made.mkdir()
        (self.ctl / "note.py").write_text(NOTE)
        cmd = " ".join(f'"{quick.slash(x)}"' for x in (sys.executable, self.ctl / "note.py", SCRIPTS, self.made))
        config = self.repo / ".orchestrator/config.toml"
        config.write_text(config.read_text().replace('suite = ["true"]', f"suite = [{json.dumps(cmd)}]"))
        bare = self.base / "gh/acme/app.git"
        bare.parent.mkdir(parents=True)
        sh(f"git clone -q --bare . '{bare}'", self.repo)
        ssh = quick.fake_bin(self.bin, "fake-ssh", f'for x; do last="$x"; done; cd "{self.base}/gh" && eval "$last"')
        self.env["GIT_SSH_COMMAND"] = system.quote(ssh)
        sh("git remote add origin git@github.com:acme/app.git", self.repo)
        (self.ctl / "gh.py").write_text(TT.GH)
        # what is still there when a pull request is opened is written down
        quick.fake_bin(self.bin, "gh", f'[ "$2" = create ] && ls "{quick.slash(self.made)}" > "{quick.slash(self.ctl)}/at-create"; '
                       f'exec "{quick.slash(sys.executable)}" "{self.ctl}/gh.py" "{self.ctl}" "{bare}" "$@"')

    def run_it(self) -> str:
        self.plan("Login form")
        self.start()
        out = self.steps()
        self.assertIn("the run is over", out)
        return out

    def assert_opened(self):
        prs = json.loads((self.ctl / "prs").read_text())
        self.assertEqual([(p["head"], p["base"]) for p in prs], [("weave/auth", "main")])

    def note(self, where: Path, name: str) -> Path:
        """A folder noted by a program that ran in `where`."""
        where.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import leftovers; leftovers.folder(sys.argv[2], 'a test')",
                        str(SCRIPTS), str(self.made / name)], cwd=where, env={**os.environ, **self.env}, check=True)
        return self.made / name

    def record(self, cwd: Path) -> Path:
        """What Claude Code keeps of a Session that ran in `cwd`."""
        d = self.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{uuid.uuid4()}.jsonl"
        f.write_text(json.dumps({"cwd": str(cwd), "timestamp": dt.datetime.now(dt.timezone.utc).isoformat()}) + "\n")
        return f

    def test_before_the_pull_request(self):
        out = self.run_it()
        self.assert_opened()
        self.assertNotIn("scratch-", (self.ctl / "at-create").read_text())
        self.assertEqual(sorted(p.name.split("-")[0] for p in self.made.iterdir()), ["work"] * len(list(self.made.iterdir())))
        removed, opened = out.index(f"removed after the tests: {self.made / 'scratch-auth--integration'}"), out.index("pull request http")
        self.assertLess(removed, opened)
        self.assertIn(f"weave couldn't remove {self.made / 'work-auth--integration'}: ", out)

    def test_the_summary_has_what_an_earlier_step_cleared(self):
        """The pull request is merged by a later step than the one that cleared, and the run's last words still say it."""
        (self.home / ".weave").mkdir(exist_ok=True)
        (self.home / ".weave/base-merge.json").write_text(json.dumps({str(self.repo.resolve()): {"origin": "git@github.com:acme/app.git"}}))
        (self.ctl / "pr-state").write_text(json.dumps({"statusCheckRollup": [{"status": "IN_PROGRESS"}]}))
        self.plan("Login form")
        self.start()
        for _ in range(4):
            self.step()
        self.assertFalse((self.made / "scratch-auth--integration").exists())
        (self.ctl / "pr-state").write_text("{}")
        p = self.repo / ".orchestrator/events.jsonl"
        rows = [json.loads(x) for x in p.read_text().splitlines()]
        p.write_text("".join(json.dumps(dict(e, ts="2026-01-01T00:00:00Z") if e["ev"] == "pushed" else e, sort_keys=True) + "\n" for e in rows))
        out = self.steps()
        last = out[out.rindex("the run is over"):]
        self.assertIn(f"removed after the tests: {self.made / 'scratch-auth--integration'}", last)

    def test_build_sessions_stay(self):
        wt = Path(os.path.realpath(self.base)) / "proj.weave" / "auth-01"
        records = [self.record(wt), self.record(Path(os.path.realpath(self.repo)))]
        was = [f.read_bytes() for f in records]
        out = self.run_it()
        self.assertIn(f"removed after the tests: {self.made / 'scratch-auth--integration'}", out)       # it did clear
        self.assertEqual([f.read_bytes() for f in records], was)
        for f in records:
            self.assertNotIn(f.stem, out)
        self.assertNotIn(".claude", out)

    def test_a_failure_does_not_stop_it(self):
        (self.home / ".weave" / "leftovers" / "list.jsonl").mkdir(parents=True)          # a list that can't be read
        (self.ctl / "note.py").write_text("")
        out = self.run_it()
        self.assert_opened()
        self.assertIn("weave couldn't clear what the tests left", out)

    def test_other_projects_stay(self):
        other = self.note(self.base / "other.weave" / "auth-01", "another-project")
        own = self.note(self.repo, "by-hand")                   # in the project's own folder, not by the build
        out = self.run_it()
        self.assertFalse((self.made / "scratch-auth--integration").exists())
        for p in (other, own):
            self.assertTrue(p.is_dir())
            self.assertNotIn(p.name, out)


if __name__ == "__main__":
    unittest.main()
