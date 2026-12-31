"""v0.33: a Session limit per computer, and one full test suite at a time. Run: python3 parallel.py -k test_limits </dev/null"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import RUN_LOOM, home, system

SCRIPTS = Path(system.__file__).parent


class HardwareAndFormulaTests(unittest.TestCase):
    def test_power_reads_this_computer(self):
        import limits
        cpus, gb = limits.power()
        self.assertIsInstance(cpus, int)
        self.assertGreaterEqual(cpus, 1)
        self.assertIsInstance(gb, int)
        self.assertGreaterEqual(gb, 1)

    def test_power_handles_unreadable_memory(self):
        import limits
        with mock.patch.object(os, "cpu_count", return_value=12), mock.patch.object(system, "memory", return_value=0):
            self.assertEqual(limits.power(), (12, None))
            self.assertEqual(limits.suggested(), 3)

    def test_suggested_formula_and_bounds(self):
        import limits
        cases = [
            ((1, 2), 1),
            ((2, 4), 1),
            ((4, 6), 1),
            ((8, 16), 2),
            ((10, 16), 2),
            ((11, 18), 2),
            ((12, 24), 3),
            ((16, 18), 3),
            ((16, 32), 4),
            ((16, 64), 4),
            ((32, 64), 6),
            ((64, 128), 6),
            ((2, None), 1),
            ((16, None), 4),
            ((32, None), 6),
            ((16, 0), 4),
        ]
        for (cpus, gb), want in cases:
            with self.subTest(cpus=cpus, gb=gb):
                with mock.patch.object(limits, "power", return_value=(cpus, gb)):
                    self.assertEqual(limits.suggested(), want)

    def test_sessions_uses_user_setting_or_suggested(self):
        import limits
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, home(d)), mock.patch.object(limits, "power", return_value=(16, 32)):
                self.assertEqual(limits.sessions(), 4)
                p = Path(d) / ".weave" / "limits.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"sessions": 2}), encoding="utf-8")
                self.assertEqual(limits.sessions(), 2)
                p.write_text(json.dumps({"sessions": 0}), encoding="utf-8")
                self.assertEqual(limits.sessions(), 4)
                p.write_text("{not json", encoding="utf-8")
                self.assertEqual(limits.sessions(), 4)

    def test_linux_proc_meminfo_parser(self):
        import on_linux
        sample = "MemTotal:       32894976 kB\nMemFree:         1000000 kB\n"
        with mock.patch.object(Path, "read_text", return_value=sample):
            self.assertEqual(on_linux.memory(), 32894976 * 1024)


class LimitsCommandTests(unittest.TestCase):
    def run_loom(self, home_dir: Path, *args: str, code: int = 0) -> str:
        env = {**os.environ, **home(home_dir)}
        r = subprocess.run([sys.executable, str(RUN_LOOM), *args], cwd=home_dir, env=env,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_limits_command_shows_and_changes_setting_outside_a_repo(self):
        with tempfile.TemporaryDirectory() as d:
            hd = Path(d)
            out = self.run_loom(hd, "limits")
            self.assertRegex(out, r"\d+ processors?")
            self.assertRegex(out, r"\d+ GB memory|memory unknown")
            self.assertIn("suggested", out)

            out = self.run_loom(hd, "limits", "--sessions", "5")
            self.assertIn("Sessions at once: 5", out)
            self.assertIn("limits.json", out)
            self.assertEqual(json.loads((hd / ".weave" / "limits.json").read_text(encoding="utf-8")), {"sessions": 5})

            out = self.run_loom(hd, "limits")
            self.assertIn("Sessions at once: 5", out)
            self.assertIn("limits.json", out)

            out = self.run_loom(hd, "limits", "--sessions", "auto")
            self.assertIn("suggested", out)
            self.assertFalse((hd / ".weave" / "limits.json").exists())

    def test_limits_command_rejects_bad_values(self):
        with tempfile.TemporaryDirectory() as d:
            hd = Path(d)
            for bad in ("0", "-2", "1.5", "many", ""):
                with self.subTest(bad=bad):
                    out = self.run_loom(hd, "limits", "--sessions", bad, code=2)
                    self.assertIn("1 or more", out)
            self.assertFalse((hd / ".weave" / "limits.json").exists())


class SuiteTurnTests(unittest.TestCase):
    def test_suite_turn_serialises_two_processes_and_says_once_what_it_waits_for(self):
        with tempfile.TemporaryDirectory() as d:
            hd = Path(d)
            log = hd / "events.log"
            held = hd / "held"
            go = hd / "go"
            code = (
                "import pathlib, sys, time\n"
                f"sys.path.insert(0, {str(SCRIPTS)!r})\n"
                "import limits\n"
                "name, log, held, go = sys.argv[1:5]\n"
                "with limits.suite_turn(wait=True, what=name):\n"
                "    with open(log, 'a', encoding='utf-8') as f: f.write(f'{name}:in\\n')\n"
                "    if held:\n"
                "        pathlib.Path(held).touch()\n"
                "        while not pathlib.Path(go).exists(): time.sleep(0.02)\n"
                "    with open(log, 'a', encoding='utf-8') as f: f.write(f'{name}:out\\n')\n"
            )
            env = {**os.environ, **home(hd)}
            p1 = subprocess.Popen([sys.executable, "-c", code, "proj-a auth/01", str(log), str(held), str(go)],
                                  env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
            self.addCleanup(lambda: (p1.kill(), p1.wait()) if p1.poll() is None else None)
            end = time.time() + 10
            while not held.exists() and time.time() < end:
                time.sleep(0.02)
            self.assertTrue(held.exists())
            p2 = subprocess.Popen([sys.executable, "-c", code, "proj-b pay/01", str(log), "", ""],
                                  env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
            self.addCleanup(lambda: (p2.kill(), p2.wait()) if p2.poll() is None else None)
            time.sleep(0.3)
            self.assertIsNone(p2.poll())                   # still waiting for proj-a
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["proj-a auth/01:in"])
            go.touch()
            o1, e1 = p1.communicate(timeout=10)
            o2, e2 = p2.communicate(timeout=10)
            self.assertEqual((p1.returncode, p2.returncode), (0, 0), e1 + e2)
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(),
                             ["proj-a auth/01:in", "proj-a auth/01:out", "proj-b pay/01:in", "proj-b pay/01:out"])
            self.assertEqual(e1.strip(), "")
            self.assertEqual(e2.count("waiting"), 1, e2)
            self.assertIn("proj-a auth/01", e2)
            self.assertTrue((hd / ".weave" / "locks" / "suite.lock").exists())

    def test_suite_turn_wait_false_returns_immediately(self):
        import limits
        with tempfile.TemporaryDirectory() as d:
            hd = Path(d)
            held = hd / "held"
            go = hd / "go"
            code = (
                "import pathlib, sys, time\n"
                f"sys.path.insert(0, {str(SCRIPTS)!r})\n"
                "import limits\n"
                "with limits.suite_turn(wait=True, what='other-proj'):\n"
                "    pathlib.Path(sys.argv[1]).touch()\n"
                "    while not pathlib.Path(sys.argv[2]).exists(): time.sleep(0.02)\n"
            )
            env = {**os.environ, **home(hd)}
            p = subprocess.Popen([sys.executable, "-c", code, str(held), str(go)], env=env)
            self.addCleanup(lambda: (p.kill(), p.wait()) if p.poll() is None else None)
            end = time.time() + 10
            while not held.exists() and time.time() < end:
                time.sleep(0.02)
            self.assertTrue(held.exists())
            with mock.patch.dict(os.environ, home(hd)):
                with limits.suite_turn(wait=False) as got:
                    self.assertFalse(got)
            go.touch()
            p.wait(timeout=10)
            with mock.patch.dict(os.environ, home(hd)):
                with limits.suite_turn(wait=False) as got:
                    self.assertTrue(got)

    def test_suite_turn_survives_a_crashed_holder(self):
        import limits
        with tempfile.TemporaryDirectory() as d:
            hd = Path(d)
            held = hd / "held"
            code = (
                "import pathlib, sys, time\n"
                f"sys.path.insert(0, {str(SCRIPTS)!r})\n"
                "import limits\n"
                "with limits.suite_turn(wait=True, what='crashed-proj'):\n"
                "    pathlib.Path(sys.argv[1]).touch()\n"
                "    time.sleep(30)\n"
            )
            env = {**os.environ, **home(hd)}
            p = subprocess.Popen([sys.executable, "-c", code, str(held)], env=env)
            end = time.time() + 10
            while not held.exists() and time.time() < end:
                time.sleep(0.02)
            self.assertTrue(held.exists())
            p.kill()                                       # abrupt crash: lock file and suite.json stay on disk
            p.wait(timeout=10)
            said: list[str] = []
            with mock.patch.dict(os.environ, home(hd)):
                with limits.suite_turn(wait=True, what="next-proj", say=said.append) as got:
                    self.assertTrue(got)
            self.assertEqual(said, [])                     # acquired right away, no wait message


if __name__ == "__main__":
    unittest.main()
