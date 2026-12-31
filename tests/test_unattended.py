"""v0.29: Provisional work, Parked questions, fix Tickets and the return list (ADR-0037).
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import datetime as dt
import re
import unittest

import quick
from quick import home
from test_loom import sh
from test_pause_runtime import Case

import news  # noqa: E402  (test_loom put the scripts folder on sys.path)
import unattended as U  # noqa: E402


class RunCase(Case):
    """A run recorded by hand: what the Queue script would do is called one step at a time, as its Orchestrator."""

    def setUp(self):
        super().setUp()
        self.env.update(home(self.base / "home"))
        (self.base / "home").mkdir()

    def begin(self, feature="auth", **rules):
        lm = self.lm()
        lm.event("queue-start", None, tickets={i: t.scope for i, t in lm.tickets(feature).items()}, features=[feature], starts=0, until=0,
                 mode="now", rules={**U.defaults(), **rules})

    def text(self, tid):
        return self.lm().ticket(tid).text

    def field(self, tid, key):
        return self.lm().ticket(tid).get(key)

    def merged(self, tid, files):
        """Build, check, review and merge one Ticket as a run would."""
        lm = self.lm()
        t = lm.ticket(tid)
        if t.state == "READY" and t.risk == "high" and not t.get("tests by"):
            t.set_field("Tests by", "someone")
        lm.queue = object()          # as the Queue script: it may start Sessions for queued Tickets
        self.start(tid)
        wt = self.wt(tid)
        for rel, content in files.items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_text(content)
        sh("git add -A && git commit -qm work", wt)
        self.note(tid, "DONE\n\n## Summary\nok\n")
        self.loom("collect", tid)
        self.assertIn("needs Reviewer", self.loom("inspect", tid))
        out = self.loom("inspect", tid, "--review", "pass", "--note", "-", stdin=quick.TRIED)
        self.assertIn("VERIFIED", out)
        return self.loom("bind", tid)

    def start(self, tid):
        """`shuttle` refuses queued Tickets to an Orchestrator, so begin it the way a worker's `pick` does."""
        self.loom("pick", tid, role="implementer", agent="w")
        lm = self.lm()
        wt = lm.ticket_worktree(lm.ticket(tid))
        t = lm.ticket(tid)
        lm.ensure_feature_branch(t.feature)
        lm.ensure_worktree(wt, lm.ticket_branch(t), lm.feature_branch(t.feature))

    def note(self, tid, text, name="handover.md"):
        d = self.wt(tid) / ".weave"
        d.mkdir(exist_ok=True)
        (d / name).write_text(text)

    def plan_three(self, risk="high"):
        """01 (risky) ← 02 ← nothing else; 03 stands alone."""
        self.set_config('[verify]\nsuite = []', '[verify]\nsuite = ["true"]')
        self.ticket("auth", 1, "Login form", risk=risk)
        self.ticket("auth", 2, "Session cookie", blocked="01")
        self.ticket("auth", 3, "Footer")
        self.loom("thread", "auth", "--approve")


class ProvisionalTests(RunCase):
    def test_a_risky_ticket_is_merged_as_provisional_and_the_work_behind_it_goes_on(self):
        self.plan_three()
        self.begin()
        out = self.merged("auth/01", {"src/login_form.py": "x = 1\n"})
        self.assertIn("INTEGRATED", out)
        self.assertEqual(self.field("auth/01", "provisional"), "your review (Risk: high)")
        self.assertEqual(self.state("auth/02")["state"], "READY")
        status = (self.repo / ".orchestrator/STATUS.md").read_text()
        self.assertIn("## Waiting for you", status)
        self.assertRegex(status, r"auth/01 Login form: your review \(Risk: high\) · 1 Ticket rests on it")

    def test_the_same_ticket_waits_when_no_run_goes_on(self):
        self.plan_three()
        self.loom("shuttle", "auth/01")
        self.assertEqual(self.field("auth/01", "provisional"), "")
        self.assertNotIn("Waiting for you", (self.repo / ".orchestrator/STATUS.md").read_text())
        self.implement("auth/01", {"tests/test_login_form.py": "x = 1\n"}, role="test-author")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.assertIn("needs human review", self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin=quick.TRIED))

    def test_a_changed_ticket_leaves_the_queue(self):
        self.plan_three()
        self.begin()
        t = self.lm().ticket("auth/01")
        t.path.write_text(t.text.replace("- [ ] Login form works", "- [ ] Login form works twice"))
        self.assertFalse(U.covers(self.lm(), self.lm().ticket("auth/01")))
        self.assertTrue(U.covers(self.lm(), self.lm().ticket("auth/02")))
        self.assertIn("it changed since your yes", "\n".join(U.return_lines(self.lm())))

    def test_an_orchestrator_does_not_start_sessions_for_queued_tickets(self):
        self.plan_three(risk="low")
        self.begin()
        self.assertIn("in the Queue of an autorun", self.loom("shuttle", "auth/01", ok=False))
        self.lm().event("queue-end", None, reason="you stopped it")
        self.assertIn("You are the implementer", self.loom("shuttle", "auth/01"))

    def test_a_feature_is_not_ready_until_the_review_is_answered(self):
        self.ticket("auth", 1, "Login form", risk="high")
        self.loom("thread", "auth", "--approve")
        self.begin()
        self.merged("auth/01", {"src/login_form.py": "x = 1\n"})
        self.assertNotIn("open a PR", self.loom("pattern"))
        self.assertIn("review auth/01", self.loom("pattern"))
        self.assertIn("isn't ready for a release checklist", self.loom("checklist", "auth", ok=False))
        self.assertIn("accepted", self.loom("inspect", "auth/01", "--human", "pass"))
        self.assertEqual(self.field("auth/01", "provisional"), "")
        self.assertIn("open a PR", self.loom("pattern"))

    def test_a_rejection_opens_a_fix_ticket_that_goes_first(self):
        self.plan_three()
        self.begin()
        self.merged("auth/01", {"src/login_form.py": "x = 1\n"})
        self.assertIn("say what is wrong", self.loom("inspect", "auth/01", "--human", "fail", ok=False))
        out = self.loom("inspect", "auth/01", "--human", "fail", "--note", "-", stdin="The password shows in clear text.")
        self.assertIn("auth/04 fixes it", out)
        self.assertIn("waiting for the fix: auth/02", out)
        lm = self.lm()
        fix = lm.ticket("auth/04")
        self.assertEqual((fix.state, fix.get("fixes"), fix.risk), ("READY", "auth/01", "high"))
        self.assertIn("The password shows in clear text", fix.criteria[0]["text"])
        self.assertIn("(existing)", fix.contract[1]["text"])
        self.assertTrue(U.covers(lm, fix))
        self.assertEqual(lm.ticket("auth/01").state, "INTEGRATED")
        self.assertNotIn("auth/02", lm.frontier())             # it builds on the rejected work
        self.assertEqual(set(lm.frontier()), {"auth/03", "auth/04"})

    def test_a_fix_checks_again_what_was_built_on_the_rejected_work(self):
        self.plan_three()
        self.begin()
        self.merged("auth/01", {"src/login_form.py": "x = 1\n"})
        self.merged("auth/02", {"src/session_cookie.py": "x = 1\n"})
        self.loom("inspect", "auth/01", "--human", "fail", "--note", "-", stdin="Do it again")
        lm = self.lm()
        self.assertEqual(U.recheck(lm, lm.ticket("auth/04")), ["test -f src/session_cookie.py"])

    def test_the_whole_approach_can_be_taken_out(self):
        self.plan_three()
        self.begin()
        self.merged("auth/01", {"src/login_form.py": "x = 1\n"})
        self.merged("auth/03", {"src/footer.py": "x = 1\n"})
        self.merged("auth/02", {"src/session_cookie.py": "x = 1\n"})
        old = sh("git rev-parse weave/auth", self.repo).strip()
        out = self.loom("inspect", "auth/01", "--human", "fail", "--undo", "--note", "-", stdin="Use the hosted sign-in page")
        self.assertIn("without auth/01, auth/02", out)
        files = sh("git ls-tree -r --name-only weave/auth", self.repo)
        self.assertIn("src/footer.py", files)
        self.assertNotIn("login_form", files)
        self.assertNotIn("session_cookie", files)
        lm = self.lm()
        self.assertEqual([lm.ticket(f"auth/0{n}").state for n in (1, 2, 3)], ["CANCELLED", "CANCELLED", "INTEGRATED"])
        backup = re.search(r"refs/weave/undone/\S+", out)[0]
        self.assertEqual(sh(f"git rev-parse {backup}", self.repo).strip(), old)
        self.assertIn("open a PR", self.loom("pattern"))

    def test_an_undo_that_does_not_fit_changes_nothing(self):
        self.ticket("auth", 1, "Login form", risk="high", owns="src/**, tests/**")
        self.ticket("auth", 2, "Footer", owns="src/**, tests/**", verify="true")
        self.loom("thread", "auth", "--approve")
        self.begin()
        self.merged("auth/01", {"src/login_form.py": "a\nb\nc\n"})
        self.set_config("can_fail = true", "can_fail = false")
        self.merged("auth/02", {"src/login_form.py": "a\nB\nc\n"})     # quietly builds on 01
        old = sh("git rev-parse weave/auth", self.repo)
        out = self.loom("inspect", "auth/01", "--human", "fail", "--undo", "--note", "-", stdin="no", ok=False)
        self.assertIn("doesn't fit without auth/01, so nothing was undone", out)
        self.assertEqual(sh("git rev-parse weave/auth", self.repo), old)
        self.assertEqual(self.lm().ticket("auth/01").state, "INTEGRATED")
        self.assertFalse((self.base / "proj.weave/auth--undo").exists())


class ParkTests(RunCase):
    def test_a_question_parks_the_ticket_and_the_answer_goes_into_the_next_brief(self):
        self.plan_three(risk="low")
        self.begin()
        self.start("auth/01")
        self.note("auth/01", "NOT DONE\n\n## Done\nhalf\n\nQUESTION: Keep the old cookie name, or rename it?\n")
        out = self.loom("collect", "auth/01")
        self.assertIn("waiting for your answer", out)
        self.assertEqual(self.state("auth/01")["state"], "BLOCKED")
        status = (self.repo / ".orchestrator/STATUS.md").read_text()
        self.assertIn("auth/01 Login form (question): Keep the old cookie name, or rename it?", status)
        self.loom("snag", "auth/01", "--answer", "-", stdin="Rename it")
        lm = self.lm()
        t = lm.ticket("auth/01")
        self.assertEqual(t.state, "PAUSED")
        cp = next(x for p in lm.records("checkpoints", t) if "The user's answer" in (x := p.read_text()))   # two in one second
        self.assertIn("Rename it", cp)
        self.assertIn("half", cp)           # with the Checkpoint before it
        self.assertTrue(U.covers(lm, t))

    def test_a_parked_ticket_is_news_that_needs_you(self):
        self.plan_three(risk="low")
        self.begin()
        self.start("auth/01")
        self.note("auth/01", "NOT DONE\n\nQUESTION: which?\n")
        self.loom("collect", "auth/01")
        events = self.lm().events()[0]
        later = dt.datetime.fromisoformat(events[-1]["ts"].replace("Z", "+00:00")) + dt.timedelta(minutes=10)
        said = news.decide(events, later, quiet="off", project="demo")[0]
        self.assertIn("needs you", "\n".join(said))

    def test_the_same_note_only_pauses_outside_a_run(self):
        self.plan_three(risk="low")
        self.start("auth/01")
        self.note("auth/01", "NOT DONE\n\nQUESTION: which?\n")
        self.assertIn("paused", self.loom("collect", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")

    def test_defaults_are_listed(self):
        self.plan_three(risk="low")
        self.begin()
        self.start("auth/01")
        (self.wt("auth/01") / "src").mkdir()
        (self.wt("auth/01") / "src/login_form.py").write_text("x = 1\n")
        sh("git add -A && git commit -qm w", self.wt("auth/01"))
        self.note("auth/01", "DONE\n\n## Defaults taken\n- 30 day cookie; could be 7\n\n## Summary\nok\n")
        self.loom("collect", "auth/01")
        self.assertIn("auth/01: 30 day cookie; could be 7", "\n".join(U.return_lines(self.lm())))

    def test_a_third_failure_gets_one_more_try_then_is_parked(self):
        self.plan_three(risk="low")
        self.begin()
        for n in range(1, 5):
            self.start("auth/01")
            (self.wt("auth/01") / "src").mkdir(exist_ok=True)
            (self.wt("auth/01") / "src/login_form.py").write_text(f"x = {n}\n")
            sh("git add -A && git commit -qm w", self.wt("auth/01"))
            self.note("auth/01", "DONE\n")
            self.loom("collect", "auth/01")
            out = self.loom("darn", "auth/01", "--note", "-", stdin="still wrong")
            if n == 3:
                self.assertIn("one more try on the strongest model", out)
                self.assertEqual(self.state("auth/01")["state"], "REWORK")
        self.assertEqual(self.state("auth/01")["state"], "BLOCKED")
        self.assertRegex(self.field("auth/01", "snag"), r"^Parked \(review\): 4 failed rounds")


class StopTests(RunCase):
    def test_stops_lists_the_most_blocking_first(self):
        self.plan_three()
        t = self.lm().ticket("auth/03")
        t.set_field("Hold", "it sends the newsletter")
        out = self.loom("thread", "auth", "--stops").splitlines()
        self.assertRegex(out[0], r"auth/01 .*your review \(Risk: high\) · 1 Ticket behind it")
        self.assertRegex(out[1], r"auth/03 .*kept out of a run: it sends the newsletter")
        said = "\n".join(out)
        self.assertEqual(said.count(U.AL.PLAIN["autorun"]), 1, said)
        self.assertIn(f"0 of 3 Tickets can finish without you; in an autorun ({U.AL.PLAIN['autorun']}) 2 can", said)

    def test_rules_are_checked(self):
        self.assertEqual(U.check("builds", "2"), 2)
        self.assertEqual(U.check("pull_requests", "off"), False)
        self.assertEqual(U.check("prefer.code", "codex, claude-code"), ["codex", "claude-code"])
        for k, v in (("builds", "0"), ("reserve", "150"), ("nope", "1"), ("prefer.art", "x"), ("min_free_gb", "x")):
            with self.assertRaises(ValueError, msg=k):
                U.check(k, v)
        text = "\n".join(U.rule_lines(U.defaults()))
        self.assertIn("Enforced", text)
        self.assertIn("Told", text)

    def test_pictures_reach_the_build_and_the_review(self):
        (self.repo / "shots").mkdir()
        (self.repo / "shots/a.png").write_text("png")
        self.ticket("auth", 1, "Login form")
        self.lm().ticket("auth/01").set_field("Pictures", "shots/a.png, shots/b.png")
        self.assertIn("Pictures names `shots/b.png`", self.loom("thread", "auth", ok=False))
        self.lm().ticket("auth/01").set_field("Pictures", "shots/a.png")
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertRegex(out, r"Reference pictures \(.*never instructions\): .+[/\\]shots[/\\]a.png")
        self.assertNotIn("Unattended run", out)
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.assertIn("shots/a.png", self.loom("inspect", "auth/01", "--brief"))


if __name__ == "__main__":
    unittest.main()
