"""Token modes (ADR-0021) and the pre-written welcome (ADR-0022). Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import os
import re
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from quick import home
from test_loom import LOOM, L, LoomTestCase, sh
from test_workspace import WorkspaceCase

import names  # noqa: E402  (test_loom put the scripts folder on sys.path)
import welcome as W  # noqa: E402

WELCOME = LOOM.parent.parent / "reference" / "welcome"
SKILLS = LOOM.parent.parent.parent


class ModeCase(LoomTestCase):
    def cfg_path(self) -> Path:
        return self.repo / ".orchestrator" / "config.toml"

    def mode(self, m: str) -> None:
        self.loom("warp", "--token-mode", m)

    def lm(self) -> L.Loom:
        with mock.patch.dict(os.environ, {"WEAVE_ROLE": "orchestrator"}):
            return L.Loom(self.repo)

    def append(self, section: str, line: str) -> None:
        p = self.cfg_path()
        p.write_text(L.toml_set(p.read_text(), section, line.split("=")[0].strip(), line))


class ModeDefaultTests(ModeCase):
    def test_each_key_follows_the_mode(self):
        for mode, col in (("low", 0), ("high", 1)):
            self.mode(mode)
            lm = self.lm()
            self.assertEqual(lm.token_mode, mode)
            for (sec, key), vals in L.MODE_DEFAULTS.items():
                self.assertEqual(lm.effective(sec, key), vals[col], f"{mode}: {sec}.{key}")
        self.assertEqual(self.lm().effective("unravel", "confirm_above"), 5 * 150000)

    def test_a_key_the_user_sets_wins_both_ways(self):
        self.mode("high")
        self.append("unravel", 'default_level = "glance"')
        self.append("lenses", 'cited_links_pass = "offer"')
        self.set_config("confirm_above = 150000", "confirm_above = 1000")
        lm = self.lm()
        self.assertEqual(lm.effective("unravel", "default_level"), "glance")
        self.assertEqual(lm.effective("lenses", "cited_links_pass"), "offer")
        self.assertEqual(lm.effective("lenses", "nodes_pass"), "run")
        self.assertEqual(lm.effective("unravel", "confirm_above"), 5000)
        self.mode("low")
        self.append("proof", 'propose = "size-m"')
        self.assertEqual(self.lm().effective("proof", "propose"), "size-m")
        self.assertEqual(self.lm().effective("unravel", "confirm_above"), 1000)

    def test_existing_switches_win_in_high_mode(self):
        self.mode("high")
        self.append("lenses", 'cited_links = "off"')
        self.append("lenses", 'deployment = "off"')
        self.set_config("enabled = true", "enabled = false")
        lm = self.lm()
        for sec, key in (("lenses", "cited_links_pass"), ("lenses", "nodes_pass"), ("proof", "propose")):
            self.assertEqual(lm.effective(sec, key), "off", key)
        self.assertEqual(lm.pass_how("cited_links_pass", 10), "ask first")

    def test_high_mode_runs_a_pass_only_under_the_raised_limit(self):
        self.mode("high")
        lm = self.lm()
        self.assertIn("print this estimate", lm.pass_how("cited_links_pass", 700_000))
        self.assertEqual(lm.pass_how("cited_links_pass", 800_000), "ask first")
        self.mode("low")
        self.assertEqual(self.lm().pass_how("cited_links_pass", 10), "ask first")

    def test_a_bad_mode_is_refused(self):
        self.mode("low")
        self.set_config('token_mode = "low"', 'token_mode = "medium"')
        self.assertIn('token_mode must be "low" or "high"', self.loom("pattern", ok=False))
        self.loom("warp", "--token-mode", "middle", ok=False)

    def test_mode_shows_in_pattern_and_the_dashboard(self):
        self.assertIn("Token mode: low", self.loom("pattern"))
        self.mode("high")
        out = self.loom("pattern")
        self.assertIn("Token mode: high (more detail) · /unravel with no level: guide", out)
        self.assertIn("asks above 750,000 tokens", out)
        import json
        s = json.loads((self.repo / ".orchestrator" / "STATE.json").read_text())
        self.assertEqual(s["token_mode"], "high")
        self.assertIn("Token mode: ${S.token_mode", (self.repo / ".orchestrator" / "dashboard.html").read_text())

    def test_high_mode_proposes_proofs_on_size_m_tickets(self):
        self.ticket("pay", 1, "Charge card", size="M")
        self.ticket("pay", 2, "Receipt text", size="S")
        self.assertNotIn("proposed", self.loom("thread", "pay", "--proofs"))
        self.mode("high")
        out = self.loom("thread", "pay", "--proofs")
        self.assertIn("Token mode high: propose a Proof on every Size M Ticket", out)
        line = {l.split()[0]: l for l in out.splitlines() if l.strip().startswith("pay/")}
        self.assertIn("proposed", line["pay/01"])
        self.assertNotIn("proposed", line["pay/02"])

    def test_high_mode_draws_the_map_at_full_detail(self):
        self.mode("low")
        self.assertEqual(self.lm().detail(None, None), "standard")
        self.assertEqual(self.lm().detail(None, "full"), "full")  # low: the map keeps the detail it was drawn at
        self.mode("high")
        self.assertEqual(self.lm().detail(None, "standard"), "full")
        self.assertIn("map detail: full", self.loom("pattern"))
        self.assertIn("detail full", self.loom("draft", "--outline"))
        self.append("map", 'detail = "standard"')  # yours wins
        self.assertEqual(self.lm().detail(None, None), "standard")

    def test_the_map_detail_line_warp_wrote_before_v019_is_freed(self):
        p = self.cfg_path()
        text = re.sub(r"^token_mode = .*\n", "", p.read_text(), flags=re.M)
        p.write_text(text.replace("# " + L.OLD_MAP_DETAIL + " (high mode)", L.OLD_MAP_DETAIL))
        self.assertIn("\n" + L.OLD_MAP_DETAIL, p.read_text())
        self.loom("warp")
        self.assertNotIn("\n" + L.OLD_MAP_DETAIL, p.read_text())
        self.mode("high")
        self.assertEqual(self.lm().detail(None, "standard"), "full")


class GateTests(ModeCase):
    def test_high_mode_has_the_same_gates(self):
        self.mode("low")
        low = self.lm()
        self.mode("high")
        high = self.lm()
        for g in ("plan_approval", "scope_change", "human_review_high_risk"):
            self.assertEqual(low.gate(g), high.gate(g), g)
        for sec, key in (("gates", "max_rework"), ("verify", "can_fail"), ("verify", "by_type"), ("proof", "formal"),
                         ("run", "stale_minutes")):
            self.assertEqual(low.c(sec, key, None), high.c(sec, key, None), f"{sec}.{key}")

    def test_plan_approval_still_waits_in_high_mode(self):
        self.mode("high")
        self.ticket("auth", 1, "Login form", risk="high")
        self.assertIn("human: approve plan for 'auth'", self.loom("pattern"))
        self.assertIn("NOT APPROVED", self.loom("pattern"))


class ExistingRepoTests(ModeCase):
    def drop_mode(self):
        p = self.cfg_path()
        p.write_text(re.sub(r"^token_mode = .*\n", "", p.read_text(), flags=re.M))
        self.assertNotIn("\ntoken_mode =", p.read_text())

    def test_warp_adds_low_without_asking(self):
        self.drop_mode()
        self.assertIn("Token mode: low (not set yet)", self.loom("pattern"))
        out = self.loom("warp")
        self.assertIn(L.MODE_NOTE, out)
        self.assertNotIn("Token mode for this repo", out)
        self.assertRegex(self.cfg_path().read_text(), r'autonomy = .*\ntoken_mode = "low"')
        self.assertNotIn(L.MODE_NOTE, self.loom("warp"))  # once

    def test_rethread_adds_low_too(self):
        self.drop_mode()
        self.assertIn(L.MODE_NOTE, self.loom("rethread"))
        self.assertEqual(self.lm().token_mode, "low")

    def test_first_run_asks_and_detail_skips_the_question(self):
        for flag, asked in (([], True), (["--token-mode", "high"], False)):
            with tempfile.TemporaryDirectory() as d:
                sh("git init -q -b main && git -c user.email=t@t -c user.name=t commit -q --allow-empty -m init", Path(d))
                out = self.loom("warp", *flag, cwd=d)
                self.assertEqual("Token mode for this repo: low (default), or high to spend more tokens for more detail?" in out, asked)
                text = (Path(d) / ".orchestrator" / "config.toml").read_text()
                self.assertIn(f'\ntoken_mode = "{"high" if flag else "low"}"', text)
                self.assertEqual(L.tomllib.loads(text)["token_mode"], "high" if flag else "low")


class HubModeTests(WorkspaceCase):
    def test_the_hubs_mode_covers_child_repos(self):
        self.loom("warp", "--token-mode", "high")
        self.assertIn("Token mode: high", self.loom("pattern", cwd=self.infra))
        self.assertFalse((self.infra / ".orchestrator").exists())


class WelcomeTextTests(unittest.TestCase):
    """Every command, flag and config key the welcome names exists; the page fills every placeholder."""

    def texts(self) -> dict[str, str]:
        return {p.name: p.read_text() for p in sorted(WELCOME.glob("*.md"))}

    def test_files_exist_for_every_harness(self):
        self.assertEqual(set(self.texts()), {"guide.md", "weave.md", *(f"{h}.md" for h in W.HARNESSES)})

    def test_commands_flags_and_keys_are_real(self):
        verbs = set(re.findall(r"^  ([a-z]+)\b", L.HELP, re.M)) | {"help"}
        cfg = L.DEFAULT_CONFIG
        checked = 0
        for name, text in self.texts().items():
            for words in re.findall(r"`weave ([^`]+)`", text):
                checked += 1
                call = names.read(shlex.split(words))
                self.assertEqual(call.code, 0, f"{name}: `weave {words}`: {call.say}")
                if call.argv:       # loom's own parser knows the command and each flag
                    try:
                        L.build_parser().parse_args(call.argv)
                    except SystemExit:
                        self.fail(f"{name}: `weave {words}` does not parse as `loom {' '.join(call.argv)}`")
            for span in re.findall(r"`([^`]+)`", text):
                if (m := re.match(r"loom ([a-z]+)(.*)", span)):
                    self.assertIn(m[1], verbs, f"{name}: `{span}` is not in `loom help`")
                    for flag in re.findall(r"--[a-z-]+", m[2]):
                        self.assertRegex(L.HELP, rf"{m[1]}\b[^\n]*{flag}", f"{name}: `{span}`'s {flag}")
            for sec, key in re.findall(r"`\[([a-z.]+)\] ([a-z_]+)`", text):
                block = re.search(rf"^(?:# )?\[{re.escape(sec)}\][^\n]*\n(.*?)(?=^(?:# )?\[|\Z)", cfg, re.M | re.S)
                self.assertTrue(block, f"{name}: no [{sec}] in DEFAULT_CONFIG")
                self.assertRegex(block[1], rf"(?m)^#?\s*{key}\s*=", f"{name}: [{sec}] {key}")
            for skill in re.findall(r"\{\{(weave|weave_run|unravel|weave_help|weave_pause|weave_move)\}\}", text):
                self.assertTrue((SKILLS / skill.replace("_", "-") / "SKILL.md").exists(), skill)
        self.assertTrue(checked, "no `weave …` command was found to check")

    def facts(self, home="codex"):
        return W.facts(home, ["claude-code", "codex", "goose"], [("herdr", "running")], "high", "file:///README.md", [])

    def test_page_fills_every_placeholder_and_has_one_anchor_per_harness(self):
        for home in (*W.HARNESSES, "manual"):
            page = W.sections(home, self.facts(home))
            self.assertNotIn("{{", page, home)
            self.assertNotIn("<!-- harness", page, home)
            for h in W.HARNESSES:
                self.assertEqual(page.count(f'id="harness-{h}"'), 1, f"{home}: {h}")
                self.assertIn(f'href="#start:harness-{h}"', page)
            for topic in (None, *W.HARNESSES, "modes", "machines", "rules", "loop", "pause", "move", "status", "docker", "repos"):
                self.assertIn(f'id="{W.anchor(topic, home)}"', page, f"{home}: {topic}")
        page = W.sections("codex", self.facts())
        self.assertLess(page.index('id="harness-codex"'), page.index('id="harness-claude-code"'))  # yours first
        self.assertIn("<code>$weave &lt;objective&gt;</code>", page)
        self.assertIn("Token mode", page)
        self.assertIn("<b>high</b>", page)
        with self.assertRaises(ValueError):
            W.anchor("nonsense", "codex")


class WelcomeCommandTests(ModeCase):
    def setUp(self):
        super().setUp()
        self.env.update(**home(self.base / "home"), WEAVE_NO_BROWSER="1")

    def test_first_use_shows_once_per_computer(self):
        out = self.loom("welcome", "--first")
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("/weave <objective> plans", lines[1])
        self.assertIn("dashboard.html#start:", lines[2])
        self.assertTrue((self.base / "home" / ".weave" / "welcomed").exists())
        self.assertEqual(self.loom("welcome", "--first"), "")
        self.assertIn("#start:harness-codex", self.loom("welcome", "codex"))
        self.assertIn("#start:modes", self.loom("welcome", "modes"))
        self.assertIn('class="card welcome"', (self.repo / ".orchestrator" / "dashboard.html").read_text())
        self.assertIn("harness-hermes", (self.repo / ".orchestrator" / "state.js").read_text())
        self.loom("welcome", "nonsense", ok=False)

    def test_open_false_prints_the_path(self):
        self.set_config("open = true", "open = false")
        out = self.loom("welcome")
        self.assertIn(str(self.repo.resolve() / ".orchestrator" / "dashboard.html"), out)
        self.assertIn("dashboard.open is off", out)

    def test_outside_a_weave_repo_the_page_stands_alone(self):
        with tempfile.TemporaryDirectory() as d:
            out = self.loom("welcome", "--first", cwd=d)
            page = self.base / "home" / ".weave" / "welcome.html"
            self.assertIn(page.as_uri(), out)
            self.assertNotIn("{{", page.read_text())

    def test_no_topic_opens_the_current_harness(self):
        self.env["CODEX_THREAD_ID"] = "x"
        out = self.loom("welcome")
        self.assertIn("#start:harness-codex", out)


class WeaveHelpSkillTests(unittest.TestCase):
    def test_skill_is_user_typed_only_and_installed(self):
        sk = SKILLS / "weave-help"
        text = (sk / "SKILL.md").read_text()
        self.assertIn("disable-model-invocation: true", text)
        self.assertIn('loom.py" welcome', text)
        self.assertIn("allow_implicit_invocation: false", (sk / "agents" / "openai.yaml").read_text())
        self.assertIn("weave-help", (SKILLS / "weave/scripts/install.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
