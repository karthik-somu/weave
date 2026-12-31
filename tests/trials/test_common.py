"""The base of the trial scripts. Run: python3 -m unittest discover -s tests/trials -p "test_common.py" """
from __future__ import annotations

import contextlib
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import quick  # noqa: E402,F401  (an empty home for this process: nothing here touches that of whoever runs the tests)

import computers  # noqa: E402
import leftovers  # noqa: E402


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
    open(os.environ["TRIAL_STARTED"], "w").close()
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


if __name__ == "__main__":
    unittest.main()
