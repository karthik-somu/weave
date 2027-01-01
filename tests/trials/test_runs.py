"""Tests for the reusable trial scripts (v0.34/16).
Run: python3 -m unittest discover -s tests/trials -p "test_runs.py"
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]

import quick  # noqa: E402,F401  (an empty home for this process)
import leftovers  # noqa: E402

SCRIPTS = (
    "autorun.py",
    "lock.py",
    "copies_trial.py",
    "secrets_trial.py",
    "limit.py",
    "phone_trial.py",
)
AGENTS = ("claude", "codex", "agy", "opencode", "gemini", "t3", "orca", "hc")


class RunsTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="trial-runs-")
        self.addCleanup(d.cleanup)
        self.top = Path(os.path.realpath(d.name))
        self.tmp = self.top / "tmp"
        self.tmp.mkdir()
        self.calls = self.top / "agent-calls.log"
        self.bins = self.top / "bin"
        self.bins.mkdir()
        for name in AGENTS:
            quick.fake_bin(
                self.bins,
                name,
                f'printf "%s %s\\n" "{name}" "$*" >> {quick.slash(self.calls)}\nexit 0\n',
            )

    def run_script(self, name: str, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = {
            **os.environ,
            "PATH": quick.path_of(self.bins, os.environ.get("PATH", "")),
            "TMPDIR": str(self.tmp),
            "TMP": str(self.tmp),
            "TEMP": str(self.tmp),
        }
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(HERE / name), *args],
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=60,
        )

    def test_set_up_only(self):
        weave_modules = {p.name for p in (REPO / "skills" / "weave" / "scripts").glob("*.py")}
        for name in SCRIPTS:
            with self.subTest(script=name):
                self.calls.unlink(missing_ok=True)
                self.assertNotIn(name, weave_modules)
                help_res = self.run_script(name, "--help")
                self.assertEqual(help_res.returncode, 0, help_res.stdout + help_res.stderr)
                self.assertIn("plan", help_res.stdout.lower(), f"{name} --help must say what it uses of the plan")

                res = self.run_script(name, "--set-up-only")
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertFalse(self.calls.exists(), f"{name} --set-up-only started an agent: {self.calls.read_text() if self.calls.exists() else ''}")
                self.assertEqual(list(self.tmp.iterdir()), [], f"{name} --set-up-only left files behind")
                self.assertEqual(leftovers._listed(), {}, f"{name} --set-up-only left entries in leftovers")


if __name__ == "__main__":
    unittest.main()
