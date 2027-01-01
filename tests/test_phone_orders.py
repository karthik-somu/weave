"""Telegram: who may answer, and what they may order (phone_orders.py, v0.34, section 1).
Run: python3 -m unittest discover -s tests -p "test_phone_orders.py"

Nothing here reaches Telegram: `stand_in_telegram.py` answers in its place. The home folder and the project are throwaway ones, and
the accounts and the token are made up. What the tests ask of the module:

  link(address=…, now=time.time, sleep=time.sleep)
      waits in the user's own terminal until an account sends the one-time code, which it prints on a line of its own (six characters or
      more, no spaces). That account is the only one accepted from then on, in place of an earlier one. "" when it is linked, else why
      not. It never waits other than by calling `sleep`, and tells the time only by `now`. Anywhere else than at a terminal of the
      user's own (creel.is_person) it shows no code, asks Telegram nothing and says why
  take(loom, api, address=…, now=time.time)
      one look at what was written to the bot since the last one, and what follows from it. `api` is the module loom.py, as
      unattended.py and treadle.py are given it. Called without the lock. What it gives back is free
  questions(loom)
      {number: Ticket id as loom.mark gives it} for the Parked Tickets, as news.decide takes it. A number stays with its question: it
      doesn't change when another one is answered, and no later question gets it, also not one of the same Ticket

What a message says: `pause`, `resume` or `status`, alone, in any case, with or without a `/`. Anything else is an answer. It names its
question by its number in front (`#2 Yes`, `2 Yes` or `2: Yes`; the number isn't part of the answer), or by being a reply to a message of
the bot's that names exactly one question as news.py writes it (`question #2`); then the whole text is the answer. When the module asks
which question is meant, it writes each number that waits as `#2`.

The changes are those of the terminal: an answer goes through unattended.answer, pause and resume are loom's events `pause` and `resume`.
Each order is on record as loom's event `phone-order`, whose data has `order` (answer, pause, resume or status) and `taken` (true or false).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib
import io
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import quick  # noqa: F401  (first: it decides where compiled files go)
from stand_in_telegram import BOT, TOKEN, USER, StandIn
from test_loom import L, sh
from test_unattended import RunCase

import hubs  # noqa: E402  (test_loom put the scripts folder on sys.path)
import news  # noqa: E402
import phone  # noqa: E402
import spool  # noqa: E402
import unattended as U  # noqa: E402

SCRIPTS = Path(L.__file__).resolve().parent
STRANGER = 4200000002
DAY = 24 * 60 * 60
MINUTE = 60

# One step in a program of its own: (project, the stand-in's address, the order, when to break off: "before" or "after" its change, or "").
# It ends there as a computer that loses its power does: nothing after that point runs, no `finally` either.
STEP = f"""import os, sys
from pathlib import Path
sys.path.insert(0, {str(SCRIPTS)!r})
import loom as L, unattended as U, phone_orders
project, address, order, when = sys.argv[1:]

def broken(change, is_it):
    def run(*a, **kw):
        if is_it(a) and when == "before":
            os._exit(9)
        got = change(*a, **kw)
        if is_it(a) and when == "after":
            os._exit(9)
        return got
    return run

if order == "answer":
    U.answer = broken(U.answer, lambda a: True)
elif order:
    L.Loom.event = broken(L.Loom.event, lambda a: a[1] == order)
phone_orders.take(L.Loom(Path(project)), L, address=address)
"""

# The same, but it ends within the answer: once the call `n` of what `what` names is over ("queue": before it)
INSIDE = STEP.partition("def broken")[0].replace("project, address, order, when", "project, address, what, n") + """
def ends(owner, name, before=False):
    change, left = getattr(owner, name), [int(n)]
    def run(*a, **kw):
        left[0] -= 1
        if before and not left[0]:
            os._exit(9)
        got = change(*a, **kw)
        if not left[0]:
            os._exit(9)
        return got
    setattr(owner, name, run)

if what == "queue":
    ends(U, "queue", True)
elif what == "record":
    ends(L, "write_record")
elif what == "field":
    ends(L.Ticket, "set_field")
else:
    ends(L.Loom, "move")
phone_orders.take(L.Loom(Path(project)), L, address=address)
"""

# The same, but it ends right after the first order is on record
AFTER_RECORD = STEP.partition("def broken")[0].replace("project, address, order, when", "project, address") + """
record = phone_orders._record
def boom(*a, **kw):
    record(*a, **kw)
    os._exit(9)
phone_orders._record = boom
phone_orders.take(L.Loom(Path(project)), L, address=address)
"""

_started: list[str] | None = None        # what programs were started with, while a test looks


def _watch(event: str, args: tuple) -> None:
    if _started is not None and event in ("subprocess.Popen", "os.exec", "os.posix_spawn", "os.spawn", "os.system"):
        _started.append(repr(args))


sys.addaudithook(_watch)


@contextlib.contextmanager
def programs():
    """Every program this one starts meanwhile, with its arguments."""
    global _started
    _started = got = []
    try:
        yield got
    finally:
        _started = None


class Repeats(StandIn):
    """Brings everything again to the next `again` calls, also what was confirmed. With `meet`, two callers get their answer together."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.again, self.meet = 0, None

    def getUpdates(self, args: dict):
        if self.meet:
            with contextlib.suppress(threading.BrokenBarrierError):     # steps that wait for each other never meet here
                self.meet.wait(3)
        with self._lock:
            if self.again:
                self.again -= 1
                return 200, list(self.updates)
            return 200, [u for u in self.updates if u["update_id"] >= int(args.get("offset") or 0)]


class PhoneOrderTests(RunCase):
    maxDiff = None

    def setUp(self):
        super().setUp()
        clean = {k: v for k, v in self.env.items() if not k.startswith("CLAUDE_")}
        for p in (mock.patch.dict(os.environ, {**clean, "WEAVE_ROLE": "orchestrator", "WEAVE_AGENT": "orchestrator"}, clear=True),
                  mock.patch.object(spool, "terminal", lambda: True), mock.patch.object(hubs, "above", lambda: [])):
            p.start()
            self.addCleanup(p.stop)
        with mock.patch.object(phone, "_store_put", lambda token: False):       # so it is in a file of this home, never in a real store
            phone._keep(TOKEN, BOT["username"])
        self.orders = importlib.import_module("phone_orders")
        self.said = ""              # all that the steps printed
        self.plan_three(risk="low")
        self.begin()

    # ------------------------------------------------ what a test does

    def telegram(self, kind=StandIn) -> StandIn:
        return self.enterContext(kind())

    def link(self, telegram: StandIn, *writes) -> tuple[str, str]:
        """Link an account on a clock of its own. `writes`: (seconds from the start, what somebody then does with the code and the time).
        Gives why it failed, "" when it didn't, and the code."""
        start = time.time()
        clock, out, todo = [start], io.StringIO(), sorted(writes, key=lambda w: w[0])

        def code() -> str:
            alone = [x.strip() for x in out.getvalue().splitlines() if re.fullmatch(r"\s*[A-Za-z0-9-]{6,}\s*", x)]
            self.assertEqual(len(alone), 1, f"one line should hold the code and nothing else:\n{out.getvalue()}")
            return alone[0]

        def sleep(seconds: float) -> None:
            self.assertGreater(seconds, 0)
            clock[0] += seconds
            self.assertLess(clock[0], start + 60 * MINUTE, "it still waits after an hour")
            while todo and start + todo[0][0] <= clock[0]:
                todo.pop(0)[1](code(), int(clock[0]))
        with contextlib.redirect_stdout(out):
            why = self.orders.link(address=telegram.address, now=lambda: clock[0], sleep=sleep)
        return why, code()

    def linked(self, telegram: StandIn, user: int = USER) -> None:
        why, _ = self.link(telegram, (1, lambda code, at: telegram.write(code, user=user, date=at)))
        self.assertEqual(why, "")
        telegram.sent.clear()

    def take(self, telegram: StandIn, *texts: str, **more) -> None:
        for x in texts:
            telegram.write(x, **more)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.orders.take(self.lm(), L, address=telegram.address)
        self.said += out.getvalue()

    def heard(self, telegram: StandIn, user: int) -> bool:
        """Whether weave takes orders from this account: it answers when asked for the status."""
        telegram.sent.clear()
        self.take(telegram, "status", user=user)
        got = [x["chat"] for x in telegram.sent]
        telegram.sent.clear()
        self.assertLessEqual(set(got), {user})
        return bool(got)

    def ask(self, tid: str, question: str) -> int:
        """A Ticket asks the user something. Gives the question's number."""
        lm = self.lm()
        with lm.lock():
            U.park(lm, lm.ticket(tid), "question", question)
        return self.number(tid)

    def number(self, tid: str) -> int:
        got = [n for n, i in self.orders.questions(self.lm()).items() if i == tid]
        self.assertEqual(len(got), 1, f"{tid} should have one number")
        self.assertIsInstance(got[0], int)
        self.assertGreater(got[0], 0)
        return got[0]

    def told(self, *tids: str, short: bool = False) -> dict:
        """The bot's message about these questions, as news.py writes it: what the user replies to."""
        at = time.time() - 10 * MINUTE
        texts, _ = news.decide([{"id": i, "kind": "needs_you", "ticket": i, "title": self.lm().ticket(i).title, "at": at} for i in tids], time.time(),
                               quiet="off", short=short, project="proj", questions=self.orders.questions(self.lm()))
        self.assertEqual(len(texts), 1)
        return {"message_id": 7, "from": BOT, "chat": {"id": USER, "type": "private"}, "date": int(at), "text": texts[0]}

    def step(self, telegram: StandIn, order: str = "", when: str = "") -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, "-c", STEP, str(self.repo), telegram.address, order, when], cwd=self.repo, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    # ------------------------------------------------ what a test looks at

    def events(self, *kinds: str) -> list[dict]:
        return [e for e in self.lm().events()[0] if e["ev"] in kinds]

    def record(self) -> list[tuple[str, bool]]:
        return [(e["data"]["order"], e["data"]["taken"]) for e in self.events("phone-order")]

    def paused(self) -> bool:
        return self.lm().paused() is not None

    def answers(self, tid: str) -> list[str]:
        """What the next brief of a Ticket holds from the user, oldest first: each question with its answer."""
        lm = self.lm()
        kept = lm.records("checkpoints", lm.ticket(tid))
        kept.sort(key=lambda p: [int(n) for n in re.findall(r"\d+", p.stem)])       # the second one of a second is `…-2`
        texts = [p.read_text(encoding="utf-8") for p in kept]
        return [m[1] for x in texts if (m := re.search(r"## The user's answer\n\n(.*?)\n(?=\n## The Checkpoint before it\n|\Z)", x, re.S))]

    def facts(self) -> dict:
        """All that an order could change, but for the records of answers and of the events, and Windows' empty lock files."""
        lm, orch, weave = self.lm(), self.repo / ".orchestrator", Path(os.environ["HOME"]) / ".weave"
        kept = [p for p in weave.rglob("*") if p.is_file() and not {weave / "phone", weave / "locks"} & {*p.parents}]
        return {"tickets": {i: t.text for i, t in lm.tickets().items()}, "paused": self.paused(), "approved": sorted(lm.approved_features()),
                "config": (orch / "config.toml").read_text(), "refs": sh("git for-each-ref", self.repo), "changes": sh("git status --porcelain -- . ':!.orchestrator'", self.repo),
                "home": {str(p): p.read_bytes() for p in kept}, "token": (weave / "phone" / "token").read_bytes(), "rules": U.active(lm)["rules"]}

    # ------------------------------------------------ the tests

    def test_only_the_linked_account(self):
        telegram = self.telegram()
        n = self.ask("auth/01", "Keep the old cookie name?")
        orders = (f"#{n} Rename it", "pause", "status")
        before = self.facts()

        self.take(telegram, *orders)
        self.assertEqual((self.facts(), telegram.sent), (before, []), "no account is linked yet")
        self.linked(telegram)

        same_name = {"id": STRANGER, "is_bot": False, "first_name": "Somebody", "username": "the_user"}
        person = {"id": USER, "is_bot": False, "first_name": "Somebody", "username": "the_user"}
        origin = {"type": "user", "sender_user": person, "date": int(time.time())}
        others = {
            "another account": {"user": STRANGER},
            "another account with the same name": {"user": STRANGER, "from": same_name},
            "a group": {"chat": -4200000003, "kind": "group"},
            "a large group": {"chat": -1004200000003, "kind": "supergroup"},
            "a group, somebody else": {"user": STRANGER, "chat": -4200000003, "kind": "group"},
            "forwarded": {"forward_origin": origin},
            "forwarded from somebody who hides": {"forward_origin": {"type": "hidden_user", "sender_user_name": "Somebody", "date": 1}},
            "forwarded, as Telegram told it before 2024": {"forward_from": person, "forward_date": int(time.time())},
        }
        for who, how in others.items():
            with self.subTest(who):
                self.take(telegram, *orders, **how)
                self.assertEqual(self.facts(), before)
                self.assertEqual(telegram.sent, [])
        with self.subTest("a channel"):
            channel = {"id": -1004200000004, "type": "channel", "title": "News"}
            for x in orders:
                i = telegram.write(x)
                telegram.updates[-1] = {"update_id": i, "channel_post": {"message_id": i, "sender_chat": channel, "chat": channel, "date": int(time.time()), "text": x}}
            self.take(telegram)
            self.assertEqual(self.facts(), before)
            self.assertEqual(telegram.sent, [])
        self.assertNotIn(True, [taken for _, taken in self.record()])

        # the linked account's own orders do count
        self.take(telegram, "status")
        self.assertEqual([x["chat"] for x in telegram.sent], [USER])
        self.assertIn("proj", telegram.sent[0]["text"])
        self.assertNotIn("cookie name", telegram.sent[0]["text"])       # Telegram never gets what a question says
        self.assertEqual(self.facts(), before)
        self.take(telegram, "Pause")
        self.assertTrue(self.paused())
        self.take(telegram, "/resume")
        self.assertFalse(self.paused())
        self.take(telegram, orders[0])
        self.assertEqual(self.answers("auth/01"), ["Asked: Keep the old cookie name?\n\nRename it"])
        self.assertEqual({x["chat"] for x in telegram.sent}, {USER})

    def test_linking_code(self):
        def wrong(code: str) -> str:
            return ("1" if code[0] != "1" else "2") + code[1:]

        def sends(what=lambda code: code, **how):
            return lambda code, at: telegram.write(what(code), date=at, **how)

        with self.subTest("a late one"):
            telegram = self.telegram()
            why, code = self.link(telegram, (10 * MINUTE + 1, sends()))
            self.assertTrue(why)
            self.take(telegram, code)
            self.assertFalse(self.heard(telegram, USER))
        with self.subTest("the sixth try, each on its own"):
            telegram = self.telegram()
            why, code = self.link(telegram, *((10 * i, sends(wrong)) for i in range(1, 6)), (60, sends()))
            self.assertTrue(why)
            self.assertEqual(telegram.sent, [])
            self.take(telegram, code)
            self.assertFalse(self.heard(telegram, USER))
        with self.subTest("the sixth try, all at once"):
            telegram = self.telegram()
            why, _ = self.link(telegram, *[(1, sends(wrong))] * 5, (1, sends()))
            self.assertTrue(why)
            self.assertFalse(self.heard(telegram, USER))
        with self.subTest("not in a private chat, or forwarded"):
            telegram = self.telegram()
            why, _ = self.link(telegram, (1, sends(chat=-4200000003, kind="group")),
                               (2, sends(forward_origin={"type": "hidden_user", "sender_user_name": "Somebody", "date": 1})))
            self.assertTrue(why)
            self.assertEqual(telegram.sent, [])
            self.assertFalse(self.heard(telegram, USER))
        for name, what, value in (("not at a terminal", "terminal", lambda: False), ("typed by an agent", "harness_pid", lambda: (1, "x"))):
            with self.subTest(name), mock.patch.object(spool if what == "terminal" else hubs, what, value):
                telegram, out = self.telegram(), io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertTrue(self.orders.link(address=telegram.address, now=time.time, sleep=lambda s: self.fail("it waits for a code")))
                self.assertEqual(telegram.requests, [])
                self.assertNotRegex(out.getvalue(), r"(?m)^\s*[A-Za-z0-9-]{6,}\s*$")

        telegram = self.telegram()
        with self.subTest("the fifth try, after nine minutes"):
            why, first = self.link(telegram, *((10 * i, sends(wrong, user=STRANGER)) for i in range(1, 5)), (9 * MINUTE, sends()))
            self.assertEqual(why, "")
            self.assertTrue(self.heard(telegram, USER))
        with self.subTest("a second use"):
            self.take(telegram, first, user=STRANGER)               # nothing waits for a code now
            self.assertFalse(self.heard(telegram, STRANGER))
            self.assertTrue(self.heard(telegram, USER))
            why, second = self.link(telegram, (1, sends(lambda _: first, user=STRANGER)))
            self.assertNotEqual(first, second)
            self.assertTrue(why)
            self.assertFalse(self.heard(telegram, STRANGER))
        with self.subTest("another account takes its place"):
            self.linked(telegram, STRANGER)
            self.assertTrue(self.heard(telegram, STRANGER))
            self.assertFalse(self.heard(telegram, USER))

    def test_answer_goes_to_its_question(self):
        telegram = self.telegram()
        self.linked(telegram)
        one, two = self.ask("auth/01", "Keep the old name?"), self.ask("auth/03", "Which colour?")
        self.assertNotEqual(one, two)
        before = self.facts()

        unclear = {"no question named": ("Rename it", {}), "a number that isn't one": (f"#{one + two + 50} Rename it", {}), "no answer": (f"#{one}", {}),
                   "a reply to both": ("Rename it", {"reply_to_message": self.told("auth/01", "auth/03")}),
                   "a reply to a short message": ("Rename it", {"reply_to_message": self.told("auth/01", "auth/03", short=True)})}
        for name, (text, how) in unclear.items():
            with self.subTest(name):
                telegram.sent.clear()
                self.take(telegram, text, **how)
                self.assertEqual(self.facts(), before)
                self.assertEqual(self.answers("auth/01") + self.answers("auth/03"), [])
                if name == "no question named":                     # weave asks which
                    self.assertEqual([x["chat"] for x in telegram.sent], [USER])
                    for n in (one, two):
                        self.assertRegex(telegram.sent[0]["text"], rf"#{n}\b")

        with self.subTest("a reply"):
            self.take(telegram, "2 shades of grey", reply_to_message=self.told("auth/03"))      # all of it is the answer
            self.assertEqual(self.answers("auth/03"), ["Asked: Which colour?\n\n2 shades of grey"])
            self.assertEqual(self.answers("auth/01"), [])
            self.assertEqual([self.state(i)["state"] for i in ("auth/01", "auth/03")], ["BLOCKED", "READY"])
        with self.subTest("numbers stay with their question"):
            self.assertEqual(self.number("auth/01"), one)
            old, again = self.told("auth/01"), self.ask("auth/03", "Which size?")
            self.assertNotIn(again, (one, two))
            self.take(telegram, f"#{two} Blue")                     # an answer to the question before
            self.assertEqual(len(self.answers("auth/03")), 1)
        with self.subTest("a number"):
            self.take(telegram, f"#{again} Large,\nand round", f"{one}: Rename it")     # both in one look
            self.assertEqual(self.answers("auth/03")[1:], ["Asked: Which size?\n\nLarge,\nand round"])
            self.assertEqual(self.answers("auth/01"), ["Asked: Keep the old name?\n\nRename it"])
            self.assertEqual(self.orders.questions(self.lm()), {})
        with self.subTest("a reply to a question that was answered"):
            self.ask("auth/01", "Something else?")
            self.take(telegram, "Yes", reply_to_message=old)
            self.assertEqual(len(self.answers("auth/01")), 1)
        with self.subTest("a number without a sign"):
            self.take(telegram, f"{self.number('auth/01')} Yes")
            self.assertEqual(self.answers("auth/01")[1:], ["Asked: Something else?\n\nYes"])

    def test_answer_goes_to_its_question_in_joined_news(self):
        """On its own, since it looks at all the answers of a Ticket that has none before."""
        telegram = self.telegram()
        self.linked(telegram)
        one = self.ask("auth/01", "Keep the old name?")
        at = time.time() - 10 * MINUTE
        texts, _ = news.decide([{"id": "s1", "kind": "stopped", "ticket": "auth/02", "title": "Build failed", "at": at},
                                {"id": "q1", "kind": "needs_you", "ticket": "auth/01", "title": self.lm().ticket("auth/01").title, "at": at + 10}],
                               time.time(), quiet="off", short=False, project="proj", questions=self.orders.questions(self.lm()))
        self.assertEqual(len(texts), 1)
        self.assertIn(f"question #{one}", texts[0])
        bot_msg = {"message_id": 8, "from": BOT, "chat": {"id": USER, "type": "private"}, "date": int(at), "text": texts[0]}
        self.take(telegram, "Rename it", reply_to_message=bot_msg)
        self.assertEqual(self.answers("auth/01"), ["Asked: Keep the old name?\n\nRename it"])
        self.assertEqual(self.state("auth/01")["state"], "READY")

    def test_nothing_else_can_be_ordered(self):
        self.ticket("pay", 1, "Card form", risk="high")             # a plan that waits for the user's yes
        self.loom("thread", "pay")
        telegram = self.telegram()
        self.linked(telegram)
        self.ask("auth/03", "Which colour?")

        def answered(do) -> tuple[list[str], str]:
            """The kinds of event an answer leaves, and what the Ticket's next brief gets. All else is as before the question."""
            before, had = self.facts(), len(self.answers("auth/01"))
            n = self.ask("auth/01", "Go on?")
            seen = len(self.lm().events()[0])
            do(n)
            self.assertEqual(self.facts(), before)
            got = self.answers("auth/01")[had:]
            self.assertEqual(len(got), 1)
            return [e["ev"] for e in self.lm().events()[0][seen:] if e["ev"] != "phone-order"], got[0]

        kinds, body = answered(lambda n: self.loom("snag", "auth/01", "--answer", "-", stdin="Rename it"))
        self.assertEqual(body, "Asked: Go on?\n\nRename it")
        self.assertIn("queue-add", kinds)

        ran = self.base / "ran"
        texts = ("approve", "/approve", "approve pay", "weave review plan pay --approve", "merge", "merge weave/auth into main", "spend 100", "autorun rule spend=100 --yes",
                 "settings models.default opus", "weave settings phone off", "secrets show", "pause", "status", "ok --yes", "auth/03 Blue",
                 f"$(touch '{ran}')", f"`touch '{ran}'`", f"'; touch '{ran}' #", f"!touch '{ran}'", "-", str(self.repo / "README.md"), "--clear")
        for text in texts:
            with self.subTest(text):
                with programs() as started:
                    got = answered(lambda n: self.take(telegram, f"#{n} {text}"))
                self.assertEqual(got, (kinds, f"Asked: Go on?\n\n{text}"))
                self.assertFalse(ran.exists())
                self.assertFalse([x for x in started if str(ran) in x], "no program is given what a message says")

        self.ask("auth/01", "Go on?")
        before, had = self.facts(), len(self.answers("auth/01"))
        seen = len(self.lm().events()[0])
        self.take(telegram, *(x for x in texts if x not in ("pause", "status")))        # with two questions waiting and none named
        self.assertEqual(self.facts(), before)
        self.assertEqual((len(self.answers("auth/01")), self.answers("auth/03")), (had, []))
        self.assertLessEqual({e["ev"] for e in self.lm().events()[0][seen:]}, {"phone-order"})
        self.assertFalse(ran.exists())

    def test_each_message_once(self):
        telegram = self.telegram(Repeats)
        self.linked(telegram)

        with self.subTest("a break after a refused pause is on record"):       # first, while the record is empty
            self.loom("tie")
            self.assertTrue(self.paused())
            telegram.write("pause")
            p = subprocess.run([sys.executable, "-c", AFTER_RECORD, str(self.repo), telegram.address], cwd=self.repo, stdin=subprocess.DEVNULL,
                               capture_output=True, encoding="utf-8", timeout=120)
            self.assertEqual(p.returncode, 9, p.stdout + p.stderr)
            self.assertEqual(self.record(), [("pause", False)])
            self.loom("rethread", "--resume")
            self.assertFalse(self.paused())
            self.take(telegram)
            self.assertFalse(self.paused(), "already-refused pause was applied after the user resumed")
            self.assertEqual(self.record(), [("pause", False)])
        with self.subTest("a repeated update"):
            self.take(telegram, "pause", "status", f"#{self.ask('auth/01', 'Which name?')} Rename it")
            self.assertTrue(self.paused())
            self.loom("rethread", "--resume")
            self.ask("auth/01", "Which size?")
            telegram.sent.clear()
            telegram.again = 1
            self.take(telegram)
            self.assertEqual(telegram.again, 0)
            self.assertFalse(self.paused())
            self.assertEqual(self.answers("auth/01"), ["Asked: Which name?\n\nRename it"])
            self.assertEqual(telegram.sent, [])
        with self.subTest("a message that was changed later"):
            i, first = telegram.write("hello"), next(u["message"] for u in telegram.updates if u.get("message", {}).get("text") == "pause")
            telegram.updates[-1] = {"update_id": i, "edited_message": {**first, "edit_date": int(time.time())}}
            self.take(telegram)
            self.assertFalse(self.paused())
        with self.subTest("older than a day"):
            self.take(telegram, "pause", date=int(time.time()) - DAY - MINUTE)
            self.assertFalse(self.paused())
            self.take(telegram, "pause", date=int(time.time()) - DAY + 10 * MINUTE)
            self.assertTrue(self.paused())
            self.loom("rethread", "--resume")

        with self.subTest("two steps at once"):
            have, seen = len(self.answers("auth/01")), len(self.record())
            telegram.write(f"#{self.number('auth/01')} Large")
            telegram.write("status")
            telegram.write("pause")
            telegram.updates, telegram.again, telegram.meet = telegram.updates[-3:], 2, threading.Barrier(2)
            telegram.sent.clear()
            pauses = len(self.events("pause"))
            for p in [self.step(telegram), self.step(telegram)]:
                out = p.communicate(timeout=120)[0]
                self.assertEqual(p.returncode, 0, out)
            telegram.meet = None
            self.assertEqual(self.answers("auth/01")[have:], ["Asked: Which size?\n\nLarge"])
            self.assertEqual(len(self.events("pause")), pauses + 1)
            self.assertEqual(sorted(self.record()[seen:]), [("answer", True), ("pause", True), ("status", True)])
            self.assertEqual(sum("proj" in x["text"] for x in telegram.sent), 1, telegram.sent)     # one status
            self.loom("rethread", "--resume")

        for order in ("answer", "pause", "resume"):
            for when in ("before", "after"):
                with self.subTest(f"a break {when} the change", order=order):
                    self.break_off(telegram, order, when)

    def break_off(self, telegram: StandIn, order: str, when: str) -> None:
        """A step ends in the middle of an order, and the next ones go on from there."""
        def count() -> int:
            return len(self.answers("auth/01")) if order == "answer" else len(self.events(order))

        text = order
        if order == "answer":
            text = f"#{self.ask('auth/01', f'The {when} one?')} Yes"
        elif order == "resume":
            self.loom("tie")
        had, seen = count(), len(self.record())
        telegram.write(text)
        p = self.step(telegram, order, when)
        out = p.communicate(timeout=120)[0]
        self.assertEqual(p.returncode, 9, f"the step never came to its change:\n{out}")
        self.assertEqual(count(), had + (when == "after"))
        if when == "after":         # the user goes on at the computer, and the order must not come again on top of that
            if order == "answer":
                self.ask("auth/01", "The next one?")
            else:
                self.loom(*(("rethread", "--resume") if order == "pause" else ("tie",)))
        now = count()
        self.take(telegram)
        self.take(telegram)
        self.assertEqual(count(), now + (when == "before"))
        if order == "answer":
            self.assertEqual(self.answers("auth/01")[had:], [f"Asked: The {when} one?\n\nYes"])
            self.assertEqual(self.lm().ticket("auth/01").state, "READY" if when == "before" else "BLOCKED")
        else:
            self.assertEqual(self.paused(), (order == "pause") == (when == "before"))
        self.assertEqual(self.record()[seen:], [(order, True)])
        if self.paused():
            self.loom("rethread", "--resume")
        if self.lm().ticket("auth/01").state == "BLOCKED":
            self.loom("snag", "auth/01", "--answer", "-", stdin="ok")

    def test_a_break_within_an_answer(self):
        telegram = self.telegram()
        self.linked(telegram)
        # its record is written; the question is gone from the Ticket; the Ticket has its new state, but no event says so; the event is there
        for what, n in (("record", 1), ("field", 1), ("field", 2), ("move", 1), ("queue", 1)):
            with self.subTest(what, n=n):
                had, seen, queued = len(self.answers("auth/01")), len(self.record()), len(self.events("queue-add"))
                telegram.write(f"#{self.ask('auth/01', f'{what} {n}?')} Yes")
                p = subprocess.run([sys.executable, "-c", INSIDE, str(self.repo), telegram.address, what, str(n)], cwd=self.repo, stdin=subprocess.DEVNULL,
                                   capture_output=True, encoding="utf-8", timeout=120)
                self.assertEqual(p.returncode, 9, p.stdout + p.stderr)
                self.take(telegram)
                self.take(telegram)
                self.assertEqual(self.answers("auth/01")[had:], [f"Asked: {what} {n}?\n\nYes"])
                self.assertEqual(self.state("auth/01")["state"], "READY")
                self.assertFalse(self.field("auth/01", "snag"))
                self.assertEqual(self.record()[seen:], [("answer", True)])
                self.assertEqual(len(self.events("queue-add")), queued + 1)
                self.assertEqual(self.orders.questions(self.lm()), {})

    def inside(self, telegram: StandIn, what: str, n: int = 1) -> None:
        """A step that ends within an answer."""
        p = subprocess.run([sys.executable, "-c", INSIDE, str(self.repo), telegram.address, what, str(n)], cwd=self.repo, stdin=subprocess.DEVNULL,
                           capture_output=True, encoding="utf-8", timeout=120)
        self.assertEqual(p.returncode, 9, p.stdout + p.stderr)

    def test_a_break_within_an_answer_of_several_lines(self):
        telegram = self.telegram()
        self.linked(telegram)
        for what, end in (("queue", "\r\n"), ("queue", "\r"), ("record", "\r\n")):
            with self.subTest(what, end=end):
                had, seen, queued = len(self.answers("auth/01")), len(self.record()), len(self.events("queue-add"))
                telegram.write(f"#{self.ask('auth/01', 'Which lines?')} Line one{end}Line two")
                self.inside(telegram, what)
                self.take(telegram)
                self.take(telegram)
                self.assertEqual(self.answers("auth/01")[had:], ["Asked: Which lines?\n\nLine one\nLine two"])
                self.assertEqual(self.record()[seen:], [("answer", True)])
                self.assertEqual(len(self.events("queue-add")), queued + 1)

    def test_another_account_does_not_carry_on_an_unfinished_order(self):
        telegram = self.telegram()
        accounts = [USER, STRANGER] * 4

        def replaced(break_off) -> list[tuple[str, bool]]:
            """What is on record once another account took the place of the one whose order broke off."""
            seen, user = len(self.record()), accounts.pop(0)
            self.linked(telegram, user)
            break_off(user)
            self.linked(telegram, accounts[0])
            self.take(telegram)
            self.take(telegram)
            self.assertEqual(telegram.sent, [])
            return self.record()[seen:]

        def step(text: str, order: str, when: str):
            def run(user: int) -> None:
                telegram.write(text, user=user)
                p = self.step(telegram, order, when)
                out = p.communicate(timeout=120)[0]
                self.assertEqual(p.returncode, 9, out)
            return run

        def answer(what: str):
            def run(user: int) -> None:
                telegram.write(f"#{self.ask('auth/01', 'Which name?')} Rename it", user=user)
                self.inside(telegram, what)
            return run

        with self.subTest("before the change"):
            self.assertEqual(replaced(step("pause", "pause", "before")), [("pause", False)])
            self.assertFalse(self.paused(), "the replaced account's unfinished pause ran after a new account linked")
        with self.subTest("before the reply"):
            self.assertEqual(replaced(step("status", "phone-order", "before")), [("status", True)])
        with self.subTest("after the change"):                      # it is made, so the record says so
            self.assertEqual(replaced(step("pause", "pause", "after")), [("pause", True)])
            self.assertTrue(self.paused())
            self.loom("rethread", "--resume")
        with self.subTest("a refusal without a date"):
            def undated(user: int) -> None:
                telegram.write("pause", user=user)
                del telegram.updates[-1]["message"]["date"]
                out = self.step(telegram, "phone-order", "before").communicate(timeout=120)[0]
                self.assertEqual(out, "")
            self.assertEqual(replaced(undated), [("pause", False)])
        with self.subTest("within an answer that is given"):        # what is left of it is done
            queued = len(self.events("queue-add"))
            self.assertEqual(replaced(answer("queue")), [("answer", True)])
            self.assertEqual(len(self.events("queue-add")), queued + 1)
        with self.subTest("within an answer that isn't given yet"):  # the question waits as before
            self.assertEqual(replaced(answer("field")), [("answer", False)])
            self.assertEqual((self.lm().ticket("auth/01").state, len(self.answers("auth/01"))), ("BLOCKED", 1))
            self.number("auth/01")
            self.loom("snag", "auth/01", "--answer", "-", stdin="ok")
        with self.subTest("the same account once more"):
            self.linked(telegram)
            step("pause", "pause", "before")(USER)
            self.linked(telegram)
            self.take(telegram)
            self.assertTrue(self.paused())

    def test_a_reply_to_joined_news_with_a_very_short_title(self):
        telegram = self.telegram()
        self.linked(telegram)
        one = self.lm().ticket("auth/01")
        one.path.write_text(one.text.replace(one.title, "Go to bed", 1), encoding="utf-8")
        self.assertEqual(self.lm().ticket("auth/01").title, "Go to bed")
        for shown, taken in (("Go…", True), ("Go t…; finished", True), ("G…", False), ("Go… on", False)):
            with self.subTest(shown):
                had, n = len(self.answers("auth/01")), self.ask("auth/01", "Which one?")
                self.take(telegram, "Yes", reply_to_message={**self.told("auth/01"), "text": f"proj: stopped — Pay; question #{n} — {shown}"})
                self.assertEqual(len(self.answers("auth/01")) - had, int(taken))
                if not taken:
                    self.loom("snag", "auth/01", "--answer", "-", stdin="ok")

    def test_a_linking_that_fails_keeps_the_linked_account_and_its_orders(self):
        telegram = self.telegram()
        self.linked(telegram)
        telegram.write("pause")
        why, _ = self.link(telegram, (5, lambda code, at: telegram.write("status", date=at)), (6, lambda code, at: telegram.write("no", user=STRANGER, date=at)))
        self.assertTrue(why)
        self.take(telegram)
        self.assertTrue(self.paused())
        self.assertEqual(self.record(), [("pause", True), ("status", True)])
        self.take(telegram)
        self.assertEqual(len(self.record()), 2)

    def test_a_title_is_not_taken_for_a_question(self):
        telegram = self.telegram()
        self.linked(telegram)
        one = self.ask("auth/01", "Keep the old name?")
        title = self.lm().ticket("auth/01").title

        def reply(text: str) -> None:
            self.take(telegram, "Rename it", reply_to_message={**self.told("auth/01"), "text": text})

        for text in (f"proj: stopped — Clean up; question #{one}", f"proj: stopped — Clean up; question #{one} — another title",
                     f"proj: stopped — See question #{one}", f"proj: question #{one} — {title}; question #{one + 50} — Another"):
            with self.subTest(text):
                telegram.sent.clear()
                reply(text)
                self.assertEqual(self.answers("auth/01"), [])
                self.assertRegex(telegram.sent[0]["text"], rf"#{one}\b")        # weave asks which
        for text in ("proj: question #{n} — Fix question #99", f"proj: finished — Pay; other: stopped; proj: question #{{n}} — {title}",
                     f"proj: stopped — Pay; question #{{n}} — {title[:4]}…; finished"):
            with self.subTest(text):
                had, n = len(self.answers("auth/01")), self.number("auth/01")
                reply(text.format(n=n))
                self.assertEqual(self.answers("auth/01")[had:], ["Asked: Keep the old name?\n\nRename it"])
            self.ask("auth/01", "Keep the old name?")

    def test_a_break_around_the_record(self):
        telegram = self.telegram()
        self.linked(telegram)
        self.ask("auth/01", "Which name?")
        cases = {"status": ("status", {}, "status", True), "too old": ("pause", {"date": int(time.time()) - 2 * DAY}, "pause", False),
                 "none named": ("Rename it", {}, "answer", False), "not waiting": ("#999 Yes", {}, "answer", False), "not paused": ("resume", {}, "resume", False)}
        for when in ("before", "after"):
            for name, (text, how, order, taken) in cases.items():
                with self.subTest(name, when=when):
                    seen = len(self.record())
                    telegram.sent.clear()
                    telegram.write(text, **how)
                    p = self.step(telegram, "phone-order", when)
                    out = p.communicate(timeout=120)[0]
                    self.assertEqual(p.returncode, 9, out)
                    self.take(telegram)
                    self.take(telegram)
                    self.assertEqual(self.record()[seen:], [(order, taken)])
                    self.assertEqual(len(telegram.sent), 1)
            with self.subTest("somebody else's, with one of the user's after it", when=when):
                seen = len(self.record())
                telegram.write("pause", user=STRANGER)
                telegram.write("status")
                p = self.step(telegram, "phone-order", when)
                out = p.communicate(timeout=120)[0]
                self.assertEqual(p.returncode, 9, out)
                self.take(telegram)
                self.take(telegram)
                self.assertEqual(sorted(self.record()[seen:]), [("pause", False), ("status", True)])
            with self.subTest("only somebody else's", when=when):
                seen = len(self.record())
                telegram.write("pause", user=STRANGER)
                p = self.step(telegram, "phone-order", when)
                out = p.communicate(timeout=120)[0]
                self.assertEqual(p.returncode, 9, out)
                self.take(telegram)
                self.take(telegram)
                self.assertEqual(self.record()[seen:], [("pause", False)])

    def test_numbers_that_cannot_be_read(self):
        telegram = self.telegram()
        self.linked(telegram)
        n = self.ask("auth/01", "Which name?")
        (Path(os.environ["HOME"]) / ".weave" / "phone" / "numbers.json").write_text("{")
        self.assertEqual(self.orders.questions(self.lm()), {})
        self.take(telegram, f"#{n} Rename it", "pause")
        self.assertEqual(self.answers("auth/01"), [])
        self.assertTrue(self.paused())

    def test_on_record_without_the_id(self):
        telegram = self.telegram()
        self.linked(telegram)
        n = self.ask("auth/01", "Which name?")
        self.ask("auth/03", "Which colour?")
        start = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        self.take(telegram, "pause", "resume", "status", f"#{n} Rename it", f"#{n} Once more")
        self.ask("auth/01", "Which size?")
        self.take(telegram, "Large")
        self.take(telegram, "pause", date=int(time.time()) - 2 * DAY)
        self.take(telegram, "pause", user=STRANGER)

        mine = [("pause", True), ("resume", True), ("status", True), ("answer", True), ("answer", False), ("answer", False), ("pause", False)]
        self.assertEqual(self.record()[:len(mine)], mine)
        self.assertNotIn(True, [taken for _, taken in self.record()[len(mine):]])       # a stranger's may be there, as refused
        for e in self.events("phone-order"):
            at = dt.datetime.fromisoformat(e["ts"].replace("Z", "+00:00"))
            self.assertTrue(start <= at <= dt.datetime.now(dt.timezone.utc), e)
        holders = [str(p) for p in self.repo.rglob("*") if p.is_file() and any(str(i).encode() in p.read_bytes() for i in (USER, STRANGER))]
        self.assertEqual(holders, [])
        for i in (USER, STRANGER):
            self.assertNotIn(str(i), self.said)


if __name__ == "__main__":
    unittest.main()
