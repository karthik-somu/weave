"""v0.34: which Telegram news is sent, and how it reads (v0-34/10).
Run: python3 -m unittest discover -s tests -p "test_news.py"
"""
from __future__ import annotations

import datetime as dt
import unittest

import quick  # noqa: F401  (sets up empty home and puts scripts on sys.path)
import news


DAY = dt.datetime(2026, 6, 10, 12, 0, tzinfo=dt.timezone.utc)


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
        once, _ = news.decide(dup, now=DAY + dt.timedelta(minutes=36), state=state2, quiet="off")
        self.assertEqual(len(once), 1)
        self.assertIn("docs", once[0])
        self.assertIn("Guide", once[0])

    def test_nothing_private(self):
        events = [
            {
                "id": "p1",
                "kind": "stopped",
                "project": "shop",
                "title": "Fix login in /etc/secret/keys.txt and src/auth/login.py `def secret(): pass` ValueError: bad token",
                "code": "API_KEY = 'fake-secret-999'",
                "file_contents": "top secret contents",
                "path": "/var/private/app.env",
                "error": "PermissionError: cannot read /var/private/app.env",
                "traceback": "Traceback (most recent call last):\n  File \"app.py\", line 1",
                "at": DAY,
            },
            {
                "id": "p2",
                "kind": "needs_you",
                "project": "shop",
                "title": "Check C:\\private\\token.txt ```print('leaked')``` RuntimeError: crash",
                "at": DAY + dt.timedelta(minutes=10),
            },
            {
                "id": "p3",
                "kind": "finished",
                "project": "shop",
                "title": "Refactor checkout flow " + ("with very long details " * 25),
                "at": DAY + dt.timedelta(minutes=20),
            },
        ]
        msgs, _ = news.decide(events, now=DAY + dt.timedelta(minutes=25), quiet="off")
        self.assertEqual(len(msgs), 3)

        for msg in msgs:
            self.assertLessEqual(len(msg), 300)
            self.assertIn("shop", msg)

        for forbidden in (
            "/etc/secret/keys.txt",
            "src/auth/login.py",
            "def secret",
            "ValueError",
            "bad token",
            "API_KEY",
            "fake-secret-999",
            "top secret",
            "/var/private",
            "PermissionError",
            "Traceback",
            "C:\\private",
            "token.txt",
            "leaked",
            "RuntimeError",
            "crash",
        ):
            for msg in msgs:
                self.assertNotIn(forbidden, msg)

        self.assertIn("Fix login", msgs[0])
        self.assertIn("Check", msgs[1])
        self.assertIn("Refactor checkout flow", msgs[2])
        self.assertTrue(msgs[2].endswith("…") or msgs[2].endswith("..."))

    def test_short_messages(self):
        # Single question
        one_q = [{"id": "s1", "kind": "needs_you", "project": "secretproj", "title": "Private title", "at": DAY}]
        msgs, _ = news.decide(one_q, now=DAY, short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 1 question waits"])

        # Two questions joined -> "weave: 2 questions wait"
        two_q = [
            {"id": "s2", "kind": "needs_you", "project": "secretproj", "title": "First title", "at": DAY},
            {"id": "s3", "kind": "needs_you", "project": "otherproj", "title": "Second title", "at": DAY + dt.timedelta(minutes=1)},
        ]
        msgs, _ = news.decide(two_q, now=DAY + dt.timedelta(minutes=2), short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 2 questions wait"])

        # Stopped and finished
        stopped = [{"id": "s4", "kind": "stopped", "project": "secretproj", "title": "Broken", "at": DAY}]
        msgs, _ = news.decide(stopped, now=DAY, short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 1 run stopped"])

        finished = [{"id": "s5", "kind": "finished", "project": "secretproj", "title": "Done", "at": DAY}]
        msgs, _ = news.decide(finished, now=DAY, short=True, quiet="off")
        self.assertEqual(msgs, ["weave: 1 run finished"])

        for text in (msgs[0],):
            self.assertNotIn("secretproj", text)
            self.assertNotIn("Done", text)

    def test_joined_within_five_minutes(self):
        events = [
            {"id": "j1", "kind": "needs_you", "project": "shop", "title": "Choose payment", "at": DAY},
            {"id": "j2", "kind": "stopped", "project": "shop", "title": "Tax calculator", "at": DAY + dt.timedelta(minutes=2)},
            {"id": "j3", "kind": "finished", "project": "shop", "title": "Cart summary", "at": DAY + dt.timedelta(minutes=4, seconds=30)},
            {"id": "j4", "kind": "finished", "project": "shop", "title": "Order receipt", "at": DAY + dt.timedelta(minutes=6)},
        ]
        msgs, _ = news.decide(events, now=DAY + dt.timedelta(minutes=7), quiet="off")
        self.assertEqual(len(msgs), 2)
        self.assertLessEqual(len(msgs[0]), 300)
        self.assertIn("shop", msgs[0])
        self.assertIn("Choose payment", msgs[0])
        self.assertIn("Tax calculator", msgs[0])
        self.assertIn("Cart summary", msgs[0])
        self.assertNotIn("Order receipt", msgs[0])
        self.assertIn("Order receipt", msgs[1])


if __name__ == "__main__":
    unittest.main()
