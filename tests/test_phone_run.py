"""Telegram during an autorun, and its set-up (treadle.py with phone.py, phone_orders.py and news.py, v0.34, section 1).
Run: python3 -m unittest discover -s tests -p "test_phone_run.py"

Nothing here reaches Telegram: `stand_in_telegram.py` answers in its place, and a step or a command that could ask Telegram runs in this
program, where `phone.ADDRESS` is the stand-in's. The home folder, the project, the accounts and the token are made up. The process that
a step starts to look for answers isn't started here: a test calls `treadle.watch`, which is all it does, on a clock of its own.
"""
from __future__ import annotations

import contextlib
import getpass
import io
import json
import os
import re
import socket
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

import quick  # noqa: F401  (first: it decides where compiled files go)
from stand_in_telegram import BOT, TOKEN, USER, StandIn
from test_loom import L
from test_treadle import Q, QueueCase

import helper  # noqa: E402  (test_loom put the scripts folder on sys.path)
import hubs  # noqa: E402
import phone  # noqa: E402
import phone_orders as P  # noqa: E402
import spool  # noqa: E402
import system  # noqa: E402
import unattended as U  # noqa: E402

STRANGER = 4200000002
MINUTE = 60


class Clock:
    """Time that passes only while somebody sleeps. `plan`: (seconds from the start, what happens then)."""

    def __init__(self, *plan, most=60 * MINUTE):
        self.start = self.at = time.time()
        self.todo, self.most = sorted(plan, key=lambda x: x[0]), most

    def now(self) -> float:
        return self.at

    def sleep(self, seconds: float) -> None:
        end = self.at + seconds
        while self.todo and self.start + self.todo[0][0] <= end:
            at, do = self.todo.pop(0)
            self.at = self.start + at
            do()
        self.at = end
        if self.at - self.start > self.most:
            raise AssertionError("it never ends")


class PhoneRunCase(QueueCase):
    maxDiff = None
    LINKED = True

    def setUp(self):
        super().setUp()
        clean = {k: v for k, v in self.env.items() if not k.startswith("CLAUDE") and k != "WEAVE_SESSION"}
        self.watches: list[str] = []            # the projects that a step started a look for
        for p in (mock.patch.dict(os.environ, {**clean, "WEAVE_ROLE": "orchestrator"}, clear=True), mock.patch.object(spool, "terminal", lambda: True),
                  mock.patch.object(hubs, "above", lambda: []), mock.patch.object(phone, "_store_put", lambda token: False),
                  mock.patch.object(phone, "_store_get", lambda timeout: self.fail("it opened the password store")),
                  mock.patch.object(phone, "_store_drop", lambda: True),
                  mock.patch.object(Q, "start_watch", lambda loom: self.watches.append(str(loom.root)))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        found = socket.getaddrinfo

        def here_only(host, *a, **kw):
            if host != "127.0.0.1":
                self.strayed.append(host)
                raise socket.gaierror(8, "no network in a test")
            return found(host, *a, **kw)
        self.strayed: list[str] = []
        p = mock.patch.object(socket, "getaddrinfo", here_only)
        p.start()
        self.addCleanup(lambda: self.assertEqual(self.strayed, [], "it looked for another address than the stand-in's"))
        self.addCleanup(p.stop)
        self.telegram = self.enterContext(StandIn())
        p = mock.patch.object(phone, "ADDRESS", self.telegram.address)
        p.start()
        self.addCleanup(p.stop)
        if self.LINKED:
            self.link()

    def tearDown(self):
        os.chdir(Path(__file__).parent)         # Windows removes no folder that a program is in
        super().tearDown()

    # ------------------------------------------------ what a test does

    def link(self, user: int = USER) -> None:
        phone._keep(TOKEN, BOT["username"])
        out = io.StringIO()

        def sleep(_):
            self.telegram.write(self.code(out.getvalue()), user=user)
        with contextlib.redirect_stdout(out):
            self.assertEqual(P.link(address=self.telegram.address, sleep=sleep), "")

    def code(self, said: str) -> str:
        found = re.findall(r"(?m)^ +([A-Z]{8})$", said)
        self.assertEqual(len(found), 1, said)
        return found[0]

    def typed(self, *words, token: str = TOKEN) -> tuple[int, str]:
        """`weave …` through loom.py, as the user at their terminal: the exit code and all that was said."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.object(getpass, "getpass", lambda *_, **__: token):
            code = L.main(list(words))
        return code, out.getvalue()

    def step(self) -> str:
        code, out = self.typed("treadle", "--step", "--root", str(self.repo))
        self.assertEqual(code, 0, out)
        self.sessions_over()
        return out

    def watch(self, *plan, at: float = 0) -> Clock:
        """What the process does that looks for answers, until it ends by itself."""
        clock = Clock(*plan)
        clock.at += at
        clock.start += at
        with contextlib.redirect_stdout(io.StringIO()):
            Q.watch(self.lm(), L, now=clock.now, sleep=clock.sleep)
        return clock

    def quiet(self, hours: str = "off") -> None:
        phone.choose("phone.quiet", hours)

    def ask(self, tid: str = "auth/01") -> int:
        lm = self.lm()
        with lm.lock():
            U.park(lm, lm.ticket(tid), "question", "Keep the old cookie name?")
        return next(n for n, i in P.questions(self.lm()).items() if i == tid)

    # ------------------------------------------------ what a test looks at

    def state_of(self, tid: str) -> str:
        return self.lm().ticket(tid).state

    def asked(self, method: str = "getUpdates") -> int:
        return sum(m == method for m, _ in self.telegram.requests)

    def texts(self) -> list[str]:
        self.assertLessEqual({x["chat"] for x in self.telegram.sent}, {USER})
        return [x["text"] for x in self.telegram.sent]


class RunTests(PhoneRunCase):
    def test_answer_within_a_minute(self):
        self.plan("Login form", "Session cookie")
        self.start()
        n, at, answer = self.ask(), {}, U.answer
        self.telegram.requests.clear()
        clock = Clock((100, lambda: (at.update(wrote=clock.at), self.telegram.write(f"#{n} Rename it"))))

        def applied(*a):
            at["applied"] = clock.at
            return answer(*a)
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(U, "answer", applied):
            Q.watch(self.lm(), L, now=clock.now, sleep=clock.sleep)
        self.assertLessEqual(at["applied"] - at["wrote"], MINUTE)
        self.assertEqual(self.state_of("auth/01"), "READY")
        self.assertIn("Rename it", "".join(p.read_text() for p in self.repo.rglob("checkpoints/**/*.md")))
        self.assertIn(f"Your answer to question #{n} is stored, and its work goes on.", self.texts())
        # no question waits, so nobody looks until the next step does
        self.assertLess(clock.at, clock.start + 100 + 10 * MINUTE)
        self.telegram.requests.clear()
        self.telegram.write("pause")
        self.watch()
        self.assertEqual(self.asked(), 0)
        self.assertIsNone(self.lm().paused())
        self.step()
        self.assertIsNotNone(self.lm().paused())
        self.assertEqual(self.calls(), [], "no model is used for it")

    def test_a_step_has_answers_looked_for_while_a_question_waits(self):
        self.plan("Login form")
        self.start()
        self.ask()
        self.step()
        self.assertEqual(self.watches, [str(self.repo.resolve())])
        # an order that frees work starts the next step at once, rather than in ten minutes
        n = next(iter(P.questions(self.lm())))
        before = (self.ctl / "timer").read_text()
        self.watch((5, lambda: self.telegram.write(f"#{n} Yes")))
        self.assertIn({"mac": "kickstart", "linux": "start --no-block", "windows": "/Run"}[system.NAME], (self.ctl / "timer").read_text()[len(before):])

    def test_what_a_step_starts_is_a_program_that_runs(self):
        self.plan("Login form")
        with contextlib.redirect_stdout(io.StringIO()):
            phone._off()                        # so it has nothing to do, and can't ask Telegram anything
        started = []
        with mock.patch.object(system, "start", lambda argv, **kw: started.append((argv, kw))):
            START_WATCH(self.lm())
        (argv, kw), = started
        self.assertTrue(kw["apart"])
        r = subprocess.run(argv, cwd=kw["cwd"], env=self.env, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_looking_blocks_nothing(self):
        self.quiet()                     # or the news of the end waits for the morning, when this runs at night
        self.plan("Login form", "Session cookie")
        self.start()
        self.ask()
        free = []

        def look(args, real=self.telegram.getUpdates):
            """While Telegram is asked: whether a step, and a command that changes the record, get their locks."""
            with Q.alone() as mine:
                free.append(mine)
            with open(system.lock_file(self.repo / ".orchestrator" / ".lock"), "a+") as fh:
                free.append(system.lock(fh, wait=False))
            return real(args)
        with mock.patch.object(self.telegram, "getUpdates", look):
            clock = self.watch((70, lambda: self.loom("treadle", "--stop")))
            self.assertGreaterEqual(len(free), 4)
            self.assertLess(clock.at - clock.start, 70 + MINUTE + Q.news.JOIN_SECONDS, "it ends with the autorun")
            looks = len(free)
            self.watch()
            self.assertEqual(len(free), looks)
            self.loom("treadle", "--start", "now", "--yes")
            self.step()
            self.assertGreater(len(free), looks)
            self.assertNotIn(False, free)
        # while another program looks, however long that takes, steps build, check and merge
        with P._lock(".orders.lock", False):
            out = "".join(self.step() for _ in range(5))
        self.assertIn("another step reads the bot's messages just now", out)
        self.assertEqual(self.state_of("auth/02"), "INTEGRATED", out)

    def test_pause_and_resume(self):
        self.plan("Login form", "Session cookie")
        self.start()
        self.telegram.write("pause")
        for _ in range(2):
            self.assertIn("Nothing done", self.step())
        self.assertEqual(self.calls(), [])
        self.assertIn("Paused: nothing new starts", self.texts()[0])
        with mock.patch.object(L, "resume_checks", wraps=L.resume_checks) as checks:
            self.telegram.write("resume")
            self.step()
        checks.assert_called_once()
        self.assertIsNone(self.lm().paused())
        self.assertTrue(self.calls("implementer"))
        self.assertIn("Going on.", self.texts()[1])


class LimitTests(PhoneRunCase):
    def test_off_means_nothing(self):
        self.plan("Login form")
        with contextlib.redirect_stdout(io.StringIO()):
            phone._off()
        self.telegram.requests.clear()
        before, files = self.telegram.connections, sorted((self.home / ".weave" / "phone").iterdir())
        self.start()
        self.ask_nobody()
        with mock.patch.object(phone, "_token", side_effect=AssertionError("it looked for the token")), mock.patch.object(phone, "_call", side_effect=AssertionError("it asked Telegram")):
            out = self.step()
            self.watch()
        self.assertEqual((self.telegram.connections, self.telegram.sent, self.watches), (before, [], []))
        self.assertEqual(sorted((self.home / ".weave" / "phone").iterdir()), files)
        self.assertNotRegex(out, "(?i)phone|telegram")
        # the same where nobody ever set one up, and with a bot that no account is linked to
        for p in files:
            p.unlink()
        self.step()
        self.assertEqual(list((self.home / ".weave" / "phone").iterdir()), [])
        phone._keep(TOKEN, BOT["username"])
        self.step()
        self.assertEqual((self.telegram.connections, self.watches), (before, []))

    def ask_nobody(self):
        lm = self.lm()
        with lm.lock():
            U.park(lm, lm.ticket("auth/01"), "question", "Which one?")

    def test_only_the_main_computer(self):
        self.plan("Login form")
        self.start()
        self.ask()
        self.quiet()
        self.telegram.write("pause")
        before = self.telegram.connections
        copy = self.repo / ".orchestrator" / "copy.json"
        pair, mine = helper.pair_file(), self.home / ".weave" / "copies.json"

        def nothing(name: str, *said):
            with self.subTest(name):
                with contextlib.redirect_stdout(io.StringIO()):
                    Q.step(self.lm(), L)
                self.sessions_over()
                self.watch()
                with contextlib.redirect_stdout(io.StringIO()):
                    Q.take_orders(self.lm(), L)
                for words in (("settings", "phone", "test"), ("settings", "phone", "on")):
                    code, out = self.typed(*words)
                    self.assertEqual(code, 2, out)
                    for x in said:
                        self.assertIn(x, out)
                self.assertEqual((self.telegram.connections, self.watches), (before, []))
                self.assertIsNone(self.lm().paused())
        mine.write_text('{"main": "no"}')
        nothing("not the main computer", "isn't the computer you mainly use", "weave copies main yes")
        mine.unlink()
        pair.parent.mkdir(parents=True, exist_ok=True)
        pair.write_text('{"id": "x", "main": "another"}')
        nothing("it works for another computer", "isn't the computer you mainly use")
        pair.unlink()
        copy.write_text('{"kind": "test", "id": "a", "name": "b"}')
        nothing("a Test copy", "Test copy")
        copy.unlink()
        self.assertTrue(Q.reaches_phone(self.lm()))

    def test_telegram_is_away(self):
        self.plan("Login form", "Session cookie")
        self.quiet()
        self.start()
        self.telegram.trouble = "drop"
        out = "".join(self.step() for _ in range(6))
        self.assertIn("the run is over: every Ticket in the Queue is done", out)
        self.assertEqual(self.watches[-1:], [str(self.repo.resolve())])
        self.assertFalse(self.timer())

        def back():
            self.assertGreater(self.asked("sendMessage"), 2)
            self.telegram.trouble = ""
        clock = self.watch((20 * MINUTE, back))
        self.assertEqual(self.texts(), ["proj: finished"])
        self.assertLess(clock.at - clock.start, 20 * MINUTE + MINUTE)
        self.watch()
        self.assertEqual(len(self.texts()), 1, "told once")

    def test_each_news_arrives_once_when_sending_breaks_off(self):
        self.plan("Login form", "Session cookie")
        self.quiet()
        self.start()
        self.ask("auth/01")
        late = time.time() + 20 * MINUTE
        self.telegram.trouble = "server"
        Q.tell(self.lm(), late)
        self.telegram.trouble = ""
        Q.tell(self.lm(), late)
        Q.tell(self.lm(), late)
        self.assertEqual(len(self.texts()), 1)
        self.assertRegex(self.texts()[0], r"^proj: question #1 — Login form$")
        # a question that is answered before its news is told isn't told at all
        self.ask("auth/02")
        self.telegram.trouble = "server"
        Q.tell(self.lm(), late)
        lm = self.lm()
        with lm.lock():
            U.answer(lm, L, lm.ticket("auth/02"), "Yes")
        self.telegram.trouble = ""
        Q.tell(self.lm(), late + 20 * MINUTE)
        self.assertEqual(len(self.texts()), 1)

    def test_what_only_this_computer_was_told_reaches_the_phone(self):
        self.plan("Login form")
        self.quiet()
        self.start()
        late = time.time()
        for now, claim, said in ((0, {"idle": True, "needs": ["GitHub: no sign-in"]}, "proj: needs you"), (1, {"faults": 3}, "proj: stopped")):
            Q.write_claim({"root": str(self.repo.resolve()), **claim})
            for minutes in (0, 6, 12):
                Q.tell(self.lm(), late + (20 * now + minutes) * MINUTE)
            self.assertEqual(self.texts()[now:], [said])            # never what a reason says


class SetUpTests(PhoneRunCase):
    LINKED = False

    def on(self, *writes, token: str = TOKEN) -> tuple[int, str]:
        """`weave settings phone on` typed by the user, who then does `writes`, one at each look of weave's: each gets the code."""
        todo, out = list(writes), io.StringIO()

        def sleep(_):
            if not todo:
                raise KeyboardInterrupt
            todo.pop(0)(self.code(out.getvalue()))
        link = P.link
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.object(getpass, "getpass", self.token_asked(token)), \
                mock.patch.object(P, "link", lambda address="": link(address, sleep=sleep)):
            code = L.main(["settings", "phone", "on"])
        return code, out.getvalue()

    def token_asked(self, token):
        self.asked_token = 0

        def asked(*_, **__):
            self.asked_token += 1
            return token
        return asked

    def sends(self, user=USER, what=lambda code: code):
        return lambda code: self.telegram.write(what(code), user=user)

    def test_from_token_to_linked(self):
        code, out = self.on()                                       # the user gives up while it waits
        self.assertEqual(code, 2, out)
        self.assertIn("weave settings phone on", out)
        self.assertIn(f"@{BOT['username']} is set up", out)
        state = self.typed("settings", "phone")[1]
        self.assertIn("nothing can be answered from it yet", state)
        self.assertIn("weave settings phone on", state)
        self.assertEqual(self.typed("settings", "phone", "test")[0], 2)
        self.assertEqual(self.telegram.sent, [])

        code, out = self.on(self.sends())                           # the same command goes on from there
        self.assertEqual((code, self.asked_token), (0, 0), out)
        state = self.typed("settings", "phone")[1]
        self.assertNotIn("yet", state)
        self.assertIn("Your account is linked", state)
        self.assertNotIn(str(USER), out + state)

        self.plan("Login form")
        self.start()
        n = self.ask()
        self.telegram.write(f"#{n} Rename it")
        self.step()
        self.assertNotEqual(self.state_of("auth/01"), "BLOCKED")
        self.assertIn(f"Your answer to question #{n} is stored", self.texts()[-1])

        with self.subTest("another account takes its place, with the token typed again"):
            code, out = self.on(self.sends(STRANGER))
            self.assertEqual((code, self.asked_token, P.account()), (0, 1, STRANGER), out)
        with self.subTest("all in one go"):
            self.typed("settings", "phone", "off")
            code, out = self.on(self.sends())
            self.assertEqual((code, self.asked_token, P.account()), (0, 1, USER), out)
        with self.subTest("a token that is no longer valid is asked for again"):
            self.typed("settings", "phone", "off")
            self.on()
            self.telegram.token = TOKEN[:-1] + "R"
            code, out = self.on(self.sends(), token=self.telegram.token)
            self.assertEqual((code, self.asked_token), (0, 1), out)

    def test_connected_message(self):
        self.quiet("00:00-23:59")                                   # it comes at once all the same
        code, out = self.on(self.sends(STRANGER, lambda code: "AAAAAAAA"), lambda code: None)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.telegram.sent, [])
        code, out = self.on(self.sends(STRANGER, lambda code: "AAAAAAAA"), self.sends())
        self.assertEqual(code, 0, out)
        (text,) = self.texts()
        for word in ("connected", "answer", "pause", "resume", "status"):
            self.assertIn(word, text)
        self.assertRegex(out, "message .*arrived")
        self.plan("Login form")
        self.start()
        self.step()
        self.assertEqual(self.texts(), [text])
        with self.subTest("it can't be sent"), mock.patch.object(self.telegram, "sendMessage", lambda args: (403, "Forbidden")):
            self.typed("settings", "phone", "off")
            code, out = self.on(self.sends(STRANGER))
            self.assertEqual(code, 0, out)
            self.assertRegex(out, "didn't arrive: Telegram doesn't let the bot write there")
            self.assertEqual(P.account(), STRANGER)

    def test_test_message(self):
        self.link()
        self.quiet("00:00-23:59")
        code, out = self.typed("settings", "phone", "test")
        self.assertEqual((code, len(self.texts())), (0, 1), out)
        self.assertIn("arrived", out)
        self.telegram.trouble = "drop"
        code, out = self.typed("settings", "phone", "test")
        self.assertEqual(code, 2, out)
        self.assertIn("didn't arrive: Telegram can't be reached", out)
        self.telegram.trouble = ""
        with mock.patch.object(spool, "terminal", lambda: False):
            self.assertEqual(self.typed("settings", "phone", "test")[0], 2)
        self.assertEqual(len(self.texts()), 1)

    def test_choices_are_used(self):
        self.link()
        self.plan("Login form", "Session cookie", "Footer")
        self.start()
        noon = time.mktime((*time.localtime()[:3], 12, 0, 0, 0, 0, -1)) + 24 * 60 * MINUTE
        hour = time.strftime("%H:%M", time.localtime(noon + 60 * MINUTE))
        self.ask("auth/01")
        for key in ("phone.short = off (default)", "phone.quiet = 22:00-07:00 (default)"):
            self.assertIn(key, self.typed("settings")[1])
            self.assertIn(key, self.typed("settings", "phone")[1])
        self.assertEqual(self.typed("settings", "phone.quiet", f"11:00-{hour}")[0], 0)
        Q.tell(self.lm(), noon)
        self.assertEqual(self.texts(), [])
        self.assertEqual(self.typed("settings", "phone.quiet", "off")[0], 0)
        Q.tell(self.lm(), noon)
        self.assertEqual(self.texts(), ["proj: question #1 — Login form"])
        self.assertEqual(self.typed("settings", "phone.short", "on")[0], 0)
        self.ask("auth/02")
        Q.tell(self.lm(), noon)
        self.assertEqual(self.texts()[1:], ["weave: 1 question waits"])


START_WATCH = Q.start_watch if hasattr(Q, "start_watch") else None


if __name__ == "__main__":
    unittest.main()
