"""v0.33: tests that need a project's secrets run outside the agent, and only redacted results come back (ADR-0016).
Every secret here is made up. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from quick import link, sh, system
from test_hidden import FAKE, Case as Base

import blocks as BL  # noqa: E402
import errand as E  # noqa: E402
import hidden as HI  # noqa: E402
import loom as L  # noqa: E402

SHOW = "python3 show.py"
SHOW_PY = """import base64, os, pathlib
v = pathlib.Path('.env').read_text().split('=')[1].strip()
print('plain', v); print('b64', base64.b64encode(('user:' + v).encode()).decode()); print('hex', v.encode().hex())
print('branch', pathlib.Path('app.py').read_text().strip()); print('here', os.getcwd())
"""


class Case(Base):
    def setUp(self):
        super().setUp()
        self.put(".env")
        self.put("show.py", SHOW_PY)
        sh("git add -A && git commit -qm show", self.root)
        self.trees.mkdir()
        self.wt = self.trees / "auth-01"
        sh(f"git worktree add -q '{self.wt.as_posix()}' -b auth", self.root)
        self.d = self.approve(commands=[SHOW, "exit 3"])

    def approve(self, **kw):
        d = super().approve(**kw)
        for r in d["repos"].values():
            r["base"] = "main"
        HI.save(d)
        return d

    def left(self) -> list[Path]:
        return [p for p in E.work_dir().rglob("*") if p.is_file() and p.name not in ("lock", "step.lock")]


class RunTests(Case):
    def test_an_approved_test_gets_the_secret_and_the_agent_only_redacted_output(self):
        (self.wt / "app.py").write_text("x = 'not committed yet'\n")
        r = E.run(self.wt, SHOW)
        self.assertEqual(r.rc, 0, r.out)
        self.assertIn("plain [redacted: API_KEY]", r.out)
        self.assertIn("branch x = 'not committed yet'", r.out)
        self.assertEqual(r.names, ["API_KEY"])
        for v in (FAKE, FAKE.encode().hex(), base64.b64encode(("user:" + FAKE).encode()).decode()[10:-4]):
            self.assertNotIn(v, r.out)
        self.assertEqual(self.left(), [])
        self.assertFalse((self.wt / ".env").exists())

    def test_the_checkout_and_its_repo_stay_as_they_were(self):
        (self.wt / "new.txt").write_text("n")
        look = lambda: (sh("git status --porcelain", self.wt), sh("git for-each-ref && git worktree list", self.root))  # noqa: E731
        was = look()
        E.run(self.wt, SHOW)
        self.assertEqual(look(), was)

    def test_it_works_from_the_main_checkout_too_and_never_commits_a_hidden_file(self):
        self.assertEqual(E.run(self.root, SHOW).rc, 0)
        self.put("plain.secret", f"K={FAKE}")            # git doesn't ignore this one
        d = self.approve(files=[".env", "plain.secret"], commands=[SHOW])
        sha = E.snapshot(self.root, d)
        self.assertEqual([f for f in sh(f"git ls-tree -r --name-only {sha}", self.root).split() if f in d["files"]], [])
        self.assertEqual(E.run(self.root, SHOW).rc, 0)

    def test_values_in_other_kinds_of_files_are_taken_out_too(self):
        self.put("secrets.yml", "db:\n  password: hunter2xyzQ9\n  phrase: correcthorse\n")
        self.put(".pgpass", "db.local:5432:shop:me:Zx81kkqP0w\n")
        self.put(".netrc", "machine x.test login me password qq77LLmmA1\n")
        self.put("key.json", '{"k": 12345678901, "secret": "abcXYZ99"}')
        show = "cat secrets.yml .pgpass .netrc key.json"
        self.approve(files=[".env", "secrets.yml", ".pgpass", ".netrc", "key.json"], commands=[show])
        r = E.run(self.wt, show)
        self.assertEqual(r.rc, 0, r.out)
        for v in ("hunter2xyzQ9", "correcthorse", "Zx81kkqP0w", "qq77LLmmA1", "abcXYZ99"):
            self.assertNotIn(v, r.out)

    def test_a_secret_file_that_is_a_link_to_outside_the_project_still_works(self):
        out = self.tmp / "elsewhere.env"
        out.write_text(f"API_KEY={FAKE}\n")
        (self.root / ".env").unlink()
        link(self.root / ".env", out)
        r = E.run(self.wt, SHOW)
        self.assertEqual(r.rc, 0, r.out)
        self.assertNotIn(FAKE, r.out)

    def test_a_hidden_file_that_an_agent_staged_is_left_out(self):
        (self.wt / ".env").write_text("API_KEY=mine\n")
        sh("git add -f .env", self.wt)
        r = E.run(self.wt, SHOW)
        self.assertEqual(r.rc, 0, r.out)
        self.assertIn("[redacted", r.out)

    def test_commands_get_only_the_variables_the_project_lets_through(self):
        cmd = "echo a=$PLAIN_ONE b=$PLAIN_TWO"
        self.approve(commands=[cmd])
        d = HI.of(self.root)
        next(iter(d["repos"].values()))["env"] = ["PATH", "HOME", "PLAIN_TWO"]
        HI.save(d)
        with mock.patch.dict(os.environ, {"PLAIN_ONE": "one", "PLAIN_TWO": "two"}):
            self.assertEqual(E.run(self.wt, cmd).out.strip(), "a= b=two")

    def test_git_runs_no_program_that_an_agent_named(self):
        """The agent can write in its worktree, so it can point git at settings of its own there."""
        ran = self.tmp / "ran"
        fake = self.tmp / "fake"
        name = sh("git rev-parse --git-dir", self.wt).strip().rsplit("/", 1)[-1]
        sh(f"cp -R '{(self.root / '.git').as_posix()}' '{fake.as_posix()}'", self.root)
        for k in ("core.fsmonitor", "filter.x.clean"):
            sh(f"git --git-dir='{fake.as_posix()}' config {k} \"touch '{ran.as_posix()}'; cat\"", self.root)
        was = (self.wt / ".git").read_text()
        (self.wt / ".gitattributes").write_text("*.py filter=x\n")
        (self.wt / "app.py").write_text("y = 1\n")
        (self.wt / ".git").unlink()                  # git hides it on Windows, and then it can't be written over
        (self.wt / ".git").write_text(f"gitdir: {(fake / 'worktrees' / name).as_posix()}\n")
        for go in (lambda: E.run(self.wt, SHOW), lambda: L.git(self.wt, "status", "--porcelain"),
                   lambda: E.runtime.facts(self.wt), lambda: HI.workspace._git(self.wt, "ls-files", "--others")):
            with self.assertRaisesRegex((HI.HiddenError, L.LoomError), "git"):
                go()
        (self.wt / ".git").write_text(was)
        own = self.root / ".git" / "worktrees" / name / "commondir"
        right = own.read_text()
        own.write_text(fake.as_posix() + "\n")
        with self.assertRaises((HI.HiddenError, L.LoomError)):
            E.run(self.wt, SHOW)
        own.write_text(right)
        sh(f"git config filter.x.clean \"touch '{ran.as_posix()}'; cat\"", self.root)       # one from before the switch was on
        self.assertEqual(E.run(self.wt, SHOW).rc, 0)
        self.assertFalse(ran.exists())
        sh("git config --unset filter.x.clean", self.root)
        sub = self.wt / "sub"
        sub.mkdir()
        sh("git init -q && echo x > x && git add x && git -c user.name=t -c user.email=t@example.invalid commit -qm x", sub)
        sh("git add sub 2>/dev/null", self.wt)
        for k in ("core.fsmonitor", "filter.x.clean"):
            sh(f"git config {k} \"touch '{ran.as_posix()}'; cat\"", sub)
        (sub / ".gitattributes").write_text("x filter=x\n")
        (sub / "x").write_text("z\n")
        for go in (lambda: E.run(self.wt, SHOW), lambda: L.git(self.wt, "status", "--porcelain")):
            with self.assertRaisesRegex((HI.HiddenError, L.LoomError), "sub"):
                go()
        self.assertFalse(ran.exists())

    def test_a_repo_with_long_hashes_works(self):
        new = self.tmp / "long"
        new.mkdir()
        sh("git init -q -b main --object-format=sha256 && echo hi > a && git add a && git -c user.name=t -c user.email=t@example.invalid commit -qm one", new)
        HI.save({"root": os.path.realpath(new), "repos": {"long": {"path": os.path.realpath(new), "trees": str(self.tmp / "long.weave"), "base": "main"}},
                 "files": [".env"], "vars": [], "out": [], "commands": ["cat a"], "setup": [], "on": True})
        (new / ".env").write_text(f"API_KEY={FAKE}\n")
        self.assertEqual(E.run(new, "cat a").out.strip(), "hi")

    def test_the_exit_code_of_the_test_comes_back(self):
        self.assertEqual(E.run(self.wt, "exit 3").rc, 3)

    def test_only_what_the_user_approved_word_for_word_runs(self):
        for cmd in (SHOW + " ", "cat .env", SHOW + " && cat .env"):
            with self.assertRaisesRegex(HI.HiddenError, "weave settings secrets tests"):
                E.run(self.wt, cmd)
        HI.save({**self.d, "on": False})
        with self.assertRaises(HI.HiddenError):
            E.run(self.wt, SHOW)

    def test_the_script_prints_one_line_for_a_caller_over_ssh(self):
        q = subprocess.run([sys.executable, E.__file__, "run", str(self.wt), SHOW], capture_output=True, encoding="utf-8")
        a = json.loads(q.stdout)
        self.assertEqual((q.returncode, a["rc"], a["redacted"]), (0, 0, ["API_KEY"]), q.stderr)
        self.assertNotIn(FAKE, q.stdout + q.stderr)
        q = subprocess.run([sys.executable, E.__file__, "run", str(self.wt), "cat .env"], capture_output=True, encoding="utf-8")
        self.assertEqual((q.returncode, json.loads(q.stdout)["rc"]), (1, E.FAILED))

    def test_setup_that_was_approved_runs_first(self):
        self.approve(commands=["cat made.txt"], setup=["echo ready > made.txt"])
        self.assertEqual(E.run(self.wt, "cat made.txt").out.strip(), "ready")
        self.approve(commands=["cat made.txt"], setup=["cat .env; exit 4"])
        r = E.run(self.wt, "cat made.txt")
        self.assertEqual(r.rc, E.FAILED)
        self.assertNotIn(FAKE, r.out)

    @unittest.skipIf(system.WINDOWS, "a login shell's variables are asked for on a Mac and on Linux only")
    def test_an_approved_variable_comes_from_the_users_login_shell(self):
        rc = self.tmp / "login.sh"
        rc.write_text(f'#!/bin/sh\nSHOP_TOKEN={FAKE}x; export SHOP_TOKEN\nwhile [ "$1" != -c ]; do shift; done\nexec /bin/sh -c "$2"\n')
        rc.chmod(0o755)
        self.approve(vars=["SHOP_TOKEN"], commands=['test -n "$SHOP_TOKEN" && echo "$SHOP_TOKEN"'])
        with mock.patch.dict(os.environ, {"SHELL": str(rc)}):
            r = E.run(self.wt, self.commands()[0])
        self.assertEqual((r.rc, r.out.strip()), (0, "[redacted: SHOP_TOKEN]"))

    def commands(self):
        return HI.of(self.root)["commands"]


class AttackTests(Case):
    """An agent can write any request, and any commit."""
    def ask(self, **kw):
        return E.perform({"root": str(self.root), "repo": "hub", "sha": sh("git rev-parse HEAD", self.wt).strip(), "cwd": ".", "cmd": SHOW, "env": {}, "timeout": 60, **kw})

    def test_a_good_request_works(self):
        self.assertEqual(self.ask().rc, 0)

    def test_a_request_that_asks_for_more_is_refused(self):
        for kw in ({"cmd": "cat .env"}, {"root": "/"}, {"repo": "other"}, {"sha": "HEAD"}, {"sha": "--upload-pack=x"}, {"cwd": "../.."}, {"cmd": ["x"]},
                   {"env": {"LD_PRELOAD": "x"}}, {"env": {"COMPOSE_PROJECT_NAME": "the-users-own"}}, {"env": {"WEAVE_PORT_80": "80; x"}}, {"env": ["x"]}, {"timeout": "x"}):
            with self.subTest(kw):
                r = self.ask(**kw)
                self.assertEqual(r.rc, E.FAILED, r.out)
                self.assertNotIn(FAKE, r.out)

    def test_a_link_in_the_commit_never_carries_the_secret_out(self):
        for name, target in ((".env", self.tmp / "leak"), ("api", self.tmp)):
            with self.subTest(name):
                self.put("api/.env.local")
                self.approve(commands=[SHOW])
                link(self.wt / name, target)
                sh(f"git add -f {name} && git commit -qm l", self.wt)
                r = self.ask()
                self.assertEqual(r.rc, E.FAILED)
                self.assertFalse((self.tmp / "leak").exists() or (self.tmp / ".env.local").exists())
                sh(f"git rm -q {name} && git commit -qm r", self.wt)

    def test_hooks_of_the_agents_repo_never_run(self):
        hook = self.root / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f"#!/bin/sh\ntouch '{(self.tmp / 'ran').as_posix()}'\n")
        hook.chmod(0o755)
        sh(f"git config core.fsmonitor \"touch '{(self.tmp / 'ran').as_posix()}'\"", self.root)
        self.assertEqual(self.ask().rc, 0)
        self.assertEqual(E.run(self.wt, SHOW).rc, 0)
        self.assertFalse((self.tmp / "ran").exists())


class ProgramTests(Case):
    """From inside a sandbox: `outside` says no there."""
    def test_a_request_is_answered_by_the_program_outside(self):
        with mock.patch.object(E, "outside", lambda d: False), mock.patch.object(E, "EVERY", 1):
            def answer():
                while not any(E.ask_dir().glob("*.json")):
                    time.sleep(0.05)
                E.step(stay=0)
            t = threading.Thread(target=answer, daemon=True)
            t.start()
            r = E.run(self.wt, SHOW)
            t.join()
        self.assertEqual(r.rc, 0, r.out)
        self.assertNotIn(FAKE, "".join(p.read_text() for p in BL.errands().rglob("*.json")))
        self.assertEqual(list(E.ask_dir().iterdir()), [])

    def test_without_the_program_the_caller_is_told(self):
        with mock.patch.object(E, "outside", lambda d: False), mock.patch.object(E, "QUIET", 0.5):
            with self.assertRaisesRegex(HI.HiddenError, "isn't running"):
                E.run(self.wt, SHOW)
        self.assertEqual(list(E.ask_dir().iterdir()), [])

    def test_junk_in_the_folder_is_passed_over(self):
        E.ask_dir().mkdir(parents=True)
        (E.ask_dir() / "x.json").write_text("{}")
        (E.ask_dir() / ("a" * 32 + ".json")).write_text("no json")
        E.step(stay=0)
        self.assertEqual(json.loads((E.done_dir() / ("a" * 32 + ".json")).read_text())["rc"], E.FAILED)

    def test_it_leaves_nothing_half_written_behind(self):
        real = E.G.put

        def slow(p, text):
            time.sleep(0.2)
            real(p, text)
            time.sleep(0.2)
            (p.parent / "written").write_text("x")
        with mock.patch.object(E.G, "put", side_effect=slow):
            E.step(stay=0)
            self.assertTrue((E.done_dir() / "written").exists())

    def test_the_timer_goes_when_no_project_needs_it(self):
        HI.save({**self.d, "on": False})
        with mock.patch.object(system, "timer_remove") as gone:
            E.step(stay=0)
        gone.assert_called_once_with("secrets")


if __name__ == "__main__":
    unittest.main()
