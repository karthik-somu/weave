"""v0.30: what differs between a Mac, Windows and Linux (ADR-0041). Everything here runs for real on the system the tests
run on, but for its scheduler, which is a stand-in. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import ast
import datetime as dt
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zoneinfo
from pathlib import Path
from unittest import mock

import quick
from quick import SYSTEM_DIRS, fake_bin, home, path_of, system
from test_harness import wait_for
from test_treadle import fake_scheduler, timer_runs

SCRIPTS = Path(system.__file__).parent
REPO = SCRIPTS.parent.parent.parent
CHILD = "import subprocess, sys, time\np = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\nprint(p.pid, flush=True)\ntime.sleep(60)"


class ProcessTests(unittest.TestCase):
    def sleeper(self, code="import sys; sys.stdin.read()", **kw):
        p = system.start([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8", **kw)
        self.addCleanup(lambda: (system.end_tree(p, hard=True), p.wait(), p.stdin.close(), p.stdout.close()))
        return p

    def test_looking_at_a_process_never_disturbs_it(self):
        p = self.sleeper()
        first = system.born(p.pid)
        self.assertTrue(first)
        for _ in range(5):
            self.assertTrue(system.alive(p.pid))
            self.assertEqual(system.born(p.pid), first)
        parent, name, at = system.table()[p.pid]
        self.assertEqual((parent, at), (os.getpid(), first))
        self.assertIn("python", name.lower())
        p.communicate("", timeout=20)
        self.assertEqual(p.returncode, 0)            # it ended by itself, in its own time
        self.assertEqual(system.born(p.pid), "")
        self.assertFalse(system.alive(p.pid))

    def test_ending_one_ends_all_it_started(self):
        for hard in (False, True):
            p = self.sleeper(CHILD)
            grandchild = int(p.stdout.readline())
            self.assertTrue(system.alive(grandchild))
            system.end_tree(p, hard)
            self.assertNotEqual(p.wait(20), 0)
            self.assertTrue(wait_for(lambda: not system.born(grandchild), 10))
            system.end_tree(p, hard)                 # a second time does nothing

    def test_what_is_started_apart_outlives_its_parent(self):
        code = (f"import sys; sys.path.insert(0, {str(SCRIPTS)!r})\nimport system, subprocess\n"
                "p = system.start([sys.executable, '-c', 'import time; time.sleep(30)'], apart=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
                "stderr=subprocess.DEVNULL)\nprint(p.pid)")
        pid = int(subprocess.run([sys.executable, "-W", "ignore", "-c", code], capture_output=True, encoding="utf-8", check=True).stdout)
        try:
            time.sleep(0.5)
            self.assertTrue(system.born(pid))
        finally:
            os.kill(pid, 9)                          # on Windows this ends that one process

    def test_a_command_that_takes_too_long_leaves_nothing_running(self):
        with tempfile.TemporaryDirectory() as d:
            env = system.tools(dict(os.environ))
            with self.assertRaises(subprocess.TimeoutExpired):
                system.run("(sleep 3; echo late > late) & sleep 30", d, env, 1)
            time.sleep(3)
            self.assertEqual(os.listdir(d), [])
            r = system.run("echo out; echo err >&2; exit 3", d, env, 30)
            self.assertEqual((r.returncode, r.stdout.split()), (3, ["out", "err"]))

    def test_one_holds_a_lock(self):
        with tempfile.TemporaryDirectory() as d:
            with open(Path(d, "lock"), "a+") as one, open(Path(d, "lock"), "a+") as two:
                self.assertTrue(system.lock(one, wait=False))
                self.assertFalse(system.lock(two, wait=False))
                one.close()
                self.assertTrue(system.lock(two, wait=True))


class BusyComputerTests(unittest.TestCase):
    """`ps` can take too long to answer when the computer is busy. A running program is then still running."""

    def test_a_start_time_that_cant_be_read_is_not_an_end(self):
        me, was = os.getpid(), system.born(os.getpid())
        self.assertTrue(system.same(me, was))
        self.assertFalse(system.same(me, "Mon Jan 1 00:00:00 2001"))      # a later program with the same number
        with mock.patch.object(system, "born", lambda pid: ""):
            self.assertTrue(system.same(me, was))
            import harness
            import hubs
            seat = {"pid": me, "born": was, "host": platform.node(), "beat": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            self.assertEqual(hubs.stopped(mock.Mock(c=lambda *a: 240), seat), "")
            with tempfile.TemporaryDirectory() as d:
                log = Path(d) / "s.log"
                log.with_suffix(".pid").write_text(json.dumps({"pid": me, "born": was}))
                self.assertEqual(harness.session_state("background", str(Path(d) / "s.exit"))[0], "working")


class BackgroundTests(unittest.TestCase):
    def test_what_a_command_leaves_in_the_background_goes_on(self):
        """A setup step may start a database: the end of the step isn't the end of that."""
        with tempfile.TemporaryDirectory() as d:
            code = "import os, pathlib, time; pathlib.Path('pid').write_text(str(os.getpid())); time.sleep(30)"
            r = system.run(f'"{Path(sys.executable).as_posix()}" -c "{code}" >/dev/null 2>&1 </dev/null & sleep 2', d, dict(os.environ), 60)
            self.assertEqual(r.returncode, 0, r.stdout)
            pid = int((Path(d) / "pid").read_text())
            time.sleep(0.5)
            there = system.alive(pid)
            if there:
                os.kill(pid, signal.SIGTERM)
                self.assertTrue(wait_for(lambda: not system.alive(pid), 10))
            self.assertTrue(there)

    @unittest.skipUnless(system.WINDOWS, "the Store's stand-in")
    def test_the_stores_python_is_passed_over(self):
        import on_windows as W
        with tempfile.TemporaryDirectory() as d:
            apps = Path(d) / "WindowsApps"
            apps.mkdir()
            shutil.copy(shutil.which("where"), apps / "python3.exe")       # a program that fails when it is asked to be Python
            path = f"{apps}{os.pathsep}{Path(sys.executable).parent}"
            with mock.patch.dict(os.environ, {**home(d), "PATH": path}):
                self.assertNotEqual(system.python(), "python3")
                env = W.tools({"PATH": path})
                self.assertTrue(env["PATH"].startswith(str(Path.home() / ".weave" / "bin")))


class CommandTests(unittest.TestCase):
    def test_the_shell_is_sh_everywhere(self):
        with tempfile.TemporaryDirectory(prefix="a b \u00e9") as d:
            for n in ("one.txt", "two.txt"):
                Path(d, n).write_text("")
            env = {**system.tools(dict(os.environ)), "SAID": "caf\u00e9 \u2192"}
            r = system.run("""ls *.txt | wc -l; echo "$SAID"; test -f 'one.txt' && python3 -c 'print("a b", "x\\"y")'""", d, env, 30)
            self.assertEqual(r.stdout.split("\n"), [r.stdout.split("\n")[0], "caf\u00e9 \u2192", 'a b x"y', ""], r.stdout)
            self.assertEqual(r.stdout.split()[0], "2")

    def test_a_printed_command_runs_as_printed(self):
        words = ["plain", "a b", "caf\u00e9", "it's", 'x"y', "$HOME", "*", "a=b", "x,y:z"]
        line = system.join([Path(sys.executable), "-c", "import sys, json; print(json.dumps(sys.argv[1:]))", *words])
        self.assertEqual(json.loads(system.run(line, None, dict(os.environ), 30).stdout), words)
        with tempfile.TemporaryDirectory(prefix="a b ") as d:
            line = system.there(d, system.join([sys.executable, "-c", "import os; print(os.getcwd())"]))
            self.assertEqual(os.path.realpath(system.run(line, None, dict(os.environ), 30).stdout.strip()), os.path.realpath(d))

    @unittest.skipUnless(system.WINDOWS, "PowerShell")
    def test_a_printed_command_runs_in_powershell_too(self):
        words = ["plain", "a b", "it's", "$HOME", "*", "a=b", "x,y:z", "@a", "C:/a,b/c d"]
        line = system.join(["python", "-c", "import os, sys, json; print(json.dumps([os.environ['WEAVE_ROOT'], *sys.argv[1:]]))", *words])
        for root in ("C:/a/b", "C:/it's $x"):
            r = subprocess.run(["powershell", "-NoProfile", "-Command", system.from_elsewhere(root, line)], capture_output=True, text=True, timeout=60)
            self.assertEqual(json.loads(r.stdout or "[]"), [root, *words], r.stderr)

    @unittest.skipUnless(system.WINDOWS, "cmd scripts are for Windows")
    def test_a_program_from_npm_gets_its_text_whole(self):
        """npm puts a `.cmd` file on PATH, and cmd would cut a brief off at its first line end (ADR-0041)."""
        with tempfile.TemporaryDirectory(prefix="a b ") as d:
            (Path(d) / "node_modules/x").mkdir(parents=True)
            (Path(d) / "node_modules/x/cli.js").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
            quick.launcher(Path(d) / "node.exe", [sys.executable])
            (Path(d) / "tool.cmd").write_text('@ECHO off\nSET dp0=%~dp0\nendLocal & goto #_undefined_# 2>NUL || "%_prog%"  "%dp0%\\node_modules\\x\\cli.js" %*\n')
            args = ["-p", "one\ntwo & 50% \"x\""]
            p = system.start([str(Path(d) / "tool.cmd"), *args], stdout=subprocess.PIPE)
            self.assertEqual(json.loads(p.communicate(timeout=60)[0]), args)
            (Path(d) / "other.cmd").write_text("@echo %*\n")
            with self.assertRaisesRegex(OSError, "is a cmd script"):
                system.start([str(Path(d) / "other.cmd"), *args])
            self.assertIn(b"plain", system.start([str(Path(d) / "other.cmd"), "plain"], stdout=subprocess.PIPE).communicate(timeout=60)[0])

    def test_a_command_from_a_setting_is_split(self):
        self.assertEqual(system.split("codex-acp --flag 'a b'"), ["codex-acp", "--flag", "a b"])
        with tempfile.TemporaryDirectory(prefix="a b ") as d:
            exe = str(fake_bin(Path(d), "tool"))
            self.assertEqual(system.split(exe), [exe])              # a path with a space in it, and nothing else
            self.assertEqual([x.replace("\\", "/") for x in system.split(system.quote(exe) + " acp")], [exe.replace("\\", "/"), "acp"])


class TimerTests(unittest.TestCase):
    """The scheduler is a stand-in here; the real ones were tried by hand (docs/DESIGN.md)."""

    def test_the_timer_is_put_in_and_taken_away(self):
        with tempfile.TemporaryDirectory(prefix="a b \u00e9") as d:
            d = Path(d)
            (d / "bin").mkdir()
            for n in ("launchctl", "systemctl", "schtasks"):
                fake_bin(d / "bin", n, f"echo \"$*\" >> '{d}/said'")
            env = {**os.environ, **home(d), "PATH": path_of(d / "bin", *SYSTEM_DIRS)}
            env.pop("XDG_CONFIG_HOME", None)
            argv, extra = [sys.executable, "x y/loom.py", "50% $HOME \"q\"", "caf\u00e9"], {"PATH": "/a b:/c%d", "WEAVE_HARNESS": "claude-code"}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(system.timer_missing(), "")
                self.assertFalse(system.timer_there())
                self.assertFalse(system.timer_remove())
                self.assertEqual(system.timer_install(argv, extra, d / "log", 600), "")
                self.assertTrue(system.timer_there())
                self.assertEqual(timer_runs(), (argv, extra))
                system.timer_start()
                self.assertTrue(system.timer_remove())
                self.assertFalse(system.timer_there())
                self.assertEqual([p for p in d.rglob("*queue*")], [])
            said = (d / "said").read_text()
            for w in {"mac": ["bootstrap gui/", "kickstart gui/", "bootout gui/"], "linux": ["daemon-reload", "enable weave-queue.timer", "start --no-block", "disable --now"],
                      "windows": ["/Create /TN weave-queue /XML", "/Run /TN weave-queue", "/Delete /TN weave-queue /F"]}[system.NAME]:
                self.assertIn(w, said)

    def test_a_timer_that_no_longer_runs_is_told_from_one_that_does(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "bin").mkdir()
            fake_scheduler(d / "bin", d)
            env = {**os.environ, **home(d), "PATH": path_of(d / "bin", *SYSTEM_DIRS)}
            env.pop("XDG_CONFIG_HOME", None)
            with mock.patch.dict(os.environ, env, clear=True), mock.patch("time.sleep"):
                for which in ("queue", "helper"):
                    self.assertEqual(system.timer_state(which), "none")
                    self.assertEqual(system.timer_install([sys.executable], {}, d / "log", 600, which), "")
                    self.assertEqual(system.timer_state(which), "running")
                    if system.NAME != "mac":
                        (d / "off").touch()                      # disabled, or without a next start
                        self.assertEqual(system.timer_state(which), "stopped")
                        (d / "off").unlink()
                    (d / "loaded").unlink()
                    self.assertEqual(system.timer_state(which), "stopped")
                    self.assertIn("installed but not running, so nothing starts by itself. To start it: X", system.timer_said(which, "minute", "X"))
                    self.assertTrue(system.timer_there(which))         # `loom uninstall` still finds it
                    with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("x", 1)):
                        self.assertEqual(system.timer_state(which), "unknown")
                    self.assertTrue(system.timer_remove(which))
                    self.assertEqual(system.timer_state(which), "none")

    @unittest.skipUnless(system.WINDOWS, "Task Scheduler")
    def test_a_timer_that_stays_is_said_to_be_there(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "bin").mkdir()
            fake_bin(Path(d) / "bin", "schtasks", 'case "$*" in */Delete*) exit 1;; esac')
            with mock.patch.dict(os.environ, {**home(d), "PATH": path_of(Path(d) / "bin", *SYSTEM_DIRS)}):
                self.assertEqual(system.timer_install([sys.executable], {}, Path(d) / "log", 600), "")
                self.assertFalse(system.timer_remove())
                self.assertTrue(system.timer_there())

    def test_a_scheduler_that_refuses_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "bin").mkdir()
            for n in ("launchctl", "systemctl", "schtasks"):
                fake_bin(Path(d) / "bin", n, 'case "$*" in *show-environment*) exit 0;; esac; echo "not allowed" >&2; exit 5')
            with mock.patch.dict(os.environ, {**home(d), "PATH": path_of(Path(d) / "bin", *SYSTEM_DIRS), "XDG_CONFIG_HOME": ""}), mock.patch("time.sleep"):
                self.assertIn("not allowed", system.timer_install([sys.executable], {}, Path(d) / "log", 600))
                self.assertFalse(system.timer_there())


class ZoneTests(unittest.TestCase):
    def check(self):
        for name, there, utc in (("Asia/Singapore", (2027, 1, 3, 14), "2027-01-03T06:00"), ("Asia/Kolkata", (2026, 12, 28, 12), "2026-12-28T06:30"),
                                 ("America/New_York", (2026, 7, 1, 15), "2026-07-01T19:00"), ("America/New_York", (2026, 12, 28, 15), "2026-12-28T20:00"),
                                 ("Europe/London", (2026, 7, 1, 12), "2026-07-01T11:00"), ("Australia/Lord_Howe", (2027, 1, 3, 12), "2027-01-03T01:00"),
                                 ("Australia/Lord_Howe", (2026, 7, 1, 12), "2026-07-01T01:30"), ("UTC", (2026, 7, 1, 12), "2026-07-01T12:00")):
            with self.subTest(name, there=there):
                at = dt.datetime(*there, tzinfo=system.zone(name))
                self.assertEqual(at.astimezone(dt.timezone.utc).isoformat()[:16], utc)
                back = dt.datetime.fromtimestamp(at.timestamp(), system.zone(name))
                self.assertEqual(back.replace(tzinfo=None), dt.datetime(*there))
        for name in ("Mars/Base", "", "../etc", "PM"):
            self.assertIsNone(system.zone(name), name)

    def test_a_zone_by_name_is_right_in_summer_and_winter(self):
        self.check()

    @unittest.skipUnless(system.WINDOWS, "Windows has time zones Python doesn't look at")
    def test_windows_own_zones_do_where_python_has_no_data(self):
        with mock.patch("zoneinfo.ZoneInfo", side_effect=zoneinfo.ZoneInfoNotFoundError("no data")):
            self.check()


class AppendTests(unittest.TestCase):
    def test_lines_written_at_the_same_time_all_arrive_whole(self):
        """Several commands add to weave's record at once, and others read it meanwhile."""
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "events.jsonl"
            log.touch()
            code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import textio as T\n"
                    "for i in range(150): T.append(sys.argv[2], json.dumps([int(sys.argv[3]), i, 'x' * (i % 90)]))")
            ps = [subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS), str(log), str(n)], stderr=subprocess.PIPE) for n in range(6)]
            while any(p.poll() is None for p in ps):
                log.read_bytes()
                time.sleep(0.005)
            self.assertEqual([p.communicate()[1] for p in ps], [b""] * 6)
            got = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(sorted(x[:2] for x in got), [[n, i] for n in range(6) for i in range(150)])


class SourceTests(unittest.TestCase):
    def test_every_file_and_pipe_names_its_encoding(self):
        """Windows reads and writes another one unless told (Python 3.11 to 3.14)."""
        bad = []
        for f in sorted(SCRIPTS.glob("*.py")):
            for c in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if not isinstance(c, ast.Call):
                    continue
                name = c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")
                owner = getattr(getattr(c.func, "value", None), "id", "")
                keys = {k.arg: k.value for k in c.keywords}
                texts = [a.value for a in [*c.args, *([keys["mode"]] if "mode" in keys else [])] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                if name in ("read_text", "write_text") and owner != "MA" and "encoding" not in keys or \
                        name in ("open", "fdopen") and owner not in ("webbrowser", "tarfile", "zipfile", "lzma", "gzip") and "encoding" not in keys \
                        and not any("b" in x and len(x) < 4 for x in texts) and not any(isinstance(a, ast.Attribute) and a.attr.startswith("O_") for a in ast.walk(c)) or \
                        ("text" in keys or "universal_newlines" in keys) and "encoding" not in keys and name in ("run", "Popen", "check_output"):
                    bad.append(f"{f.name}:{c.lineno}")
        self.assertEqual(bad, [])

    def test_the_repo_holds_no_links(self):
        """Git for Windows checks one out as a line of text."""
        r = subprocess.run(["git", "ls-files", "-s"], cwd=REPO, capture_output=True, encoding="utf-8")
        if r.returncode:
            self.skipTest("not a clone")
        self.assertEqual([x for x in r.stdout.splitlines() if x.startswith("120000")], [])

    def test_each_skill_starts_loom(self):
        for s in ("unravel", "weave-help", "weave-move", "weave-pause"):
            r = subprocess.run([sys.executable, str(REPO / "skills" / s / "scripts/loom.py"), "help"], capture_output=True, encoding="utf-8", cwd=quick.scratch())
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_only_system_knows_the_parts(self):
        for f in SCRIPTS.glob("*.py"):
            if f.name != "system.py" and not f.name.startswith("on_"):
                self.assertNotRegex(f.read_text(encoding="utf-8"), r"(?m)^\s*(import|from) on_\w+", f.name)


if __name__ == "__main__":
    unittest.main()
