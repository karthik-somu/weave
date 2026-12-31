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

        # Additional private patterns: assignments, token shapes, lowercase error/fatal,
        # exception without colon, traceback File line, bare filenames/dotfiles, unclosed fences/backticks.
        extra_private = [
            {"id": "x1", "kind": "stopped", "project": "shop", "title": "Remove password = '[redacted: password]' from config", "at": DAY},
            {"id": "x2", "kind": "stopped", "project": "shop", "title": "Rotate key ghp_1234567890abcdefghij", "at": DAY + dt.timedelta(minutes=10)},
            {"id": "x3", "kind": "stopped", "project": "shop", "title": "fatal: could not read Username", "at": DAY + dt.timedelta(minutes=20)},
            {"id": "x4", "kind": "stopped", "project": "shop", "title": "build error: undefined symbol foo", "at": DAY + dt.timedelta(minutes=30)},
            {"id": "x5", "kind": "stopped", "project": "shop", "title": "KeyError 'api_token' on start", "at": DAY + dt.timedelta(minutes=40)},
            {"id": "x6", "kind": "stopped", "project": "shop", "title": 'File "app.py", line 3, in <module>', "at": DAY + dt.timedelta(minutes=50)},
            {"id": "x7", "kind": "stopped", "project": "shop", "title": "Load .env and keys.pem", "at": DAY + dt.timedelta(minutes=60)},
            {"id": "x8", "kind": "stopped", "project": "shop", "title": "Check ```def leaked_fn(): pass", "at": DAY + dt.timedelta(minutes=70)},
            {"id": "x9", "kind": "stopped", "project": "shop", "title": "Check `unclosed_secret_var", "at": DAY + dt.timedelta(minutes=80)},
            {"id": "x10", "kind": "stopped", "project": "shop", "title": "Fix def secret(): return 42", "at": DAY + dt.timedelta(minutes=90)},
            {"id": "x11", "kind": "stopped", "project": "shop", "title": "Debug x = os.environ['HOME']; print(x)", "at": DAY + dt.timedelta(minutes=100)},
            {"id": "x12", "kind": "stopped", "project": "shop", "title": "Run check(token); send(data)", "at": DAY + dt.timedelta(minutes=110)},
            {"id": "x13", "kind": "stopped", "project": "shop", "title": 'Use token: "topsecret" and password: s3cr3t and secret: abcdefghijklmnop', "at": DAY + dt.timedelta(minutes=120)},
            {"id": "x14", "kind": "stopped", "project": "shop", "title": "Check client/src/auth and web/app.ts", "at": DAY + dt.timedelta(minutes=130)},
            {"id": "x15", "kind": "stopped", "project": "shop", "title": 'Show os.environ["X"]', "at": DAY + dt.timedelta(minutes=140)},
            {"id": "x16", "kind": "stopped", "project": "shop", "title": "Read Errno 13 Permission denied", "at": DAY + dt.timedelta(minutes=150)},
        ]
        xmsgs, _ = news.decide(extra_private, now=DAY + dt.timedelta(minutes=160), quiet="off")
        self.assertEqual(len(xmsgs), 16)
        for forbidden in (
            "password =",
            "[redacted:",
            "ghp_",
            "could not read Username",
            "undefined symbol foo",
            "KeyError",
            "api_token",
            "app.py",
            "line 3",
            "<module>",
            ".env",
            "keys.pem",
            "leaked_fn",
            "unclosed_secret_var",
            "def secret",
            "return 42",
            "os.environ",
            "print(x)",
            "check(token)",
            "send(data)",
            "topsecret",
            "s3cr3t",
            "abcdefghijklmnop",
            "client/src/auth",
            "web/app.ts",
            '["X"]',
            "Errno 13",
            "Permission denied",
        ):
            for msg in xmsgs:
                self.assertNotIn(forbidden, msg)

        # Normal titles with slash pairs, prose "Warning:", exception names in prose,
        # prose "error:", and common product names are preserved intact.
        normal = [
            {"id": "n1", "kind": "finished", "project": "shop", "title": "Add CI/CD and read/write mode", "at": DAY},
            {"id": "n2", "kind": "finished", "project": "shop", "title": "Show Warning: banner on top", "at": DAY + dt.timedelta(minutes=10)},
            {"id": "n3", "kind": "finished", "project": "shop", "title": "Handle TypeError in parser", "at": DAY + dt.timedelta(minutes=20)},
            {"id": "n4", "kind": "finished", "project": "shop", "title": "Add ZeroDivisionError handling to the calculator", "at": DAY + dt.timedelta(minutes=30)},
            {"id": "n5", "kind": "finished", "project": "shop", "title": "Add error: handling to login", "at": DAY + dt.timedelta(minutes=40)},
            {"id": "n6", "kind": "finished", "project": "shop", "title": "Improve error: messages", "at": DAY + dt.timedelta(minutes=50)},
            {"id": "n7", "kind": "finished", "project": "Node.js", "title": "Support Node.js", "at": DAY + dt.timedelta(minutes=60)},
            {"id": "n8", "kind": "finished", "project": "next.js", "title": "Upgrade router", "at": DAY + dt.timedelta(minutes=70)},
            {"id": "n9", "kind": "finished", "project": "shop", "title": "Support client/server mode", "at": DAY + dt.timedelta(minutes=80)},
            {"id": "n10", "kind": "finished", "project": "shop", "title": "Add web/mobile layout", "at": DAY + dt.timedelta(minutes=90)},
            {"id": "n11", "kind": "finished", "project": "shop", "title": "Add data/AI dashboard", "at": DAY + dt.timedelta(minutes=100)},
            {"id": "n12", "kind": "finished", "project": "shop", "title": "Fix test/deploy docs", "at": DAY + dt.timedelta(minutes=110)},
            {"id": "n13", "kind": "finished", "project": "shop", "title": "Speed up read/write/append", "at": DAY + dt.timedelta(minutes=120)},
            {"id": "n14", "kind": "finished", "project": "shop", "title": "Support .NET", "at": DAY + dt.timedelta(minutes=130)},
            {"id": "n15", "kind": "finished", "project": "shop", "title": "Add token: refresh flow", "at": DAY + dt.timedelta(minutes=140)},
            {"id": "n16", "kind": "finished", "project": "shop", "title": "Add password: reset page", "at": DAY + dt.timedelta(minutes=150)},
            {"id": "n17", "kind": "finished", "project": "shop", "title": "Rename secret: rotation", "at": DAY + dt.timedelta(minutes=160)},
        ]
        nmsgs, _ = news.decide(normal, now=DAY + dt.timedelta(minutes=170), quiet="off")
        self.assertEqual(len(nmsgs), 17)
        self.assertIn("Add CI/CD and read/write mode", nmsgs[0])
        self.assertIn("Show Warning: banner on top", nmsgs[1])
        self.assertIn("Handle TypeError in parser", nmsgs[2])
        self.assertIn("Add ZeroDivisionError handling to the calculator", nmsgs[3])
        self.assertIn("Add error: handling to login", nmsgs[4])
        self.assertIn("Improve error: messages", nmsgs[5])
        self.assertTrue(nmsgs[6].startswith("Node.js:"), nmsgs[6])
        self.assertIn("Support Node.js", nmsgs[6])
        self.assertTrue(nmsgs[7].startswith("next.js:"), nmsgs[7])
        self.assertIn("Upgrade router", nmsgs[7])
        self.assertIn("Support client/server mode", nmsgs[8])
        self.assertIn("Add web/mobile layout", nmsgs[9])
        self.assertIn("Add data/AI dashboard", nmsgs[10])
        self.assertIn("Fix test/deploy docs", nmsgs[11])
        self.assertIn("Speed up read/write/append", nmsgs[12])
        self.assertIn("Support .NET", nmsgs[13])
        self.assertIn("Add token: refresh flow", nmsgs[14])
        self.assertIn("Add password: reset page", nmsgs[15])
        self.assertIn("Rename secret: rotation", nmsgs[16])

        # Paths with spaces, UNC paths, backslash relative paths, and known source roots.
        path_cases = [
            ("Delete /Users/Jane Doe/My Project/secret plan", "Delete", ("Jane", "Doe", "My Project", "secret plan")),
            ("Delete /home/jdoe/client work/notes", "Delete", ("jdoe", "client", "work/notes")),
            (r"Fix C:\Program Files\Acme Corp\keys", "Fix", ("Program", "Files", "Acme", "keys")),
            (r"Fix app\models\user.py", "Fix", ("app", "models", "user.py")),
            (r"Fix src\auth\login", "Fix", ("src", "auth", "login")),
            ("Fix src/auth", "Fix", ("src/auth", "auth")),
            ("Makefile at src/Makefile", "Makefile at", ("src/Makefile",)),
            ("Edit //server/share/My Docs/x", "Edit", ("server", "share", "Docs")),
            (r"Fix C:\Program Files (x86)\Acme Corp\keys", "Fix", ("Program", "x86", "Acme", "Corp", "keys")),
            ("Delete /Users/Jane O'Brien/client list", "Delete", ("Jane", "Brien", "client", "list")),
            ("Open /Users/jdoe/Projects (old)/Acme Merger/plan", "Open", ("jdoe", "Projects", "old", "Acme", "Merger", "plan")),
            (r"Clean C:\Users\Jane Doe's files\tax", "Clean", ("Jane", "Doe", "'s", "files", "tax")),
            ('Open "/Users/jdoe/Projects (old)/plan" later', "Open later", ("jdoe", "Projects", "old", "plan")),
            ("Open (/Users/jdoe/Projects (old)/plan) later", "Open later", ("jdoe", "Projects", "old", "plan")),
            (r"Fix %USERPROFILE%\Documents", "Fix", ("USERPROFILE", "Documents")),
            ("Fix $HOME/keys", "Fix", ("HOME", "keys")),
            ("Fix ${HOME}/secret notes", "Fix", ("HOME", "secret", "notes")),
        ]
        for idx, (raw_title, expected_keep, forbidden_parts) in enumerate(path_cases):
            ev = [{"id": f"path-{idx}", "kind": "stopped", "project": "shop", "title": raw_title, "at": DAY}]
            pmsgs, _ = news.decide(ev, now=DAY + dt.timedelta(minutes=5), quiet="off")
            self.assertEqual(len(pmsgs), 1)
            self.assertIn(expected_keep, pmsgs[0], f"expected {expected_keep!r} in {pmsgs[0]!r}")
            for part in forbidden_parts:
                self.assertNotIn(part, pmsgs[0], f"leaked {part!r} from {raw_title!r} into {pmsgs[0]!r}")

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


if __name__ == "__main__":
    unittest.main()
