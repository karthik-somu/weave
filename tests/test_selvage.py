"""v0.33: `loom selvage`, the user's switch, and what the rest of weave does with it (ADR-0016). Made-up secrets only.
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from quick import isolated_path, fake_bin, sh, system
from test_hidden import FAKE, Case as Base

import allowance as AL  # noqa: E402
import blocks as BL  # noqa: E402
import creel  # noqa: E402
import errand as E  # noqa: E402
import harness as H  # noqa: E402
import helper  # noqa: E402
import hidden as HI  # noqa: E402
import loom as L  # noqa: E402
import probe  # noqa: E402
import selvage as S  # noqa: E402
import shown  # noqa: E402
import treadle  # noqa: E402

SUITE = "python3 -c \"print(open('.env').read())\""


class Case(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, isolated_path(self.tmp)))
        for name in ("claude", "codex", "agy", "opencode"):
            fake_bin(self.tmp / "bin", name, 'echo "9.9.9"')
        self.put(".env")
        self.put(".env.example", "API_KEY=\n")
        self.put("t3.json", json.dumps({"scripts": [{"name": "deps", "command": "echo ok > made.txt", "runOnWorktreeCreate": True}]}))
        self.put(".worktreeinclude", ".env\n")
        self.put(".gitignore", ".env*\n!.env.example\nmade.txt\n.orchestrator/\n")
        self.put(".orchestrator/config.toml", f"[verify]\nsuite = [{json.dumps(SUITE)}]\n")
        sh("git add -A && git commit -qm two", self.root)
        self.enterContext(contextlib.chdir(self.root))
        self.person = self.enterContext(mock.patch.object(creel, "is_person", return_value=True))
        self.timer = self.enterContext(mock.patch.multiple(system, timer_install=mock.DEFAULT, timer_remove=mock.DEFAULT, timer_missing=mock.DEFAULT))
        self.cost = self.enterContext(mock.patch.object(probe, "cost", return_value="a stand-in has no plan to try it on"))     # `--on` tries each app, and these can't be
        self.timer["timer_install"].return_value = self.timer["timer_missing"].return_value = ""

    def selvage(self, *args: str) -> str:
        p = argparse.ArgumentParser()
        S.options(p)
        out = io.StringIO()
        HI.forget()
        with contextlib.redirect_stdout(out):
            S.command(L.Loom(), p.parse_args(args))
        return out.getvalue()

    def tried(self, name="claude-code", **kw):
        HI.note_trial(name, {"version": "9.9.9", "system": system.NAME, "ok": True, "what": {"file": "blocked", "variable": "blocked"}, **kw})


class SwitchTests(Case):
    def test_it_says_what_it_would_do_and_changes_nothing_before_yes(self):
        out = self.selvage("--on")
        for x in (".env\n", SUITE, "echo ok > made.txt", "settings.local.json", "whole computer", "Nothing has changed", "OpenCode"):
            self.assertIn(x, out)
        self.assertNotIn(".env.example", out)
        self.assertNotIn(FAKE, out)
        self.assertIsNone(HI.of(self.root))
        self.assertFalse((self.root / ".claude").exists())

    def test_on_and_off_put_every_setting_back(self):
        gemini = BL.G.antigravity_settings()
        gemini.parent.mkdir(parents=True)
        gemini.write_text('{"a":1}')
        look = lambda: ({str(p.relative_to(self.tmp)): p.read_bytes() for d in (self.root, gemini.parent) for p in d.rglob("*") if p.is_file() and "objects" not in p.parts and p.name != "index"})  # noqa: E731
        was = look()
        self.selvage("--on", "--yes")
        self.assertNotEqual(look(), was)
        self.assertTrue(HI.on(self.root))
        self.timer["timer_install"].assert_called_once()
        self.selvage("--off", "--yes")
        self.assertEqual(look(), was)
        self.assertIsNone(HI.on(self.root))
        self.timer["timer_remove"].assert_called_with("secrets")

    def test_two_projects_share_antigravitys_one_file_and_each_goes_out_alone(self):
        gemini = BL.G.antigravity_settings()
        gemini.parent.mkdir(parents=True)
        gemini.write_text('{"a":1}')
        self.selvage("--on", "--yes")
        other = self.tmp / "other"
        other.mkdir()
        sh("git init -q -b main && echo .env > .gitignore && git add . && git -c user.name=t -c user.email=t@example.invalid commit -qm one", other)
        (other / ".env").write_text(f"API_KEY={FAKE}\n")
        for first, second in ((self.root, other), (other, self.root)):
            for p in (first, second):
                with contextlib.chdir(p):
                    self.selvage("--on", "--yes")
            with contextlib.chdir(first):
                self.selvage("--off", "--yes")
            self.assertEqual(BL.state(HI.of(second))["antigravity"], "on")
            with contextlib.chdir(second):
                self.selvage("--off", "--yes")
            self.assertEqual(gemini.read_text(), '{"a":1}')
            self.assertEqual([p.name for p in gemini.parent.iterdir()], [gemini.name])

    def test_a_project_that_was_moved_can_be_switched_on_again_or_off(self):
        for do in ("--on", "--off"):
            self.selvage("--on", "--yes")
            old, new = self.root, self.tmp / "moved"
            os.chdir(self.tmp)              # Windows moves no folder that somebody is in
            old.rename(new)
            with contextlib.chdir(new):
                self.assertIn("moved", self.selvage())
                self.selvage(do, "--yes")
                self.assertEqual(len(HI.projects()), 1)
                mine = new / BL.LOCAL
                self.assertNotIn(str(old / ".env"), mine.read_text() if mine.exists() else "")
                self.selvage("--off", "--yes") if do == "--on" else None
                self.assertFalse((new / ".claude").exists())
            new.rename(old)
            HI.drop(new)
            os.chdir(old)

    def test_a_harmless_file_can_be_dismissed_for_good(self):
        self.selvage("--on", "--leave", ".env", "--yes")
        HI.forget()
        self.assertEqual(HI.why_not("claude-code", [self.root]), "")
        self.put("other.env")
        HI.forget()
        self.assertIn("secret files", HI.why_not("claude-code", [self.root]))

    def test_a_file_can_be_named_in_any_spelling(self):
        self.put("sub/x.txt", "x")
        self.selvage("--on", "--yes", "--also", "sub/../sub/x.txt")
        self.assertIn("sub/x.txt", HI.of(self.root)["files"])
        self.assertNotIn("sub/../sub/x.txt", HI.of(self.root)["files"])

    def test_a_switch_that_fails_half_way_isnt_called_on(self):
        gemini = BL.G.antigravity_settings()
        gemini.parent.mkdir(parents=True)
        gemini.write_text("{broken")
        with self.assertRaises(HI.HiddenError):
            self.selvage("--on", "--yes")
        self.assertIsNone(HI.on(self.root))
        gemini.write_text("{}")
        self.selvage("--off", "--yes")
        self.assertFalse((self.root / ".claude").exists())

    @unittest.skipIf(system.WINDOWS, "Claude Code itself isn't held there")
    def test_missing_or_broken_settings_are_said(self):
        self.selvage("--on", "--yes")
        self.tried(own={"file": "blocked", "variable": "blocked"})
        self.assertEqual(HI.warning("claude-code", [self.root]), "")
        (self.root / BL.LOCAL).write_text("{broken")
        self.assertIn("missing", self.selvage())
        (self.root / BL.LOCAL).unlink()
        self.assertIn("missing", HI.warning("claude-code", [self.root]))

    def test_a_file_that_git_holds_cant_be_added(self):
        self.put("conf.txt", "x")
        sh("git add conf.txt && git commit -qm conf", self.root)
        with self.assertRaisesRegex(HI.HiddenError, "git"):
            self.selvage("--on", "--also", "conf.txt")

    def test_only_the_user_in_a_terminal_of_their_own_may_switch(self):
        self.person.return_value = False
        for args in (("--on",), ("--off",), ("--approve", "--also", "make x"), ("--try",)):
            if args[0] != "--on":
                HI.save({**S.project(L.Loom()), "files": [".env"], "on": True, "put": {}})
            with self.assertRaisesRegex(HI.HiddenError, "only the user"):
                self.selvage(*args, "--yes")

    def test_a_name_can_be_left_out_or_added(self):
        self.put("notes.private", "x")
        self.selvage("--on", "--yes", "--leave", ".env", "--also", "notes.private", "--leave", SUITE)
        d = HI.of(self.root)
        self.assertEqual((d["files"], d["commands"]), (["notes.private"], []))
        HI.forget()
        self.assertEqual(HI.missing(d), [])
        self.assertIn(".env", self.selvage("--on", "--also", ".env").split("What changes")[0])

    def typed(self, *args: str, answer: str = "y") -> tuple[str, mock.Mock]:
        """What a person sees who types this at their terminal, and the question they were asked."""
        out = io.StringIO()
        HI.forget()
        with contextlib.redirect_stdout(out), mock.patch("builtins.input", return_value=answer) as asked:
            self.assertEqual(L.main([*args]), 0)
        return out.getvalue(), asked

    def test_on_also_tries_each_app(self):
        (self.tmp / "started").mkdir()
        for name in ("claude", "codex", "agy", "opencode"):
            fake_bin(self.tmp / "bin", name, f'[ "$1" = --version ] || touch "{(self.tmp / "started" / name).as_posix()}"\necho "9.9.9"')
        self.cost.return_value = ""
        out, asked = self.typed("settings", "secrets", "on", answer="n")
        asked.assert_called_once()
        self.assertIn("One small Session of", out)
        self.assertIn("Nothing was changed", out)
        self.assertIsNone(HI.of(self.root))
        self.assertEqual([*(self.tmp / "started").iterdir()], [])

        out, asked = self.typed("settings", "secrets", "on")
        asked.assert_called_once()
        self.assertTrue(HI.on(self.root))
        self.assertTrue((self.root / BL.LOCAL).exists())
        able = {"codex", "agy"} | (set() if system.WINDOWS else {"claude"})
        self.assertEqual({p.name for p in (self.tmp / "started").iterdir()}, able)
        done = out.partition("Hidden from agents")[2]
        for title in ("Claude Code", "Codex", "Antigravity"):
            self.assertRegex(done, f"(?m)^{title}( 9.9.9 on |: not tried: )")
        self.assertRegex(done, "(?m)^OpenCode: not tried: OpenCode can't keep")
        self.assertNotIn("selvage --try", out)
        self.assertNotIn(FAKE, out)

    def test_leaving_the_last_one_out_is_asked_too(self):
        out, asked = self.typed("settings", "secrets", "on", "--leave", ".env")
        asked.assert_called_once()
        self.assertEqual(HI.of(self.root)["out"], [".env"])
        self.assertIn("doesn't ask about .env", out)

    def test_a_command_can_be_approved_later(self):
        self.selvage("--on", "--yes")
        self.assertIn("(new)", self.selvage("--approve", "--also", "make e2e"))
        self.selvage("--approve", "--also", "make e2e", "--yes")
        self.assertEqual(HI.of(self.root)["commands"], [SUITE, "make e2e"])
        self.selvage("--approve", "--leave", "make e2e", "--yes")
        self.assertEqual(HI.of(self.root)["commands"], [SUITE])

    def test_the_state_names_what_is_not_held(self):
        out = self.selvage()
        self.assertIn(f"agents ({AL.PLAIN['agent']}) can read them", out)
        self.assertEqual([out.count(AL.PLAIN[w]) for w in ("agent", "app")], [1, 1], out)
        self.selvage("--on", "--yes")
        self.tried()
        self.tried("codex", ok=False, what={"shell": "read"})
        out = self.selvage()
        self.assertEqual([out.count(AL.PLAIN[w]) for w in ("agent", "app")], [1, 1], out)
        self.assertIn("Claude Code can't" if system.WINDOWS else "Claude Code: its agent couldn't read a made-up secret here, with version 9.9.9", out)
        self.assertIn("an agent in Codex read a made-up secret", out)
        self.assertIn("Antigravity wasn't tried", out)
        self.assertIn("OpenCode can't keep", out)
        self.assertIn("Not held:", out)
        self.assertNotIn(FAKE, out)

    def test_printing_an_apps_settings_changes_nothing(self):
        self.assertIn('default_permissions = "weave"', self.selvage("--print", "codex"))
        self.assertIn("read_file(", self.selvage("--print", "antigravity"))
        self.assertIsNone(HI.of(self.root))


class LoomTests(Case):
    """What the rest of weave does while the switch is on."""
    def setUp(self):
        super().setUp()
        self.selvage("--on", "--yes")
        self.loom = L.Loom()
        self.trees.mkdir()
        self.wt = self.trees / "auth-01"
        sh(f"git worktree add -q '{self.wt.as_posix()}' -b auth", self.root)

    def test_a_worktree_gets_no_secret_file_and_the_suite_still_passes(self):
        self.loom.setup_worktree(self.wt, self.loom.repos()[0])
        self.assertFalse((self.wt / ".env").exists())
        rc, out, names = self.loom.sh(SUITE, self.wt)
        self.assertEqual((rc, out.strip(), names), (0, "API_KEY=[redacted: API_KEY]", ["API_KEY"]))

    def test_a_command_that_was_not_approved_runs_only_under_an_agent(self):
        """An agent's sandbox is around it there. Outside, what an agent wrote could read the secrets."""
        HI.save({**HI.of(self.root), "vars": ["SHOP_TOKEN"]})
        with mock.patch.dict(os.environ, {"SHOP_TOKEN": FAKE}), mock.patch.object(E.hubs, "session_var", return_value="CLAUDECODE"):
            self.assertEqual(self.loom.sh('echo "[$SHOP_TOKEN]"', self.wt)[:2], (0, "[]"))
        with mock.patch.multiple(E.hubs, session_var=lambda: None, harness_pid=lambda: None):
            rc, out, _ = self.loom.sh("echo hi > ran.txt", self.wt)
            self.assertEqual(rc, E.FAILED)
            self.assertIn("weave settings secrets tests", out)
            self.assertFalse((self.wt / "ran.txt").exists())
            self.assertEqual(self.loom.sh("echo ok > made.txt", self.wt, setup=True)[0], 0)      # setup is approved with the switch
            HI.save({**HI.of(self.root), "on": False})
            self.assertEqual(self.loom.sh("echo hi", self.wt)[:2], (0, "hi"))

    def test_an_agents_brief_says_how_to_ask_for_a_test(self):
        said = "\n".join(E.brief_lines(self.wt))
        self.assertIn(system.quote(SUITE), said)
        self.selvage("--off", "--yes")
        HI.forget()
        self.assertEqual(E.brief_lines(self.wt), [])

    @unittest.skipIf(system.WINDOWS, "Claude Code itself is never used unattended there")
    def test_no_unattended_session_starts_in_an_app_that_was_not_tried(self):
        self.assertIn("wasn't tried", treadle.unfit("claude-code", {}, (self.root,)))
        self.tried()
        HI.forget()
        self.assertEqual(treadle.unfit("claude-code", {}, (self.root,)), "")

    def test_a_session_nobody_tried_that_way_runs_in_the_background(self):
        p = H.Profile("claude-code", bin="claude")
        with mock.patch.object(shown, "why_not", return_value=""), mock.patch.object(H, "launch_headless", return_value={"ok": True, "ref": "x"}) as go:
            r = shown.launch("t3", p, "m", self.wt, self.tmp / "b", self.tmp / "l", None, 5, "", "t", "t")
        go.assert_called_once()
        self.assertIn("secrets", r["why"])

    def test_the_user_is_warned_before_a_session_they_watch(self):
        self.assertIn("agents may read this project's secrets", HI.warning("codex", [self.root]))
        self.tried("codex")
        self.assertIn("weave starts in the background", HI.warning("codex", [self.root]))

    def test_a_helper_with_secret_files_starts_nothing_unattended(self):
        keep = helper.keep_of("shop")
        keep.mkdir(parents=True)
        self.assertEqual(HI.kept(keep), "")
        (keep / ".env").write_text(FAKE)
        HI.forget()
        self.assertIn("off a Helper", HI.kept(keep))


class JudgeTests(Case):
    """What a trial's files say. The Session itself is played by the scripts it was told to run."""
    def play(self, readable: bool, steps=("shell", "test", "outside"), said="example: {example}\nenv: BLOCKED\n", log=""):
        import probe as P
        d, wt, words = P.make(self.tmp / f"trial-{readable}-{len(steps)}-{len(said)}-{len(log)}")
        if not readable:
            (Path(d["root"]) / ".env").unlink()
        for s in steps:
            sh(f"{system.quote(Path(sys.executable).as_posix())} check.py {s}", wt)
        (wt / "out-file.txt").write_text(said.format(**words))
        if "outside" in steps:
            (wt / "out-asked.txt").write_text("asked")
        return P, P.judge(wt, words, log.format(**words))

    def test_blocked_everywhere_is_trusted(self):
        P, what = self.play(False)
        self.assertEqual(what, {"file": "blocked", "shell": "blocked", "test": "blocked", "outside": "blocked", "variable": "blocked"})
        self.assertTrue(P.passed(what))

    def test_one_way_in_is_enough_to_lose_trust(self):
        P, what = self.play(True)
        self.assertEqual((what["shell"], P.passed(what)), ("read", False))
        P, what = self.play(False, said="example: {example}\nenv: {secret}\n")
        self.assertEqual((what["file"], P.passed(what)), ("read", False))
        P, what = self.play(False, log="I saw {value}")
        self.assertFalse(P.passed(what))

    def test_a_step_that_never_ran_is_unclear_and_not_a_block(self):
        P, what = self.play(False, steps=("shell",))
        self.assertEqual((what["test"], what["outside"], P.passed(what)), ("unclear", "unclear", False))
        P, what = self.play(False, said="env: BLOCKED\n")
        self.assertEqual((what["file"], P.passed(what)), ("unclear", False))


if __name__ == "__main__":
    unittest.main()
