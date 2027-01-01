"""A way in for what had none (v0.34, section 5). Run: python3 -m unittest discover -s tests -p "test_ways_in.py" """
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from quick import RUN_LOOM, fake_bin
from test_loom import sh
from test_treadle import QueueCase
from test_unattended import RunCase

import loom as L  # noqa: E402  (test_loom put the scripts folder on sys.path)
import names as N  # noqa: E402
import settings as S  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
V033 = json.loads((REPO / "tests" / "v033-commands.json").read_text(encoding="utf-8"))["commands"]

# The table "What had no simple way in": the new words in the chat, and the command behind them
ROWS = [("/weave-settings", "settings"), ("/unravel impact", "unravel impact"), ("/weave-run challenge", "challenge"),
        ("/weave-run prove", "prove"), ("/weave-run release", "review release"), ("/weave pipeline", "pipeline"), ("/weave", "review found"),
        ("/weave", "review reject --undo"), ("/weave decisions", "migrate"), ("/weave remember", "share-fact"), ("/weave", "copies undo"),
        ("/weave-settings", "settings offline")]

FOUND = "## Tried to break it\n\n- an empty order → it crashes\n\n"
SEES = "## Broken\n\n### An empty order fails\nCriterion: Login form works\nSteps:\n1. send an empty order\n2. it crashes\n"


class ChallengeCase(QueueCase):
    def setUp(self):
        super().setUp()
        self.says(FOUND)

    def says(self, text):
        """Both agents answer a read-only Session with `text`, and each one started is written down."""
        (self.ctl / "said").write_text(text, encoding="utf-8")
        for name in ("claude", "codex"):
            fake_bin(self.bin, name, f'case " $* " in *" --settings "*|*" read-only "*) cat > "{self.ctl}/asked"; echo {name} >> "{self.ctl}/started"; cat "{self.ctl}/said"; exit 0;; esac\nexit 1')

    def started(self):
        p = self.ctl / "started"
        return p.read_text().split() if p.exists() else []

    def lm(self):
        return L.Loom(root=self.repo)

    def built(self, finished=False, risk="low"):
        self.plan("Login form", risk=risk)
        lm = self.lm()
        lm.ensure_feature_branch("auth")
        lm.ensure_worktree(self.wt("auth/01"), lm.ticket_branch(lm.ticket("auth/01")), lm.feature_branch("auth"))
        self.implement("auth/01", {"src/login_form.py": "x = 1\n", "tests/test_login_form.py": "assert True\n"})
        self.loom("inspect", "auth/01")
        if finished:
            self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin="Fine.")
            self.loom("bind", "auth/01")

    def as_it_is(self):
        t = self.lm().ticket("auth/01")
        return (t.state, t.path.read_text(), sh("git for-each-ref refs/heads", self.repo))


class ChallengeTests(ChallengeCase):
    def test_challenge(self):
        """A plan and a low-risk Ticket each start one stand-in Session."""
        with self.subTest("plan"):
            self.says("- auth/01: nothing says what an empty order does → say it")
            self.plan("Login form", "Session cookie")
            out = self.loom("challenge", "auth")
            self.assertEqual(len(self.started()), 1)
            self.assertIn("nothing says what an empty order does", out)
        with self.subTest("ticket"):
            self.tearDown()
            self.setUp()
            self.built()
            before = len(self.started())
            out = self.loom("challenge", "auth/01")
            self.assertEqual(len(self.started()) - before, 1)
            self.assertIn("1 way", out)

    def test_a_finished_ticket_stays(self):
        """Its state and branch are the same, and the finding is on the list of suggested Tickets."""
        self.built(finished=True)
        before = self.as_it_is()
        self.assertEqual(before[0], "INTEGRATED")
        self.says(FOUND + SEES)
        out = self.loom("challenge", "auth/01")
        self.assertEqual(self.as_it_is(), before)
        self.assertIn("S1", out)
        self.assertIn("S1 An empty order fails (found while reviewing auth/01)", self.loom("thread", "--suggested"))

    def test_a_failing_test_is_run_on_a_copy(self):
        self.built(finished=True)
        before = self.as_it_is()
        test = "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.fail('broken')\n"
        self.says(FOUND + "## Broken\n\n### It breaks\nFile: `tests/test_more.py`\nRun: `python3 -m unittest tests.test_more`\n\n```python\n" + test + "```\n")
        self.set_config('suite = ["true"]', 'suite = ["python3 -m unittest tests.test_login_form"]')
        self.assertIn("its test fails on this work", self.loom("challenge", "auth/01"))
        self.assertEqual(self.as_it_is(), before)
        self.assertFalse([p.name for p in (self.base / "proj.weave").iterdir() if p.name.endswith(("--break", "--challenge"))])

    def test_what_isnt_built_cant_be_challenged_or_proved(self):
        self.plan("Login form")
        for word in ("challenge", "prove"):
            self.assertIn("isn't built yet", self.loom(word, "auth/01", ok=False))
        self.assertEqual(self.started(), [])

    def test_a_session_that_tried_nothing_records_nothing(self):
        self.built()
        self.says("Looks right.")
        self.assertIn("nothing was recorded", self.loom("challenge", "auth/01", ok=False))

    def test_a_pause_holds_it(self):
        self.built()
        self.loom("tie")
        for word in ("challenge", "prove"):
            self.assertIn("aused", self.loom(word, "auth/01", ok=False))
        self.assertEqual(self.started(), [])

    def test_prove_runs_the_proof_of_a_finished_ticket(self):
        self.built(finished=True)
        before = self.as_it_is()
        self.lm().ticket("auth/01").set_field("Proof", "`test -f src/login_form.py`")
        t = self.lm().ticket("auth/01")
        lm = self.lm()
        rnd = lm.round(t)
        rnd["proof"] = {"pass": True, "files": ["tests/test_login_form.py"]}
        lm.save_round(t, rnd)
        out = self.loom("prove", "auth/01")
        self.assertIn("✓ auth/01: test -f src/login_form.py", out)
        self.assertEqual(self.started(), [])
        self.assertEqual(self.as_it_is()[0], before[0])

    def test_prove_without_a_proof_starts_one_session(self):
        self.built(finished=True)
        for target in ("auth/01", "auth"):
            before = len(self.started())
            self.assertIn("nothing failed", self.loom("prove", target))
            self.assertEqual(len(self.started()) - before, 1, target)


class RejectTests(RunCase):
    """Work merged for review, which the user then rejects."""

    def setUp(self):
        super().setUp()
        self.plan_three(risk="low")
        self.begin()
        self.merged("auth/01", {"src/login_form.py": "a = 1\n"})
        self.lm().ticket("auth/01").set_field("Provisional", "your review")
        self.merged("auth/02", {"src/session_cookie.py": "b = 1\n"})
        self.loom("treadle", "--stop")

    def files(self):
        return sh("git ls-tree -r --name-only weave/auth -- src", self.repo).split()

    def reject(self, answer, *more):
        env = {k: v for k, v in self.env.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "WEAVE_SESSION")}
        r = subprocess.run([sys.executable, str(RUN_LOOM), "review", "reject", "auth/01", "--note", "-", *more], cwd=self.repo,
                           env={**env, "TEST_TERMINAL": "1", "TEST_PERSON": "1"}, input="It is wrong.\n" if answer is None else answer,
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_reject_offers_the_undo(self):
        """No takes nothing out; yes takes out the named ones."""
        note = self.base / "note"
        note.write_text("It is wrong.\n")
        for answer, left in (("n\n", ["src/login_form.py", "src/session_cookie.py"]), ("y\n", [])):
            with self.subTest(answer):
                if answer == "y\n":
                    self.tearDown()
                    self.setUp()
                    note = self.base / "note"
                    note.write_text("It is wrong.\n")
                out = self.reject(answer, "--note", str(note))
                self.assertIn("auth/02", out.split("[y/N]")[0])
                self.assertEqual(self.files(), left)
        self.assertEqual(self.state("auth/02")["state"], "CANCELLED")

    def test_without_a_person_it_is_offered_and_can_be_taken_later(self):
        out = self.loom("review", "reject", "auth/01", "--note", "-", stdin="It is wrong.")
        self.assertIn("weave review reject auth/01 --note F --undo", out)
        self.assertIn("auth/02", out)
        self.assertEqual(self.files(), ["src/login_form.py", "src/session_cookie.py"])
        self.loom("review", "reject", "auth/01", "--note", "-", "--undo", stdin="It is wrong.")
        self.assertEqual(self.files(), [])


class FindingsTests(ChallengeCase):
    def test_weave_alone_shows_findings(self):
        """An open suggested Ticket is among what waits."""
        self.built(finished=True)
        self.says(FOUND + "## Outside this Ticket\n\n### The logout link is dead\nsrc/nav.py:3\n")
        self.loom("challenge", "auth/01")
        self.assertIn("Decide on a suggested Ticket: The logout link is dead", self.loom("review"))
        first = (REPO / "skills/weave/SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(first, r"No objective given.*`loom review`")


class WaysInTests(unittest.TestCase):
    def listed(self):
        return N.whole([r for r in N.rows() if r.words and r.layer != N.CHAT])

    def test_each_row_has_a_command(self):
        help_ = self.listed()
        words = {r.words for r in N.rows()}
        for chat, command in ROWS:
            with self.subTest(chat=chat, command=command):
                self.assertIn(chat, words)
                self.assertIn(command, words)
                if command.endswith("--undo"):
                    self.assertIn("--undo", help_)
                else:
                    self.assertIn(f"weave {command}", help_)
                self.assertIn(f"  {chat} ", help_)

    def test_each_skill_names_its_words_in_one_line(self):
        for skill, words in (("weave", ("`/weave`", "pipeline", "decisions", "remember")), ("weave-run", ("challenge", "prove", "release"))):
            lines = (REPO / "skills" / skill / "SKILL.md").read_text(encoding="utf-8").splitlines()
            with self.subTest(skill):
                self.assertTrue([x for x in lines if all(w in x for w in words) and "plain request" in x])

    def test_nothing_of_v033_is_lost(self):
        """Each entry of tests/v033-commands.json, and each setting, has a way in."""
        help_ = self.listed()
        lost = []
        for c in V033:
            mine = [r for r in N.TABLE if r.old.split()[:1] == [c["command"]]]
            lost += [c["command"]] if not mine else []
            lost += [f"{c['command']} {o['name']}" for o in c["options"] if not any(o["name"] in r.old.split() for r in mine)]
        for r in N.TABLE:
            if r.old and r.layer != N.SCRIPTS and r.words.split()[-1] not in help_:
                lost.append(r.words)
        lost += [s.key for s in S.every() if not re.search(r"weave[ -]settings|config\.toml|weave ", s.how)]
        self.assertEqual(lost, [])
        self.assertGreater(len(S.every()), 70)


if __name__ == "__main__":
    unittest.main()
