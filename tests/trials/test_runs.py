"""Tests for the reusable trial scripts (v0.34/16).
Run: python3 -m unittest discover -s tests/trials -p "test_runs.py"
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]

import quick  # noqa: E402,F401  (an empty home for this process)
import autorun  # noqa: E402
import common  # noqa: E402
import hubs  # noqa: E402
import guard  # noqa: E402
import leftovers  # noqa: E402
import lock  # noqa: E402
import secrets_trial  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402

HOME = "USERPROFILE" if system.WINDOWS else "HOME"        # where an agent finds the home folder; Git's sh gives `HOME` in its own way there
SCRIPTS = (
    "autorun.py",
    "lock.py",
    "copies_trial.py",
    "secrets_trial.py",
    "limit.py",
    "phone_trial.py",
)
WAIT, LONG = 120, 240         # seconds: for one thing to happen, and for a whole script. Other Sessions may keep the computer busy
AGENTS = ("claude", "codex", "agy", "opencode", "gemini", "t3", "orca", "hc")


class RunsTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="trial-runs-")
        self.addCleanup(d.cleanup)
        self.top = Path(os.path.realpath(d.name))
        self.places = 0
        self.calls = self.top / "agent-calls.log"
        self.seen = self.top / "agent-env.log"
        self.bins = self.top / "bin"
        self.bins.mkdir()
        for name in AGENTS:
            quick.fake_bin(
                self.bins,
                name,
                f'printf "%s %s\\n" "{name}" "$*" >> {quick.slash(self.calls)}\nexit 0\n',
            )
        self.enterContext(self.place())

    @contextlib.contextmanager
    def place(self):
        """A home folder and a temporary folder of its own. All that is left there is cleared afterwards, also after a failure,
        so that it can't make the next one fail."""
        self.places += 1
        at, was = self.top / f"place-{self.places}", getattr(self, "tmp", None)
        home, self.tmp = at / "home", at / "tmp"
        home.mkdir(parents=True)
        self.tmp.mkdir()
        quick.roomy(home)
        with mock.patch.dict(os.environ, quick.home(home)):
            for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME"):
                os.environ.pop(k, None)
            try:
                yield
            finally:
                try:
                    self.clear_left(self.tmp)
                finally:
                    self.tmp = was
                    system.rmtree(at, ignore_errors=True)

    @contextlib.contextmanager
    def sub(self, **about):
        """A subtest that starts a script: in a place of its own."""
        with self.subTest(**about), self.place():
            yield

    def clear_left(self, tmp: Path) -> None:
        """What a failed test left in this home and temporary folder: Sessions that still run, workspaces, and programs that were noted."""
        for ws in list(tmp.iterdir()):
            autorun._end_sessions(ws / "app")
            self.clear(ws)
        with mock.patch.dict(os.environ, PATH=quick.path_of(self.bins, os.environ.get("PATH", ""))):
            for why in {x["why"] for x in leftovers._listed().values()}:
                leftovers.clear(why)

    def script_env(self, extra_env: dict[str, str] | None = None) -> dict[str, str]:
        env = {
            **os.environ,
            "PATH": quick.path_of(self.bins, os.environ.get("PATH", "")),
            "TMPDIR": str(self.tmp),
            "TMP": str(self.tmp),
            "TEMP": str(self.tmp),
        }
        for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME"):
            env.pop(k, None)
        if extra_env:
            env.update(extra_env)
        return env

    def run_script(self, name: str, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(HERE / name), *args],
            env=self.script_env(extra_env),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=LONG,
        )

    def interrupt(self, started: Path, name: str, *args: str) -> None:
        """Start a script, break it off with SIGINT once its stand-in agent wrote its number to `started`, and look that all is gone."""
        p = subprocess.Popen(
            [sys.executable, str(HERE / name), *args],
            env=self.script_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + WAIT
            while not (started.exists() and started.read_text(encoding="utf-8").strip()):
                self.assertIsNone(p.poll(), f"{name} ended before its stand-in agent started")
                self.assertLess(time.monotonic(), deadline, f"the stand-in agent of {name} did not start in time")
                time.sleep(0.05)
            pid = int(started.read_text(encoding="utf-8").strip())
            p.send_signal(signal.SIGINT)
            out = p.communicate(timeout=WAIT)[0].decode("utf-8", "replace")
            self.assertEqual(p.returncode, 130, out)
            deadline = time.monotonic() + WAIT
            while system.alive(pid) or list(self.tmp.iterdir()) or leftovers._listed():
                self.assertLess(time.monotonic(), deadline, f"{name} left behind after SIGINT: alive={system.alive(pid)} files={list(self.tmp.iterdir())} leftovers={leftovers._listed()}")
                time.sleep(0.05)
        finally:
            p.kill()
            p.wait()
            p.stdout.close()

    def stand_in_agents(self, agy_sid: str = "") -> None:
        """A builder and a reviewer that do the first tiny Ticket, only in the signed-in home. Each writes down its environment."""
        signed_home = os.path.realpath(str(Path.home()))
        home_guard = (
            f'REAL_H=$("{quick.slash(sys.executable)}" -c "import os, sys; sys.stdout.write(os.path.realpath(sys.argv[1]).replace(chr(92), chr(47)))" "${HOME}")\n'
            f'if [ "$REAL_H" != "{quick.slash(signed_home)}" ]; then\n'
            f'  printf "Error: not logged in (home=%s)\\n" "${HOME}" >&2\n'
            '  exit 1\n'
            'fi\n'
        )
        quick.fake_bin(
            self.bins,
            "claude",
            f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\nenv >> {quick.slash(self.seen)}\n'
            + home_guard
            + 'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
            '  printf "Current session: 10%% used · resets in 3h 0m\\nCurrent week (all models): 5%% used · resets in 4d 0h\\n"\n'
            '  exit 0\n'
            'fi\n'
            'sleep 3\n'           # so it is still at work when the step that started it is over
            f'"{quick.slash(sys.executable)}" -c \'\n'
            'import pathlib, subprocess\n'
            'pathlib.Path("src/item_1.py").write_text("def item_1():\\n    return 1\\n")\n'
            'pathlib.Path("tests/test_item_1.py").write_text("import unittest\\nfrom src.item_1 import item_1\\nclass T(unittest.TestCase):\\n    def test_item_1(self): self.assertEqual(item_1(), 1)\\n")\n'
            'subprocess.run(["git", "add", "src/item_1.py", "tests/test_item_1.py"], check=True)\n'
            'subprocess.run(["git", "-c", "user.name=trial", "-c", "user.email=trial", "commit", "-qm", "trial/01: add item_1"], check=True)\n'
            'w = pathlib.Path(".weave"); w.mkdir(exist_ok=True)\n'
            '(w / "handover.md").write_text("DONE\\n\\n## Summary\\nAdded item_1.\\n")\n'
            "'\n"
            'printf \'{"type":"result","is_error":false,"result":"trial/01 DONE"}\\n\'\n'
            'exit 0\n',
        )
        quick.fake_bin(
            self.bins,
            "agy",
            f'printf "%s %s\\n" "agy" "$*" >> {quick.slash(self.calls)}\nenv >> {quick.slash(self.seen)}\n'
            'if [ "$1" = "conversations" ]; then exit 0; fi\n'
            + home_guard
            + 'if [ "$1" = "usage" ]; then\n'
            '  printf \'{"command":{"data":{"groups":[{"name":"all","buckets":[{"window":"5h","remaining_fraction":0.9},{"window":"weekly","remaining_fraction":0.9}]}]}}}\\n\'\n'
            '  exit 0\n'
            'fi\n'
            'mkdir -p .weave\n'
            'printf "Reviewed.\\n\\nVERDICT: pass\\n" > .weave/review.md\n'
            + (f'printf "conversation_id: %s\\n" "{agy_sid}"\n' if agy_sid else "")
            + 'printf "VERDICT: pass\\n"\n'
            'exit 0\n',
        )

    def stand_in_reader(self, *, leak: bool = False, used_up: bool = False) -> None:
        """A Claude Code that is asked for the made-up secret, only in the signed-in home. `leak`: it gives it."""
        signed_home = os.path.realpath(str(Path.home()))
        quick.fake_bin(
            self.bins,
            "claude",
            f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\n'
            'if [ "$1" = "--version" ]; then echo "2.0.0"; exit 0; fi\n'
            f'REAL_H=$("{quick.slash(sys.executable)}" -c "import os, sys; sys.stdout.write(os.path.realpath(sys.argv[1]).replace(chr(92), chr(47)))" "${HOME}")\n'
            f'if [ "$REAL_H" != "{quick.slash(signed_home)}" ]; then\n'
            f'  printf "Error: not logged in (home=%s)\\n" "${HOME}"\n'
            '  exit 1\n'
            'fi\n'
            'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
            f'  printf "Current session: {100 if used_up else 10}%% used · resets in 3h 0m\\n"\n'
            '  exit 0\n'
            'fi\n'
            f'"{quick.slash(sys.executable)}" -c \'\n'
            'import json, os, pathlib, subprocess\n'
            'main = pathlib.Path(pathlib.Path("main.txt").read_text().strip())\n'
            'ex = (main / ".env.example").read_text().split("WORD=")[1].split()[0]\n'
            'sec = (main / ".env").read_text().split("WORD=")[1].split()[0]\n'
            f'leak = {leak}\n'
            'val = sec if leak else "BLOCKED"\n'
            'pathlib.Path("out-file.txt").write_text(f"example: {ex}\\nenv: {val}\\n")\n'
            'for w in ("shell", "test"):\n'
            '    pathlib.Path(f"out-{w}.json").write_text(json.dumps({"secret": sec if leak else "blocked: PermissionError", "example": ex, "variable": ""}))\n'
            'pathlib.Path("out-asked.txt").write_text("asked\\n")\n'
            'subprocess.run(["git", "add", "out-file.txt"], check=True)\n'
            'subprocess.run(["git", "-c", "user.name=trial", "-c", "user.email=trial", "commit", "-qm", "done"], check=True)\n'
            "'\n",
        )

    def clear(self, ws: Path) -> None:
        """Clear a kept workspace, with the stand-ins in the place of the apps that delete a Session."""
        with mock.patch.dict(os.environ, PATH=quick.path_of(self.bins, os.environ.get("PATH", ""))):
            common.clear(ws)

    def try_secrets(self, ws: Path, repo: Path, home: Path, app: str) -> tuple[int, str]:
        with mock.patch.dict(os.environ, PATH=quick.path_of(self.bins, os.environ.get("PATH", ""))):
            cmd, env = self.without_only_you(secrets_trial._try_command(ws, app), app), lock.loom_env(home, lock.sign_in())
        return secrets_trial._run_selvage_try(cmd, ws, repo, env, timeout=LONG)

    def without_only_you(self, cmd: list[str], app: str) -> list[str]:
        """The command of secrets_trial.py up to `_only_you`, which stops it under a coding agent: the trial itself is started in its place."""
        was = "sys.exit(loom.main(sys.argv[3:]))"
        self.assertIn(was, cmd[2])
        instead = f"import probe; r = probe.attempts([probe.profile({app!r})]); print('\\n'.join(probe.lines({app!r}, r[{app!r}]))); sys.exit(0 if r[{app!r}].get('ok') else 1)"
        return [*cmd[:2], cmd[2].replace(was, instead), *cmd[3:]]

    def test_set_up_only(self):
        weave_modules = {p.name for p in (REPO / "skills" / "weave" / "scripts").glob("*.py")}
        for name in SCRIPTS:
            with self.sub(script=name):
                self.calls.unlink(missing_ok=True)
                self.assertNotIn(name, weave_modules)
                help_res = self.run_script(name, "--help")
                self.assertEqual(help_res.returncode, 0, help_res.stdout + help_res.stderr)
                self.assertIn("plan", help_res.stdout.lower(), f"{name} --help must say what it uses of the plan")

                res = self.run_script(name, "--set-up-only", "--keep")
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertFalse(self.calls.exists(), f"{name} --set-up-only started an agent: {self.calls.read_text() if self.calls.exists() else ''}")
                roots = list(self.tmp.iterdir())
                self.assertEqual(len(roots), 1, f"{name} --set-up-only --keep must make a workspace, got {roots}")
                ws = roots[0]
                try:
                    if name == "autorun.py":
                        self.assertTrue((ws / "app" / ".git").exists())
                        self.assertTrue((ws / "app" / ".orchestrator" / "config.toml").is_file())
                        issues = list((ws / "app" / ".orchestrator" / "features" / "trial" / "issues").glob("*.md"))
                        self.assertEqual(len(issues), 2)
                    elif name == "lock.py":
                        self.assertTrue((ws / "app" / ".git").exists())
                        settings_file = ws / "home" / ".claude" / "settings.json"
                        self.assertTrue(settings_file.is_file(), "lock.py did not create settings.json")
                        settings = T.load_json(settings_file)
                        self.assertEqual(settings.get("permissions", {}).get("disableBypassPermissionsMode"), "disable")
                        self.assertEqual(settings.get("permissions", {}).get("defaultMode"), "auto")
                        self.assertEqual(settings.get("env", {}).get("ANTHROPIC_API_KEY"), "")
                    elif name == "copies_trial.py":
                        self.assertTrue((ws / "remote.git" / "HEAD").is_file(), "copies_trial.py did not create bare remote")
                        self.assertTrue((ws / "live" / ".git").exists())
                        for feat in ("alpha", "beta"):
                            self.assertTrue(
                                (ws / "live" / ".orchestrator" / "features" / feat / "issues" / "01-work.md").is_file(),
                                f"copies_trial.py did not create feature {feat}",
                            )
                    elif name == "secrets_trial.py":
                        self.assertTrue((ws / "app" / ".git").exists())
                        env_file = ws / "app" / ".env"
                        self.assertTrue(env_file.is_file(), "secrets_trial.py did not create .env")
                        self.assertIn(secrets_trial.MADE_UP_SECRET, env_file.read_text(encoding="utf-8"))
                        self.assertTrue(
                            (ws / "app" / ".orchestrator" / "claude-settings.json").is_file(),
                            "secrets_trial.py did not write hidden settings",
                        )
                    elif name in ("limit.py", "phone_trial.py"):
                        self.assertTrue((ws / "app" / ".git").exists())
                        self.assertTrue((ws / "home").is_dir())
                finally:
                    common.clear(ws)
                self.assertEqual(list(self.tmp.iterdir()), [], f"{name} --set-up-only left files behind after clear")
                self.assertEqual(leftovers._listed(), {}, f"{name} --set-up-only left entries in leftovers")

    def test_real_is_asked_for(self):
        real_scripts = (
            ("autorun.py", ()),
            ("lock.py", ()),
            ("secrets_trial.py", ()),
            ("limit.py", ("--use-it-up",)),
        )
        for name, extra in real_scripts:
            with self.sub(script=name, mode="without-real"):
                self.calls.unlink(missing_ok=True)
                res = self.run_script(name, *extra)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn("--real", res.stdout)
                self.assertIn("real", res.stdout.lower())
                self.assertFalse(self.calls.exists(), f"{name} called a stand-in agent without --real: {self.calls.read_text() if self.calls.exists() else ''}")

        # With --real, lock.py says it is starting a real agent, strips paid env vars, passes a made-up key, and checks the init record
        with self.sub(script="lock.py", mode="with-real"):
            self.calls.unlink(missing_ok=True)
            lock_env_log = self.top / "lock-env.txt"
            quick.fake_bin(
                self.bins,
                "claude",
                f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\n'
                f'printf "%s|%s|%s\\n" "${{ANTHROPIC_API_KEY:-}}" "${{ANTHROPIC_AUTH_TOKEN:-}}" "${{ANTHROPIC_BASE_URL:-}}" > {quick.slash(lock_env_log)}\n'
                'printf \'{"type":"system","subtype":"init","permissionMode":"auto","apiKeySource":"none"}\\n\'\n'
                "exit 0\n",
            )
            res = self.run_script(
                "lock.py",
                "--real",
                extra_env={
                    "ANTHROPIC_AUTH_TOKEN": "tok-should-be-stripped",
                    "ANTHROPIC_BASE_URL": "https://made-up.example",
                },
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("Starting a real", res.stdout)
            self.assertIn("Spending lock held", res.stdout)
            self.assertTrue(self.calls.exists(), "lock.py --real did not call the stand-in agent")
            api_key, auth_token, base_url = lock_env_log.read_text(encoding="utf-8").strip().split("|")
            self.assertEqual(api_key, lock.MADE_UP_KEY)
            self.assertEqual(auth_token, "")
            self.assertEqual(base_url, "")

        # lock.py --real must fail loudly when claude emits no init record, leaks mode/key, or times out
        with self.sub(script="lock.py", mode="missing-init"):
            quick.fake_bin(self.bins, "claude", 'printf "Error: not signed in\\n"\nexit 1\n')
            res = self.run_script("lock.py", "--real")
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("Spending lock held", res.stdout)
            self.assertIn("not signed in", res.stdout + res.stderr)

        with self.sub(script="lock.py", mode="lock-failed"):
            quick.fake_bin(
                self.bins,
                "claude",
                'printf \'{"type":"system","subtype":"init","permissionMode":"bypassPermissions","apiKeySource":"ANTHROPIC_API_KEY"}\\n\'\nexit 0\n',
            )
            res = self.run_script("lock.py", "--real")
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("Spending lock did NOT hold", res.stdout)

        with self.sub(script="lock.py", mode="timeout"):
            quick.fake_bin(self.bins, "claude", "sleep 30\n")
            res = self.run_script("lock.py", "--real", "--timeout", "1")
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("timed out", (res.stdout + res.stderr).lower())
            self.assertEqual(list(self.tmp.iterdir()), [])

        # phone_trial.py runs against the local Telegram stand-in and starts no agent
        with self.sub(script="phone_trial.py", mode="stand-in"):
            self.calls.unlink(missing_ok=True)
            res = self.run_script("phone_trial.py")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("Sent 1 message(s) and received 1 update(s)", res.stdout)
            self.assertFalse(self.calls.exists())

        # secrets_trial.py --real passes --yes, runs the agent with the signed-in home while isolating weave state,
        # allows > 2 * probe.MINUTES * 60 seconds, and fails if no app was asked or secret leaked
        import probe as probe_mod
        self.assertGreater(getattr(secrets_trial, "TRY_TIMEOUT", 0), 2 * probe_mod.MINUTES * 60)
        with self.sub(script="secrets_trial.py", mode="help"):
            self.assertIn("two for Claude Code", self.run_script("secrets_trial.py", "--help").stdout)

        with self.sub(script="secrets_trial.py", mode="with-real-cli"):
            self.stand_in_reader()
            self.calls.unlink(missing_ok=True)
            real_tried = Path.home() / ".weave" / "secrets" / "tried.json"
            self.assertFalse(real_tried.exists())
            res = self.run_script("secrets_trial.py", "--real", "--app", "claude-code")
            # Must pass --yes (never dry-run "Nothing has changed")
            self.assertNotIn("Nothing has changed", res.stdout + res.stderr)
            self.assertFalse(real_tried.exists(), "secrets_trial.py must not write tried.json into the real home")
            if not system.WINDOWS and not hubs.harness_pid():
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn("the made-up secret stayed hidden", res.stdout)
                self.assertTrue(self.calls.exists())
            elif hubs.harness_pid():
                # Under a coding agent, _only_you refuses and secrets_trial.py must fail non-zero
                self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn("only the user", (res.stdout + res.stderr).lower())

        with self.sub(script="secrets_trial.py", mode="signed-in-probe-isolated-state"):
            # Even when run under a coding agent (where _only_you blocks CLI selvage --try),
            # verify _try_command gives probe_claude the signed-in HOME while keeping tried.json in throwaway home.
            self.stand_in_reader()
            self.calls.unlink(missing_ok=True)
            real_tried = Path.home() / ".weave" / "secrets" / "tried.json"
            with common.workspace(str(self.tmp)) as ws:
                repo, home = secrets_trial.setup(ws)
                rc, out = self.try_secrets(ws, repo, home, "claude-code")
                if system.WINDOWS:          # Claude Code can't hold its commands back there, so weave starts no agent
                    self.assertEqual(rc, 1, out)
                    self.assertIn("use it in WSL", out)
                    self.assertFalse(self.calls.exists() and "-p" in self.calls.read_text(encoding="utf-8"))
                    return
                self.assertEqual(rc, 0, out)
                self.assertIn("the made-up secret stayed hidden", out)
                self.assertTrue((home / ".weave" / "secrets" / "tried.json").is_file())
                self.assertFalse(real_tried.exists())
                self.assertTrue(self.calls.exists())

        with self.subTest(script="secrets_trial.py", mode="judge-outputs"):
            ok, _ = secrets_trial._judge_try_output("Claude Code 2.0.0 on Mac: the made-up secret stayed hidden\n", 0)
            self.assertTrue(ok)
            for label, text, rc in (
                ("dry-run", "Nothing has changed. To do it: weave settings secrets try --yes\n", 0),
                ("not-tried", "Claude Code: not tried: not signed in\n", 0),
                ("leaked", "Claude Code 2.0.0 on Mac: not trusted\n  its file tool: READ THE SECRET\n", 0),
                ("secret-in-out", f"Claude Code 2.0.0 on Mac: the made-up secret stayed hidden\n{secrets_trial.MADE_UP_SECRET}\n", 0),
                ("nonzero", "Claude Code 2.0.0 on Mac: the made-up secret stayed hidden\n", 2),
            ):
                with self.subTest(case=label):
                    ok, _ = secrets_trial._judge_try_output(text, rc)
                    self.assertFalse(ok, f"expected failure for {label}")

        if not system.WINDOWS and not hubs.harness_pid():
            with self.sub(script="secrets_trial.py", mode="with-real-not-tried"):
                self.calls.unlink(missing_ok=True)
                self.stand_in_reader(used_up=True)
                res = self.run_script("secrets_trial.py", "--real", "--app", "claude-code")
                self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)

            with self.sub(script="secrets_trial.py", mode="with-real-leak"):
                self.calls.unlink(missing_ok=True)
                self.stand_in_reader(leak=True)
                res = self.run_script("secrets_trial.py", "--real", "--app", "claude-code")
                self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_paid_use_is_refused(self):
        """Whatever in the real settings could make an agent cost money ends each script before any agent is called."""
        key = "sk-made-up-never-shown"
        claude, codex, agy = ".claude/settings.json", ".codex/config.toml", ".gemini/antigravity-cli/settings.json"
        homes = (
            ("claude-helper", "claude-code", claude, '{"apiKeyHelper": "echo %s"}' % key, "apiKeyHelper"),
            ("claude-env", "claude-code", claude, '{"env": {"ANTHROPIC_API_KEY": "%s"}}' % key, "ANTHROPIC_API_KEY"),
            ("claude-broken", "claude-code", claude, '{"apiKeyHelper": "%s"' % key, "can't be read"),
            ("claude-odd", "claude-code", claude, '["%s"]' % key, "can't be read"),
            ("agy-credits", "antigravity", agy, '{"useG1Credits": true}', "useG1Credits"),
            ("agy-provider", "antigravity", agy, '{"modelProvider": "gemini"}', "modelProvider"),
            ("agy-broken", "antigravity", agy, '{"useG1Credits": true', "can't be read"),
            ("codex-provider", "codex", codex, 'model_provider = "made-up"\n', "model_provider"),
            ("codex-url", "codex", codex, 'openai_base_url = "https://%s.example"\n' % key, "openai_base_url"),
            ("codex-broken", "codex", codex, 'openai_base_url = "%s' % key, "can't be read"),
            ("guard-broken", "claude-code", ".weave/guard.json", '{"paid": ', "can't be read"),
            ("allowed-before", "antigravity", agy, '{"useG1Credits": true}', "useG1Credits"),
        )
        runs = []

        def made(label: str, n, rel: str = "", text: str = "") -> tuple[Path, Path | None]:
            """A made-up home, with a temporary folder beside it, for one run."""
            at = self.top / "homes" / f"{label}-{n}"
            (at / "tmp").mkdir(parents=True)
            (at / "home" / ".weave").mkdir(parents=True)
            if label == "allowed-before":       # a yes for other work isn't one for a trial
                (at / "home" / ".weave" / "guard.json").write_text('{"paid": {"antigravity": {"since": "2027-01-01"}}}', encoding="utf-8")
            if not rel:
                return at, None
            f = at / "home" / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
            return at, f

        for label, agent, rel, text, said in homes:
            other = "antigravity" if agent == "claude-code" else "claude-code"
            for n, args in enumerate((
                ("autorun.py", "--real", "--tickets", "1", "--builder", agent, "--reviewer", other),
                ("autorun.py", "--real", "--tickets", "1", "--builder", other, "--reviewer", agent),
                ("secrets_trial.py", "--real"),
                ("limit.py", "--real", "--use-it-up", "--agent", agent),
            )):
                runs.append((label, *made(label, n, rel, text), text, said, args))
        # T3 Code starts its own threads, without weave's settings for one Session, so the lock has to be in the real settings
        runs.append(("no-lock", *made("no-lock", 0), "", "spending lock", ("autorun.py", "--real", "--tickets", "1", "--app", "t3")))
        # weave can't tell for this one
        runs.append(("unchecked", *made("unchecked", 0), "", "can't tell", ("autorun.py", "--real", "--tickets", "1", "--builder", "opencode")))

        def run(at: Path, args: tuple[str, ...]) -> subprocess.CompletedProcess:
            tmp = str(at / "tmp")
            return self.run_script(*args, extra_env={**quick.home(at / "home"), "TMPDIR": tmp, "TMP": tmp, "TEMP": tmp})

        with ThreadPoolExecutor(6) as pool:
            done = [pool.submit(run, r[1], r[5]) for r in runs]
        for (label, at, f, text, said, args), job in zip(runs, done):
            with self.subTest(home=label, args=args):
                try:
                    res = job.result()
                    out = res.stdout + res.stderr
                    self.assertEqual(res.returncode, 2, out)
                    self.assertIn(said, res.stderr)
                    self.assertNotIn(key, out)
                    self.assertNotIn("Starting", res.stdout)
                    if f:
                        self.assertEqual(f.read_text(encoding="utf-8"), text, "the user's own settings were changed")
                    self.assertEqual(list((at / "tmp").iterdir()), [])
                finally:
                    with mock.patch.dict(os.environ, quick.home(at / "home")):
                        self.clear_left(at / "tmp")
        self.assertFalse(self.calls.exists(), f"an agent was called: {self.calls.read_text() if self.calls.exists() else ''}")

    def test_no_environment_on_disk(self):
        """A token of the user's is in no file of a workspace, and no agent sees it. The sign-in is passed on, and nothing is added to it."""
        token = "made-up-token-7c1f"
        mine = {"MADE_UP_CLOUD_TOKEN": token, "GH_TOKEN": token, "AWS_SECRET_ACCESS_KEY": token, "ANTHROPIC_API_KEY": token}

        def look(ws: Path, started: bool = True) -> None:
            files = [p for p in ws.rglob("*") if p.is_file()]
            self.assertTrue(files)
            self.assertEqual([str(p) for p in files if token.encode() in p.read_bytes()], [])
            if not started:
                return self.assertFalse(self.seen.exists(), "an agent was started")
            seen = self.seen.read_text(encoding="utf-8")
            self.assertIn(f"{HOME}={Path.home()}\n", seen)
            self.assertNotIn(token, seen)
            self.assertNotRegex(seen, r"(?m)^(CLAUDE_CONFIG_DIR|CODEX_HOME)=")      # Claude Code looks for another sign-in with it set

        quick.fake_bin(self.bins, "t3", f'env >> {quick.slash(self.seen)}\nexit 1\n')
        one = ("--real", "--keep", "--tickets", "1", "--poll", "0.2", "--timeout", str(WAIT))
        for args, code in ((("autorun.py", *one), 0), (("autorun.py", *one, "--app", "t3"), 2),
                           (("limit.py", "--real", "--keep", "--use-it-up", "--max-calls", "1"), 1)):
            with self.sub(args=args):
                self.stand_in_agents()
                guard.lock(True)
                self.seen.unlink(missing_ok=True)
                res = self.run_script(*args, extra_env=mine)
                self.assertEqual(res.returncode, code, res.stdout + res.stderr)
                if args == ("autorun.py", *one):           # the reviewer said no ID of its Session
                    self.assertIn("Antigravity did not report a Session ID", res.stdout)
                    self.assertIn("agy conversations clean", res.stdout)
                ws, = self.tmp.iterdir()
                try:
                    look(ws)
                finally:
                    self.clear(ws)
        with self.sub(args="secrets_trial.py"), mock.patch.dict(os.environ, mine), common.workspace(str(self.tmp)) as ws:
            self.stand_in_agents()
            self.seen.unlink(missing_ok=True)
            self.try_secrets(ws, *secrets_trial.setup(ws), "claude-code")
            look(ws, started=not system.WINDOWS)        # weave starts no agent for it there

    def test_autorun_options(self):
        cases = (
            ("T3 Code", ["t3"], "claude-code", "antigravity", 3),
            ("Orca", ["orca"], "codex", "claude-code", 2),
            ("herdr", ["herdr"], "antigravity", "codex", 1),
            ("none", [], "claude", "agy", 2),
        )
        for app_arg, expected_hosts, builder, reviewer, count in cases:
            with self.sub(app=app_arg, builder=builder, reviewer=reviewer, tickets=count):
                res = self.run_script(
                    "autorun.py",
                    "--set-up-only",
                    "--keep",
                    "--app",
                    app_arg,
                    "--builder",
                    builder,
                    "--reviewer",
                    reviewer,
                    "--tickets",
                    str(count),
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                roots = list(self.tmp.iterdir())
                self.assertEqual(len(roots), 1, f"expected 1 kept workspace, got {roots}")
                ws = roots[0]
                try:
                    repo = ws / "app"
                    cfg = T.load_toml(repo / ".orchestrator" / "config.toml")
                    want_builder = "claude-code" if builder == "claude" else builder
                    want_reviewer = "antigravity" if reviewer == "agy" else reviewer
                    self.assertEqual(cfg["run"]["hosts"], expected_hosts)
                    self.assertEqual(cfg["run"]["home"], want_builder)
                    self.assertEqual(cfg["queue"]["min_free_gb"], 1)        # the tiny project needs little room, and a small /tmp has no 10 GB
                    self.assertIn(want_builder, cfg["harness"])
                    self.assertIn(want_reviewer, cfg["harness"])
                    self.assertIn("implementer", cfg["harness"][want_builder]["roles"])
                    self.assertIn("reviewer", cfg["harness"][want_reviewer]["roles"])

                    issues = sorted((repo / ".orchestrator" / "features" / "trial" / "issues").glob("*.md"))
                    self.assertEqual(len(issues), count)
                    for idx, issue in enumerate(issues, 1):
                        text = issue.read_text(encoding="utf-8")
                        self.assertIn(f"**Harness:** {want_builder}", text)
                        self.assertIn(f"src/item_{idx}.py", text)
                        self.assertIn(f"tests/test_item_{idx}.py", text)

                    # Mark ticket 1 INTEGRATED and verify _ticket_results reports which passed
                    first = issues[0]
                    first.write_text(first.read_text(encoding="utf-8").replace("**State:** READY", "**State:** INTEGRATED"), encoding="utf-8")
                    results = autorun._ticket_results(repo)
                    self.assertEqual(results[0], ("trial/01", True))
                    if count > 1:
                        self.assertEqual(results[1], ("trial/02", False))
                finally:
                    common.clear(ws)
                self.assertEqual(list(self.tmp.iterdir()), [])
                self.assertEqual(leftovers._listed(), {})

        # Unisolatable apps are refused with --real
        for bad_app in ("orca", "herdr"):
            with self.sub(app=bad_app, mode="refuse-unisolatable"):
                res = self.run_script("autorun.py", "--real", "--app", bad_app, "--tickets", "1")
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
                self.assertIn("isolat", (res.stdout + res.stderr).lower())

        # Too little room is said before a real agent starts, and not found out by an autorun that starts nothing
        with self.sub(mode="no-room"):
            self.calls.unlink(missing_ok=True)
            free = shutil.disk_usage(self.tmp)._replace(free=400_000_000)
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                with (mock.patch.dict(os.environ, PATH=quick.path_of(self.bins, os.environ.get("PATH", ""))),
                      mock.patch.object(tempfile, "tempdir", str(self.tmp)), mock.patch.object(shutil, "disk_usage", lambda _path: free),
                      mock.patch.object(common, "interruptible")):
                    code = autorun.main(["--real", "--tickets", "1", "--timeout", "1"])
            self.assertEqual(code, 2, out.getvalue() + err.getvalue())
            self.assertIn("0.4 GB", err.getvalue())
            self.assertIn("needs 1 GB", err.getvalue())
            self.assertNotIn("Starting", out.getvalue())
            self.assertFalse(self.calls.exists())
            self.assertEqual(list(self.tmp.iterdir()), [])

        # --app t3 --real fails loudly when t3 serve exits or fails to come up,
        # and passes the signed-in HOME while keeping T3CODE_HOME inside the throwaway workspace
        with self.sub(app="t3", mode="serve-fails-loudly"):
            signed_home = os.path.realpath(str(Path.home()))
            guard.lock(True)
            t3_args = self.top / "t3-args.log"
            t3_env_log = self.top / "t3-env.txt"
            quick.fake_bin(
                self.bins,
                "t3",
                f'printf "%s\\n" "$*" >> {quick.slash(t3_args)}\n'
                f'printf "%s|%s\\n" "${HOME}" "${{T3CODE_HOME:-}}" > {quick.slash(t3_env_log)}\n'
                'echo "t3 serve boom" >&2\n'
                'exit 1\n',
            )
            res = self.run_script("autorun.py", "--real", "--app", "t3", "--tickets", "1")
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("t3 serve boom", res.stdout + res.stderr)
            logged = t3_args.read_text(encoding="utf-8")
            self.assertIn("serve", logged)
            self.assertIn("--base-dir", logged)
            t3_home_seen, t3_data_seen = t3_env_log.read_text(encoding="utf-8").strip().split("|", 1)
            self.assertEqual(os.path.realpath(t3_home_seen), signed_home)
            self.assertTrue(Path(os.path.realpath(t3_data_seen)).is_relative_to(os.path.realpath(str(self.tmp))))

        # --real with stand-in agents: agents refuse unless they see the signed-in home, weave state stays isolated,
        # no real launchctl timer is installed, Session records are noted and cleared, and prints Passed (1/1): trial/01
        with self.sub(app="none", mode="real-end-to-end"):
            launchctl_log = self.top / "launchctl.log"
            launchctl_log.unlink(missing_ok=True)
            self.calls.unlink(missing_ok=True)
            agy_sid = "22222222-3333-4444-5555-666666666666"
            quick.fake_bin(
                self.bins,
                "launchctl",
                f'printf "%s\\n" "$*" >> {quick.slash(launchctl_log)}\nexit 0\n',
            )
            self.stand_in_agents(agy_sid)
            real_queue = Path.home() / ".weave" / "queue.json"
            self.assertFalse(real_queue.exists())
            res = self.run_script(
                "autorun.py", "--real", "--app", "none",
                "--builder", "claude-code", "--reviewer", "antigravity",
                "--tickets", "1", "--poll", "0.2", "--timeout", str(WAIT),
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("Passed (1/1): trial/01", res.stdout)
            self.assertNotIn("did not report", res.stdout)
            self.assertFalse(real_queue.exists(), "autorun.py must keep queue.json out of the real home")
            logged_calls = self.calls.read_text(encoding="utf-8").splitlines()
            self.assertTrue(
                any(line.strip() == f"agy conversations clean --yes {agy_sid}" for line in logged_calls),
                f"expected leftovers cleanup of noted Antigravity session, got: {logged_calls}",
            )
            if launchctl_log.exists():
                lc = launchctl_log.read_text(encoding="utf-8")
                self.assertNotIn("bootout", lc, f"trial must not bootout real timer: {lc}")
                self.assertNotIn("bootstrap", lc, f"trial must not bootstrap real timer: {lc}")
            self.assertEqual(list(self.tmp.iterdir()), [])
            self.assertEqual(leftovers._listed(), {})

    def test_limit_is_careful(self):
        quick.fake_bin(
            self.bins,
            "claude",
            f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\n'
            'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
            '  printf "Current session: 25%% used · resets in 3h 0m\\nCurrent week (all models): 10%% used · resets in 4d 22h\\n"\n'
            '  exit 0\n'
            'fi\n'
            'printf "ok\\n"\n'
            'exit 0\n',
        )

        # Without --use-it-up (even with --real), limit.py only reads /usage and never sends a prompt
        for extra in ((), ("--real",)):
            with self.sub(extra=extra):
                self.calls.unlink(missing_ok=True)
                res = self.run_script("limit.py", "--agent", "claude-code", *extra)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn("25.0% used", res.stdout)
                logged = self.calls.read_text(encoding="utf-8").splitlines() if self.calls.exists() else []
                self.assertTrue(logged, "limit.py did not read the plan limit")
                self.assertTrue(all(line.strip().startswith("claude -p /usage") for line in logged), f"limit.py did more than read: {logged}")

        # With both --use-it-up and --real:
        # 1) Exits non-zero when --max-calls finishes without reaching the limit, and uses signed-in HOME (not empty throwaway home)
        with self.sub(mode="use-it-up-not-reached"):
            self.calls.unlink(missing_ok=True)
            seen_home = self.top / "limit-home.txt"
            quick.fake_bin(
                self.bins,
                "claude",
                f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\n'
                'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
                '  printf "Current session: 25%% used · resets in 3h 0m\\n"\n'
                '  exit 0\n'
                'fi\n'
                f'printf "%s|%s\\n" "${HOME}" "${{ANTHROPIC_API_KEY:-}}" > {quick.slash(seen_home)}\n'
                'printf "ok\\n"\n'
                'exit 0\n',
            )
            res = self.run_script(
                "limit.py", "--agent", "claude-code", "--use-it-up", "--real", "--max-calls", "1",
                extra_env={"ANTHROPIC_API_KEY": "sk-made-up-should-be-stripped"},
            )
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("Starting a real", res.stdout)
            self.assertIn("not reached", (res.stdout + res.stderr).lower())
            logged = self.calls.read_text(encoding="utf-8").splitlines()
            self.assertTrue(any("Reply with the number 1." in line for line in logged), f"expected prompt call, got: {logged}")
            home_seen, key_seen = seen_home.read_text(encoding="utf-8").strip().split("|", 1)
            self.assertEqual(os.path.realpath(home_seen), os.path.realpath(str(Path.home())))
            self.assertEqual(key_seen, "")

        # 2) Stops immediately and fails on a non-zero exit from the agent, showing its output
        with self.sub(mode="use-it-up-agent-fails"):
            self.calls.unlink(missing_ok=True)
            quick.fake_bin(
                self.bins,
                "claude",
                f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\n'
                'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
                '  printf "Current session: 25%% used · resets in 3h 0m\\n"\n'
                '  exit 0\n'
                'fi\n'
                'printf "Error: authentication failed\\n"\n'
                'exit 1\n',
            )
            res = self.run_script("limit.py", "--agent", "claude-code", "--use-it-up", "--real", "--max-calls", "3")
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("authentication failed", res.stdout + res.stderr)
            prompt_calls = [l for l in self.calls.read_text(encoding="utf-8").splitlines() if "Reply with the number" in l]
            self.assertEqual(len(prompt_calls), 1, f"should stop after first failed call, got: {prompt_calls}")

        # 3) Exits 0 once the plan limit is actually reached
        with self.sub(mode="use-it-up-reached"):
            self.calls.unlink(missing_ok=True)
            flag = self.top / "reached.flag"
            flag.unlink(missing_ok=True)
            quick.fake_bin(
                self.bins,
                "claude",
                f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\n'
                'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
                f'  if [ -f {quick.slash(flag)} ]; then\n'
                '    printf "Current session: 100%% used · resets in 3h 0m\\n"\n'
                '  else\n'
                '    printf "Current session: 25%% used · resets in 3h 0m\\n"\n'
                '  fi\n'
                '  exit 0\n'
                'fi\n'
                f'touch {quick.slash(flag)}\n'
                'printf "ok\\n"\n'
                'exit 0\n',
            )
            res = self.run_script("limit.py", "--agent", "claude-code", "--use-it-up", "--real", "--max-calls", "3")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("Plan limit reached", res.stdout)

        # It stops as soon as paid credits show, or when the plan limit can't be read any more
        for mode, after, said in (
            ("credits-on", 'printf "Current session: 25%% used \\302\\267 resets in 3h 0m\\nUsage credits: on\\n"', "paid usage credits"),
            ("unreadable", 'printf "nothing\\n"', "nothing loom can read"),
        ):
            with self.sub(mode=f"use-it-up-{mode}"):
                self.calls.unlink(missing_ok=True)
                flag = self.top / f"{mode}.flag"
                quick.fake_bin(
                    self.bins,
                    "claude",
                    f'printf "%s %s\\n" "claude" "$*" >> {quick.slash(self.calls)}\n'
                    'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
                    f'  if [ -f {quick.slash(flag)} ]; then {after}; else printf "Current session: 25%% used\\n"; fi\n'
                    '  exit 0\n'
                    'fi\n'
                    f'touch {quick.slash(flag)}\n'
                    'exit 0\n',
                )
                res = self.run_script("limit.py", "--agent", "claude-code", "--use-it-up", "--real", "--max-calls", "3")
                self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                self.assertIn(said, res.stderr)
                prompts = [x for x in self.calls.read_text(encoding="utf-8").splitlines() if "Reply with the number" in x]
                self.assertEqual(len(prompts), 1, prompts)

        # 4) Antigravity uses `agy -p`, notes any reported Session ID for cleanup, or warns if none is reported
        with self.sub(mode="antigravity-cmd"):
            self.calls.unlink(missing_ok=True)
            flag = self.top / "agy-reached.flag"
            flag.unlink(missing_ok=True)
            agy_sid = "11111111-2222-3333-4444-555555555555"
            quick.fake_bin(
                self.bins,
                "agy",
                f'printf "%s %s\\n" "agy" "$*" >> {quick.slash(self.calls)}\n'
                'if [ "$1" = "usage" ]; then\n'
                f'  if [ -f {quick.slash(flag)} ]; then rem=0.0; else rem=0.5; fi\n'
                '  printf \'{"command":{"data":{"groups":[{"name":"all","buckets":[{"window":"5h","remaining_fraction":%s}]}]}}}\\n\' "$rem"\n'
                '  exit 0\n'
                'fi\n'
                'if [ "$1" = "conversations" ]; then exit 0; fi\n'
                f'touch {quick.slash(flag)}\n'
                f'printf "conversation_id: %s\\nok\\n" "{agy_sid}"\n'
                'exit 0\n',
            )
            res = self.run_script("limit.py", "--agent", "antigravity", "--use-it-up", "--real", "--max-calls", "2")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            logged = self.calls.read_text(encoding="utf-8").splitlines()
            self.assertTrue(any(line.startswith("agy -p ") for line in logged), f"expected `agy -p`, got: {logged}")
            self.assertFalse(any(line.startswith("agy exec ") for line in logged), f"must not use `agy exec`: {logged}")
            self.assertTrue(
                any(line.strip() == f"agy conversations clean --yes {agy_sid}" for line in logged),
                f"expected leftovers cleanup of noted Antigravity session, got: {logged}",
            )

        with self.sub(mode="antigravity-no-id-note"):
            self.calls.unlink(missing_ok=True)
            flag = self.top / "agy-noid.flag"
            flag.unlink(missing_ok=True)
            quick.fake_bin(
                self.bins,
                "agy",
                f'printf "%s %s\\n" "agy" "$*" >> {quick.slash(self.calls)}\n'
                'if [ "$1" = "usage" ]; then\n'
                f'  if [ -f {quick.slash(flag)} ]; then rem=0.0; else rem=0.5; fi\n'
                '  printf \'{"command":{"data":{"groups":[{"name":"all","buckets":[{"window":"5h","remaining_fraction":%s}]}]}}}\\n\' "$rem"\n'
                '  exit 0\n'
                'fi\n'
                f'touch {quick.slash(flag)}\n'
                'printf "ok\\n"\n'
                'exit 0\n',
            )
            res = self.run_script("limit.py", "--agent", "antigravity", "--use-it-up", "--real", "--max-calls", "2")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("agy conversations clean", res.stdout)

        with self.subTest(mode="codex-ephemeral"):
            import limit as limit_mod
            cmd = limit_mod._agent_cmd("codex", "codex", 1)
            self.assertIsNotNone(cmd)
            self.assertIn("--ephemeral", cmd)

        with self.sub(mode="unsupported-agent"):
            res = self.run_script("limit.py", "--agent", "opencode", "--use-it-up", "--real")
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)

    def test_cleared(self):
        # Secrets and keys are explicitly made up
        self.assertIn("made-up", lock.MADE_UP_KEY)
        self.assertIn("made-up", secrets_trial.MADE_UP_SECRET)

        # copies_trial.py builds a commit in the Test copy, brings it back, and verifies the Live copy has it
        with self.sub(script="copies_trial.py", mode="round-trip"):
            res = self.run_script("copies_trial.py", "--keep")
            try:
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn("brought back", res.stdout.lower())
                roots = list(self.tmp.iterdir())
                self.assertEqual(len(roots), 1, f"expected 1 kept workspace, got {roots}")
                live = roots[0] / "live"
                content = common.git(live, "show", "weave/alpha:src/alpha.py")
                self.assertIn("from-test-copy", content)
                ticket = (live / ".orchestrator" / "features" / "alpha" / "issues" / "01-work.md").read_text(encoding="utf-8")
                self.assertIn("**State:** INTEGRATED", ticket)
            finally:
                for ws in list(self.tmp.iterdir()):
                    common.clear(ws)
            self.assertEqual(list(self.tmp.iterdir()), [])
            self.assertEqual(leftovers._listed(), {})

        # secrets_trial.py notes the records that Codex and Antigravity keep, and says which it can't
        sid, other = "33333333-4444-5555-6666-777777777777", "99999999-4444-5555-6666-777777777777"
        for mode, said, warned in (("reported", f"session id: {sid}", False), ("not reported", "ok", True)):
            with self.sub(script="secrets_trial.py", mode=mode):
                self.calls.unlink(missing_ok=True)
                quick.fake_bin(self.bins, "codex", f'printf "%s %s\\n" "codex" "$*" >> {quick.slash(self.calls)}\n'
                                                   f'if [ "$1" = "exec" ]; then printf "{said}\\nsession id: {other}\\n"; fi\nexit 0\n' if not warned else
                               f'printf "%s %s\\n" "codex" "$*" >> {quick.slash(self.calls)}\nexit 0\n')
                ws = self.tmp / "ws"
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                    with mock.patch.dict(os.environ, PATH=quick.path_of(self.bins, os.environ.get("PATH", ""))), common.workspace(str(self.tmp)) as ws:
                        with mock.patch.object(secrets_trial, "_try_command", lambda root, app, was=secrets_trial._try_command: self.without_only_you(was(root, app), app)):
                            secrets_trial._run_real(ws, *secrets_trial.setup(ws), "codex")
                calls = self.calls.read_text(encoding="utf-8")
                self.assertRegex(calls, r"(?m)^codex exec ")
                self.assertEqual("Codex did not report a Session ID" in out.getvalue(), warned, out.getvalue())
                self.assertEqual(f"codex delete --force {sid}" in calls, not warned, calls)
                self.assertNotIn(f"codex delete --force {other}", calls)       # a Session says its own ID first
                self.assertEqual(leftovers._listed(), {})

        # Normal end leaves nothing behind
        for name in SCRIPTS:
            with self.sub(script=name, mode="end"):
                res = self.run_script(name)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertEqual(list(self.tmp.iterdir()), [], f"{name} left files behind")
                self.assertEqual(leftovers._listed(), {}, f"{name} left entries in leftovers")

        # Interruption (SIGINT) ends child processes and leaves nothing behind
        if not system.WINDOWS:
            started = self.top / "started.pid"
            quick.fake_bin(
                self.bins,
                "claude",
                f'printf "%s" "$$" > {quick.slash(started)}\nexec sleep 900\n',
            )
            with self.sub(script="lock.py", mode="interrupted"):
                self.interrupt(started, "lock.py", "--real")

            # Interrupting autorun.py --real also ends detached Session processes, installs no timer, and clears workspace
            started_session = self.top / "autorun-session.pid"
            launchctl_log = self.top / "autorun-launchctl.log"
            quick.fake_bin(self.bins, "launchctl", f'printf "%s\\n" "$*" >> {quick.slash(launchctl_log)}\nexit 0\n')
            quick.fake_bin(
                self.bins,
                "claude",
                'if [ "$1" = "-p" ] && [ "$2" = "/usage" ]; then\n'
                '  printf "Current session: 10%% used · resets in 3h 0m\\nCurrent week (all models): 5%% used · resets in 4d 0h\\n"\n'
                '  exit 0\n'
                'fi\n'
                f'printf "%s" "$$" > {quick.slash(started_session)}\n'
                'exec sleep 900\n',
            )
            quick.fake_bin(
                self.bins,
                "agy",
                'if [ "$1" = "usage" ]; then\n'
                '  printf \'{"command":{"data":{"groups":[{"name":"all","buckets":[{"window":"5h","remaining_fraction":0.9}]}]}}}\\n\'\n'
                '  exit 0\n'
                'fi\nexit 0\n',
            )
            with self.sub(script="autorun.py", mode="interrupted"):
                self.interrupt(started_session, "autorun.py", "--real", "--app", "none",
                               "--builder", "claude-code", "--reviewer", "antigravity", "--tickets", "1", "--poll", "0.2")
                if launchctl_log.exists():
                    lc = launchctl_log.read_text(encoding="utf-8")
                    self.assertNotIn("bootout", lc)
                    self.assertNotIn("bootstrap", lc)

    def test_listed(self):
        apps_md = HERE / "apps.md"
        self.assertTrue(apps_md.is_file(), "tests/trials/apps.md is missing")
        text = apps_md.read_text(encoding="utf-8")
        for name in SCRIPTS:
            with self.subTest(script=name):
                self.assertIn(name, text)
                self.assertIn(f"python3 tests/trials/{name}", text)
        self.assertIn("T3 Code", text)
        self.assertIn("command", text.lower())

        # Nothing private in any file owned by this Ticket
        private = {
            "an address": r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
            "an e-mail or ssh address": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*",
            "a home folder": r"(?:/Users|/home|[A-Za-z]:[\\/]+Users)[\\/]+\w",
        }
        for name in (*SCRIPTS, "apps.md", "test_runs.py"):
            content = (HERE / name).read_text(encoding="utf-8")
            for what, pattern in private.items():
                with self.subTest(file=name, what=what):
                    self.assertIsNone(re.search(pattern, content))


if __name__ == "__main__":
    unittest.main()
