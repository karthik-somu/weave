"""v0.34, section 6: weave clears what it made where it makes it: a trial of an app, and the end of an autorun.
Run: python3 -m unittest discover -s tests -p "test_cleanup_run.py"

No model runs here: the apps and `gh` are small scripts, and every home folder is a throwaway one."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import quick
import system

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
import sys
from types import SimpleNamespace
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


if __name__ == "__main__":
    unittest.main()
