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


if __name__ == "__main__":
    unittest.main()
