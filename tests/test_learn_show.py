"""learn_show.py (v0.34): `weave status learned`. Made-up numbers and projects in a throwaway home."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import quick
import guard
import learn
import learn_show
import loom as L
import names
import textio as T

CONFIG = """# made up
[harness.claude-code]
models = { deep = "opus", standard = "sonnet", fast = "sonnet" }  # kept
"""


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

    def project(self, *features: str) -> Path:
        """A project with only what is read here."""
        root = self.tmp / "project"
        for slug in features:
            (root / ".orchestrator" / "features" / slug).mkdir(parents=True)
        (root / ".orchestrator").mkdir(parents=True, exist_ok=True)
        T.write(root / ".orchestrator" / "config.toml", CONFIG)
        T.write(root / ".orchestrator" / "events.jsonl", '{"ts": "2026-05-01T00:00:00Z", "ev": "warp", "ticket": null}\n')
        os.chdir(root)
        return root

    def as_the_user(self) -> None:
        """Without what marks a Session that works on a Ticket, which may be set where the tests run."""
        for name in ("WEAVE_ROLE", "WEAVE_ROOT", guard.NOBODY):
            os.environ.pop(name, None)

    def files(self) -> dict[str, bytes]:
        return {str(f.relative_to(self.tmp)): f.read_bytes() for f in self.tmp.rglob("*") if f.is_file()}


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
        self.assertIn("Consider opus for code work: 80% of its Tickets were right the first time (8 of 10), against 60% for sonnet (6 of 10).", out)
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

    def test_changes_nothing(self):
        self.as_the_user()
        root = self.project("shop")
        self.made(10, 9, model="opus")
        self.made(10, 5, model="sonnet")
        loom = L.Loom(root=root)
        numbers = str(Path("home", ".weave", "learn")) + os.sep
        others = lambda: {name: data for name, data in self.files().items() if not name.startswith(numbers)}
        start = others()
        self.shown(loom)                  # the first look writes weave's own numbers and lock files, and nothing else
        self.assertEqual(start, others())
        before = self.files()
        out = self.shown(loom)
        self.assertEqual(before, self.files())
        self.assertEqual(1, out.count("weave settings"))
        self.assertIn("weave settings model claude-code sonnet opus", out)

    def test_a_name_the_shell_would_read_is_quoted(self):
        self.made(10, 9, model="opus[1m]")
        self.made(10, 5, model="sonnet[1m]")
        word = quick.system.quote
        self.assertIn(f"weave settings model claude-code {word('sonnet[1m]')} {word('opus[1m]')}", self.shown())

    def test_cost_against_estimate(self):
        root = self.project("both", "no-cost", "no-estimate", "neither", "empty")
        for slug, cost, estimate in (("both", 1.5, 1.0), ("no-cost", None, 1.0), ("no-estimate", 1.5, None), ("neither", None, None)):
            self.made(2, 2, cost=cost, estimate=estimate, feature=learn.feature_key(root, slug))
        self.made(1, 1, cost=1.0, estimate=1.0, feature=learn.feature_key(root, "half"))
        out = self.shown(L.Loom(root=root))
        self.assertIn("  both: cost $3.00, estimate $2.00", out)
        self.assertIn("  no-cost: cost unknown, estimate $2.00", out)
        self.assertIn("  no-estimate: cost $3.00, estimate unknown", out)
        self.assertIn("  neither: cost unknown, estimate unknown", out)
        self.assertNotIn("empty", out)
        self.assertIn("  both: cost $3.00, estimate $2.00 (2 finished Tickets so far)", out)
        self.assertIn("  half: ", self.shown(L.Loom(root=self.project("half"))))
        self.assertIn("(1 finished Ticket so far)", self.shown(L.Loom(root=root)))

    def test_cost_unknown_when_one_ticket_has_none(self):
        root = self.project("part")
        self.made(1, 1, cost=2.0, feature=learn.feature_key(root, "part"))
        self.made(1, 1, feature=learn.feature_key(root, "part"))
        self.assertIn("  part: cost unknown, estimate unknown", self.shown(L.Loom(root=root)))

    def test_tickets_without_a_known_model(self):
        self.made(3, 3, model=None, agent=None)
        out = self.shown()
        self.assertEqual(1, len(out.splitlines()))
        self.assertNotIn("No numbers yet", out)
        self.assertIn("Finished Tickets: 3", out)

    def test_words_reach_it(self):
        row = next(r for r in names.rows() if r.words == "status learned")
        self.assertEqual("learn_show", row.module)
        self.made(1, 1)
        out = quick.sh(f"{quick.system.quote(sys.executable)} {quick.system.quote(L.LOOM_PATH)} status learned", self.tmp)
        self.assertIn("opus (claude-code): 1 finished", out)

    def test_nothing_yet(self):
        self.assertEqual(1, len(self.shown().splitlines()))
        self.assertIn("No numbers yet", self.shown())


class UseAnotherModel(Case):
    """`weave settings model`: the command that a suggestion names."""

    def setUp(self):
        super().setUp()
        self.as_the_user()
        self.root = self.project()
        self.config = self.root / ".orchestrator" / "config.toml"

    def say(self, *words: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            learn_show.command(L.Loom(root=self.root), ["settings", "model", *words])
        return out.getvalue()

    def test_every_use_of_the_old_model_and_nothing_else(self):
        self.say("claude-code", "sonnet", "haiku")
        self.assertEqual(CONFIG.replace('"sonnet"', '"haiku"'), T.read(self.config))

    def test_a_refusal_changes_nothing(self):
        for words in (("claude-code", "gpt", "opus"), ("codex", "sonnet", "opus"), ("claude-code", "sonnet", "../x"), ("claude-code",)):
            with self.assertRaises(names.Problem):
                self.say(*words)
        self.assertEqual(CONFIG, T.read(self.config))

    def test_a_name_from_the_group_says_where_to_run_it(self):
        T.write(self.config, '[workspace]\nrepos = { web = "web" }\nrecords = "own"\n' + CONFIG)
        child = self.root / "web"
        (child / ".orchestrator").mkdir(parents=True)
        quick.sh("git init -q", child)
        T.write(child / ".orchestrator" / "config.toml", 'settings = "hub"\n')
        T.write(child / ".orchestrator" / "events.jsonl", T.read(self.root / ".orchestrator" / "events.jsonl"))
        before = self.files()
        with self.assertRaises(names.Problem) as refused:
            learn_show.command(L.Loom(root=child), ["settings", "model", "claude-code", "sonnet", "opus"])
        self.assertIn(f"run this in the group's folder, {quick.system.quote(self.root)}", str(refused.exception))
        self.assertEqual(before, self.files())

    def test_only_the_user(self):
        self.assertTrue(next(r for r in names.rows() if r.words == "settings model").user)


if __name__ == "__main__":
    unittest.main()
