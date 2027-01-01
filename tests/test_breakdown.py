"""The breakdown before an autorun (v0.34, docs/proposals/v0-34.md, section 4): what runs where, about how long, and why.
The computers are made up (test_fastest.Case); the run that the user changes is a real one (test_treadle.QueueCase)."""
from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import test_loom  # noqa: F401  (puts the scripts folder on sys.path)
from test_fastest import Case
from test_treadle import QueueCase

import far_tests
import loom as L
import machines as MA
import outpost
import share_out


def ticket(num, change="auth", needs=(), pin=""):
    return SimpleNamespace(id=f"{change}/{num:02}", change=change, needs=list(needs), verify=["test -f x"], get=lambda k: pin if k == "machine" else "")


class Made(Case):
    def work(self, *tickets, suite=("make test",), place=None):
        """(record, Ticket) pairs, as `autorun now` collects them."""
        self.loom.mark = lambda x: x
        self.loom.repo_of = lambda t: None
        self.loom.suite_of = lambda repo: list(suite)
        self.loom.machines = MA.load(self.loom.cfg)
        self.loom.place = lambda t, role, planning=False, autorun=False: SimpleNamespace(
            machine=self.loom.machines.get(place or "main"), why="headless, default", skipped=[])
        return [(self.loom, t) for t in tickets]

    def told(self, work, on=None):
        return share_out.breakdown(self.loom, work, on or {})


def line(lines, start):
    got = [x.strip() for x in lines if x.strip().startswith(start)]
    assert len(got) == 1, f"{start!r} in {lines}"
    return got[0]


class Breakdown(Made):
    def test_one_line_each(self):
        self.paired("alpha")
        self.paired("beta")
        self.rank("alpha", "beta", "here")
        self.ran("alpha", 180, kind="full")
        self.ran("main", 40, kind="check")
        self.ran("beta", 720, kind="build")
        lines = self.told(self.work(ticket(1), ticket(2), ticket(1, change="shop"), place="beta"))
        full = line(lines, "full tests:")
        for x in ("alpha", "about 3 min", "the first in your ranking"):
            self.assertIn(x, full)
        check = line(lines, "a Ticket's checks:")
        for x in ("this computer", "about 40 s"):
            self.assertIn(x, check)
        auth = line(lines, "auth (2 Tickets):")
        for x in ("beta", "about 12 min a Ticket", "default placement"):
            self.assertIn(x, auth)
        self.assertIn("beta", line(lines, "shop (1 Ticket):"))

    def test_the_order(self):
        self.paired("alpha")
        self.copy("pc", system_="Windows")
        self.copy("box", system_="Linux")
        self.copy("box2", system_="Linux")
        self.rank("alpha", "box2", "box")
        order = line(self.told(self.work(ticket(1))), "Order:")
        first, then = order.index("only each Ticket's own tests"), order.index("full tests on alpha")
        self.assertLess(first, then)
        self.assertLess(then, order.index("each other system once near the end"))
        self.assertIn("Linux (box2)", order)          # one computer of a system, the first in the ranking
        self.assertIn("Windows (pc)", order)
        self.assertNotIn("Linux (box)", order)

    def test_unknown_time(self):
        self.paired("alpha")
        lines = self.told(self.work(ticket(1)))
        for start in ("full tests:", "a Ticket's checks:", "auth (1 Ticket):"):
            self.assertIn("time unknown", line(lines, start))
        self.assertNotRegex("\n".join(lines), r"about \d")

    def test_one_computer(self):
        lines = self.told(self.work(ticket(1), ticket(1, change="shop")))
        self.assertLessEqual(len(lines), 2, lines)
        self.assertIn("unknown", lines[0])
        self.ran("main", 200, kind="full")
        self.ran("main", 20, kind="check")
        self.ran("main", 600, kind="build")
        lines = self.told(self.work(ticket(1)))
        self.assertLessEqual(len(lines), 2, lines)
        for x in ("about 3 min", "about 20 s", "about 10 min"):
            self.assertIn(x, lines[0])

    def test_a_machine_without_a_helper_takes_nothing_in_an_autorun(self):
        """An autorun reaches other computers only through a Helper (ADR-0043)."""
        self.paired("alpha")
        self.loom.cfg["machine"]["box"] = {"os": "windows"}
        work = self.work(ticket(1, needs=["windows"]))
        self.assertNotIn("box", "\n".join(self.told(work)))
        for what in ("build", "check"):
            with self.assertRaisesRegex(share_out.SpoolError, "Helper"):
                share_out.choices(self.loom, [f"{what}=box"], work)

    def test_the_footer_names_the_start_asked_for(self):
        self.paired("alpha")
        lines = share_out.breakdown(self.loom, self.work(ticket(1)), {}, "week")
        self.assertIn("weave autorun week --on", line(lines, "To change one:"))


class Changed(QueueCase):
    def pair(self, name):
        """A paired computer that says nothing yet."""
        with mock.patch.dict(os.environ, self.env, clear=True):
            mailbox = self.base / f"mail-{name}"
            mailbox.mkdir()
            outpost.mail.save(outpost.paired_file(), {name: {"code": outpost.mail.new_code(), "way": "folder", "place": str(mailbox), "at": 0}})
        self.set_config("\n[queue]\nmin_free_gb", f"\n[machine.{name}]\nhelper = true\n\n[queue]\nmin_free_gb")

    def run_event(self):
        events = [json.loads(x) for x in (self.repo / ".orchestrator/events.jsonl").read_text(encoding="utf-8").splitlines()]
        return [e["data"] for e in events if e["ev"] == "queue-start"]

    def test_the_user_changes_it(self):
        self.plan("Login page")
        self.pair("alpha")
        shown = self.loom("treadle", "--start", "now", "--on", "check=alpha", "--on", "auth=here")
        self.assertIn("your choice", line(shown.splitlines(), "a Ticket's checks:"))
        self.assertIn("alpha", line(shown.splitlines(), "a Ticket's checks:"))
        self.assertRegex(shown, r"weave autorun now .*--on check=alpha .*--on auth=here .*--yes|--on check=alpha.*--on auth=here.*--yes")
        self.assertEqual([], self.run_event())                          # nothing changes without a yes
        self.assertIn("kept with the run", self.loom("treadle", "--start", "now", "--on", "check=alpha", "--on", "auth=here", "--yes"))
        self.assertEqual({"check": "alpha", "auth": "main"}, self.run_event()[0]["on"])
        self.assertIn("check on alpha", self.loom("treadle"))

    def test_an_unknown_name_is_refused(self):
        self.plan("Login page")
        self.pair("alpha")
        for word, says in (("check=nobody", ("nobody", "here", "alpha")), ("paint=alpha", ("paint", "full", "check", "build", "auth")),
                           ("setup=alpha", ("setup", "build")), ("check", ("=",))):
            out = self.loom("treadle", "--start", "now", "--on", word, "--yes", ok=False)
            for x in says:
                self.assertIn(x, out, word)
        self.assertEqual([], self.run_event())
        self.assertIn("go with", self.loom("treadle", "--on", "check=alpha", ok=False))

    def test_the_run_follows_it(self):
        self.plan("Login page")
        self.pair("alpha")
        self.set_config("helper = true\n", 'helper = true\nharnesses = ["claude-code"]\n')
        self.loom("treadle", "--start", "now", "--on", "auth=alpha", "--on", "check=alpha", "--on", "full=here", "--yes")
        with mock.patch.dict(os.environ, self.env, clear=True):
            loom = L.Loom(self.repo)
            t = loom.tickets()["auth/01"]
            self.assertEqual("alpha", loom.place(t, "implementer", planning=True).machine.name)
            self.assertEqual("main", loom.place(t, "prover", planning=True).machine.name)      # only builds were chosen
            with self.assertRaisesRegex(L.LoomError, "you chose alpha"):                          # it hasn't been heard from
                L.checker(loom, t)
            ran = object()
            with mock.patch.object(far_tests, "here", return_value=(ran, None)) as here, mock.patch.object(far_tests, "suite") as usual:
                self.assertEqual((ran, None), share_out.full_suite(loom, loom.repo_of(t), self.repo, ["true"], t))
            self.assertTrue(here.called)
            self.assertFalse(usual.called)
        self.loom("treadle", "--stop")
        with mock.patch.dict(os.environ, self.env, clear=True):
            loom = L.Loom(self.repo)
            t = loom.tickets()["auth/01"]
            self.assertIsNone(L.checker(loom, t))                   # a choice is for its run alone
            self.assertEqual("", share_out.pinned(loom, t, "implementer"))

    def test_the_plan_leaves_out_a_machine_without_a_helper(self):
        self.plan("Login page")
        self.set_config("\n[queue]\nmin_free_gb", "\n[machine.box]\n\n[queue]\nmin_free_gb")   # first, so the default would take it
        self.pair("alpha")
        self.set_config("helper = true\n", 'helper = true\nharnesses = ["claude-code"]\n')
        shown = self.loom("treadle", "--start", "now")
        self.assertNotIn("box", line(shown.splitlines(), "auth (1 Ticket):"))
        self.assertIn("Helper", self.loom("treadle", "--start", "now", "--on", "auth=box", "--yes", ok=False))
        self.assertEqual([], self.run_event())

    def test_without_a_word_nothing_is_changed(self):
        self.plan("Login page")
        self.pair("alpha")
        self.start()
        self.assertNotIn("on", self.run_event()[0])


if __name__ == "__main__":
    unittest.main()
