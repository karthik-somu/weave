"""The base of the trial scripts. Run: python3 -m unittest discover -s tests/trials -p "test_common.py" """
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import quick  # noqa: E402,F401  (an empty home for this process: nothing here touches that of whoever runs the tests)

import common  # noqa: E402
import computers  # noqa: E402
import leftovers  # noqa: E402
import system  # noqa: E402


def call(main, *args, **kw) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = main(list(args), **kw)
    return code, out.getvalue()


# The tests of a made-up commit: they say what they were told to and end with the code they were told to
FAKE_TESTS = """\
import os, sys, time
print("test_made_up ... ran")
if os.environ.get("TRIAL_STARTED"):
    with open(os.environ["TRIAL_STARTED"] + ".part", "w") as f:
        f.write(str(os.getpid()))
    os.replace(f.name, os.environ["TRIAL_STARTED"])
    time.sleep(120)
code = int(sys.argv[2]) if len(sys.argv) > 2 else 0
if code:
    print("=" * 70 + "\\nFAIL: test_made_up\\nit broke")
sys.exit(code)
"""


class TrialTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="trial-tests-")
        self.addCleanup(d.cleanup)
        self.top = Path(os.path.realpath(d.name))
        self.tmp = self.top / "tmp"
        self.tmp.mkdir()

    def made_up_repo(self) -> Path:
        repo = self.top / "made-up"
        if not repo.exists():
            shutil.copytree(HERE.parents[1] / "skills" / "weave" / "scripts", repo / "skills" / "weave" / "scripts",
                            ignore=shutil.ignore_patterns("__pycache__"))
            (repo / "tests").mkdir()
            (repo / "tests" / "parallel.py").write_text(FAKE_TESTS)
            quick.sh("git init -q && git add -A && git -c user.name=trial -c user.email=trial commit -qm trial", repo)
        return repo

    def stand_in_ssh(self) -> None:
        """An ssh that runs the command here, and a private file with a computer that is reached with it."""
        quick.fake_bin(self.top, "ssh", f'printf "%s\\n" "$@" > {quick.slash(self.top / "asked")}\nfor last; do :; done\nexec sh -c "$last"')
        was = os.environ["PATH"]
        os.environ["PATH"] = quick.path_of(self.top, was)
        self.addCleanup(os.environ.__setitem__, "PATH", was)
        f = Path.home() / ".weave" / "trials.toml"
        f.parent.mkdir(exist_ok=True)
        f.write_text(f'[computers.made-up]\nssh = "made-up-box"\nsystem = "linux"\nfolder = "{quick.slash(self.tmp)}"\n'
                     f'python = "{quick.slash(sys.executable)}"\n')
        self.addCleanup(f.unlink)

    def test_without_the_private_file(self):
        code, said = call(computers.main, "made-up-box")
        self.assertNotEqual(code, 0)
        self.assertIn(str(Path.home() / ".weave" / "trials.toml"), said)
        self.assertIn("[computers.made-up-linux]", said)
        self.assertIn('wsl = "Ubuntu"', said)

    def test_exit_code_and_time(self):
        self.stand_in_ssh()
        repo = self.made_up_repo()
        code, said = call(computers.main, "made-up", "7", repo=repo)
        self.assertEqual(code, 7, said)
        self.assertIn("FAIL: test_made_up", said)
        self.assertRegex(said, r"Exit code 7 after \d+s on made-up")
        self.assertEqual((self.top / "asked").read_text().split("\n")[:3], ["-o", "BatchMode=yes", "made-up-box"])
        self.assertEqual(list(self.tmp.iterdir()), [])
        code, said = call(computers.main, "made-up", repo=repo)
        self.assertEqual(code, 0, said)
        self.assertNotIn("test_made_up ... ran", said)       # only failures and the sum

    def test_the_command_for_wsl(self):
        self.assertEqual(computers.command({"ssh": "made-up", "system": "linux", "wsl": "Ubuntu"})[-1],
                         f'wsl.exe -d Ubuntu --exec bash -lc "python3 -c \'{computers.BOOT}\'"')

    def assert_nothing_left(self):
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertEqual(leftovers._listed(), {})

    def test_everything_is_cleared(self):
        for end in (None, RuntimeError, KeyboardInterrupt):
            with self.subTest(end=end), contextlib.suppress(RuntimeError, KeyboardInterrupt):
                with common.workspace(str(self.tmp)) as root:
                    repo = root / "repo"
                    repo.mkdir()
                    quick.sh("git init -q && git -c user.name=trial -c user.email=trial commit -qm trial --allow-empty "
                             "&& git checkout -qb apart && git -c user.name=trial -c user.email=trial commit -qm apart --allow-empty", repo)
                    (repo / "not-committed").write_text("made by the trial")
                    with common.running([sys.executable, "-c", "import time; time.sleep(120)"], root) as p:
                        if end:
                            raise end
                        system.end_tree(p, hard=True)
            self.assert_nothing_left()
            self.assertIsNotNone(p.poll())
        repo = self.made_up_repo()
        for code in ("0", "3"):       # `this` computer, through the script
            with mock.patch.dict(os.environ, {"TMPDIR": str(self.tmp), "TMP": str(self.tmp), "TEMP": str(self.tmp)}):
                self.assertEqual(call(computers.main, "this", code, repo=repo)[0], int(code))
            self.assert_nothing_left()

    @unittest.skipIf(system.WINDOWS, "a test can't press Ctrl+C there")
    def test_everything_is_cleared_when_the_script_is_stopped(self):
        repo = self.made_up_repo()
        started = self.top / "started"
        env = {**os.environ, "TMPDIR": str(self.tmp), "TRIAL_STARTED": str(started)}
        script = f"import sys; sys.path[:0] = [{str(HERE)!r}]; import computers, pathlib; sys.exit(computers.main(['this'], repo=pathlib.Path({str(repo)!r})))"
        for how in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):        # SIGKILL: the script can't do anything any more
            with self.subTest(how=how):
                p = subprocess.Popen([sys.executable, "-c", script], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.addCleanup(p.kill)
                self.until(started.exists)
                pid = int(started.read_text())
                p.send_signal(how)
                said = p.communicate(timeout=60)[0].decode()
                self.assertEqual(p.returncode, -how if how == signal.SIGKILL else 130, said)
                self.until(lambda: not system.alive(pid) and not list(self.tmp.iterdir()) and not leftovers._listed())
                started.unlink()

    def until(self, true):
        end = time.monotonic() + 30
        while not true():
            self.assertLess(time.monotonic(), end, f"waited in vain; in the folder: {list(self.tmp.iterdir())}")
            time.sleep(0.05)

    def projects(self, *args) -> subprocess.CompletedProcess:
        env = {**os.environ, "TMPDIR": str(self.tmp), "TMP": str(self.tmp), "TEMP": str(self.tmp)}
        return subprocess.run([sys.executable, str(HERE / "projects.py"), *args], env=env, capture_output=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, timeout=120)

    def test_a_throwaway_home_is_used(self):
        look = ("import json, os, pathlib, subprocess; h = pathlib.Path.home(); print(json.dumps(dict(home=str(h), here=os.getcwd(), "
                "claude=os.environ['CLAUDE_CONFIG_DIR'], weave=(h / '.weave/app/skills/weave/scripts/loom.py').is_file(), "
                "skill=(h / '.claude/skills/weave/SKILL.md').is_file(), repos=sorted(os.listdir()), "
                "git=subprocess.run(['git', 'config', '--global', '-l'], capture_output=True, text=True).stdout)))")
        (Path.home() / ".gitconfig").write_text("[user]\n\tname = the real one\n")
        self.addCleanup((Path.home() / ".gitconfig").unlink)
        for kind, weave, repos in (("home", True, None), ("group", False, ["app", "lib"]), ("project", False, ["..", "app.py"])):
            with self.subTest(kind=kind):
                r = self.projects(kind, "--", sys.executable, "-c", look)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                seen = json.loads(r.stdout.strip().splitlines()[-1])
                home = Path(seen["home"])
                self.assertTrue(home.is_relative_to(self.tmp), seen)
                self.assertTrue(Path(seen["claude"]).is_relative_to(home), seen)
                self.assertEqual((seen["weave"], seen["skill"], seen["git"]), (weave, weave, ""))
                if repos:
                    self.assertLessEqual(set(repos) - {".."}, set(seen["repos"]))
                self.assert_nothing_left()
        self.assertFalse((Path.home() / ".weave" / "app").exists())
        self.assertFalse((Path.home() / ".claude" / "skills").exists())

    def test_a_group_has_a_bare_remote_for_each_repo(self):
        script = "git -C app push -q && git -C app remote get-url origin && git -C lib ls-remote --heads origin"
        r = self.projects("group", "--", *system.shell(script))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"app\.git\n[0-9a-f]{40}\s+refs/heads/main")
        self.assert_nothing_left()

    def assert_the_files_are_there(self):
        """A scan of nothing finds nothing, so each file it is about has to be there."""
        for name in ("README.md", "common.py", "computers.py", "projects.py", "test_common.py"):
            f = HERE / name
            self.assertTrue(f.is_file() and f.stat().st_size, f"{name} is missing or empty")

    def test_readme_names_each_script(self):
        self.assert_the_files_are_there()
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        for name in (f.name for f in HERE.glob("*.py")):
            with self.subTest(script=name):
                self.assertIn(name, readme)

    def test_nothing_private(self):
        private = {"an address": r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "an e-mail or ssh address": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*",
                   "a home folder": r"(?:/Users|/home|[A-Za-z]:[\\/]+Users)[\\/]+\w"}
        self.assert_the_files_are_there()
        for f in HERE.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts:
                for what, pattern in private.items():
                    with self.subTest(file=f.name, what=what):
                        self.assertIsNone(re.search(pattern, f.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
