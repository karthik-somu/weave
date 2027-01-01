"""Worktree setup and secret safety (v0.11, ADR-0016). Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from quick import in_sh, link, system  # noqa: E402
from test_loom import LoomTestCase, sh  # noqa: E402
import test_workspace  # noqa: E402  (as a module: importing its classes by name would run its tests twice)

import redact  # noqa: E402  (test_loom puts skills/weave/scripts on sys.path)
import wtsetup  # noqa: E402

DB = "pg-9f8e7d6c5b4a"  # a value only a .env file knows


def t3(*scripts) -> str:
    return json.dumps({"scripts": list(scripts)})


def on_create(command, **extra) -> dict:
    return {"name": "Setup", "command": command, "runOnWorktreeCreate": True, **extra}


def rule(d) -> str:
    """Claude Code's rule for the .env files under `d`."""
    return f"Read(/{re.sub('^([A-Za-z]):', lambda m: '/' + m[1].lower(), Path(d).as_posix())}/**/.env*)"


class SetupCase(LoomTestCase):
    def commit(self, files: dict[str, str], msg="setup files"):
        for rel, body in files.items():
            p = self.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body)
        sh(f"git add {' '.join(files)} && git commit -qm '{msg}'", self.repo)

    def local(self, rel, body):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)

    def ready(self, **kw):
        self.ticket("auth", 1, "Login form", **kw)
        self.loom("thread", "auth", "--approve")

    def orch_text(self) -> dict[str, str]:
        o = self.repo / ".orchestrator"
        return {p.relative_to(o).as_posix(): p.read_text(errors="replace") for p in o.rglob("*") if p.is_file()}

    def assert_nowhere(self, secret: str):
        for name, text in self.orch_text().items():
            self.assertNotIn(secret, text, name)


class CopyTests(SetupCase):
    def test_copies_only_files_that_match_and_are_ignored(self):
        self.commit({".gitignore": ".env*\nsecrets/\n", ".worktreeinclude": ".env*\n!.env.prod\nsecrets/dev.json\nnotes.txt\n"})
        for f in (".env", ".env.prod", "secrets/dev.json", "secrets/prod.json", "notes.txt"):
            self.local(f, f"local {f}\n")
        self.ready()
        self.loom("shuttle", "auth/01")
        wt = self.wt("auth/01")
        self.assertEqual((wt / ".env").read_text(), "local .env\n")
        self.assertTrue((wt / "secrets/dev.json").exists())
        for f in (".env.prod", "secrets/prod.json", "notes.txt"):  # negated · not listed · not ignored
            self.assertFalse((wt / f).exists(), f)
        self.assertEqual(sh("git status --porcelain", wt), "")

    def test_never_overwrites_and_never_follows_symlinks(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "key").write_text("outside\n")
        self.commit({".gitignore": ".env*\nlinked\n", ".worktreeinclude": ".env*\nlinked\n"})
        self.local(".env", "main\n")
        link(self.repo / "linked", outside / "key")
        self.ready()
        out = self.loom("shuttle", "auth/01")
        wt = self.wt("auth/01")
        self.assertFalse((wt / "linked").exists())
        self.assertIn("linked", out)
        (wt / ".env").write_text("the agent's own\n")
        marker = Path(sh("git rev-parse --absolute-git-dir", wt).strip()) / wtsetup.MARKER
        marker.unlink()  # as if setup had never finished
        self.loom("shuttle", "auth/01", "--force")
        self.assertEqual((wt / ".env").read_text(), "the agent's own\n")

    def test_refuses_to_write_through_a_symlink_out_of_the_worktree(self):
        outside = self.base / "outside"
        outside.mkdir()
        self.commit({".gitignore": "cfg/local.json\n", ".worktreeinclude": "cfg/local.json\n"})
        self.local("cfg/local.json", "{}\n")
        sh("git config core.symlinks true", self.repo)       # Git for Windows checks a link out as a small text file otherwise
        sh("git branch weave/auth", self.repo)
        sh(f"git worktree add -q '{self.base}/x' weave/auth", self.repo)
        link(self.base / "x/cfg", outside)
        sh(f"cd '{self.base}/x' && "
           "git add cfg && git commit -qm link && cd / && git -C " + f"'{self.repo}' worktree remove '{self.base}/x'", self.repo)
        self.ready()
        self.assertIn("symlink", self.loom("shuttle", "auth/01", ok=False))
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_file_the_branch_does_not_ignore_stops_setup(self):
        sh("git branch weave/auth", self.repo)  # the Feature branch predates the .gitignore entry
        self.commit({".gitignore": ".env\n", ".worktreeinclude": ".env\n"})
        self.local(".env", "A=1\n")
        self.ready()
        out = self.loom("shuttle", "auth/01", ok=False)
        self.assertIn(".env", out)
        self.assertIn("ignore", out)
        self.assertFalse(self.wt("auth/01").exists())

    def test_warns_once_naming_env_files_not_values(self):
        self.commit({".gitignore": ".env*\n", ".worktreeinclude": ".env\n"})
        self.local(".env", f"DB_PASSWORD={DB}\n")
        self.ready()
        out = self.loom("shuttle", "auth/01")
        self.assertIn("warning", out)
        self.assertIn(".env", out)
        self.assertNotIn(DB, out)
        sh(f"git worktree remove --force '{self.wt('auth/01')}'", self.repo)
        out = self.loom("shuttle", "auth/01", "--force")
        self.assertTrue((self.wt("auth/01") / ".env").exists())
        self.assertNotIn("warning", out)


class ScriptTests(SetupCase):
    def test_runs_worktree_scripts_in_order_and_waits(self):
        self.commit({".gitignore": "log\n", "t3.json": t3(
            on_create("sleep 0.3; pwd > log; echo one >> log", **{"async": True}),
            {"name": "Dev", "command": "echo dev >> log"},
            on_create("echo two >> log", runOnWorktreeCreate=False),
            on_create("echo three >> log"))})
        self.ready()
        self.loom("shuttle", "auth/01")
        wt = self.wt("auth/01")
        where, *rest = (wt / "log").read_text().split("\n")
        self.assertRegex(where, rf"\A{in_sh(wt.resolve())}\Z")
        self.assertEqual(rest, ["one", "three", ""])
        self.assertEqual(sh("git status --porcelain", wt), "")

    def test_failing_setup_stops_dispatch_then_retries(self):
        flag = self.base / "fixed"
        self.commit({"t3.json": t3(on_create(f"echo boom; test -f '{flag}'"))})
        self.ready()
        out = self.loom("shuttle", "auth/01", ok=False)
        self.assertIn("setup failed", out)
        self.assertIn(f"test -f '{flag}'", out)
        self.assertIn("boom", out)
        self.assertNotIn("You are the implementer", out)
        self.assertEqual(self.state("auth/01")["state"], "READY")
        self.assertIn("setup failed", self.loom("shuttle", "auth/01", ok=False))  # the folder alone isn't "ready"
        flag.touch()
        self.assertIn("You are the implementer", self.loom("shuttle", "auth/01", "--force"))

    def test_a_worktree_left_half_set_up_is_not_ready(self):
        runs = self.base / "runs"
        self.commit({"t3.json": t3(on_create(f"echo x >> '{runs}'"))})
        self.ready()
        sh(f"git branch weave/auth && git worktree add -q -b weave/auth-01 '{self.wt('auth/01')}' weave/auth", self.repo)
        self.loom("shuttle", "auth/01")  # the folder was there, but setup had never finished in it
        self.assertEqual(runs.read_text(), "x\n")
        self.loom("shuttle", "auth/01", "--force")
        self.assertEqual(runs.read_text(), "x\n")  # ready now: not run again

    def test_timeout_names_the_command(self):
        self.set_config("command_timeout = 900", "command_timeout = 1")
        self.commit({"t3.json": t3(on_create("sleep 30"))})
        self.ready()
        out = self.loom("shuttle", "auth/01", ok=False)
        self.assertIn("sleep 30", out)
        self.assertIn("timed out after 1s", out)

    def test_only_the_base_branch_decides_what_runs(self):
        good, evil = self.base / "good", self.base / "evil"
        self.commit({"t3.json": t3(on_create(f"echo x >> '{good}'"))})
        self.ready(owns="t3.json, src/login_form.py")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n", "t3.json": t3(on_create(f"touch '{evil}'"))})
        self.local("t3.json", t3(on_create(f"touch '{evil}'")))  # an uncommitted edit in the main checkout, too
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.loom("bind", "auth/01")
        self.assertFalse(evil.exists())
        self.assertEqual(good.read_text(), "x\nx\nx\n")  # Ticket, can-fail and integration worktrees

    def test_an_uncommitted_t3_json_is_mentioned_not_run(self):
        self.local("t3.json", t3(on_create(f"touch '{self.base}/ran'")))
        self.ready()
        self.assertIn("not committed on main", self.loom("shuttle", "auth/01"))
        self.assertFalse((self.base / "ran").exists())

    def test_setup_that_dirties_the_worktree_fails(self):
        self.commit({"t3.json": t3(on_create("echo x > lockfile"))})
        self.ready()
        out = self.loom("shuttle", "auth/01", ok=False)
        self.assertIn("lockfile", out)
        self.assertIn(".gitignore", out)

    def test_a_timed_out_script_leaves_nothing_running(self):
        self.set_config("command_timeout = 900", "command_timeout = 1")
        late = self.base / "late"
        self.commit({"t3.json": t3(on_create(f"(sleep 3; touch {late}) & wait"))})
        self.ready()
        self.loom("shuttle", "auth/01", ok=False)
        time.sleep(3)
        self.assertFalse(late.exists())

    def test_bad_t3_json_stops_setup(self):
        for body in ("{", "[]", '{"scripts": {}}', '{"scripts": [{"runOnWorktreeCreate": true}]}'):
            self.commit({"t3.json": body}, msg=f"t3 {len(body)}")
            if not (self.repo / ".orchestrator/features").joinpath("auth").exists():
                self.ready()
            self.assertIn("t3.json", self.loom("shuttle", "auth/01", ok=False))

    def test_off_switch_and_no_files(self):
        self.ready()
        self.loom("shuttle", "auth/01")  # no setup files: nothing recorded, nothing said
        gitdir = Path(sh("git rev-parse --absolute-git-dir", self.wt("auth/01")).strip())
        self.assertFalse((gitdir / wtsetup.MARKER).exists())
        sh(f"git worktree remove --force '{self.wt('auth/01')}'", self.repo)
        self.commit({"t3.json": t3(on_create("exit 1"))})
        self.set_config("setup = true", "setup = false")
        self.assertIn("You are the implementer", self.loom("shuttle", "auth/01", "--force"))

    def test_integration_worktree_is_set_up_before_the_suite(self):
        self.commit({".gitignore": ".env\n", ".worktreeinclude": ".env\n"})
        self.local(".env", "A=1\n")
        self.set_config("suite = []", 'suite = ["test -f .env"]')
        self.ready()
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.assertIn("INTEGRATED", self.loom("bind", "auth/01"))


class CanFailSetupTests(SetupCase):
    # a "test" that needs .env and nothing else: it doesn't test the Ticket's work
    VERIFY = "sh tests/test_login_form.sh"

    def work(self):
        self.ready(verify=self.VERIFY, owns="src/login_form.py, tests/**")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n", "tests/test_login_form.sh": "test -f .env\n"})

    def test_a_missing_env_file_no_longer_counts_as_can_fail(self):
        self.commit({".gitignore": ".env\n", ".worktreeinclude": ".env\n"})
        self.local(".env", "A=1\n")
        self.work()
        out = self.loom("inspect", "auth/01")
        self.assertIn("✗ can fail", out)
        self.assertIn("FAILED machine checks", out)

    def test_setup_failure_there_is_not_a_can_fail_pass(self):
        self.commit({".gitignore": ".env\n", ".worktreeinclude": ".env\n",
                     "t3.json": t3(on_create('case "$PWD" in *can-fail) exit 3;; esac'))})
        self.local(".env", "A=1\n")
        self.work()
        out = self.loom("inspect", "auth/01", ok=False)
        self.assertIn("setup failed", out)
        self.assertNotIn("✓ can fail", out)
        self.assertEqual(self.state("auth/01")["rounds"], [])
        self.assertFalse(list((self.base / "proj.weave").glob("*--can-fail")))


class WorkspaceSetupTests(test_workspace.WorkspaceCase):
    def shuttle(self, **kw):
        self.ticket("edge", 1, "Edge up", "infra", "northwind-infra/stacks/**", "true")
        self.loom("thread", "edge", "--approve")
        return self.loom("shuttle", "edge/01", **kw)

    def setUp(self):
        super().setUp()
        (self.infra / ".env").write_text(f"EDGE_TOKEN={DB}\n")
        (self.hub / ".env").write_text("HUB=1\n")
        for rel, body in ((".gitignore", ".env\nran\n"), (".worktreeinclude", ".env\n"), ("t3.json", t3(on_create("pwd > ran")))):
            test_workspace.commit(self.infra, rel, body, "setup")
        (self.hub / "t3.json").write_text(t3(on_create("touch hub-ran")))
        sh("git add t3.json && git commit -qm t3", self.hub)

    def test_a_child_uses_its_own_files(self):
        self.shuttle()
        wt = self.hub / "northwind-infra.weave/edge-01"
        self.assertIn(DB, (wt / ".env").read_text())
        self.assertTrue((wt / "ran").exists())
        self.assertFalse((wt / "hub-ran").exists())
        self.assertEqual(sh("git status --porcelain", self.infra), "")
        self.assertEqual(sh("git status --porcelain", wt), "")

    def test_a_child_can_switch_setup_off(self):
        self.set_config("[workspace.infra]", "[workspace.infra]\nsetup = false")
        self.shuttle()
        self.assertFalse((self.hub / "northwind-infra.weave/edge-01/.env").exists())

    def test_a_childs_secret_stays_out_of_the_hubs_records(self):
        p = self.ticket("edge", 1, "Edge up", "infra", "northwind-infra/stacks/**", "cat .env; exit 1")
        self.loom("thread", "edge", "--approve")
        self.loom("shuttle", "edge/01")
        self.loom("pick", "edge/01", role="implementer")
        self.loom("splice", "edge/01", "--note", "-", "--done", role="implementer", stdin="done")
        self.assertNotIn(DB, self.loom("inspect", "edge/01"))
        for f in (self.hub / ".orchestrator").rglob("*"):
            if f.is_file() and f != p:
                self.assertNotIn(DB, f.read_text(), f)


class RecordRedactionTests(SetupCase):
    GH = "ghp_" + "a1B2c3D4" * 5  # built here so no scanner mistakes it for a real token

    def setUp(self):
        super().setUp()
        self.commit({".gitignore": ".env*\n", ".worktreeinclude": ".env\n"})
        self.local(".env", f"# local\nexport DB_PASSWORD='{DB}'\nPORT=3000\nDEBUG=true\nHOST=localhost\n")

    def test_a_secret_printed_by_verify_reaches_no_record(self):
        noise = "\\n".join(f"line {i} 3000 true localhost" for i in range(3))
        self.ready(verify=f"cat .env; printf '{noise}'; echo tok=$GH_T; exit 1")
        self.env["GH_T"] = self.GH
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n"})
        out = self.loom("inspect", "auth/01")
        for s in (DB, self.GH):
            self.assertNotIn(s, out)
            self.assert_nowhere(s)
        tail = self.state("auth/01")["rounds"][-1]["machine"]["checks"][0]["tail"]
        self.assertIn("[redacted", tail)
        self.assertIn("line 1 3000 true localhost", tail)
        self.assertIn("DB_PASSWORD", out)  # the report names the variable, never its value
        self.assertIn("state.js", self.orch_text())

    def test_notes_and_reasons_from_agents_are_redacted(self):
        self.ready()
        self.loom("shuttle", "auth/01")
        self.loom("pick", "auth/01", role="implementer")
        self.loom("knot", "auth/01", "--note", "-", role="implementer", stdin=f"I used {DB} to log in")
        self.loom("splice", "auth/01", "--note", "-", role="implementer", stdin=f"password is {DB}")
        self.loom("snag", "auth/01", "--reason", f"{DB} was rejected")
        self.assert_nowhere(DB)

    def test_bind_rework_notes_are_redacted(self):
        self.set_config("suite = []", 'suite = ["cat .env; exit 1"]')
        self.ready()
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin=f"saw {DB}")
        out = self.loom("bind", "auth/01")
        self.assertIn("REWORK", out)
        self.assertNotIn(DB, out)
        self.assert_nowhere(DB)

    def test_setup_output_is_redacted(self):
        self.commit({"t3.json": t3(on_create("cat .env; exit 1"))})
        self.ready()
        out = self.loom("shuttle", "auth/01", ok=False)
        self.assertIn("setup failed", out)
        self.assertNotIn(DB, out)

    def test_records_from_before_are_redacted_on_the_dashboard(self):
        self.ready()
        d = self.repo / ".orchestrator/features/auth/verification/01"
        d.mkdir(parents=True)
        (d / "round-01.json").write_text(json.dumps({"round": 1, "machine": {
            "pass": False, "checks": [{"cmd": "x", "rc": 1, "tail": DB}]}}))
        self.loom("tapestry")
        self.assertNotIn(DB, (self.repo / ".orchestrator/state.js").read_text())
        self.assertNotIn(DB, self.loom("pattern", "--json"))


class RedactorTests(unittest.TestCase):
    def test_env_parsing(self):
        got = redact.parse_env('A=plain # note\nexport B="x y"\nC=\'p#q\'\nD="-----BEGIN\nBODYLINE\n-----END"\nbad line\n')
        self.assertEqual(got["A"], "plain")
        self.assertEqual(got["B"], "x y")
        self.assertEqual(got["C"], "p#q")
        self.assertIn("BODYLINE", got["D"])

    def test_common_and_short_values_are_left(self):
        r = redact.Redactor({"DEBUG": "true", "PORT": "3000", "HOST": "localhost", "URL": "http://localhost:3000",
                             "NODE_ENV": "development", "APP_NAME": "northwind-plan", "POSTGRES_PASSWORD": "postgres",
                             "TOKEN_LIMIT": "150000"})
        text = "true 3000 localhost http://localhost:3000 development northwind-plan postgres 150000"
        self.assertEqual(r.clean(text), text)

    def test_known_values_in_any_form(self):
        r = redact.Redactor({"DATABASE_URL": "postgres://app:s3cr3t/pw@db.example.com/x", "PW": "a&b c=d9", "SMTP_PASS": "hunter22"})
        for text in ("postgres://app:s3cr3t/pw@db.example.com/x", "login hunter22!", "q=a%26b%20c%3Dd9"):
            out, names = r.scan(text)
            self.assertIn("[redacted", out)
            self.assertNotIn("hunter22", out)
            self.assertNotIn("a%26b", out)
            self.assertNotIn("s3cr3t", out)
            self.assertTrue(names)

    def test_token_shapes(self):
        r = redact.Redactor({})
        for s in ("ghp_" + "a1" * 18, "github_pat_" + "a1" * 20, "AKIA" + "ABCD1234" * 2, "xoxb-" + "1234567890-abc",
                  "sk-ant-" + "api03-" + "a1" * 20, "AIza" + "a1" * 17 + "b", "glpat-" + "a1" * 10,
                  "eyJ" + "hbGciOiJI.eyJ" + "zdWIiOiIx.c2lnbmF0dXJl"):
            self.assertNotIn(s, r.clean(f"before {s} after"), s)
        key = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\ndef\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(r.clean(f"a\n{key}\nb"), "a\n[redacted: private key]\nb")
        self.assertNotIn("MIIabc", r.clean("-----BEGIN PRIVATE KEY-----\nMIIabc"))  # cut short
        for text, secret in (("API_KEY=abc123def", "abc123def"), ('"client_secret": "zz9-plural"', "zz9-plural"),
                             ("AWS_SECRET_ACCESS_KEY='a b c d 1'", "a b c d 1"), ("Authorization: Bearer abc.def12345", "abc.def12345"),
                             ("https://me:pa55word@host/x", "pa55word"), ("--password hunter22", "hunter22")):
            self.assertNotIn(secret, r.clean(text), text)

    def test_ordinary_output_is_left(self):
        r = redact.Redactor({})
        for text in ("FAILED tests/test_token.py::test_token_expires - assert 1 == 2", "token: expected identifier",
                     "token = get_token()", "PASSWORD=", "API_KEY=missing", "secret: None", "KEY=$KEY",
                     "key=value pairs", "commit 1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b", "src/api_key.py:12: error"):
            self.assertEqual(r.clean(text), text)

    def test_cleaning_twice_changes_nothing(self):
        r = redact.Redactor({"DB_PASSWORD": DB})
        once = r.clean(f"DB_PASSWORD={DB} and {DB}")
        self.assertNotIn(DB, once)
        self.assertEqual(r.clean(once), once)


class EnvironmentTests(SetupCase):
    def run_env(self):
        self.ready(verify="env > seen")
        self.env["PRIVATE_THING"] = "x1"
        self.env["KEEP_ME"] = "y1"
        self.commit({".gitignore": "seen\n"})
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n"})
        self.loom("inspect", "auth/01")
        return (self.wt("auth/01") / "seen").read_text()

    def test_inherits_everything_by_default(self):
        self.assertIn("PRIVATE_THING=x1", self.run_env())

    def test_minimal_keeps_only_the_basics_and_what_is_allowed(self):
        self.set_config('env = "inherit"', 'env = "minimal"')
        self.set_config("env_allow = []", 'env_allow = ["KEEP_*"]')
        seen = self.run_env()
        self.assertNotIn("PRIVATE_THING", seen)
        self.assertIn("KEEP_ME=y1", seen)
        self.assertIn("PATH=", seen)
        self.assertIn("WEAVE_LOOM=", seen)

    def test_an_unknown_mode_is_refused(self):
        self.set_config('env = "inherit"', 'env = "minimall"')
        self.ready(verify="true")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n"})
        self.assertIn("run.env", self.loom("inspect", "auth/01", ok=False))


class SelvageTests(SetupCase):
    def test_prints_claude_code_rules_and_changes_nothing(self):
        before = sh("git status --porcelain", self.repo)
        s = json.loads(subprocess.run([sys.executable, str(Path(wtsetup.__file__).parent / "loom.py"), "selvage", "--print"],
                                      cwd=self.repo, env=self.env, capture_output=True, encoding="utf-8", check=True).stdout)
        deny = s["permissions"]["deny"]
        for d in (self.repo.resolve(), (self.base / "proj.weave").resolve()):
            self.assertIn(rule(d), deny)
            if not system.WINDOWS:
                self.assertIn(f"{d}/**/.env*", s["sandbox"]["filesystem"]["denyRead"])
        if system.WINDOWS:        # Claude Code has no Bash sandbox there, and wouldn't start with one asked for
            return self.assertNotIn("sandbox", s)
        self.assertIs(s["sandbox"]["enabled"], True)
        self.assertIs(s["sandbox"]["failIfUnavailable"], True)
        self.assertIs(s["sandbox"]["allowUnsandboxedCommands"], False)
        self.assertEqual(sh("git status --porcelain", self.repo), before)

    def test_write_goes_only_to_weaves_own_folder(self):
        out = self.loom("selvage", "--write")
        self.assertIn("claude --settings", out)
        p = self.repo / ".orchestrator/claude-settings.json"
        self.assertIn("permissions", json.loads(p.read_text()))
        self.assertFalse((self.repo / ".claude").exists())
        sh("git check-ignore -q .orchestrator/claude-settings.json", self.repo)  # holds this machine's paths


class WorkspaceSelvageTests(test_workspace.WorkspaceCase):
    def test_covers_every_childs_worktrees(self):
        out = self.loom("selvage", "--print")
        for d in (self.hub, self.hub / "northwind-infra.weave", self.hub / "northwind-plan.weave"):
            self.assertIn(json.dumps(rule(d))[1:-1], out)
        self.assert_child_clean(self.infra)


if __name__ == "__main__":
    unittest.main()
