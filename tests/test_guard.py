"""v0.32: nothing beyond the subscription unless the user allows it (ADR-0044): the lock, the check and `loom guard`.
Every key here is made up. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from quick import RUN_LOOM, home

import allowance as AL  # noqa: E402  (quick put the scripts folder on sys.path)
import guard as G  # noqa: E402

FAKE = "sk-made-up-0000"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        env = {k: v for k, v in os.environ.items() if k not in (*G.BILLS, "CLAUDE_CONFIG_DIR", "CODEX_HOME", "WEAVE_ROLE", G.NOBODY)}
        self.enterContext(mock.patch.dict(os.environ, {**env, **home(self.tmp)}, clear=True))
        self.file = self.tmp / ".claude" / "settings.json"

    def write(self, d, **kw) -> str:
        self.file.parent.mkdir(exist_ok=True)
        text = d if isinstance(d, str) else json.dumps(d, **{"indent": 2, **kw}) + "\n"
        self.file.write_bytes(text.encode())
        return text

    def now(self) -> dict:
        return json.loads(self.file.read_text(encoding="utf-8"))


class LockTests(Case):
    def test_it_joins_what_is_there_and_comes_off_without_a_trace(self):
        for was in ({"theme": "dark", "env": {"FOO": "1"}, "permissions": {"allow": ["Bash(ls)"]}}, {"theme": "dark"}, {},
                    {"permissions": {"defaultMode": "bypassPermissions"}}):
            with self.subTest(was=was):
                text = self.write(was)
                self.assertEqual(G.lock_state(), "off")
                G.lock(True)
                d = self.now()
                self.assertEqual(G.lock_state(), "on")
                self.assertEqual((d["env"]["ANTHROPIC_API_KEY"], d["env"]["CLAUDE_CODE_USE_BEDROCK"]), ("", ""))
                self.assertEqual(d["permissions"]["disableBypassPermissionsMode"], "disable")
                self.assertEqual(d["permissions"]["defaultMode"], "auto")
                self.assertEqual(d.get("theme"), was.get("theme"))
                self.assertEqual(G.lock(True), [])
                G.lock(False)
                self.assertEqual(self.file.read_text(encoding="utf-8"), text)

    def test_a_copy_of_the_file_as_it_was_stays_beside_it(self):
        text = self.write({"theme": "dark"})
        copy = self.file.with_name("settings.json.before-weave")
        G.lock(True)
        self.assertEqual(copy.read_text(encoding="utf-8"), text)
        self.write({**self.now(), "theme": "light"})
        G.lock(False)
        self.assertTrue(copy.exists())      # the file isn't what it was, so the copy still says something
        G.lock(True)
        self.assertEqual(json.loads(copy.read_text(encoding="utf-8")), {"theme": "light"})
        G.lock(False)
        self.assertFalse(copy.exists())

    def test_a_file_it_made_goes_again(self):
        G.lock(True)
        self.assertEqual(G.lock_state(), "on")
        G.lock(False)
        self.assertFalse(self.file.exists())

    def test_the_files_own_layout_stays(self):
        for text in ('{\n\t"theme": "é"\n}', '{\r\n    "theme": "dark"\r\n}\r\n'):
            self.write(text)
            G.lock(True)
            G.lock(False)
            self.assertEqual(self.file.read_bytes().decode(), text)

    def test_the_users_own_mode_stays_and_so_does_what_they_changed_since(self):
        self.write({"permissions": {"defaultMode": "plan"}})
        G.lock(True)
        self.assertEqual(self.now()["permissions"]["defaultMode"], "plan")
        d = self.now()
        d["env"]["CLAUDE_CODE_USE_VERTEX"] = "1"
        d["env"]["MINE"] = "x"
        self.write(d)
        self.assertEqual(G.lock_state(), "part")
        G.lock(False)
        self.assertEqual(self.now(), {"permissions": {"defaultMode": "plan"}, "env": {"CLAUDE_CODE_USE_VERTEX": "1", "MINE": "x"}})

    def test_a_key_in_the_users_own_settings_is_named_and_left(self):
        text = self.write({"env": {"ANTHROPIC_API_KEY": FAKE}, "apiKeyHelper": "get-key"})
        with self.assertRaises(G.GuardError) as e:
            G.lock(True)
        self.assertIn("ANTHROPIC_API_KEY, apiKeyHelper", str(e.exception))
        self.assertNotIn(FAKE, str(e.exception))
        self.assertEqual(self.file.read_text(), text)

    def test_a_broken_file_is_never_written(self):
        for text in ("{ not json", "[]", '{"env": 3}'):
            self.write(text)
            with self.assertRaises(G.GuardError):
                G.lock(True)
            self.assertEqual(self.file.read_text(), text)

    @unittest.skipIf(os.name == "nt", "links need a right there")
    def test_a_link_and_the_files_permissions_stay(self):
        real = self.tmp / "dotfiles.json"
        real.write_text("{}\n")
        real.chmod(0o600)
        self.file.parent.mkdir()
        self.file.symlink_to(real)
        G.lock(True)
        self.assertTrue(self.file.is_symlink())
        self.assertEqual(real.stat().st_mode & 0o777, 0o600)
        self.assertIn("env", json.loads(real.read_text()))


class PaidTests(Case):
    def test_the_lock_follows_paid_use(self):
        self.write({"theme": "dark"})
        G.lock(True)
        G.allow("claude-code", True)
        self.assertEqual(self.now(), {"theme": "dark", "permissions": {"disableBypassPermissionsMode": "disable", "defaultMode": "auto"}})
        self.assertEqual(G.lock_state(), "on")
        G.allow("claude-code", False)
        self.assertEqual(self.now()["env"]["ANTHROPIC_API_KEY"], "")
        G.lock(False)
        self.assertEqual(self.now(), {"theme": "dark"})
        log = (self.tmp / ".weave" / "guard.log").read_text()
        self.assertEqual(log.count("paid use of claude-code"), 2)

    def test_other_harnesses_leave_the_lock_alone(self):
        G.lock(True)
        G.allow("codex", True)
        self.assertEqual(self.now()["env"]["ANTHROPIC_API_KEY"], "")
        self.assertTrue(G.allowed("codex"))
        self.assertFalse(G.allowed("claude-code"))

    def test_a_worker_and_a_run_cannot_loosen_a_guard(self):
        self.assertEqual(G.refuse_here({}, self.tmp), "")
        self.assertIn("only the user", G.refuse_here({"WEAVE_ROLE": "implementer"}, self.tmp))
        self.assertIn("only the user", G.refuse_here({G.NOBODY: "1"}, self.tmp))
        (self.tmp / "wt" / ".weave" / "brief").mkdir(parents=True)
        (self.tmp / "wt" / "src").mkdir()
        self.assertIn("only the user", G.refuse_here({}, self.tmp / "wt" / "src"))


class FoundTests(Case):
    def test_a_stray_key_counts_only_without_the_lock(self):
        env = {"ANTHROPIC_API_KEY": FAKE}
        self.assertEqual(G.found("claude-code", (), env), ["ANTHROPIC_API_KEY in the environment"])
        self.assertIn("weave settings spending on", G.why_not("claude-code", (), env))
        self.assertNotIn(FAKE, G.why_not("claude-code", (), env))
        self.assertEqual(G.why_not("claude-code", (), {}), "")
        G.lock(True)
        self.assertEqual(G.why_not("claude-code", (), env), "")

    def test_a_project_that_puts_a_key_back_is_named_with_the_lock_on_too(self):
        G.lock(True)
        for name, d in (("settings.json", {"env": {"ANTHROPIC_AUTH_TOKEN": FAKE}}), ("settings.local.json", {"apiKeyHelper": "x"}),
                        ("settings.json", {"env": {"CLAUDE_CODE_USE_VERTEX": "1"}})):
            f = self.tmp / "repo" / ".claude" / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(d))
            self.assertIn(str(f), G.why_not("claude-code", [self.tmp / "repo"], {}))
            f.unlink()
        self.assertEqual(G.why_not("claude-code", [self.tmp / "repo"], {}), "")

    def test_codex_and_antigravity(self):
        self.assertEqual(G.found("codex", (), {}), [])
        (self.tmp / ".codex").mkdir()
        (self.tmp / ".codex" / "config.toml").write_text('model_provider = "other"\n')
        self.assertIn("model_provider = other", G.why_not("codex", (), {}))
        f = G.antigravity_settings()
        f.parent.mkdir(parents=True)
        f.write_text('{"useG1Credits": true, "modelProvider": "gemini"}')
        self.assertEqual(len(G.found("antigravity", (), {})), 2)
        f.write_text('{"useG1Credits": false}')
        self.assertEqual(G.found("antigravity", (), {}), [])

    def test_allowed_means_no_reason_against(self):
        G.allow("claude-code", True)
        self.assertEqual(G.why_not("claude-code", (), {"ANTHROPIC_API_KEY": FAKE}), "")


class RouteTests(Case):
    """An attended Session: refused when it might cost money, and used when nothing can be read (the user is there)."""

    def test_credits_are_named_and_a_reading_is_asked_for_only_now_and_then(self):
        for charges, want in (("credits are on", "it might cost money: credits are on"), ("", "")):
            (self.tmp / ".weave/allowances.json").unlink(missing_ok=True)
            with mock.patch.object(G.AL, "read", return_value=G.AL.Reading("codex", charges=charges, windows=[G.AL.Window(300, 1, 0)], at=G.time.time())) as asked:
                for _ in range(2):
                    self.assertTrue(G.may_cost("codex", "codex").startswith(want))
                    self.assertEqual(bool(G.may_cost("codex", "codex")), bool(want))
                self.assertEqual(asked.call_count, 1)

    def test_one_that_cannot_be_read_or_checked_is_used_with_the_user_there(self):
        with mock.patch.object(G.AL, "read", return_value=G.AL.Reading("codex", error="no answer")):
            self.assertEqual(G.may_cost("codex", "codex"), "")
        self.assertEqual(G.may_cost("cursor", "cursor-agent"), "")

    def test_another_computer_checks_itself_but_the_project_goes_along(self):
        self.write({"env": {"ANTHROPIC_API_KEY": FAKE}})
        p = self.tmp / "proj/.claude/settings.json"
        p.parent.mkdir(parents=True)
        self.assertEqual(G.why_project("claude-code", [self.tmp / "proj"]), "")
        p.write_text(json.dumps({"apiKeyHelper": "echo x"}))
        self.assertIn("apiKeyHelper in", G.why_project("claude-code", [self.tmp / "proj"]))

    def test_what_another_computer_says_of_its_guards(self):
        self.assertIn("not known", G.there("box", {}))
        with mock.patch.object(G, "found", return_value=["ANTHROPIC_API_KEY in /home/x"]):
            d = G.summary(["claude-code", "opencode"])
        self.assertNotIn("/home", json.dumps(d))
        line = G.there("box", d)
        for x in ("the lock is off", "paid use off", "found for claude-code", "can't check opencode", "on box: weave settings spending on"):
            self.assertIn(x, line)


class WorkerTests(Case):
    def test_a_workers_folder_is_known_before_its_note(self):
        (self.tmp / "wt/.weave").mkdir(parents=True)
        self.assertEqual(G.refuse_here({}, self.tmp / "wt"), "")
        (self.tmp / "wt/.weave/worker").write_text("x")
        self.assertIn("a worker's", G.refuse_here({}, self.tmp / "wt"))

    def test_with_paid_use_allowed_a_key_stays_out_while_the_subscription_has_room(self):
        now = G.time.time()
        reading = lambda used: G.AL.Reading("claude-code", windows=[G.AL.Window(300, used, now + 3600)], at=now)  # noqa: E731
        self.assertIn("ANTHROPIC_API_KEY", G.left_out("claude-code"))
        with mock.patch.object(G, "allowed", return_value=True):
            for r, keeps in ((reading(10), False), (reading(100), True), (G.AL.Reading("claude-code", error="no sign-in"), True), (None, True)):
                with mock.patch.object(G.AL, "last", return_value=r):
                    self.assertEqual(G.left_out("claude-code") == [], keeps)

    def test_a_codex_profile_that_bills_another_provider(self):
        d = self.tmp / "cx"
        d.mkdir()
        (d / "config.toml").write_text('profile = "work"\n[profiles.work]\nmodel_provider = "azure"\n')
        self.assertIn("azure", " ".join(G.found("codex", [], {"CODEX_HOME": str(d)})))
        (d / "config.toml").write_text('openai_base_url = "https://example.com"\n')
        self.assertIn("openai_base_url", " ".join(G.found("codex", [], {"CODEX_HOME": str(d)})))

    def test_a_project_that_needs_a_blanked_key_is_named(self):
        subprocess.run(["git", "init", "-q", str(self.tmp / "p")], check=True)
        (self.tmp / "p/app.py").write_text("key = os.environ['ANTHROPIC_API_KEY']\n")
        self.assertEqual(G.project_line(self.tmp / "p"), "")
        subprocess.run(["git", "add", "-A"], cwd=self.tmp / "p", check=True)
        self.assertIn("mention ANTHROPIC_API_KEY", G.project_line(self.tmp / "p"))


class CommandTests(Case):
    def loom(self, *args, env=None, cwd=None):
        return subprocess.run([sys.executable, str(RUN_LOOM), "guard", *args], cwd=cwd or self.tmp, env={**os.environ, **(env or {})}, capture_output=True, encoding="utf-8")

    def test_the_state_of_the_lock_explains_what_an_app_is(self):
        for state in (None, "on"):
            if state:
                G.lock(True)
            out = "\n".join(G.lines(["claude-code"], {}))
            self.assertEqual(out.count(AL.PLAIN["app"]), 1, out)

    def test_nothing_changes_before_a_yes(self):
        text = self.write({"theme": "dark"})
        r = self.loom("--on")
        self.assertEqual((r.returncode, self.file.read_text()), (0, text), r.stderr)
        self.assertIn("env.ANTHROPIC_API_KEY: not there", r.stdout)
        self.assertIn("spending on --yes", r.stdout)
        self.assertIn("The lock is on", self.loom("--on", "--yes").stdout)
        self.assertIn("nothing to change", self.loom("--on").stdout)
        self.loom("--off", "--yes")
        self.assertEqual(self.file.read_text(), text)

    def test_paid_use_needs_the_users_word_and_never_comes_from_a_worker(self):
        self.assertIn("Nothing has changed", self.loom("--paid", "claude-code").stdout)
        self.assertFalse(G.allowed("claude-code"))
        for env in ({"WEAVE_ROLE": "implementer"}, {G.NOBODY: "1"}):
            r = self.loom("--paid", "claude-code", "--yes", env=env)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(G.allowed("claude-code"))
            self.assertEqual(self.loom("--unpaid", "claude-code", env=env).returncode, 0)      # tightening is always allowed
        r = self.loom("--paid", "claude-code", "--yes")
        self.assertIn("Set a limit with the provider", r.stdout)
        self.assertTrue(G.allowed("claude-code"))
        self.loom("--unpaid", "claude-code")
        self.assertFalse(G.allowed("claude-code"))
        self.assertEqual(self.loom("--paid", "nonsense", "--yes").returncode, 2)

    def test_no_key_is_ever_written_or_printed(self):
        self.write({})
        env = {"ANTHROPIC_API_KEY": FAKE}
        said = "".join(r.stdout + r.stderr for r in (self.loom(env=env), self.loom("--on", "--yes", env=env), self.loom("--paid", "claude-code", "--yes", env=env), self.loom(env=env)))
        kept = "".join(p.read_text(errors="replace") for p in (self.tmp / ".weave").rglob("*") if p.is_file())
        self.assertNotIn(FAKE, said + kept)


if __name__ == "__main__":
    unittest.main()
