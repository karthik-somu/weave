"""Tests for many Harnesses from one repo (v0.13, ADR-0018). Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from test_loom import LOOM, LoomTestCase, sh  # noqa: F401  (shared fixtures)

sys.path.insert(0, str(LOOM.parent))
import acp  # noqa: E402
import harness as H  # noqa: E402
import models as M  # noqa: E402

FAKE_ACP = textwrap.dedent('''\
    import json, sys
    def send(m):
        m["jsonrpc"] = "2.0"; sys.stdout.write(json.dumps(m) + "\\n"); sys.stdout.flush()
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        m = json.loads(line)
        meth = m.get("method")
        if meth == "initialize":
            send({"id": m["id"], "result": {"protocolVersion": 1, "agentInfo": {"name": "fake"}}})
        elif meth == "session/new":
            open("cwd.txt", "w").write(m["params"]["cwd"])
            send({"id": m["id"], "result": {"sessionId": "s1", "configOptions": [{"id": "model", "category": "model",
                  "type": "select", "currentValue": "small", "options": [{"value": "small"}, {"value": "big"}]}]}})
        elif meth == "session/set_config_option":
            open("model.txt", "w").write(m["params"]["value"]); send({"id": m["id"], "result": {}})
        elif meth == "session/prompt":
            send({"id": 99, "method": "fs/read_text_file", "params": {"path": "x"}})
            fs = json.loads(sys.stdin.readline())
            send({"id": 100, "method": "session/request_permission", "params": {"sessionId": "s1",
                  "toolCall": {"title": "edit a file"}, "options": [{"optionId": "no", "kind": "reject_once"},
                  {"optionId": "yes", "name": "Allow", "kind": "allow_once"}]}})
            perm = json.loads(sys.stdin.readline())
            open("answers.json", "w").write(json.dumps([fs, perm]))
            open("brief.txt", "w").write(m["params"]["prompt"][0]["text"])
            send({"method": "session/update", "params": {"sessionId": "s1", "update": {
                  "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "all done"}}}})
            send({"id": m["id"], "result": {"stopReason": "end_turn"}})
''')


def fake_bin(d: Path, name: str, body: str = "exit 0") -> Path:
    p = d / name
    p.write_text(f"#!/bin/sh\n{body}\n")
    p.chmod(0o755)
    return p


def wait_for(cond, seconds=20.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


class ChooseTests(unittest.TestCase):
    """loom's routing rule, with no repo: filter, then rank."""

    def setUp(self):
        self.cfg = {"harness": {
            "claude-code": {"models": {"deep": "opus", "standard": "sonnet", "fast": "haiku"}, "context": 1_000_000},
            "codex": {"models": {"standard": "sol", "fast": "luna"}, "context": 272_000, "overhead": 15_000},
            "opencode": {"models": {"fast": "ollama/qwen"}, "context": 32_768, "overhead": 8_000, "roles": ["implementer"]},
        }}
        self.profs = H.profiles(self.cfg)
        for p in self.profs.values():
            p.bin = sys.executable  # "installed"

    def choose(self, **kw):
        args = dict(tier="standard", size="S", role="implementer", reading=5_000)
        args.update(kw)
        return H.choose(self.profs, self.cfg, "claude-code", **args)

    def test_home_with_native_sub_agents_wins_ties(self):
        self.assertEqual(self.choose().profile.name, "claude-code")

    def test_missing_tier_role_and_cap_filter(self):
        c = self.choose(tier="deep", pinned="codex")
        self.assertIsNone(c.profile)
        self.assertIn("no model for the deep tier", c.why[0])
        self.assertIsNone(self.choose(tier="fast", pinned="opencode", role="reviewer").profile)
        self.cfg["harness"]["codex"]["concurrency"] = 1
        self.profs = H.profiles(self.cfg)
        self.profs["codex"].bin = sys.executable
        self.assertIsNone(self.choose(pinned="codex", busy={"codex": 1}).profile)

    def test_fit_check_counts_overhead_and_reading(self):
        # 32768 * 2/3 = 21845, minus 8000 overhead and 5000 reading = 8845 < 12000 (XS)
        c = self.choose(tier="fast", size="XS", pinned="opencode")
        self.assertIsNone(c.profile)
        self.assertIn("Size XS needs 12k", c.why[0])
        self.assertEqual(self.choose(tier="fast", size="XS", pinned="opencode", reading=1000).profile.name, "opencode")

    def test_reviewer_prefers_another_harness_then_another_model(self):
        c = self.choose(role="reviewer", avoid_harness="claude-code", avoid_model="sonnet")
        self.assertEqual((c.profile.name, c.model), ("codex", "sol"))
        only = {"claude-code": self.profs["claude-code"]}
        c = H.choose(only, self.cfg, "claude-code", tier="standard", size="S", role="reviewer", reading=0,
                     avoid_harness="claude-code", avoid_model="sonnet")
        self.assertEqual(c.profile.name, "claude-code")  # never blocks
        self.assertTrue(any("no other Harness" in w for w in c.why))

    def test_unknown_context_skips_all_but_home(self):
        del self.cfg["harness"]["codex"]["context"]
        self.profs = H.profiles(self.cfg)
        self.profs["codex"].bin = sys.executable
        self.assertIn("context unknown", self.choose(pinned="codex").why[0])
        del self.cfg["harness"]["claude-code"]["context"]
        p = H.profiles(self.cfg)["claude-code"]
        self.assertTrue(H.fits(p, "M", 0, self.cfg, "claude-code")[0])

    def test_legacy_models_tables_read_as_profiles_and_hermes_has_one_model(self):
        p = H.profiles({"models": {"claude-code": {"standard": "sonnet"}}})["claude-code"]
        self.assertTrue(p.legacy)
        self.assertEqual(p.model("standard"), "sonnet")
        h = H.profiles({"harness": {"hermes": {"models": {"standard": "nous/x"}}}})["hermes"]
        self.assertEqual(h.model("deep"), "nous/x")

    def test_home_detection_order(self):
        self.assertEqual(H.detect_home({}, {"WEAVE_HARNESS": "codex", "CLAUDECODE": "1"}), "codex")
        self.assertEqual(H.detect_home({"run": {"home": "opencode"}}, {"CLAUDECODE": "1"}), "opencode")
        self.assertEqual(H.detect_home({"harness": "codex"}, {}), "codex")   # the pre-v0.13 top-level key
        self.assertEqual(H.detect_home({}, {"CLAUDECODE": "1"}), "claude-code")
        self.assertEqual(H.detect_home({}, {"OPENCODE": "1"}), "opencode")
        self.assertEqual(H.detect_home({}, {"CODEX_HOME": "/x"}), "manual")  # a user setting, not a Codex shell


class ModelsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["XDG_CACHE_HOME"] = self.tmp.name
        os.environ["CODEX_HOME"] = str(Path(self.tmp.name) / "codex")

    def tearDown(self):
        os.environ.pop("XDG_CACHE_HOME", None)
        os.environ.pop("CODEX_HOME", None)
        self.tmp.cleanup()

    def write_codex_catalog(self):
        home = Path(os.environ["CODEX_HOME"]); home.mkdir()
        (home / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "gpt-6-luna", "visibility": "list", "context_window": 272000, "effective_context_window_percent": 95},
            {"slug": "gpt-reserve", "visibility": "hide", "context_window": 272000},
            {"slug": "gpt-5.6-luna", "visibility": "list", "context_window": 200000}]}))

    def test_codex_windows_come_from_codex_own_catalog(self):
        self.write_codex_catalog()
        w = M.lookup("codex", "gpt-6-luna", offline=True)
        self.assertEqual((w.context, w.source), (258_400, "Codex's model catalog"))
        self.assertEqual(M.codex_listed(), ["gpt-6-luna", "gpt-5.6-luna"])

    def test_no_codex_catalog_means_no_list(self):
        self.assertIsNone(M.codex_listed())

    def test_offline_lookups_use_harness_defaults_aliases_and_the_snapshot(self):
        self.assertEqual(M.lookup("codex", "gpt-6.3-astra", offline=True).context, 272_000)
        w = M.lookup("claude-code", "sonnet", offline=True)
        self.assertEqual(w.context, 1_000_000)
        self.assertIn("snapshot", w.source)
        self.assertIsNone(M.lookup("opencode", "someone/unknown-model", offline=True).context)

    def test_cached_catalogue_wins_over_the_snapshot(self):
        d = Path(self.tmp.name) / "weave" / "models"
        d.mkdir(parents=True)
        (d / "models-dev.json").write_text(json.dumps({"anthropic": {"models": {"claude-sonnet-5-5": {"limit": {"context": 200_000}}}}}))
        w = M.lookup("claude-code", "sonnet", offline=True)
        self.assertEqual((w.context, w.source), (200_000, "models.dev"))

    def test_a_local_model_with_no_server_is_unknown_never_guessed(self):
        os.environ["OLLAMA_HOST"] = "http://127.0.0.1:9"  # nothing listens on the discard port
        try:
            w = M.lookup("opencode", "ollama/qwen3-coder", offline=True)
        finally:
            os.environ.pop("OLLAMA_HOST")
        self.assertIsNone(w.context)

    def test_the_fix_names_the_ollama_setting(self):
        w = M.Window(4096, "ollama (default)", 131_072)
        self.assertIn("OLLAMA_CONTEXT_LENGTH=65536", w.fix)


class AcpClientTests(unittest.TestCase):
    def test_a_session_runs_in_the_folder_sets_the_model_and_approves(self):
        with tempfile.TemporaryDirectory() as d:
            agent = Path(d) / "agent.py"
            agent.write_text(FAKE_ACP)
            rc = acp.run(f"{sys.executable} {agent}", d, "the brief", model="big", timeout=20)
            self.assertEqual(rc, 0)
            self.assertEqual((Path(d) / "model.txt").read_text(), "big")
            self.assertEqual((Path(d) / "cwd.txt").read_text(), d)
            self.assertEqual((Path(d) / "brief.txt").read_text(), "the brief")
            fs, perm = json.loads((Path(d) / "answers.json").read_text())
            self.assertEqual(fs["error"]["code"], -32601)  # no file system offered
            self.assertEqual(perm["result"]["outcome"], {"outcome": "selected", "optionId": "yes"})

    def test_model_names_match_under_a_provider_prefix(self):
        values = ["nous:x/y", "openrouter:openrouter/nvidia/n:free", "openrouter:nvidia/n:free"]
        self.assertEqual(acp.match_model(values, "nvidia/n:free"), "openrouter:nvidia/n:free")
        self.assertEqual(acp.match_model(values, "openrouter/nvidia/n:free"), "openrouter:openrouter/nvidia/n:free")
        self.assertEqual(acp.match_model(["big"], "big"), "big")
        self.assertIsNone(acp.match_model(values, "other"))

    def test_a_missing_agent_is_a_launch_error(self):
        self.assertEqual(acp.run("/nonexistent/agent acp", tempfile.gettempdir(), "x", timeout=2), 2)


class RoutingRepoTests(LoomTestCase):
    """Profiles in a real repo: warp, thread, shuttle, Hosts, ACP, wait, bind."""

    def setUp(self):
        super().setUp()
        self.bin = Path(self.env["PATH"].split(":")[0])
        fake_bin(self.bin, "claude")
        fake_bin(self.bin, "codex")
        self.env["CLAUDECODE"] = "1"
        shutil.rmtree(self.repo / ".orchestrator")
        self.loom("warp")   # again, now that two Harnesses are installed

    def profiles(self, text: str):
        p = self.repo / ".orchestrator" / "config.toml"
        p.write_text(re.sub(r"(?ms)^# Harness profiles.*", "", p.read_text()) + "\n" + textwrap.dedent(text))

    def test_warp_writes_profiles_for_installed_harnesses(self):
        shutil.rmtree(self.repo / ".orchestrator")
        out = self.loom("warp")
        cfg = (self.repo / ".orchestrator" / "config.toml").read_text()
        self.assertIn("[harness.claude-code]", cfg)
        self.assertIn("[harness.codex]", cfg)
        self.assertIn("context = 272000  # loom: codex default", cfg)
        self.assertNotIn("[models.", cfg)
        self.assertIn("harness claude-code (home)", out)

    def test_rethread_migrates_old_models_tables_once(self):
        p = self.repo / ".orchestrator" / "config.toml"
        text = re.sub(r"(?ms)^# Harness profiles.*", "", p.read_text())
        p.write_text(text + '\n[models.claude-code]\ndeep = "opus"\nstandard = "sonnet"\nfast = "haiku"\n')
        out = self.loom("rethread")
        new = p.read_text()
        self.assertIn("# [models.claude-code]", new)
        self.assertIn('models = { deep = "opus", standard = "sonnet", fast = "haiku" }', new)
        self.assertIn("Harness profiles added for claude-code", out)
        self.assertNotIn("Harness profiles added", self.loom("rethread"))

    def test_rethread_adds_a_profile_for_a_harness_installed_later(self):
        fake_bin(self.bin, "opencode")
        self.assertIn("opencode is installed but has no profile", self.loom("host"))
        out = self.loom("rethread")
        self.assertIn("Harness profiles added for opencode", out)
        self.assertIn("[harness.opencode]", (self.repo / ".orchestrator" / "config.toml").read_text())
        self.assertNotIn("has no profile", self.loom("host"))
        self.assertNotIn("Harness profiles added", self.loom("rethread"))

    def test_a_codex_profile_keeps_only_models_codex_lists(self):
        home = Path(self.env["CODEX_HOME"]); home.mkdir(parents=True, exist_ok=True)
        (home / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "gpt-6-luna", "visibility": "list", "context_window": 272000, "effective_context_window_percent": 95},
            {"slug": "gpt-5.6-luna", "visibility": "list", "context_window": 272000}]}))
        shutil.rmtree(self.repo / ".orchestrator")
        self.loom("warp")
        cfg = (self.repo / ".orchestrator" / "config.toml").read_text()
        block = cfg[cfg.index("[harness.codex]"):]
        self.assertIn('models = { fast = "gpt-6-luna" }', block)
        self.assertIn("Codex lists: gpt-6-luna, gpt-5.6-luna", block)
        self.assertIn("context = 258400  # loom: Codex's model catalog", block)

    def test_refresh_never_touches_a_value_you_set(self):
        self.profiles('''
            [harness.claude-code]
            models = { standard = "sonnet" }
            context = 123456
            ''')
        self.loom("rethread")
        self.assertIn("context = 123456\n", (self.repo / ".orchestrator" / "config.toml").read_text())

    def test_native_brief_names_harness_model_and_window(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertIn("- Harness: claude-code · sonnet · window 1000k: checkpoint near 666k", out)
        self.assertIn("WEAVE_HARNESS=claude-code WEAVE_MODEL=sonnet", out)
        self.assertNotIn("Paste into", out)

    def test_a_ticket_that_fits_no_harness_is_refused_at_planning(self):
        self.profiles('''
            [harness.claude-code]
            models = { fast = "haiku" }
            context = 30000
            ''')
        self.ticket("auth", 1, "Login form")
        out = self.loom("thread", "auth", ok=False)
        self.assertIn("fits no Harness", out)
        self.assertIn("claude-code: no model for the standard tier", out)

    def test_xs_is_for_mechanical_work(self):
        self.ticket("auth", 1, "Login form", size="XS")
        self.assertIn("Size XS is for mechanical work", self.loom("thread", "auth", ok=False))
        p = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*"))
        p.write_text(p.read_text().replace("**Tier:** standard", "**Tier:** fast"))
        self.loom("thread", "auth")

    def test_pinned_harness_and_reviewer_on_another_harness(self):
        self.profiles('''
            [harness.claude-code]
            models = { standard = "sonnet" }
            context = 1000000

            [harness.codex]
            models = { standard = "sol" }
            context = 272000
            ''')
        self.ticket("auth", 1, "Login form")
        p = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*"))
        p.write_text(p.read_text().replace("**Tier:** standard", "**Tier:** standard\n\n**Harness:** codex"))
        out = self.loom("thread", "auth", "--approve")
        self.assertIn("auth/01  codex · sol", out)
        out = self.loom("shuttle", "auth/01")
        self.assertIn("Paste into: codex · sol", out)  # codex isn't Home and no Host runs: manual
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        rb = self.loom("inspect", "auth/01", "--brief")
        self.assertIn("WEAVE_HARNESS=claude-code", rb)   # not the Implementer's Harness
        self.assertNotIn("Record your verdict yourself", rb)   # native: the Orchestrator records it

    def test_a_remote_reviewer_records_its_own_verdict_and_rethread_settles(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.env.pop("CLAUDECODE")   # an Orchestrator with no native sub-agents: the Reviewer brief is pasted
        rb = self.loom("inspect", "auth/01", "--brief")
        self.assertIn("Record your verdict yourself", rb)
        self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", role="reviewer", stdin="fine")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")  # only the Orchestrator verifies
        self.assertIn("VERIFIED (its Reviewer recorded the verdict)", self.loom("rethread"))
        self.loom("inspect", "auth/01", "--human", "pass", role="reviewer", ok=False)

    def test_t3_host_gets_the_worktree_and_brief_and_bind_cleans_up(self):
        calls = self.base / "t3-calls"
        fake_bin(self.bin, "t3", f'printf "%s\\n" "$*" >> {calls}; [ "$2" = start ] && cat > {calls}.stdin; exit 0')
        self.env["WEAVE_HOSTS"] = "t3"
        self.profiles('''
            [harness.claude-code]
            models = { standard = "sonnet" }
            context = 1000000

            [harness.codex]
            models = { standard = "sol" }
            context = 272000
            ''')
        self.ticket("auth", 1, "Login form")
        p = next((self.repo / ".orchestrator/features/auth/issues").glob("01-*"))
        p.write_text(p.read_text().replace("**Tier:** standard", "**Tier:** standard\n\n**Harness:** codex"))
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertIn("Launched implementer", out)
        self.assertIn("in T3 Code · codex · sol", out)
        log = calls.read_text()
        wt = os.path.realpath(self.wt("auth/01"))
        self.assertIn(f"project add {wt}", log)
        self.assertIn(f"thread start --provider codex --model sol --json {wt} -", log)
        self.assertIn("WEAVE_HARNESS=codex WEAVE_MODEL=sol", Path(f"{calls}.stdin").read_text())
        sessions = self.repo / ".orchestrator/features/auth/sessions"
        self.assertTrue(list(sessions.glob("01-*.brief.md")))
        self.assertIn("features/*/sessions/", (self.repo / ".orchestrator/.gitignore").read_text())
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        out = self.loom("bind", "auth/01")
        self.assertFalse(sessions.exists())
        self.assertIn(f"project remove {wt}", calls.read_text())
        self.assertNotIn("kept its project", out)  # the fake t3 removed it

    def test_t3_counts_as_running_outside_a_project_but_not_when_down(self):
        fake_bin(self.bin, "t3", "echo \"No T3 Code project matches '.'\" >&2; exit 1")
        env = dict(os.environ, PATH=self.env["PATH"])
        probe = [sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import harness; print(harness.host_running('t3'))",
                 str(LOOM.parent)]
        self.assertEqual(subprocess.run(probe, env=env, capture_output=True, text=True).stdout.strip(), "True")
        fake_bin(self.bin, "t3", "echo 'No running T3 Code server uses /x. Start T3 Code, then retry.' >&2; exit 1")
        self.assertEqual(subprocess.run(probe, env=env, capture_output=True, text=True).stdout.strip(), "False")

    def test_inside_t3_the_orchestrator_is_told_to_delegate(self):
        fake_bin(self.bin, "t3")
        self.env.update(WEAVE_HOSTS="t3", T3CODE_THREAD_ID="th1")
        self.profiles('''
            [harness.claude-code]
            models = { standard = "sonnet" }
            context = 1000000
            roles = ["reviewer"]

            [harness.codex]
            models = { standard = "sol" }
            context = 272000
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertIn("Call delegate_task", out)
        self.assertIn("no new worktree", out)

    def test_orca_needs_the_users_yes_first(self):
        calls = self.base / "orca-calls"
        fake_bin(self.bin, "orca", f'printf "%s\\n" "$*" >> {calls}; exit 0')
        self.env["WEAVE_HOSTS"] = "orca"
        self.profiles('''
            [harness.claude-code]
            models = { standard = "sonnet" }
            context = 1000000
            roles = ["reviewer"]

            [harness.codex]
            models = { standard = "sol" }
            context = 272000
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01", "--no-launch")
        self.assertIn("Orca is running but not set up", out)
        self.assertIn("not set up", self.loom("host"))
        self.loom("host", "orca", "--allow")
        self.assertIn("external-worktree-visibility show", calls.read_text())
        self.assertIn("allowed = true", (self.repo / ".orchestrator/config.toml").read_text())

    def test_acp_session_is_started_detached_and_wait_sees_the_handover(self):
        agent = self.base / "agent.py"
        agent.write_text(FAKE_ACP)
        self.profiles(f'''
            [harness.claude-code]
            models = {{ standard = "sonnet" }}
            context = 1000000
            dispatch = "acp"
            acp = "{self.bin / 'python3'} {agent}"
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.env.pop("CLAUDECODE")
        self.env["WEAVE_HARNESS"] = "claude-code"
        self.set_config('tier = "auto"', 'tier = "manual"')
        out = self.loom("shuttle", "auth/01")
        self.assertIn("in ACP · claude-code · sonnet", out)
        wt = self.wt("auth/01")
        self.assertTrue(wait_for(lambda: (wt / "brief.txt").exists()), out)
        logf = next((self.repo / ".orchestrator/features/auth/sessions").glob("*.log"))
        self.assertTrue(wait_for(lambda: "stopped: end_turn" in logf.read_text()), logf.read_text())
        self.assertIn("approved: edit a file", logf.read_text())
        # loom wait returns once the Session reports through loom
        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", WEAVE_WAIT_POLL="0.2")
        env.pop("WEAVE_HARNESS")
        w = subprocess.Popen([sys.executable, str(LOOM), "wait", "auth/01", "--timeout", "30"], cwd=self.repo, env=env,
                             stdout=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.assertIn("auth/01: now AWAITING_VERIFICATION", w.communicate(timeout=30)[0])

    def test_herdr_opens_a_pane_at_the_worktree_and_sends_the_brief(self):
        calls = self.base / "herdr-calls"
        fake_bin(self.bin, "herdr", f'''printf "%s\\n" "$*" >> {calls}
case "$1 $2" in
  "workspace create") echo '{{"result": {{"root_pane": {{"pane_id": "p7"}}}}}}' ;;
esac
exit 0''')
        self.env["WEAVE_HOSTS"] = "herdr"
        self.profiles('''
            [harness.claude-code]
            models = { standard = "sonnet" }
            context = 1000000
            roles = ["reviewer"]

            [harness.codex]
            models = { standard = "sol" }
            context = 272000
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.assertIn("in herdr · codex · sol", self.loom("shuttle", "auth/01"))
        self.assertTrue(wait_for(lambda: calls.exists() and "agent prompt" in calls.read_text()))
        log = calls.read_text()
        self.assertIn(f"workspace create --cwd {os.path.realpath(self.wt('auth/01'))}", log)
        self.assertIn("agent start implementer-auth-01-d1 --kind codex --pane p7 -- -m sol", log)

    def test_vscode_opens_the_worktree_and_hands_the_brief_to_chat(self):
        calls = self.base / "code-calls"
        fake_bin(self.bin, "code", f'printf "%s\\n" "$*" >> {calls}; [ "$1" = chat ] && cat > {calls}.stdin; exit 0')
        self.profiles('''
            [harness.claude-code]
            models = { standard = "sonnet" }
            context = 1000000
            dispatch = "vscode"
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.assertIn("in VS Code", self.loom("shuttle", "auth/01"))
        self.assertTrue(wait_for(lambda: Path(f"{calls}.stdin").exists() and Path(f"{calls}.stdin").read_text()))
        self.assertIn(f"-n {os.path.realpath(self.wt('auth/01'))}", calls.read_text())
        self.assertIn("chat -r -m agent -", calls.read_text())
        self.assertIn("You are the implementer", Path(f"{calls}.stdin").read_text())

    def test_wait_reports_an_acp_session_that_ended_without_reporting(self):
        self.profiles(f'''
            [harness.claude-code]
            models = {{ standard = "sonnet" }}
            context = 1000000
            dispatch = "acp"
            acp = "{self.bin / 'python3'} -c 'import sys; sys.exit(0)'"
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.env.pop("CLAUDECODE")
        self.env["WEAVE_HARNESS"] = "claude-code"
        self.set_config('tier = "auto"', 'tier = "manual"')
        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", WEAVE_WAIT_POLL="0.2")
        env.pop("WEAVE_HARNESS")
        w = subprocess.Popen([sys.executable, str(LOOM), "wait", "auth/01", "--timeout", "30"], cwd=self.repo, env=env,
                             stdout=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.loom("shuttle", "auth/01")   # the "agent" exits at once: initialize gets no answer
        out = w.communicate(timeout=40)[0]
        self.assertIn("a Session ended without reporting (exit 4)", out)

    def test_wait_times_out_with_exit_code_3(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_WAIT_POLL="0.1")
        r = subprocess.run([sys.executable, str(LOOM), "wait", "auth/01", "--timeout", "0.3"], cwd=self.repo, env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 3)
        self.assertIn("no report after", r.stdout)


class EquivalenceTests(LoomTestCase):
    """A single-Harness repo gets the v0.10 brief, plus the Harness line and the two prefix variables."""

    OLD = "ffdb564"

    def test_brief_matches_v010_apart_from_the_new_harness_details(self):
        root = LOOM.parent.parent.parent.parent
        if subprocess.run(["git", "cat-file", "-e", f"{self.OLD}^{{commit}}"], cwd=root, capture_output=True).returncode:
            self.skipTest("v0.10 commit not in this checkout (shallow clone)")
        old = self.base / "old"
        old.mkdir()
        sh(f"git -C {root} archive {self.OLD} skills/weave | tar -x -C {old}", self.base)
        old_loom = old / "skills/weave/scripts/loom.py"
        twin = self.base / "twin" / "proj"
        twin.parent.mkdir()
        sh(f"git init -q -b main && git config user.email t@t && git config user.name t && echo hi > README.md "
           f"&& git add . && git commit -qm init", twin.parent.joinpath("proj").mkdir() or twin)

        def run(loom_py, repo, *args):
            env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", CLAUDECODE="1")
            return subprocess.run([sys.executable, str(loom_py), *args], cwd=repo, env=env, capture_output=True,
                                  text=True, check=True).stdout

        outs = []
        for loom_py, repo in ((old_loom, twin), (LOOM, self.repo)):
            if loom_py == old_loom:
                run(loom_py, repo, "warp")
            d = repo / ".orchestrator/features/auth/issues"
            d.mkdir(parents=True, exist_ok=True)
            self.repo, keep = repo, self.repo
            self.ticket("auth", 1, "Login form")
            self.repo = keep
            run(loom_py, repo, "thread", "auth", "--approve")
            out = run(loom_py, repo, "shuttle", "auth/01")
            for path, name in ((repo.parent.resolve(), "BASE"), (repo.parent, "BASE"), ((old / "skills").resolve(), "SKILLS"),
                               (old / "skills", "SKILLS"), (LOOM.parent.parent.parent, "SKILLS")):
                out = out.replace(str(path), name)
            outs.append(out.splitlines())
        old_lines, new_lines = outs
        new_lines = [re.sub(r" WEAVE_HARNESS=\S+ WEAVE_MODEL=\S+", "", l) for l in new_lines]
        extra = [l for l in new_lines if l not in old_lines]
        self.assertEqual([l for l in old_lines if l not in new_lines], [])
        self.assertEqual(len(extra), 1, extra)
        self.assertTrue(extra[0].startswith("- Harness: claude-code · sonnet"), extra)


if __name__ == "__main__":
    unittest.main()
