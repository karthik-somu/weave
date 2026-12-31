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
from test_helper import Pair
from test_loom import L, LoomTestCase
from test_treadle import QueueCase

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
        with mock.patch.object(os, "cpu_count", return_value=6), mock.patch.object(limits.F, "memory", return_value=0):
            self.assertEqual(limits.power(), (6, None))
            self.assertEqual(limits.suggested(), 3)

    def test_suggested_formula_and_bounds(self):
        import limits
        cases = [
            ((1, 2), 1),
            ((2, 4), 1),
            ((4, 6), 1),
            ((4, 8), 2),
            ((8, 8), 2),
            ((8, 16), 4),
            ((11, 18), 4),
            ((12, 24), 6),
            ((16, 18), 4),
            ((64, 128), 6),
            ((2, None), 1),
            ((8, None), 4),
            ((32, None), 6),
            ((8, 0), 4),
        ]
        for (cpus, gb), want in cases:
            with self.subTest(cpus=cpus, gb=gb):
                with mock.patch.object(limits, "power", return_value=(cpus, gb)):
                    self.assertEqual(limits.suggested(), want)

    def test_sessions_uses_user_setting_or_suggested(self):
        import limits
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, home(d)), mock.patch.object(limits, "power", return_value=(8, 32)):
                self.assertEqual(limits.sessions(), 4)
                p = Path(d) / ".weave" / "limits.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"sessions": 2}), encoding="utf-8")
                self.assertEqual(limits.sessions(), 2)
                p.write_text(json.dumps({"sessions": 0}), encoding="utf-8")
                self.assertEqual(limits.sessions(), 4)
                p.write_text("{not json", encoding="utf-8")
                self.assertEqual(limits.sessions(), 4)


class HelperCountTests(unittest.TestCase):
    def test_a_helper_that_is_turned_off_holds_no_place(self):
        import helper
        import limits
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, home(d)), mock.patch.object(system, "timer_remove"):
            (Path(d) / ".weave/helper").mkdir(parents=True)
            limits.note(limits.HELPER, 2, 240)
            self.assertEqual(limits.elsewhere("another"), 2)
            helper.switch(False, {"name": "pc", "off": False})
            self.assertEqual(limits.elsewhere("another"), 0)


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


class SessionLimitDispatchTests(LoomTestCase):
    def set_limit(self, n: int | str) -> None:
        self.loom("limits", "--sessions", str(n))

    def test_lower_of_concurrency_and_computer_limit_wins_and_says_which(self):
        self.set_config("concurrency = 3", "concurrency = 3")
        self.ticket("ui", 1, "A", owns="src/a.py")
        self.ticket("ui", 2, "B", owns="src/b.py")
        self.ticket("ui", 3, "C", owns="src/c.py")
        self.loom("thread", "ui", "--approve")

        # computer limit (1) < [run] concurrency (3)
        self.set_limit(1)
        front = [l.split("\t")[0] for l in self.loom("shuttle", "--frontier").splitlines() if "\t" in l]
        self.assertEqual(front, ["ui/01"])
        self.loom("shuttle", "ui/01")
        out = self.loom("shuttle", "--frontier")
        self.assertIn("ui/02 waits", out)
        self.assertIn("this computer's limit", out)
        err = self.loom("shuttle", "ui/02", ok=False)
        self.assertIn("this computer's limit", err)

        # [run] concurrency (1) < computer limit (4)
        self.set_limit(4)
        self.set_config("concurrency = 3", "concurrency = 1")
        out = self.loom("shuttle", "--frontier")
        self.assertIn("ui/02 waits", out)
        self.assertIn("[run] concurrency (1)", out)
        err = self.loom("shuttle", "ui/02", ok=False)
        self.assertIn("[run] concurrency (1)", err)

    def test_sessions_of_another_project_and_of_a_helper_count_too(self):
        self.ticket("alpha", 1, "One", "`src/one.py`")
        self.loom("thread", "alpha", "--approve")
        self.loom("limits", "--sessions", "2")
        busy = Path(self.env["HOME"]) / ".weave" / "busy"
        busy.mkdir(parents=True, exist_ok=True)
        other = self.repo.parent / "other"
        other.mkdir()
        row = lambda **k: json.dumps({"root": str(other), "sessions": 2, "until": time.time() + 600, **k})
        (busy / "aaaa.json").write_text(row())
        out = self.loom("shuttle", "alpha/01", ok=False)
        self.assertIn("2 of them in other projects", out)
        self.assertIn("this computer's limit", self.loom("shuttle", "--frontier"))
        (busy / "aaaa.json").write_text(row(until=time.time() - 1))         # a project nobody opened again holds nothing for ever
        self.assertIn("alpha/01", self.loom("shuttle", "alpha/01"))
        mine = [json.loads(f.read_text()) for f in busy.glob("*.json") if f.name != "aaaa.json"]
        self.assertEqual([(Path(m["root"]).name, m["sessions"]) for m in mine], [(self.repo.name, 1)])

    def test_reviewers_and_provers_count_toward_computer_limit(self):
        self.set_limit(1)
        self.ticket("ui", 1, "A", owns="src/a.py")
        self.ticket("ui", 2, "B", owns="src/b.py")
        self.loom("thread", "ui", "--approve")
        self.loom("shuttle", "ui/01")
        self.implement("ui/01", {"src/a.py": "a = 1\n"})
        self.loom("inspect", "ui/01")

        # Reviewer running on this computer uses the 1 Session slot
        self.loom("inspect", "ui/01", "--brief")
        out = self.loom("shuttle", "--frontier")
        self.assertNotIn("ui/02\t", out)
        self.assertIn("this computer's limit", out)
        self.assertIn("this computer's limit", self.loom("shuttle", "ui/02", ok=False))

        # Finish ui/01's review so a build can start, then Reviewer of ui/02 is blocked while build runs
        self.loom("inspect", "ui/01", "--review", "pass")
        self.loom("shuttle", "ui/02")
        self.implement("ui/02", {"src/b.py": "b = 1\n"})
        self.loom("inspect", "ui/02")
        self.ticket("ui", 3, "C", owns="src/c.py")
        self.loom("thread", "ui", "--approve")
        self.loom("shuttle", "ui/03")
        err = self.loom("inspect", "ui/02", "--brief", ok=False)
        self.assertIn("this computer's limit", err)

    def test_prover_brief_respects_computer_limit_without_mutating_round(self):
        self.set_limit(1)
        self.ticket("ui", 1, "A", owns="src/a.py")
        p = self.repo / ".orchestrator/features/ui/issues/01-a.md"
        p.write_text(p.read_text(encoding="utf-8") + "\n**Proof:** `true`\n", encoding="utf-8")
        self.ticket("ui", 2, "B", owns="src/b.py")
        self.loom("thread", "ui", "--approve")
        self.loom("shuttle", "ui/01")
        self.implement("ui/01", {"src/a.py": "a = 1\n"})
        self.loom("inspect", "ui/01")
        self.loom("shuttle", "ui/02")
        err = self.loom("inspect", "ui/01", "--proof", "--brief", ok=False)
        self.assertIn("this computer's limit", err)
        # Round should not have recorded proof_start since dispatch was refused
        lm = L.Loom(root=self.repo)
        self.assertNotIn("proof_start", lm.round(lm.ticket("ui/01")))

    def test_machine_main_cap_keeps_working_within_computer_limit(self):
        cfg = self.repo / ".orchestrator" / "config.toml"
        base = cfg.read_text(encoding="utf-8") + '\n[machine.mini]\ncap = 2\nharnesses = ["claude-code"]\n'
        with mock.patch.dict(os.environ, home(self.base / "a home")):
            self.set_limit(4)

            cfg.write_text(base, encoding="utf-8")
            self.assertEqual(L.Loom(root=self.repo).machines["main"].cap, 4)

            cfg.write_text(base + "\n[machine.main]\ncap = 0\n", encoding="utf-8")
            self.assertEqual(L.Loom(root=self.repo).machines["main"].cap, 0)

            cfg.write_text(base + "\n[machine.main]\ncap = 1\n", encoding="utf-8")
            self.assertEqual(L.Loom(root=self.repo).machines["main"].cap, 1)

            self.set_limit(2)
            cfg.write_text(base + "\n[machine.main]\ncap = 5\n", encoding="utf-8")
            self.assertEqual(L.Loom(root=self.repo).machines["main"].cap, 2)


class UnattendedLimitTests(QueueCase):
    def test_builds_and_computer_limit_are_separate_limits(self):
        self.plan("Login form", "Session cookie")
        self.start()
        self.loom("limits", "--sessions", "1")
        (self.ctl / "does").write_text(json.dumps({"auth/01 implementer": "wait"}), encoding="utf-8")
        out = self.loom("treadle", "--step")
        self.assertEqual(sum(self.state(f"auth/0{n}")["state"] == "IN_PROGRESS" for n in (1, 2)), 1)
        self.assertIn("this computer's limit", out)
        (self.ctl / "go").touch()
        self.assertIn("the run is over", self.steps())          # or its Session goes on after the test


def hold_suite_in_subprocess(home_dir: Path, what: str, log: Path, held: Path, go: Path) -> subprocess.Popen:
    code = (
        "import pathlib, sys, time\n"
        f"sys.path.insert(0, {str(SCRIPTS)!r})\n"
        "import limits\n"
        "what, log, held, go = sys.argv[1:5]\n"
        "with limits.suite_turn(wait=True, what=what):\n"
        "    with open(log, 'a', encoding='utf-8') as f: f.write('other:in\\n')\n"
        "    pathlib.Path(held).touch()\n"
        "    while not pathlib.Path(go).exists(): time.sleep(0.02)\n"
        "    with open(log, 'a', encoding='utf-8') as f: f.write('other:out\\n')\n"
    )
    env = {**os.environ, **home(home_dir)}
    p = subprocess.Popen([sys.executable, "-c", code, what, str(log), str(held), str(go)], env=env)
    end = time.time() + 10
    while not held.exists() and time.time() < end:
        time.sleep(0.02)
    return p


def wait_for_text(path: Path, needle: str, timeout: float = 15.0) -> str:
    end = time.time() + timeout
    while time.time() < end:
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace")
            if needle in text:
                return text
        time.sleep(0.05)
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


class SuiteSerializationTests(LoomTestCase):
    def test_interactive_bind_waits_for_suite_turn(self):
        log, held, go, out_file = self.base / "suite.log", self.base / "held", self.base / "go", self.base / "bind.out"
        suite_cmd = f'python3 -c "open({log.as_posix()!r}, \'a\', encoding=\'utf-8\').write(\'bind:in\\nbind:out\\n\')"'
        self.set_config("suite = []", f"suite = [{json.dumps(suite_cmd)}]")
        self.ticket("auth", 1, "Login form", owns="src/login_form.py")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "ok = True\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")

        p = hold_suite_in_subprocess(self.base / "a home", "other-proj main", log, held, go)
        self.addCleanup(lambda: (p.kill(), p.wait()) if p.poll() is None else None)
        self.assertTrue(held.exists())

        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator")
        with open(out_file, "w", encoding="utf-8") as fh:
            b = subprocess.Popen([sys.executable, str(RUN_LOOM), "bind", "auth/01"], cwd=self.repo, env=env,
                                 stdout=fh, stderr=subprocess.STDOUT)
            self.addCleanup(lambda: (b.kill(), b.wait()) if b.poll() is None else None)
            seen = wait_for_text(out_file, "waiting for another full test run")
            self.assertIn("other-proj main", seen)
            self.assertIsNone(b.poll())
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["other:in"])
            go.touch()
            p.wait(timeout=10)
            self.assertEqual(b.wait(timeout=20), 0, out_file.read_text(encoding="utf-8"))
        text = out_file.read_text(encoding="utf-8")
        self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["other:in", "other:out", "bind:in", "bind:out"])
        self.assertEqual(text.count("waiting for another full test run"), 1, text)


class UnattendedSuiteSerializationTests(QueueCase):
    def test_unattended_verified_merge_waits_for_suite_turn(self):
        log, held, go, out_file = self.base / "suite.log", self.base / "held", self.base / "go", self.base / "run.out"
        suite_cmd = f'python3 -c "open({log.as_posix()!r}, \'a\', encoding=\'utf-8\').write(\'run:in\\nrun:out\\n\')"'
        self.set_config('suite = ["true"]', f"suite = [{json.dumps(suite_cmd)}]")
        self.plan("Login form")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "ok = True\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.assertEqual(self.state("auth/01")["state"], "VERIFIED")
        self.start()

        p = hold_suite_in_subprocess(self.home, "other-proj run", log, held, go)
        self.addCleanup(lambda: (p.kill(), p.wait()) if p.poll() is None else None)
        self.assertTrue(held.exists())

        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", PYTHONUNBUFFERED="1")
        with open(out_file, "w", encoding="utf-8") as fh:
            q = subprocess.Popen([sys.executable, str(RUN_LOOM), "treadle", "--step"], cwd=self.repo, env=env,
                                 stdout=fh, stderr=subprocess.STDOUT)
            self.addCleanup(lambda: (q.kill(), q.wait()) if q.poll() is None else None)
            wait_for_text(out_file, "waiting for another full test run")
            self.assertIsNone(q.poll())
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["other:in"])
            go.touch()
            p.wait(timeout=10)
            self.assertEqual(q.wait(timeout=20), 0, out_file.read_text(encoding="utf-8"))
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["other:in", "other:out", "run:in", "run:out"])
        text = out_file.read_text(encoding="utf-8")
        self.assertEqual(text.count("waiting for another full test run"), 1, text)
        self.assertIn("other-proj run", text)


class HelperSuiteSerializationTests(Pair):
    def test_helper_suite_run_waits_for_suite_turn(self):
        log, held, go, out_file = self.base / "suite.log", self.base / "held", self.base / "go", self.base / "helper.out"
        suite_cmd = f'python3 -c "open({log.as_posix()!r}, \'a\', encoding=\'utf-8\').write(\'helper:in\\nhelper:out\\n\')"'
        self.set_config('suite = ["true"]', f"suite = [{json.dumps(suite_cmd)}]")
        self.pair()
        self.ticket("auth", 1, "Login form", verify=suite_cmd)
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        # Step 1: start the session on the Helper (fake app completes immediately, phase becomes "running")
        self.beat()

        # Now hold suite_turn on the Helper's home before step 2 watches & finishes (runs checks)
        p = hold_suite_in_subprocess(self.far, "other-proj helper", log, held, go)
        self.addCleanup(lambda: (p.kill(), p.wait()) if p.poll() is None else None)
        self.assertTrue(held.exists())

        with open(out_file, "w", encoding="utf-8") as fh:
            h = subprocess.Popen([sys.executable, str(RUN_LOOM), "heddle", "--step"], cwd=self.far, env=self.far_env,
                                 stdout=fh, stderr=subprocess.STDOUT)
            self.addCleanup(lambda: (h.kill(), h.wait()) if h.poll() is None else None)
            seen = wait_for_text(out_file, "waiting for another full test run")
            self.assertIn("other-proj helper", seen)
            self.assertIsNone(h.poll())
            self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["other:in"])
            go.touch()
            p.wait(timeout=10)
            self.assertEqual(h.wait(timeout=20), 0, out_file.read_text(encoding="utf-8"))
        self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ["other:in", "other:out", "helper:in", "helper:out"])
        text = out_file.read_text(encoding="utf-8")
        self.assertEqual(text.count("waiting for another full test run"), 1, text)


if __name__ == "__main__":
    unittest.main()
