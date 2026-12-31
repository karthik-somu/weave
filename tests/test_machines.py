"""v0.21: Machines through herdr, and where a Ticket runs (ADR-0023). Run: python3 -m unittest discover -s tests

A fake `hc` with Machines and a fake `ssh` (tests/fake_hc.py); git really pushes to and fetches from a bare clone in a
local folder that plays the worker's home. Nothing here shows that a real second computer behaves this way."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import bin_of, git_ssh, shell_path, slash, system, told_by_sh
from test_loom import L, LOOM, LoomTestCase, sh
from test_harness import fake_bin, wait_for

import harness as H  # noqa: E402  (test_loom put the scripts folder on sys.path)
import machines as MA  # noqa: E402
import runtime  # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_hc.py"
MINI = '''
    [machine.mini]
    cap = 3
    harnesses = ["codex", "claude-code"]
'''


class PlaceTests(unittest.TestCase):
    """The placement rule alone: pin, then [placement], then each default row."""

    def setUp(self):
        patch = mock.patch.object(system, "WINDOWS", False)     # a main computer that isn't a PC
        patch.start()
        self.addCleanup(patch.stop)
        self.ms = MA.load({"machine": {"mini": {"labels": ["computer-use"]}, "tower": {"labels": ["gpu"]}}})
        self.no: dict[str, str] = {}
        self.harness = {"main": "claude-code", "mini": "codex", "tower": "codex"}
        self.cannot: set[str] = set()

    def place(self, role="implementer", needs=(), pin="", rules=None, **kw):
        def choose(m, screen):
            p = None if m.name in self.cannot else H.Profile(self.harness[m.name])
            return H.Choice(p, "x", ["nothing fits"])
        return MA.place(self.ms, rules or {}, role, list(needs), pin, lambda m, s: self.no.get(m.name, ""), choose, **kw)

    def at(self, *a, **kw):
        p = self.place(*a, **kw)
        return p.machine.name if p.machine else None

    def test_no_machine_tables_means_no_machines(self):
        self.assertEqual(MA.load({}), {})
        self.assertEqual(MA.load({"machines": {"screenshots": 3}}), {})

    def test_a_pin_beats_a_rule_and_a_rule_beats_the_defaults(self):
        self.assertEqual(self.at(), "mini")
        self.assertEqual(self.at(rules={"implementer": "tower"}), "tower")
        self.assertEqual(self.at(rules={"implementer": "tower"}, pin="main"), "main")
        self.assertEqual(self.place(pin="mini").text(), "mini (pinned)")
        self.assertIn("no [machine.nas]", self.place(pin="nas").text())

    def test_a_needs_rule_comes_before_the_role(self):
        rules = {"needs": {"gpu": "tower"}, "implementer": "main"}
        self.assertEqual(self.at(needs=["gpu"], rules=rules), "tower")
        self.assertEqual(self.at(rules=rules), "main")

    def test_headless_work_goes_to_a_free_worker_else_main_at_once(self):
        for role in ("implementer", "test-author", "reviewer"):
            self.assertEqual(self.at(role), "mini", role)
        self.no = {"mini": "mini is at its cap (2)", "tower": "tower needs a login"}
        p = self.place()
        self.assertEqual((p.machine.name, p.skipped), ("main", ["mini is at its cap (2)", "tower needs a login"]))
        self.no["main"] = "main is at its cap (2)"
        self.assertIn("waits: main is at its cap", self.place().text().replace("mini is at its cap (2); tower needs a login; ", ""))

    def test_workers_as_a_rule_waits_instead_of_falling_back(self):
        self.no = {"mini": "busy", "tower": "busy"}
        self.assertIsNone(self.at(rules={"implementer": "workers"}))

    def test_provers_and_you_look_run_on_main_or_wait(self):
        self.assertEqual(self.at("prover"), "main")
        self.assertEqual(self.at(needs=["you-look"]), "main")
        self.assertEqual(self.at("reviewer", needs=["you-look"]), "mini")   # only the work itself is watched
        self.no = {"main": "main is at its cap (2)"}
        self.assertIsNone(self.at("prover"))
        self.assertIsNone(self.at(needs=["you-look"]))

    def test_computer_use_goes_only_to_a_labelled_machine(self):
        self.assertEqual(self.at(needs=["computer-use", "you-look"]), "mini")
        self.assertEqual(self.at("reviewer", needs=["computer-use"], last="tower"), "tower")
        self.no = {"mini": "mini's screen is in use by auth/05"}
        self.assertIn("in use by auth/05", self.place(needs=["computer-use"]).text())
        self.assertIsNone(self.at(needs=["computer-use"]))
        self.assertIsNone(self.at(needs=["computer-use"], pin="main"))   # not even a pin takes your screen
        self.ms["main"].labels.add("computer-use")
        for name, want in (("mac", "main"), ("windows", None), ("linux", None)):       # ADR-0041: no Harness has it there
            with mock.patch.object(system, "NAME", name):
                self.assertEqual(self.at(needs=["computer-use"]), want, name)

    def test_a_need_nobody_is_labelled_for_waits(self):
        self.assertEqual(self.at(needs=["gpu"]), "tower")
        self.assertIsNone(self.at(needs=["windows"]))

    def test_a_reviewer_gets_another_harness_even_if_that_means_main(self):
        self.assertEqual(self.at("reviewer", avoid="codex"), "main")
        self.no = {"main": "main is at its cap (2)"}
        self.assertEqual(self.at("reviewer", avoid="codex"), "mini")   # never blocks, as before

    def test_a_ticket_resumes_where_it_ran(self):
        self.assertEqual(self.at(last="tower"), "tower")


class HcShapeTests(unittest.TestCase):
    """One test per assumption about hc's output (docs/proposals/machines-trial.md)."""

    def test_machine_ls(self):
        ls = MA.parse_lines(json.dumps({"machines": [
            {"name": "mini", "state": "connected", "target": "me@mini"},
            {"name": "nas", "state": "needs_login", "target": "nas"},
            {"name": "fly", "state": "connected", "via": True, "target": "fly ssh console -C"},
            {"name": "far", "state": "unreachable", "target": "far", "why": "timed out"}]}))
        m = lambda n: MA.Machine(n, hc=n)  # noqa: E731
        self.assertEqual(MA.offline(m("mini"), ls), "")
        self.assertIn("hc machine login nas", MA.offline(m("nas"), ls))
        self.assertIn("far is unreachable (timed out)", MA.offline(m("far"), ls))
        self.assertIn("hc machine add", MA.offline(m("gone"), ls))
        self.assertIn("herdr isn't running", MA.offline(m("mini"), None))
        self.assertEqual((MA.ssh_target(m("mini"), ls), MA.ssh_target(m("fly"), ls)), ("me@mini", ""))
        self.assertEqual(MA.ssh_target(MA.Machine("fly", hc="fly", ssh="me@fly:2222"), ls), "me@fly:2222")
        self.assertEqual(MA.ssh_target(MA.Machine("x", hc="x", ssh="-oProxyCommand=evil"), ls), "")
        self.assertEqual(MA.parse_lines("nonsense"), {})

    def test_a_worker_that_cant_be_asked_is_unreachable_not_ended(self):
        m, up = MA.Machine("mini", hc="mini"), {"mini": MA.Line("connected", "mini")}
        def get(out="", err="", code=0):
            r = mock.Mock(returncode=code, stdout=out.encode(), stderr=err.encode())
            with mock.patch.object(MA, "hc", return_value=r):
                return MA.session_state(m, "mini/t1", up)
        err = lambda k: json.dumps({"error": {"kind": k, "message": "m", "hint": ""}})  # noqa: E731
        self.assertEqual(MA.session_state(m, "mini/t1", {"mini": MA.Line("unreachable")})[0], "unreachable")
        self.assertEqual(get(err=err("unavailable"), code=5)[0], "unreachable")
        self.assertEqual(get(err="garbage", code=1)[0], "unreachable")
        self.assertEqual(get(out='{"state": "lost"}')[0], "unreachable")
        self.assertEqual(get(err=err("not_found"), code=3)[0], "ended")
        self.assertEqual(get(out='{"state": "finished", "exit_code": 0}')[0], "ended")
        self.assertEqual(get(out='{"state": "live", "status": {"state": "working"}}')[0], "working")
        st, why = get(out='{"state": "live", "status": {"state": "blocked"}}')
        self.assertEqual((st, "waiting at its prompt on mini" in why), ("stopped", True))

    def test_addresses_and_urls(self):
        m = MA.Machine("mini", hc="mini")
        self.assertEqual(MA.parse_address('{"address": "mini/t7"}', m), "mini/t7")
        self.assertEqual(MA.parse_address('{"address": "t7"}', m), "mini/t7")
        self.assertEqual(MA.git_url("me@mini:2222", ".weave/clones/x"), "ssh://me@mini:2222/~/.weave/clones/x")

    def test_shots_are_plain_names(self):
        note = "see `.weave/evidence/a.png`, .weave/evidence/b-2.JPG and .weave/evidence/../../x.png .weave/evidence/a.png"
        self.assertEqual(MA.shots(note), ["a.png", "b-2.JPG"])

    def test_computer_use_flags_and_never_a_bypass(self):
        self.assertEqual(H.computer_args("codex", False), ["--disable", "computer_use"])
        self.assertEqual(H.computer_args("codex", True), ["--enable", "computer_use"])
        for name in H.KNOWN:
            argv = H.agent_argv(H.Profile(name, model_flag="-m"), name, "x", H.remote_args(name) + H.computer_args(name, True))
            self.assertNotRegex(" ".join(argv), r"dangerous|bypass|yolo|approve|auto|full-access|--permission")


class Case(LoomTestCase):
    machines = MINI

    def setUp(self):
        super().setUp()
        self.repo = Path(os.path.realpath(self.repo))
        self.base = Path(os.path.realpath(self.base))
        self.bin = bin_of(self.env)
        self.hc = self.base / "hc"
        self.home = self.hc / "homes" / "mini"
        self.home.mkdir(parents=True)
        (self.home / ".profile").write_text(f'export PATH="{shell_path(self.bin)}:$PATH"\n')
        self.env.update(FAKE_HC=str(self.hc), CLAUDECODE="1", WEAVE_WAIT_POLL="0.2")
        for name in ("hc", "ssh"):
            fake_bin(self.bin, name, f'exec "{sys.executable}" -X utf8 "{FAKE}" {name} "$@"')
        self.env.update(git_ssh(self.bin))
        for name in ("claude", "codex"):
            fake_bin(self.bin, name, f"echo {name} 1.0")
        self.line("connected")
        self.config(self.machines)

    def line(self, state, name="mini", **more):
        p = self.hc / "machines.json"
        d = json.loads(p.read_text()) if p.exists() else {}
        d[name] = {"state": state, "target": f"me@{name}", **more}
        p.write_text(json.dumps(d))

    def config(self, text):
        p = self.repo / ".orchestrator" / "config.toml"
        p.write_text(re.sub(r"(?ms)^# Agent profiles.*", "", p.read_text()) + textwrap.dedent('''
            [harness.claude-code]
            models = { deep = "opus", standard = "sonnet", fast = "haiku" }
            context = 1000000

            [harness.codex]
            models = { deep = "gpt-6.3-astra", standard = "sol" }
            context = 272000
            ''') + textwrap.dedent(text))

    def calls(self):
        p = self.hc / "calls.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def field(self, tid, text):
        f, n = tid.split("/")
        p = next((self.repo / f".orchestrator/features/{f}/issues").glob(f"{n}-*.md"))
        p.write_text(p.read_text().replace("**Size:**", f"{text}\n\n**Size:**", 1))
        return p

    def evidence(self, tid, needs="computer-use"):
        p = self.field(tid, f"**Needs:** {needs}")
        t = re.sub(r"\*\*Verify:\*\*\n- .*\n", "**Verify:** evidence\n", p.read_text())
        p.write_text(re.sub(r"\*\*Owns:\*\*.*\n\n", "", t))

    def plan(self, n=1):
        for i in range(1, n + 1):
            self.ticket("auth", i, ["Login form", "Cookie", "Logout", "Reset", "Audit"][i - 1])

    def rwt(self, tid):
        f, n = tid.split("/")
        return next((self.home / ".weave/worktrees").glob(f"*/{f}-{n}"))

    def terms(self):
        p = self.hc / "terms.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def set_term(self, ref, **kw):
        d = self.terms()
        d[ref].update(kw)
        (self.hc / "terms.json").write_text(json.dumps(d))

    def work(self, tid, files, note="DONE\n\n## Summary\nok\n"):
        wt = self.rwt(tid)
        for rel, text in files.items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_text(text)
        if files:
            sh("git add -A && git commit -qm work", wt)
        if note:
            (wt / ".weave/handover.md").write_text(note)

    def session(self, tid, role="implementer"):
        f, n = tid.split("/")
        d = self.repo / ".orchestrator/features" / f / "sessions"
        return next(s for s in (json.loads(x.read_text()) for x in d.glob(f"{n}-*.json")) if s["role"] == role)


class DispatchTests(Case):
    def test_a_headless_ticket_there_and_back(self):
        self.plan()
        out = self.loom("thread", "auth", "--approve")
        self.assertIn("mini (headless, default)", out)
        out = self.loom("shuttle", "auth/01")
        self.assertRegex(out, r"Launched implementer .* in herdr on mini · \S+ · \S+ \(headless, default\)\. Terminal: mini/t1")
        rwt = self.rwt("auth/01")
        self.assertEqual(sh("git rev-parse --abbrev-ref HEAD", rwt).strip(), "weave/auth-01")
        self.assertTrue(wait_for(lambda: (self.hc / "sent-mini-t1.txt").exists()))
        brief = (self.hc / "sent-mini-t1.txt").read_text()
        # every path in the brief exists there; none points at this machine
        self.assertNotIn(slash(self.repo), brief)
        self.assertNotIn(slash(LOOM.parent.parent), brief)
        named = re.findall(rf"{re.escape(told_by_sh(rwt))}/\.weave/brief/([^\s,;)]+)", brief)
        self.assertGreaterEqual(len(named), 3)
        for p in named:
            self.assertTrue((rwt / ".weave/brief" / p).exists(), p)
        self.assertIn("You are on mini, another computer", brief)
        self.assertEqual(sh("git status --porcelain", rwt), "")
        s = self.state("auth/01")
        self.assertEqual(s["claim"]["machine"], "mini")
        self.assertTrue(s["ran_on"]["implementer"].startswith("mini · "))
        self.assertIn("mini · herdr", (self.repo / ".orchestrator/STATUS.md").read_text())
        self.assertIn("still working", self.loom("collect", "auth/01"))

        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        out = self.loom("wait", "auth/01", "--timeout", "20")
        self.assertIn("auth/01 is done (1 commit(s))", out)
        self.assertTrue((self.wt("auth/01") / "src/login_form.py").exists())   # the checks run here
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01"))

        # the Reviewer: another Harness; on mini too, in its own terminal
        out = self.loom("inspect", "auth/01", "--brief")
        built, rev = self.session("auth/01"), self.session("auth/01", "reviewer")
        self.assertNotEqual(built["harness"], rev["harness"])
        self.assertEqual(rev["machine"], "mini")
        (rwt / ".weave/review.md").write_text("fine\n\nVERDICT: pass\n")
        self.assertIn("VERIFIED", self.loom("wait", "auth/01", "--timeout", "20"))
        self.assertEqual(len(self.terms()), 2)

        out = self.loom("bind", "auth/01")
        self.assertIn("mini: closed 2 terminal(s) and removed its worktree", out)
        self.assertEqual(self.terms(), {})
        self.assertFalse(rwt.exists())
        self.assertEqual(len(list((self.home / ".weave/clones").iterdir())), 1)   # the clone stays
        verbs = {tuple(c[:2]) for c in self.calls() if c[0] == "machine"}
        self.assertEqual(verbs, {("machine", "ls")})   # never add, login or update

    def test_coding_sessions_start_without_computer_use_tools(self):
        self.plan()
        self.field("auth/01", "**Harness:** codex")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.assertEqual(self.terms()["mini/t1"]["argv"], ["codex", "--no-daemon", "--disable", "computer_use", "-m", "sol"])

    def test_rework_goes_back_to_the_same_worktree_and_a_rebase_there_is_kept(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.loom("darn", "auth/01", "--note", "-", stdin="fix x")
        self.loom("shuttle", "auth/01")
        wt = self.rwt("auth/01")
        self.assertFalse((wt / ".weave/handover.md").exists())   # last round's note is gone there too
        brief = (self.hc / "terms.json").read_text()
        self.assertIn("mini/t2", brief)
        sh("git commit -q --amend -m 'rewritten' && echo 'x = 2' > src/login_form.py && git commit -qam more", wt)
        (wt / ".weave/handover.md").write_text("DONE\n")
        self.assertIn("is done (2 commit(s))", self.loom("collect", "auth/01"))
        self.assertIn("rewritten", sh("git log --format=%s", self.wt("auth/01")))
        self.assertTrue(sh("git rev-parse refs/weave/was/weave/auth-01", self.wt("auth/01")).strip())

    def test_a_prover_goes_there_only_by_your_rule_and_its_commits_come_back(self):
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text() + '\n[placement]\nprover = "mini"\n')
        self.plan()
        self.field("auth/01", "**Proof:**\n- `test -f tests/test_login_form.py -a -f src/login_form.py`")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.assertIn("your rule: prover", self.loom("inspect", "auth/01", "--proof", "--brief"))
        self.work("auth/01", {"tests/test_login_form.py": "t\n"}, note="")
        (self.rwt("auth/01") / ".weave/proof.md").write_text("ok\nPROOF: pass\n")
        out = self.loom("wait", "auth/01", "--timeout", "20")
        self.assertIn("✓ proof: test -f tests/test_login_form.py -a -f", out)
        self.assertIn("needs Reviewer", out)
        self.assertEqual(self.loom("collect", "auth/01").strip(), "nothing to collect")

    def test_done_with_uncommitted_files_there_is_paused(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        (self.rwt("auth/01") / "src/login_form.py").write_text("x = 2\n")
        self.assertIn("1 changed file(s) were not committed (src/login_form.py)", self.loom("collect", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")

    def test_when_it_cant_start_there_the_ticket_is_as_it_was(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        (self.hc / "run-fails").write_text("")
        self.assertIn("didn't start on mini", self.loom("shuttle", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "READY")
        self.assertIsNone(self.state("auth/01")["claim"])
        (self.hc / "run-fails").unlink()
        self.assertIn("Launched", self.loom("shuttle", "auth/01"))

    def test_nothing_untracked_goes_without_copy(self):
        (self.repo / ".gitignore").write_text(".env*\n")
        (self.repo / ".worktreeinclude").write_text(".env\n")
        sh("git add .gitignore .worktreeinclude && git commit -qm inc", self.repo)
        (self.repo / ".env").write_text("TOKEN=supersecretvalue123\n")
        (self.repo / ".env.test").write_text("A=1\n")
        self.plan()
        self.field("auth/01", "**Why:** it uses supersecretvalue123")
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertIn(".worktreeinclude's files aren't sent to mini", out)
        rwt = self.rwt("auth/01")
        self.assertEqual([p.name for p in rwt.glob(".env*")], [])
        everything = b"".join(p.read_bytes() for p in self.home.rglob("*") if p.is_file())
        self.assertNotIn(b"supersecretvalue123", everything)   # weave's own brief files go redacted

    def test_copy_sends_just_what_you_list_and_only_if_git_ignores_it(self):
        (self.repo / ".gitignore").write_text(".env*\n")
        sh("git add .gitignore && git commit -qm inc", self.repo)
        (self.repo / ".env").write_text("TOKEN=abc\n")
        (self.repo / ".env.test").write_text("A=1\n")
        (self.repo / "notes.txt").write_text("mine\n")
        self.set_config("cap = 3", 'cap = 3\ncopy = [".env.test"]')
        self.plan()
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertIn("sent .env.test to mini", out)
        self.assertNotIn("A=1", out)
        self.assertEqual([p.name for p in self.rwt("auth/01").glob(".env*")], [".env.test"])
        for bad, why in (("notes.txt", "git doesn't ignore"), ("../x", "inside the repo")):
            self.set_config(next(l for l in (self.repo / ".orchestrator/config.toml").read_text().splitlines()
                                 if l.startswith("copy")), f'copy = ["{bad}"]')
            self.assertIn(why, self.loom("shuttle", "auth/01", "--force", ok=False))

    def test_setup_scripts_run_there_with_their_own_compose_project_and_ports(self):
        (self.repo / "compose.yml").write_text('services:\n  db:\n    image: x\n    ports: ["${WEAVE_PORT_5432:-5432}:5432"]\n')
        (self.repo / ".gitignore").write_text("out.txt\n")
        (self.repo / "t3.json").write_text(json.dumps({"scripts": [{"name": "s", "runOnWorktreeCreate": True,
            "command": "echo $COMPOSE_PROJECT_NAME $WEAVE_PORT_5432 >> out.txt"}]}))
        sh("git add -A . ':!.orchestrator' && git commit -qm compose", self.repo)
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.assertEqual((self.rwt("auth/01") / "out.txt").read_text(), "proj-auth-01 5432\n")
        argv = self.terms()["mini/t1"]["argv"]
        self.assertEqual(argv[:3], ["env", "-u", "ANTHROPIC_API_KEY"])     # nothing there may bill a key (v0.32)
        i = argv.index("COMPOSE_PROJECT_NAME=proj-auth-01")
        self.assertEqual(argv[i + 1], "WEAVE_PORT_5432=5432")
        slots = json.loads((self.repo / ".orchestrator/runtime.json").read_text())
        self.assertEqual(slots["machines"]["mini"]["slots"], {"proj-auth-01": 0})

    def test_stacks_clash_only_on_one_machine(self):
        (self.repo / "compose.yml").write_text('services:\n  db:\n    image: x\n    ports: ["5432:5432"]\n')
        sh("git add compose.yml && git commit -qm c", self.repo)
        self.plan(2)
        self.loom("thread", "auth", "--approve")
        self.assertEqual(self.loom("shuttle", "--frontier").count("\tmini ("), 1)   # both would go to mini: one waits
        fake_bin(self.bin, "docker", "echo '[]'")
        self.set_config("cap = 3", "cap = 1")
        out = self.loom("shuttle", "--frontier")
        self.assertIn("mini (headless", out)
        self.assertIn("main (headless", out)

    def test_a_via_machine_takes_no_work(self):
        self.line("connected", via=True, target="fly ssh console")
        self.plan()
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertIn("no SSH target for git", out)
        self.assertEqual(self.state("auth/01")["claim"]["machine"], "main")

    def test_a_paused_weave_starts_nothing_there_and_tie_can_ask_for_a_checkpoint(self):
        self.plan(2)
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.assertTrue(wait_for(lambda: (self.hc / "sent-mini-t1.txt").exists()))
        out = self.loom("tie", "--checkpoint")
        self.assertIn("auth/01 implementer · mini · herdr", out)
        self.assertIn("NOT DONE", (self.hc / "sent-mini-t1.txt").read_text())
        self.assertIn("Paused since", self.loom("shuttle", "auth/02", ok=False))
        self.line("unreachable")
        self.assertIn("unreachable", self.loom("rethread", "--resume"))


class CapTests(Case):
    def test_caps_then_fallback_then_waiting(self):
        self.set_config("concurrency = 3", "concurrency = 9")
        self.set_config("cap = 3", "cap = 1")
        self.loom("limits", "--sessions", "2")
        self.plan(4)
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "--frontier")
        self.assertEqual((out.count("\tmini ("), out.count("\tmain (")), (1, 2))   # mini's cap 1, then main's 2
        self.assertIn("note: auth/04 waits: mini is at its cap (1); main is at its cap (2)", out)
        for i in (1, 2, 3):
            self.loom("shuttle", f"auth/0{i}")
        self.assertIn("waits for a Machine", self.loom("shuttle", "auth/04", ok=False))
        self.assertEqual(self.state("auth/04")["state"], "READY")
        self.assertIn("machine main · this machine · 2/2", self.loom("pattern"))

    def test_you_look_stays_here(self):
        self.plan()
        self.field("auth/01", "**Needs:** you-look")
        self.assertIn("main (you-look)", self.loom("thread", "auth", "--approve"))
        self.loom("shuttle", "auth/01")
        self.assertEqual(self.terms(), {})

    def test_offline_machines_are_skipped_in_one_sentence(self):
        self.line("needs_login")
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.assertIn("note: mini needs a login (`hc machine login mini`)", self.loom("shuttle", "auth/01"))
        self.assertEqual(self.state("auth/01")["claim"]["machine"], "main")


class UnreachableTests(Case):
    def test_a_worker_that_drops_off_is_shown_not_paused_until_session_timeout(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/login_form.py": "x\n"}, note="IN PROGRESS: 1/1")
        self.line("unreachable", why="timed out")
        env, self.env = self.env, dict(self.env)
        out = self.loom("wait", "auth/01", "--timeout", "1", ok=False)
        self.env = env
        self.assertIn("auth/01: unreachable (mini is unreachable (timed out)); its implementer may still be running", out)
        self.assertIn("no report after", out)
        self.assertIn("nothing is recorded yet", self.loom("collect", "auth/01"))
        self.loom("rethread")
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")
        self.assertIn("mini is unreachable", self.loom("pattern"))

        # back again: the same Session carries on
        self.line("connected")
        self.loom("collect", "auth/01")
        self.assertEqual(self.state("auth/01")["note"]["status"], "IN PROGRESS: 1/1")
        # gone for longer than session_timeout: paused, and what stays there is said
        self.line("unreachable")
        self.set_config("session_timeout = 240", "session_timeout = 0")
        out = self.loom("rethread")
        self.assertIn("anything its Session committed since stays there", out)
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")
        # and once it is back, the next Session there starts from those commits
        self.line("connected")
        self.set_config("session_timeout = 0", "session_timeout = 240")
        self.loom("shuttle", "auth/01")
        self.assertTrue((self.wt("auth/01") / "src/login_form.py").exists())

    def test_finished_but_unfetchable_is_not_recorded_as_no_commits(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/login_form.py": "x\n"})
        (self.bin / "ssh").write_text("#!/bin/sh\nexit 255\n")
        self.assertIn("finished on mini, and nothing is recorded yet", self.loom("collect", "auth/01"))
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")
        fake_bin(self.bin, "ssh", f'exec "{sys.executable}" -X utf8 "{FAKE}" ssh "$@"')
        self.assertIn("is done", self.loom("collect", "auth/01"))

    def test_a_prompt_waiting_there_and_a_terminal_that_is_gone(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.set_term("mini/t1", status={"state": "blocked", "kind": "permission"})
        self.assertIn("auth/01: its implementer stopped (waiting at its prompt on mini: `hc attach mini/t1`)",
                      self.loom("wait", "auth/01", "--timeout", "10"))
        (self.hc / "terms.json").write_text("{}")
        out = self.loom("wait", "auth/01", "--timeout", "10")
        self.assertIn("a Session ended without reporting", out)
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")

    def test_bind_remembers_a_worker_it_couldnt_clean_up(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.line("unreachable")
        self.assertIn("mini: not cleaned up yet", self.loom("bind", "auth/01"))
        rwt = self.rwt("auth/01")
        self.assertIn("still to clean up on mini", self.loom("rethread"))
        self.line("connected")
        self.assertIn("mini: closed 1 terminal(s)", self.loom("rethread"))
        self.assertFalse(rwt.exists())
        self.assertNotIn("clean", self.loom("rethread"))


class ScreenTests(Case):
    machines = '''
        [machine.mini]
        cap = 3
        labels = ["computer-use"]
        harnesses = ["codex", "claude-code"]

        [machine.mini.harness.codex]
        computer_use = true
    '''

    def lock(self):
        return self.repo / ".orchestrator/claims/machine-mini.lock"

    def test_evidence_ticket_with_the_screen_lock(self):
        self.plan(3)
        for i in (1, 2):
            self.evidence(f"auth/0{i}")
        out = self.loom("thread", "auth", "--approve")
        self.assertIn("mini (computer-use)", out)
        out = self.loom("shuttle", "--frontier")
        self.assertIn("auth/02 waits: mini's screen is in use", out)   # one at a time
        self.loom("shuttle", "auth/01")
        self.assertEqual(self.lock().read_text().strip(), "auth/01")
        self.assertIn("--enable", self.terms()["mini/t1"]["argv"])
        self.assertIn("in use by auth/01", self.loom("shuttle", "auth/02", ok=False))
        self.assertEqual(self.state("auth/02")["state"], "READY")
        self.assertIn("mini (headless", self.loom("shuttle", "--frontier"))   # coding work still goes there
        self.assertIn("screen held by auth/01", self.loom("pattern"))
        self.assertTrue(wait_for(lambda: (self.hc / "sent-mini-t1.txt").exists()))
        self.assertIn("Save at most 3 screenshots", (self.hc / "sent-mini-t1.txt").read_text())

        ev = self.rwt("auth/01") / ".weave/evidence"
        ev.mkdir()
        for n in "abcde":
            (ev / f"{n}.png").write_bytes(b"\x89PNG\xff\x00" + n.encode())
        named = " ".join(f".weave/evidence/{n}.png" for n in "abcd")
        self.set_term("mini/t1", status={"state": "done"})
        self.work("auth/01", {}, f"DONE\n\n## Acceptance criteria\n- Login form works: saw it, {named}\n")
        out = self.loom("collect", "auth/01")
        self.assertIn("is done (0 commit(s), evidence only)", out)
        self.assertIn("names 4 screenshots; loom brought back the first 3", out)
        here = self.wt("auth/01") / ".weave/evidence"
        self.assertEqual(sorted(p.name for p in here.iterdir()), ["a.png", "b.png", "c.png"])
        self.assertEqual((here / "a.png").read_bytes(), b"\x89PNG\xff\x00a")
        # its terminal is closed before the screen is given to the next Session
        self.assertFalse(self.lock().exists())
        self.assertNotIn("mini/t1", self.terms())
        self.assertIn("mini's screen is free again", out)

        self.assertIn("the Reviewer judges this Ticket's evidence", self.loom("inspect", "auth/01"))
        self.loom("inspect", "auth/01", "--brief")
        rev = self.session("auth/01", "reviewer")
        self.assertEqual((rev["harness"], rev["screen"]), ("claude-code", False))
        self.loom("inspect", "auth/01", "--review", "pass")
        self.assertIn("INTEGRATED", self.loom("bind", "auth/01"))

    def test_screenshots_go_with_a_reviewer_on_another_worker(self):
        (self.hc / "homes/tower").mkdir()
        self.line("connected", name="tower")
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text() + '\n[machine.tower]\nharnesses = ["claude-code"]\n\n[placement]\nreviewer = "tower"\n')
        self.plan()
        self.evidence("auth/01")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        ev = self.rwt("auth/01") / ".weave/evidence"
        ev.mkdir()
        (ev / "a.png").write_bytes(b"\xff\x00")
        self.work("auth/01", {}, "DONE\n\nsaw .weave/evidence/a.png\n")
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.assertIn("on tower · claude-code", self.loom("inspect", "auth/01", "--brief"))
        there = next((self.hc / "homes/tower/.weave/worktrees").glob("*/auth-01"))
        self.assertEqual((there / ".weave/evidence/a.png").read_bytes(), b"\xff\x00")
        self.assertTrue(wait_for(lambda: (self.hc / "sent-tower-t2.txt").exists()))
        self.assertIn(f"{told_by_sh(there)}/.weave/evidence", (self.hc / "sent-tower-t2.txt").read_text())
        self.loom("inspect", "auth/01", "--review", "pass")
        out = self.loom("bind", "auth/01")
        self.assertIn("tower: closed 1 terminal(s)", out)

    def test_a_session_still_working_keeps_the_screen(self):
        self.plan()
        self.evidence("auth/01")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {}, "NOT DONE\n")
        out = self.loom("collect", "auth/01")   # the note is final but hc still says working
        self.assertIn("stays locked by auth/01", out)
        self.assertTrue(self.lock().exists())
        self.assertIn("mini/t1", self.terms())
        self.set_term("mini/t1", status={"state": "idle"}, turn=1)
        self.assertIn("screen is free again", self.loom("rethread"))

    def test_no_commits_is_accepted_only_for_evidence(self):
        self.plan()
        self.field("auth/01", "**Needs:** computer-use")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {})
        self.assertIn("made no commits", self.loom("collect", "auth/01"))

    def test_an_evidence_ticket_that_changes_a_file_fails_its_checks(self):
        self.plan()
        self.evidence("auth/01")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/x.py": "x\n"})
        self.loom("collect", "auth/01")
        self.assertIn("outside Owns: src/x.py", self.loom("inspect", "auth/01"))

    def test_planning_checks_the_new_fields(self):
        self.plan(2)
        self.evidence("auth/01", needs="you-look")
        self.field("auth/02", "**Machine:** nas")
        out = self.loom("thread", "auth", ok=False)
        self.assertIn("only for a Ticket that has `**Needs:** computer-use`", out)
        self.assertIn("auth/02 waits: pinned names nas", out)

    def test_no_labelled_machine_means_it_waits_and_never_takes_this_screen(self):
        self.set_config('labels = ["computer-use"]', "")
        self.plan()
        self.evidence("auth/01")
        self.assertIn("warning: auth/01 waits: mini isn't labelled computer-use", self.loom("thread", "auth", "--approve"))
        self.assertIn("waits for a Machine", self.loom("shuttle", "auth/01", ok=False))
        self.assertEqual(self.terms(), {})


class FrameTests(Case):
    machines = ""

    def test_frame_writes_what_it_found_and_never_labels_or_computer_use(self):
        out = self.loom("frame", "mini")
        text = (self.repo / ".orchestrator/config.toml").read_text()
        sec = text[text.index("\n[machine.mini]"):]
        self.assertIn('harnesses = ["claude-code", "codex"]  # loom:', sec)
        self.assertNotIn("labels", sec)
        self.assertNotIn("computer_use", sec)
        self.assertIn("set these yourself", out)
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(re.sub(r"cap = 2  # loom:.*", "cap = 5", text))
        self.loom("frame", "mini")
        self.assertIn("cap = 5\n", p.read_text())   # your line wins
        self.assertEqual({c[1] for c in self.calls() if c[0] == "machine"}, {"ls"})

    def test_frame_points_to_hc_when_the_machine_isnt_ready(self):
        before = (self.repo / ".orchestrator/config.toml").read_text()
        self.assertIn("hc machine add", self.loom("frame", "nas", ok=False))
        self.line("needs_login")
        self.assertIn("hc machine login mini", self.loom("frame", "mini", ok=False))
        self.assertIn("its own meaning", self.loom("frame", "main", ok=False))
        self.assertEqual((self.repo / ".orchestrator/config.toml").read_text(), before)


class NoMachinesTests(Case):
    """Without a [machine.*] table nothing about v0.20 changes, even with Machines in hc."""
    machines = ""

    def test_nothing_asks_hc_about_machines_and_no_record_mentions_one(self):
        self.env["WEAVE_HOSTS"] = "herdr"
        self.plan()
        self.field("auth/01", "**Harness:** codex")
        out = self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "--frontier")
        self.loom("shuttle", "auth/01")
        self.loom("pattern")
        self.loom("rethread")
        self.assertNotIn("achine", out)
        self.assertFalse([c for c in self.calls() if c[0] in ("machine", "exec", "file") or "--on" in c])
        self.assertTrue(wait_for(lambda: self.terms()))
        self.assertEqual(self.terms()["t1"]["argv"], ["codex", "-m", "sol"])   # no computer-use flags
        state = json.loads((self.repo / ".orchestrator/STATE.json").read_text())
        self.assertNotIn("machines", state)
        self.assertNotIn("machine", state["tickets"]["auth/01"]["claim"])
        self.assertNotIn("needs", state["tickets"]["auth/01"])
        self.assertEqual(set(self.session("auth/01")), {"agent", "role", "route", "harness", "model", "started", "ref", "via"})
        self.assertNotIn("## Machines", (self.repo / ".orchestrator/STATUS.md").read_text())
        evs = (self.repo / ".orchestrator/events.jsonl").read_text()
        self.assertNotIn('"machine"', evs)


class SameAsV020Tests(LoomTestCase):
    """v0.20's own code and this code, through the same lifecycle with no Machines: the same words, events and state."""
    OLD = "e8ef2d6"

    @unittest.skipIf(system.WINDOWS, "v0.20 doesn't start on Windows")
    def test_a_whole_lifecycle_is_identical(self):
        root = LOOM.parent.parent.parent.parent
        if subprocess.run(["git", "cat-file", "-e", f"{self.OLD}^{{commit}}"], cwd=root, capture_output=True).returncode:
            self.skipTest("the v0.20 commit isn't in this checkout (shallow clone)")
        seen = []
        for which in ("old", "new"):
            base = self.base / which
            (base / "proj").mkdir(parents=True)
            if which == "old":
                (base / "code").mkdir()
                sh(f"git -C '{root}' archive {self.OLD} skills README.md | tar -x -C '{base}/code'", base)
            loom_py = base / "code/skills/weave/scripts/loom.py" if which == "old" else LOOM
            keep, self.repo = self.repo, base / "proj"
            sh("git init -q -b main && git config user.email t@t && git config user.name t && echo hi > README.md && git add . "
               "&& GIT_AUTHOR_DATE='2026-01-01T00:00:00Z' GIT_COMMITTER_DATE='2026-01-01T00:00:00Z' git commit -qm init", self.repo)
            out = []

            def run(*args, stdin=None):
                env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", CLAUDECODE="1")
                r = subprocess.run([sys.executable, str(loom_py), *args], cwd=self.repo, env=env, capture_output=True, encoding="utf-8",
                                   input=stdin)
                out.append(f"$ {args}\n{r.stdout}{r.stderr}")
            run("warp")
            self.ticket("auth", 1, "Login form")
            self.ticket("auth", 2, "Cookie", risk="high")
            run("thread", "auth")
            run("thread", "auth", "--approve")
            run("shuttle", "--frontier")
            run("shuttle", "auth/01")
            run("shuttle", "auth/01")
            run("shuttle", "auth/02")
            wt = base / "proj.weave/auth-01"
            (wt / "src").mkdir()
            (wt / "src/login_form.py").write_text("x")
            (wt / ".weave/handover.md").write_text("DONE\n")
            run("collect")
            sh("git add -A && git commit -qm work", wt)
            run("shuttle", "auth/01")
            run("tie", "--reason", "lunch")
            run("rethread", "--resume")
            (wt / ".weave/handover.md").write_text("DONE\n")
            run("wait", "auth/01", "--timeout", "5")
            run("inspect", "auth/01")
            run("inspect", "auth/01", "--brief")
            (wt / ".weave/review.md").write_text("VERDICT: pass\n")
            run("collect", "auth/01")
            run("bind", "auth/01")
            run("pattern")
            o = self.repo / ".orchestrator"
            evs = []
            for line in (o / "events.jsonl").read_text().splitlines():
                e = json.loads(line)
                e.pop("ts")
                evs.append(json.dumps(e, sort_keys=True))
            text = "\n".join(out + evs + [(o / "STATUS.md").read_text(), (o / ".gitignore").read_text()]
                             + sorted(json.dumps({k: sorted(v) if isinstance(v, dict) else 0 for k, v in
                                                  json.loads((o / "STATE.json").read_text())["tickets"]["auth/02"].items()})
                                      for _ in (0,)))
            self.repo = keep
            for path, name in ((base / "code/skills", "SKILLS"), (root / "skills", "SKILLS"), (base, "BASE")):
                for p in (str(path.resolve()), str(path)):
                    text = text.replace(p, name).replace(json.dumps(p)[1:-1], name)
            text = text.replace("SKILLS/unravel/reference/mapper.md", "SKILLS/weave/reference/mapper.md")     # where it was before v0.30
            text = re.sub(r"\d{4}-\d\d-\d\dT?[ \d:.+Z-]*(UTC)?", "TIME", text)
            text = re.sub(r"\d{8}T\d{6}Z(-\d+)?", "STAMP", text)
            text = re.sub(r"\b[0-9a-f]{7,40}\b", "SHA", text)
            seen.append(re.sub(r"loom 0\.2\d\.\d", "loom X", re.sub(r"\b\d+[smh] ago|just now", "AGO", text)).splitlines())
        self.maxDiff = None
        self.assertGreater(len(seen[0]), 200)
        moved = {"move.json", "move-note.md", "move-note.read.md", "moves/", "carried/", "carried.json", "rejoin.json",   # ignored since v0.25
                 "copy.json", "copies.json", "COPY.md"}   # and since v0.33
        self.assertLessEqual(moved, set(seen[1]))
        at = seen[1].index("## Task list")                      # the Task list, since v0.32
        added = ["## Task list", "", "| Whose | What | Now | How |", "|---|---|---|---|", "| Agents | auth/02: Cookie | in progress | – |", ""]
        self.assertEqual(seen[1][at:at + len(added)], added)
        del seen[1][at:at + len(added)]
        moved |= {"tasks · 0 for you, 0 shared, 1 for agents (weave tasks)", "todo.lock", "merged.json", "todo/"}
        self.assertLessEqual(moved, set(seen[1]))
        meanings = {"agent: the AI that does the work, such as Claude Code, Codex or Antigravity",   # one line per new word, since v0.34
                    "app: the window you see agents work in, such as T3 Code, Orca or herdr"}
        self.assertLessEqual(meanings, set(seen[1]))
        now = [x for i, x in enumerate(seen[1]) if x not in moved | meanings and not (x == "" and seen[1][i + 1:][:1] and seen[1][i + 1] in meanings)]
        then = "\n".join(seen[0])
        for was, word in (("  harness claude-code (home) · dispatch", "  agent   claude-code (home) · dispatch"),     # v0.34's words
                          ("  harness claude-code (home) · window", "  agent claude-code (home) · window"),
                          ("loom warp --token-mode high", "weave settings detail high"), ("`loom welcome modes`", "`weave help --open modes`"),
                          ("loom shuttle", "weave dispatch"), ("loom inspect", "weave check"), ("loom bind", "weave merge"),
                          ("loom tapestry", "weave map file"), ("loom pipeline", "weave pipeline"), ("no other Harness", "no other agent"), ("Host · Harness · model", "App · Agent · model")):
            self.assertIn(was, then)
            then = then.replace(was, word)
        self.assertEqual(then.split("\n"), now)


class WorkspaceTests(Case):
    def test_a_child_repo_gets_its_own_clone(self):
        api = self.repo / "api"
        api.mkdir()
        sh("git init -q -b main && git config user.email t@t && git config user.name t && echo a > a.txt && git add . "
           "&& git commit -qm init", api)
        (self.repo / ".gitignore").write_text("api/\n")
        quick.one_record(self.repo, api="api")
        self.loom("warp")
        self.ticket("auth", 1, "Login form", owns="api/src/login_form.py")
        self.field("auth/01", "**Repo:** api")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.assertTrue((self.rwt("auth/01") / "a.txt").exists())
        self.assertTrue(next((self.home / ".weave/clones").iterdir()).name.startswith("api-"))
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.assertIn("is done", self.loom("collect", "auth/01"))
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01"))


class DashboardTests(Case):
    def test_state_has_the_machine_strip(self):
        self.plan()
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        ms = json.loads((self.repo / ".orchestrator/STATE.json").read_text())["machines"]
        mini = next(m for m in ms if m["name"] == "mini")
        self.assertEqual((mini["ok"], mini["cap"], mini["sessions"]), (True, 3, [{"ticket": "auth/01", "role": "implementer"}]))
        self.assertIn("## Machines", (self.repo / ".orchestrator/STATUS.md").read_text())


class SlotTests(unittest.TestCase):
    def test_each_machine_has_its_own_port_slots(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "runtime.json"
            self.assertEqual([runtime.slot(p, "a"), runtime.slot(p, "b"), runtime.slot(p, "b", machine="mini")], [0, 1, 0])
            runtime.free_slot(p, "b", machine="mini")
            self.assertEqual(json.loads(p.read_text())["slots"], {"a": 0, "b": 1})


if __name__ == "__main__":
    unittest.main()
