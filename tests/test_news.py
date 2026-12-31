"""v0.34: which Telegram news is sent, and how it reads (v0-34/10).
Run: python3 -m unittest discover -s tests -p "test_news.py"
"""
from __future__ import annotations

import contextlib
import datetime as dt
import os
import re
import time
import unittest
from unittest import mock

import quick  # noqa: F401  (sets up empty home and puts scripts on sys.path)
import news


DAY = dt.datetime(2026, 6, 10, 12, 0, tzinfo=dt.timezone.utc)


@contextlib.contextmanager
def computer_in(zone: str):
    """This computer's own time zone, for a while. Only where Python can change it (not on Windows)."""
    try:
        with mock.patch.dict(os.environ, {"TZ": zone}):
            time.tzset()
            yield
    finally:
        time.tzset()


class NewsTests(unittest.TestCase):
    def test_only_three_kinds(self):
        events = [
            {"id": "e1", "kind": "started", "project": "shop", "title": "Cart", "at": DAY},
            {"id": "e2", "kind": "progress", "project": "shop", "title": "Cart", "at": DAY},
            {"id": "e3", "ev": "transition", "ticket": "shop/01", "project": "shop", "title": "Cart", "data": {"to": "IN_PROGRESS"}, "at": DAY},
            {"id": "e4", "kind": "needs_you", "project": "shop", "title": "Choose payment", "at": DAY},
            {"id": "e5", "kind": "stopped", "project": "shop", "title": "Checkout", "at": DAY + dt.timedelta(minutes=10)},
            {"id": "e6", "kind": "finished", "project": "shop", "title": "Release", "at": DAY + dt.timedelta(minutes=20)},
        ]
        msgs, state = news.decide(events, now=DAY + dt.timedelta(minutes=25), quiet="off")
        self.assertEqual(len(msgs), 3)
        self.assertIn("shop", msgs[0])
        self.assertIn("Choose payment", msgs[0])
        self.assertIn("shop", msgs[1])
        self.assertIn("stopped", msgs[1].lower())
        self.assertIn("Checkout", msgs[1])
        self.assertIn("shop", msgs[2])
        self.assertIn("finished", msgs[2].lower())
        self.assertIn("Release", msgs[2])

        # Calling again with the same events and state produces no duplicate news.
        again, state2 = news.decide(events, now=DAY + dt.timedelta(minutes=30), state=state, quiet="off")
        self.assertEqual(again, [])

        # Duplicate event in the same batch is also not repeated.
        dup = [{"id": "e7", "kind": "finished", "project": "docs", "title": "Guide", "at": DAY + dt.timedelta(minutes=35)}] * 2
        once, state3 = news.decide(dup, now=DAY + dt.timedelta(minutes=40), state=state2, quiet="off")
        self.assertEqual(len(once), 1)
        self.assertIn("docs", once[0])
        self.assertIn("Guide", once[0])

        # Raw loom records without an id: two queue-ends and two parks on the same Ticket
        # both produce news when state is carried over, while re-reading the same record is deduped.
        raw_state = None
        end1 = {"ts": "2026-06-10T12:00:00Z", "ev": "queue-end", "ticket": None, "role": "orchestrator", "data": {"reason": "every Ticket in the Queue is done"}}
        end2 = {"ts": "2026-06-10T13:00:00Z", "ev": "queue-end", "ticket": None, "role": "orchestrator", "data": {"reason": "every Ticket in the Queue is done"}}
        m1, raw_state = news.decide([end1], now="2026-06-10T12:10:00Z", state=raw_state, project="shop", quiet="off")
        self.assertEqual(m1, ["shop: finished"])
        # Re-reading end1 is deduped.
        m1_dup, raw_state = news.decide([end1], now="2026-06-10T12:15:00Z", state=raw_state, project="shop", quiet="off")
        self.assertEqual(m1_dup, [])
        # Second run ending later IS sent.
        m2, raw_state = news.decide([end1, end2], now="2026-06-10T13:10:00Z", state=raw_state, project="shop", quiet="off")
        self.assertEqual(m2, ["shop: finished"])

        # Two parks on the same Ticket at different times both produce news with project & title from args.
        park1 = {"ts": "2026-06-10T14:00:00Z", "ev": "transition", "ticket": "shop/01", "role": "orchestrator", "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"}}
        park2 = {"ts": "2026-06-10T15:00:00Z", "ev": "transition", "ticket": "shop/01", "role": "orchestrator", "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"}}
        titles = {"shop/01": "Choose payment"}
        p1, raw_state = news.decide([park1], now="2026-06-10T14:10:00Z", state=raw_state, project="shop", titles=titles, quiet="off")
        self.assertEqual(len(p1), 1)
        self.assertIn("shop", p1[0])
        self.assertIn("Choose payment", p1[0])
        p1_dup, raw_state = news.decide([park1], now="2026-06-10T14:15:00Z", state=raw_state, project="shop", titles=titles, quiet="off")
        self.assertEqual(p1_dup, [])
        p2, raw_state = news.decide([park1, park2], now="2026-06-10T15:10:00Z", state=raw_state, project="shop", titles=titles, quiet="off")
        self.assertEqual(len(p2), 1)
        self.assertIn("shop", p2[0])
        self.assertIn("Choose payment", p2[0])

        # Real queue-end reasons: only finished ("every Ticket in the Queue is done") and problem ("couldn't", etc.) make news.
        non_news_reasons = [
            "you stopped it",
            "its end time has passed",
            "another copy becomes the Live copy",
            "that run goes on in the Live copy",
        ]
        for idx, reason in enumerate(non_news_reasons):
            ev = {"ts": f"2026-06-10T16:{idx:02d}:00Z", "ev": "queue-end", "ticket": None, "data": {"reason": reason}}
            out, _ = news.decide([ev], now="2026-06-10T17:00:00Z", project="shop", quiet="off")
            self.assertEqual(out, [], f"unexpected news for queue-end reason: {reason!r}")

        problem_end = {"ts": "2026-06-10T16:30:00Z", "ev": "queue-end", "ticket": None, "data": {"reason": "its timer couldn't be installed"}}
        out, _ = news.decide([problem_end], now="2026-06-10T17:00:00Z", project="shop", quiet="off")
        self.assertEqual(out, ["shop: stopped"])

        # Rework limit escalation outside autorun (to: BLOCKED, reason: "rework limit reached") counts as needs_you.
        rework_esc = {
            "ts": "2026-06-10T16:40:00Z",
            "ev": "transition",
            "ticket": "shop/03",
            "data": {"frm": "REWORK", "to": "BLOCKED", "reason": "rework limit reached"},
        }
        out, _ = news.decide(
            [rework_esc],
            now="2026-06-10T17:00:00Z",
            project="shop",
            titles={"shop/03": "Fix checkout"},
            quiet="off",
        )
        self.assertEqual(out, ["shop: needs you — Fix checkout"])

    def test_news_without_a_time_is_made_once(self):
        # The caller tells the same problem at every step, with no id and no time: held from the first call, then sent once.
        ev = [{"kind": "stopped", "project": "shop"}]
        told, state = [], None
        for minute in range(0, 20):
            msgs, state = news.decide(ev, now=DAY + dt.timedelta(minutes=minute), state=state, quiet="off")
            told += [(minute, msg) for msg in msgs]
        self.assertEqual(told, [(5, "shop: stopped")])

        # An empty `at` beside a real `ts` is no time of its own.
        ends = [{"ev": "queue-end", "at": None, "ts": f"2026-06-10T1{h}:00:00Z", "data": {"reason": "every Ticket in the Queue is done"}}
                for h in (2, 3)]
        msgs, _ = news.decide(ends, now=DAY + dt.timedelta(hours=2), quiet="off", project="shop")
        self.assertEqual(msgs, ["shop: finished", "shop: finished"])

    def test_nothing_private(self):
        # Everything an event, a reason or a question carries beside the title stays on this computer.
        leaks = {
            "code": "API_KEY = 'fake-secret-999'",
            "file_contents": "top secret contents",
            "path": "/var/private/app.env",
            "error": "PermissionError: cannot read /var/private/app.env",
            "traceback": "Traceback (most recent call last):\n  File \"app.py\", line 1",
            "reason": "RuntimeError: crash in /var/private/run.py",
            "question": "Should `drop_table()` run on /var/private/db?",
            "note": "print('leaked')",
        }
        parked = "parked: RuntimeError: crash in /var/private/run.py `print('leaked')`"
        events = [
            {"id": "p1", "kind": "stopped", "project": "shop", "title": "Fix login", "at": DAY, "data": dict(leaks), **leaks},
            {"id": "p2", "kind": "needs_you", "project": "shop", "at": DAY + dt.timedelta(minutes=10), "data": dict(leaks), **leaks},
            {"ts": "2026-06-10T12:20:00Z", "ev": "transition", "ticket": "shop/01", "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": parked}},
            {"ts": "2026-06-10T12:30:00Z", "ev": "transition", "ticket": "shop/02", "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "note": parked}},
            {"ts": "2026-06-10T12:40:00Z", "ev": "queue-end", "ticket": None, "data": {"reason": "error in /var/private/run.py: crash"}},
        ]
        msgs, _ = news.decide(
            events, now=DAY + dt.timedelta(minutes=50), quiet="off", project="shop", titles={"shop/01": "Choose payment"}
        )
        self.assertEqual(
            msgs,
            ["shop: stopped — Fix login", "shop: needs you", "shop: needs you — Choose payment", "shop: needs you", "shop: stopped"],
        )

        # The title is sent as the user approved it, whatever it looks like.
        for title in (
            "Add dark mode (v2); polish",
            "Speed up search (again); add cache",
            "Fix login in src/auth/login.py",
            "Open /Users/jane/Acme (old)",
            "Handle `KeyError: 'id'` in parser",
            "Add token: refresh flow",
            "Support .NET and Node.js",
            "Rename a  b;",
        ):
            ev = [{"id": "t", "kind": "finished", "project": "Node.js", "title": title, "at": DAY}]
            msgs, _ = news.decide(ev, now=DAY + dt.timedelta(minutes=5), quiet="off")
            self.assertEqual(msgs, [f"Node.js: finished — {title}"])

        # Line breaks become spaces.
        broken = [{"id": "b", "kind": "finished", "project": "shop", "title": "Add cart\nand\r\ncheckout\n", "at": DAY}]
        msgs, _ = news.decide(broken, now=DAY + dt.timedelta(minutes=5), quiet="off")
        self.assertEqual(msgs, ["shop: finished — Add cart and checkout"])

        # A long title is cut at the end only.
        long_title = "Refactor (checkout); " + "abcdefghi " * 40
        ev = [{"id": "l", "kind": "finished", "project": "shop", "title": long_title, "at": DAY}]
        msgs, _ = news.decide(ev, now=DAY + dt.timedelta(minutes=5), quiet="off")
        self.assertLessEqual(len(msgs[0]), 300)
        self.assertGreater(len(msgs[0]), 285)
        self.assertTrue(msgs[0].endswith("…"))
        self.assertTrue(("shop: finished — " + long_title).startswith(msgs[0][:-1]))

    def test_short_messages(self):
        all_msgs: list[str] = []

        # Single question
        one_q = [{"id": "s1", "kind": "needs_you", "project": "secretproj", "title": "Private title", "at": DAY}]
        msgs, _ = news.decide(one_q, now=DAY + dt.timedelta(minutes=5), short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 1 question waits"])
        all_msgs.extend(msgs)

        # Two questions joined -> "weave: 2 questions wait"
        two_q = [
            {"id": "s2", "kind": "needs_you", "project": "secretproj", "title": "First title", "at": DAY},
            {"id": "s3", "kind": "needs_you", "project": "otherproj", "title": "Second title", "at": DAY + dt.timedelta(minutes=1)},
        ]
        msgs, _ = news.decide(two_q, now=DAY + dt.timedelta(minutes=5), short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 2 questions wait"])
        all_msgs.extend(msgs)

        # Stopped and finished
        stopped = [{"id": "s4", "kind": "stopped", "project": "secretproj", "title": "Broken", "at": DAY}]
        msgs, _ = news.decide(stopped, now=DAY + dt.timedelta(minutes=5), short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 1 run stopped"])
        all_msgs.extend(msgs)

        finished = [{"id": "s5", "kind": "finished", "project": "secretproj", "title": "Done", "at": DAY}]
        msgs, _ = news.decide(finished, now=DAY + dt.timedelta(minutes=5), short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 1 run finished"])
        all_msgs.extend(msgs)

        for text in all_msgs:
            for private in ("secretproj", "otherproj", "Private title", "First title", "Second title", "Broken", "Done"):
                self.assertNotIn(private, text)

    def test_joined_within_five_minutes(self):
        # Batch of events: three within 5 minutes become one message, fourth after 5 minutes is separate
        events = [
            {"id": "j1", "kind": "needs_you", "project": "shop", "title": "Choose payment", "at": DAY},
            {"id": "j2", "kind": "stopped", "project": "shop", "title": "Tax calculator", "at": DAY + dt.timedelta(minutes=2)},
            {"id": "j3", "kind": "finished", "project": "shop", "title": "Cart summary", "at": DAY + dt.timedelta(minutes=4, seconds=30)},
            {"id": "j4", "kind": "finished", "project": "shop", "title": "Order receipt", "at": DAY + dt.timedelta(minutes=6)},
        ]
        msgs, _ = news.decide(events, now=DAY + dt.timedelta(minutes=11), quiet="off")
        self.assertEqual(len(msgs), 2)
        self.assertLessEqual(len(msgs[0]), 300)
        self.assertIn("shop", msgs[0])
        self.assertIn("Choose payment", msgs[0])
        self.assertIn("Tax calculator", msgs[0])
        self.assertIn("Cart summary", msgs[0])
        self.assertNotIn("Order receipt", msgs[0])
        self.assertIn("Order receipt", msgs[1])

        # Across successive calls with carried state: events arriving a minute apart are held and sent as one message
        s1 = {"id": "sc1", "kind": "needs_you", "project": "shop", "title": "Pick shipping", "at": DAY}
        s2 = {"id": "sc2", "kind": "stopped", "project": "shop", "title": "Invoice job", "at": DAY + dt.timedelta(minutes=1)}
        s3 = {"id": "sc3", "kind": "finished", "project": "shop", "title": "Catalog sync", "at": DAY + dt.timedelta(minutes=3)}

        out, st = news.decide([s1], now=DAY + dt.timedelta(seconds=30), quiet="off")
        self.assertEqual(out, [])
        out, st = news.decide([s1, s2], now=DAY + dt.timedelta(minutes=2), state=st, quiet="off")
        self.assertEqual(out, [])
        out, st = news.decide([s1, s2, s3], now=DAY + dt.timedelta(minutes=4), state=st, quiet="off")
        self.assertEqual(out, [])
        # Once 5 minutes have passed since the oldest held item (sc1 at DAY), all three flush as one message.
        out, st = news.decide([s1, s2, s3], now=DAY + dt.timedelta(minutes=5), state=st, quiet="off")
        self.assertEqual(len(out), 1)
        self.assertIn("Pick shipping", out[0])
        self.assertIn("Invoice job", out[0])
        self.assertIn("Catalog sync", out[0])
        # Calling again sends nothing.
        out, _ = news.decide([s1, s2, s3], now=DAY + dt.timedelta(minutes=10), state=st, quiet="off")
        self.assertEqual(out, [])

    def test_joined_news_is_never_lost(self):
        # Three questions with long titles: each is there with its number and the start of its title.
        three = [
            {"id": f"L{n}", "kind": "needs_you", "project": "shop", "title": f"Title {n} " + "x" * 142, "number": n, "at": DAY}
            for n in (1, 2, 3)
        ]
        msgs, state = news.decide(three, now=DAY + dt.timedelta(minutes=5), quiet="off")
        self.assertEqual(len(msgs), 1)
        self.assertLessEqual(len(msgs[0]), 300)
        for n in (1, 2, 3):
            self.assertIn(f"question #{n} — Title {n} xxx", msgs[0])
        self.assertEqual(state["pending"], [])

        # A short title beside a long one stays whole.
        mixed = [dict(three[0]), {"id": "s", "kind": "stopped", "project": "docs", "title": "Fix the guide", "at": DAY},
                 {"id": "m", "kind": "finished", "project": "shop", "title": "y" * 280, "at": DAY}]
        msgs, _ = news.decide(mixed, now=DAY + dt.timedelta(minutes=5), quiet="off")
        self.assertEqual(len(msgs), 1)
        self.assertLessEqual(len(msgs[0]), 300)
        self.assertIn("docs: stopped — Fix the guide;", msgs[0])
        self.assertIn("shop: finished — yyy", msgs[0])

        # More than one message can name: the rest is not marked as sent, and comes with the next calls.
        many = [
            {"id": f"M{n}", "kind": "needs_you", "project": "shop", "title": "Choose " + "z" * 60, "number": n, "at": DAY}
            for n in range(1, 41)
        ]
        told: list[str] = []
        state = None
        for minute in range(5, 15):
            msgs, state = news.decide(many, now=DAY + dt.timedelta(minutes=minute), state=state, quiet="off")
            self.assertLessEqual(len(msgs), 1)
            for msg in msgs:
                self.assertLessEqual(len(msg), 300)
                told += re.findall(r"#(\d+)", msg)
        self.assertEqual(told, [str(n) for n in range(1, 41)])
        self.assertEqual(state["pending"], [])

        # A very long project name leaves room for the number.
        ev = [{"id": "P", "kind": "needs_you", "project": "p" * 400, "title": "Pick", "number": 7, "at": DAY}]
        msgs, _ = news.decide(ev, now=DAY + dt.timedelta(minutes=5), quiet="off")
        self.assertLessEqual(len(msgs[0]), 300)
        self.assertIn("question #7 — Pick", msgs[0])

    def test_quiet_hours(self):
        # Across midnight in default 22:00-07:00, with one item settled before morning
        tz = "Europe/Berlin"
        # 2026-06-10 is CEST (UTC+2): 22:30 local = 20:30Z, 01:30 local = 23:30Z, 06:59 local = 04:59Z, 07:00 local = 05:00Z
        ev1 = {"id": "q1", "kind": "needs_you", "project": "shop", "title": "Settled overnight", "at": "2026-06-10T20:30:00Z"}
        ev2 = {"id": "q2", "kind": "needs_you", "project": "shop", "title": "Still waiting", "at": "2026-06-10T23:30:00Z"}
        ev3 = {"id": "q3", "kind": "finished", "project": "shop", "title": "Nightly build", "at": "2026-06-11T04:15:00Z"}

        msgs, state = news.decide([ev1], now="2026-06-10T20:35:00Z", tz=tz)
        self.assertEqual(msgs, [])

        msgs, state = news.decide([ev1, ev2], now="2026-06-10T23:35:00Z", state=state, tz=tz)
        self.assertEqual(msgs, [])

        msgs, state = news.decide([ev1, ev2, ev3], now="2026-06-11T04:59:00Z", state=state, tz=tz)
        self.assertEqual(msgs, [])

        # At 07:00 local (05:00Z), quiet hours end. q1 was settled, so only q2 and q3 come as one message.
        msgs, state = news.decide([ev1, ev2, ev3], now="2026-06-11T05:00:00Z", state=state, tz=tz, settled={"q1"})
        self.assertEqual(len(msgs), 1)
        self.assertNotIn("Settled overnight", msgs[0])
        self.assertIn("Still waiting", msgs[0])
        self.assertIn("Nightly build", msgs[0])

        # Spring forward (Europe/Berlin 2026-03-29: 02:00 CET -> 03:00 CEST, only 8 real hours from 22:00 to 07:00)
        sf = [{"id": "sf1", "kind": "finished", "project": "shop", "title": "Spring run", "at": "2026-03-28T21:30:00Z"}]
        msgs, sf_state = news.decide(sf, now="2026-03-29T04:59:00Z", tz=tz)  # 06:59 CEST
        self.assertEqual(msgs, [])
        msgs, _ = news.decide(sf, now="2026-03-29T05:00:00Z", state=sf_state, tz=tz)  # 07:00 CEST
        self.assertEqual(len(msgs), 1)
        self.assertIn("Spring run", msgs[0])

        # Fall back (Europe/Berlin 2026-10-25: 03:00 CEST -> 02:00 CET, 10 real hours from 22:00 to 07:00)
        fb = [{"id": "fb1", "kind": "stopped", "project": "shop", "title": "Autumn run", "at": "2026-10-24T20:30:00Z"}]
        msgs, fb_state = news.decide(fb, now="2026-10-25T05:00:00Z", tz=tz)  # 06:00 CET (9 real hours later, still quiet)
        self.assertEqual(msgs, [])
        msgs, _ = news.decide(fb, now="2026-10-25T06:00:00Z", state=fb_state, tz=tz)  # 07:00 CET
        self.assertEqual(len(msgs), 1)
        self.assertIn("Autumn run", msgs[0])

        # quiet="off" sends even at 23:00 local once the join window matures
        off_ev = [{"id": "off1", "kind": "finished", "project": "shop", "title": "Late finish", "at": "2026-06-10T21:00:00Z"}]
        msgs, _ = news.decide(off_ev, now="2026-06-10T21:05:00Z", quiet="off", tz=tz)
        self.assertEqual(len(msgs), 1)

        # No call during quiet hours (computer asleep): three quiet-hours events 10+ min apart
        # first seen at 07:00 local still come as ONE message.
        asleep_events = [
            {"id": "as1", "kind": "needs_you", "project": "shop", "title": "First overnight", "at": "2026-06-10T21:00:00Z"},   # 23:00 CEST
            {"id": "as2", "kind": "stopped", "project": "shop", "title": "Second overnight", "at": "2026-06-10T21:10:00Z"},    # 23:10 CEST
            {"id": "as3", "kind": "finished", "project": "shop", "title": "Third overnight", "at": "2026-06-11T02:00:00Z"},    # 04:00 CEST
        ]
        msgs, _ = news.decide(asleep_events, now="2026-06-11T05:00:00Z", tz=tz)  # 07:00 CEST
        self.assertEqual(len(msgs), 1)
        self.assertIn("First overnight", msgs[0])
        self.assertIn("Second overnight", msgs[0])
        self.assertIn("Third overnight", msgs[0])

        # Pending item from quiet hours + a new quiet-hours item first seen at 07:00 -> ONE message.
        mix1 = {"id": "mx1", "kind": "needs_you", "project": "shop", "title": "Seen at night", "at": "2026-06-10T21:00:00Z"}
        mix2 = {"id": "mx2", "kind": "finished", "project": "shop", "title": "Seen at morning", "at": "2026-06-11T00:30:00Z"}
        msgs, mx_state = news.decide([mix1], now="2026-06-10T21:05:00Z", tz=tz)
        self.assertEqual(msgs, [])
        msgs, _ = news.decide([mix1, mix2], now="2026-06-11T05:00:00Z", state=mx_state, tz=tz)
        self.assertEqual(len(msgs), 1)
        self.assertIn("Seen at night", msgs[0])
        self.assertIn("Seen at morning", msgs[0])

        # Held just before the quiet hours, then a night with no call: all of it is one message, in the order it happened.
        early = {"id": "er1", "kind": "stopped", "project": "shop", "title": "Early", "at": "2026-06-10T19:58:00Z"}    # 21:58 CEST
        night = {"id": "er2", "kind": "finished", "project": "shop", "title": "Night", "at": "2026-06-10T23:00:00Z"}   # 01:00 CEST
        one = ["shop: stopped — Early; finished — Night"]
        msgs, er_state = news.decide([early], now="2026-06-10T19:59:00Z", tz=tz)
        self.assertEqual(msgs, [])
        msgs, _ = news.decide([early, night], now="2026-06-11T05:00:00Z", state=er_state, tz=tz)
        self.assertEqual(msgs, one)
        # The same when nothing looked at all before the morning.
        msgs, _ = news.decide([early, night], now="2026-06-11T05:00:00Z", tz=tz)
        self.assertEqual(msgs, one)
        # News within five minutes after the night's last joins it, when both are first seen later.
        dawn = {"id": "dw1", "kind": "stopped", "project": "shop", "title": "Dawn", "at": "2026-06-11T04:59:00Z"}      # 06:59 CEST
        after = {"id": "dw2", "kind": "finished", "project": "shop", "title": "After", "at": "2026-06-11T05:02:00Z"}   # 07:02 CEST
        msgs, _ = news.decide([dawn, after], now="2026-06-11T05:10:00Z", tz=tz)
        self.assertEqual(msgs, ["shop: stopped — Dawn; finished — After"])
        # News of the day after stays apart from the night's, and quiet hours inside one day work the same way.
        noon = {"id": "nn1", "kind": "finished", "project": "shop", "title": "Noon", "at": "2026-06-11T10:00:00Z"}
        msgs, _ = news.decide([night, noon], now="2026-06-11T10:10:00Z", tz=tz)
        self.assertEqual(msgs, ["shop: finished — Night", "shop: finished — Noon"])
        rest = [dict(noon, id="r1", title="Before", at="2026-06-11T09:58:00Z"), dict(noon, id="r2", title="During", at="2026-06-11T11:00:00Z")]
        msgs, _ = news.decide(rest, now="2026-06-11T12:00:00Z", quiet="12:00-14:00", tz=tz)
        self.assertEqual(msgs, ["shop: finished — Before; finished — During"])

        # Recorded unpark (transition with frm: BLOCKED) drops a pending question without caller passing `settled`.
        raw_park = {
            "ts": "2026-06-10T20:30:00Z",
            "ev": "transition",
            "ticket": "shop/01",
            "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"},
        }
        raw_unpark = {
            "ts": "2026-06-10T21:30:00Z",
            "ev": "transition",
            "ticket": "shop/01",
            "data": {"frm": "BLOCKED", "to": "IN_PROGRESS", "reason": "answered"},
        }
        raw_still = {
            "ts": "2026-06-10T22:00:00Z",
            "ev": "transition",
            "ticket": "shop/02",
            "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"},
        }
        raw_titles = {"shop/01": "Answered overnight", "shop/02": "Still waiting overnight"}
        msgs, u_state = news.decide([raw_park], now="2026-06-10T20:35:00Z", tz=tz, project="shop", titles=raw_titles)
        self.assertEqual(msgs, [])
        msgs, u_state = news.decide(
            [raw_park, raw_unpark, raw_still],
            now="2026-06-11T05:00:00Z",
            state=u_state,
            tz=tz,
            project="shop",
            titles=raw_titles,
        )
        self.assertEqual(len(msgs), 1)
        self.assertNotIn("Answered overnight", msgs[0])
        self.assertIn("Still waiting overnight", msgs[0])

        # In a group of repos, unparking x/01 in project alpha must not settle x/01 in project beta.
        alpha_park = {
            "ts": "2026-06-10T20:30:00Z",
            "ev": "transition",
            "project": "alpha",
            "ticket": "x/01",
            "title": "Alpha question",
            "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"},
        }
        beta_park = {
            "ts": "2026-06-10T20:35:00Z",
            "ev": "transition",
            "project": "beta",
            "ticket": "x/01",
            "title": "Beta question",
            "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"},
        }
        alpha_unpark = {
            "ts": "2026-06-10T21:00:00Z",
            "ev": "transition",
            "project": "alpha",
            "ticket": "x/01",
            "data": {"frm": "BLOCKED", "to": "IN_PROGRESS", "reason": "answered"},
        }
        msgs, m_state = news.decide([alpha_park, beta_park], now="2026-06-10T20:40:00Z", tz=tz)
        self.assertEqual(msgs, [])
        msgs, _ = news.decide(
            [alpha_park, beta_park, alpha_unpark],
            now="2026-06-11T05:00:00Z",
            state=m_state,
            tz=tz,
        )
        self.assertEqual(len(msgs), 1)
        self.assertNotIn("Alpha question", msgs[0])
        self.assertIn("beta", msgs[0])
        self.assertIn("Beta question", msgs[0])

    @unittest.skipUnless(hasattr(time, "tzset"), "this computer's time zone can't be changed for a test")
    def test_quiet_hours_are_in_this_computers_time(self):
        def epoch(text: str) -> float:
            return dt.datetime.fromisoformat(text).timestamp()

        with computer_in("Europe/Berlin"):
            # 21:30Z is 23:30 here in June. Every way to write that moment gives the same answer.
            for late in ("2026-06-10T21:30:00Z", "2026-06-10T17:30:00-04:00", "2026-06-10T23:30:00", epoch("2026-06-10T21:30:00+00:00"),
                         dt.datetime(2026, 6, 10, 21, 30, tzinfo=dt.timezone.utc)):
                self.assertTrue(news.in_quiet(late), late)
            # 05:30Z is 07:30 here in June and 06:30 in January, whatever today's date is.
            for summer in ("2026-06-10T05:30:00Z", epoch("2026-06-10T05:30:00+00:00")):
                self.assertFalse(news.in_quiet(summer), summer)
            for winter in ("2026-01-10T05:30:00Z", epoch("2026-01-10T05:30:00+00:00")):
                self.assertTrue(news.in_quiet(winter), winter)

            ev = [{"id": "z1", "kind": "finished", "project": "shop", "title": "Late", "at": "2026-06-10T21:20:00Z"}]
            msgs, state = news.decide(ev, now="2026-06-10T21:30:00Z")
            self.assertEqual(msgs, [])
            msgs, _ = news.decide(ev, now="2026-06-11T05:00:00Z", state=state)
            self.assertEqual(msgs, ["shop: finished — Late"])

    def test_question_has_its_number(self):
        # Explicit number on the question event
        ev_explicit = [
            {"id": "qn1", "kind": "needs_you", "project": "shop", "title": "Pick region", "number": 3, "at": DAY},
        ]
        msgs, _ = news.decide(ev_explicit, now=DAY + dt.timedelta(minutes=5), quiet="off")
        self.assertEqual(len(msgs), 1)
        self.assertIn("#3", msgs[0])
        self.assertIn("Pick region", msgs[0])

        # Number matched from waiting questions mapping ({number: ticket}) on a raw loom record
        waiting = {1: "shop/01", 2: "shop/02"}
        ev_lookup = [
            {
                "ev": "transition",
                "ticket": "shop/02",
                "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"},
                "ts": DAY.isoformat(),
            },
        ]
        msgs, _ = news.decide(
            ev_lookup,
            now=DAY + dt.timedelta(minutes=5),
            quiet="off",
            questions=waiting,
            project="shop",
            titles={"shop/02": "Choose cache"},
        )
        self.assertEqual(len(msgs), 1)
        self.assertIn("shop", msgs[0])
        self.assertIn("#2", msgs[0])
        self.assertIn("Choose cache", msgs[0])

        # Two repos with the same Ticket id: each question has its own number and its own title.
        def park(project: str, minute: int) -> dict:
            return {
                "ts": (DAY + dt.timedelta(minutes=minute)).isoformat(),
                "ev": "transition",
                "project": project,
                "ticket": "x/01",
                "data": {"frm": "IN_PROGRESS", "to": "BLOCKED", "reason": "parked: question"},
            }

        both = [park("alpha", 0), park("beta", 1)]
        now = DAY + dt.timedelta(minutes=6)
        by_repo = {("alpha", "x/01"): "Pick a colour", ("beta", "x/01"): "Pick a size"}
        msgs, _ = news.decide(both, now=now, quiet="off", questions={1: ("beta", "x/01"), 2: ("alpha", "x/01")}, titles=by_repo)
        self.assertEqual(msgs, ["alpha: question #2 — Pick a colour; beta: question #1 — Pick a size"])

        # A bare id that could mean either question gives no number and no title: a wrong one is worse than none.
        for questions in ({1: "x/01", 2: "x/01"}, {1: "x/01"}):
            msgs, _ = news.decide(both, now=now, quiet="off", questions=questions, titles={"x/01": "Pick a colour"})
            self.assertEqual(msgs, ["alpha: needs you; beta: needs you"])

        # Also when the second question comes while the first is held.
        msgs, state = news.decide(both[:1], now=DAY, quiet="off", questions={1: "x/01"})
        self.assertEqual(msgs, [])
        msgs, _ = news.decide(both[1:], now=now, state=state, quiet="off", questions={1: "x/01", 2: "x/01"})
        self.assertEqual(msgs, ["alpha: needs you; beta: needs you"])

        # Once the other repo's question is answered, the bare id is clear again.
        answered = {**park("alpha", 2), "data": {"frm": "BLOCKED", "to": "IN_PROGRESS", "reason": "answered"}}
        msgs, _ = news.decide([*both, answered], now=now, quiet="off", questions={4: "x/01"})
        self.assertEqual(msgs, ["beta: question #4"])

        # A bare id in `settled` never drops the question of another repo; the full one drops only its own.
        msgs, _ = news.decide(both, now=now, quiet="off", settled=["x/01"])
        self.assertEqual(msgs, ["alpha: needs you; beta: needs you"])
        msgs, _ = news.decide(both, now=now, quiet="off", settled=[("alpha", "x/01")], questions={4: ("beta", "x/01")})
        self.assertEqual(msgs, ["beta: question #4"])

        # A question that waits through the quiet hours has the number it has when the message is made.
        held = [park("alpha", 0)]
        msgs, state = news.decide(held, now=DAY, quiet="off", questions={2: ("alpha", "x/01")})
        self.assertEqual(msgs, [])
        msgs, _ = news.decide(held, now=now, state=state, quiet="off", questions={1: ("alpha", "x/01")})
        self.assertEqual(msgs, ["alpha: question #1"])


if __name__ == "__main__":
    unittest.main()
