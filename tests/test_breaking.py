"""v0.30: reviews that try to break `Risk: high` work, and one Session that attacks a plan before an Unattended run.
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import unittest
from pathlib import Path

from quick import fake_bin, slash
from test_loom import LoomTestCase, sh
from test_treadle import QueueCase
from test_unattended import RunCase

import breaking as B  # noqa: E402  (test_loom put the scripts folder on sys.path)
import loom as L  # noqa: E402

GOOD = "import unittest\nfrom src.login_form import total\nclass T(unittest.TestCase):\n    def test_sum(self):\n        self.assertEqual(total([1, 2]), 3)\n"
BREAKS = "import unittest\nfrom src.login_form import total\n## a comment that looks like a heading\nclass T(unittest.TestCase):\n    def test_twice(self):\n        self.assertEqual(total([]), 0)\n"
PASSES = BREAKS.replace("total([]), 0", "total([5]), 5")
RUN = "python3 -m unittest tests.test_login_form"
OUTSIDE = "## Outside this Ticket\n\n### The logout link is dead\nsrc/nav.py:3 points at /logut\n"


def broken(code=BREAKS, file="tests/test_empty.py", run="python3 -m unittest tests.test_empty", title="An empty order fails"):
    return f"## Broken\n\n### {title}\nCriterion: Login form works\n- **File:** `{file}`\n- **Run:** `{run}`\n\n```python\n{code}```\n\n"


def review(verdict, *parts, findings="none"):
    return f"## Findings\n\n{findings}\n\n## Tried to break it\n\n- an empty order → see below\n\n" + "".join(parts) + f"\nVERDICT: {verdict}\n"


class ReadTests(unittest.TestCase):
    def test_headings_inside_code_are_code(self):
        got = B.read(review("fail", broken(), OUTSIDE))
        self.assertEqual(got["tried"], ["an empty order → see below"])
        self.assertEqual(got["broken"][0]["code"], BREAKS)
        self.assertEqual([got["broken"][0][k] for k in ("file", "run", "criterion")], ["tests/test_empty.py", "python3 -m unittest tests.test_empty", "Login form works"])
        self.assertEqual(got["outside"], [("The logout link is dead", "src/nav.py:3 points at /logut")])
        self.assertEqual(B.read("## Tried to break it\n\n- nothing\n")["tried"], [])
        self.assertEqual(B.read("## Tried to break it\n\nnot much\n")["tried"], [])

    def test_only_an_approved_command_may_run(self):
        """A Reviewer's note never makes loom start something the user didn't approve."""
        globs = ["**/*test*", "tests/**"]
        yes = lambda run, own, *ok: B.may_run(L, run, list(ok), globs, own)      # noqa: E731
        self.assertTrue(yes("python3 -m pytest tests/test_new.py", "tests/test_new.py", "python3 -m pytest tests/test_login.py"))
        self.assertTrue(yes("python3 -m unittest tests.test_new", "tests/test_new.py", RUN))
        self.assertTrue(yes("npm test -- web/new.test.ts", "web/new.test.ts", "npm test"))
        self.assertTrue(yes("cd web && npm test", "web/new.test.ts", "cd web && npm test"))        # word for word
        for run in ("python3 tests/test_new.py", "curl http://x tests/test_new.py", "python3 -m pytest tests/test_new.py; rm -rf x",
                    "python3 -m pytest $(id) tests/test_new.py", "python3 -m pytest tests/test_new.py > x", "python3 -m pytest -p evil tests/test_new.py", "",
                    "/abs/test_evil python3 -m pytest tests/test_new.py", "PYTHONPATH=/tmp/test_x python3 -m pytest tests/test_new.py",
                    "python3 -m pytest --junitxml=/tmp/test_out.xml tests/test_new.py", "python3 -m pytest -c/tmp/test.ini tests/test_new.py",
                    "python3 -m pytest tests/../../../x.py", "python3 -m pytest tests/test_other.py", "tests/test_new.py", "python3 -m pytest"):
            self.assertFalse(yes(run, "tests/test_new.py", "python3 -m pytest tests/test_login.py"), run)


class ReviewTests(LoomTestCase):
    def built(self, risk="high", code="def total(xs):\n    return xs[0] + sum(xs[1:])\n"):
        self.ticket("auth", 1, "Login form", risk=risk, verify=RUN)
        self.lm().ticket("auth/01").set_field("Tests by", "implementer")
        self.loom("thread", "auth", "--approve")
        lm = self.lm()
        lm.ensure_feature_branch("auth")
        lm.ensure_worktree(self.wt("auth/01"), lm.ticket_branch(lm.ticket("auth/01")), lm.feature_branch("auth"))
        self.implement("auth/01", {"src/login_form.py": code, "tests/test_login_form.py": GOOD, "tests/__init__.py": "", "src/__init__.py": ""})
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01"))

    def lm(self):
        return L.Loom(root=self.repo)

    def ticket(self, *a, **kw):
        super().ticket(*a, owns="src/**, tests/__init__.py, tests/test_login_form.py", **kw)       # not the Reviewer's test

    def reviewed(self, note):
        """The Reviewer's note, as loom finds it."""
        d = self.wt("auth/01") / ".weave"
        (d / "try").mkdir(parents=True, exist_ok=True)
        (d / "review.md").write_text(note, encoding="utf-8")
        out = self.loom("collect", "auth/01")
        self.assertFalse((d / "try").exists())
        self.assertFalse(list((self.base / "proj.weave").glob("*--break")))
        self.assertEqual(sh("git status --porcelain", self.wt("auth/01")), "")
        return out

    def test_only_a_high_risk_brief_asks_for_it(self):
        for risk in ("low", "medium", "high"):
            with self.subTest(risk):
                self.setUp() if risk != "low" else None
                self.built(risk)
                out = self.loom("inspect", "auth/01", "--brief")
                self.assertEqual("breaking.md" in out, risk == "high")
                self.assertEqual("Implementer handover" in out, risk != "high")
                if risk == "high":
                    self.assertIn(f"`{RUN}`", out)

    def test_a_shown_problem_fails_the_review_and_its_test_comes_first(self):
        self.built()
        out = self.reviewed(review("pass", broken()))              # what is shown beats what was said
        self.assertIn("verdict is fail", out)
        self.assertIn("An empty order fails: its test fails on this work", out)
        out = self.loom("darn", "auth/01", "--note", "-", stdin="It breaks on an empty order.")
        notes = next((self.repo / ".orchestrator").rglob("round-01-darn.md")).read_text(encoding="utf-8")
        self.assertIn(BREAKS.rstrip(), notes)
        self.assertIn("Add each test first", notes)
        fixed = {"src/login_form.py": "def total(xs):\n    return sum(xs)\n"}
        self.implement("auth/01", fixed)
        self.assertIn("a test by which a review showed a problem isn't in the work as the review gave it: tests/test_empty.py", self.loom("inspect", "auth/01"))
        self.loom("darn", "auth/01", "--note", "-", stdin="add the test")
        self.implement("auth/01", {"tests/test_empty.py": BREAKS.replace("self.assertEqual(total([]), 0)", "pass")})
        self.assertIn("isn't in the work as the review gave it: tests/test_empty.py", self.loom("inspect", "auth/01"))
        self.lm().ticket("auth/01").set_field("Attempts", "1")
        self.loom("darn", "auth/01", "--note", "-", stdin="add the test as it is")
        self.implement("auth/01", {"tests/test_empty.py": BREAKS})
        out = self.loom("inspect", "auth/01")
        self.assertIn("✓ python3 -m unittest tests.test_empty", out)
        self.assertIn("needs Reviewer", out)

    def test_a_problem_nobody_showed_doesnt_fail_it(self):
        self.built()
        for note, why in ((broken(PASSES), "its test passes on this work, so it doesn't count"),
                          ("## Broken\n\n### It feels slow\nIt may be slow under load.\n\n", "neither a failing test nor steps"),
                          (broken(file="../../x_test.py"), "isn't a path of a test"),
                          (broken(file="."), "isn't a path of a test"),
                          (broken(file="tests/test_\0x.py"), "isn't a path of a test"),
                          (broken(file="tests/test_login_form.py", run=RUN), "is in the work already"),
                          (broken(file="tests/test_login_form.py/test_x.py", run="python3 -m unittest tests.test_login_form.py.test_x"), "can't be written"),
                          (broken("def broken(:\n"), "its test doesn't run"),
                          (broken("x = 1\n"), "its test"),
                          (broken(run="python3 -m unittest tests.nope"), "isn't one of the commands loom may run"),
                          (broken(PASSES) + "Steps:\n1. look at it\n", "its test passes on this work"),
                          ("## Broken\n\n### It feels slow\nSteps: none\n\n", "neither a failing test nor steps"),
                          (broken(run="sh -c 'exit 1'"), "isn't one of the commands loom may run")):
            with self.subTest(why):
                out = self.loom("inspect", "auth/01", "--review", "fail", "--note", "-", stdin=review("fail", note))
                self.assertIn(why, out)
                self.assertIn("review: pass", out)
                self.assertIn("needs human review", out)           # the user's own review stays

    def test_steps_and_ordinary_findings_still_count(self):
        self.built()
        steps = "## Broken\n\n### Two at once\nSteps:\n1. send the order twice\n2. both are stored\n\n"
        out = self.loom("inspect", "auth/01", "--review", "fail", "--note", "-", stdin=review("fail", steps))
        self.assertIn("Two at once: steps to reproduce it", out)
        self.assertIn("FAILED review", out)
        out = self.loom("inspect", "auth/01", "--review", "fail", "--note", "-", stdin=review("fail", findings="- high · src/login_form.py:1 · no test for the criterion"))
        self.assertIn("FAILED review", out)
        self.assertIn("FAILED review", self.loom("inspect", "auth/01", "--review", "fail", "--note", "-", stdin="wrong"))

    def test_a_command_that_fails_anyway_shows_nothing(self):
        self.built()
        self.set_config("suite = []", 'suite = ["false"]')
        out = self.loom("inspect", "auth/01", "--review", "fail", "--note", "-", stdin=review("fail", broken(run="false")))
        self.assertIn("`false` fails without the test too", out)

    def test_a_pass_that_tried_nothing_isnt_accepted(self):
        self.built()
        out = self.reviewed("Looks right.\n\nVERDICT: pass\n")
        self.assertIn("its review isn't accepted: it tried nothing", out)
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01"))
        out = self.loom("inspect", "auth/01", "--review", "pass", ok=False)
        self.assertIn("this review isn't accepted", out)
        self.assertIn("needs human review", self.reviewed(review("pass")))

    def test_a_fault_outside_the_ticket_is_the_users_to_decide(self):
        self.built()
        out = self.reviewed(review("pass", OUTSIDE))
        self.assertIn("1 fault outside this Ticket, for the user to decide on: S1", out)
        self.assertIn("needs human review", out)                    # it doesn't block
        self.assertEqual(len(self.lm().tickets()), 1)               # and nothing is built
        self.assertIn("suggested Tickets S1", self.loom("pattern"))
        self.assertIn("S1 The logout link is dead (found while reviewing auth/01)", self.loom("rethread"))
        self.assertIn("/logut", self.loom("thread", "--suggested"))
        self.loom("thread", "--suggested", "S1", "--done", "no")
        self.assertIn("no suggested Ticket is open", self.loom("thread", "--suggested"))
        self.assertNotIn("suggested Tickets", self.loom("pattern"))

    def test_the_setting_switches_it_off(self):
        self.built()
        self.set_config("breaking_review = true", "breaking_review = false")
        out = self.loom("inspect", "auth/01", "--brief")
        self.assertNotIn("breaking.md", out)
        self.assertIn("Implementer handover", out)
        self.assertIn("needs human review", self.loom("inspect", "auth/01", "--review", "pass"))

    def test_one_test_doesnt_touch_the_next(self):
        self.built()
        litter = "import pathlib, unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        pathlib.Path('left.txt').write_text('x')\n"
        looks = "import pathlib, unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertFalse(pathlib.Path('left.txt').exists())\n"
        second = broken(looks, "tests/test_two.py", "python3 -m unittest tests.test_two", "Two").removeprefix("## Broken\n")
        out = self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin=review("pass", broken(litter), second))
        self.assertEqual(out.count("its test passes on this work"), 2, out)

    def test_switching_it_off_later_drops_what_it_asked_for(self):
        self.built()
        self.reviewed(review("fail", broken()))
        self.set_config("breaking_review = true", "breaking_review = false")
        self.loom("darn", "auth/01", "--note", "-", stdin="fix it")
        self.assertNotIn("Shown by the review", next((self.repo / ".orchestrator").rglob("round-01-darn.md")).read_text(encoding="utf-8"))
        self.implement("auth/01", {"src/login_form.py": "def total(xs):\n    return sum(xs)\n"})
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01"))

    def test_a_ticket_from_before_keeps_its_review(self):
        self.built()
        self.lm().ticket("auth/01").set_field("Planned with", "loom 0.29.0")
        self.assertNotIn("breaking.md", self.loom("inspect", "auth/01", "--brief"))
        self.assertIn("needs human review", self.loom("inspect", "auth/01", "--review", "pass"))


class QueueReviewTests(RunCase):
    def test_a_run_parks_what_reviewers_wont_try(self):
        self.ticket("auth", 1, "Login form", risk="high")
        self.lm().ticket("auth/01").set_field("Tests by", "implementer")
        self.loom("thread", "auth", "--approve")
        self.begin()
        self.start("auth/01")
        wt = self.wt("auth/01")
        (wt / "src").mkdir()
        (wt / "src/login_form.py").write_text("x = 1\n")
        sh("git add -A && git commit -qm work", wt)
        self.note("auth/01", "DONE\n\nok\n")
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        for want in ("isn't accepted", "is waiting for your answer: 2 reviews tried nothing"):
            self.note("auth/01", "ok\n\nVERDICT: pass\n", "review.md")
            self.assertIn(want, self.loom("collect", "auth/01"))
        self.assertIn("review it yourself", self.loom("rethread"))


class AttackTests(QueueCase):
    FOUND = "- auth/02: it needs the cookie name that auth/01 chooses → name it in both"

    def setUp(self):
        super().setUp()
        self.set_config("breaking_review = false", "breaking_review = true")

    def answers(self, name, text, code=0):
        old = (self.bin / name).read_text(encoding="utf-8").split("\n", 2)[2]
        (self.ctl / f"{name}.said").write_text(text, encoding="utf-8")
        fake_bin(self.bin, name, f'case " $* " in *" --settings "*|*" read-only "*) cat > "{self.ctl}/asked.{name}"; echo "$@" > "{self.ctl}/argv.{name}"; pwd >> "{self.ctl}/argv.{name}"; '
                 f'cat "{self.ctl}/{name}.said"; exit {code};; esac\n{old}')

    def test_the_user_reads_it_before_saying_yes(self):
        self.answers("codex", self.FOUND)
        self.ticket("auth", 1, "Login form")
        self.ticket("auth", 2, "Session cookie", blocked="01")
        out = self.loom("treadle", "--attack", "auth")               # before the plan is approved
        self.assertIn("it cost one Session, codex · gpt-mid", out)    # not the Harness that planned it
        self.assertIn(self.FOUND, out)
        asked = (self.ctl / "asked.codex").read_text(encoding="utf-8")
        self.assertIn("auth/02 Session cookie", asked)
        argv = (self.ctl / "argv.codex").read_text(encoding="utf-8")
        self.assertIn("--sandbox read-only", argv)
        self.assertNotRegex(argv, "dangerously|bypass|--yolo")
        self.loom("thread", "auth", "--approve")
        out = self.loom("treadle", "--start", "now")
        self.assertIn(self.FOUND, out)
        self.assertIn("Nothing has started. On the user's yes", out)
        self.lm().ticket("auth/02").set_field("Owns", "src/other.py")
        self.loom("thread", "auth", "--approve")
        self.assertIn("changed since: auth/02", self.start())

    def test_it_leaves_no_folder_or_record(self):
        """v0.34, section 6: neither app keeps the Session, and the folder made for it is listed while it is there and gone after."""
        listed = self.home / ".weave" / "leftovers" / "list.jsonl"
        self.answers("codex", "", code=1)
        self.answers("claude", self.FOUND)
        old = (self.bin / "claude").read_text(encoding="utf-8").split("\n", 2)[2]
        fake_bin(self.bin, "claude", f'case " $* " in *" --settings "*) cp "{slash(listed)}" "{slash(self.ctl)}/listed";; esac\n{old}')
        self.plan("Login form")
        self.assertIn(self.FOUND, self.loom("treadle", "--attack", "auth"))
        self.assertIn("--ephemeral", (self.ctl / "argv.codex").read_text(encoding="utf-8"))
        argv = (self.ctl / "argv.claude").read_text(encoding="utf-8").split()
        self.assertIn("--no-session-persistence", argv)
        scratch = Path(argv[argv.index("--settings") + 1]).parent
        self.assertIn(scratch.name, (self.ctl / "listed").read_text(encoding="utf-8"))
        self.assertFalse(scratch.exists())
        self.assertEqual(listed.read_text(encoding="utf-8").strip(), "")

    def test_a_run_without_one_doesnt_start(self):
        self.plan("Login form")
        out = self.loom("treadle", "--start", "now")
        self.assertIn("No plan attack yet", out)
        self.assertIn("Next: weave autorun challenge", out)
        self.assertIn("nothing has started: run `weave autorun challenge` first", self.loom("treadle", "--start", "now", "--yes", ok=False))
        self.assertFalse(self.timer())
        self.answers("codex", "Nothing found. I read both files.")
        self.loom("treadle", "--attack")
        self.start()
        self.loom("treadle", "--stop")
        self.assertIn("No plan attack yet", self.loom("treadle", "--start", "now"))      # once before each run

    def test_the_planner_takes_it_when_nobody_else_can(self):
        self.plan("Login form")
        self.answers("codex", "You've hit your usage limit.", 1)
        self.answers("claude", self.FOUND)
        self.assertIn("one Session, claude-code · mid", self.loom("treadle", "--attack"))
        argv = (self.ctl / "argv.claude").read_text(encoding="utf-8")
        self.assertIn("--tools Read,Grep,Glob", argv)                 # it can change nothing

    def test_when_none_can_the_user_still_decides(self):
        self.plan("Login form")
        for n in ("codex", "claude"):
            self.answers(n, "no", 1)
        self.assertIn("The plan attack couldn't run", self.loom("treadle", "--attack"))
        self.assertIn("The run has begun", self.start())

    def test_a_pause_holds_it_too(self):
        self.plan("Login form")
        self.answers("codex", self.FOUND)
        self.loom("tie")
        self.assertIn("aused", self.loom("treadle", "--attack", ok=False))
        self.assertFalse((self.ctl / "asked.codex").exists())

    def test_off_means_as_before(self):
        self.set_config("breaking_review = true", "breaking_review = false")
        self.plan("Login form")
        self.assertNotIn("plan attack", self.loom("treadle", "--start", "now"))
        self.assertIn("switched off", self.loom("treadle", "--attack", ok=False))


if __name__ == "__main__":
    unittest.main()
