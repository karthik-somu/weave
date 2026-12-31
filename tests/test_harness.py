"""Tests for many Harnesses from one repo (v0.13, ADR-0018). Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import tomllib
from unittest import mock
import unittest
from pathlib import Path

from quick import SYSTEM_DIRS, bin_of, fake_bin, path_of, slash, system  # noqa: F401
from test_loom import LOOM, LoomTestCase, sh  # noqa: F401  (shared fixtures)

sys.path.insert(0, str(LOOM.parent))
import acp  # noqa: E402
import harness as H  # noqa: E402
import loom as L  # noqa: E402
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
        self.assertTrue(any("no other agent" in w for w in c.why))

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
        self.assertEqual(H.detect_home({}, {"CURSOR_AGENT": "1"}), "cursor")
        self.assertEqual(H.detect_home({}, {"CURSOR_TRACE_ID": "x"}), "manual")  # any terminal in Cursor's editor
        self.assertEqual(H.detect_home({}, {"ANTIGRAVITY_AGENT": "1"}), "antigravity")
        self.assertEqual(H.detect_home({}, {"ANTIGRAVITY_CONVERSATION_ID": "x"}), "antigravity")
        self.assertEqual(H.detect_home({}, {"PI_CODING_AGENT": "true"}), "pi")
        self.assertEqual(H.detect_home({}, {"PI_CODING_AGENT_DIR": "/x"}), "manual")  # a user setting
        self.assertEqual(H.detect_home({}, {"GROK_SESSION_ID": "x"}), "grok")
        self.assertEqual(H.detect_home({}, {"GROK_AGENT": "my-profile"}), "manual")  # a user setting
        self.assertEqual(H.detect_home({}, {"WEAVE_HARNESS": "grok-build"}), "grok")
        for v in ("CURSOR_AGENT", "GROK_SESSION_ID", "PI_CODING_AGENT"):   # a Harness started from their terminal inherits theirs
            self.assertEqual(H.detect_home({}, {v: "1", "CLAUDECODE": "1"}), "claude-code")

    def test_only_a_home_with_no_models_uses_its_current_model(self):
        self.assertEqual(H.current_model("pi", {"PI_PROVIDER": "ollama", "PI_MODEL": "qwen"}), "ollama/qwen")
        self.assertEqual(H.current_model("pi", {}), H.CURRENT)
        self.assertEqual(H.current_model("cursor", {}), H.CURRENT)
        self.assertEqual((H.flag_model(H.CURRENT), H.flag_model("ollama/qwen")), ("", "ollama/qwen"))
        p = H.Profile("cursor", current=H.CURRENT)
        self.assertEqual(p.model("deep"), H.CURRENT)
        p.models = {"fast": "x"}
        self.assertIsNone(p.model("deep"))   # models you list bring the Tier rule back
        self.assertIsNone(H.Profile("cursor").model("deep"))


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
            rc = acp.run(system.join([sys.executable, agent]), d, "the brief", model="big", timeout=20)
            self.assertEqual(rc, 0)
            self.assertEqual((Path(d) / "model.txt").read_text(), "big")
            self.assertEqual(os.path.realpath((Path(d) / "cwd.txt").read_text()), os.path.realpath(d))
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

    def ended(self, code: str, before=None) -> tuple[int, str]:
        """Run an agent that is only this Python code, through main(). `before(client, message)`: just before each write.
        Returns (exit file, log); the timeout is long, so waiting for it fails the test."""
        send = acp.Client._send

        def late(client, msg):
            if before:
                before(client, msg)
            send(client, msg)
        with tempfile.TemporaryDirectory() as d:
            agent, brief, end, out = (Path(d) / x for x in ("agent.py", "brief", "exit", "log"))
            agent.write_text(code)
            brief.write_text("x")
            began = time.time()
            with mock.patch.object(acp.Client, "_send", late), open(out, "w") as fh, mock.patch.object(sys, "stdout", fh):
                acp.main(["--command", system.join([sys.executable, agent]), "--cwd", d, "--brief", str(brief), "--exit-file", str(end), "--timeout", "60"])
            self.assertLess(time.time() - began, 30)
            return int(end.read_text()), out.read_text()

    def test_an_agent_that_is_gone_before_a_request_is_written_ends_the_session(self):
        rc, out = self.ended("", lambda c, m: c.proc.wait())
        self.assertEqual(rc, 4)
        self.assertIn("the agent exited during initialize", out)

    def test_the_same_at_a_later_request(self):
        code = ("import json, sys\nm = json.loads(sys.stdin.readline())\n"
                "print(json.dumps({'id': m['id'], 'result': {}}), flush=True)")
        rc, out = self.ended(code, lambda c, m: c.proc.wait() if m.get("method") == "session/new" else None)
        self.assertEqual(rc, 4)
        self.assertIn("the agent exited during session/new", out)

    def test_output_that_ended_before_the_request_is_not_waited_for(self):
        """The agent closed its output but still reads, so the write succeeds and no answer can come."""
        with tempfile.TemporaryDirectory() as d:
            c = acp.Client([sys.executable, "-c", "import os, sys; os.close(1); sys.stdin.read()"], d, 60)
            try:
                c.reader.join(20)
                self.assertFalse(c.reader.is_alive())
                began = time.time()
                with self.assertRaisesRegex(acp.AcpError, "exited during initialize"):
                    c.request("initialize", {})
                self.assertLess(time.time() - began, 30)
            finally:
                c.close()

    def test_an_agent_that_asks_and_stops_listening_ends_the_session(self):
        code = ("import json, os, sys\nsys.stdin.readline()\nos.close(0)\n"
                "print(json.dumps({'id': 9, 'method': 'fs/read_text_file', 'params': {}}), flush=True)")
        rc, out = self.ended(code, lambda c, m: c.proc.wait() if "error" in m else None)
        self.assertEqual(rc, 4)
        self.assertIn("the agent exited during initialize", out)


def serve(routes: dict):
    """Answer loom's HTTP calls from `routes` (path with query → (status, json)), with no sockets: CI runs the
    tests with no network at all, loopback included. Returns (base url, calls, stop)."""
    import urllib.error
    calls = []

    def fake_get(url, timeout, headers=None, data=None):
        path = "/" + url.split("//", 1)[1].split("/", 1)[1]
        calls.append(path)
        status, body = routes.get(path, (404, {"error": "not found"}))
        if status >= 400:
            raise urllib.error.HTTPError(url, status, "error", {}, None)
        return status, json.dumps(body).encode(), {}

    patch = mock.patch.object(M, "_get", fake_get)
    patch.start()
    return "http://127.0.0.1:9", calls, patch.stop


class FakeClient:
    def __init__(self):
        self.sent = []

    def request(self, method, params):
        self.sent.append((method, params))
        return {}


class DocDisagreementTests(unittest.TestCase):
    """Where the tools' own docs disagreed with what loom called (docs/research)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bin = Path(self.tmp.name) / "bin"; self.bin.mkdir()
        self.calls = Path(self.tmp.name) / "calls"
        env = {"PATH": path_of(self.bin, *SYSTEM_DIRS), "XDG_CACHE_HOME": self.tmp.name}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        for v in ("ORCA_CLI_COMMAND", "ORCA_TERMINAL_HANDLE", "OLLAMA_CONTEXT_LENGTH"):
            os.environ.pop(v, None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def log(self) -> str:
        return self.calls.read_text() if self.calls.exists() else ""

    # T3 Code: exit 2 means "waiting" only with --wait, which loom doesn't pass
    def test_t3_exit_2_is_a_failure_not_waiting(self):
        fake_bin(self.bin, "t3", 'echo "usage: bad flag" >&2; exit 2')
        with self.assertRaises(H.HarnessError):
            H.launch_t3(H.Profile("codex"), "m", Path(self.tmp.name), "brief")

    def test_t3_gets_antigravitys_effort_as_an_option(self):
        fake_bin(self.bin, "t3", f'''echo "$@" >> '{self.calls}'; echo "{{}}"''')
        H.launch_t3(H.Profile("antigravity"), "gemini-4-neon-high", Path(self.tmp.name), "brief")
        H.launch_t3(H.Profile("codex"), "some-model-high", Path(self.tmp.name), "brief")
        self.assertIn("--provider antigravity --model gemini-4-neon --option thought_level=high", self.log())
        self.assertIn("--model some-model-high", self.log())

    def test_t3_with_full_access_gets_no_session(self):
        fake_bin(self.bin, "t3", f'''echo "$@" >> '{self.calls}'; echo "{{}}"''')
        with mock.patch.dict(os.environ, {"T3CODE_HOME": self.tmp.name}), mock.patch.object(H.guard, "lock_state", return_value="off"):       # no settings there, so T3 Code's own default
            for name in ("claude-code", "antigravity"):
                with self.subTest(name), self.assertRaisesRegex(H.HarnessError, "full access.*Auto"):
                    H.launch_t3(H.Profile(name), "", Path(self.tmp.name), "brief")
            self.assertEqual(self.log(), "")
            host, notes = H.pick_host({"run": {"hosts": ["t3"]}}, H.Profile("antigravity"), {})
            self.assertIsNone(host)
            self.assertIn("isn't started in T3 Code", " ".join(notes))
            with mock.patch.object(H.guard, "lock_state", return_value="on"):   # the lock holds Claude Code to Auto there, and only that
                self.assertEqual([bool(H.t3_open(H.Profile(n))) for n in ("claude-code", "antigravity")], [False, True])

    # Orca
    def test_orca_status_exit_0_with_app_not_running_is_down(self):
        fake_bin(self.bin, "orca", """echo '{"ok":true,"result":{"app":{"running":false}}}'""")
        self.assertFalse(H.host_running("orca"))
        fake_bin(self.bin, "orca", """echo '{"ok":true,"result":{"app":{"running":true}}}'""")
        self.assertTrue(H.host_running("orca"))

    def test_orca_cli_command_wins_and_linux_never_runs_bare_orca(self):
        fake_bin(self.bin, "orca"); ide = fake_bin(self.bin, "orca-ide")
        with mock.patch.object(H.system, "NAME", "linux"):
            self.assertEqual(H.host_bin("orca"), str(ide))
        ide.unlink()
        with mock.patch.object(H.system, "NAME", "linux"):
            self.assertIsNone(H.host_bin("orca"))   # bare `orca` on Linux is the GNOME screen reader
        mine = fake_bin(self.bin, "my-orca")
        os.environ["ORCA_CLI_COMMAND"] = str(mine)
        with mock.patch.object(H.system, "NAME", "linux"):
            self.assertEqual(H.host_bin("orca"), str(mine))

    def test_orca_routes_only_agents_this_orca_has(self):
        H._ORCA_AGENTS.clear(); self.addCleanup(H._ORCA_AGENTS.clear)
        fake_bin(self.bin, "orca", """case "$1 $2" in
  "agent installed") echo '{"ok":true,"result":{"agents":[{"id":"claude"},{"id":"hermes"}]}}' ;;
  *) echo '{"ok":true,"result":{"app":{"running":true}}}' ;;
esac""")
        cfg = {"host": {"orca": {"allowed": True}}, "run": {"hosts": ["orca"]}}
        env = {"WEAVE_HOSTS": "orca"}
        self.assertEqual(H.pick_host(cfg, H.Profile("hermes"), env)[0], "orca")
        self.assertIsNone(H.pick_host(cfg, H.Profile("codex"), env)[0])   # not in this Orca
        self.assertIsNone(H.host_id("orca", H.Profile("goose")))

    def test_orca_launch_waits_until_orca_sees_the_new_worktree(self):
        wt = Path(self.tmp.name); n = Path(self.tmp.name) / "n"
        fake_bin(self.bin, "orca", f'''printf "%s\\n" "$*" >> '{self.calls}'
if [ "$1 $2" = "worktree ps" ]; then
  echo x >> '{n}'
  if [ $(wc -l < '{n}') -ge 3 ]; then echo '{{"result":{{"worktrees":[{{"path":"{slash(wt)}"}}]}}}}'
  else echo '{{"result":{{"worktrees":[]}}}}'; fi
else echo "{{}}"; fi''')
        H.launch_orca(H.Profile("codex"), "m", wt, "brief", {})
        self.assertEqual(self.log().count("worktree ps"), 3)
        self.assertLess(self.log().index("worktree ps"), self.log().index("agent launch"))
        self.assertFalse(H.orca_sees(str(self.bin / "orca"), Path("/nowhere"), 0.2))

    def test_orca_follows_a_chat_and_a_terminal(self):
        """Orca opens one or the other for `agent launch`, as its settings say (seen 2026-12-28)."""
        said = {"agent list": {"agents": [{"terminalHandle": "term_1", "state": "waiting"}, {"terminalHandle": "term_2", "state": "working"},
                                          {"terminalHandle": "term_3", "state": "idle"}]},
                "terminal list": {"terminals": [{"handle": f"term_{n}"} for n in range(1, 5)]},
                "agent show": {"places": [{"state": "idle"}]}}

        def run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": said[" ".join(cmd[1:3])]}), "")
        with mock.patch.object(H, "host_bin", lambda n: "orca"), mock.patch.object(H.subprocess, "run", run):
            at = [H.session_state("orca", f"term_{n}", "terminal") for n in range(1, 6)]
            self.assertEqual([x for x, _ in at], ["stopped", "working", "stopped", "working", "ended"])
            self.assertEqual(at[0][1], "it is waiting for an answer in Orca")
            self.assertEqual(H.session_state("orca", "s1", "agent"), ("stopped", "its chat in Orca is idle"))
            said["agent show"]["places"] = []
            self.assertEqual(H.session_state("orca", "s1", "agent")[0], "ended")

    def test_orca_is_found_inside_its_app_on_windows(self):
        """Its installer there leaves the PATH alone (seen on a PC, 2026-12-28)."""
        exe = Path(self.tmp.name) / "Programs/Orca/resources/bin/orca.exe"
        exe.parent.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp.name, "ORCA_CLI_COMMAND": ""}), mock.patch.object(H.system, "WINDOWS", True), \
                mock.patch.object(H.system, "NAME", "windows"), mock.patch.object(H.shutil, "which", lambda *a, **k: None):
            self.assertIsNone(H.host_bin("orca"))
            exe.write_text("")
            self.assertEqual(H.host_bin("orca"), str(exe))

    def test_orca_cli_inside_the_mac_app_when_not_on_path(self):
        app = Path(self.tmp.name) / "Orca.app/Contents/Resources/bin"; app.mkdir(parents=True)
        cli = fake_bin(app, "orca")
        with mock.patch.dict(H.HOSTS["orca"], {"bundle": [str(cli)]}), mock.patch.object(H.system, "NAME", "mac"), \
                mock.patch.object(H.system, "WINDOWS", False):
            self.assertEqual(H.host_bin("orca"), str(cli))

    def test_orca_launch_uses_agent_launch_and_passes_model_only_where_honoured(self):
        wt = Path(self.tmp.name)
        fake_bin(self.bin, "orca", f'''printf "%s\\n" "$*" >> '{self.calls}'
[ "$1 $2" = "worktree ps" ] && echo '{{"result":{{"worktrees":[{{"path":"{slash(wt)}"}}]}}}}' || echo "{{}}"''')
        cfg = {"host": {"orca": {"allowed": True, "orchestration": True}}}
        os.environ["ORCA_TERMINAL_HANDLE"] = "t1"
        H.launch_orca(H.Profile("codex"), "gpt-x", wt, "the brief", cfg)
        self.assertIn(f"agent launch --agent codex --worktree path:{wt} --model gpt-x", self.log())
        self.assertNotIn("worker-start", self.log())
        res = H.launch_orca(H.Profile("gemini", hosts={"orca": "gemini"}), "gem-x", wt, "the brief", {})
        self.assertNotIn("--model gem-x", self.log())
        self.assertIn("own model setting", res.get("note", ""))

    def test_orca_says_when_an_agent_didnt_get_its_brief(self):
        """Its agent stood at a question for the user, and Orca gave up on it after 60 s (seen 2026-12-28)."""
        out = {"result": {"outcome": {"kind": "terminal", "handle": "term_1"}, "prompt": {"delivery": "submit", "outcome": "not-delivered"}}}
        with mock.patch.object(H, "host_bin", lambda n: "orca"), mock.patch.object(H, "orca_sees", lambda *a: True), \
                mock.patch.object(H, "_run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")):
            with self.assertRaisesRegex(H.HarnessError, "only you can answer.*start the Ticket again"):
                H.launch_orca(H.Profile("claude-code"), "haiku", Path(self.tmp.name), "the brief", {}, environ={})
            out["result"]["prompt"]["outcome"] = "handed-to-terminal"
            self.assertEqual(H.launch_orca(H.Profile("claude-code"), "haiku", Path(self.tmp.name), "the brief", {}, environ={})["ref"], "term_1")

    def test_an_app_that_doesnt_answer_is_said_without_the_brief(self):
        with mock.patch.object(H.subprocess, "run", mock.Mock(side_effect=subprocess.TimeoutExpired("x", 100))), self.assertRaises(H.HarnessError) as e:
            H._run(["orca", "--prompt", "word " * 500])
        self.assertLess(len(str(e.exception)), 260)
        self.assertIn("no answer in 100 s", str(e.exception))

    # herdr
    def test_a_brief_waits_until_the_user_answered_the_terminals_question(self):
        """Claude Code asks whether to trust a new folder, and `hc send` refuses while it does (seen 2026-12-28)."""
        said = iter([("run", {}), ("wait", {"reason": "status", "status": "blocked"}), ("get", {"status": {"state": "blocked"}}), ("get", {"status": "idle"}),
                     ("wait", {"reason": "status", "status": "idle"}), ("send", {})])
        did = []

        def run(cmd, **kw):
            did.append(cmd[1])
            what, d = next(said)
            self.assertEqual(what, cmd[1])
            return subprocess.CompletedProcess(cmd, 0, json.dumps(d), "")
        with mock.patch.object(H, "host_bin", lambda n: "hc"), mock.patch.object(H, "_run", run), mock.patch.object(H, "HC_ANSWER_POLL", 0):
            self.assertEqual(H.herdr_sequence("/w", "a", "the brief", ["claude"]), 0)
        self.assertEqual(did, ["run", "wait", "get", "get", "wait", "send"])

    def test_a_question_nobody_answers_gets_no_brief(self):
        did = []

        def run(cmd, **kw):
            did.append(cmd[1])
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"reason": "status", "status": "blocked"}), "")
        with mock.patch.object(H, "host_bin", lambda n: "hc"), mock.patch.object(H, "_run", run), mock.patch.object(H, "HC_ANSWER_WAIT", -1):
            self.assertEqual(H.herdr_sequence("/w", "a", "the brief", []), 1)
        self.assertNotIn("send", did)

    def test_opencode_gets_its_model_through_inline_config(self):
        argv = H.agent_argv(H.Profile("opencode"), "opencode", "opencode/flint")
        self.assertEqual(argv, ["env", 'OPENCODE_CONFIG_CONTENT={"model": "opencode/flint"}', "opencode", "--standalone"])
        self.assertEqual(H.agent_argv(H.Profile("codex", model_flag="-m"), "codex", "luna"), ["codex", "-m", "luna"])

    def test_herdr_is_herdr_core_hc_and_probes_its_server(self):
        self.assertEqual((H.HOSTS["herdr"]["bin"], H.HOSTS["herdr"]["probe"]), ("hc", ["server", "status", "--json"]))
        core = fake_bin(self.bin, "herdr-core")
        self.assertEqual(H.host_bin("herdr"), str(core))   # installs may only have herdr-core

    def test_herdr_agent_names_fit_its_pattern(self):
        long = "implementer-a-very-long-feature-name-indeed-07-d2"
        n = H.herdr_name(long)
        self.assertRegex(n, r"^[a-z][a-z0-9_-]{0,31}$")
        self.assertNotEqual(n, H.herdr_name(long.replace("d2", "d3")))   # still unique per dispatch
        self.assertEqual(H.herdr_name("reviewer-auth-01"), "reviewer-auth-01")
        self.assertRegex(H.herdr_name("9Bad Name"), r"^[a-z][a-z0-9_-]{0,31}$")

    # ACP
    def test_acp_model_choices_may_come_in_groups(self):
        c = FakeClient()
        opts = [{"id": "model", "category": "model", "type": "select", "options": [
            {"group": "fast", "name": "Fast", "options": [{"value": "small"}]},
            {"group": "big", "name": "Big", "options": [{"value": "large"}]}]}]
        self.assertTrue(acp.set_model(c, "s1", opts, "large"))
        self.assertEqual(c.sent[-1][1]["value"], "large")

    def test_acp_model_option_found_without_a_category(self):
        c = FakeClient()
        opts = [{"id": "mode", "name": "Mode", "type": "select", "options": [{"value": "plan"}]},
                {"id": "model", "name": "Model", "type": "select", "options": [{"value": "large"}]}]
        self.assertTrue(acp.set_model(c, "s1", opts, "large"))
        self.assertEqual(c.sent[-1][1]["configId"], "model")

    # Ollama: a Modelfile's num_ctx sets the window when the model isn't loaded
    def test_ollama_reads_num_ctx_from_the_modelfile(self):
        url, _, stop = serve({
            "/api/show": (200, {"model_info": {"general.architecture": "qwen", "qwen.context_length": 131072},
                                "parameters": "num_keep 24\nnum_ctx                        16384\nstop \"x\""}),
            "/api/ps": (200, {"models": []})})
        self.addCleanup(stop)
        os.environ["OLLAMA_HOST"] = url
        w = M.ollama("qwen")
        self.assertEqual((w.context, w.maximum), (16384, 131072))
        self.assertIn("num_ctx", w.source)

    # llama.cpp
    def test_llamacpp_single_server_answers_only_for_its_own_model(self):
        url, _, stop = serve({
            "/v1/models": (200, {"data": [{"id": "../models/Qwen3-8B-Q4_K_M.gguf", "meta": {"n_ctx_train": 40960}}]}),
            "/props": (200, {"default_generation_settings": {"n_ctx": 8192}})})
        self.addCleanup(stop)
        os.environ["LLAMACPP_HOST"] = url
        self.assertEqual(M.llamacpp("Qwen3-8B-Q4_K_M").context, 8192)
        self.assertIsNone(M.llamacpp("some-other-model"))

    def test_llamacpp_router_mode_asks_for_the_model_without_loading_it(self):
        mid = "ggml-org/gemma-3-4b-it-GGUF:Q4_K_M"
        q = "/props?model=ggml-org%2Fgemma-3-4b-it-GGUF%3AQ4_K_M&autoload=false"
        url, calls, stop = serve({
            "/v1/models": (200, {"data": [{"id": mid}]}),
            "/props": (400, {"error": "model name is missing from the request"}),
            q: (200, {"default_generation_settings": {"n_ctx": 4096}})})
        self.addCleanup(stop)
        os.environ["LLAMACPP_HOST"] = url
        self.assertEqual(M.llamacpp(mid).context, 4096)
        self.assertIn(q, calls)
        self.assertNotIn(f"/props?model={mid}", calls)   # never a request that would load it

    def test_llamacpp_router_unloaded_model_uses_the_routers_measured_window(self):
        mid = "org/m:Q4"
        url, _, stop = serve({
            "/v1/models": (200, {"data": []}),
            "/props": (400, {"error": "model name is missing from the request"}),
            "/models": (200, {"data": [{"id": mid, "status": {"value": "unloaded"},
                                        "memory": {"max": {"n_ctx": 131072}, "effective": None}}]})})
        self.addCleanup(stop)
        os.environ["LLAMACPP_HOST"] = url
        w = M.llamacpp(mid)
        self.assertEqual((w.context, w.maximum), (131072, 131072))
        self.assertIn("not loaded", w.source)


class RoutingRepoTests(LoomTestCase):
    """Profiles in a real repo: warp, thread, shuttle, Hosts, ACP, wait, bind."""

    def setUp(self):
        super().setUp()
        self.bin = bin_of(self.env)
        fake_bin(self.bin, "claude")
        fake_bin(self.bin, "codex")
        self.env["CLAUDECODE"] = "1"
        shutil.rmtree(self.repo / ".orchestrator")
        self.loom("warp")   # again, now that two Harnesses are installed

    def profiles(self, text: str):
        p = self.repo / ".orchestrator" / "config.toml"
        p.write_text(re.sub(r"(?ms)^# Agent profiles.*", "", p.read_text()) + "\n" + textwrap.dedent(text))

    def test_warp_writes_profiles_for_installed_harnesses(self):
        shutil.rmtree(self.repo / ".orchestrator")
        out = self.loom("warp")
        cfg = (self.repo / ".orchestrator" / "config.toml").read_text()
        self.assertIn("[harness.claude-code]", cfg)
        self.assertIn("[harness.codex]", cfg)
        self.assertIn("context = 272000  # loom: codex default", cfg)
        self.assertNotIn("[models.", cfg)
        self.assertIn("agent   claude-code (home)", out)

    def test_rethread_migrates_old_models_tables_once(self):
        p = self.repo / ".orchestrator" / "config.toml"
        text = re.sub(r"(?ms)^# Agent profiles.*", "", p.read_text())
        p.write_text(text + '\n[models.claude-code]\ndeep = "opus"\nstandard = "sonnet"\nfast = "haiku"\n')
        out = self.loom("rethread")
        new = p.read_text()
        self.assertIn("# [models.claude-code]", new)
        self.assertIn('models = { deep = "opus", standard = "sonnet", fast = "haiku" }', new)
        self.assertIn("agent profiles added for claude-code", out)
        self.assertNotIn("agent profiles added", self.loom("rethread"))

    def test_rethread_adds_a_profile_for_a_harness_installed_later(self):
        fake_bin(self.bin, "opencode")
        self.assertIn("opencode is installed but has no profile", self.loom("host"))
        out = self.loom("rethread")
        self.assertIn("agent profiles added for opencode", out)
        self.assertIn("[harness.opencode]", (self.repo / ".orchestrator" / "config.toml").read_text())
        self.assertNotIn("has no profile", self.loom("host"))
        self.assertNotIn("agent profiles added", self.loom("rethread"))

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
        c = self.state("auth/01")["claim"]   # v0.15: loom claims at dispatch and records Harness and model
        self.assertEqual((c["harness"], c["model"], c["route"]), ("claude-code", "sonnet", "native"))
        self.assertNotIn("WEAVE_HARNESS", out)
        self.assertNotIn("Paste into", out)

    def test_a_ticket_that_fits_no_harness_is_refused_at_planning(self):
        self.profiles('''
            [harness.claude-code]
            models = { fast = "haiku" }
            context = 30000
            ''')
        self.ticket("auth", 1, "Login form")
        out = self.loom("thread", "auth", ok=False)
        self.assertIn("fits no agent", out)
        self.assertIn("claude-code: no model for the standard tier", out)

    def open_in(self, **env):
        """The same repo, opened in another Harness."""
        for v in [x for k in H.KNOWN.values() for x in k["env"]] + ["PI_PROVIDER", "PI_MODEL"]:
            self.env.pop(v, None)
        self.env.update(env)

    def test_a_new_repo_follows_you_between_harnesses(self):
        self.ticket("auth", 1, "Login form")
        self.open_in(CLAUDECODE="1")
        self.assertIn("auth/01  claude-code · sonnet", self.loom("thread", "auth", "--approve"))
        for var, name in (("CURSOR_AGENT", "cursor"), ("GROK_SESSION_ID", "grok"), ("ANTIGRAVITY_CONVERSATION_ID", "antigravity"),
                          ("OPENCODE", "opencode"), ("HERMES_AGENT", "hermes")):
            self.open_in(**{var: "1"})
            self.assertIn(f"weave · {name} (native)", self.loom("pattern"))
            self.assertIn(f"auth/01  {name} · {H.CURRENT}", self.loom("thread", "auth"))
        self.open_in(PI_CODING_AGENT="true", PI_PROVIDER="ollama", PI_MODEL="qwen")
        self.set_config('prefer = []', 'prefer = ["pi"]')
        self.assertIn("auth/01  pi · ollama/qwen", self.loom("thread", "auth"))
        self.open_in(CURSOR_AGENT="1")
        out = self.loom("shuttle", "auth/01")   # started in Claude Code, worked in Cursor
        self.assertIn(f"- Harness: cursor · {H.CURRENT}", out)
        self.assertNotIn("Paste into", out)

    def test_a_harness_installed_later_is_offered_and_warp_adds_its_profile(self):
        cfg = self.repo / ".orchestrator/config.toml"
        self.loom("warp")
        self.assertNotIn("new agent installed", self.loom("pattern"))
        fake_bin(bin_of(self.env), "pi")
        self.assertIn("new agent installed: pi", self.loom("pattern"))
        self.assertIn("`weave settings project` adds a profile", self.loom("pattern"))
        self.assertNotIn("[harness.pi]", cfg.read_text())   # only offered: reading state changes nothing
        cfg.write_text(cfg.read_text() + "\n# my own line\n")
        self.assertIn("agent profiles added for pi", self.loom("warp"))
        self.assertIn("[harness.pi]", cfg.read_text())
        self.assertIn("# my own line", cfg.read_text())
        self.assertNotIn("profiles added", self.loom("warp"))

    def test_a_pinned_home_says_it_does_not_follow_you(self):
        self.open_in(CURSOR_AGENT="1")
        self.assertNotIn("pins the home agent", self.loom("pattern"))
        self.set_config('home = "auto"', 'home = "codex"')
        for cmd in ("pattern", "host"):
            self.assertIn("pins the home agent to codex, but this Session runs in cursor", self.loom(cmd))

    def test_a_new_folder_says_how_to_start(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("git init", self.loom("pattern", cwd=d, ok=False))
            sh("git init -q", Path(d))
            self.assertIn("--allow-empty", self.loom("warp", cwd=d, ok=False))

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
        self.assertIn("- Harness: claude-code · sonnet", rb)   # not the Implementer's Harness
        self.assertIn(".weave/review.md", rb)   # every route reports by note (v0.15)

    def test_a_pasted_reviewer_writes_a_note_and_rethread_settles(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.env.pop("CLAUDECODE")   # an Orchestrator with no native sub-agents: the Reviewer brief is pasted
        rb = self.loom("inspect", "auth/01", "--brief")
        self.assertIn("Paste into", rb)
        self.assertNotIn("WEAVE_ROLE", rb)
        (self.wt("auth/01") / ".weave/review.md").write_text("no findings\n\nVERDICT: pass\n")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")  # only loom records it
        self.assertIn("VERIFIED", self.loom("rethread"))
        self.assertEqual(self.state("auth/01")["state"], "VERIFIED")

    def test_a_reviewer_from_an_older_brief_still_records_its_own_verdict(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", role="reviewer", stdin="fine")
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")  # only the Orchestrator verifies
        self.assertIn("VERIFIED (its Reviewer recorded the verdict)", self.loom("rethread"))
        self.loom("inspect", "auth/01", "--human", "pass", role="reviewer", ok=False)

    def test_t3_host_gets_the_worktree_and_brief_and_bind_cleans_up(self):
        calls = self.base / "t3-calls"
        fake_bin(self.bin, "t3", f'printf "%s\\n" "$*" >> "{calls}"; [ "$2" = start ] && cat > "{calls}.stdin"; exit 0')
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
        self.assertIn(f"thread start --provider codex --model sol --title proj — auth/01 — Implementer --json {wt} -", log)
        self.assertIn(".weave/handover.md", Path(f"{calls}.stdin").read_text())
        self.assertNotIn("WEAVE_", Path(f"{calls}.stdin").read_text())
        self.assertEqual(self.state("auth/01")["claim"]["harness"], "codex")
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
        self.assertEqual(subprocess.run(probe, env=env, capture_output=True, encoding="utf-8").stdout.strip(), "True")
        fake_bin(self.bin, "t3", "echo 'No running T3 Code server uses /x. Start T3 Code, then retry.' >&2; exit 1")
        self.assertEqual(subprocess.run(probe, env=env, capture_output=True, encoding="utf-8").stdout.strip(), "False")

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
        fake_bin(self.bin, "orca", f'printf "%s\\n" "$*" >> "{calls}"; exit 0')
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

    def test_acp_session_is_started_detached_and_wait_collects_its_note(self):
        agent = self.base / "agent.py"
        agent.write_text(FAKE_ACP)
        self.profiles(f'''
            [harness.claude-code]
            models = {{ standard = "sonnet" }}
            context = 1000000
            dispatch = "acp"
            acp = {json.dumps(system.join([sys.executable, agent]))}
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.env.pop("CLAUDECODE")
        self.env["WEAVE_HARNESS"] = "claude-code"
        self.set_config('tier = "auto"', 'tier = "manual"')
        self.env["PYTHONIOENCODING"] = "cp1252"         # as Windows has it for what goes to a file, up to Python 3.14
        out = self.loom("shuttle", "auth/01")
        self.assertIn("in ACP · claude-code · sonnet", out)
        wt = self.wt("auth/01")
        self.assertTrue(wait_for(lambda: (wt / "brief.txt").exists()), out)
        logf = next((self.repo / ".orchestrator/features/auth/sessions").glob("*.log"))
        self.assertTrue(wait_for(lambda: "stopped: end_turn" in logf.read_text()), logf.read_text())
        self.assertIn("approved: edit a file", logf.read_text())
        # what the agent left: a commit and its note (v0.15); loom wait collects it
        (wt / "src").mkdir()
        (wt / "src/login_form.py").write_text("x = 1\n")
        sh("git add src && git commit -qm work", wt)
        (wt / ".weave/handover.md").write_text("DONE\n\n## Summary\nbuilt")
        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", WEAVE_WAIT_POLL="0.2")
        env.pop("WEAVE_HARNESS")
        w = subprocess.run([sys.executable, str(LOOM), "wait", "auth/01", "--timeout", "30"], cwd=self.repo, env=env,
                           capture_output=True, encoding="utf-8")
        self.assertIn("auth/01 is done", w.stdout)
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")

    def test_herdr_starts_the_agent_in_the_worktree_waits_then_sends_the_brief(self):
        calls = self.base / "hc-calls"
        fake_bin(self.bin, "hc", f'''printf "%s\\n" "$*" >> '{calls}'
case "$1" in
  run) echo '{{"address":"t4","name":"x","state":"live"}}' ;;
  wait) echo '{{"ended":true,"exit_code":null,"reason":"status","status":"idle","terminal":"t4"}}' ;;
  send) echo '{{"started":true}}' ;;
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
        self.assertTrue(wait_for(lambda: calls.exists() and "send proj-auth-01-imp" in calls.read_text()))
        log = calls.read_text()
        wt = os.path.realpath(self.wt("auth/01"))
        self.assertIn(f"run --bg --json --name proj-auth-01-imp --cwd {wt} --outlive-parent codex -m sol", log)
        self.assertEqual(log.count("\nwait "), 1)   # ready at the first wait: no more waiting
        self.assertLess(log.index("wait proj-auth-01-imp"), log.index("send proj-auth-01-imp"))

    def test_vscode_opens_the_worktree_and_hands_the_brief_to_chat(self):
        calls = self.base / "code-calls"
        fake_bin(self.bin, "code", f'printf "%s\\n" "$*" >> "{calls}"; [ "$1" = chat ] && cat > "{calls}.stdin"; exit 0')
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
            acp = {json.dumps(system.join([sys.executable]) + " -c 'import sys; sys.exit(0)'")}
            ''')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.env.pop("CLAUDECODE")
        self.env["WEAVE_HARNESS"] = "claude-code"
        self.set_config('tier = "auto"', 'tier = "manual"')
        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", WEAVE_WAIT_POLL="0.2")
        env.pop("WEAVE_HARNESS")
        w = subprocess.Popen([sys.executable, str(LOOM), "wait", "auth/01", "--timeout", "30"], cwd=self.repo, env=env,
                             stdout=subprocess.PIPE, encoding="utf-8")
        time.sleep(0.5)
        self.loom("shuttle", "auth/01")   # the "agent" exits at once: initialize gets no answer
        out = w.communicate(timeout=40)[0]
        self.assertIn("a Session ended without reporting (exit 4)", out)

    def test_wait_gives_an_agent_that_orca_calls_done_a_moment_to_go_on(self):
        for done_for, says in ((3, "no report after"), (99, "stopped (its terminal in Orca is done)")):
            looks = iter([("stopped", "its terminal in Orca is done")] * done_for + [("working", "working")] * 999)
            self.ticket("auth", 1, "Login form")
            loom = L.Loom(self.repo)
            with self.subTest(done_for), mock.patch.object(L, "live_session", lambda *_: ("reviewer", *next(looks))), \
                    mock.patch.dict(os.environ, {"WEAVE_WAIT_POLL": "0.01", "WEAVE_ROLE": "orchestrator"}), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.suppress(SystemExit):
                L.cmd_wait(loom, mock.Mock(ids=["auth/01"], timeout=1))
            self.assertIn(says, out.getvalue())

    def test_wait_times_out_with_exit_code_3(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_WAIT_POLL="0.1")
        r = subprocess.run([sys.executable, str(LOOM), "wait", "auth/01", "--timeout", "0.3"], cwd=self.repo, env=env,
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 3)
        self.assertIn("no report after", r.stdout)


class OldHarnessLineTests(LoomTestCase):
    """A config.toml from before v0.13, whose top-level `harness` is one name and not a table of profiles."""

    OLD = textwrap.dedent("""\
        # settings of ours
        autonomy = "supervised"
        harness = "auto"          # auto | claude-code | codex | manual

        [run]
        concurrency = 2  # two at once

        # models, by Harness
        [models.claude-code]
        deep = "opus"
        standard = "sonnet"
        fast = "haiku"

        [models.codex]
        standard = "sol"

        # how we check
        [verify]
        suite = ["true"]
        """)

    def setUp(self):
        super().setUp()
        self.bin = bin_of(self.env)
        fake_bin(self.bin, "claude")
        fake_bin(self.bin, "codex")
        self.env["CLAUDECODE"] = "1"
        self.path = self.repo / ".orchestrator" / "config.toml"
        self.path.write_text(self.OLD)

    def cfg(self) -> dict:
        return tomllib.loads(self.path.read_text())

    def pattern(self) -> str:
        self.ticket("auth", 1, "Login form")
        return self.loom("pattern")

    def test_pattern_and_warp_read_the_old_line(self):
        self.ticket("auth", 1, "Login form")
        for name in ("auto", "claude-code", "codex", "manual"):
            with self.subTest(name):
                self.path.write_text(self.OLD.replace('harness = "auto"', f'harness = "{name}"'))
                home = "claude-code" if name == "auto" else name
                self.assertIn(f"weave · {home} (", self.loom("pattern"))
                self.assertNotIn("Traceback", self.loom("warp"))
        self.assertIn('harness = "manual"', self.path.read_text())   # neither command rewrites it

    def test_status_is_rebuilt_without_a_warning(self):
        self.ticket("auth", 1, "Login form")
        status = self.repo / ".orchestrator" / "STATUS.md"
        status.unlink(missing_ok=True)
        self.assertNotIn("not rebuilt", self.loom("warp"))
        self.assertIn("`weave recover` adds a profile", self.loom("pattern"))
        self.assertTrue(status.exists())

    def test_rethread_moves_the_old_line_to_run_home_once(self):
        for name in ("auto", "codex"):
            with self.subTest(name):
                self.path.write_text(self.OLD.replace('harness = "auto"', f'harness = "{name}"'))
                out = self.loom("rethread")
                cfg, text = self.cfg(), self.path.read_text()
                self.assertEqual(cfg["run"], {"home": name, "concurrency": 2})
                self.assertEqual(cfg["verify"], {"suite": ["true"]})
                self.assertEqual(cfg["harness"]["claude-code"]["models"]["deep"], "opus")
                self.assertEqual(cfg["harness"]["codex"]["models"], {"standard": "sol"})
                self.assertIn("[run] home", out)
                self.assertIn(f'# harness = "{name}"', text)
                self.assertNotIn("# #", text)
                for line in ("# settings of ours", "concurrency = 2  # two at once", "# models, by Harness"):
                    self.assertIn(f"{line}\n", text)
                self.assertIn("# how we check\n[verify]\n", text)
                self.loom("rethread")
                self.assertEqual(self.path.read_text(), text)
                self.assertIn(f"weave · {'claude-code' if name == 'auto' else name} (", self.pattern())

    def test_rethread_keeps_a_home_already_set(self):
        self.path.write_text(self.OLD.replace("[run]\n", '[run]\nhome = "claude-code"  # mine\n')
                             .replace('harness = "auto"', 'harness = "codex"'))
        self.loom("rethread")
        self.assertEqual(self.cfg()["run"]["home"], "claude-code")
        self.assertIn('home = "claude-code"  # mine\n', self.path.read_text())

    def test_rethread_adds_a_missing_run_table(self):
        self.path.write_text(self.OLD.replace("[run]\nconcurrency = 2  # two at once\n", "")
                             .replace('harness = "auto"', 'harness = "codex"'))
        self.loom("rethread")
        self.assertEqual(self.cfg()["run"], {"home": "codex"})
        self.path.write_text(self.OLD.replace("[run]\nconcurrency = 2  # two at once\n", "[run.room]\nXS = 9000\n")
                             .replace('harness = "auto"', 'harness = "codex"'))
        self.loom("rethread")
        self.assertEqual(self.cfg()["run"], {"home": "codex", "room": {"XS": 9000}})

    def test_rethread_leaves_a_config_it_cannot_rewrite(self):
        old = self.OLD.replace("[run]\nconcurrency = 2  # two at once\n", "") \
            .replace('harness = "auto"', 'run = { concurrency = 2 }\nharness = "auto"')   # no [run] table can be added to this
        old = 'token_mode = "low"\n' + old
        self.path.write_text(old)
        self.assertIn("left as it was", self.loom("rethread"))
        self.assertEqual(self.path.read_text(), old)
        self.assertNotIn("Traceback", self.loom("host"))

    def test_profiles_with_no_run_home_follow_the_session(self):
        self.path.write_text('autonomy = "supervised"\n\n[run]\nconcurrency = 2\n\n'
                             '[harness.claude-code]\nmodels = { standard = "sonnet" }\n')
        self.assertIn("weave · claude-code (", self.pattern())
        self.assertEqual(H.detect_home(self.cfg(), {}), "manual")


class EquivalenceTests(LoomTestCase):
    """A single-Harness repo gets the v0.10 brief, less the loom prefix (v0.15: workers run no loom), plus the
    Harness line (v0.13) and the Skill, Report and Begin lines (v0.15, ADR-0019)."""

    OLD = "360c816"

    @unittest.skipIf(system.WINDOWS, "v0.10 doesn't start on Windows")
    def test_brief_matches_v010_apart_from_the_harness_and_note_lines(self):
        root = LOOM.parent.parent.parent.parent
        if subprocess.run(["git", "cat-file", "-e", f"{self.OLD}^{{commit}}"], cwd=root, capture_output=True).returncode:
            self.skipTest("v0.10 commit not in this checkout (shallow clone)")
        old = self.base / "old"
        old.mkdir()
        sh(f"git -C '{root}' archive {self.OLD} skills/weave | tar -x -C '{old}'", self.base)
        old_loom = old / "skills/weave/scripts/loom.py"
        twin = self.base / "twin" / "proj"
        twin.parent.mkdir()
        sh(f"git init -q -b main && git config user.email t@t && git config user.name t && echo hi > README.md "
           f"&& git add . && git commit -qm init", twin.parent.joinpath("proj").mkdir() or twin)

        def run(loom_py, repo, *args):
            env = dict(self.env, WEAVE_ROLE="orchestrator", WEAVE_AGENT="orchestrator", CLAUDECODE="1")
            return subprocess.run([sys.executable, str(loom_py), *args], cwd=repo, env=env, capture_output=True,
                                  encoding="utf-8", check=True).stdout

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
            outs.append(out.replace("'", "").splitlines())      # a folder with a space in its name is quoted
        old_lines, new_lines = outs
        gone = [l for l in old_lines if l not in new_lines]
        self.assertEqual(len(gone), 3, gone)   # the prefix heading, the prefix, `Begin: … pick`
        self.assertEqual(gone[0], "Run every loom command with exactly this prefix:")
        self.assertTrue(gone[1].strip().startswith("WEAVE_ROLE=implementer"), gone)
        self.assertTrue(gone[2].startswith("Begin: cd ") and gone[2].endswith("pick auth/01"), gone)
        extra = [l for l in new_lines if l not in old_lines]
        kinds = ["- Harness: claude-code · sonnet", "- Follow skill `tdd` inline: ", "    - where it names `",
                 "- Report: write BASE/proj.weave/auth-01/.weave/handover.md ", "Begin: cd BASE/proj.weave/auth-01",
                 "Then read your Instructions."]
        for line in extra:
            self.assertTrue(any(line.startswith(k) for k in kinds), line)
        for k in kinds[:2] + kinds[3:]:
            self.assertTrue(any(l.startswith(k) for l in extra), k)


if __name__ == "__main__":
    unittest.main()
