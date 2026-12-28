"""v0.30: the bugs of the 2026-12-27 audit (docs/proposals/v0-30.md, section 4). Each test failed before its fix.
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import sys
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from test_loom import L, sh
from test_pause_runtime import Case
from test_treadle import QueueCase

import allowance as A  # noqa: E402  (test_loom put the scripts folder on sys.path)
import treadle as Q  # noqa: E402
import unattended as U  # noqa: E402

BAD = "caf\u00e9 \u2192 ok\n".encode("cp1252", errors="replace") + b"\xe9\xff\n"     # not UTF-8


class PackTests(Case):
    """1. `loom fibre --pack` into a folder that isn't empty."""

    def pack(self, dest: Path) -> str:
        src = self.base / "fetched" / "tdd"
        src.mkdir(parents=True, exist_ok=True)
        (src / "SKILL.md").write_text("# tdd\n")
        out = io.StringIO()
        with mock.patch.object(L, "FIBRE_ALL", ["tdd"]), mock.patch.object(L, "http_get", lambda *a: b"MIT"), \
                mock.patch.object(L, "fibre_download", lambda n, refresh: (src / "SKILL.md", {"sha": "a" * 40}, "tdd")), contextlib.redirect_stdout(out):
            L.fibre_pack(dest)
        return out.getvalue()

    def test_the_users_files_are_never_replaced(self):
        mine = self.base / "mine"
        (mine / "tdd").mkdir(parents=True)
        for f in ("tdd/notes.md", "README.md", "manifest.json"):
            (mine / f).write_text("mine")
        with self.assertRaisesRegex(L.LoomError, "isn't empty"):
            self.pack(mine)
        self.assertEqual([(mine / f).read_text() for f in ("tdd/notes.md", "README.md", "manifest.json")], ["mine"] * 3)

    def test_an_empty_folder_and_an_earlier_pack_are_fine(self):
        d = self.base / "pack"
        d.mkdir()
        self.pack(d)
        self.assertIn("Skill pack:", self.pack(d))
        self.assertTrue((d / "tdd" / "SKILL.md").exists())

    def test_a_file_the_user_added_to_a_pack_stays(self):
        d = self.base / "pack"
        self.pack(d)
        (d / "tdd" / "mine.md").write_text("mine")
        (d / "other").mkdir()
        self.pack(d)
        self.assertEqual((d / "tdd" / "mine.md").read_text(), "mine")


class NotTextTests(QueueCase):
    """2. A character that isn't UTF-8 in what a Session or a person wrote."""

    def dispatch(self):
        self.plan("Login form", "Footer")
        self.loom("shuttle", "auth/01")

    def test_a_note_is_read_and_collected(self):
        self.dispatch()
        self.implement_only("auth/01")
        (self.wt("auth/01") / ".weave/handover.md").write_bytes(b"DONE\n\n## Summary\n" + BAD)
        self.loom("pattern")
        self.assertIn("ready to be checked", self.loom("collect"))

    def implement_only(self, tid):
        wt = self.wt(tid)
        (wt / "src").mkdir(exist_ok=True)
        (wt / "src/login_form.py").write_text("x = 1\n")
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)

    def test_a_ticket_keeps_the_bytes_loom_cannot_read(self):
        self.plan("Login form", "Footer")
        p = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*.md"))
        p.write_bytes(p.read_bytes() + BAD)
        self.assertIn("auth/02", self.loom("pattern"))
        self.lm().ticket("auth/01").set_field("Snag", "x")
        self.assertIn(BAD.rstrip(b"\n"), p.read_bytes())
        self.assertIn(b"**Snag:** x", p.read_bytes())

    def test_one_unreadable_note_holds_up_only_its_ticket(self):
        self.plan("Login form", "Footer")
        self.start()
        self.does(**{"auth/01 implementer": ["badnote"] * 9})
        out = self.steps(20)
        self.assertEqual(self.state("auth/02")["state"], "INTEGRATED", out)
        self.assertIn("nothing is left that the Queue script can do without you", out)
        self.assertIn("Parked", self.lm().ticket("auth/01").text)

    def test_one_unreadable_ticket_file_holds_up_only_itself(self):
        self.plan("Login form", "Footer")
        self.start()
        p = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*.md"))
        p.unlink()
        p.mkdir()
        out = self.steps(20)
        self.assertEqual(self.state("auth/02")["state"], "INTEGRATED", out)
        self.assertNotIn("the run is over", out)
        self.assertRegex(out, r"for you: auth/01: its file can't be read")


class LimitTests(QueueCase):
    """3. Only the Harness's own message is a limit, its Allowance has to agree, and retries are capped."""
    AT = dt.datetime(2026, 12, 27, 14, 0).timestamp()

    def test_what_is_a_limit_and_what_is_talk_about_one(self):
        yes = [("claude-code", "You've hit your session limit · resets 3:45pm", 15, 45),
               ("claude-code", "You've hit your weekly limit · resets Mon 12:00am", 0, 0),
               ("claude-code", "Claude AI usage limit reached, will reset at 3pm", 15, 0),
               ("codex", "tokens used\n12\nERROR: You\u2019ve hit your usage limit. Upgrade to Plus to continue using Codex (https://chatgpt.com/explore/plus), or try again at 3:14 PM.\n", 15, 14),
               ("codex", "\x1b[31m\x1b[1mERROR:\x1b[0m You\u2019ve hit your usage limit. Try again at Dec 28th, 2026 3:14 PM.", 15, 14)]
        for name, text, h, m in yes:
            hit = A.limit_hit(text, self.AT, name)
            self.assertIsNotNone(hit, text)
            got = dt.datetime.fromtimestamp(hit[1])
            self.assertEqual((got.hour, got.minute), (h, m), text)
        self.assertEqual(A.limit_hit("ERROR: You\u2019ve hit your usage limit. Try again later.", self.AT, "codex")[1], 0)
        for name, text in [("claude-code", "The API answers 429 with 'rate limit exceeded', but my test for it fails."),
                           ("claude-code", "I couldn't finish: the usage limit check in src/limits.py is wrong.\nAll else passes."),
                           ("claude-code", "API Error: Server is temporarily limiting requests (not your usage limit)"),
                           ("codex", "test_rate_limit ... FAILED\nError: rate limit exceeded\nI could not fix it"),
                           ("codex", "You've hit your usage limit is what the page should say")]:
            self.assertIsNone(A.limit_hit(text, self.AT, name), text)

    def test_a_ticket_about_rate_limits_is_parked_like_any_other(self):
        self.plan("Login form")
        self.does(**{"auth/01 implementer": ["talk"] * 9})
        self.start()
        out = self.steps(20)
        self.assertNotIn("reached a limit", out)
        self.assertIn("Parked (crash)", self.lm().ticket("auth/01").text)

    def test_the_allowance_has_to_agree(self):
        self.plan("Login form")
        self.does(**{"auth/01 implementer": ["claims"] * 9})      # the very words, with 10% used
        self.start()
        out = self.steps(20)
        self.assertNotIn("claude-code reached a limit", out)
        self.assertEqual(self.state("auth/01")["state"], "BLOCKED", out)

    def test_an_unconfirmed_limit_is_not_retried_for_ever(self):
        self.plan("Login form")
        self.start()
        lm = self.lm()
        t = lm.ticket("auth/01")
        for _ in range(Q.UNSURE):
            lm.event("session-over", t.id, role="implementer", limit=True, sure=False)
        self.assertGreaterEqual(Q.refusals(lm, t.id)[0], Q.UNSURE)
        lm.event("session-over", t.id, role="implementer")
        self.assertEqual(Q.refusals(lm, t.id), (0, 0))


class RecordTests(Case):
    """4. A half-written last line in events.jsonl."""

    def test_an_event_after_a_torn_line_is_kept(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth")
        ev = self.repo / ".orchestrator/events.jsonl"
        with open(ev, "ab") as f:
            f.write(b'{"ts": "2026-12-27T10:00:00Z", "ev": "dispa')
        self.loom("thread", "auth", "--approve")
        self.assertEqual(self.state("auth/01")["state"], "READY")
        self.assertIn("dispa", self.loom("pattern"))                 # it says what was unreadable
        self.assertIn("events.jsonl", self.loom("pattern"))

    def test_a_torn_character_does_no_harm(self):
        with open(self.repo / ".orchestrator/events.jsonl", "ab") as f:
            f.write(b'{"ev": "x\xe2\x86')
        self.loom("pattern")
        self.loom("tie", "--reason", "lunch \u2192 back")
        self.assertIn("lunch \u2192 back", self.loom("pattern"))


class MessageTests(Case):
    """5 to 8. A normal message for files and values loom can't use."""

    def refused(self, *args, says: str = "", **kw) -> str:
        out = self.loom(*args, ok=False, **kw)
        self.assertNotIn("Traceback", out, args)
        self.assertRegex(out, r"(?m)^loom: ", args)
        self.assertIn(says, out, args)
        return out

    def test_a_mistake_in_config_names_the_file_and_line(self):
        p = self.repo / ".orchestrator/config.toml"
        good = p.read_text()
        p.write_text(good + '\n[extra]\nconcurrency = = 3\n')
        line = good.count("\n") + 3
        for args in (["pattern"], ["thread", "auth"], ["treadle"], ["rethread"], ["host"], ["warp"], ["mend"], ["skein"]):
            out = self.refused(*args, says="config.toml")
            self.assertIn(f"line {line}", out, args)

    def test_paths_that_cannot_be_read(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.loom("pick", "auth/01", role="implementer", agent="implementer-auth/01")
        ok, folder, junk = self.base / "ok.txt", self.base / "folder", self.base / "junk"
        ok.write_text("1\n")
        folder.mkdir()
        junk.write_bytes(BAD)
        for bad in (self.base / "missing", folder, junk):
            name = bad.name
            self.refused("compare", bad, ok, says=name)
            self.refused("compare", ok, bad, says=name)
            self.refused("knot", "auth/01", "--note", bad, says=name)
            self.refused("splice", "auth/01", "--note", bad, says=name)
            self.refused("snag", "auth/01", "--answer", bad, says=name)
            self.refused("spool", "--note", bad, says=name)
            self.refused("weft", bad, says=name)
        self.refused("fibre", "--pack", junk, says="junk")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        for bad in (self.base / "missing", folder, junk):
            self.refused("darn", "auth/01", "--note", bad, says=bad.name)
            self.refused("inspect", "auth/01", "--human", "fail", "--note", bad, says=bad.name)

    def test_broken_files_of_the_record_name_themselves(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        for f in self.repo.glob(".orchestrator/claims/auth*"):
            f.write_text("{half")
            self.assertNotIn("Traceback", self.loom_any("pattern"))
            self.assertNotIn("Traceback", self.loom_any("rethread"))
        m = self.repo / ".orchestrator/weave-map.md"
        for body in (BAD, b"\x00\x01"):
            m.write_bytes(body)
            for cmd in (["pattern"], ["draft"], ["mend"], ["tapestry"], ["unravel", "stale"]):
                self.assertNotIn("Traceback", self.loom_any(*cmd), cmd)

    def loom_any(self, *args) -> str:
        with mock.patch.object(self, "fail", lambda *a: None):
            return self.loom(*args)

    def test_infinite_disk_space_is_refused(self):
        for v in ("inf", "nan", "-inf", "1e999"):
            for key in ("min_free_gb", "builds", "reserve"):
                self.refused("treadle", "--rule", f"{key}={v}", says=key)

    def test_a_day_ends_at_its_end(self):
        self.assertEqual(Q.moment("2027-01-03"), dt.datetime(2027, 1, 3, 23, 59).timestamp())
        self.assertEqual(Q.moment("2027-01-03 14:00"), dt.datetime(2027, 1, 3, 14).timestamp())


class GoneTests(QueueCase):
    """Seen in the code: the project of a run is deleted or renamed."""

    def test_a_timer_whose_project_is_gone_takes_itself_away_and_says_so(self):
        self.plan("Login form")
        self.start()
        self.assertTrue(self.timer())
        self.repo.rename(self.base / "renamed")
        env = dict(self.env, WEAVE_ROLE="orchestrator")
        argv, _ = self.timer_runs()
        r = subprocess.run(argv, cwd=self.base, env=env, capture_output=True, encoding="utf-8")
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(self.timer(), r.stdout + r.stderr)
        self.assertFalse((self.home / ".weave/queue.json").exists())
        self.told("proj")


if __name__ == "__main__":
    unittest.main()
