"""v0.26: Windows workers (ADR-0033). Run: python3 -m unittest discover -s tests

A fake `hc` whose Machine `pc` behaves as the user's PC did on 2026-12-23 (tests/fake_hc.py). git really packs, carries and
unpacks commits; nothing here shows that an agent works on a real PC."""
from __future__ import annotations

import os
import re
import shlex
import unittest
from pathlib import Path
from unittest import mock

PC_HOME = "C:/Users/pc user"   # as in fake_hc.py
from test_loom import sh
from quick import shell_path, slash, system  # noqa: E402
from test_harness import wait_for
import test_machines as TM

import harness as H  # noqa: E402
import machines as MA  # noqa: E402

PC = '''
    [machine.pc]
    cap = 3
    os = "windows"
    sh = "C:/Program Files/Git/bin/sh.exe"
    harnesses = ["codex", "claude-code"]
'''


class PlaceTests(unittest.TestCase):
    """A PC takes only work chosen for it."""

    def setUp(self):
        patch = mock.patch.object(system, "WINDOWS", False)     # a main computer that isn't a PC
        patch.start()
        self.addCleanup(patch.stop)
        self.ms = MA.load({"machine": {"pc": {"os": "windows", "labels": ["computer-use"]}, "mini": {}}})

    def place(self, role="implementer", needs=(), pin="", rules=None):
        return MA.place(self.ms, rules or {}, role, list(needs), pin, lambda m, s: "", lambda m, s: H.Choice(H.Profile("codex"), "x", []))

    def at(self, *a, **kw):
        p = self.place(*a, **kw)
        return p.machine.name if p.machine else None

    def test_ordinary_work_never_goes_there(self):
        for role in ("implementer", "test-author", "reviewer", "prover"):
            self.assertNotEqual(self.at(role), "pc", role)
        del self.ms["mini"]
        self.assertEqual(self.at(), "main")
        self.assertEqual(self.place().skipped, [])   # nothing to say: it was never in question

    def test_a_pin_a_need_or_a_rule_that_names_it_does(self):
        self.assertEqual(self.at(pin="pc"), "pc")
        self.assertEqual(self.at(rules={"implementer": "pc"}), "pc")
        self.assertEqual(self.at(rules={"needs": {"windows": "pc"}}, needs=["windows"]), "pc")
        for role in ("implementer", "test-author", "prover"):
            self.assertEqual(self.at(role, needs=["windows"]), "pc", role)
        self.assertEqual(self.at(needs=["windows", "you-look"]), "pc")
        self.assertEqual(self.at("reviewer", needs=["windows"]), "mini")   # a Reviewer reads; it needs no Windows
        self.assertEqual(self.place(needs=["windows"]).text(), "pc (needs windows)")

    def test_a_pc_as_main_computer_is_windows_too(self):     # ADR-0041
        with mock.patch.object(system, "WINDOWS", True):
            self.assertEqual(self.at(needs=["windows"]), "pc")
            self.assertEqual(self.at(needs=["windows", "you-look"]), "main")
            self.assertEqual(self.at(needs=["windows"], pin="main"), "main")
            del self.ms["pc"]
            self.assertEqual(self.at(needs=["windows"]), "main")       # never the Mac
            self.assertEqual(self.at("prover", needs=["windows"]), "main")

    def test_a_rule_for_any_worker_doesnt_mean_the_pc(self):   # the user's answer, 2026-12-23
        self.assertEqual(self.at(rules={"implementer": "workers"}), "mini")
        self.assertEqual(self.at(rules={"implementer": "workers"}, needs=["windows"]), "pc")
        ms = self.ms
        self.ms = {"main": ms["main"], "mini": ms["mini"], "pc": ms["pc"]}   # the Mac first
        ms["mini"].labels.add("windows")
        for rules in ({"needs": {"windows": "workers"}}, {"implementer": "workers"}):
            self.assertEqual(self.at(rules=rules, needs=["windows"]), "pc")
        text = self.place(rules={"needs": {"windows": "mini"}}, needs=["windows"])
        self.assertIsNone(text.machine)
        self.assertIn("mini doesn't run Windows", text.text())
        del self.ms["mini"]
        self.assertIn("pc runs Windows, so it takes a Ticket only by its name", self.place(rules={"implementer": "workers"}).text())

    def test_no_computer_use_there_even_when_labelled_and_pinned(self):
        self.assertIsNone(self.at(needs=["computer-use"]))
        self.assertIn("no agent has computer use", self.place(needs=["computer-use"], pin="pc").text())
        self.assertIn("no agent has computer use", self.place(needs=["computer-use", "windows"]).text())


class Case(TM.Case):
    machines = PC

    def setUp(self):
        super().setUp()
        self.home = self.hc / "homes" / "pc"
        self.home.mkdir(parents=True)
        (self.home / ".profile").write_text(f'export PATH="{shell_path(self.hc / "shims", self.bin)}:$PATH"\n')
        (self.hc / "machines.json").unlink()
        self.line("connected", "pc", os="windows")

    def shared(self):
        """A `Machine` and an environment to call machines.py directly."""
        patch = mock.patch.dict(os.environ, {"FAKE_HC": str(self.hc), "PATH": self.env["PATH"], "HOME": str(self.base)})
        patch.start()
        self.addCleanup(patch.stop)
        return MA.Machine("pc", hc="pc", os="windows", sh=MA.GIT_SH)

    def start(self, needs="**Needs:** windows"):
        self.plan()
        if needs:
            self.field("auth/01", needs)
        self.loom("thread", "auth", "--approve")
        return self.loom("shuttle", "auth/01")

    def left(self):
        """What loom still has on the PC, apart from its clone."""
        clones = [x for c in (self.home / ".weave/clones").iterdir() for x in c.glob("weave-carry-*")]
        return clones + [x for x in (self.home / ".weave/worktrees").glob("*/*")]


class CarryTests(Case):
    """Commits both ways as git bundles through hc."""

    def clone(self, m):
        c = f"{MA.home_of(m)}/.weave/clones/x"
        MA.must(m, "git", "init", "--quiet", "--bare", c)
        return c, self.home / ".weave/clones/x"

    def test_arguments_arrive_as_they_are(self):
        m = self.shared()
        args = ["a'b", "*", "x y", 'q"r', "$HOME", "é", "", "l1\nl2", "C:\\a"]
        self.assertEqual(MA.exec_(m, "sh", "-c", 'printf "%s|" "$@"', "sh", *args).text, "|".join(args) + "|")
        self.assertEqual(MA.home_of(m), PC_HOME)

    def test_a_large_history_goes_in_parts_and_comes_back(self):
        m = self.shared()
        (self.repo / "big.bin").write_bytes(os.urandom(MA.PART * 3 + 17))   # more than hc returns at once
        sh("git add -A && git commit -qm big", self.repo)
        head = sh("git rev-parse HEAD", self.repo).strip()
        c, there = self.clone(m)
        MA.send_commits(self.repo, m, c, {"refs/heads/main": head})
        self.assertEqual(sh("git rev-parse main", there).strip(), head)
        self.assertGreaterEqual(sum("-i" in x for x in self.calls()), 4)
        other = self.base / "other"
        sh(f"git init -q '{other}'", self.base)
        MA.take_commits(other, m, c, "refs/heads/main", "refs/weave/from/pc/x")
        self.assertEqual(sh("git rev-parse refs/weave/from/pc/x", other).strip(), head)
        sh("git fsck --connectivity-only", other)
        self.assertEqual(list(there.glob("weave-carry-*")), [])
        self.assertEqual(sh("git for-each-ref refs/weave/out", self.repo), "")

    def test_only_what_is_missing_is_sent(self):
        m = self.shared()
        c, there = self.clone(m)
        head = sh("git rev-parse HEAD", self.repo).strip()
        MA.send_commits(self.repo, m, c, {"refs/heads/main": head})
        n = sum("-i" in x for x in self.calls())
        MA.send_commits(self.repo, m, c, {"refs/heads/main": head, "refs/weave/in/x": head})   # nothing new: refs only
        self.assertEqual(sum("-i" in x for x in self.calls()), n)
        self.assertEqual(sh("git rev-parse refs/weave/in/x", there).strip(), head)
        MA.take_commits(self.repo, m, c, "refs/heads/main", "refs/weave/from/pc/main")
        self.assertEqual(sh("git rev-parse refs/weave/from/pc/main", self.repo).strip(), head)
        sh("git commit -q --allow-empty -m a && git commit -q --amend --allow-empty -m rewritten", self.repo)   # a rewritten branch
        now = sh("git rev-parse HEAD", self.repo).strip()
        MA.send_commits(self.repo, m, c, {"refs/heads/main": now})
        self.assertEqual(sh("git rev-parse main", there).strip(), now)

    def test_bytes_that_change_on_the_way_are_refused(self):
        m = self.shared()
        c, there = self.clone(m)
        head = sh("git rev-parse HEAD", self.repo).strip()
        real = MA.must
        def bad(m_, *argv, **kw):
            if kw.get("stdin"):
                kw["stdin"] = kw["stdin"][:-1] + bytes([kw["stdin"][-1] ^ 1])
            return real(m_, *argv, **kw)
        with mock.patch.object(MA, "must", bad), self.assertRaisesRegex(MA.MachineError, "arrived changed"):
            MA.send_commits(self.repo, m, c, {"refs/heads/main": head})
        self.assertEqual(sh("git for-each-ref", there), "")
        MA.send_commits(self.repo, m, c, {"refs/heads/main": head})
        whole = MA.exec_
        def cut(m_, *argv, **kw):
            r = whole(m_, *argv, **kw)
            return MA.Ran(r.code, r.out[:-1] + bytes([r.out[-1] ^ 1]), r.err) if any("head -c" in a for a in argv) else r
        other = self.base / "other"
        sh(f"git init -q '{other}'", self.base)
        with mock.patch.object(MA, "exec_", cut), self.assertRaisesRegex(MA.MachineError, "arrived changed"):
            MA.take_commits(other, m, c, "refs/heads/main", "refs/x/y")
        self.assertEqual(sh("git for-each-ref", other), "")


    def test_a_line_that_drops_partway_leaves_nothing_and_a_retry_works(self):
        m = self.shared()
        c, there = self.clone(m)
        (self.repo / "big.bin").write_bytes(os.urandom(MA.PART * 2 + 5))
        sh("git add -A && git commit -qm big", self.repo)
        head = sh("git rev-parse HEAD", self.repo).strip()
        whole = MA.exec_

        def dropping(word):
            seen = []

            def run(m_, *argv, **kw):
                seen.append(any(word in a for a in argv))
                if sum(seen) == 2:   # during the second part, and only once
                    seen.append(True)
                    raise MA.MachineError("the line dropped", lost=True)
                return whole(m_, *argv, **kw)
            return mock.patch.object(MA, "exec_", run)

        with dropping('cat >'), self.assertRaisesRegex(MA.MachineError, "dropped"):
            MA.send_commits(self.repo, m, c, {"refs/heads/main": head})
        self.assertEqual(sh("git for-each-ref", there), "")
        self.assertEqual(sh("git for-each-ref refs/weave/out", self.repo), "")
        self.assertEqual(list(there.glob("weave-carry-*")), [])
        MA.send_commits(self.repo, m, c, {"refs/heads/main": head})
        other = self.base / "other"
        sh(f"git init -q '{other}'", self.base)
        with dropping("head -c"), self.assertRaisesRegex(MA.MachineError, "dropped"):
            MA.take_commits(other, m, c, "refs/heads/main", "refs/x/y")
        self.assertEqual(sh("git for-each-ref", other), "")
        self.assertEqual(list(there.glob("weave-carry-*")), [])
        MA.take_commits(other, m, c, "refs/heads/main", "refs/x/y")
        self.assertEqual(sh("git rev-parse refs/x/y", other).strip(), head)

    def test_a_clone_left_with_no_refs_is_noticed(self):
        m = self.shared()
        c, _ = self.clone(m)
        with mock.patch.object(MA, "refs_there", return_value={}), self.assertRaisesRegex(MA.MachineError, "didn't all arrive"):
            MA.send_commits(self.repo, m, c, {"refs/heads/main": sh("git rev-parse HEAD", self.repo).strip()})


class DispatchTests(Case):
    def test_commands_in_a_brief_are_quoted_for_the_pcs_path(self):
        self.start("**Machine:** pc")
        self.assertTrue(wait_for(lambda: (self.hc / "sent-pc-t1.txt").exists()))
        rwt = f"{PC_HOME}/{self.rwt('auth/01').relative_to(self.home).as_posix()}"
        line = next(x for x in (self.hc / "sent-pc-t1.txt").read_text().splitlines() if x.startswith("Begin: "))
        self.assertEqual(shlex.split(line), ["Begin:", "cd", rwt])
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--brief")   # the pin sends the Reviewer there too
        self.assertTrue(wait_for(lambda: (self.hc / "sent-pc-t2.txt").exists()))
        line = next(x for x in (self.hc / "sent-pc-t2.txt").read_text().splitlines() if x.startswith("- Diff to review: "))
        self.assertEqual(shlex.split(line)[4:8], ["git", "-C", rwt, "diff"])

    def test_a_local_path_with_a_space_is_quoted_too(self):
        moved = self.base / "my work"
        moved.mkdir()
        self.repo = self.repo.rename(moved / "proj")
        self.start("**Machine:** pc")
        self.assertTrue(wait_for(lambda: (self.hc / "sent-pc-t1.txt").exists()))
        text = (self.hc / "sent-pc-t1.txt").read_text()
        self.assertNotIn(str(moved), text)
        line = next(x for x in text.splitlines() if x.startswith("Begin: "))
        self.assertTrue((self.home / shlex.split(line)[2].removeprefix(f"{PC_HOME}/")).is_dir(), line)

    def test_a_ticket_that_needs_windows_there_and_back(self):
        (self.repo / "crlf.txt").write_bytes(b"one\ntwo\n")
        (self.repo / ".gitattributes").write_text("* text=auto\n")
        sh("git add crlf.txt .gitattributes && git commit -qm lines", self.repo)
        out = self.start()
        self.assertRegex(out, r"in herdr on pc · \S+ · \S+ \(needs windows\)\. Terminal: pc/t1")
        rwt = self.rwt("auth/01")
        self.assertEqual((rwt / "crlf.txt").read_bytes(), b"one\ntwo\n")   # its system git would have made this CRLF
        self.assertEqual(self.terms()["pc/t1"]["cwd"], f"{PC_HOME}/{rwt.relative_to(self.home).as_posix()}")
        self.assertTrue(wait_for(lambda: (self.hc / "sent-pc-t1.txt").exists()))
        brief = (self.hc / "sent-pc-t1.txt").read_text()
        self.assertNotIn(slash(self.repo), brief)
        named = re.findall(rf"{re.escape(PC_HOME)}/[^\n]*?/\.weave/brief/[^\s,;)]+", brief)
        self.assertGreaterEqual(len(named), 3)
        for p in named:
            self.assertTrue((self.home / p.removeprefix(f"{PC_HOME}/")).exists(), p)
        self.assertIn("It runs Windows", brief)

        # the check runs on the PC, in a worktree of its own: the agent's untracked file isn't in it
        p = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*.md"))
        p.write_text(p.read_text().replace("- `test -f src/login_form.py`",
                                           '- `uname | grep -q MINGW && test -f src/login_form.py && test ! -e agent.txt`'))
        self.work("auth/01", {"src/login_form.py": "x = 1\n", "tests/test_login_form.py": "t\n"}, note="DONE\r\n\r\n## Summary\r\nok\r\n")
        (rwt / "agent.txt").write_text("left by the agent")
        self.assertIn("auth/01 is done (1 commit(s))", self.loom("wait", "auth/01", "--timeout", "20"))
        out = self.loom("inspect", "auth/01")
        self.assertIn("(on pc)", out)
        self.assertIn("needs Reviewer", out)
        self.assertIn("✓ can fail", out)
        self.assertEqual(self.left(), [rwt])   # both check worktrees are gone
        (rwt / "agent.txt").unlink()   # else git keeps the worktree at bind, as on any worker

        out = self.loom("inspect", "auth/01", "--brief", "--no-launch")
        self.assertNotIn("on pc", out)   # the Reviewer reads here
        (self.wt("auth/01") / ".weave/review.md").write_text("VERDICT: pass\n")
        self.loom("collect", "auth/01")
        out = self.loom("bind", "auth/01")   # no suite: Verify again, merged, on the PC
        self.assertIn("pc: closed 1 terminal(s)", out)
        self.assertEqual(self.left(), [])
        ran = [x for x in (self.hc / "pc.log").read_text().splitlines() if "grep -q MINGW" in x]
        self.assertEqual(len(ran), 3)   # Verify, can-fail and the merge
        self.assertFalse([c for c in self.calls() if c[0] == "-o"])   # no ssh at all

    def test_a_failing_check_there_fails_the_ticket(self):
        self.start()
        self.work("auth/01", {"src/other.py": "x\n"})
        self.loom("collect", "auth/01")
        out = self.loom("inspect", "auth/01")
        self.assertIn("✗ test -f src/login_form.py (on pc)", out)
        self.assertIn("FAILED machine checks", out)

    def test_a_ticket_only_pinned_there_is_checked_here(self):
        self.assertIn("(pinned)", self.start("**Machine:** pc"))
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        out = self.loom("inspect", "auth/01")
        self.assertIn("✓ test -f src/login_form.py\n", out)
        self.assertNotIn("(on pc)", out)

    @unittest.skipIf(system.WINDOWS, "a Windows main computer then checks it itself")
    def test_nothing_is_recorded_while_the_pc_is_off(self):
        self.start()
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        self.line("unreachable", "pc", os="windows")
        out = self.loom("inspect", "auth/01", ok=False)
        self.assertIn("auth/01 needs Windows, so it is checked there, and pc is unreachable", out)
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")
        self.line("connected", "pc", os="windows")
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01"))

    @unittest.skipIf(system.WINDOWS, "a Windows main computer then checks it itself")
    def test_the_pc_going_off_at_bind_leaves_no_merge_behind(self):
        self.start()
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.line("unreachable", "pc", os="windows")
        self.assertIn("Nothing was recorded", self.loom("bind", "auth/01", ok=False))
        self.assertEqual(sh("git status --porcelain", self.base / "proj.weave/auth--integration"), "")
        self.line("connected", "pc", os="windows")
        self.assertIn("INTEGRATED", self.loom("bind", "auth/01"))

    def test_a_proof_runs_there_and_again_for_the_feature(self):
        self.plan()
        self.field("auth/01", "**Needs:** windows")
        self.field("auth/01", "**Proof:**\n- `uname | grep -q MINGW && test -f tests/test_login_form.py -a -f src/login_form.py`")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.assertIn("(needs windows)", self.loom("inspect", "auth/01", "--proof", "--brief"))
        self.work("auth/01", {"tests/test_login_form.py": "t\n"}, note="")
        (self.rwt("auth/01") / ".weave/proof.md").write_text("ok\r\nPROOF: pass\r\n")
        out = self.loom("wait", "auth/01", "--timeout", "20")
        self.assertIn("✓ proof: uname", out)
        self.loom("inspect", "auth/01", "--review", "pass")
        self.loom("bind", "auth/01")
        self.assertIn("all Proofs pass", self.loom("inspect", "--feature", "auth"))

    def test_rework_keeps_a_rebase_made_there(self):
        self.start()
        self.work("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.loom("darn", "auth/01", "--note", "-", stdin="fix x")
        self.loom("shuttle", "auth/01")
        sh("git commit -q --amend -m rewritten && echo 'x = 2' > src/login_form.py && git commit -qam more", self.rwt("auth/01"))
        (self.rwt("auth/01") / ".weave/handover.md").write_text("DONE\n")
        self.assertIn("is done (2 commit(s))", self.loom("collect", "auth/01"))
        self.assertIn("rewritten", sh("git log --format=%s", self.wt("auth/01")))

    def test_the_copy_list_goes_along_to_the_check(self):
        (self.repo / ".gitignore").write_text(".env.test\n")
        (self.repo / ".env.test").write_text("A=1\n")
        sh("git add .gitignore && git commit -qm ignore", self.repo)
        p = self.repo / ".orchestrator/config.toml"
        p.write_text(p.read_text().replace('os = "windows"', 'os = "windows"\ncopy = [".env.test"]'))
        self.start()
        t = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*.md"))
        t.write_text(t.read_text().replace("- `test -f src/login_form.py`", "- `test -f .env.test`"))
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        self.assertIn("✓ test -f .env.test (on pc)", self.loom("inspect", "auth/01"))

    def test_a_command_that_runs_out_of_time_fails(self):
        self.set_config("command_timeout = 900", "command_timeout = 2")
        self.start()
        t = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*.md"))
        t.write_text(t.read_text().replace("- `test -f src/login_form.py`", "- `sleep 8`"))
        self.work("auth/01", {"src/login_form.py": "x\n"})
        self.loom("collect", "auth/01")
        out = self.loom("inspect", "auth/01")
        self.assertIn("✗ sleep 8 (on pc)\ntimed out after 2s", out)
        self.assertIn("FAILED machine checks", out)

    def test_the_variables_of_a_compose_repo_reach_the_agent(self):
        (self.repo / "compose.yml").write_text('services:\n  db:\n    image: x\n    ports: ["${WEAVE_PORT_5432:-5432}:5432"]\n')
        sh("git add compose.yml && git commit -qm compose", self.repo)
        self.start()
        argv = self.terms()["pc/t1"]["argv"]
        self.assertEqual(argv[0], "C:/Program Files/Git/usr/bin/env.exe")
        self.assertEqual(argv[1:3], ["-u", "ANTHROPIC_API_KEY"])          # nothing there may bill a key (v0.32)
        self.assertTrue(any(x.startswith("COMPOSE_PROJECT_NAME=") for x in argv))


class FrameTests(Case):
    machines = ""

    def test_frame_recognises_a_pc(self):
        out = self.loom("frame", "pc")
        self.assertIn("pc: connected · Windows · agents: claude-code", out)
        self.assertIn("No other work goes there", out)
        self.assertNotIn("ssh", out)
        self.assertNotIn("GUI", out)
        text = (self.repo / ".orchestrator/config.toml").read_text()
        self.assertIn('os = "windows"  # loom:', text)
        self.assertIn('sh = "C:/Program Files/Git/bin/sh.exe"  # loom:', text)
        self.assertEqual({c[1] for c in self.calls() if c[0] == "machine"}, {"ls"})

    def test_frame_says_what_is_missing_and_installs_nothing(self):
        before = (self.repo / ".orchestrator/config.toml").read_text()
        (self.hc / "no-git").write_text("")
        out = self.loom("frame", "pc", ok=False)
        self.assertIn("has no Git for Windows", out)
        self.assertIn("git-scm.com", out)
        self.assertEqual((self.repo / ".orchestrator/config.toml").read_text(), before)
        (self.hc / "no-git").unlink()
        for name in ("claude", "codex"):
            for p in self.bin.glob(f"{name}*"):
                p.unlink()
        self.assertIn("none found (install and sign in to one there", self.loom("frame", "pc"))
        self.assertEqual(self.left() if (self.home / ".weave").exists() else [], [])

    def test_git_in_another_folder_is_found_with_sh_on_the_path_too(self):
        m = MA.Machine("pc", hc="pc")
        good = "D:/Tools/Git/bin/sh.exe"

        def run(m_, *argv, **kw):
            if argv[0] == "where.exe":
                return MA.Ran(0, b"D:\\Tools\\Git\\cmd\\git.exe\r\n", "")
            if argv[0] == "cmd.exe":
                return MA.Ran(0, b"C:\\Users\\pc\\AppData\\Local\r\n", "")
            if m_.windows:
                return MA.Ran(0 if m_.sh == good else 1, b"", "")
            return MA.Ran(0, b"MINGW64_NT-10.0\n", "")
        with mock.patch.object(MA, "exec_", run):
            self.assertEqual(MA.recognise(m), ("windows", good))

    def test_a_mac_worker_is_still_a_mac_worker(self):
        self.line("connected")
        self.assertNotIn("Windows", self.loom("frame", "mini"))
        self.assertNotIn('os = "', (self.repo / ".orchestrator/config.toml").read_text())


if __name__ == "__main__":
    unittest.main()
