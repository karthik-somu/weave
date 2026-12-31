"""v0.29: reading what a subscription has left (ADR-0039). The outputs are what each program printed on 2026-12-27.
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from quick import SYSTEM_DIRS, bin_of, home, path_of
from test_harness import fake_bin
from test_loom import LoomTestCase

import allowance as A  # noqa: E402  (test_loom put the scripts folder on sys.path)

NOW = dt.datetime(2026, 12, 27, 18, 55, tzinfo=dt.timezone(dt.timedelta(hours=8))).timestamp()
CLAUDE = """You are currently using your subscription to power your Claude Code usage

Current session: 53% used · 4h 37m of 5h · resets Dec 27 at 7:20pm (Asia/Singapore)
Current week (all models): 7% used · day 1 of 7 · resets Jan 3, 2027 at 2pm (Asia/Singapore)

What's contributing to your usage?
Approximate · sessions on this machine only · shares overlap
  91%  Review sessions active over many hours · whole sessions with requests in 8 or more separate hours
"""
CODEX = {"ordinaryUsageAllowed": True, "rateLimits": {"limitId": "codex", "primary": {"usedPercent": 1, "windowDurationMins": 43200, "resetsAt": 1799746243},
         "secondary": None, "credits": {"hasCredits": False, "unlimited": False, "balance": None}, "planType": "free", "rateLimitReachedType": None}}
AGY = {"command": {"name": "usage", "data": {"groups": [{"name": "Gemini Models", "buckets": [
    {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.8, "reset_time": "2027-01-03T10:57:40Z"}]}]}}}


class ReadTests(unittest.TestCase):
    def test_claude_windows_are_told_apart_by_length(self):
        r = A.parse_claude(CLAUDE, NOW)
        self.assertEqual([(w.minutes, w.used) for w in r.windows], [(300, 53), (10080, 7)])
        self.assertEqual((r.error, r.charges), ("", ""))
        self.assertEqual(r.quick().resets - NOW, 25 * 60)
        self.assertEqual(dt.datetime.fromtimestamp(r.long().resets, dt.timezone.utc).isoformat(), "2027-01-03T06:00:00+00:00")

    def test_a_model_window_of_its_own_only_counts_for_that_model(self):
        r = A.parse_claude(CLAUDE + "Current week (Opus): 100% used · resets Jan 3, 2027 at 2pm (Asia/Singapore)\n", NOW)
        self.assertEqual(r.long().used, 7)
        self.assertEqual(A.spent(r, NOW, "claude-sonnet-5-6"), ("", 0))
        self.assertIn("weekly (Opus)", A.spent(r, NOW, "claude-opus-5-6")[0])

    def test_what_might_charge_is_said(self):
        self.assertIn("credits", A.parse_claude(CLAUDE + "Usage credits: $3.00 of $20.00 spent\n", NOW).charges)
        self.assertEqual(A.parse_claude(CLAUDE + "Usage credits: off\n", NOW).charges, "")
        self.assertIn("API key", A.parse_claude("You are currently using an API key\n", NOW).charges)
        self.assertIn("nothing loom can read", A.parse_claude("Something new\n", NOW).error)
        paid = json.loads(json.dumps(CODEX))
        paid["rateLimits"]["credits"]["hasCredits"] = True
        self.assertIn("paid credits", A.parse_codex(paid, {}, NOW).charges)
        self.assertIn("API key", A.parse_codex(CODEX, {"account": {"type": "apiKey"}}, NOW).charges)

    def test_codex_and_antigravity(self):
        r = A.parse_codex(CODEX, {"account": {"type": "chatgpt"}}, NOW)
        self.assertEqual((r.long().name, r.long().used, r.quick(), r.charges), ("30-day", 1, None, ""))
        self.assertTrue(A.parse_codex(dict(CODEX, ordinaryUsageAllowed=False), {}, NOW).refused)
        a = A.parse_antigravity(AGY, NOW)
        self.assertEqual((a.long().name, a.long().used), ("weekly", 20))

    def test_a_reset_in_another_time_zone_and_across_a_clock_change(self):
        utc = lambda *x: dt.datetime(*x, tzinfo=dt.timezone.utc).timestamp()  # noqa: E731
        self.assertEqual(A.when("resets 2pm (America/New_York)", utc(2026, 7, 1, 12)), utc(2026, 7, 1, 18))
        self.assertEqual(A.when("resets 3am (America/New_York)", utc(2027, 3, 14, 6, 30)), utc(2027, 3, 14, 7))      # an hour is left out at 2am
        self.assertEqual(A.when("resets 1am (Asia/Singapore)", utc(2026, 12, 27, 16, 30)), utc(2026, 12, 27, 17))   # already tomorrow there

    def test_reset_times(self):
        self.assertEqual(A.when("resets in 2h 5m", NOW) - NOW, 7500)
        at = dt.datetime(2026, 12, 27, 18, 55).timestamp()   # local time: a message with no zone means this computer's
        self.assertEqual(A.when("resets 3:45pm", at), dt.datetime(2026, 12, 28, 15, 45).timestamp())
        self.assertEqual(A.when("resets Mon 12:00am", at), dt.datetime(2026, 12, 28, 0, 0).timestamp())
        self.assertEqual(A.when("no time", at), 0)

    def test_a_refused_session_is_recognised(self):
        at = dt.datetime(2026, 12, 27, 14, 0).timestamp()
        said, reset = A.limit_hit("You've hit your session limit · resets 3:45pm", at, "claude-code")
        self.assertIn("session limit", said)
        self.assertEqual(reset, dt.datetime(2026, 12, 27, 15, 45).timestamp())
        self.assertEqual(A.limit_hit("Usage limit reached", at, "grok")[1], 0)
        self.assertIsNone(A.limit_hit("all tests pass", at, "grok"))

    def test_keys_that_bill_an_account_are_left_out(self):
        env = {"PATH": "/bin", "HOME": "/h", "ANTHROPIC_API_KEY": "x", "OPENAI_API_KEY": "x", "XAI_API_KEY": "x", "GEMINI_API_KEY": "x", "CLAUDECODE": "1"}
        self.assertEqual(A.clean_env(env), {"PATH": "/bin", "HOME": "/h"})

    def test_programs_are_asked_without_keys_and_a_failure_is_said(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "usage.txt"
            out.write_text(CLAUDE)
            fake_bin(Path(d), "claude", f'test -z "$ANTHROPIC_API_KEY" && cat "{out}"')
            srv = Path(d) / "srv.py"
            srv.write_text("import sys, json\nfor l in sys.stdin:\n    m = json.loads(l)\n    if 'id' in m:\n"
                           f"        r = {CODEX!r} if 'rateLimits' in m['method'] else {{}}\n"
                           "        print(json.dumps({'method': 'note'}), flush=True)\n        print(json.dumps({'id': m['id'], 'result': r}), flush=True)\n")
            fake_bin(Path(d), "codex", f"exec '{sys.executable}' '{srv}'")
            fake_bin(Path(d), "agy", "echo not json")
            with mock.patch.dict(os.environ, {"PATH": path_of(d, *SYSTEM_DIRS), "ANTHROPIC_API_KEY": "x"}):
                self.assertEqual(A.read("claude-code", now=NOW).quick().used, 53)
                self.assertEqual(A.read("codex", now=NOW).long().used, 1)
                self.assertIn("couldn't be read", A.read("antigravity", now=NOW).error)
                self.assertIn("no way", A.read("grok", now=NOW).error)


class KeepTests(unittest.TestCase):
    def test_a_reading_that_cant_be_kept_stops_nothing(self):
        with mock.patch.object(A.workspace, "put", side_effect=PermissionError(13, "Access is denied")) as put:
            A.note(A.Reading("codex", charges="credits", at=1))
            A.note_cost("codex", "S", 1)
        self.assertEqual(put.call_count, 2)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        p = mock.patch.object(A.Path, "home", return_value=Path(self.home.name))
        p.start()
        self.addCleanup(p.stop)

    def reading(self, short, week, reset=NOW + 3600, week_reset=NOW + 6 * 86400):
        return A.Reading("claude-code", [A.Window(300, short, reset), A.Window(10080, week, week_reset)], at=NOW)

    def test_the_latest_useful_start_of_the_proposal(self):
        """A full week at 13% a window needs 8 windows, 40 hours; with no margin that is Friday 22:00 for Sunday 14:00."""
        sunday = dt.datetime(2027, 1, 3, 14, 0).timestamp()
        r = self.reading(0, 0, week_reset=sunday)
        self.assertEqual(A.latest_start(r, 13, NOW, margin=0), dt.datetime(2027, 1, 1, 22, 0).timestamp())
        self.assertEqual(A.latest_start(r, 13, NOW), dt.datetime(2027, 1, 1, 19, 0).timestamp())
        self.assertGreater(A.latest_start(r, 13, NOW, need=20), A.latest_start(r, 13, NOW))
        self.assertGreater(A.latest_start(r, 13, NOW, reserve=50), A.latest_start(r, 13, NOW))
        self.assertIsNone(A.latest_start(A.Reading("grok"), None, NOW))

    def test_the_share_is_measured_from_readings(self):
        self.assertEqual(A.share_of("claude-code"), (13.0, False))
        for short, week in ((7, 16), (67, 24)):
            A.note(self.reading(short, week))
        self.assertEqual(A.share_of("claude-code"), (13.3, True))
        A.note(self.reading(5, 24, reset=NOW + 6 * 3600))       # a new window starts its own span
        A.note(self.reading(45, 30, reset=NOW + 6 * 3600))
        self.assertEqual(A.share_of("claude-code"), (14.0, True))

    def test_spent_reserve_and_a_passed_reset(self):
        self.assertIn("5-hour plan limit is at 96%", A.spent(self.reading(96, 10), NOW)[0])
        self.assertEqual(A.spent(self.reading(100, 10, reset=NOW - 1), NOW), ("", 0))
        self.assertIn("20% is kept for you", A.spent(self.reading(10, 80), NOW, reserve=20)[0])
        self.assertEqual(A.spent(self.reading(10, 79), NOW, reserve=20), ("", 0))

    def test_what_lapses_soonest_is_most_pressing(self):
        soon, late = self.reading(0, 50, week_reset=NOW + 86400), self.reading(0, 50)
        self.assertGreater(A.lapsing(soon, NOW), A.lapsing(late, NOW))

    def test_costs_are_used_only_once_known(self):
        self.assertIsNone(A.need_for("claude-code", ["S"]))
        for x in (1, 2, 3):
            A.note_cost("claude-code", "S", x)
        self.assertEqual(A.need_for("claude-code", ["S", "S"]), 8)
        self.assertIsNone(A.need_for("claude-code", ["S", "M"]))


class SkeinTests(LoomTestCase):
    def test_skein_lists_each_harness_with_a_profile(self):
        b = bin_of(self.env)
        (self.base / "usage.txt").write_text(CLAUDE)
        fake_bin(b, "claude", f"cat '{self.base / 'usage.txt'}'")
        self.env.update(home(self.base))
        cfg = self.repo / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text() + '\n[harness.claude-code]\nmodels = { standard = "m" }\n[harness.grok]\nmodels = { standard = "g" }\n')
        out = self.loom("skein")
        self.assertIn("claude-code: 5-hour 53% used", out)
        self.assertIn("claude-code: weekly 7% used", out)
        self.assertRegex(out, r"grok: not known: .*isn.t used with nobody there")


if __name__ == "__main__":
    unittest.main()
