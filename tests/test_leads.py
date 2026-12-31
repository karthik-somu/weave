"""Leads under a Hub's Coordinator (v0.27, ADR-0036). Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import quick  # noqa: F401  first: it decides where compiled files go
from quick import system, told_by_sh  # noqa: E402
from test_harness import fake_bin, wait_for
from test_hubs import HubCase
from test_workspace import RUN_LOOM, commit, sh

import harness as H  # noqa: E402
import hubs  # noqa: E402
import leads  # noqa: E402
import loom as L  # noqa: E402


class LeadCase(HubCase):
    """BOSS is the Coordinator; LEAD and NEXT are Sessions of their own."""
    BOSS, LEAD, NEXT = {"CLAUDE_CODE_SESSION_ID": "boss"}, {"CODEX_THREAD_ID": "lead"}, {"CODEX_THREAD_ID": "next"}

    def setUp(self):
        super().setUp()
        self.about = self.base / "about.md"
        self.about.write_text("Rework the edge rules. Done when every rule has a test.\n")

    def plan_lead(self, place="infra", n=30, env=None):
        return self.loom("lead", place, "--tickets", str(n), "--about", str(self.about), env=env or self.BOSS)

    def lead(self, place="infra", env=None, where=None):
        """A Lead at work, as the user would open it by hand."""
        self.plan_lead(place)
        self.loom("lead", place, "--start", env=self.BOSS)
        return self.loom("lead", place, "--join", cwd=where or self.infra, env=env or self.LEAD)

    def add_area(self):
        commit(self.infra, "pricing/README.md", "# Pricing\n\nHow we price.\n", "pricing")
        self.loom("draft", "--areas", "pricing=PRC:feature", "--approve", cwd=self.infra, env=self.BOSS)
        sh("git add -A && git commit -qm area", self.infra)

    def set_cfg(self, repo: Path, text: str) -> None:
        p = repo / ".orchestrator/config.toml"
        p.write_text(p.read_text() + "\n" + text + "\n")

    def approved(self, repo: Path) -> set:
        return {json.loads(x)["data"]["feature"] for x in (repo / ".orchestrator/events.jsonl").read_text().splitlines()
                if json.loads(x)["ev"] == "approve"}


class PlanTests(LeadCase):
    def test_the_plan_shows_the_cost_and_starts_nothing(self):
        out = self.plan_lead()
        self.assertRegex(out, r"about \d+k tokens over \d+ Sessions")
        self.assertIn("On their yes: weave lead infra --start", out)
        self.assertIn("waits for the user's yes", self.loom("lead", env=self.BOSS))
        self.assertFalse(list((self.hub / ".orchestrator/claims").glob("*.lead")))

    def test_small_work_goes_straight_to_a_worker(self):
        self.assertIn("not needed", self.plan_lead(n=2))
        self.assertIn("needs no Lead", self.loom("lead", "infra", "--start", env=self.BOSS, ok=False))
        self.loom("lead", "infra", "--start", "--anyway", env=self.BOSS)

    def test_what_is_refused(self):
        self.assertIn("runs the group of repos itself", self.loom("lead", "hub", env=self.BOSS, ok=False))
        self.assertIn("no repo 'nope'", self.loom("lead", "nope", env=self.BOSS, ok=False))
        self.assertIn("no Area NOPE", self.loom("lead", "infra/NOPE", env=self.BOSS, ok=False))
        self.assertIn("no Lead is planned", self.loom("lead", "infra", "--start", env=self.BOSS, ok=False))
        self.assertIn("in the folder over the group", self.loom("lead", "infra", "--start", cwd=self.infra, env=self.BOSS, ok=False))
        self.assertIn("no Lead of infra is waiting", self.loom("lead", "infra", "--join", cwd=self.infra, env=self.LEAD, ok=False))


class StartTests(LeadCase):
    def test_with_no_host_the_user_gets_a_command_that_works_and_nothing_counts_as_running(self):
        self.plan_lead()
        env = {**self.BOSS, "CLAUDECODE": "1"}
        seen = self.base / "seen"
        fake_bin(self.base / "bin", "claude", f'pwd > "{seen}"; for a in "$@"; do printf "%s\\n" "$a" >> "{seen}"; done')
        out = self.loom("lead", "infra", "--start", env=env)
        self.assertIn("No Lead runs yet", out)
        self.assertFalse(list((self.hub / ".orchestrator/claims").glob("*.lead")))
        self.assertIn("waits for the user to open it", self.loom("lead", env=env))
        line = next(x for x in out.splitlines() if x.startswith("cd "))
        r = subprocess.run(system.shell(line), env=self.env, cwd="/", capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = seen.read_text().splitlines()
        self.assertEqual(got[0], told_by_sh(self.infra.resolve()))
        brief = Path(got[-1].removeprefix("Read ").removesuffix(" and follow it."))
        text = brief.read_text()
        self.assertIn("loom lead infra --join", text)
        self.assertIn("every rule has a test", text)
        self.assertTrue(Path(next(x for x in text.splitlines() if "Instructions:" in x).split(": ", 1)[1].split("  (")[0]).exists())

    def herdr(self, body="") -> Path:
        calls = self.base / "hc-calls"
        fake_bin(self.base / "bin", "hc", f'''printf "%s\\n" "$*" >> '{calls}'
{body}
case "$1" in get) echo '{{"id":"x","state":"live","status":"working"}}' ;; *) echo '{{}}' ;; esac''')
        fake_bin(self.base / "bin", "claude")
        return calls

    def test_a_running_host_opens_it_without_the_coordinators_variables(self):
        calls = self.herdr()
        self.plan_lead()
        env = {**self.BOSS, "CLAUDECODE": "1", "WEAVE_HOSTS": "herdr", "CLAUDE_PID": "1"}
        out = self.loom("lead", "infra", "--start", env=env)
        self.assertIn("Started the Lead of infra in herdr", out)
        self.assertTrue(wait_for(lambda: calls.exists() and "run --bg" in calls.read_text()))
        start = next(x for x in calls.read_text().splitlines() if x.startswith("run --bg"))
        for v in (*hubs.SESSION_VARS, "CLAUDE_PID", "WEAVE_ROOT", "WEAVE_ROLE"):
            self.assertIn(f"-u {v}", start)
        self.assertIn("starting", self.loom("lead", env=self.BOSS))
        self.assertIn("at work already", self.loom("lead", "infra", "--start", env=env, ok=False))
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.LEAD)
        self.assertIn("at work in herdr", self.loom("lead", env=self.BOSS))

    def test_a_host_that_fails_leaves_no_slot_taken(self):
        self.plan_lead()
        fake_bin(self.base / "bin", "t3", 'case "$1 $2" in "thread list") echo "[]" ;; "thread start") echo no >&2; exit 1 ;; esac')
        fake_bin(self.base / "bin", "claude")
        out = self.loom("lead", "infra", "--start", env={**self.BOSS, "CLAUDECODE": "1", "WEAVE_HOSTS": "t3"})
        self.assertIn("failed", out)
        self.assertIn("No Lead runs yet", out)
        self.assertFalse(list((self.hub / ".orchestrator/claims").glob("*.lead")))

    def test_a_pause_stops_leads_being_started_and_begun(self):
        self.plan_lead()
        self.loom("tie", env=self.BOSS)
        self.assertIn("aused", self.loom("lead", "infra", "--start", env=self.BOSS, ok=False))
        self.loom("rethread", "--resume", env=self.BOSS)
        self.loom("lead", "infra", "--start", env=self.BOSS)
        self.loom("tie", env=self.BOSS)
        self.assertIn("aused", self.loom("lead", "infra", "--join", cwd=self.infra, env=self.LEAD, ok=False))

    def test_the_coordinator_is_not_a_lead(self):
        self.plan_lead()
        self.loom("lead", "infra", "--start", env=self.BOSS)
        self.assertIn("this Session is the Coordinator", self.loom("lead", "infra", "--join", cwd=self.infra, env=self.BOSS, ok=False))

    @unittest.skipUnless(os.name == "posix", "reads processes with ps")
    def test_a_lead_opened_from_the_coordinators_shell_is_not_taken_for_it(self):
        """Real processes: the Lead's agent runs under the Coordinator's and inherits its variables."""
        boss = {**self.BOSS, "CLAUDE_PID": str(os.getpid())}
        self.plan_lead(env=boss)
        self.loom("lead", "infra", "--start", env=boss)
        agent = self.base / "bin" / "opencode"
        agent.symlink_to("/bin/bash")
        join = shlex.join([sys.executable, str(RUN_LOOM), "lead", "infra", "--join"])
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        approve = shlex.join([sys.executable, str(RUN_LOOM), "thread", "edge", "--approve"])
        r = subprocess.run([str(agent), "-c", f"{join}; {approve}; true"], cwd=self.infra, capture_output=True, encoding="utf-8",
                           env=dict(self.env, WEAVE_ROLE="orchestrator", **boss))
        self.assertIn("this Session is the Lead of infra", r.stdout, r.stderr)
        self.assertIn("never approves its own plan", r.stderr)
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=boss)     # and the Coordinator is still itself

    def test_a_busy_place_is_not_given_away(self):
        self.loom("rethread", cwd=self.infra, env=self.NEXT)
        self.plan_lead()
        self.assertIn("another Session manages infra", self.loom("lead", "infra", "--start", env=self.BOSS, ok=False))

    def test_the_coordinators_own_seat_goes_to_the_lead(self):
        self.loom("rethread", cwd=self.infra, env=self.BOSS)
        self.lead()


class ApproveTests(LeadCase):
    """A Lead never approves its own plan, by any route."""

    def setUp(self):
        super().setUp()
        self.lead()
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")

    def refused(self, **kw):
        out = self.loom("thread", "edge", "--approve", cwd=kw.pop("cwd", self.infra), ok=False, **kw)
        self.assertEqual(self.approved(self.infra), set())
        return out

    def test_not_with_the_flag(self):
        out = self.refused(env=self.LEAD)
        self.assertIn("never approves its own plan", out)
        self.assertIn("review plan edge --approve", out)

    def test_not_through_its_repos_settings(self):
        for text in ('autonomy = "autonomous"\n', ""):
            p = self.infra / ".orchestrator/config.toml"
            old = p.read_text()
            p.write_text(text + old + ("" if text else "\n[gates]\nplan_approval = false\n"))
            self.loom("thread", "edge", cwd=self.infra, env=self.LEAD)
            self.assertNotIn("edge/01", self.loom("shuttle", "--frontier", cwd=self.infra, env=self.LEAD))
            self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD, ok=False)
            p.write_text(old)

    def test_not_with_the_hubs_autonomy_either(self):
        p = self.hub / ".orchestrator/config.toml"
        p.write_text('autonomy = "autonomous"\n' + p.read_text().replace("autonomy =", "# autonomy ="))
        self.loom("thread", "edge", cwd=self.infra, env=self.LEAD)
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD, ok=False)

    def test_not_with_other_variables_or_folders(self):
        self.refused(env={**self.LEAD, "WEAVE_SESSION": "other"}, agent="somebody")
        self.refused(env={**self.LEAD, "WEAVE_ROOT": str(self.infra)}, cwd=self.plan)
        self.refused(env=self.LEAD, role="implementer")

    def test_not_after_taking_a_seat(self):
        self.assertIn("for the Coordinator", self.loom("seat", "--take", cwd=self.infra, env=self.LEAD, ok=False))
        self.assertIn("for the Coordinator", self.loom("seat", "--take", env=self.LEAD, ok=False))
        self.refused(env=self.LEAD)

    def test_not_after_it_left_or_finished(self):
        self.loom("lead", "infra", "--done", cwd=self.infra, env=self.LEAD)
        self.refused(env=self.LEAD)

    def test_not_a_feature_it_adds_later(self):
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.BOSS)
        self.put(self.infra, "more", 1, "More rules", "`stacks/more/**`")
        self.assertIn("never approves", self.loom("thread", "more", "--approve", cwd=self.infra, env=self.LEAD, ok=False))
        self.loom("shuttle", "more/01", cwd=self.infra, env=self.LEAD, ok=False)
        self.assertEqual(self.approved(self.infra), {"edge"})

    def test_not_another_session_that_is_not_the_coordinator(self):
        self.assertIn("approved with the Coordinator", self.refused(env=self.NEXT))

    def test_not_a_session_it_starts_when_the_coordinator_is_gone(self):
        (self.hub / ".orchestrator/claims/seat.seat").unlink()
        self.assertIn("approved with the Coordinator", self.refused(env=self.NEXT))
        self.loom("rethread", env=self.NEXT)                  # it manages the Hub now: the new Coordinator
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.NEXT)

    def test_the_coordinator_passes_on_the_users_yes(self):
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.BOSS)
        self.assertEqual(self.approved(self.infra), {"edge"})
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)     # and the Lead still has its seat

    def test_a_repo_without_a_lead_keeps_its_own_gates(self):
        self.set_cfg(self.plan, "[gates]\nplan_approval = false")
        self.put(self.plan, "words", 1, "New words", "`docs/**`")
        self.loom("thread", "words", cwd=self.plan, env=self.NEXT)
        self.loom("shuttle", "words/01", cwd=self.plan, env=self.NEXT)


class AddedTests(LeadCase):
    """v0.27.1: a Ticket added to an approved Feature where a Lead works needs a yes of its own."""

    def setUp(self):
        super().setUp()
        self.lead()
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.yes()

    def yes(self, **kw):
        return self.loom("thread", "edge", "--approve", cwd=self.infra, **{"env": self.BOSS, **kw})

    def add(self, state=""):
        p = self.put(self.infra, "edge", 2, "More rules", "`stacks/more/**`")
        if state:
            p.write_text(p.read_text().replace("**Status:** ready-for-agent", f"**Status:** ready-for-agent\n\n**State:** {state}"))
        return p

    def waits(self, env=None):
        env = env or self.LEAD
        self.loom("rethread", cwd=self.infra, env=env)
        self.assertNotIn("edge/02", self.loom("shuttle", "--frontier", cwd=self.infra, env=env))
        for force in ((), ("--force",)):
            out = self.loom("shuttle", "edge/02", *force, cwd=self.infra, env=env, ok=False)
            self.assertIn("edge/02 waits for the user's yes", out)
            self.assertIn("review plan edge --approve", out)

    def test_it_waits_and_the_rest_goes_on(self):
        self.add()
        self.assertIn("edge/02", self.loom("thread", "edge", cwd=self.infra, env=self.LEAD))
        self.waits()
        self.assertIn("edge/01", self.loom("shuttle", "--frontier", cwd=self.infra, env=self.LEAD))
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)
        self.assertIn("never approves", self.yes(env=self.LEAD, ok=False))
        self.waits()
        self.assertIn("edge/02 More rules", self.yes())
        self.loom("shuttle", "edge/02", cwd=self.infra, env=self.LEAD)

    def test_both_see_what_waits(self):
        self.add()
        for cwd, env in ((self.infra, self.LEAD), (self.hub, self.BOSS)):
            out = self.loom("pattern", cwd=cwd, env=env)
            line = next(x for x in out.splitlines() if "approve" in x and "edge/02" in x)
            self.assertIn("weave review plan edge --approve", line)
        self.loom("rethread", cwd=self.infra, env=self.LEAD)
        self.assertIn("1 added or changed Ticket waits for your yes", (self.infra / ".orchestrator/STATUS.md").read_text())
        self.yes()
        self.assertNotIn("edge/02 added", self.loom("pattern", env=self.BOSS))

    def test_not_by_writing_its_state_or_the_repos_settings(self):
        self.add("READY")
        self.waits()
        p = self.infra / ".orchestrator/config.toml"
        p.write_text('autonomy = "autonomous"\n' + p.read_text())
        self.waits()

    def test_not_by_writing_a_later_state(self):
        """A State past READY, with no dispatch or pick on record, opens no later step either."""
        p = self.add("IN_PROGRESS")
        for state, role, cmd in (("IN_PROGRESS", "implementer", "pick"), ("AWAITING_VERIFICATION", "orchestrator", "inspect"),
                                 ("VERIFIED", "orchestrator", "bind")):
            with self.subTest(state):
                p.write_text(re.sub(r"\*\*State:\*\* \w+", f"**State:** {state}", p.read_text()))
                self.assertIn("edge/02 waits for the user's yes", self.loom(cmd, "edge/02", cwd=self.infra, env=self.LEAD, role=role, ok=False))
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)
        self.loom("pick", "edge/01", cwd=self.infra, env=self.LEAD, role="implementer")          # really started: goes on
        self.loom("pick", "edge/01", "--beat", cwd=self.infra, env=self.LEAD, role="implementer")

    def test_not_a_new_feature_written_as_ready(self):
        p = self.put(self.infra, "more", 1, "More rules", "`stacks/more/**`")
        p.write_text(p.read_text().replace("**Status:** ready-for-agent", "**Status:** ready-for-agent\n\n**State:** READY"))
        self.assertIn("waits for the user's yes", self.loom("shuttle", "more/01", cwd=self.infra, env=self.LEAD, ok=False))

    def test_not_by_leaving_and_joining_again(self):
        self.add()
        self.loom("lead", "infra", "--leave", cwd=self.infra, env=self.LEAD)
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.LEAD)
        self.waits()

    def test_not_by_being_replaced(self):
        self.add()
        self.loom("lead", "infra", "--leave", cwd=self.infra, env=self.LEAD)
        self.loom("lead", "infra", "--start", env=self.BOSS)
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.NEXT)
        self.waits(self.NEXT)

    def test_not_when_another_session_runs_the_commands(self):
        self.add()
        self.loom("thread", "edge", cwd=self.infra, env=self.LEAD)
        self.loom("lead", "infra", "--leave", cwd=self.infra, env=self.LEAD)
        for env in (self.BOSS, self.NEXT):
            self.loom("thread", "edge", cwd=self.infra, env=env)
            self.waits(env)
            self.loom("seat", "--leave", cwd=self.infra, env=env)

    def test_not_through_the_hubs_settings(self):
        self.add()
        p = self.hub / ".orchestrator/config.toml"
        old = p.read_text()
        for text in ('autonomy = "autonomous"\n' + old.replace("autonomy =", "# autonomy ="), old.replace("plan_approval = true", "plan_approval = false")):
            self.assertNotEqual(text, old)
            p.write_text(text)
            self.waits()

    def test_not_with_the_number_of_a_cancelled_one(self):
        self.add()
        self.yes()
        self.loom("cut", "edge/02", "--reason", "x", cwd=self.infra, env=self.LEAD)
        for p in self.infra.glob(".orchestrator/features/edge/issues/02-*.md"):
            p.unlink()
        self.add("READY")
        self.waits()

    def test_not_with_the_number_of_a_deleted_one(self):
        p = self.add()
        self.yes()
        p.unlink()
        self.loom("rethread", cwd=self.infra, env=self.LEAD)
        self.add("READY")
        self.waits()
        self.yes()
        self.loom("shuttle", "edge/02", cwd=self.infra, env=self.LEAD)

    def test_not_by_finishing(self):
        """After the Lead is closed the repo's own settings count again, but what it added still waits where they ask."""
        self.add()
        self.loom("lead", "infra", "--done", cwd=self.infra, env=self.LEAD)
        self.loom("lead", "infra", "--close", env=self.BOSS)
        self.waits(self.NEXT)
        self.put(self.infra, "edge", 3, "Third rules", "`stacks/third/**`")
        self.loom("thread", "edge", cwd=self.infra, env=self.NEXT)
        self.loom("rethread", cwd=self.infra, env=self.NEXT)
        self.assertIn("edge/03", self.loom("shuttle", "--frontier", cwd=self.infra, env=self.NEXT))   # added without a Lead: as before
        self.yes(env=self.NEXT)
        self.loom("shuttle", "edge/02", cwd=self.infra, env=self.NEXT)

    def test_added_while_the_user_answers_is_not_covered(self):
        """loom asks about the Tickets there are; one that comes while the question is open isn't in the yes."""
        with mock.patch.dict(os.environ, {**self.env, "WEAVE_ROLE": "orchestrator"}, clear=True), \
                mock.patch.object(hubs, "session_var", lambda: None), mock.patch.object(hubs, "harness_pid", lambda: None), \
                mock.patch.object(leads, "this_is", lambda hub: None), mock.patch.object(L.spool, "terminal", lambda: True):
            said = []

            def ask(q):
                said.append(q)
                self.add()
                return True
            with mock.patch.object(L.spool, "ask", ask), self.assertRaisesRegex(L.LoomError, "changed while"):
                L.cmd_thread(L.Loom(self.infra), L.build_parser().parse_args(["thread", "edge", "--approve"]))
            with mock.patch.object(L.spool, "ask", lambda q: said.append(q) or False), self.assertRaisesRegex(Exception, "not approved"):
                L.cmd_thread(L.Loom(self.infra), L.build_parser().parse_args(["thread", "edge", "--approve"]))
        self.assertIn("edge/02 More rules", said[-1])
        self.waits()


class ChangedTests(LeadCase):
    """v0.27.2: a new title, Owns or criteria on an approved Ticket needs a new yes where a Lead works."""

    def setUp(self):
        super().setUp()
        self.lead()
        self.p = self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.yes()

    def yes(self, **kw):
        return self.loom("thread", "edge", "--approve", cwd=self.infra, **{"env": self.BOSS, **kw})

    def change(self, *pairs):
        text = self.p.read_text()
        for old, new in pairs or [("`stacks/edge/**`", "`stacks/**`")]:
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.p.write_text(text)

    def run_it(self, cmd="shuttle", *args, ok=True, env=None, role="orchestrator"):
        return self.loom(cmd, "edge/01", *args, cwd=self.infra, env=env or self.LEAD, role=role, ok=ok)

    def criterion(self):
        return next(x for x in self.p.read_text().splitlines() if x.startswith("- [ ] "))

    def test_each_part_needs_a_new_yes_and_is_named(self):
        c = self.criterion()
        for what, old, new in (("title", "# 01: Edge rules", "# 01: Other rules"), ("files", "`stacks/edge/**`", "`stacks/**`"),
                               ("criteria", c, c + " and more"), ("criteria", c + " and more", c + " and more\n- [ ] Another one")):
            with self.subTest(what, new=new):
                self.change((old, new))
                self.loom("rethread", cwd=self.infra, env=self.LEAD)
                self.assertNotIn("edge/01", self.loom("shuttle", "--frontier", cwd=self.infra, env=self.LEAD))
                for force in ((), ("--force",)):
                    out = self.run_it("shuttle", *force, ok=False)
                    self.assertIn(f"edge/01 waits for the user's yes: its {what} changed since the last one", out)
                    self.assertIn("review plan edge --approve", out)
                self.assertIn(f"({what} changed)", self.loom("thread", "edge", cwd=self.infra, env=self.LEAD))
                self.assertIn("never approves", self.yes(env=self.LEAD, ok=False))
                self.assertIn(f"({what} changed)", self.yes())
                self.assertIn("edge/01", self.loom("shuttle", "--frontier", cwd=self.infra, env=self.LEAD))
        self.run_it()

    def test_notes_ticks_and_spacing_need_none(self):
        c = self.criterion()
        self.change((c, c.replace("[ ]", "[x]") + "  "), ("**Status:** ready-for-agent", "**Status:** in work"))
        self.p.write_text(self.p.read_text() + "\n## Comments\n\nA note.\n")
        self.run_it()

    def test_put_back_needs_none(self):
        self.change()
        self.run_it(ok=False)
        self.change(("`stacks/**`", "`stacks/edge/**`"))
        self.run_it()

    def test_changed_while_it_runs(self):
        """The worker goes on, but nothing is checked or merged against a scope the user hasn't seen."""
        self.run_it()
        self.change()
        self.run_it("pick", role="implementer", ok=False)
        for state, cmd in (("AWAITING_VERIFICATION", "inspect"), ("VERIFIED", "bind")):
            self.p.write_text(re.sub(r"\*\*State:\*\* \w+", f"**State:** {state}", self.p.read_text()))
            self.assertIn("files changed", self.run_it(cmd, ok=False))
        self.yes()
        self.assertNotIn("changed after", self.loom("pattern", cwd=self.infra, env=self.LEAD))

    def test_both_see_it(self):
        self.change()
        for cwd, env in ((self.infra, self.LEAD), (self.hub, self.BOSS)):
            line = next(x for x in self.loom("pattern", cwd=cwd, env=env).splitlines() if "approve" in x and "edge/01" in x)
            self.assertIn("changed", line)

    def test_not_by_leaving_being_replaced_or_finishing(self):
        self.change()
        self.loom("lead", "infra", "--leave", cwd=self.infra, env=self.LEAD)
        self.loom("lead", "infra", "--start", env=self.BOSS)
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.NEXT)
        self.run_it(env=self.NEXT, ok=False)
        self.loom("lead", "infra", "--leave", cwd=self.infra, env=self.NEXT)
        self.loom("lead", "infra", "--close", env=self.BOSS)
        other = {**self.NEXT, "CODEX_THREAD_ID": "someone-else"}
        self.assertIn("files changed", self.run_it(env=other, ok=False))
        self.put(self.infra, "more", 1, "More rules", "`stacks/more/**`")
        self.loom("thread", "more", "--approve", cwd=self.infra, env=other)
        self.assertIn("files changed", self.run_it(env=other, ok=False))      # a yes to another Feature isn't one to this
        self.yes(env=other)
        self.change(("`stacks/**`", "`stacks/edge/**`"))     # no Lead now, and nothing left waiting: as before
        self.run_it(env=other)

    def test_an_approval_that_recorded_no_scope(self):
        """From v0.27.1 or before: what the Ticket says when a Lead starts is what counts."""
        self.loom("lead", "infra", "--leave", cwd=self.infra, env=self.LEAD)
        p = self.infra / ".orchestrator/events.jsonl"
        rows = [json.loads(x) for x in p.read_text().splitlines()]
        for r in rows:
            (r.get("data") or {}).pop("scope", None)
        p.write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.loom("lead", "infra", "--start", env=self.BOSS)
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.NEXT)
        self.change()
        self.assertIn("files changed", self.run_it(env=self.NEXT, ok=False))
        self.change(("`stacks/**`", "`stacks/edge/**`"))
        self.run_it(env=self.NEXT)

    def test_changed_while_the_user_answers(self):
        with mock.patch.dict(os.environ, {**self.env, "WEAVE_ROLE": "orchestrator"}, clear=True), \
                mock.patch.object(hubs, "session_var", lambda: None), mock.patch.object(hubs, "harness_pid", lambda: None), \
                mock.patch.object(leads, "this_is", lambda hub: None), mock.patch.object(L.spool, "terminal", lambda: True), \
                mock.patch.object(L.spool, "ask", lambda q: self.change() or True), self.assertRaisesRegex(L.LoomError, "changed while"):
            L.cmd_thread(L.Loom(self.infra), L.build_parser().parse_args(["thread", "edge", "--approve"]))
        self.run_it(ok=False)


class ChangedBeforeTests(LeadCase):
    def setUp(self):
        super().setUp()
        self.p = self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.LEAD)

    def change(self):
        self.p.write_text(self.p.read_text().replace("`stacks/edge/**`", "`stacks/**`"))

    def test_without_a_lead_nothing_changes(self):
        self.change()
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)

    def test_changed_before_it_joins(self):
        self.change()
        self.loom("seat", "--leave", cwd=self.infra, env=self.LEAD)
        self.lead()
        self.assertIn("files changed", self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD, ok=False))

    def test_work_that_had_started_goes_on(self):
        self.change()
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)
        self.loom("seat", "--leave", cwd=self.infra, env=self.LEAD)
        self.lead()
        self.loom("shuttle", "edge/01", "--force", cwd=self.infra, env=self.LEAD)


class AddedBeforeTests(LeadCase):
    def start(self):
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.LEAD)

    def add(self):
        self.put(self.infra, "edge", 2, "More rules", "`stacks/more/**`")
        self.loom("rethread", cwd=self.infra, env=self.LEAD)

    def test_without_a_lead_nothing_changes(self):
        self.start()
        self.add()
        self.loom("shuttle", "edge/02", cwd=self.infra, env=self.LEAD)

    def test_added_before_it_joins(self):
        self.start()
        self.add()
        self.loom("seat", "--leave", cwd=self.infra, env=self.LEAD)
        self.lead()
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)
        self.assertIn("waits for the user's yes", self.loom("shuttle", "edge/02", cwd=self.infra, env=self.LEAD, ok=False))

    def test_work_that_had_started_goes_on(self):
        self.start()
        self.add()
        self.loom("shuttle", "edge/02", cwd=self.infra, env=self.LEAD)
        self.loom("seat", "--leave", cwd=self.infra, env=self.LEAD)
        self.lead()
        self.loom("shuttle", "edge/02", "--force", cwd=self.infra, env=self.LEAD)

    def test_an_approval_from_before_that_names_no_tickets(self):
        """It covers what was planned with the loom of then, and nothing planned since."""
        self.start()
        t = next(self.infra.glob(".orchestrator/features/edge/issues/01-*.md"))
        t.write_text(t.read_text().replace(f"loom {L.LOOM_VERSION}", "loom 0.27.0"))
        p = self.infra / ".orchestrator/events.jsonl"
        rows = [json.loads(x) for x in p.read_text().splitlines()]
        for r in rows:
            if r["ev"] == "approve":
                r["data"].pop("tickets", None)
                r["data"].pop("scope", None)
        p.write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.loom("seat", "--leave", cwd=self.infra, env=self.LEAD)
        self.lead()
        self.add()
        self.loom("thread", "edge", cwd=self.infra, env=self.LEAD)
        self.assertIn("waits for the user's yes", self.loom("shuttle", "edge/02", cwd=self.infra, env=self.LEAD, ok=False))
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)


class PlaceTests(LeadCase):
    """A Lead works only in its repo or Area."""

    def test_not_in_another_repo_or_the_hub(self):
        self.lead()
        self.plan_in(self.plan, "words", "New words", "`docs/**`", env=self.BOSS)
        for cwd, env in ((self.plan, self.LEAD), (self.infra, {**self.LEAD, "WEAVE_ROOT": str(self.plan)}), (self.hub, self.LEAD)):
            self.assertIn("works only there", self.loom("shuttle", "words/01", cwd=cwd, env=env, ok=False))
        self.loom("pattern", cwd=self.plan, env=self.LEAD)      # looking is free
        self.assertIn("for the Coordinator", self.loom("warp", cwd=self.infra, env=self.LEAD, ok=False))
        self.assertIn("for the Coordinator", self.loom("braid", "x", "--part", "infra=edge", env=self.LEAD, ok=False))
        self.assertIn("only the Coordinator", self.loom("lead", "plan", "--tickets", "9", "--about", str(self.about), env=self.LEAD, ok=False))

    def plan_in(self, where, feature, title, owns, env=None, **kw):
        self.put(where, feature, 1, title, owns, **kw)
        self.loom("thread", feature, "--approve", cwd=where, env=env)

    def test_an_area_lead_keeps_to_its_area(self):
        self.add_area()
        self.lead("infra/PRC")
        self.plan_in(self.infra, "p", "Price list", "`pricing/list.md`", env=self.BOSS)
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`", env=self.BOSS)
        self.assertIn("outside it", self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD, ok=False))
        out = self.loom("shuttle", "--frontier", cwd=self.infra, env=self.LEAD)
        self.assertIn("p/01", out)
        self.assertNotIn("edge/01", out)
        self.loom("shuttle", "p/01", cwd=self.infra, env=self.LEAD)

    def test_an_area_lead_leaves_other_areas_and_the_repo_alone(self):
        self.add_area()
        commit(self.infra, "net/README.md", "# Net\n\nThe network.\n", "net")
        self.loom("draft", "--areas", "net=NET:feature", "--approve", cwd=self.infra, env=self.BOSS)
        sh("git add -A && git commit -qm area", self.infra)
        new = "```decisions\n- new {}: {}\n  statement: It is so.\n{}```\n"

        def weft(text, env, ok=True):
            return self.loom("weft", "-", cwd=self.infra, env=env, stdin=text, ok=ok)
        weft(new.format("NET", "Use tcp only", ""), self.BOSS)
        self.lead("infra/PRC")
        before = sh("git status --porcelain net CHANGELOG.md; cat net/*.md", self.infra)
        self.assertIn("outside it", weft(new.format("NET", "Use udp", ""), self.LEAD, ok=False))
        self.assertIn("outside it", weft(new.format("PRC", "Price tcp", "  supersedes: NET-01\n"), self.LEAD, ok=False))
        self.assertIn("outside it", weft("```decisions\n- retire NET-01: old\n```\n", self.LEAD, ok=False))
        for flag in ("--accept", "--leave"):
            self.assertIn("outside it", self.loom("weft", flag, "NET-01", cwd=self.infra, env=self.LEAD, ok=False))
        for args in (("draft", "--areas", "stacks=STK:feature", "--approve"), ("draft",), ("draft", "--offers", "--declined"), ("mend",),
                     ("migrate", "x"), ("pipeline", "--decide", "declined"), ("selvage", "--write"), ("bind", "--remove-volumes", "x"), ("frame", "pc")):
            self.assertIn("this Session is the Lead of Area PRC", self.loom(*args, cwd=self.infra, env=self.LEAD, ok=False))
        self.assertEqual(before, sh("git status --porcelain net CHANGELOG.md; cat net/*.md", self.infra))
        weft(new.format("PRC", "Round up", ""), self.LEAD)
        self.loom("weft", "--accept", "PRC-01", cwd=self.infra, env=self.LEAD)
        self.loom("draft", "--outline", cwd=self.infra, env=self.LEAD)

    def test_an_area_of_the_hub_itself(self):
        commit(self.hub, "pricing/README.md", "# Pricing\n\nHow we price.\n", "pricing")
        self.loom("draft", "--areas", "pricing=PRC:feature", "--approve", env=self.BOSS)
        sh("git add -A && git commit -qm area", self.hub)
        self.lead("hub/PRC", where=self.hub)
        self.put(self.hub, "p", 1, "Price list", "`pricing/list.md`")
        self.put(self.hub, "s", 1, "Status page", "`hub/**`")
        self.assertIn("never approves", self.loom("thread", "p", "--approve", env=self.LEAD, ok=False))
        self.loom("thread", "p", "--approve", env=self.BOSS)
        self.loom("thread", "s", "--approve", env=self.BOSS)
        self.assertIn("outside it", self.loom("shuttle", "s/01", env=self.LEAD, ok=False))
        self.loom("shuttle", "p/01", env=self.LEAD)
        self.assertIn("one Change at a time in a repo", self.loom("shuttle", "s/01", env=self.BOSS, ok=False))

    def test_a_ticket_whose_files_moved_out_of_the_area_is_refused(self):
        self.add_area()
        self.lead("infra/PRC")
        self.plan_in(self.infra, "p", "Price list", "`pricing/list.md`", env=self.BOSS)
        p = next((self.infra / ".orchestrator/features/p/issues").glob("01-*.md"))
        p.write_text(p.read_text().replace("`pricing/list.md`", "`stacks/edge/**`"))
        self.assertIn("outside it", self.loom("shuttle", "p/01", cwd=self.infra, env=self.LEAD, ok=False))


class LimitTests(LeadCase):
    def test_the_hubs_limit_counts_across_repos_and_no_repo_changes_it(self):
        self.set_cfg(self.hub, "[leads]\nmax = 1")
        self.set_cfg(self.infra, "[leads]\nmax = 9")
        self.set_cfg(self.plan, "[leads]\nmax = 9")
        self.lead()
        self.assertIn("[leads]", self.loom("pattern", cwd=self.infra, env=self.BOSS))
        self.plan_lead("plan")
        self.assertIn("1 Lead of at most 1", self.loom("lead", "plan", "--start", env=self.BOSS, ok=False))
        self.loom("lead", "infra", "--done", cwd=self.infra, env=self.LEAD)
        self.loom("lead", "plan", "--start", env=self.BOSS)

    def test_the_switch_is_the_hubs(self):
        self.set_cfg(self.infra, "[leads]\nenabled = true")
        self.lead()
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.BOSS)
        self.set_cfg(self.hub, "[leads]\nenabled = false")
        self.assertIn("turned off", self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD, ok=False))
        self.assertIn("turned off", self.plan_lead("plan"))
        self.assertIn("turned off", self.loom("lead", "plan", "--start", env=self.BOSS, ok=False))

    def test_two_that_begin_at_once_do_not_share_the_last_slot(self):
        self.set_cfg(self.hub, "[leads]\nmax = 1")
        for place in ("infra", "plan"):
            self.plan_lead(place)
            self.loom("lead", place, "--start", env=self.BOSS)
        done = []

        def begin(place, cwd, env):
            r = subprocess.run([sys.executable, str(RUN_LOOM), "lead", place, "--join"], cwd=cwd, capture_output=True, encoding="utf-8",
                               env=dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="x", **env))
            done.append(r.returncode)
        ts = [threading.Thread(target=begin, args=x) for x in (("infra", self.infra, self.LEAD), ("plan", self.plan, self.NEXT))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(x == 0 for x in done), [False, True])

    def test_a_repo_and_its_area_do_not_both_have_one(self):
        self.add_area()
        self.lead()
        self.plan_lead("infra/PRC")
        self.assertIn("overlaps", self.loom("lead", "infra/PRC", "--start", env=self.BOSS, ok=False))


class LifeTests(LeadCase):
    def test_one_that_died_frees_its_slot_and_the_next_goes_on_from_the_record(self):
        self.set_cfg(self.hub, "[leads]\nmax = 1")
        self.lead()
        note = self.base / "note.md"
        note.write_text("Holding: the user prefers short rules.\n")
        self.loom("lead", "infra", "--note", str(note), cwd=self.infra, env=self.LEAD)
        for p in (self.infra / ".orchestrator/claims/seat.seat",):
            p.write_text(json.dumps({**json.loads(p.read_text()), "beat": "2020-01-01T00:00:00Z"}))
        self.assertIn("stopped", self.loom("lead", env=self.BOSS))
        out = self.loom("lead", "infra", "--start", env=self.BOSS)
        brief = next(self.hub.glob(".orchestrator/claims/*.lead-brief.md")).read_text()
        self.assertIn("lead-note.md", brief)
        self.assertIn("No Lead runs yet", out)
        out = self.loom("lead", "infra", "--join", cwd=self.infra, env=self.NEXT)
        self.assertIn("lead-note.md", out)
        self.assertIn("short rules", (self.infra / ".orchestrator/lead-note.md").read_text())

    def stale(self, repo: Path) -> None:
        p = repo / ".orchestrator/claims/seat.seat"
        p.write_text(json.dumps({**json.loads(p.read_text()), "beat": "2020-01-01T00:00:00Z"}))

    def test_one_that_no_longer_holds_its_place_only_looks(self):
        """After --leave, --done, --close or a timeout, no command gives the slot or the seat back but --join."""
        self.lead()
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.BOSS)
        seat = self.infra / ".orchestrator/claims/seat.seat"

        def shut(hint):
            for args in (("shuttle", "edge/01", "--no-launch"), ("rethread",), ("thread", "edge"), ("collect",), ("cut", "edge/01", "--reason", "x")):
                out = self.loom(*args, cwd=self.infra, env=self.LEAD, ok=False)
                self.assertIn("no longer is", out)
                self.assertIn(hint, out)
            for args in (("pattern",), ("shuttle", "--frontier"), ("weft",), ("lead",)):
                self.loom(*args, cwd=self.infra, env=self.LEAD)
            self.assertIn("(0 of at most 2 at work)", self.loom("lead", env=self.BOSS))

        self.loom("lead", "infra", "--leave", cwd=self.infra, env=self.LEAD)
        shut("--join")
        self.assertFalse(seat.exists())
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.LEAD)
        self.stale(self.infra)
        shut("--join")
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.LEAD)
        self.loom("lead", "infra", "--done", cwd=self.infra, env=self.LEAD)
        shut("The Coordinator starts")
        self.loom("lead", "infra", "--close", env=self.BOSS)
        for args in (("shuttle", "edge/01"), ("lead", "infra", "--join"), ("rethread",)):
            self.loom(*args, cwd=self.infra, env=self.LEAD, ok=False)
        self.assertFalse(seat.exists())

    def test_one_that_comes_back_when_the_slots_are_taken_is_refused(self):
        self.set_cfg(self.hub, "[leads]\nmax = 1")
        self.lead()
        self.stale(self.infra)
        self.lead("plan", env=self.NEXT, where=self.plan)
        for args in (("pattern",), ("rethread",), ("lead", "infra", "--join")):
            self.loom(*args, cwd=self.infra, env=self.LEAD, ok=args[0] == "pattern")
            self.assertIn("(1 of at most 1 at work)", self.loom("lead", env=self.BOSS))
        self.assertIn("1 Lead of at most 1", self.loom("lead", "infra", "--join", cwd=self.infra, env=self.LEAD, ok=False))

    def test_one_that_was_replaced_does_not_end_the_next(self):
        self.lead()
        self.stale(self.infra)
        self.loom("lead", "infra", "--start", env=self.BOSS)
        self.loom("lead", "infra", "--join", cwd=self.infra, env=self.NEXT)
        note = self.base / "note.md"
        note.write_text("old\n")
        for args in (("--leave",), ("--done",), ("--note", str(note))):
            self.assertIn("nothing changed", self.loom("lead", "infra", *args, cwd=self.infra, env=self.LEAD, ok=False))
        self.assertIn("at work", self.loom("lead", env=self.BOSS))
        self.loom("rethread", cwd=self.infra, env=self.NEXT)

    def test_one_whose_area_is_gone_can_be_shown_and_closed(self):
        self.add_area()
        self.lead("infra/PRC")
        self.loom("lead", "infra/PRC", "--leave", cwd=self.infra, env=self.LEAD)
        sh("git rm -rq pricing && git commit -qm gone", self.infra)
        self.assertIn("no Area PRC in infra now", self.loom("lead", "infra/PRC", env=self.BOSS))
        out = self.loom("pattern", env=self.BOSS)
        self.assertIn("weave lead infra/PRC --close", out)
        self.assertNotIn("infra/PRC --start", out)
        self.loom("lead", "infra/PRC", "--start", env=self.BOSS, ok=False)
        self.loom("lead", "infra/PRC", "--close", env=self.BOSS)
        self.set_cfg(self.infra, "[gates]\nplan_approval = false")
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.loom("thread", "edge", cwd=self.infra, env=self.NEXT)
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.NEXT)     # its own settings count again

    def test_one_whose_repo_is_gone_can_be_shown_and_closed(self):
        self.lead("plan", where=self.plan)
        self.plan.rename(self.base / "away")
        self.assertIn("isn't in this group of repos now", self.loom("lead", "plan", env=self.BOSS))
        self.loom("lead", "plan", "--close", "--anyway", env=self.BOSS)
        self.assertIn("no Leads", self.loom("lead", env=self.BOSS))

    def test_done_then_closed(self):
        self.lead()
        self.assertIn("still at work", self.loom("lead", "infra", "--close", env=self.BOSS, ok=False))
        self.loom("lead", "infra", "--done", cwd=self.infra, env=self.LEAD)
        self.assertIn("says its work is done", self.loom("lead", env=self.BOSS))
        self.loom("lead", "infra", "--close", env=self.BOSS)
        self.assertIn("no Leads", self.loom("lead", env=self.BOSS))
        self.loom("rethread", cwd=self.infra, env=self.NEXT)          # its seat is free

    def test_a_started_session_that_never_begins_frees_its_slot(self):
        hub = mock.Mock()
        self.assertEqual(leads.stopped(hub, leads.Lead("infra"), {"at": time.time() - leads.JOIN - 1}), "it never began")
        self.assertEqual(leads.stopped(hub, leads.Lead("infra"), {"at": time.time()}), "")

    def test_a_host_that_does_not_know_it_yet_does_not_free_the_slot(self):
        d = {"at": time.time(), "route": "herdr", "ref": "x"}
        with mock.patch.object(H, "session_state", lambda *a: ("ended", "")):
            self.assertEqual(leads.stopped(mock.Mock(), leads.Lead("infra"), d, ask=True), "")
            d["at"] -= leads.OPENING + 1
            self.assertEqual(leads.stopped(mock.Mock(), leads.Lead("infra"), d, ask=True), "its Session has ended")

    def test_a_move_waits_for_a_lead(self):
        self.lead()
        self.assertIn("infra Lead", self.loom("spool", env=self.BOSS))


class WhoTests(unittest.TestCase):
    """A Session started from another one's shell inherits its variables, and is still told apart."""

    def who(self, env, above):
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(hubs, "above", lambda: [hubs.Proc(p, n, "t") for p, n in above]):
            return hubs.session_var()

    def test_ways(self):
        boss = {"CLAUDE_CODE_SESSION_ID": "boss", "CLAUDE_PID": "10"}
        self.assertEqual(self.who(boss, [(11, "zsh"), (10, "claude")]), "CLAUDE_CODE_SESSION_ID")
        self.assertIsNone(self.who(boss, [(20, "opencode"), (11, "zsh"), (10, "claude")]))
        self.assertIsNone(self.who(boss, [(20, "opencode")]))                    # detached from it, as in a Host
        self.assertEqual(self.who({**boss, "CODEX_THREAD_ID": "c"}, [(20, "codex"), (10, "claude")]), "CODEX_THREAD_ID")
        self.assertEqual(self.who({"CODEX_THREAD_ID": "c"}, []), "CODEX_THREAD_ID")   # processes can't be read


class DashboardTests(LeadCase):
    def test_the_tree_has_the_coordinator_its_leads_and_their_workers(self):
        self.lead()
        self.put(self.infra, "edge", 1, "Edge rules", "`stacks/edge/**`")
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.BOSS)
        self.loom("shuttle", "edge/01", cwd=self.infra, env=self.LEAD)
        self.put(self.plan, "words", 1, "New words", "`docs/**`")
        self.loom("thread", "words", "--approve", cwd=self.plan, env=self.BOSS)
        self.loom("shuttle", "words/01", cwd=self.plan, env=self.BOSS)
        self.plan_lead("plan")                 # only proposed, so the Coordinator still runs what is there
        self.loom("tapestry", env=self.BOSS)
        text = (self.hub / ".orchestrator/state.js").read_text()
        team = json.loads(text[text.index("{"):text.rindex("}") + 1])["leads"]
        self.assertEqual([w["id"] for w in team["leads"][0]["workers"]], ["infra:edge/01"])
        self.assertEqual([w["id"] for w in team["workers"]], ["plan:words/01"])
        self.assertNotIn("leads", self.state())          # read when asked, never kept
        self.assertIn("infra:edge/01", self.loom("pattern", env=self.BOSS))


class ElsewhereTests(LeadCase):
    def test_a_single_repo_has_no_leads(self):
        d = self.base / "solo"
        d.mkdir()
        sh("git init -q -b main && git config user.email a@b.c && git config user.name a && echo x > a && git add . && git commit -qm i", d)
        self.loom("warp", cwd=d)
        self.assertIn("here you run the work yourself", self.loom("lead", cwd=d, ok=False))


if __name__ == "__main__":
    unittest.main()
