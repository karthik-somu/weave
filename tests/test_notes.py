"""Tests for v0.15 (ADR-0019): workers write one note file, loom claims, collects and keeps the gates.
Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

from quick import bin_of, slash
from test_loom import LOOM, LoomTestCase, sh  # noqa: F401
from test_harness import fake_bin, wait_for  # noqa: E402


class NoteTestCase(LoomTestCase):
    def work(self, tid, files: dict[str, str] | None = None, note: str = "DONE\n\n## Summary\nbuilt it", commit=True,
             name="handover.md"):
        """Act as a v0.15 worker: change files, commit, write the note. No loom command."""
        wt = self.wt(tid)
        for rel, content in (files or {}).items():
            p = wt / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        if commit and files:
            sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave" / name).write_text(note)
        return wt

    def one(self, **kw):
        self.ticket("auth", 1, "Login form", **kw)
        self.loom("thread", "auth", "--approve")
        return self.loom("shuttle", "auth/01")


class ClaimAtDispatchTests(NoteTestCase):
    def test_shuttle_claims_and_the_brief_asks_for_no_loom_command(self):
        out = self.one()
        st = self.state("auth/01")
        self.assertEqual(st["state"], "IN_PROGRESS")
        self.assertTrue(st["claim_live"])
        self.assertEqual(st["claim"]["by"], "loom")
        self.assertNotIn("WEAVE_ROLE", out)
        self.assertNotIn(" pick ", out)
        self.assertIn(".weave/handover.md", out)
        self.assertIn("Run no loom commands", out)

    def test_worktree_keeps_the_note_folder_out_of_git(self):
        self.one()
        wt = self.work("auth/01", {"src/login_form.py": "x = 1\n"}, note="IN PROGRESS: 1/1 red")
        self.assertEqual(sh("git status --porcelain", wt), "")

    def test_an_older_brief_can_still_pick_after_loom_claimed(self):
        self.one()
        self.loom("pick", "auth/01", role="implementer", agent="old-brief")
        self.assertEqual(self.state("auth/01")["claim"]["agent"], "old-brief")


class CollectTests(NoteTestCase):
    def test_done_with_commits_goes_to_verification_with_a_handover_record(self):
        self.one()
        self.work("auth/01", {"src/login_form.py": "x = 1\n"},
                  note="DONE\n\n## Summary\nbuilt it\n\n## Acceptance criteria → evidence\n- Login form works: test_login")
        out = self.loom("collect", "auth/01")
        self.assertIn("auth/01", out)
        st = self.state("auth/01")
        self.assertEqual(st["state"], "AWAITING_VERIFICATION")
        self.assertIsNone(st["claim"])
        ho = (self.repo / st["last_handover"]).read_text()
        self.assertIn("built it", ho)
        self.assertIn("Committed vs", ho)
        self.assertFalse((self.wt("auth/01") / ".weave/handover.md").exists())
        self.assertEqual(st["criteria"][0]["done"], True)   # the note cites it

    def test_done_but_uncommitted_is_paused_in_plain_words(self):
        self.one()
        self.work("auth/01", {"src/login_form.py": "x = 1\n"}, commit=False)
        out = self.loom("collect", "auth/01")
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")
        self.assertIn("not committed", out)

    def test_an_uncommitted_change_to_a_tracked_file_is_named_in_full(self):
        for name in ("alpha.py", "beta.py"):
            (self.repo / name).write_text("x = 1\n")
        sh("git add alpha.py beta.py && git commit -qm two", self.repo)
        self.one(owns="*.py")
        self.work("auth/01", {"alpha.py": "x = 2\n", "beta.py": "x = 2\n"}, commit=False)
        self.assertIn("2 changed file(s) were not committed (alpha.py, beta.py)", self.loom("collect", "auth/01"))

    def test_new_files_outside_owns_such_as_caches_do_not_block_done(self):
        self.one()
        wt = self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        (wt / "src/__pycache__").mkdir()
        (wt / "src/__pycache__/login_form.pyc").write_text("x")
        self.loom("collect", "auth/01")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")

    def test_done_with_no_commits_is_paused(self):
        self.one()
        self.work("auth/01")
        self.assertIn("no commits", self.loom("collect", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")

    def test_not_done_is_a_checkpoint_and_pauses(self):
        self.one()
        self.work("auth/01", {"src/login_form.py": "x = 1\n"},
                  note="NOT DONE\n\n## Done\nhalf\n## Now\n## Next\nfinish\n## Problems\n")
        self.loom("collect", "auth/01")
        st = self.state("auth/01")
        self.assertEqual(st["state"], "PAUSED")
        self.assertIn("finish", (self.repo / st["last_checkpoint"]).read_text())
        # the next brief resumes from that Checkpoint
        self.assertIn(st["last_checkpoint"].split("/")[-1], self.loom("shuttle", "auth/01"))

    def test_in_progress_records_nothing_but_shows_the_status(self):
        self.one()
        self.work("auth/01", note="IN PROGRESS: 2/5 contract items green")
        out = self.loom("collect", "auth/01")
        self.assertIn("2/5 contract items green", out)
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")
        self.assertIn("2/5 contract items green", self.loom("pattern"))
        self.assertEqual(self.state("auth/01")["note"]["status"], "IN PROGRESS: 2/5 contract items green")

    def test_test_author_done_sets_tests_by_and_readies_the_ticket(self):
        self.one(risk="high")
        self.work("auth/01", {"tests/test_login_form.py": "def test_x(): assert False\n"})
        self.loom("collect", "auth/01")
        st = self.state("auth/01")
        self.assertEqual(st["state"], "READY")
        self.assertTrue(st["tests_by"])

    def test_workers_may_not_collect(self):
        self.one()
        self.loom("collect", "auth/01", role="implementer", ok=False)


class StaleTests(NoteTestCase):
    def test_a_loom_claim_goes_stale_only_after_the_session_timeout(self):
        self.set_config("stale_minutes = 30", "stale_minutes = 0")   # heartbeat rule must not apply
        self.one()
        self.assertTrue(self.state("auth/01")["claim_live"])
        self.set_config("session_timeout = 240", "session_timeout = 0")
        out = self.loom("rethread")
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")
        self.assertIn("auth/01", out)

    def test_rethread_collects_a_finished_note(self):
        self.one()
        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("rethread")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")


class ReviewAndProofNoteTests(NoteTestCase):
    def ready_for_review(self):
        self.one()
        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")

    def test_reviewer_brief_asks_for_a_review_note_and_collect_records_the_verdict(self):
        self.ready_for_review()
        rb = self.loom("inspect", "auth/01", "--brief")
        self.assertIn(".weave/review.md", rb)
        self.assertNotIn("WEAVE_ROLE", rb)
        self.work("auth/01", note="## Findings\nnone\n\nVERDICT: pass", name="review.md")
        out = self.loom("collect", "auth/01")
        self.assertIn("VERIFIED", out)
        self.assertEqual(self.state("auth/01")["state"], "VERIFIED")

    def test_a_failing_verdict_is_recorded_not_verified(self):
        self.ready_for_review()
        self.loom("inspect", "auth/01", "--brief")
        self.work("auth/01", note="- src/x.py:1 wrong\n\nVERDICT: fail", name="review.md")
        self.loom("collect", "auth/01")
        st = self.state("auth/01")
        self.assertEqual(st["state"], "AWAITING_VERIFICATION")
        self.assertEqual(st["rounds"][-1]["review"]["verdict"], "fail")


HC = """printf "%s\\n" "$*" >> '{calls}'
case "$1" in
  run) echo '{{"address":"t4","state":"live"}}' ;;
  wait) echo '{{"ended":true,"reason":"status","status":"idle","terminal":"t4"}}' ;;
  send) echo '{{"started":true}}' ;;
  get) cat '{state}' ;;
esac
exit 0"""

PROFILES = """
[harness.claude-code]
models = { standard = "sonnet" }
context = 1000000
roles = ["reviewer"]

[harness.codex]
models = { standard = "sol" }
context = 272000

[harness.hermes]
models = { standard = "hermes-4" }
context = 200000
"""


class HostTestCase(NoteTestCase):
    """A repo with three Harnesses and fake Host CLIs on PATH (no real Host, no network)."""

    def setUp(self):
        super().setUp()
        self.bin = bin_of(self.env)
        fake_bin(self.bin, "claude")
        fake_bin(self.bin, "codex")
        fake_bin(self.bin, "hermes")
        self.env["CLAUDECODE"] = "1"
        p = self.repo / ".orchestrator" / "config.toml"
        p.write_text(re.sub(r"(?ms)^# Harness profiles.*", "", p.read_text()) + PROFILES)
        self.calls = self.base / "calls"
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")

    def waiting(self, *ids, timeout="30"):
        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", WEAVE_WAIT_POLL="0.2")
        return subprocess.Popen([sys.executable, str(LOOM), "wait", *ids, "--timeout", timeout], cwd=self.repo,
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")

    def session(self):
        return json.loads(next((self.repo / ".orchestrator/features/auth/sessions").glob("01-*.json")).read_text())


class WaitTests(HostTestCase):
    def herdr(self, state: dict):
        self.state_file = self.base / "hc-state.json"
        self.state_file.write_text(json.dumps(state))
        fake_bin(self.bin, "hc", HC.format(calls=self.calls, state=self.state_file))
        self.env["WEAVE_HOSTS"] = "herdr"
        out = self.loom("shuttle", "auth/01")
        self.assertIn("in herdr · codex · sol", out)
        self.assertTrue(wait_for(lambda: self.calls.exists() and "send " in self.calls.read_text()))

    def test_wait_collects_a_finished_note_itself(self):
        self.herdr({"state": "live", "status": {"app": "codex", "state": "working"}, "turn": 1, "exit_code": None})
        w = self.waiting("auth/01")
        time.sleep(0.6)
        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        out = w.communicate(timeout=30)[0]
        self.assertIn("auth/01 is done", out)
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")

    def test_a_session_that_stopped_at_its_prompt_wakes_but_is_not_paused(self):
        self.herdr({"state": "live", "status": {"app": "codex", "state": "working"}, "turn": 1, "exit_code": None})
        self.work("auth/01", note="IN PROGRESS: 1/1 red")
        w = self.waiting("auth/01")
        time.sleep(0.6)
        self.state_file.write_text(json.dumps({"state": "live", "status": {"app": "codex", "state": "idle"}, "turn": 2, "exit_code": None}))
        out = w.communicate(timeout=30)[0]
        self.assertIn("stopped", out)
        self.assertIn("IN PROGRESS: 1/1 red", out)
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")

    def test_a_session_that_exited_without_a_note_is_paused(self):
        self.herdr({"state": "live", "status": {"app": "codex", "state": "working"}, "turn": 1, "exit_code": None})
        w = self.waiting("auth/01")
        time.sleep(0.6)
        self.state_file.write_text(json.dumps({"state": "finished", "status": None, "turn": 1, "exit_code": 0}))
        out = w.communicate(timeout=30)[0]
        self.assertIn("ended without a final note", out)
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")

    def test_bind_closes_the_tickets_herdr_terminals(self):
        self.herdr({"state": "live", "status": {"app": "codex", "state": "idle"}, "turn": 1, "exit_code": None})
        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.loom("bind", "auth/01")
        log = self.calls.read_text()
        self.assertIn("kill proj-auth-01-imp", log)
        self.assertIn("rm proj-auth-01-imp", log)
        self.assertLess(log.index("kill proj-auth-01-imp"), log.index("rm proj-auth-01-imp"))


class OrcaTests(HostTestCase):
    def orca(self, worker_start_rc=0):
        wt = slash(os.path.realpath(self.base)) + "/proj.weave/auth-01"
        fake_bin(self.bin, "orca", f"""printf "%s\\n" "$*" >> '{self.calls}'
case "$1 $2" in
  "status --json") echo '{{"result":{{"app":{{"running":true}}}}}}' ;;
  "agent installed") echo '{{"result":{{"agents":[{{"id":"codex"}},{{"id":"claude"}}]}}}}' ;;
  "worktree ps") echo '{{"result":{{"worktrees":[{{"path":"{wt}"}}]}}}}' ;;
  "orchestration worker-start") [ "{worker_start_rc}" = 0 ] || {{ echo "error: orchestration_disabled: off" >&2; exit 1; }}
     echo '{{"ok":true,"result":{{"dispatch":{{"id":"dsp_1"}},"status":"ready"}}}}' ;;
  "agent launch") echo '{{"ok":true,"result":{{}}}}' ;;
esac
exit 0""")
        self.env.update(WEAVE_HOSTS="orca", ORCA_TERMINAL_HANDLE="term_lead")
        self.set_config("[git]", "[host.orca]\nallowed = true\n\n[git]")

    def test_inside_orca_dispatch_is_a_supervised_worker_in_weaves_worktree(self):
        self.orca()
        out = self.loom("shuttle", "auth/01")
        self.assertIn("in Orca · codex · sol", out)
        log = self.calls.read_text()
        wt = os.path.realpath(self.wt("auth/01"))
        self.assertIn("orchestration worker-start --spec-file ", log)
        self.assertIn(f"--worktree path:{wt} --agent codex --model sol", log)
        self.assertNotIn("agent launch", log)
        self.assertEqual(self.session()["ref"], "dsp_1")

    def test_an_orca_chat_session_also_starts_orchestration_workers(self):
        self.orca()
        del self.env["ORCA_TERMINAL_HANDLE"]   # an agent Orca runs as a chat has a session id instead (trial)
        self.env["ORCA_AGENT_SESSION_ID"] = "5dc35da7"
        self.loom("shuttle", "auth/01")
        self.assertIn("orchestration worker-start --spec-file ", self.calls.read_text())

    def test_worker_show_says_ended_or_waiting(self):
        import harness as H
        show = self.base / "show.json"
        fake_bin(self.bin, "orca", f"cat '{show}'")
        real = {"ok": True, "result": {"dispatchId": "ctx_4b", "state": "succeeded", "stage": "settled",
                                       "liveness": "live", "activity": "idle", "waitingOnHuman": "unknown"}}  # trial
        show.write_text(json.dumps(real))
        env = dict(os.environ, PATH=self.env["PATH"])
        probe = [sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import harness; "
                 "print(harness.session_state('orca', 'ctx_4b', 'worker')[0])", str(LOOM.parent)]
        self.assertEqual(subprocess.run(probe, env=env, capture_output=True, encoding="utf-8").stdout.strip(), "ended")
        real["result"].update(state="running", stage="working", waitingOnHuman="yes")
        show.write_text(json.dumps(real))
        self.assertEqual(subprocess.run(probe, env=env, capture_output=True, encoding="utf-8").stdout.strip(), "stopped")

    def test_a_refused_worker_start_falls_back_to_agent_launch(self):
        self.orca(worker_start_rc=1)
        out = self.loom("shuttle", "auth/01")
        self.assertIn("in Orca", out)
        self.assertIn("agent launch --agent codex", self.calls.read_text())


class HermesKanbanTests(HostTestCase):
    def test_hermes_tickets_go_to_the_kanban_board_in_weaves_worktree(self):
        status = self.base / "kanban-status"
        status.write_text("running")
        fake_bin(self.bin, "hermes", f"""printf "%s\\n" "$*" >> '{self.calls}'
case "$1 $2" in
  "gateway status") echo "Gateway is running (PID: 1)" ;;
  "kanban create") echo '{{"id":"t_9","status":"ready"}}' ;;
  "kanban show") echo '{{"task":{{"id":"t_9","status":"'"$(cat '{status}')"'"}},"runs":[]}}' ;;
esac
exit 0""")
        self.env["WEAVE_HOSTS"] = "hermes"
        p = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*"))
        p.write_text(p.read_text().replace("**Tier:** standard", "**Tier:** standard\n\n**Harness:** hermes"))
        out = self.loom("shuttle", "auth/01")
        self.assertIn("in Hermes kanban · hermes · hermes-4", out)
        log = self.calls.read_text()
        wt = os.path.realpath(self.wt("auth/01"))
        self.assertIn("kanban create proj — auth/01 — Implementer --body-file ", log)
        self.assertIn(f"--assignee default --workspace dir:{wt} --model hermes-4 "
                      f"--idempotency-key weave-implementer-auth-01-d1 --json", log)
        self.assertEqual(self.session()["ref"], "t_9")
        w = self.waiting("auth/01")
        time.sleep(0.6)
        status.write_text("done")   # the board says done, but the worker wrote no note
        out = w.communicate(timeout=30)[0]
        self.assertIn("ended without a final note", out)
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")

    def test_kanban_is_only_for_the_hermes_harness(self):
        fake_bin(self.bin, "hermes", 'echo "Gateway is running"; exit 0')
        self.env["WEAVE_HOSTS"] = "hermes"
        self.assertIn("Paste into: codex", self.loom("shuttle", "auth/01"))


class T3Tests(HostTestCase):
    def test_wait_reads_the_t3_threads_state(self):
        status = self.base / "t3-status"
        status.write_text("running")
        fake_bin(self.bin, "t3", f"""printf "%s\\n" "$*" >> '{self.calls}'
case "$1 $2" in
  "thread start") cat > /dev/null; echo '{{"threadId":"th_7","runId":"r1"}}' ;;
  "thread show") echo '{{"thread":{{"threadId":"th_7","status":"'"$(cat '{status}')"'","pendingRequestCount":0}}}}' ;;
esac
exit 0""")
        self.env["WEAVE_HOSTS"] = "t3"
        self.loom("shuttle", "auth/01")
        self.assertEqual(self.session()["ref"], "th_7")
        self.work("auth/01", note="IN PROGRESS: writing tests")
        w = self.waiting("auth/01")
        time.sleep(0.6)
        status.write_text("idle")
        out = w.communicate(timeout=30)[0]
        self.assertIn("stopped", out)
        self.assertIn("thread show th_7 --json", self.calls.read_text())


class RoleFileTests(unittest.TestCase):
    """The note rules in each role file agree with what collect parses."""

    def test_role_files_name_their_note_and_the_lines_collect_reads(self):
        sys.path.insert(0, str(LOOM.parent))
        import loom as L
        ref = LOOM.parent.parent / "reference"
        for role, note in L.NOTES.items():
            text = (ref / f"{role}.md").read_text()
            self.assertIn(f".weave/{note}", text, role)
            self.assertNotIn("<prefix>", text, role)
            for word in L.NOTE_WORDS[note]:
                self.assertIn(word, text, (role, word))


if __name__ == "__main__":
    unittest.main()
