"""learn.py (v0.34): what past work shows. Made-up projects in a throwaway home; nothing real is read or written."""
from __future__ import annotations

import json
import os
import shutil
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import quick  # noqa: F401  (an empty home for the process, and the scripts on the path)
import learn


def ts(n: int) -> str:
    return f"2026-05-01T{n // 3600:02d}:{n // 60 % 60:02d}:{n % 60:02d}Z"


class Project:
    """A record as weave writes one, with only what a test needs."""

    def __init__(self, root: Path, born: int = 0):
        self.root, self.n = root, born
        (root / ".orchestrator").mkdir(parents=True)
        self.event("warp", None, harness="claude-code")

    def event(self, ev: str, ticket: str | None, **data) -> None:
        self.n += 60
        rec = {"ts": ts(self.n), "ev": ev, "ticket": ticket, "role": "orchestrator", "agent": "queue", "session": "",
               "harness": "claude-code", **({"data": data} if data else {})}
        with open(self.root / ".orchestrator" / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def ticket(self, tid: str, title: str = "A made-up title", size: str = "S", types: str = "code", attempts: int = 0) -> str:
        feature, num = tid.split("/")
        d = self.root / ".orchestrator" / "features" / feature / "issues"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{num}-made-up.md").write_text(
            f"# {num}: {title}\n\n**Type:** {types}\n\n**Size:** {size}\n\n**Attempts:** {attempts}\n", encoding="utf-8")
        return tid

    def move(self, tid: str, frm: str, to: str, reason: str = "", **data) -> None:
        self.event("transition", tid, frm=frm, to=to, reason=reason, **data)

    def build(self, tid: str, model: str = "opus", harness: str = "claude-code", role: str = "implementer") -> None:
        self.event("shuttle", tid, role=role, agent_id=f"{role}-{model}", harness=harness, model=model)
        self.move(tid, "READY", "IN_PROGRESS")
        self.move(tid, "IN_PROGRESS", "AWAITING_VERIFICATION", "worker reports done")

    def finish(self, tid: str) -> None:
        self.move(tid, "AWAITING_VERIFICATION", "VERIFIED", "machine checks, Reviewer passed")
        self.move(tid, "VERIFIED", "INTEGRATED", "merged")

    def done(self, tid: str, model: str = "opus", **ticket) -> str:
        self.ticket(tid, **ticket)
        self.build(tid, model)
        self.finish(tid)
        return tid


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.home = self.dir / "home"
        (self.home / ".weave").mkdir(parents=True)
        env = mock.patch.dict(os.environ, quick.home(self.home))
        env.start()
        self.addCleanup(env.stop)
        cwd = mock.patch.object(Path, "cwd", return_value=self.dir)      # never the folder the tests run in
        cwd.start()
        self.addCleanup(cwd.stop)

    def project(self, name: str = "made-up-shop", born: int = 0) -> Project:
        return Project(self.dir / name, born)


class Rows(Base):
    def test_right_the_first_time(self):
        p = self.project()
        p.done("f/01", size="M", types="code, doc")
        rework = p.ticket("f/02", attempts=1)
        p.build(rework)
        p.move(rework, "AWAITING_VERIFICATION", "REWORK", "verification failed")
        p.build(rework)
        p.finish(rework)
        conflict = p.ticket("f/03")
        p.build(conflict)
        note = p.root / "conflict-darn.md"
        note.write_text("# Integration notes: f/03\n\n_now_\n\nMerging `a` into `b` conflicts. Rebase.\n", encoding="utf-8")
        p.move(conflict, "AWAITING_VERIFICATION", "VERIFIED")
        p.move(conflict, "VERIFIED", "REWORK", "integration failed", notes="conflict-darn.md")
        p.build(conflict)
        p.finish(conflict)
        limit = p.ticket("f/04")
        p.event("shuttle", limit, role="implementer", agent_id="a1", harness="claude-code", model="opus")
        p.move(limit, "READY", "IN_PROGRESS")
        p.move(limit, "IN_PROGRESS", "PAUSED", "session ended without a note")
        p.event("session-over", limit, role="implementer", limit=True)
        p.build(limit)
        p.finish(limit)
        suite = p.ticket("f/05")
        p.build(suite)
        note = p.root / "suite-darn.md"
        note.write_text("# Integration notes: f/05\n\n_now_\n\nAfter merging into `b`, the suite fails on `x`:\n", encoding="utf-8")
        p.move(suite, "AWAITING_VERIFICATION", "VERIFIED")
        p.move(suite, "VERIFIED", "REWORK", "integration failed", notes="suite-darn.md")
        p.build(suite)
        p.finish(suite)
        p.ticket("f/06")
        p.build("f/06")                       # not finished

        got = learn.rows(p.root)
        self.assertEqual([r["right"] for r in got], [True, False, True, True, False])
        first = got[0]
        self.assertEqual((first["agent"], first["model"], first["kind"], first["size"], first["seconds"], first["cost"], first["estimate"]),
                         ("claude-code", "opus", "code+doc", "M", 60, None, None))

    def test_two_models(self):
        p = self.project()
        two = p.ticket("f/01")
        p.build(two, "opus")
        p.move(two, "AWAITING_VERIFICATION", "REWORK", "verification failed")
        p.build(two, "sonnet")
        p.finish(two)
        high = p.ticket("f/02")               # another model wrote its tests, which is not building it
        p.build(high, "fable", role="test-author")
        p.build(high, "opus")
        p.finish(high)

        got = learn.rows(p.root)
        self.assertEqual([(r["agent"], r["model"]) for r in got], [(None, None), ("claude-code", "opus")])

    def test_a_copied_project_counts_once(self):
        p = self.project()
        p.done("f/01")
        self.assertEqual(len(learn.rows(p.root)), 1)
        copy = self.dir / "trial"
        shutil.copytree(p.root, copy)
        (copy / ".orchestrator" / "copy.json").write_text('{"kind": "test"}', encoding="utf-8")
        with open(copy / ".orchestrator" / "events.jsonl", "r+", encoding="utf-8") as f:
            text = f.read()
            f.seek(0)
            f.write(text.replace("f/01", "f/09"))       # what was only tried there
        self.assertEqual(len(learn.rows(copy)), 1)
        moved = self.dir / "moved-shop"
        p.root.rename(moved)
        self.assertEqual(len(learn.rows(moved)), 1)
        plain = self.dir / "plain-copy"
        shutil.copytree(moved, plain)
        self.assertEqual(len(learn.rows(plain)), 1)
        shutil.rmtree(moved)
        shutil.rmtree(plain)
        self.assertEqual(len(learn.rows()), 1)          # gone, and still counted

    def test_projects_come_from_weaves_records(self):
        a, b = self.project("one"), self.project("two", born=5)
        a.done("f/01")
        b.done("f/01")
        (self.home / ".weave" / "queue.json").write_text(json.dumps({"root": str(a.root)}), encoding="utf-8")
        (self.home / ".weave" / "busy").mkdir()
        (self.home / ".weave" / "busy" / "x.json").write_text(json.dumps({"root": str(b.root)}), encoding="utf-8")
        self.assertEqual(len(learn.rows()), 2)

    def test_from_a_worktree(self):
        p = self.project()
        p.done("f/01")
        wt = self.dir / "made-up-shop.weave" / "f-02"
        wt.mkdir(parents=True)
        (wt / ".git").write_text(f"gitdir: {p.root / '.git' / 'worktrees' / 'f-02'}\n", encoding="utf-8")
        with mock.patch.object(Path, "cwd", return_value=wt):
            self.assertEqual(len(learn.rows()), 1)

    def test_nothing_private(self):
        p = self.project("secret-client-shop")
        tid = p.ticket("hidden-feature/01", title="Launch the unannounced thing")
        p.event("spend", None, session="x", usd=5)
        p.build(tid)
        p.finish(tid)
        ref = p.root / ".orchestrator" / "features" / "hidden-feature" / "sessions" / "01-implementer-d1.exit"
        p.event("spent", None, session=str(ref), usd=1.5)
        with mock.patch.object(socket, "socket", side_effect=AssertionError("a request")):
            got = learn.rows(p.root)
            learn.took("full", 12.0, True)
        self.assertEqual(got[0]["cost"], 1.5)
        for name in ("tickets.json", "times.json"):
            text = (self.home / ".weave" / "learn" / name).read_text(encoding="utf-8")
            for private in ("secret-client-shop", "hidden-feature", "unannounced", str(self.dir), "made-up"):
                self.assertNotIn(private, text, name)
        self.assertEqual(got[0]["feature"], learn.feature_key(p.root, "hidden-feature"))


class Times(Base):
    def test_took(self):
        learn.took("check", 10, True)
        learn.took("check", 30, True)
        learn.took("check", 999, False)
        learn.took("full", 200, True, computer="ubuntu")
        learn.took("setup", 7, False)
        self.assertEqual(learn.times(), {"main": {"check": [10, 30]}, "ubuntu": {"full": [200]}})
        with self.assertRaises(ValueError):
            learn.took("a title", 1, True)


class Broken(Base):
    def test_old_and_broken_records(self):
        p = self.project()
        p.done("f/01")
        log = p.root / ".orchestrator" / "events.jsonl"
        with open(log, "a", encoding="utf-8") as f:
            f.write('[1]\n{"ev": "transition"}\n{"ts": "x", "ev": "transition", "ticket": "f/01", "data": "old"}\n{"ts": "2026-')
        p.done("f/02")                       # the next event starts on a line of its own in weave; here it is after the broken one
        for n in range(3, 4100):
            p.done(f"f/{n:02d}")
        shutil.rmtree(p.root / ".orchestrator" / "features" / "f" / "issues")      # the Ticket files are gone
        nothing = self.dir / "empty"
        (nothing / ".orchestrator").mkdir(parents=True)                              # and a project without a log
        self.assertGreater(len(log.read_text(encoding="utf-8").splitlines()), 20_000)
        start = time.monotonic()
        got = learn.rows(p.root)
        learn.rows(nothing)
        self.assertLess(time.monotonic() - start, 5)
        self.assertGreaterEqual(len(got), 4096)


if __name__ == "__main__":
    unittest.main()
