"""The Task list (v0.32): one list with an owner for each task, read from where things are."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

import quick
from test_hubs import HubCase
from test_loom import LoomTestCase, sh
from test_pause_runtime import Case as PauseCase
from test_rejoin import RejoinCase
from test_spool import SECRET, SpoolCase
from test_treadle import QueueCase

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/weave/scripts"))
import creel  # noqa: E402
import loom as L  # noqa: E402
import hubs  # noqa: E402

RUN = Path(__file__).resolve().parent / "run_loom.py"


class Lists:
    """What these tests ask of a list, whichever project they are in."""

    @property
    def place(self) -> Path:
        return getattr(self, "hub", None) or self.repo

    def as_user(self, *args, cwd=None, ok=True, **env):
        """The user, in a terminal of their own."""
        e = {k: v for k, v in self.env.items() if k not in hubs.SESSION_VARS and k != "CLAUDE_PID"}
        r = subprocess.run([sys.executable, str(RUN), *args], cwd=cwd or self.place, env={**e, "TEST_TERMINAL": "1", "TEST_PERSON": "1", **env},
                           capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def rows(self, cwd=None, **want) -> list[dict]:
        got = json.loads(self.loom("creel", "--json", cwd=cwd))["tasks"]
        return [r for r in got if all(r[k] == v for k, v in want.items())]

    def todo(self, repo=None) -> list[Path]:
        return sorted((repo or self.place).glob(".orchestrator/todo/T*.md"))


class ListCase(Lists, LoomTestCase):
    def build(self, tid, files):
        self.loom("shuttle", tid)
        self.implement(tid, files)
        self.loom("inspect", tid)
        return self.loom("inspect", tid, "--review", "pass", "--note", "-", stdin=quick.TRIED)


class OneListTests(ListCase):
    def test_a_ticket_a_waiting_review_and_a_task_of_the_users_own_each_with_the_right_owner(self):
        self.ticket("auth", 1, "Login form")
        self.ticket("auth", 2, "Session cookie", risk="high")
        t = next((self.repo / ".orchestrator/features/auth/issues").glob("02-*"))
        t.write_text(t.read_text().replace("**Risk:** high", "**Risk:** high\n\n**Tests by:** someone"))
        self.loom("thread", "auth", "--approve")
        out = self.build("auth/02", {"src/session_cookie.py": "x = 1\n"})
        self.assertIn("needs human review", out)
        self.as_user("creel", "--add", "Renew the domain")
        got = {(r["kind"], r["id"]): r["owner"] for r in self.rows()}
        self.assertEqual(got[("ticket", "auth/01")], "agent")
        self.assertEqual(got[("review", "auth/02")], "you")
        self.assertEqual(got[("task", "T1")], "you")
        said = self.loom("creel")
        self.assertLess(said.index("You:"), said.index("Agents:"))
        # the same list everywhere
        self.assertIn("for you", self.loom("pattern"))
        status = (self.repo / ".orchestrator/STATUS.md").read_text()
        self.assertIn("T1: Renew the domain", status)
        self.assertEqual({r["id"] for r in json.loads((self.repo / ".orchestrator/STATE.json").read_text())["tasks"]}, {r["id"] for r in self.rows()})
        self.assertIn("Renew the domain", (self.repo / ".orchestrator/state.js").read_text())
        self.assertIn("tasks()", (self.repo / ".orchestrator/dashboard.html").read_text())

    def test_plans_and_finished_features_are_on_it_and_nothing_is_copied(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth")
        self.assertEqual([r["owner"] for r in self.rows(kind="plan")], ["you"])
        self.loom("thread", "auth", "--approve")
        self.assertEqual(self.rows(kind="plan"), [])
        self.build("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("bind", "auth/01")
        self.assertEqual([(r["id"], r["owner"]) for r in self.rows()], [("auth", "you")])
        self.assertIn("Merge 'auth' into main", self.loom("creel"))
        sh("git merge -q --no-ff weave/auth", self.repo)
        self.assertEqual(self.rows(), [])
        self.assertIn("nothing to do", self.loom("creel"))
        self.assertEqual(self.todo(), [])

    def test_only_the_user_says_that_a_feature_is_merged(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.build("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("bind", "auth/01")
        self.assertIn("only the user", self.loom("creel", "--merged", "auth", ok=False))
        self.assertIn("isn't waiting", self.as_user("creel", "--merged", "mail", ok=False))
        self.as_user("creel", "--merged", "auth")
        self.assertEqual(self.rows(), [])

    def test_a_parked_question_is_the_users(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("snag", "auth/01", "--reason", "which colour?")
        self.assertEqual([(r["owner"], r["kind"]) for r in self.rows()], [("you", "question"), ("agent", "ticket")])
        self.assertIn("which colour?", self.loom("creel"))

    def test_status_md_sets_a_tasks_command_in_backticks(self):
        self.ticket("auth", 1, "Login form")
        self.loom("tapestry")
        self.assertIn("`weave review plan auth --approve`", (self.repo / ".orchestrator/STATUS.md").read_text())

    def test_a_ticket_the_user_looks_at_too_is_shared(self):
        self.ticket("auth", 1, "Login form")
        t = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*"))
        t.write_text(t.read_text().replace("**Risk:** low", "**Risk:** low\n\n**Needs:** you-look"))
        self.loom("thread", "auth", "--approve")
        self.assertEqual([r["owner"] for r in self.rows(kind="ticket")], ["both"])


class ClosingTests(ListCase):
    def test_an_agent_cant_close_drop_or_start_what_is_the_users(self):
        self.as_user("creel", "--add", "Renew the domain")
        before = self.todo()[0].read_text()
        for flag in ("--done", "--drop"):
            out = self.loom("creel", "T1", flag, ok=False)
            self.assertIn("only the user", out)
            self.assertIn(f"tasks {flag[2:]} T1", out)
        self.assertIn("only the user", self.as_user("creel", "T1", "--done", ok=False, CLAUDE_CODE_SESSION_ID="s1"))    # a terminal inside an agent's Session
        self.assertIn("orchestrator", self.loom("creel", "T1", "--done", role="implementer", ok=False))
        self.assertEqual(self.todo()[0].read_text(), before)
        self.assertIn("work starts only on an approved Ticket", self.loom("shuttle", "T1", ok=False))
        self.assertIn("closed", self.as_user("creel", "T1", "--done"))
        self.assertEqual(self.rows(), [])
        self.assertIn("is closed", self.as_user("creel", "T1", "--done", ok=False))

    def test_an_agents_own_idea_is_marked(self):
        self.loom("creel", "--add", "Tidy the tests", "--for", "agent")
        self.loom("creel", "--add", "Buy a certificate", "--asked")
        mine, idea = self.rows(id="T2")[0], self.rows(id="T1")[0]
        self.assertEqual((mine["owner"], mine["by"]), ("you", "you"))
        self.assertEqual((idea["owner"], idea["by"]), ("agent", "agent"))
        self.assertIn("added by an agent", self.loom("creel", "T1"))
        self.assertIn("nothing in T1 is left for you", self.as_user("creel", "T1", "--done", ok=False))
        self.as_user("creel", "T1", "--drop")
        self.assertEqual(self.rows(id="T1"), [])

    def test_an_agents_task_closes_when_its_ticket_is_merged(self):
        self.loom("creel", "--add", "Add a login form", "--for", "agent")
        self.ticket("auth", 1, "Login form")
        self.loom("creel", "T1", "--tickets", "auth/01")
        self.assertEqual(self.rows(kind="task"), [])            # its Ticket stands for it
        self.loom("thread", "auth", "--approve")
        self.build("auth/01", {"src/login_form.py": "x = 1\n"})
        self.assertNotIn("**Closed:**", self.todo()[0].read_text())
        self.loom("bind", "auth/01")
        self.assertIn("its Tickets are merged", self.todo()[0].read_text())

    def test_a_shared_task_needs_both(self):
        self.as_user("creel", "--add", "Take payments", "--for", "both")
        self.ticket("pay", 1, "Pay button")
        self.ticket("pay", 2, "Live key")
        self.loom("creel", "T1", "--tickets", "pay/01", "pay/02", "--yours", "Open the account with the payment service", "--behind", "pay/02")
        self.loom("thread", "pay", "--approve")
        self.build("pay/01", {"src/pay_button.py": "x = 1\n"})
        self.loom("bind", "pay/01")
        row = self.rows(kind="task")[0]
        self.assertEqual((row["owner"], row["text"]), ("you", "Open the account with the payment service"))
        self.assertIn("pay/02 waits for it", row["now"])
        # only what is behind the user's part waits, and --force doesn't get past it
        for more in ((), ("--force",)):
            self.assertIn("only the user can do", self.loom("shuttle", "pay/02", *more, ok=False))
        self.assertIn("only the user can do", self.loom("pick", "pay/02", role="implementer", ok=False))
        self.assertNotIn("pay/02\t", self.loom("shuttle", "--frontier"))
        self.assertIn("pay/02 waits", self.loom("thread", "pay", "--stops"))
        self.assertIn("your part is done", self.as_user("creel", "T1", "--done"))
        self.assertNotIn("**Closed:**", self.todo()[0].read_text())
        self.build("pay/02", {"src/live_key.py": "x = 1\n"})
        self.loom("bind", "pay/02")
        self.assertIn("**Closed:**", self.todo()[0].read_text())

    def test_the_users_part_is_still_open_after_the_tickets_are_merged(self):
        self.as_user("creel", "--add", "Take payments", "--for", "both")
        self.ticket("pay", 1, "Pay button")
        self.loom("creel", "T1", "--tickets", "pay/01", "--yours", "Tell the bank", "--behind")
        self.loom("thread", "pay", "--approve")
        self.build("pay/01", {"src/pay_button.py": "x = 1\n"})
        self.loom("bind", "pay/01")
        self.assertEqual([r["text"] for r in self.rows(kind="task")], ["Tell the bank"])
        self.as_user("creel", "T1", "--done")
        self.assertIn("**Closed:**", self.todo()[0].read_text())

    def test_an_agent_cant_take_the_users_part_away_after_their_yes(self):
        self.as_user("creel", "--add", "Take payments", "--for", "both")
        self.ticket("pay", 1, "Pay button")
        self.ticket("pay", 2, "Live key")
        self.loom("creel", "T1", "--tickets", "pay/01", "pay/02", "--yours", "Open the account")
        self.loom("thread", "pay", "--approve")
        for args in (("pay/01", "pay/02"), ("pay/01", "pay/02", "--yours", "Nothing"), ("pay/01", "pay/02", "--yours", "Open the account", "--behind", "pay/02")):
            self.assertIn("only the user", self.loom("creel", "T1", "--tickets", *args, ok=False))
        self.assertIn("only the user can do", self.loom("shuttle", "pay/01", ok=False))

    def test_a_task_of_the_users_stays_theirs_without_their_yes(self):
        self.as_user("creel", "--add", "Clean the archive")
        self.ticket("arch", 1, "Archive")
        self.loom("creel", "T1", "--tickets", "arch/01")
        self.assertEqual([r["owner"] for r in self.rows(kind="task")], ["you"])
        t = next((self.repo / ".orchestrator/features/arch/issues").glob("01-*"))
        t.write_text(t.read_text().replace("**Size:**", "**State:** READY\n\n**Size:**", 1))
        self.assertIn("hasn't approved its plan", self.loom("shuttle", "arch/01", "--force", ok=False))
        self.loom("thread", "arch", "--approve")
        self.assertEqual(self.rows(kind="task"), [])
        self.loom("cut", "arch/01", "--reason", "no longer")
        self.assertEqual([r["owner"] for r in self.rows(kind="task")], ["you"])       # as it was

    def test_what_a_command_refuses(self):
        self.loom("creel", "--add", "One")
        for args, why in ((("T9", "--keep", "x"), "no task T9"), (("--done",), "name the task"), (("T1", "--keep", " "), "say why"),
                          (("T1", "--tickets", "no/01"), "no/01"), (("--add", " "), "say what"), (("T1", "--keep", "a", "--drop"), "one at a time"),
                          (("T1", "--for", "agent"), "go with `weave tasks add`")):
            self.assertIn(why, self.loom("creel", *args, ok=False), args)


class PlanningTests(ListCase):
    def test_every_task_ends_as_tickets_or_as_it_was_with_the_reason(self):
        for text, who in (("Take payments", "both"), ("Call the accountant", "you"), ("Tidy the tests", "agent")):
            self.as_user("creel", "--add", text, "--for", who)
        plan = self.loom("creel", "--plan")
        self.assertIn("2 tasks to go through", plan)
        self.assertIn("T3 Tidy the tests", plan.partition("without a Ticket")[2])
        self.ticket("pay", 1, "Pay button")
        out = self.loom("creel", "T1", "--tickets", "pay/01", "--yours", "Open the account")
        self.assertIn("the user's part: Open the account", out)
        self.assertIn("show the user the plan of 'pay'", out)
        self.loom("creel", "T2", "--keep", "only you can call them")
        plan = self.loom("creel", "--plan")
        self.assertIn("has been gone through", plan)
        self.assertIn("Call the accountant · only you can call them", plan)
        self.assertIn("left as it was: only you can call them", self.loom("creel"))

    def test_the_skill_has_the_route_and_its_steps(self):
        skills = Path(__file__).resolve().parent.parent / "skills"
        self.assertIn("reference/tasks.md", (skills / "weave/SKILL.md").read_text(encoding="utf-8"))
        steps = (skills / "weave/reference/tasks.md").read_text(encoding="utf-8")
        for x in ("grilling", "--plan", "--tickets", "--yours", "--behind", "--keep"):
            self.assertIn(x, steps)
        self.assertIn("/weave tasks", (skills / "weave/reference/queue.md").read_text(encoding="utf-8"))


class PrivateTests(ListCase):
    def test_out_of_git_unless_the_user_chooses_otherwise(self):
        self.as_user("creel", "--add", "Renew the domain")
        sh("git add -A", self.repo)
        self.assertNotIn("todo/", sh("git ls-files", self.repo))
        self.assertNotIn("Renew the domain", (self.repo / ".orchestrator/events.jsonl").read_text())
        self.assertIn("only the user", self.loom("creel", "--in-git", "on", ok=False))
        self.as_user("creel", "--in-git", "on")
        self.loom("rethread")
        sh("git add -A", self.repo)
        self.assertIn("todo/T1-", sh("git ls-files", self.repo))
        self.assertIn("git rm -r --cached", self.as_user("creel", "--in-git", "off"))
        self.assertIn("todo/", (self.repo / ".orchestrator/.gitignore").read_text().split())

    def test_secrets_are_redacted(self):
        (self.repo / ".env").write_text(f"API_KEY={SECRET}\n")
        self.loom("creel", "--add", f"Try the key {SECRET}")
        self.loom("creel", "T1", "--keep", f"it needs {SECRET}")
        for p in (self.repo / ".orchestrator").rglob("*"):
            if p.is_file():
                self.assertNotIn(SECRET.encode(), p.read_bytes(), p)


class RunOfferTests(Lists, QueueCase):
    def test_the_offer_comes_before_a_run_and_the_users_part_holds_only_its_tickets(self):
        self.as_user("creel", "--add", "Renew the domain")
        self.as_user("creel", "--add", "Take payments", "--for", "both")
        for n, x in enumerate(("Login form", "Session cookie"), 1):
            self.ticket("auth", n, x)
        self.loom("creel", "T2", "--tickets", "auth/01", "auth/02", "--yours", "Open the account", "--behind", "auth/02")
        self.loom("thread", "auth", "--approve")
        out = self.loom("treadle", "--start", "now")
        self.assertIn("offer: 1 task on the Task list could become Tickets first, with /weave tasks:\n  T1 Renew the domain", out)
        self.assertIn("auth/02 waits: T2 comes first", out)
        self.loom("creel", "T1", "--keep", "it needs the card")
        self.assertNotIn("offer:", self.loom("treadle", "--start", "now"))
        self.start()
        out = self.steps()
        self.assertEqual([self.state(f"auth/0{n}")["state"] for n in (1, 2)], ["INTEGRATED", "READY"], out)
        self.assertIn("for you: auth/02 waits: T2 comes first, which only the user can do: Open the account", out)
        self.as_user("creel", "T2", "--done")
        out = self.steps()
        self.assertEqual(self.state("auth/02")["state"], "INTEGRATED", out)


class MoveTests(Lists, SpoolCase):
    def test_a_new_projects_list_isnt_in_git_and_is_on_the_other_computer_after_a_move(self):
        self.as_user("creel", "--add", "Renew the domain")
        self.assertEqual(sh("git status --porcelain", self.repo), "")
        self.go()
        self.assertEqual([p.read_bytes() for p in self.todo(self.there)], [p.read_bytes() for p in self.todo()])
        self.assertIn("Renew the domain", self.far_loom("creel"))


class RejoinTests(Lists, RejoinCase):
    def before_the_move(self):
        self.loom("creel", "--add", "From before")

    def test_tasks_of_both_copies_are_on_one_list(self):
        self.at(self.repo, "creel", "--add", "Added here")
        self.at(self.there, "creel", "--add", "Added there")
        self.pause()
        self.rejoin(answers="y\n")
        self.at(self.repo, "rethread", "--resume")
        got = self.rows(kind="task")
        self.assertEqual(sorted(r["text"] for r in got), ["Added here", "Added there", "From before"])
        self.assertEqual(sorted(r["id"] for r in got), ["T1", "T2", "T3"])


class HubTests(Lists, HubCase):
    def test_a_hub_shows_its_repos_lists_together(self):
        self.put(self.infra, "edge", 1, "Proxy", "stacks/edge/compose.yml")
        self.loom("thread", "edge", "--approve", cwd=self.infra)
        self.loom("creel", "--add", "Pay the host", cwd=self.infra)
        self.loom("creel", "--add", "Write the strategy", cwd=self.plan)
        self.loom("creel", "--add", "Hire someone")
        got = json.loads(self.loom("creel", "--json"))
        self.assertEqual([r["text"] for r in got["tasks"]], ["Hire someone"])
        self.assertEqual({r["name"]: [x["id"] for x in r["tasks"]] for r in got["repos"]}, {"plan": ["T1"], "infra": ["T1", "edge/01"]})
        out = self.loom("creel")
        for x in ("Hire someone", "Pay the host", "Write the strategy", "edge/01"):
            self.assertIn(x, out)
        self.assertIn("Pay the host", (self.hub / ".orchestrator/state.js").read_text())
        self.assertNotIn("Pay the host", (self.hub / ".orchestrator/STATE.json").read_text())

    def test_a_hubs_task_can_be_a_ticket_in_a_repo(self):
        self.loom("creel", "--add", "Put a proxy in front", "--for", "both")
        self.put(self.infra, "edge", 1, "Proxy", "stacks/**", verify="test -f stacks/edge/new.yml")
        self.loom("creel", "T1", "--tickets", "infra:edge/01", "--yours", "Buy the certificate")
        self.loom("thread", "edge", "--approve", cwd=self.infra)
        self.assertIn("hub:T1 comes first", self.loom("shuttle", "edge/01", cwd=self.infra, ok=False))
        self.as_user("creel", "T1", "--done")
        self.do(self.infra, "edge/01", {"stacks/edge/new.yml": "a: 1\n"})
        self.assertIn("**Closed:**", self.todo(self.hub)[0].read_text())
        self.loom("creel", "--add", "x", cwd=self.plan)
        self.assertIn("goes on the list of the group of repos", self.loom("creel", "T1", "--tickets", "infra:edge/01", cwd=self.plan, ok=False))


class ProvisionalTests(PauseCase):
    def test_a_task_waits_for_the_users_review_and_for_the_fix(self):
        self.set_config("suite = []", 'suite = ["true"]')
        self.loom("creel", "--add", "make login", "--for", "agent")
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth")
        self.loom("creel", "T1", "--tickets", "auth/01")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin="VERDICT: pass\n\nTried: ran it, and it works.")
        L.Loom(root=self.repo).ticket("auth/01").set_field("Provisional", "your review (Risk: high)")
        self.loom("bind", "auth/01")
        closed = lambda: [bool(t.closed) for t in creel.tasks(L.Loom(root=self.repo))]  # noqa: E731
        self.assertEqual(closed(), [False])
        self.loom("inspect", "auth/01", "--human", "fail", "--note", "-", stdin="make it blue")
        self.loom("rethread")
        self.assertEqual(closed(), [False])


if __name__ == "__main__":
    unittest.main()
