"""learn_show.py (v0.34): `weave status learned`. Made-up numbers and projects in a throwaway home."""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import quick
import learn_show
import textio as T


class Case(unittest.TestCase):
    """An empty home, and a folder that is no project, so that nothing real is read."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        env = mock.patch.dict(os.environ, quick.home(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        self.rows: dict[str, dict] = {}

    def made(self, n: int, right: int, model: str = "opus", agent: str = "claude-code", kind: str = "code",
             seconds: int | None = 600, **more) -> None:
        """`n` made-up finished Tickets, `right` of them the first time, as learn.py keeps them."""
        for i in range(n):
            key = f"row{len(self.rows)}"
            self.rows[key] = {"agent": agent, "model": model, "kind": kind, "size": "S", "right": i < right, "seconds": seconds,
                              "cost": None, "estimate": None, "feature": "f", "at": f"2026-05-01T00:00:{len(self.rows):05d}Z", **more}
        d = self.home / ".weave" / "learn"
        d.mkdir(parents=True, exist_ok=True)
        T.write(d / "tickets.json", json.dumps(self.rows))

    def shown(self, loom=None) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            learn_show.command(loom, ["status", "learned"])
        return out.getvalue()


class Numbers(Case):
    def test_the_table(self):
        self.made(2, 2, seconds=60)
        self.made(2, 1, seconds=900)
        self.made(3, 1, model="sonnet", kind="doc", seconds=None)
        out = self.shown()
        self.assertIn("code\n  opus (claude-code): 4 finished, 3 right the first time (75%), usually 8 min", out)
        self.assertIn("doc\n  sonnet (claude-code): 3 finished, 1 right the first time (33%), usual time unknown", out)

    def test_nine_and_ten(self):
        self.made(9, 9, model="opus")
        self.made(9, 0, model="sonnet")
        out = self.shown()
        self.assertEqual(2, out.count("too early to judge"))
        self.assertNotIn("weave settings model", out)

        self.rows.clear()
        self.made(10, 8, model="opus")
        self.made(10, 6, model="sonnet")
        out = self.shown()
        self.assertNotIn("too early", out)
        self.assertIn("Consider opus for code work: it was right the first time 80% of the time (8 of 10), sonnet 60% (6 of 10).", out)
        self.assertEqual(1, out.count("weave settings model claude-code sonnet opus"))

        self.rows.clear()
        self.made(20, 15, model="opus")           # 75% against 60%: too small a lead
        self.made(10, 6, model="sonnet")
        self.assertNotIn("Consider", self.shown())

        self.rows.clear()
        self.made(9, 9, model="opus")             # the better one has too few
        self.made(10, 0, model="sonnet")
        self.assertNotIn("Consider", self.shown())

        self.rows.clear()
        self.made(10, 10, model="gpt", agent="codex")   # another agent's model can't take the place of this one
        self.made(10, 0, model="sonnet")
        self.assertNotIn("Consider", self.shown())


if __name__ == "__main__":
    unittest.main()
