"""The test runner leaves nothing behind (v0.34, section 6): it says what a run left, ends what a stopped run started, and keeps a failed
test's files. Each test here runs parallel.py on a few sample tests in a throwaway folder.
Run: python3 -m unittest discover -s tests -p "test_leave_nothing.py"
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

import parallel
import quick
import system

RUNNER = Path(__file__).resolve().parent / "parallel.py"
SLEEP = "import time; time.sleep(120)"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.tests, self.tmp, self.notes, self.claude = (self.dir / x for x in ("tests", "tmp", "notes", "claude"))
        for d in (self.tests, self.tmp, self.notes, self.claude / "projects"):
            d.mkdir(parents=True)
        self.env = {**os.environ, "TMPDIR": str(self.tmp), "TMP": str(self.tmp), "TEMP": str(self.tmp),
                    "CLAUDE_CONFIG_DIR": str(self.claude), "NOTES": str(self.notes)}
        self.addCleanup(self.end_what_is_noted)

    def sample(self, body: str, name: str = "test_sample") -> None:
        head = ("import os, subprocess, sys, tempfile, time, unittest\nfrom pathlib import Path\n"
                "NOTES = Path(os.environ['NOTES'])\n"
                "def note(name, pid): (NOTES / name).write_text(str(pid))\n"
                f"SLEEP = {SLEEP!r}\n"
                "def sleeper(**kw):\n"
                "    return subprocess.Popen([sys.executable, '-c', SLEEP], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)\n\n"
                "class T(unittest.TestCase):\n")
        (self.tests / f"{name}.py").write_text(head + textwrap.indent(textwrap.dedent(body), "    "), encoding="utf-8")

    def command(self, *args: str) -> list[str]:
        return [sys.executable, str(RUNNER), "--tests", str(self.tests), "-j", "2", *args]

    def run_tests(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(self.command(*args), env=self.env, capture_output=True, encoding="utf-8", errors="replace", timeout=120)

    def noted(self, name: str) -> int:
        return int((self.notes / name).read_text())

    def end_what_is_noted(self):
        for f in self.notes.glob("*"):
            # 0 would be this whole process group
            if f.read_text().isdigit() and int(f.read_text()) > 1 and system.alive(int(f.read_text())):
                try:
                    os.kill(int(f.read_text()), 9)
                except OSError:
                    pass

    def there(self, pid: int) -> bool:
        """Is it still running? Asked of Linux itself: a small image has no `ps`, and then every process would seem gone."""
        if os.path.isdir("/proc/self"):
            try:
                return Path(f"/proc/{pid}/stat").read_text(errors="replace").rpartition(")")[2].split()[0] != "Z"
            except OSError:
                return False
        return bool(system.born(pid)) and "<defunct>" not in system.table().get(pid, (0, "", ""))[1]

    def gone(self, pid: int, seconds: float = 10) -> bool:
        end = time.time() + seconds
        while self.there(pid):
            if time.time() > end:
                return False
            time.sleep(0.1)
        return True


LEAVES = """
def test_leaves(self):
    d = tempfile.mkdtemp(prefix='left-folder-')
    Path(d, 'a file').write_text('x')
    own = {} if os.name == 'nt' else {'start_new_session': True}
    note('child', sleeper(**own).pid)
    records = Path(os.environ['CLAUDE_CONFIG_DIR'], 'projects')
    for folder in (d, tempfile.gettempdir()):          # a Session in a folder the test made, and in the test's own
        (records / __import__('re').sub(r'[^A-Za-z0-9]', '-', folder)).mkdir()
"""

EACH_LEAVES = """
def test_a(self): note('a', sleeper().pid)
def test_b(self): pass
def test_c(self): note('c', sleeper().pid)
"""


class LeftTests(Base):
    def test_a_left_folder_and_process_fail_the_run(self):
        self.sample(LEAVES)
        r = self.run_tests()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"folder .*left-folder-.*test_sample\.T\.test_leaves")
        # Windows doesn't tell another program's command line: there it is the program's name
        command = re.escape(Path(sys.executable).stem) + "  " if system.WINDOWS else r".*time\.sleep.*"
        self.assertRegex(r.stdout, rf"process {self.noted('child')} {command}\(test_sample\.T\.test_leaves\)")
        self.assertRegex(r.stdout, r"app record .*left-folder-")
        run = re.search(r"folder .*(weave-run-\w+)\W\d+\Wleft-folder-", r.stdout)[1]
        self.assertRegex(r.stdout, rf"app record .*{run}-\d+  \(test_sample\.T\.test_leaves\)")     # the same name in both
        self.assertIn("FAILED", r.stdout)
        self.assertTrue(self.gone(self.noted("child")), "the run ends what it names")
        self.assertEqual(list(self.tmp.glob("*")), [], "and removes its own folders")

    def test_each_left_process_is_named_with_the_test_that_started_it(self):
        self.sample(EACH_LEAVES)
        r = self.run_tests("-j", "1")                       # one worker runs all three, one after the other
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for name in ("a", "c"):
            self.assertRegex(r.stdout, rf"process {self.noted(name)} .*\(test_sample\.T\.test_{name}\)")
        self.assertNotIn("(test_sample.T.test_b)", r.stdout)

    @unittest.skipIf(system.WINDOWS, "the test above asks Windows itself")
    def test_on_windows_a_left_process_has_its_programs_name_and_its_test(self):
        """Windows itself is a stand-in here: which processes are in a worker's job, and its table of parents, names and starts."""
        self.sample(EACH_LEAVES)
        late = subprocess.Popen([sys.executable, "-c", SLEEP])          # started by what test_a left, after the last test
        self.addCleanup(late.wait)
        self.addCleanup(late.kill)
        with mock.patch.dict(os.environ, {**self.env, "PARALLEL_KEPT": str(self.tmp / "kept")}):
            run = parallel.Run(self.tests, 1)
            self.addCleanup(system.rmtree, run.folder, ignore_errors=True)
            self.addCleanup(run.stop)
            tested = []

            def table():
                worker = run.workers[0].p.pid
                rows = {worker: (os.getpid(), "python", "100"), 999999: (worker, "conhost", "101")}
                rows.update({self.noted(n): (worker, "python", at) for n, at in (("a", "102"), ("c", "104")) if (self.notes / n).exists()})
                if len(tested) == 3:
                    rows[late.pid] = (self.noted("a"), "git", "99999")
                return rows

            with (mock.patch.object(parallel, "WINDOWS", True), mock.patch.object(parallel, "_in_job", lambda p: set(table())),
                  mock.patch.object(system, "table", table), mock.patch.object(system, "born", lambda pid: table().get(pid, (0, "", ""))[2])):
                run.run([f"test_sample.T.test_{n}" for n in "abc"], tested.append)
                left = run.left_behind()
            for pipe in (run.workers[0].p.stdin, run.workers[0].p.stdout):
                pipe.close()
        self.assertEqual([r["bad"] for r in tested], [[], [], []])
        self.assertEqual(sorted(left), sorted([("test_sample.T.test_a", f"process {self.noted('a')} python"),
                                               ("test_sample.T.test_a", f"process {late.pid} git"),
                                               ("test_sample.T.test_c", f"process {self.noted('c')} python")]))

    def test_a_run_has_a_name_that_a_record_spells_the_same(self):
        """Claude Code writes a `-` for all but letters and digits, so a `_` in the name would read differently there."""
        for _ in range(50):
            run = parallel.Run(self.tests, 1)
            self.addCleanup(system.rmtree, run.folder)
            self.assertRegex(run.name, r"^weave-run-[a-z0-9]+$")

    @unittest.skipIf(system.WINDOWS, "Windows has no `ps`")
    def test_a_left_process_is_found_without_ps(self):
        self.env["PATH"] = str(self.notes)                  # a small Linux image has no `ps`; a Mac has it, but not on this PATH
        self.sample("""
            def test_leaves(self):
                note('child', sleeper(start_new_session=True).pid)
            """)
        r = self.run_tests()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, rf"process {self.noted('child')} .*time\.sleep.*test_sample\.T\.test_leaves")

    def test_a_python_with_no_sitecustomize_of_its_own_starts_quietly(self):
        self.sample("""
            def test_starts_one(self):
                code = ("import os, sys; sys.path[:] = [os.environ['PYTHONPATH'].split(os.pathsep)[0]] + "
                        "[p for p in sys.path if not os.path.exists(os.path.join(p, 'sitecustomize.py'))]; import sitecustomize")
                r = subprocess.run([sys.executable, '-S', '-c', code], capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stderr), (0, ''))
            """)
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_folder_made_elsewhere_is_named_too(self):
        elsewhere = self.dir / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "theirs").write_text("x")
        self.sample(f"""
            def test_makes_one_elsewhere(self):
                code = 'import tempfile, sys; tempfile.mkdtemp(prefix="short.", dir=sys.argv[1]); tempfile.mkdtemp(dir=sys.argv[1], prefix="gone.")'
                subprocess.run([sys.executable, '-c', code + '; import os; [os.rmdir(os.path.join(sys.argv[1], x)) for x in os.listdir(sys.argv[1]) if x.startswith("gone.")]',
                                {str(elsewhere)!r}], check=True)
            """)
        r = self.run_tests()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"folder .*elsewhere.short\..*test_sample\.T\.test_makes_one_elsewhere")
        self.assertNotIn("gone.", r.stdout)
        self.assertEqual([p.name for p in elsewhere.iterdir()], ["theirs"])

    def test_a_run_that_leaves_nothing_passes(self):
        self.sample("""
            def test_tidy(self):
                with tempfile.TemporaryDirectory() as d:
                    Path(d, 'a file').write_text('x')
                p = sleeper()
                p.kill()
                p.wait()
            """)
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Left behind", r.stdout)
        self.assertEqual(list(self.tmp.glob("*")), [])

    def test_others_are_not_counted(self):
        foreign = self.tmp / "weave-run-of-someone-else"
        foreign.mkdir()
        (foreign / "theirs").write_text("x")
        (self.claude / "projects" / "-tmp-weave-run-of-someone-else").mkdir()
        other = subprocess.Popen([sys.executable, "-c", SLEEP])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.sample("""
            def test_waits_for_the_other_run(self):
                with tempfile.TemporaryDirectory() as d:
                    p = sleeper()
                    (NOTES / f'here-{os.getpid()}').write_text('')
                    end = time.time() + 60
                    while len(list(NOTES.glob('here-*'))) < 2 and time.time() < end:
                        time.sleep(0.05)
                    self.assertEqual(len(list(NOTES.glob('here-*'))), 2)
                    time.sleep(1)
                    p.kill()
                    p.wait()
            """)
        runs = [subprocess.Popen(self.command(), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8") for _ in range(2)]
        said = [p.communicate(timeout=120)[0] for p in runs]
        self.assertEqual([p.returncode for p in runs], [0, 0], said)
        self.assertIsNone(other.poll())
        self.assertTrue((foreign / "theirs").exists())


    def test_others_in_the_runs_folder_are_left_alone(self):
        """Someone's shell that went there to look, or a `tail` of a file in it: neither ended nor counted."""
        self.sample("""
            def test_waits(self):
                (NOTES / 'part').write_text(tempfile.gettempdir())
                os.replace(NOTES / 'part', NOTES / 'slot')
                end = time.time() + 60
                while not (NOTES / 'go').exists() and time.time() < end:
                    time.sleep(0.05)
            """)
        run = subprocess.Popen(self.command(), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        end = time.time() + 60
        while not (self.notes / "slot").exists():
            self.assertLess(time.time(), end, "the sample test didn't get going")
            time.sleep(0.05)
        slot = (self.notes / "slot").read_text()
        others = {"one in the folder": subprocess.Popen([sys.executable, "-c", SLEEP], cwd=slot, env={**os.environ, "PWD": slot, "OLDPWD": slot}),
                  "one that names a file there": subprocess.Popen([sys.executable, "-c", SLEEP, os.path.join(slot, "a log")])}
        for p in others.values():
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        (self.notes / "go").write_text("")
        said = run.communicate(timeout=120)[0]
        self.assertEqual(run.returncode, 0, said)
        self.assertNotIn("Left behind", said)
        for which, p in others.items():
            self.assertIsNone(p.poll(), f"{which} was ended")


STAYS = """
def test_stays(self):
    own = {} if os.name == 'nt' else {'start_new_session': True}
    d = tempfile.mkdtemp()
    child = sleeper(cwd=d, **own)
    note('child', child.pid)
    code = ('import subprocess, sys, time; p = subprocess.Popen([sys.executable, "-c", sys.argv[1]]); '
            'open(sys.argv[2], "w").write(str(p.pid)); time.sleep(120)')
    note('middle', subprocess.Popen([sys.executable, '-c', code, SLEEP, str(NOTES / 'grandchild')]).pid)
    note('worker', os.getpid())
    while not (NOTES / 'grandchild').exists() or not (NOTES / 'grandchild').read_text():
        time.sleep(0.05)
    (NOTES / 'ready').write_text('')
    child.wait()
    self.fail('what this test waits for ended')
"""


class StopTests(Base):
    def test_a_stopped_run_ends_its_workers(self):
        ways = {"interrupt": signal.CTRL_BREAK_EVENT if system.WINDOWS else signal.SIGINT, "kill": signal.SIGTERM}
        if not system.WINDOWS:
            ways.update({"a closed terminal": signal.SIGHUP, "kill -9": signal.SIGKILL})
        self.sample(STAYS)
        for way, sig in ways.items():
            with self.subTest(way):
                for f in self.notes.glob("*"):
                    f.unlink()
                flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if system.WINDOWS else {}
                p = subprocess.Popen(self.command(), env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
                self.addCleanup(p.wait)
                self.addCleanup(p.kill)
                end = time.time() + 60
                while not (self.notes / "ready").exists():
                    self.assertLess(time.time(), end, "the sample test didn't get going")
                    time.sleep(0.05)
                began = time.time()
                p.send_signal(sig)
                self.assertNotEqual(p.wait(10), 0)
                for name in ("worker", "child", "middle", "grandchild"):
                    self.assertTrue(self.gone(self.noted(name), max(0.0, began + 10 - time.time())), f"{way}: {name} is still alive")
                if system.WINDOWS and sig == signal.SIGTERM:       # Windows ends the workers with the runner: none is left to tidy
                    continue
                while (left := list(self.tmp.glob("weave-run-*"))) and time.time() < began + 10:
                    time.sleep(0.1)
                self.assertEqual(left, [], f"{way}: the run's folder stayed")
                self.assertEqual(list(self.tmp.glob("weave-failed-tests/*")), [], f"{way}: a stopped test didn't fail")
                for d in left + list(self.tmp.glob("weave-failed-tests")):
                    system.rmtree(d, ignore_errors=True)

    @unittest.skipIf(system.WINDOWS, "Windows ends the workers with the runner: none is left to tidy")
    def test_a_run_killed_as_its_workers_start_leaves_no_folder(self):
        """Each worker finds the runner gone only when it says that it is there."""
        (self.tests / "quick.py").write_text("import os, pathlib, time\nrunner = os.getppid()\n"
                                             "pathlib.Path(os.environ['NOTES'], f'starts-{os.getpid()}').write_text(str(os.getpid()))\n"
                                             "while os.getppid() == runner: time.sleep(0.001)\n", encoding="utf-8")
        self.sample("def test_one(self): pass\ndef test_two(self): pass\n")
        p = subprocess.Popen(self.command(), env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        end = time.time() + 60
        while len(workers := [f for f in self.notes.glob("starts-*") if f.read_text()]) < 2:
            self.assertLess(time.time(), end, "the workers didn't start")
            time.sleep(0.05)
        began = time.time()
        p.kill()
        p.wait()
        for f in workers:
            self.assertTrue(self.gone(int(f.read_text()), max(0.0, began + 10 - time.time())))
        self.assertEqual(list(self.tmp.glob("weave-run-*")), [])


class FailedTests(Base):
    def test_failed_tests_files_stay(self):
        body = """
            def test_files(self):
                with tempfile.TemporaryDirectory() as d:
                    Path(d, 'evidence.txt').write_text('what went wrong')
                    self.assertFalse((NOTES / 'fail').exists())
            """
        self.sample(body)
        (self.notes / "fail").write_text("")
        r = self.run_tests()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        found = list(self.tmp.rglob("evidence.txt"))
        self.assertEqual([f.read_text() for f in found], ["what went wrong"])
        self.assertIn(str(found[0].parents[1]), r.stdout)
        self.assertNotIn("Left behind", r.stdout)

        (self.notes / "fail").unlink()
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(list(self.tmp.rglob("evidence.txt")), [])


if __name__ == "__main__":
    unittest.main()
