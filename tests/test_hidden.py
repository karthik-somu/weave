"""v0.33: secrets away from agents (ADR-0016): the list, the switch in each app, and who may start there.
Every secret here is made up. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from quick import home, sh, system

import blocks as BL  # noqa: E402  (quick put the scripts folder on sys.path)
import hidden as HI  # noqa: E402

FAKE = "madeup-51c0ffee77"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(self.enterContext(tempfile.TemporaryDirectory())))
        gone = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "WEAVE_ROLE", "WEAVE_UNATTENDED", "WEAVE_HARNESS", "CLAUDECODE", "CODEX_THREAD_ID")
        env = {k: v for k, v in os.environ.items() if k not in gone and (k.startswith("GIT_") or not HI.redact.secret_name(k))}
        self.enterContext(mock.patch.dict(os.environ, {**env, **home(self.tmp / "home")}, clear=True))
        (self.tmp / "home").mkdir()
        HI.forget()
        self.root = self.tmp / "shop"
        self.root.mkdir()
        sh("git init -q -b main . && git config user.email t@example.invalid && git config user.name t", self.root)
        self.put(".gitignore", ".env*\n!.env.example\n*.key\n")
        self.put("app.py", "x = 1\n")
        sh("git add -A && git commit -qm one", self.root)
        self.trees = self.tmp / "shop.weave"

    def put(self, rel: str, text: str = f"API_KEY={FAKE}\n") -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def repos(self) -> dict:
        return {"hub": {"path": str(self.root), "trees": str(self.trees)}}

    def approve(self, **kw) -> dict:
        s = HI.suggest(self.root)
        d = {"root": str(self.root), "repos": self.repos(), "files": s.files, "out": [], "vars": [], "commands": [], "setup": [], "on": True, **kw}
        HI.save(d)
        HI.forget()
        return d


class ListTests(Case):
    def test_it_suggests_secret_files_and_leaves_examples_alone(self):
        for f in (".env", "api/.env.local", "certs/site.key", ".env.example", "node_modules/x/.env"):
            self.put(f)
        self.put("certs/public.pem", "-----BEGIN CERTIFICATE-----\nabc\n")
        s = HI.suggest(self.root)
        self.assertEqual(s.files, [".env", "api/.env.local", "certs/site.key"])

    def test_a_file_that_git_holds_is_named_apart_since_hiding_it_hides_nothing(self):
        self.put("deploy.pem", "-----BEGIN PRIVATE KEY-----\nabc\n")
        sh("git add -f deploy.pem && git commit -qm two", self.root)
        s = HI.suggest(self.root)
        self.assertEqual((s.files, s.tracked), ([], ["deploy.pem"]))

    def test_secret_looking_variables_are_suggested_by_name(self):
        with mock.patch.dict(os.environ, {"SHOP_API_KEY": FAKE, "SHOP_COLOUR": "blue"}):
            self.assertEqual(HI.suggest(self.root).vars, ["SHOP_API_KEY"])

    def test_the_list_holds_names_and_never_a_value(self):
        self.put(".env")
        self.approve()
        for p in (self.tmp / "home").rglob("*"):
            if p.is_file():
                self.assertNotIn(FAKE, p.read_text(), p)
        self.assertEqual(HI.files(self.root), [".env"])

    def test_nothing_is_listed_before_the_user_approved_it(self):
        self.put(".env")
        self.assertIsNone(HI.files(self.root))

    def test_the_project_is_found_from_its_folders_and_its_worktrees(self):
        self.put(".env")
        self.approve()
        for d in (self.root, self.root / "api", self.trees / "auth-01"):
            self.assertEqual(HI.of(d)["root"], str(self.root), d)
        self.assertIsNone(HI.of(self.tmp / "elsewhere"))
        self.assertIsNone(HI.of(self.tmp / "shop2"))


class WhyNotTests(Case):
    def setUp(self):
        super().setUp()
        real = self.real = HI.cannot    # on Windows itself Claude Code is never trusted, which has a test of its own
        self.enterContext(mock.patch.object(HI, "cannot", side_effect=lambda n: "" if n == "claude-code" else real(n)))

    def passed(self, name="claude-code", version="1.0", **kw):
        HI.note_trial(name, {"version": version, "system": system.NAME, "ok": True, "what": {"file": "blocked"}, "at": 1, **kw})
        self.enterContext(mock.patch.object(HI, "version_of", lambda n, exe="": "1.0"))

    def test_a_project_without_secrets_asks_for_nothing(self):
        self.assertEqual(HI.why_not("opencode", [self.root]), "")

    def test_a_project_with_secrets_waits_for_the_switch(self):
        self.put(".env")
        self.assertIn("weave settings secrets on", HI.why_not("claude-code", [self.root]))
        with mock.patch.object(HI, "BEFORE_ON", False):
            HI.forget()
            self.assertEqual(HI.why_not("claude-code", [self.root]), "")

    def test_an_app_counts_only_after_its_trial_here_and_on_this_version(self):
        self.put(".env")
        self.approve()
        self.assertIn("weave settings secrets try", HI.why_not("claude-code", [self.root]))
        self.passed()
        self.assertEqual(HI.why_not("claude-code", [self.root]), "")
        with mock.patch.object(HI, "version_of", lambda n, exe="": "1.1"):
            self.assertIn("was updated", HI.why_not("claude-code", [self.root]))

    def test_a_trial_that_read_the_secret_keeps_the_app_out(self):
        self.put(".env")
        self.approve()
        self.passed(ok=False, what={"file": "blocked", "outside": "read"})
        self.assertIn("read a made-up secret", HI.why_not("claude-code", [self.root]))

    def test_an_app_that_cant_block_is_never_used(self):
        self.put(".env")
        self.approve()
        self.assertIn("can't keep", HI.why_not("opencode", [self.root]))
        with mock.patch.object(system, "WINDOWS", True), mock.patch.object(HI, "cannot", self.real):
            self.assertIn("WSL", HI.why_not("claude-code", [self.root]))

    def test_a_new_secret_file_asks_again(self):
        self.put(".env")
        self.approve()
        self.passed()
        self.put(".env.prod")
        HI.forget()
        self.assertIn(".env.prod", HI.why_not("claude-code", [self.root]))
        self.approve(out=[".env.prod"], files=[".env"])
        self.assertEqual(HI.why_not("claude-code", [self.root]), "")


    def test_settings_that_let_commands_past_the_block_keep_the_app_out(self):
        self.put(".env")
        self.approve()
        self.passed()
        self.put(".claude/settings.json", '{"sandbox": {"excludedCommands": ["docker *"]}}')
        self.assertIn("sandbox.excludedCommands", HI.why_not("claude-code", [self.root]))
        self.put(".claude/settings.json", "{}")
        self.assertIn("weave didn't try it", HI.why_not("claude-code", [self.root], how="weave didn't try it"))


class ClaudeTests(Case):
    def setUp(self):
        super().setUp()
        self.put(".env")
        self.file = self.root / ".claude" / "settings.local.json"

    def test_off_puts_the_file_back_as_it_was(self):
        for was in (None, '{\n  "model": "opus",\n  "permissions": {\n    "deny": [\n      "Bash(rm *)"\n    ]\n  }\n}\n', '{"sandbox": {"enabled": false}}'):
            with self.subTest(was=was):
                self.file.unlink(missing_ok=True)
                if was is not None:
                    self.file.parent.mkdir(exist_ok=True)
                    self.file.write_text(was)
                status, d = sh("git status --porcelain", self.root), self.approve()
                BL.put(d)
                now = json.loads(self.file.read_text())
                self.assertTrue([r for r in now["permissions"]["deny"] if r.startswith("Read(") and r.endswith("/shop/.env)")])
                if not system.WINDOWS:
                    self.assertIs(now["sandbox"]["enabled"], True)
                    self.assertIs(now["sandbox"]["allowUnsandboxedCommands"], False)
                    self.assertIn(str(self.root / ".env"), now["sandbox"]["filesystem"]["denyRead"])
                self.assertNotIn("settings.local.json", sh("git status --porcelain", self.root) if was is None else "")
                BL.take(d)
                self.assertEqual(self.file.read_text() if self.file.exists() else None, was)
                self.assertEqual(sh("git status --porcelain", self.root), status)
                self.assertEqual(d.get("put"), None)

    def test_what_the_user_changed_since_stays(self):
        d = self.approve()
        BL.put(d)
        now = json.loads(self.file.read_text())
        now["model"] = "opus"
        now["permissions"]["deny"].append("Bash(rm *)")
        self.file.write_text(json.dumps(now))
        BL.take(d)
        self.assertEqual(json.loads(self.file.read_text()), {"model": "opus", "permissions": {"deny": ["Bash(rm *)"]}})

    def test_twice_on_is_once(self):
        d = self.approve()
        BL.put(d)
        text = self.file.read_text()
        BL.put(d)
        self.assertEqual(self.file.read_text(), text)
        BL.take(d)
        self.assertFalse(self.file.exists())

    def test_the_state_says_when_part_of_it_was_taken_out(self):
        d = self.approve()
        BL.put(d)
        self.assertEqual(BL.state(d)["claude-code"], "on")
        now = json.loads(self.file.read_text())
        now["permissions"]["deny"].pop(0)
        self.file.write_text(json.dumps(now))
        self.assertEqual(BL.state(d)["claude-code"], "part")
        BL.put(d)
        self.assertEqual(BL.state(d)["claude-code"], "on")

    def test_a_linked_worktree_belongs_to_its_project_wherever_it_is(self):
        far = self.tmp / "far"
        sh(f"git worktree add -q '{far.as_posix()}' -b x", self.root)
        (far / ".env").write_text(FAKE)
        d = self.approve()
        self.assertEqual(HI.of(far)["root"], str(self.root))
        self.assertIn(far / ".env", BL.paths(d))

    def test_a_settings_file_that_git_holds_is_left_alone(self):
        self.file.parent.mkdir()
        self.file.write_text("{}\n")
        sh("git add -f .claude && git commit -qm c", self.root)
        with self.assertRaisesRegex(HI.HiddenError, "git holds"):
            BL.put(self.approve())
        self.assertEqual(self.file.read_text(), "{}\n")

    def test_a_worktree_that_git_names_by_a_relative_path_is_found(self):
        self.put(".env")
        wt = self.tmp / "far away"
        sh(f"git worktree add -q '{wt.as_posix()}' -b far", self.root)
        g = next((self.root / ".git" / "worktrees").glob("*/gitdir"))
        g.write_text(os.path.relpath(wt / ".git", g.parent) + "\n")
        self.assertIn(Path(os.path.realpath(wt)), BL.worktrees(self.root))

    def test_another_projects_secrets_are_kept_from_a_session_too(self):
        import harness as H
        self.put(".env")
        self.approve()
        other = self.tmp / "other"
        other.mkdir()
        HI.save({"root": str(other), "repos": {"o": {"path": str(other), "trees": str(self.tmp / "other.weave")}}, "files": [".env"], "vars": [], "commands": [], "setup": [], "on": True})
        for name in ("claude-code", "codex", "antigravity"):
            argv = " ".join(H.headless_argv(name, name, "m", self.root, self.tmp / "brief.md", str(self.root / ".git"))[0]).replace("\\\\", "/")
            self.assertIn((other / ".env").as_posix().split(":", 1)[-1], argv, name)

    def test_what_undoes_the_block_elsewhere_is_seen_from_a_worktree(self):
        self.put(".env")
        self.trees.mkdir()
        wt = self.trees / "auth-01"
        sh(f"git worktree add -q '{wt.as_posix()}' -b auth", self.root)
        self.approve()
        HI.note_trial("claude-code", {"version": "9", "system": system.NAME, "ok": True, "what": {"file": "blocked"}})
        with mock.patch.object(HI, "version_of", return_value="9"), mock.patch.object(HI, "cannot", return_value=""):
            self.assertEqual(HI.why_not("claude-code", [wt]), "")
            p = self.put(".claude/settings.json", '{"hooks": {"Stop": []}}')
            self.assertIn("hooks", HI.why_not("claude-code", [wt]))
            p.unlink()
            managed = self.tmp / "managed.json"
            managed.write_text('{"sandbox": {"enabled": false, "allowUnsandboxedCommands": true}}')
            with mock.patch.object(BL.G, "managed_files", return_value=[managed]):
                self.assertIn("sandbox.enabled", HI.why_not("claude-code", [wt]))

    def test_a_trial_counts_for_this_system_and_only_when_it_saw_the_variable(self):
        good = {"version": "9", "system": system.NAME, "ok": True, "what": {"file": "blocked"}}
        with mock.patch.object(HI, "version_of", return_value="9"):
            HI.note_trial("codex", good)
            self.assertEqual(HI.untrusted("codex"), "")
            self.assertIn("variables", HI.untrusted("codex", variables=True))
            HI.note_trial("codex", {**good, "system": "elsewhere"})
            self.assertIn("wasn't tried", HI.untrusted("codex"))

    def test_codex_isnt_used_where_it_would_take_a_path_for_a_pattern(self):
        self.put("app/[slug]/.env")
        self.approve()
        self.assertTrue(BL.holes("codex", [self.root]))
        self.assertEqual(BL.holes("antigravity", [self.root]), [])

    def test_a_childs_carried_files_are_blocked_and_a_hubs_secrets_count_for_its_child(self):
        child = self.root / "api"
        child.mkdir()
        sh("git init -q -b main . && git config user.email t@example.invalid && git config user.name t && git commit -qm one --allow-empty", child)
        self.put(".env")
        self.put(".orchestrator/config.toml", '[workspace]\n[workspace.repos.api]\npath = "api"\n')
        with mock.patch.object(HI.workspace, "enclosing_hub", side_effect=lambda p: self.root if Path(p) == child else None):
            self.assertIn("secret files", HI.why_not("claude-code", [child]))
        d = self.approve(repos={**self.repos(), "api": {"path": str(child), "trees": str(self.root / "api.weave")}})
        self.assertIn(child / ".orchestrator" / "carried", BL.folders(d))

    def test_a_copy_in_a_worktree_is_blocked_too(self):
        (self.trees / "auth-01").mkdir(parents=True)
        (self.trees / "auth-01" / ".env").write_text(FAKE)
        self.assertIn(self.trees / "auth-01" / ".env", BL.paths(self.approve()))


class AntigravityTests(Case):
    def test_only_this_projects_files_go_into_its_one_settings_file(self):
        self.put(".env")
        p = BL.G.antigravity_settings()
        p.parent.mkdir(parents=True)
        was = '{\n  "showThinking": true,\n  "permissions": {"deny": ["command(sudo)"]}\n}\n'
        p.write_text(was)
        d = self.approve()
        BL.put(d)
        deny = json.loads(p.read_text())["permissions"]["deny"]
        self.assertEqual(deny[0], "command(sudo)")
        self.assertIn(f"read_file({system.slash(self.root / '.env')})", deny)
        self.assertTrue(all(str(self.tmp).replace("\\", "/") in x for x in deny[1:]))
        BL.take(d)
        self.assertEqual(json.loads(p.read_text()), json.loads(was))


class ArgvTests(Case):
    """How weave starts a Session with nobody there."""
    def argv(self, name, wt=None):
        import harness as H
        return H.headless_argv(name, name, "m", wt or self.root, self.tmp / "brief.md", str(self.root / ".git"))[0]

    def test_without_the_switch_nothing_changes(self):
        self.put(".env")
        self.assertIn("--approve-for-me", self.argv("codex"))
        self.assertEqual(self.argv("antigravity")[3:5], ["--mode", "auto"])

    def test_codex_gets_a_profile_and_no_way_to_ask_for_more(self):
        self.put(".env")
        self.approve(vars=["SHOP_API_KEY"])
        argv = self.argv("codex", self.trees / "auth-01")
        self.assertNotIn("--approve-for-me", argv)
        self.assertNotIn("--add-dir", argv)
        d = tomllib.loads("\n".join(argv[i + 1] for i, a in enumerate(argv) if a == "-c"))
        self.assertEqual((d["approval_policy"], d["default_permissions"]), ("never", "weave"))
        fs = d["permissions"]["weave"]["filesystem"]
        self.assertEqual(fs[str(self.root / ".env")], "deny")
        self.assertEqual(fs[str(self.root / ".git")], "write")
        self.assertEqual(fs[str(self.root / ".git" / "hooks")], "read")
        self.assertEqual(d["shell_environment_policy"]["exclude"], ["SHOP_API_KEY"])
        self.assertEqual(argv[-1], "-")

    def test_no_app_may_write_weaves_own_code_or_what_git_runs(self):
        self.put(".env")
        d = self.approve(commands=["x"])
        if not system.WINDOWS:
            self.assertNotIn(str(Path.home() / ".weave"), BL.claude(d)["sandbox"]["filesystem"]["allowWrite"])
        for x in ("hooks", "config"):
            self.assertIn(f"write_file({system.slash(self.root / '.git' / x)})", self.argv("antigravity")[self.argv("antigravity").index("--settings") + 1])

    def test_a_branch_that_brings_hooks_for_claude_code_is_not_started(self):
        import harness as H
        self.put(".env")
        self.approve()
        self.put(".claude/settings.json", '{"hooks": {"Stop": []}}')
        with self.assertRaisesRegex(H.HarnessError, "hooks in"):
            self.argv("claude-code")

    def test_antigravity_stays_in_its_sandbox_and_keeps_the_users_own_rules(self):
        self.put(".env")
        p = BL.G.antigravity_settings()
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"permissions": {"deny": ["command(sudo)"], "allow": ["command(python3)"]}}))
        self.approve()
        argv = self.argv("antigravity")
        self.assertNotIn("auto", argv)
        s = json.loads(argv[argv.index("--settings") + 1])
        self.assertEqual((s["enableTerminalSandbox"], s["toolPermission"]), (True, "proceed-in-sandbox"))
        self.assertIn("command(sudo)", s["permissions"]["deny"])
        # an allowed command runs outside the sandbox too, where it could read the file
        self.assertTrue(all(x.startswith("read_file(") for x in s["permissions"]["allow"]))


if __name__ == "__main__":
    unittest.main()
