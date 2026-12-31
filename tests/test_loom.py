"""Tests for loom. Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import argparse
import ast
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
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import quick  # first: it decides where compiled files go
from quick import RUN_LOOM, SYSTEM_DIRS, home, isolated_path, sh  # noqa: F401  (other tests take them from here)

LOOM = Path(__file__).resolve().parent.parent / "skills" / "weave" / "scripts" / "loom.py"
sys.path.insert(0, str(LOOM.parent))
import loom as L  # noqa: E402


TICKET = """\
# {num}: {title}

**What to build:** {title}.

**Blocked by:** {blocked}

**Status:** ready-for-agent

**Type:** code

**Owns:** {owns}

**Size:** {size}

**Risk:** {risk}

**Tier:** standard

**Verify:**
- `{verify}`

- [ ] {title} works

## Test contract

- `test_{slug}`: asserts {title} works.
"""


class LoomTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.repo = self.base / "proj"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("WEAVE_", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_", "CURSOR_", "GROK_", "ANTIGRAVITY_", "PI_"))}
        self.env["XDG_CACHE_HOME"] = str(self.base / "cache")
        # Deterministic Harnesses and Hosts: only git and python on PATH, no Hosts probed, no catalogue fetched
        self.env.update(isolated_path(self.base), WEAVE_HOSTS="", WEAVE_MODELS_OFFLINE="1", WEAVE_FIBRE_OFFLINE="1", CODEX_HOME=str(Path(self.base) / "codex-home"))
        self.env.update(quick.home(self.base / "a home"))       # never the one of whoever runs the tests
        quick.roomy(self.base / "a home")
        quick.copy_of(self.repo, self.first_repo)

    def first_repo(self, repo: Path) -> None:
        """One commit, then a real `loom warp`; it writes no absolute path, so a copy is the same repo."""
        sh("git init -q -b main && git config user.email t@t && git config user.name t "
           "&& echo hi > README.md && git add . && git commit -qm init", repo)
        self.loom("warp", cwd=repo)

    def tearDown(self):
        for left in range(50, -1, -1):
            try:
                return self.tmp.cleanup()
            except OSError:             # a Session's helper that writes its last line
                if not left:
                    raise
                time.sleep(0.1)

    def loom(self, *args, role="orchestrator", agent=None, cwd=None, ok=True, stdin=None):
        env = dict(self.env, WEAVE_ROLE=role, WEAVE_AGENT=agent or role)
        r = subprocess.run([sys.executable, str(RUN_LOOM), *args], cwd=cwd or self.repo, env=env,
                           capture_output=True, encoding="utf-8", input=stdin)
        if ok and r.returncode != 0:
            self.fail(f"loom {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
        if not ok and r.returncode == 0:
            self.fail(f"loom {' '.join(args)} unexpectedly succeeded:\n{r.stdout}")
        return r.stdout + r.stderr

    def ticket(self, feature, num, title, blocked="None (can start immediately)", owns=None,
               size="S", risk="low", verify=None):
        slug = title.lower().replace(" ", "_")
        d = self.repo / ".orchestrator" / "features" / feature / "issues"
        d.mkdir(parents=True, exist_ok=True)
        owns = owns or f"src/{slug}.py, tests/test_{slug}.py"
        verify = verify or f"test -f src/{slug}.py"
        (d / f"{num:02d}-{slug}.md").write_text(TICKET.format(
            num=f"{num:02d}", title=title, blocked=blocked, owns=owns, size=size, risk=risk,
            verify=verify, slug=slug))

    def state(self, tid):
        s = json.loads((self.repo / ".orchestrator" / "STATE.json").read_text())
        return s["tickets"][tid]

    def set_config(self, old, new):
        p = self.repo / ".orchestrator" / "config.toml"
        p.write_text(p.read_text().replace(old, new))

    def wt(self, tid):
        f, n = tid.split("/")
        return self.base / "proj.weave" / f"{f}-{n}"

    def implement(self, tid, files: dict[str, str], role="implementer"):
        """Act as an Implementer: pick, write files, commit, hand over done."""
        agent = f"{role}-{tid}"
        self.loom("pick", tid, role=role, agent=agent)
        wt = self.wt(tid)
        for rel, content in files.items():
            p = wt / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        sh("git add -A && git commit -qm work", wt)
        self.loom("splice", tid, "--note", "-", "--done", role=role, agent=agent, stdin="All done.")

    def plan_two(self):
        self.ticket("auth", 1, "Login form")
        self.ticket("auth", 2, "Session cookie", blocked="01")
        self.loom("thread", "auth", "--approve")


class WarpTests(LoomTestCase):
    def test_warp_creates_layout_and_agent_files(self):
        o = self.repo / ".orchestrator"
        for d in ("features", "config.toml", "events.jsonl"):
            self.assertTrue((o / d).exists(), d)
        self.assertIn("STATE.json", (o / ".gitignore").read_text())
        self.assertIn("<!-- weave:start -->", (self.repo / "AGENTS.md").read_text())
        self.assertIn("## Agent skills", (self.repo / "AGENTS.md").read_text())
        self.assertEqual((self.repo / "CLAUDE.md").read_text().strip(), "@AGENTS.md")
        self.assertIn(".orchestrator/features", (self.repo / "docs/agents/issue-tracker.md").read_text())

    def test_warp_is_idempotent(self):
        self.loom("warp")
        self.assertEqual((self.repo / "AGENTS.md").read_text().count("weave:start"), 1)
        self.assertEqual((self.repo / "AGENTS.md").read_text().count("## Agent skills"), 1)

    def test_warp_edits_existing_claude_md_only(self):
        repo2 = self.base / "p2"
        repo2.mkdir()
        sh("git init -q -b main && git config user.email t@t && git config user.name t && "
           "echo '# Mine' > CLAUDE.md && git add . && git commit -qm i", repo2)
        self.loom("warp", cwd=repo2)
        self.assertFalse((repo2 / "AGENTS.md").exists())
        self.assertIn("weave:start", (repo2 / "CLAUDE.md").read_text())
        self.assertIn("# Mine", (repo2 / "CLAUDE.md").read_text())


class ThreadTests(LoomTestCase):
    def test_validation_rejects_bad_tickets(self):
        self.ticket("auth", 1, "Big thing", size="L")
        self.ticket("auth", 2, "No owner", owns=" ")
        self.ticket("auth", 3, "Ghost dep", blocked="09")
        out = self.loom("thread", "auth", ok=False)
        self.assertIn("Size L must be split", out)
        self.assertIn("Owns is empty", out)
        self.assertIn("auth/09, which does not exist", out)

    def test_cycle_detected(self):
        self.ticket("auth", 1, "A", blocked="02")
        self.ticket("auth", 2, "B", blocked="01")
        self.assertIn("cycle", self.loom("thread", "auth", ok=False))

    def test_approve_promotes_only_unblocked(self):
        self.plan_two()
        self.assertEqual(self.state("auth/01")["state"], "READY")
        self.assertEqual(self.state("auth/02")["state"], "PLANNED")

    def test_unapproved_feature_is_not_dispatchable(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth")
        self.assertEqual(self.state("auth/01")["state"], "PLANNED")
        self.assertIn("approve plan", self.loom("pattern"))

    def test_autonomous_skips_plan_gate(self):
        self.set_config('autonomy = "supervised"', 'autonomy = "autonomous"')
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth")
        self.assertEqual(self.state("auth/01")["state"], "READY")


class TicketParsingTests(unittest.TestCase):
    def test_fields_verify_criteria_and_set_field(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "03-x.md"
            p.write_text(textwrap.dedent("""\
                # 03: Thing

                **Blocked by:** 01, other/2

                **Status:** ready-for-agent

                **Owns:** `src/a/**`, tests/a.py

                **Verify:**
                - `npm test -- a`
                - `npm run lint`

                - [x] one
                - [ ] two

                ## Test contract

                - t
                """))
            t = L.Ticket(p, "feat")
            self.assertEqual(t.id, "feat/03")
            self.assertEqual(t.deps, ["feat/01", "other/02"])
            self.assertEqual(t.owns, ["src/a/**", "tests/a.py"])
            self.assertEqual(t.verify, ["npm test -- a", "npm run lint"])
            self.assertEqual([c["done"] for c in t.criteria], [True, False])
            self.assertTrue(t.has_test_contract)
            t.set_field("State", "READY")
            t.set_field("State", "IN_PROGRESS")
            self.assertEqual(t.state, "IN_PROGRESS")
            self.assertEqual(p.read_text().count("**State:**"), 1)
            self.assertIn("- [x] one", p.read_text())
            t.set_field("State", None)
            self.assertNotIn("**State:**", p.read_text())

    def test_glob_overlap(self):
        self.assertTrue(L.owns_overlap(["src/**"], ["src/a.py"]))
        self.assertTrue(L.owns_overlap(["src/auth/*"], ["src/auth/login.py"]))
        self.assertFalse(L.owns_overlap(["src/auth/**"], ["src/billing/**"]))
        self.assertFalse(L.owns_overlap(["a.py"], ["ab.py"]))
        self.assertTrue(L.owns_overlap(["a.py"], ["a.py"]))

    def test_leading_dots_are_part_of_the_path(self):
        self.assertTrue(L.matches_any(".gitignore", [".gitignore"]))
        self.assertTrue(L.matches_any(".github/workflows/ci.yml", [".github/**"]))
        self.assertTrue(L.matches_any("src/a.py", ["./src/**"]))
        self.assertFalse(L.matches_any("env", [".env"]))
        self.assertFalse(L.owns_overlap([".env"], ["env"]))
        self.assertTrue(L.owns_overlap(["./.env"], [".env"]))


class DotPathExternalTests(unittest.TestCase):
    def test_tracker_dir_keeps_its_dot_and_never_leaves_the_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / "docs" / "agents").mkdir(parents=True)
            (root / ".tracker").mkdir()
            (root / "docs" / "agents" / "issue-tracker.md").write_text("Use `./.tracker/x/` not `../`.\n")
            self.assertEqual([d.name for d in L.external.tracker_dirs(root)], [".tracker"])


REPO_ROOT = LOOM.parent.parent.parent.parent
SKILL_FILES = sorted(REPO_ROOT.glob("skills/*/SKILL.md")) + sorted((REPO_ROOT / "skills/weave/reference").glob("*.md"))


class FakeGitHub:
    """Stands in for http_get: two repos, a fixed SHA each, and any file's contents."""
    TREES = {
        "mattpocock/skills": ["LICENSE", "skills/eng/tdd/SKILL.md", "skills/eng/tdd/tests.md"],
        "cursor/plugins": ["pstack/LICENSE", "pstack/skills/blast-radius/SKILL.md",
                           "pstack/skills/tdd/SKILL.md", "cursor-team-kit/LICENSE",
                           "cursor-team-kit/skills/control-cli/SKILL.md"],
    }

    def __init__(self):
        self.calls = []

    def __call__(self, url, accept="", timeout=None):
        self.calls.append(url)
        for repo, paths in self.TREES.items():
            if f"repos/{repo}/commits/main" in url:
                return f"sha-{repo.split('/')[0]}0000".encode()
            if f"repos/{repo}/git/trees/" in url:
                return json.dumps({"tree": [{"path": p, "type": "blob"} for p in paths]}).encode()
            if f"raw.githubusercontent.com/{repo}/" in url:
                return f"content of {url.rsplit('/', 1)[-1]} from {repo}".encode()
        raise urllib.error.URLError("unexpected " + url)


class FibreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("WEAVE_")}
        self.patches = [mock.patch.dict(os.environ, dict(clean, XDG_CACHE_HOME=str(self.home / "cache")), clear=True),
                        mock.patch.object(Path, "home", return_value=self.home),
                        mock.patch.object(Path, "cwd", return_value=self.home)]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in reversed(self.patches):
            pt.stop()
        self.tmp.cleanup()

    def blocked(self):
        return mock.patch.object(L, "http_get", side_effect=urllib.error.URLError("blocked"))

    def test_every_skill_weave_can_name_has_a_stand_in(self):
        for name in L.FIBRE_ALL:
            with self.subTest(name), self.blocked():
                path, source = L.fibre_fetch(name)
                self.assertTrue(source.startswith("stand-in"), source)
                self.assertTrue(path.read_text().strip())

    def test_routing_table_covers_every_skill_the_skill_files_name(self):
        named = set()
        for f in SKILL_FILES:
            for m in re.finditer(r"\bfibre\s+`?([a-z][a-z0-9-]*(?::[a-z0-9-]+)?)", f.read_text(), re.I):
                if m[1].lower() not in {"that", "the", "it", "each", "one", "skill", "skills"}:
                    named.add(m[1])
        self.assertTrue(named)
        self.assertEqual(named - set(L.FIBRE_NAMED), set())

    def test_unknown_skill_and_unknown_source_error(self):
        with self.blocked(), self.assertRaises(L.LoomError):
            L.fibre_fetch("no-such-skill")
        with self.assertRaises(L.LoomError):
            L.fibre_fetch("nope:tdd")

    def test_orchestration_skills_are_skipped_with_a_note(self):
        with self.assertRaises(L.LoomError) as cm:
            L.fibre_fetch("pstack:arena")
        self.assertIn("weave owns orchestration", str(cm.exception))

    def test_prefixed_names_fetch_from_their_plugin_folder(self):
        gh = FakeGitHub()
        with mock.patch.object(L, "http_get", gh):
            path, source = L.fibre_fetch("pstack:tdd")
            mattp, msource = L.fibre_fetch("tdd")
        self.assertEqual(path.read_text(), "content of SKILL.md from cursor/plugins")
        self.assertEqual(path.parent.parent.name, "pstack")
        self.assertIn("cursor/plugins@sha-cur", source)
        self.assertIn("mattpocock/skills", msource)
        self.assertEqual((mattp.parent / "tests.md").read_text(), "content of tests.md from mattpocock/skills")

    def test_a_failure_holds_the_network_and_falls_back_fast(self):
        with self.blocked() as m:
            L.fibre_fetch("tdd")
            self.assertEqual(m.call_count, 1)
            path, source = L.fibre_fetch("code-review")
            self.assertEqual(m.call_count, 1)  # held: no second wait on a dead network
        self.assertIn("retrying in", source)
        gh = FakeGitHub()
        with mock.patch.object(L, "http_get", gh):
            _, source = L.fibre_fetch("tdd", refresh=True)
        self.assertTrue(source.startswith("github"), source)
        self.assertFalse(L.offline_hold_path().exists())

    def test_first_request_is_a_short_probe(self):
        gh = mock.MagicMock(side_effect=urllib.error.URLError("down"))
        with mock.patch.object(L, "http_get", gh):
            L.fibre_fetch("tdd")
        self.assertEqual(gh.call_args.args[2], L.PROBE_TIMEOUT)

    def test_offline_setting_never_touches_the_network(self):
        with mock.patch.dict(os.environ, {"WEAVE_FIBRE_OFFLINE": "1"}), self.blocked() as m:
            _, source = L.fibre_fetch("tdd")
        self.assertEqual(m.call_count, 0)
        self.assertIn("offline = true", source)

    def test_cached_copy_beats_stand_in_offline(self):
        with mock.patch.object(L, "http_get", FakeGitHub()):
            L.fibre_fetch("pstack:blast-radius")
        with mock.patch.dict(os.environ, {"WEAVE_FIBRE_OFFLINE": "1"}):
            path, source = L.fibre_fetch("pstack:blast-radius")
        self.assertTrue(source.startswith("cached copy"), source)
        self.assertIn("from cursor/plugins", path.read_text())

    def test_pack_is_built_with_licences_and_always_wins(self):
        pack = self.home / "pack"
        gh = FakeGitHub()
        small = ("tdd", "pstack:blast-radius")
        with mock.patch.object(L, "http_get", gh), mock.patch.object(L, "FIBRE_ALL", small):
            L.fibre_pack(pack)
        manifest = json.loads((pack / "manifest.json").read_text())
        self.assertEqual(set(manifest["skills"]), set(small))
        self.assertIn("from cursor/plugins", (pack / "pstack/blast-radius/LICENSE").read_text())
        self.assertTrue((pack / "tdd" / "tests.md").exists())
        shutil.rmtree(self.home / "cache")
        with mock.patch.dict(os.environ, {"WEAVE_FIBRE_PACK": str(pack)}), self.blocked() as m:
            path, source = L.fibre_fetch("pstack:blast-radius")
        self.assertEqual(m.call_count, 0)
        self.assertEqual(path, (pack / "pstack/blast-radius/SKILL.md").resolve())
        self.assertIn("pack cursor/plugins@sha-cur", source)

    def test_pack_needs_the_network_and_says_so(self):
        with self.blocked(), self.assertRaises(L.LoomError) as cm:
            L.fibre_pack(self.home / "pack")
        self.assertIn("needs GitHub", str(cm.exception))

    def test_skill_files_stay_small(self):
        """Every SKILL.md loads whenever it is typed; keep growth deliberate (cap = v0.7 size + 3)."""
        caps = {"weave": 28 + 3, "weave-run": 38 + 3, "unravel": 41 + 3, "weave-help": 12, "weave-pause": 15, "weave-move": 24}
        for name, cap in caps.items():
            n = len((REPO_ROOT / "skills" / name / "SKILL.md").read_text().splitlines())
            self.assertLessEqual(n, cap, name)


class ReviewAndSourceTests(LoomTestCase):
    def awaiting(self, risk="low", criterion=None):
        self.ticket("auth", 1, "Login form", risk=risk)
        if criterion:
            t = self.repo / ".orchestrator/features/auth/issues/01-login_form.md"
            t.write_text(t.read_text().replace("- [ ] Login form works", f"- [ ] {criterion}"))
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        return self.loom("inspect", "auth/01", "--brief")

    def test_reviewer_brief_names_extra_skills_only_when_they_apply(self):
        low = self.awaiting()
        self.assertNotIn("blast-radius", low)
        self.assertNotIn("benchmark-checklist", low)
        self.assertIn("Follow skill `code-review`", low)

    def test_medium_risk_and_a_measured_criterion_add_them(self):
        out = self.awaiting(risk="medium", criterion="Login renders in under 200 ms")
        self.assertIn("pstack:blast-radius", out)
        self.assertIn("pstack:benchmark-checklist", out)

    def test_skill_sources_are_recorded_per_ticket(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.env.update(home(self.base))   # no local copies: the offline stand-in
        brief = self.loom("shuttle", "auth/01")   # v0.15: loom resolves the brief's skills and records them
        self.assertIn("Follow skill `tdd` inline", brief)
        self.assertIn("stand-in", brief)
        self.assertEqual([k["skill"] for k in self.state("auth/01")["skills"]], ["tdd"])
        self.assertTrue(self.state("auth/01")["skills"][0]["source"].startswith("stand-in"))

    def test_fields_and_record_keys_from_later_versions_are_ignored(self):
        self.ticket("auth", 1, "Login form")
        t = self.repo / ".orchestrator/features/auth/issues/01-login_form.md"
        t.write_text(t.read_text().replace("**Tier:** standard", "**Tier:** standard\n\n**Model check:**\n- `tlc spec.tla`"))
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        rp = sorted((self.repo / ".orchestrator/features/auth/verification").rglob("*.json"))[-1]
        rec = json.loads(rp.read_text()); rec["model_check"] = {"pass": True, "from": "v0.9"}
        rp.write_text(json.dumps(rec))
        out = self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin="fine")
        self.assertIn("VERIFIED", out)
        self.assertEqual(self.state("auth/01")["state"], "VERIFIED")


class CanFailTests(LoomTestCase):
    """v0.8: the Verify commands must be able to fail without the implementation (Tickets planned from v0.8)."""
    def plan(self, verify="test -f src/login_form.py", contract=None):
        self.ticket("auth", 1, "Login form", verify=verify)
        if contract:
            p = self.repo / ".orchestrator/features/auth/issues/01-login_form.md"
            p.write_text(p.read_text().replace("- `test_login_form`: asserts Login form works.", contract))
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n", "tests/test_login_form.py": "pass\n"})
        return self.loom("inspect", "auth/01")

    def test_new_tickets_are_stamped_with_the_loom_version(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth")
        text = (self.repo / ".orchestrator/features/auth/issues/01-login_form.md").read_text()
        self.assertIn(f"**Planned with:** loom {L.LOOM_VERSION}", text)

    def test_tests_that_fail_without_the_work_pass_the_check(self):
        out = self.plan()
        self.assertIn("✓ can fail", out)
        self.assertIn("needs Reviewer", out)
        self.assertTrue(self.state("auth/01")["rounds"][-1]["machine"]["can_fail"]["pass"])
        self.assertFalse(list((self.base / "proj.weave").glob("*--can-fail")))  # scratch worktree cleaned up

    def test_tests_that_pass_without_the_work_fail_the_check(self):
        out = self.plan(verify="true")
        self.assertIn("✗ can fail", out)
        self.assertIn("FAILED machine checks", out)

    def test_existing_lines_must_pass_without_the_work(self):
        out = self.plan(verify="test -f README.md",
                        contract="- `test_readme`: the README is there. (existing)")
        self.assertIn("✓ can fail", out)
        self.assertIn("needs Reviewer", out)

    def test_tickets_from_before_v08_and_the_off_switch_skip_it(self):
        self.set_config("can_fail = true", "can_fail = false")
        self.assertIn("needs Reviewer", self.plan(verify="true"))
        self.set_config("can_fail = false", "can_fail = true")
        self.ticket("auth", 2, "Old one", verify="true")
        p = self.repo / ".orchestrator/features/auth/issues/02-old_one.md"
        p.write_text(p.read_text().replace("**Status:**", "**State:** READY\n\n**Attempts:** 0\n\n**Status:**"))
        self.loom("thread", "auth")
        self.assertNotIn("Planned with", p.read_text())  # already in flight under v0.7: not stamped
        self.loom("shuttle", "auth/02")
        self.implement("auth/02", {"src/old_one.py": "x\n"})
        out = self.loom("inspect", "auth/02")
        self.assertNotIn("can fail", out)
        self.assertIn("needs Reviewer", out)


class ProofTests(LoomTestCase):
    PROOF = "sh tests/proof_login.sh"

    def plan(self, proof=PROOF, extra=""):
        self.ticket("auth", 1, "Login form", owns="src/login_form.py, tests/**")
        p = self.repo / ".orchestrator/features/auth/issues/01-login_form.md"
        p.write_text(p.read_text().replace("**Tier:** standard", f"**Tier:** standard\n\n**Proof:**\n- `{proof}`{extra}"))
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        return self.loom("inspect", "auth/01")

    def prove(self, files=None):
        brief = self.loom("inspect", "auth/01", "--proof", "--brief")
        wt = self.wt("auth/01")
        for rel, content in (files or {"tests/proof_login.sh": "test -f src/login_form.py\n"}).items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_text(content)
        sh("git add -A && git commit -qm 'auth/01 proof'", wt)
        return brief, self.loom("inspect", "auth/01", "--proof", "--note", "-", stdin="PROOF: pass")

    def test_proof_runs_between_machine_checks_and_the_reviewer(self):
        self.assertIn("needs Prover", self.plan())
        self.assertEqual(self.state("auth/01")["proof_mark"], "planned")
        brief, out = self.prove()
        self.assertIn("Prover for Ticket auth/01", brief)
        self.assertIn(".weave/proof.md", brief)
        self.assertIn("prover.md", brief)
        self.assertIn(self.PROOF, brief)
        self.assertIn("✓ proof: " + self.PROOF, out)
        self.assertIn("✓ can fail: Proof", out)
        self.assertIn("needs Reviewer", out)
        self.assertIn("Proof: passed", self.loom("inspect", "auth/01", "--brief"))
        self.assertIn("VERIFIED", self.loom("inspect", "auth/01", "--review", "pass"))
        self.assertEqual(self.state("auth/01")["proof_mark"], "passed")

    def test_the_prover_may_not_change_product_code(self):
        self.plan()
        _, out = self.prove({"tests/proof_login.sh": "test -f src/login_form.py\n", "src/login_form.py": "y = 2\n"})
        self.assertIn("the Prover changed product code: src/login_form.py", out)
        self.assertIn("FAILED Proof", out)
        self.assertEqual(self.state("auth/01")["proof_mark"], "failed")

    def test_a_proof_that_passes_without_the_work_fails(self):
        self.plan()
        _, out = self.prove({"tests/proof_login.sh": "true\n"})
        self.assertIn("✗ can fail", out)
        self.assertIn("FAILED Proof", out)

    def test_rework_keeps_proof_files_and_reruns_them_free(self):
        self.plan()
        self.prove()
        self.loom("inspect", "auth/01", "--review", "fail", "--note", "-", stdin="rename x")
        self.loom("darn", "auth/01", "--note", "-", stdin="rename x")
        brief = self.loom("shuttle", "auth/01")
        self.assertIn("Proof files (the Prover's; never change them", brief)
        self.assertIn("tests/proof_login.sh", brief)
        self.implement("auth/01", {"src/login_form.py": "y = 1\n", "tests/proof_login.sh": "true\n"})
        out = self.loom("inspect", "auth/01")
        self.assertIn("Proof files changed after the Prover wrote them: tests/proof_login.sh", out)
        self.loom("darn", "auth/01", "--note", "-", stdin="leave the Proof alone")
        self.loom("shuttle", "auth/01")
        wt = self.wt("auth/01")
        sh("git checkout HEAD~1 -- tests/proof_login.sh && git commit -qam restore", wt)
        self.implement("auth/01", {"src/login_form.py": "z = 1\n"})
        out = self.loom("inspect", "auth/01")
        self.assertIn("needs the Proof re-run (free)", out)
        self.assertIn("needs Reviewer", self.loom("inspect", "auth/01", "--proof"))

    def test_off_switch_ignores_the_field(self):
        self.set_config("enabled = true", "enabled = false")
        self.assertIn("needs Reviewer", self.plan())
        self.assertEqual(self.state("auth/01")["proof_mark"], "")

    def test_feature_reruns_every_proof_before_a_pr(self):
        self.plan()
        self.prove()
        self.loom("inspect", "auth/01", "--review", "pass")
        self.loom("bind", "auth/01")
        nxt = self.loom("pattern")
        self.assertIn("weave check --feature auth", nxt)
        self.assertNotIn("open a PR", nxt)
        out = self.loom("inspect", "--feature", "auth")
        self.assertIn("✓ auth/01: " + self.PROOF, out)
        self.assertIn("ready for a PR", out)
        self.assertIn("open a PR", self.loom("pattern"))

    def test_feature_journey_is_proved_after_integration(self):
        self.plan()
        self.prove()
        spec = self.repo / ".orchestrator/features/auth/spec.md"
        spec.write_text("# Auth\n\n**Journey:**\n- `sh journey/login.sh`\n\n**Journey owns:** journey/**\n")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.loom("bind", "auth/01")
        self.assertIn("--feature auth --brief", self.loom("pattern"))
        self.loom("inspect", "--feature", "auth", ok=False)
        brief = self.loom("inspect", "--feature", "auth", "--brief")
        self.assertIn("Prover for Feature 'auth'", brief)
        iw = self.base / "proj.weave" / "auth--integration"
        (iw / "journey").mkdir()
        (iw / "journey/login.sh").write_text("test -f src/login_form.py && test -f tests/proof_login.sh\n")
        sh("git add -A && git commit -qm journey", iw)
        out = self.loom("inspect", "--feature", "auth")
        self.assertIn("✓ journey: sh journey/login.sh", out)
        self.assertIn("ready for a PR", out)

    def test_numeric_proof_needs_a_named_reference(self):
        self.ticket("phys", 1, "Orbit", owns="src/orbit.py, tests/**")
        p = self.repo / ".orchestrator/features/phys/issues/01-orbit.md"
        cmd = 'python3 "$WEAVE_LOOM" compare out.csv tests/ref.csv --rtol 1e-9'
        p.write_text(p.read_text().replace("**Tier:** standard", f"**Tier:** standard\n\n**Proof:**\n- `{cmd}`"))
        self.assertIn("**Reference:**", self.loom("thread", "phys", ok=False))
        p.write_text(p.read_text().replace("**Tier:** standard", "**Tier:** standard\n\n**Reference:** Kepler's third law"))
        self.loom("thread", "phys")

    def test_offers_list_costs_and_formal_only_when_asked(self):
        self.ticket("pay", 1, "Retry charges", risk="high")
        out = self.loom("thread", "pay", "--proofs")
        self.assertIn("Prover ≈ 40k tokens", out)
        self.assertIn("Feature journey", out)
        self.assertNotIn("formal", out)
        self.set_config('formal = "off"', 'formal = "ask"')
        self.assertIn("formal verification (touches 'Retry')", self.loom("thread", "pay", "--proofs"))
        self.set_config("enabled = true", "enabled = false")
        self.assertIn("Proofs are off", self.loom("thread", "pay", "--proofs"))

    def test_formal_line_only_when_opted_in_and_asked(self):
        self.plan(extra="\n\n**Formal:** yes")
        self.assertNotIn("formal", self.loom("inspect", "auth/01", "--proof", "--brief").lower().split("prover.md")[1])
        self.set_config('formal = "off"', 'formal = "ask"')
        self.assertIn("pstack:create-formal-verification-skill", self.loom("inspect", "auth/01", "--proof", "--brief"))


class CompareTests(unittest.TestCase):
    def check(self, act, exp, *flags):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a").write_text(act)
            (Path(d) / "e").write_text(exp)
            return subprocess.run([sys.executable, str(LOOM), "compare", "a", "e", *flags], cwd=d,
                                  capture_output=True, encoding="utf-8")

    def test_numbers_within_tolerance(self):
        self.assertEqual(self.check("t=1.0 x=2.0000000001\n", "t=1 x=2.0\n", "--rtol", "1e-9").returncode, 0)
        r = self.check("x=2.1\n", "x=2.0\n", "--rtol", "1e-9")
        self.assertEqual(r.returncode, 1)
        self.assertIn("got 2.1, expected 2.0", r.stdout)

    def test_exact_without_tolerance_and_text_must_match(self):
        self.assertEqual(self.check("x=1e-3\n", "x=0.001\n").returncode, 0)
        self.assertEqual(self.check("x=0.0010001\n", "x=0.001\n").returncode, 1)
        r = self.check("y=1\n", "x=1\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("text around the numbers differs", r.stdout)


class LifecycleTests(LoomTestCase):
    def test_happy_path_to_integrated_promotes_dependent(self):
        self.plan_two()
        out = self.loom("shuttle", "auth/01")
        self.assertIn("implementer for Ticket auth/01", out)
        self.assertTrue(self.wt("auth/01").exists())
        self.implement("auth/01", {"src/login_form.py": "x=1\n", "tests/test_login_form.py": "pass\n"})
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")
        out = self.loom("inspect", "auth/01")
        self.assertIn("needs Reviewer", out)
        self.assertIn("independent Reviewer", self.loom("inspect", "auth/01", "--brief"))
        out = self.loom("inspect", "auth/01", "--review", "pass")
        self.assertIn("VERIFIED", out)
        out = self.loom("bind", "auth/01")
        self.assertIn("INTEGRATED", out)
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual(self.state("auth/02")["state"], "READY")
        self.assertFalse(self.wt("auth/01").exists())
        self.assertIn("src/login_form.py", sh("git ls-tree -r --name-only weave/auth", self.repo))
        self.assertIn("transition", (self.repo / ".orchestrator/events.jsonl").read_text())

    def test_brief_begin_line_runs_in_a_shell(self):
        # the skill's own path contains a space ("Project Orchestrator"); the brief must survive that
        self.plan_two()
        begin = [l for l in self.loom("shuttle", "auth/01").splitlines() if l.startswith("Begin: ")][0]
        r = subprocess.run(begin[len("Begin: "):], shell=True, env=self.env, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")

    def test_roles_are_enforced(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        self.loom("pick", "auth/01", ok=False)  # orchestrator may not pick
        self.loom("pick", "auth/01", role="implementer", agent="i1")
        self.loom("inspect", "auth/01", role="implementer", ok=False)
        self.loom("bind", "auth/01", role="implementer", ok=False)
        self.loom("pick", "auth/01", role="implementer", agent="i2", ok=False)  # live claim held by i1

    def test_illegal_transition_rejected(self):
        self.plan_two()
        self.loom("inspect", "auth/01", ok=False)
        self.loom("bind", "auth/01", ok=False)

    def test_done_requires_committed_work(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        self.loom("pick", "auth/01", role="implementer", agent="i")
        (self.wt("auth/01") / "src").mkdir()
        (self.wt("auth/01") / "src/login_form.py").write_text("x")
        self.loom("splice", "auth/01", "--note", "-", "--done", role="implementer", agent="i",
                  stdin="done", ok=False)

    def test_out_of_scope_fails_and_rework_escalates(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n", "src/unrelated.py": "y\n"})
        out = self.loom("inspect", "auth/01")
        self.assertIn("outside Owns: src/unrelated.py", out)
        self.assertIn("FAILED machine checks", out)
        for attempt in (1, 2):
            self.loom("darn", "auth/01", "--note", "-", stdin="Remove src/unrelated.py")
            self.assertEqual(self.state("auth/01")["state"], "REWORK")
            self.assertEqual(self.state("auth/01")["attempts"], attempt)
            self.loom("shuttle", "auth/01")
            self.loom("pick", "auth/01", role="implementer", agent=f"i{attempt}")
            self.loom("splice", "auth/01", "--note", "-", "--done", role="implementer",
                      agent=f"i{attempt}", stdin="tried")
            self.loom("inspect", "auth/01")
        out = self.loom("darn", "auth/01", "--note", "-", stdin="still wrong")
        self.assertIn("Escalate", out)
        self.assertEqual(self.state("auth/01")["state"], "BLOCKED")
        self.loom("snag", "auth/01", "--clear", "--reason", "human fixed scope")
        self.assertEqual(self.state("auth/01")["state"], "REWORK")

    def test_rework_drops_stale_review(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "fail", "--note", "-", stdin="weak test")
        self.loom("darn", "auth/01", "--note", "-", stdin="strengthen test")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"tests/test_login_form.py": "assert True\n"})
        out = self.loom("inspect", "auth/01")
        self.assertIn("needs Reviewer", out)

    def test_bind_conflict_goes_to_rework_without_penalty(self):
        self.ticket("auth", 1, "A", owns="src/shared.py", verify="test -f src/shared.py")
        self.ticket("auth", 2, "B", owns="src/shared.py", verify="test -f src/shared.py")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.assertNotIn("auth/02", self.loom("shuttle", "--frontier"))  # same file: serialised
        self.loom("shuttle", "auth/02", "--force")
        self.implement("auth/01", {"src/shared.py": "one\n"})
        self.implement("auth/02", {"src/shared.py": "two\n"})
        for tid in ("auth/01", "auth/02"):
            self.loom("inspect", tid)
            self.loom("inspect", tid, "--review", "pass")
        self.loom("bind", "auth/01")
        self.assertIn("merge conflict", self.loom("bind", "auth/02"))
        self.assertEqual(self.state("auth/02")["state"], "REWORK")
        self.assertEqual(self.state("auth/02")["attempts"], 0)


class SchedulingTests(LoomTestCase):
    def test_frontier_respects_concurrency_and_ownership(self):
        self.set_config("concurrency = 3", "concurrency = 2")
        self.ticket("ui", 1, "A", owns="src/a/**")
        self.ticket("ui", 2, "B", owns="src/a/b.py")
        self.ticket("ui", 3, "C", owns="src/c/**")
        self.ticket("ui", 4, "D", owns="src/d/**")
        self.loom("thread", "ui", "--approve")
        ids = [l.split("\t")[0] for l in self.loom("shuttle", "--frontier").splitlines()]
        self.assertEqual(ids, ["ui/01", "ui/03"])

    def test_high_risk_gets_test_author_then_human_gate(self):
        self.ticket("pay", 1, "Charge card", risk="high")
        self.loom("thread", "pay", "--approve")
        self.assertIn("test-author for Ticket", self.loom("shuttle", "pay/01"))
        self.implement("pay/01", {"tests/test_charge_card.py": "fail\n"}, role="test-author")
        self.assertEqual(self.state("pay/01")["state"], "READY")
        self.assertTrue(self.state("pay/01")["tests_by"])
        self.assertIn("implementer for Ticket", self.loom("shuttle", "pay/01"))
        self.implement("pay/01", {"src/charge_card.py": "ok\n"})
        self.loom("inspect", "pay/01")
        self.assertIn("needs human review", self.loom("inspect", "pay/01", "--review", "pass", "--note", "-", stdin=quick.TRIED))
        self.assertIn("VERIFIED", self.loom("inspect", "pay/01", "--human", "pass"))


class RecoveryTests(LoomTestCase):
    def test_stale_claim_is_paused_not_failed_and_resumable(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        self.loom("pick", "auth/01", role="implementer", agent="gone")
        self.loom("knot", "auth/01", "--note", "-", role="implementer", agent="gone", stdin="half way")
        self.set_config("stale_minutes = 30", "stale_minutes = 0")
        out = self.loom("rethread")
        self.assertIn("auth/01: paused", out)
        self.assertIn("checkpoint yes", out)
        self.assertEqual(self.state("auth/01")["state"], "PAUSED")
        brief = self.loom("shuttle", "auth/01")
        self.assertIn("features/auth/checkpoints/01/", brief)
        self.assertEqual(self.state("auth/01")["claim"]["agent"], "implementer-auth-01-d2")  # resumed agent is distinguishable
        self.set_config("stale_minutes = 0", "stale_minutes = 30")
        self.loom("pick", "auth/01", role="implementer", agent="new")
        self.assertEqual(self.state("auth/01")["state"], "IN_PROGRESS")

    def test_checkpoint_captures_git_state(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        self.loom("pick", "auth/01", role="implementer", agent="i")
        (self.wt("auth/01") / "wip.txt").write_text("x")
        out = self.loom("knot", "auth/01", "--note", "-", role="implementer", agent="i", stdin="Next: tests")
        cp = Path(out.split(" ", 1)[1].strip())
        text = cp.read_text()
        self.assertIn("weave/auth-01", text)
        self.assertIn("wip.txt", text)
        self.assertIn("Next: tests", text)

    def test_corrupt_event_line_tolerated(self):
        with open(self.repo / ".orchestrator/events.jsonl", "a") as fh:
            fh.write("{not json\n")
        self.assertIn("unreadable", self.loom("pattern"))
        self.assertIn("unreadable", self.loom("rethread"))

    def test_state_is_derived_and_rebuildable(self):
        self.plan_two()
        (self.repo / ".orchestrator/STATE.json").unlink()
        (self.repo / ".orchestrator/dashboard.html").unlink()
        self.loom("rethread")
        self.assertEqual(self.state("auth/01")["state"], "READY")
        self.assertTrue((self.repo / ".orchestrator/dashboard.html").exists())


import draft as D  # noqa: E402


def map_md(components, edges=()):
    rows = "\n".join(f"| {n} | {p} | {', '.join(f'`{g}`' for g in gs)} |" for n, p, gs in components)
    erows = "\n".join(f"| {a} | {b} | {l} |" for a, b, l in edges)
    return (f"# Map: proj\n\nA test repo.\n\n## Components\n\n| Component | Purpose | Paths |\n|---|---|---|\n{rows}\n\n"
            f"## Edges\n\n| From | To | Label |\n|---|---|---|\n{erows}\n")


class DashboardTests(LoomTestCase):
    def state_js(self) -> dict:
        js = (self.repo / ".orchestrator/state.js").read_text()
        self.assertTrue(js.startswith("weaveState(") and js.rstrip().endswith(");"))
        return json.loads(js[len("weaveState("):js.rstrip().rindex(")")])

    def test_dashboard_is_a_shell_polling_state_js(self):
        self.plan_two()
        html = (self.repo / ".orchestrator/dashboard.html").read_text()
        self.assertNotIn("auth/01", html)  # data lives in state.js, not the page
        self.assertIn('<script src="state.js"></script>', html)
        self.assertIn("state.js?t=", html)  # background check, no reload
        self.assertNotIn("location.reload", html)
        # the vendored Graphviz is inlined (ADR-0012); its only addresses are in its licence comment
        vendor = (LOOM.parent / "vendor" / "viz-global.js").read_text().replace("</script", "<\\/script")
        self.assertIn(vendor, html)
        urls = {u for u in re.findall(r"https?://[\w./-]+", vendor) if not u.startswith("http://www.w3.org/")}  # XML namespaces
        self.assertEqual(sorted(urls), ["https://libexpat.github.io", "https://www.graphviz.org"])
        html = html.replace(vendor, "")
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))
        self.assertNotIn("https://", html)
        s = self.state_js()
        self.assertIn("auth/01", s["tickets"])
        self.assertEqual(s["check_seconds"], 30)
        gi = (self.repo / ".orchestrator/.gitignore").read_text().split()
        for x in ("state.js", "dashboard.html", ".opened", "STATE.json"):
            self.assertIn(x, gi)

    def test_version_ignores_idle_rebuilds(self):
        self.plan_two()
        self.loom("tapestry")
        v1 = self.state_js()["version"]
        time.sleep(1.1)
        self.loom("tapestry")
        self.assertEqual(self.state_js()["version"], v1)
        self.loom("shuttle", "auth/01")
        self.assertNotEqual(self.state_js()["version"], v1)

    def test_default_tab_follows_state(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth")
        self.assertEqual(self.state_js()["default_tab"], "roadmap")  # plan waiting for approval
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.loom("pick", "auth/01", role="implementer", agent="impl-1")
        self.assertEqual(self.state_js()["default_tab"], "board")

    def test_show_opens_once_per_window_and_never_errors_headless(self):
        self.env["WEAVE_NO_BROWSER"] = "1"
        out = self.loom("tapestry", "--show")
        self.assertTrue(out.startswith("link file://"), out)  # nothing reachable: a link, not an error
        self.assertFalse((self.repo / ".orchestrator/.opened").exists())
        out = self.loom("tapestry", "--show", "--no-launch")
        self.assertTrue(out.startswith("open file://"), out)  # harness's own browser opens it
        self.assertIn("already opened", self.loom("tapestry", "--show", "--no-launch"))
        self.assertTrue(self.loom("tapestry", "--open", "--no-launch").startswith("open "))  # --open forces
        cfg = self.repo / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text().replace("open = true", "open = false"))
        (self.repo / ".orchestrator/.opened").unlink()
        self.assertIn("dashboard.open is off", self.loom("tapestry", "--show", "--no-launch"))


class MapTests(LoomTestCase):
    def fresh(self) -> Path:
        r = self.base / "fresh"
        (r / "src/api").mkdir(parents=True)
        (r / "src/store").mkdir(parents=True)
        (r / "src/api/routes.py").write_text("from src.store import db\nimport os\n")
        (r / "src/store/db.py").write_text("X = 1\n")
        (r / "src/store/__init__.py").write_text("")
        (r / "web").mkdir()
        (r / "web/app.ts").write_text("import { x } from '../web/util'\n")
        (r / "web/util.ts").write_text("export const x = 1\n")
        sh("git init -q -b main && git config user.email t@t && git config user.name t "
           "&& echo hi > README.md && git add . && git commit -qm init", r)
        return r

    def write_map(self, root: Path, text: str) -> None:
        (root / ".orchestrator").mkdir(exist_ok=True)
        (root / ".orchestrator/weave-map.md").write_text(text)

    def test_fresh_repo_gets_a_map_without_full_setup(self):
        r = self.fresh()
        out = self.loom("draft", "--outline", cwd=r)
        self.assertIn("src/", out)
        self.assertIn("src/api → src/store", out)  # python import resolved to a folder edge
        self.assertIn("README.md", out)
        self.loom("draft", "--new", cwd=r)
        self.assertIn("## Components", (r / ".orchestrator/weave-map.md").read_text())
        self.write_map(r, map_md([("API", "HTTP routes", ["src/api/**"]), ("Store", "persistence", ["src/store/"]),
                                  ("Web", "browser UI", ["web/**"])],
                                 [("Web", "API", "HTTP"), ("API", "Store", "SQL")]))
        out = self.loom("draft", cwd=r)
        self.assertIn("3 Components, 2 edges", out)
        text = (r / ".orchestrator/weave-map.md").read_text()
        self.assertIn("```mermaid", text)
        self.assertIn('c3 -->|"HTTP"| c1', text)
        self.assertRegex(text, r"<!-- weave:map commit=[0-9a-f]{7,} drawn=\S+ detail=standard -->")
        self.assertIn("A test repo.", text)  # prose kept
        self.loom("draft", cwd=r)  # idempotent: one diagram, not two
        self.assertEqual((r / ".orchestrator/weave-map.md").read_text().count("```mermaid"), 1)
        # only the Map: no config, no agent-file edits
        self.assertFalse((r / ".orchestrator/config.toml").exists())
        self.assertFalse((r / "AGENTS.md").exists())
        self.assertIn("state.js", (r / ".orchestrator/.gitignore").read_text())
        self.assertIn("weave map · 3 Components", self.loom("pattern", cwd=r))
        self.assertIn("nothing to recover", self.loom("rethread", cwd=r))
        js = (r / ".orchestrator/state.js").read_text()
        self.assertIn('"default_tab": "map"', js)

    def test_validation_errors_warnings_and_detail(self):
        r = self.fresh()
        self.write_map(r, map_md([("API", "", ["src/api/**"]), ("Ghost", "", ["nope/**"])], [("API", "Nobody", "")]))
        out = self.loom("draft", cwd=r, ok=False)
        self.assertIn("`nope/**` matches no files", out)
        self.assertIn("unknown Component or Outside service 'Nobody'", out)
        self.assertIn("files belong to no Component", out)  # warning: web/, store, README
        thirteen = [(f"C{i}", "", ["src/**"]) for i in range(13)]
        self.write_map(r, map_md(thirteen))
        self.assertIn("detail 'standard' allows 12", self.loom("draft", cwd=r, ok=False))
        out = self.loom("draft", "--detail", "full", cwd=r)
        self.assertIn("more than one Component", out)  # overlaps warn, first wins
        self.assertIn("detail=full", (r / ".orchestrator/weave-map.md").read_text())
        self.loom("draft", cwd=r)  # the stamped detail is remembered

    def test_an_edge_may_end_at_an_outside_service(self):
        # mapper.md step 6 and `draft --labels`: an Outside service needs no Component row, just the edge
        r = self.fresh()
        (r / "src/api/routes.py").write_text("from src.store import db\nimport anthropic\nimport sqlite3\n")
        sh("git add -A && git commit -qm ai", r)
        comps = [("API", "HTTP routes", ["src/api/**"]), ("Store", "persistence", ["src/store/"]),
                 ("Web", "browser UI", ["web/**", "README.md"])]
        self.write_map(r, map_md(comps, [("API", "Store", "reads rows from")]))
        out = self.loom("draft", cwd=r)
        self.assertIn("2 links found by code have no words yet", out)
        labels = self.loom("draft", "--labels", cwd=r)
        self.assertIn("API → Anthropic API (ai): src/api/routes.py imports anthropic", labels)
        self.assertIn("API → SQLite (data)", labels)
        self.write_map(r, map_md(comps, [("API", "Store", "reads rows from"), ("API", "Anthropic API", "sends prompts to"),
                                         ("API", "SQLite", "stores sessions in")]))
        out = self.loom("draft", cwd=r)
        self.assertIn("3 Components, 3 edges", out)
        self.assertNotIn("no words yet", out)  # the counter drops once the rows exist
        self.assertIn("every link found by code already has a row", self.loom("draft", "--labels", cwd=r))
        text = (r / ".orchestrator/weave-map.md").read_text()
        self.assertIn('s1{{"Anthropic API"}}', text)  # drawn outside every repo frame
        self.assertIn('c1 -->|"sends prompts to"| s1', text)
        self.assertIn('c1 -->|"stores sessions in"| s2', text)
        # a typo still fails, and so does a wrong case, with the name it means
        self.write_map(r, map_md(comps, [("API", "Anthropic APl", "")]))
        self.assertIn("unknown Component or Outside service 'Anthropic APl'", self.loom("draft", cwd=r, ok=False))
        self.write_map(r, map_md(comps, [("API", "anthropic api", "")]))
        self.assertIn("did you mean 'Anthropic API'", self.loom("draft", cwd=r, ok=False))
        # one end must be a Component: the map says nothing about how two outside services talk
        self.write_map(r, map_md(comps, [("Stripe", "SQLite", "")]))
        self.assertIn("edge Stripe → SQLite: neither end is a Component", self.loom("draft", cwd=r, ok=False))
        # a service named in the repo's own services.json counts too
        (r / ".orchestrator/services.json").write_text('{"services": [{"name": "Ledger", "kind": "api"}]}')
        self.write_map(r, map_md(comps, [("API", "Ledger", "posts journals to")]))
        self.loom("draft", cwd=r)

    def test_drift_detects_new_unmapped_folders(self):
        r = self.fresh()
        self.write_map(r, map_md([("App", "", ["src/**", "web/**", "README.md"])]))
        self.loom("draft", cwd=r)
        sh("git add -A && git commit -qm map", r)
        (r / "notes").mkdir()
        (r / "notes/todo.md").write_text("x")  # untracked and unmapped before the Map is drawn
        self.loom("draft", cwd=r)
        self.assertNotIn("STALE", self.loom("pattern", cwd=r))  # accepted at draw time, not drift
        time.sleep(1.1)
        (r / "worker").mkdir()
        (r / "worker/jobs.py").write_text("pass\n")
        out = self.loom("pattern", cwd=r)
        self.assertIn("STALE", out)
        self.assertIn("new folders worker", out)
        self.assertIn("weave map: stale", out)
        self.write_map(r, map_md([("App", "", ["src/**", "web/**", "README.md"]), ("Worker", "jobs", ["worker/**"])]))
        self.loom("draft", cwd=r)
        self.assertNotIn("STALE", self.loom("pattern", cwd=r))

    def test_tickets_overlay_their_components(self):
        (self.repo / "src").mkdir()
        (self.repo / "src/login_form.py").write_text("")
        self.write_map(self.repo, map_md([("Auth", "login", ["src/**"]), ("Docs", "", ["README.md"])]))
        self.loom("draft")
        self.plan_two()
        s = json.loads((self.repo / ".orchestrator/STATE.json").read_text())
        comps = {c["name"]: c for c in s["map"]["components"]}
        self.assertIn("auth/01", comps["Auth"]["tickets"])
        self.assertEqual(comps["Docs"]["tickets"], [])
        self.assertEqual(s["default_tab"], "map")  # approved, nothing in flight

    def test_warped_repo_without_map_suggests_one(self):
        self.assertIn("weave map: none yet", self.loom("pattern"))

    def test_mermaid_and_parse_round_trip(self):
        m = D.parse(map_md([("A \"x\"", "does A", ["a/**", "b.py"]), ("B", "", ["c/"])], [("A \"x\"", "B", "calls")]))
        self.assertEqual(m["components"][0]["paths"], ["a/**", "b.py"])
        mm = D.mermaid(m)
        self.assertIn('c1["A #quot;x#quot;<br/><small><i>code</i></small><br/><small>does A</small>"]', mm)  # v0.16: Type word
        self.assertIn('c1 -->|"calls"| c2', mm)
        self.assertTrue(D.match("c/d/e.py", D.norm_glob("c/")))



import external as X  # noqa: E402


class ExternalPlanTests(LoomTestCase):
    def scratch(self, root: Path) -> Path:
        e = root / ".scratch" / "energy"
        (e / "issues").mkdir(parents=True)
        (e / "map.md").write_text("Label: wayfinder:map\n\n# Map — Energy business plan\n\n## Destination\n\n"
                                  "A **prioritised** list of every task.\n\n## Notes\n\n- x\n")
        issues = {
            "01-offer-ladder.md": "# Define the offer ladder\n\nType: grilling\nStatus: resolved (23 Nov 2026, grilling rounds 1–2)\nBlocked by: —\n",
            "02-sample-inputs.md": "# Collect sample inputs\n\nType: research\nStatus: claimed\nBlocked by: — (layout resolved 23 Nov 2026)\n",
            "03-ecosystem-spec.md": "# Ecosystem spec\n\nType: grilling\nStatus: rounds 1–3 answered 25 Nov 2026; trial 1–5 Dec\nBuilds on: 01 (offer ladder), 02 (inputs)\n",
            "04-calculator.md": "# 04: Prototype a calculator\n\n**Status:** ready-for-agent\n\n**Blocked by:** 01, 03\n",
            "notes.md": "not an issue",
        }
        for name, body in issues.items():
            (e / "issues" / name).write_text(body)
        return e

    def test_tracker_issues_become_an_external_plan(self):
        self.scratch(self.repo)
        out = self.loom("pattern")
        self.assertIn("external plan energy", out)
        self.assertIn("1 done · 1 in progress · 1 open · 1 other", out)
        self.loom("tapestry")
        js = (self.repo / ".orchestrator/state.js").read_text()
        st = json.loads(js[len("weaveState("):js.rstrip().rindex(")")])
        (plan,) = st["external"]
        self.assertEqual(plan["title"], "Energy business plan")
        self.assertEqual(plan["destination"], "A prioritised list of every task.")
        t = {x["num"]: x for x in plan["tickets"]}
        self.assertEqual(sorted(t), ["01", "02", "03", "04"])
        self.assertEqual(t["01"]["bucket"], "done")
        self.assertEqual(t["02"]["deps"], [])  # dates in a note are not Ticket numbers
        self.assertEqual(t["03"]["deps"], ["energy#01", "energy#02"])  # Builds on
        self.assertEqual(t["03"]["bucket"], "other")
        self.assertEqual(t["04"]["title"], "Prototype a calculator")
        self.assertEqual(t["04"]["deps"], ["energy#01", "energy#03"])
        self.assertEqual(st["default_tab"], "roadmap")  # plans but no weave Tickets

    def test_buckets(self):
        for status, b in [("open", "open"), ("ready-for-human", "open"), ("claimed", "in progress"),
                          ("In progress since Monday", "in progress"), ("Resolved.", "done"), ("closed", "done"),
                          ("needs-triage", "other"), ("design settled 20 Nov", "other"), ("", "other")]:
            self.assertEqual(X.bucket(status), b, status)

    def test_taken_over_ticket_links_back_and_source_is_untouched(self):
        e = self.scratch(self.repo)
        before = (e / "issues/04-calculator.md").read_text()
        self.ticket("calc", 1, "Savings calculator")
        t = self.repo / ".orchestrator/features/calc/issues/01-savings_calculator.md"
        t.write_text(t.read_text().replace("**Status:**", "**Source:** .scratch/energy/issues/04-calculator.md\n\n**Status:**"))
        self.loom("thread", "calc")
        self.assertIn("→ calc/01", self.loom("pattern"))
        self.assertEqual((e / "issues/04-calculator.md").read_text(), before)

    def test_warp_leaves_an_existing_tracker_alone(self):
        r = self.base / "tracked"
        r.mkdir()
        sh("git init -q -b main && git config user.email t@t && git config user.name t "
           "&& echo hi > README.md && git add . && git commit -qm init", r)
        self.scratch(r)
        out = self.loom("warp", cwd=r)
        self.assertIn("already has an issue tracker", out)
        self.assertFalse((r / "docs/agents/issue-tracker.md").exists())  # Matt's skills keep using .scratch/
        self.assertIn("Unchanged: Matt Pocock's skills keep publishing", (r / "AGENTS.md").read_text())
        self.assertIn("external plan energy", self.loom("pattern", cwd=r))


class PlannedAndRenameTests(LoomTestCase):
    fresh = MapTests.fresh
    write_map = MapTests.write_map

    def test_planned_components_need_no_files(self):
        r = self.fresh()
        self.write_map(r, "# Weave map: r\n\n## Components\n\n| Component | Purpose | Paths | Status |\n|---|---|---|---|\n"
                          "| App | all | `src/**`, `web/**`, `README.md` | built |\n| Push | FCM push | `push/**` | planned |\n"
                          "| Bridge | n8n bridge |  | planned |\n\n## Edges\n\n| From | To | Label |\n|---|---|---|\n| App | Push | |\n")
        self.loom("draft", cwd=r)
        text = (r / ".orchestrator/weave-map.md").read_text()
        self.assertIn("classDef planned stroke-dasharray: 5 5", text)
        self.assertIn("class c2,c3 planned", text)
        (r / "push").mkdir()
        (r / "push/SPEC.md").write_text("# spec")
        self.assertNotIn("marked planned", self.loom("draft", cwd=r))  # a spec alone is still planned
        (r / "push/fcm.py").write_text("")
        self.assertIn("marked planned but already has 1 code files", self.loom("draft", cwd=r))
        self.write_map(r, map_md([("App", "", ["src/**"]), ("Ghost", "", ["nope/**"])]))
        self.assertIn("matches no files", self.loom("draft", cwd=r, ok=False))  # built still checked

    def test_v02_map_file_is_renamed_keeping_history(self):
        r = self.fresh()
        (r / ".orchestrator").mkdir()
        (r / ".orchestrator/MAP.md").write_text(map_md([("App", "", ["src/**", "web/**", "README.md"])]))
        sh("git add -A && git commit -qm v02", r)
        out = self.loom("pattern", cwd=r)
        self.assertIn("renamed MAP.md to weave-map.md", out)
        self.assertIn("weave map · 1 Components", out)
        self.assertFalse((r / ".orchestrator/MAP.md").exists())
        self.assertIn("R  .orchestrator/MAP.md -> .orchestrator/weave-map.md", sh("git status --short", r))


class ProgressTests(LoomTestCase):
    fresh = MapTests.fresh
    write_map = MapTests.write_map

    def setup_progress(self) -> Path:
        r = self.fresh()
        (r / "HANDOFF.md").write_text("# Handoff\n\n## Done\n- S1 skeleton\n\n## Next\n- S2 schemas\n")
        (r / "SESSIONS.md").write_text("| S | Scope | Done |\n|---|---|---|\n| S1 | skeleton | ☑ |\n| S2 | schemas | ☐ |\n")
        sh("git add -A && git commit -qm docs", r)
        self.write_map(r, map_md([("App", "", ["src/**", "web/**", "*.md"])]))
        self.loom("draft", cwd=r)
        return r

    def write_progress(self, r: Path, rows: str) -> None:
        (r / ".orchestrator/PROGRESS.md").write_text(
            f"# Progress: r\n\nS1 done, S2 next.\n\n## Milestones\n\n| Milestone | Status | Source | Note |\n|---|---|---|---|\n{rows}\n"
            "## Next\n\n- S2 schemas\n")

    def test_progress_digest_validates_stamps_and_drifts(self):
        r = self.setup_progress()
        self.assertIn("SESSIONS.md", self.loom("draft", "--outline", cwd=r))  # listed as a progress doc
        self.loom("draft", "--progress", "--new", cwd=r)
        self.assertIn("## Milestones", (r / ".orchestrator/PROGRESS.md").read_text())
        self.write_progress(r, "| S1 skeleton | finished | `SESSIONS.md:3` | |\n| S2 | next | `NOPE.md:1` | |\n")
        out = self.loom("draft", "--progress", cwd=r, ok=False)
        self.assertIn("status 'finished' must be one of", out)
        self.assertIn("source `NOPE.md` is not a file", out)
        self.write_progress(r, "| S1 skeleton | done | `SESSIONS.md:3` | built |\n| S2 schemas | next | `HANDOFF.md:7` | |\n")
        self.assertIn("2 milestones from HANDOFF.md, SESSIONS.md", self.loom("draft", "--progress", cwd=r))
        self.assertRegex((r / ".orchestrator/PROGRESS.md").read_text(), r"sources=HANDOFF.md,SESSIONS.md")
        out = self.loom("pattern", cwd=r)
        self.assertIn("progress · 2 milestones (1 done, 0 in progress, 1 next, 0 blocked)", out)
        self.assertNotIn("STALE", out)
        time.sleep(1.1)
        (r / "SESSIONS.md").write_text((r / "SESSIONS.md").read_text().replace("| S2 | schemas | ☐ |", "| S2 | schemas | ☑ |"))
        out = self.loom("pattern", cwd=r)
        self.assertIn("STALE: changed: SESSIONS.md", out)
        self.assertIn("progress: stale", out)
        self.assertIn("☑", self.loom("draft", "--progress", "--outline", cwd=r))  # the refresh sees the diff
        sh("git add SESSIONS.md && git commit -qm s2", r)
        self.assertIn("STALE", self.loom("pattern", cwd=r))  # committed after the stamp: still stale
        self.loom("draft", "--progress", cwd=r)
        self.assertNotIn("STALE", self.loom("pattern", cwd=r))

    def test_dashboard_carries_progress_and_externals(self):
        r = self.setup_progress()
        self.write_progress(r, "| S1 skeleton | done | `SESSIONS.md:3` | |\n")
        self.loom("draft", "--progress", cwd=r)
        js = (r / ".orchestrator/state.js").read_text()
        self.assertIn('"milestones": [{"name": "S1 skeleton", "status": "done"', js)
        html = (r / ".orchestrator/dashboard.html").read_text()
        for marker in ("externalBoard", "Weave map", "Progress digest added"):
            self.assertIn(marker, html)



class LinkTests(LoomTestCase):
    fresh = MapTests.fresh
    write_map = MapTests.write_map

    def build(self) -> Path:
        r = self.fresh()
        def commit(path, msg):
            f = r / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(msg)
            sh(f"git add -A && git commit -qm '{msg}'", r)
        commit("src/api/v1.py", "S1: api skeleton")
        commit("src/store/y.py", "Ticket 2: store work")  # #2 exists in two plans: ambiguous
        commit("web/z.ts", "fix #3 energy: frontend")
        for plan, num, title, status, body in [
                ("energy", "02", "Decide the pricing", "open", ""),
                ("energy", "03", "Wire it up", "claimed", ""),
                ("energy", "04", "Hook up FCM notifications", "open", "Reroutes nothing."),
                ("content", "02", "Index the content", "resolved", "Lives in `src/store/db.py`.")]:
            d = r / ".scratch" / plan / "issues"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{num}-x.md").write_text(f"# {title}\n\nStatus: {status}\n\n{body}\n")
        self.write_map(r, "# Weave map: r\n\n## Components\n\n| Component | Purpose | Paths | Status | Also called |\n"
                          "|---|---|---|---|---|\n| API | routes | `src/api/**` | built | routes, endpoint |\n"
                          "| Store | db | `src/store/**` | built | |\n| Web | ui | `web/**`, `README.md` | built | frontend |\n"
                          "| Push | notifications | `push/**` | planned | FCM, push |\n\n## Edges\n\n| From | To | Label |\n|---|---|---|\n")
        self.loom("draft", cwd=r)
        (r / ".orchestrator/PROGRESS.md").write_text(
            "# Progress: r\n\n## Milestones\n\n| Milestone | Status | Source | Note |\n|---|---|---|---|\n"
            "| S1 skeleton | done | `README.md:1` | |\n| Pricing decision | next | `README.md:1` | |\n")
        self.loom("draft", "--progress", cwd=r)
        return r

    def test_links_by_commit_path_and_name(self):
        r = self.build()
        self.loom("tapestry", cwd=r)
        js = (r / ".orchestrator/state.js").read_text()
        st = json.loads(js[len("weaveState("):js.rstrip().rindex(")")])
        comps = {c["name"]: c for c in st["map"]["components"]}
        got = {c: sorted((i["id"], i["how"]) for i in comps[c]["plan_items"]) for c in comps}
        self.assertEqual(got["API"], [("progress: S1 skeleton", "commit")])  # S1 code in a commit subject
        self.assertEqual(got["Store"], [("content#02", "path")])  # path in the text; ambiguous #2 commit skipped
        self.assertEqual(got["Web"], [("energy#03", "commit")])  # '#3' plus the plan named
        self.assertEqual(got["Push"], [("energy#04", "name")])  # 'FCM' alias, whole word; 'Reroutes' is not 'routes'
        self.assertEqual(sorted(i["id"] for i in st["map"]["unlinked"]), ["energy#02", "progress: Pricing decision"])
        self.assertEqual(comps["Web"]["plan_items"][0]["kind"], "active")  # claimed → in progress
        self.assertEqual(comps["API"]["plan_items"][0]["kind"], "done")

    def test_pattern_stays_short_and_component_query_has_detail(self):
        r = self.build()
        out = self.loom("pattern", cwd=r)
        self.assertIn("plan items · 4 of 6 linked to Components, 2 not tied to code", out)
        self.assertNotIn("[commit:", out)  # no per-item links in the always-read summary
        out = self.loom("pattern", "--component", "push", cwd=r)
        self.assertIn("Push (planned)", out)
        self.assertIn("also called: FCM, push", out)
        self.assertIn("energy#04", out)
        self.assertIn("[name: .scratch/energy/issues/04-x.md]", out)
        self.assertIn("no Component 'Nope'", self.loom("pattern", "--component", "Nope", cwd=r, ok=False))



import unravel as UV  # noqa: E402

GUIDE_OK = """# Component guide: API

<!-- weave:guide commit=none level=guide -->

## Purpose

Serves HTTP routes and reads from the Store.

## Inside

| Part | Purpose | Files |
|---|---|---|
| Routes | request handlers | `src/api/routes.py` |
| Models | request types | `src/api/models.kt` |

## Internal edges

| From | To | Label |
|---|---|---|
| Routes | Models | builds |

## How a call moves through it

1. A request hits `handle` (`src/api/routes.py:3`).
2. It reads the Store through `db` (`src/store/db.py:1`).

## Key types and functions

| Name | Where | Role |
|---|---|---|
| handle | `src/api/routes.py:3` | entry for every request |

## Talks to

| Component | Direction | Mechanism |
|---|---|---|
| Store | out | Python import |

## Tests

- `tests/test_routes.py` covers `handle`.
"""


class UnravelTests(LoomTestCase):
    fresh = MapTests.fresh
    write_map = MapTests.write_map

    def build(self) -> Path:
        r = self.fresh()
        (r / "src/api/routes.py").write_text("from src.store import db\nimport requests\n\ndef handle(req):\n    return db\n\nclass Router:\n    pass\n")
        (r / "src/api/models.kt").write_text("package com.x.api\n\nimport kotlinx.serialization.Serializable\n\ndata class Request(val id: String)\n"
                                             "internal fun parse(s: String) = s\nobject Registry\n")
        (r / "tests").mkdir()
        (r / "tests/test_routes.py").write_text("from src.api.routes import handle\n")
        sh("git add -A && git commit -qm 'api routes'", r)
        (r / "src/api/extra.py").write_text("X = 1\n")
        sh("git add -A && git commit -qm 'extra' -m 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'", r)
        self.write_map(r, map_md([("API", "routes", ["src/api/**"]), ("Store", "db", ["src/store/**"]),
                                  ("Web", "ui", ["web/**", "README.md", "tests/**"])], [("API", "Store", "import")]))
        self.loom("draft", cwd=r)
        return r

    def test_glance_is_free_facts(self):
        r = self.build()
        out = self.loom("unravel", "glance", "api", cwd=r)
        self.assertIn("# Facts: API (built) · 3 files", out)
        self.assertIn("def handle  src/api/routes.py:4", out)  # python via ast
        self.assertIn("class Router", out)
        self.assertIn("class Request  src/api/models.kt:4", out)  # kotlin via regex
        self.assertIn("fun parse", out)
        self.assertIn("object Registry", out)
        self.assertIn("requests×1", out)  # external dependency; src.store is the repo's own
        self.assertNotIn("src×", out)
        self.assertIn("kotlinx.serialization×1", out)
        self.assertIn("elsewhere: tests/test_routes.py", out)
        self.assertRegex(out, r"AI-assisted \(marked in commits\): \d+% of added lines \(1 commits\)")
        self.assertTrue((r / ".orchestrator/unravel/facts.json").exists())
        for p in (r / ".orchestrator/unravel").glob("*.md"):  # glance writes no prose: only the Context files draft made
            self.assertIn("level=links", p.read_text())
        self.assertIn("unravel/facts.json", (r / ".orchestrator/.gitignore").read_text())
        out = self.loom("unravel", "glance", cwd=r)  # all
        self.assertEqual(len([l for l in out.splitlines() if " files, " in l]), 3)

    def test_ai_share_counts_only_marked_commits(self):
        commits = [{"subject": "x", "body": "Co-Authored-By: Claude <a@b>", "added": {"a.py": 30}, "author": "k", "date": "2026-11-01"},
                   {"subject": "y", "body": "", "added": {"a.py": 70}, "author": "k", "date": "2026-11-02"},
                   {"subject": "weave: integrate f/01 thing", "body": "", "added": {"b.py": 10}, "author": "k", "date": "2026-11-03"}]
        self.assertTrue(UV.is_ai(commits[0], UV.DEFAULT_AI_PATTERNS))
        self.assertFalse(UV.is_ai(commits[1], UV.DEFAULT_AI_PATTERNS))
        self.assertTrue(UV.is_ai(commits[2], UV.DEFAULT_AI_PATTERNS))
        f = UV.component_facts(self.repo, {"name": "A"}, ["a.py"], ["a.py"], commits, UV.DEFAULT_AI_PATTERNS, [])
        self.assertEqual(f["git"]["ai_share"], 0.3)

    def test_estimates_are_arithmetic_and_all_asks(self):
        r = self.build()
        self.assertIn("ask the user", self.loom("unravel", "estimate", "all", "--level", "guide", cwd=r))
        out = self.loom("unravel", "estimate", "API", cwd=r)
        self.assertRegex(out, r"about [\d,]+ tokens for the API guide at guide")
        self.assertNotIn("ask the user", out)  # small Component, under confirm_above
        self.assertEqual(UV.estimate("glance", [{"lines": 10_000}]), 0)
        self.assertGreater(UV.estimate("detail", [{"lines": 4000}]), UV.estimate("guide", [{"lines": 4000}]))

    def test_guide_lifecycle_check_diagram_origin_and_staleness(self):
        r = self.build()
        self.loom("unravel", "new", "guide", "API", cwd=r)
        g = r / ".orchestrator/unravel/api.md"
        out = self.loom("unravel", "check", "guide", "API", cwd=r, ok=False)
        self.assertIn("Purpose is empty", out)  # the template's placeholders don't pass
        g.write_text(GUIDE_OK.replace("`src/api/routes.py:3`", "`src/api/routes.py:99`", 1).replace("| Store | out |", "| Nowhere | out |"))
        out = self.loom("unravel", "check", "guide", "API", cwd=r, ok=False)
        self.assertIn("`src/api/routes.py:99` is past the end of the file", out)
        self.assertIn("'Nowhere' is not a Component", out)
        g.write_text(GUIDE_OK)
        self.assertIn("2 parts, 2 steps, 1 key types", self.loom("unravel", "check", "guide", "API", cwd=r))
        text = g.read_text()
        self.assertIn("```mermaid\nflowchart LR", text)
        self.assertIn('p1 -->|"builds"| p2', text)
        self.assertIn("commits marked AI-assisted", text)  # Where it came from, written by loom
        self.assertRegex(text, r"cites=src/api/models.kt,src/api/routes.py,src/store/db.py,tests/test_routes.py")
        self.assertIn("up to date", self.loom("unravel", "stale", cwd=r))
        self.assertIn("unravel · 1 Component guides (0 out of date)", self.loom("pattern", cwd=r))
        time.sleep(1.1)
        (r / "src/store/db.py").write_text("X = 2\n")  # cited, outside the Component's paths
        out = self.loom("unravel", "stale", cwd=r)
        self.assertIn("guide API: out of date, changed since it was written: src/store/db.py", out)

    def test_flow_lifecycle_sequence_diagram(self):
        r = self.build()
        self.loom("unravel", "new", "flow", "A request is served", cwd=r)
        p = r / ".orchestrator/unravel/flows/a-request-is-served.md"
        p.write_text("# Flow: A request is served\n\n<!-- weave:flow commit=none component=none -->\n\n## Trigger\n\nA browser calls /items.\n\n"
                     "## Steps\n\n| # | Component | What happens | Where |\n|---|---|---|---|\n"
                     "| 1 | Browser | clicks Items | `web/app.ts:1` |\n| 2 | API | handle runs | `src/api/routes.py:4` |\n"
                     "| 3 | Store | db is read | `src/store/db.py:1` |\n\n## Data\n\n- the item id\n")
        out = self.loom("unravel", "check", "flow", "a-request-is-served", cwd=r)
        self.assertIn("'Browser' is not a Weave map Component", out)  # a note, not an error
        self.assertIn("3 steps across 3 Components", out)
        text = p.read_text()
        self.assertIn("sequenceDiagram", text)
        self.assertIn("a2->>a3: 3. db is read", text)

    def test_brief_lists_guides_for_owned_components(self):
        (self.repo / "src").mkdir()
        (self.repo / "src/login_form.py").write_text("")
        sh("git add -A && git commit -qm src", self.repo)
        self.write_map(self.repo, map_md([("Auth", "login", ["src/**"]), ("Docs", "", ["README.md"])]))
        self.loom("draft")
        (self.repo / ".orchestrator/unravel").mkdir(exist_ok=True)
        (self.repo / ".orchestrator/unravel/auth.md").write_text("# Component guide: Auth\n")
        self.plan_two()
        self.assertIn(".orchestrator/unravel/auth.md", self.loom("shuttle", "auth/01"))

    def test_weave_status_is_retired_and_unravel_is_self_contained(self):
        skills = LOOM.parent.parent.parent
        self.assertFalse((skills / "weave-status").exists())
        self.assertTrue((skills / "unravel/scripts/loom.py").exists())  # works when installed alone
        self.assertTrue((skills / "unravel/reference/unraveler.md").exists())
        skill = (skills / "unravel/SKILL.md").read_text()
        self.assertIn("weave map: stale", skill)  # the dashboard says "run /unravel to refresh"; the skill must offer it
        self.assertIn("progress: stale", skill)



class MendTests(LoomTestCase):
    fresh = MapTests.fresh
    write_map = MapTests.write_map

    def drawn(self, comps, edges=()) -> Path:
        r = self.fresh()
        self.write_map(r, map_md(comps, edges))
        self.loom("draft", cwd=r)
        sh("git add -A && git commit -qm map", r)
        return r

    def add(self, r: Path, files: dict, msg="more") -> None:
        for f, body in files.items():
            (r / f).parent.mkdir(parents=True, exist_ok=True)
            (r / f).write_text(body)
        sh(f"git add -A && git commit -qm '{msg}'", r)

    def map_of(self, r: Path) -> dict:
        return {c["name"]: c for c in D.parse((r / ".orchestrator/weave-map.md").read_text())["components"]}

    def test_extends_the_one_neighbour_and_adds_new_top_level_folder(self):
        r = self.drawn([("API", "routes", ["src/api/**", "src/store/**"]), ("Web", "ui", ["web/**", "README.md"])])
        self.add(r, {"src/payments/pay.py": "", "docs/README.md": "# Engineering docs\n\nMore.\n", "docs/adr/1.md": "x"})
        self.assertIn("STALE", self.loom("pattern", cwd=r))
        out = self.loom("mend", cwd=r)
        self.assertIn("extended API with `src/payments/**`", out)
        self.assertIn("added Component Docs for `docs/**` (Engineering docs)", out)
        self.assertNotIn("left for a model", out)
        m = self.map_of(r)
        self.assertIn("src/payments/**", m["API"]["paths"])
        self.assertEqual(m["Docs"]["purpose"], "Engineering docs")
        self.assertNotIn("STALE", self.loom("pattern", cwd=r))  # current after a mend
        self.assertIn("```mermaid", (r / ".orchestrator/weave-map.md").read_text())

    def test_ambiguous_and_undescribed_are_left_for_a_choice(self):
        r = self.drawn([("API", "routes", ["src/api/**"]), ("Store", "db", ["src/store/**"]), ("Web", "ui", ["web/**", "README.md"])])
        self.add(r, {"src/payments/pay.py": "", "tools/run.sh": "", "NOTES.txt": ""})
        out = self.loom("mend", cwd=r)
        self.assertIn("`src/payments/pay.py`: sits beside API, Store; needs a choice", out)
        self.assertIn("added Component Tools for `tools/**` (not described yet)", out)
        self.assertIn("Component Tools: not described yet", out)
        self.assertIn("`NOTES.txt`: a top-level file no Component covers", out)
        self.assertIn("one fast-tier pass costs about", out)

    def test_new_folder_respects_the_component_limit(self):
        comps = [("App", "", ["src/**", "web/**", "README.md"])] + [(f"P{i}", "", [f"p{i}/**"]) for i in range(11)]
        r = self.fresh()
        for i in range(11):
            (r / f"p{i}").mkdir()
            (r / f"p{i}/x.py").write_text("")
        sh("git add -A && git commit -qm p", r)
        self.write_map(r, map_md(comps))
        self.loom("draft", cwd=r)
        sh("git add -A && git commit -qm map", r)
        self.add(r, {"extra/a.py": ""})
        self.assertIn("map is at its 12-Component limit; needs grouping", self.loom("mend", cwd=r))

    def test_planned_to_built_deleted_paths_and_edges_from_imports(self):
        r = self.fresh()
        (r / "src/store/q.py").write_text("")
        sh("git add -A && git commit -qm q", r)
        self.write_map(r, "# Weave map: r\n\n## Components\n\n| Component | Purpose | Paths | Status | Also called |\n|---|---|---|---|---|\n"
                          "| API | routes | `src/api/**`, `old/**` | built | |\n| Store | db | `src/store/**` | built | |\n"
                          "| Web | ui | `web/**`, `README.md` | built | |\n| Push | fcm | `push/**`, `push-later/**` | planned | |\n\n"
                          "## Edges\n\n| From | To | Label |\n|---|---|---|\n| Web | API | HTTP |\n")
        (r / "old").mkdir()
        (r / "old/x.py").write_text("")
        sh("git add -A && git commit -qm old", r)
        self.loom("draft", cwd=r)
        sh("git add -A && git commit -qm map", r)
        sh("git rm -rq old", r)
        self.add(r, {"push/fcm.py": "", "src/api/more.py": "from src.store import q\nimport src.store.db\n"})
        out = self.loom("mend", cwd=r)
        self.assertIn("marked Push built (1 code files)", out)
        self.assertNotIn("from Push", out)  # a planned path that never existed is kept
        self.assertIn("dropped `old/**` from API", out)
        self.assertIn("added edge API → Store", out)
        self.assertNotIn("Web → API", out.split("added edge")[-1])  # existing edges stay as they are
        edges = D.parse((r / ".orchestrator/weave-map.md").read_text())["edges"]
        self.assertIn({"from": "Web", "to": "API", "label": "HTTP", "evidence": ""}, edges)  # never removed

    def test_progress_lines_are_refound_and_checkboxes_followed(self):
        r = self.drawn([("App", "", ["src/**", "web/**", "*.md"])])
        self.add(r, {"SESSIONS.md": "| S | Scope | Done |\n|---|---|---|\n| S1 | skeleton | ☑ |\n| S2 | schemas | ☐ |\n"})
        (r / ".orchestrator/PROGRESS.md").write_text(
            "# Progress: r\n\n## Milestones\n\n| Milestone | Status | Source | Note |\n|---|---|---|---|\n"
            "| S1 skeleton | done | `SESSIONS.md:3` | |\n| S2 schemas | next | `SESSIONS.md:4` | |\n")
        self.loom("draft", "--progress", cwd=r)
        sh("git add -A && git commit -qm progress", r)
        self.add(r, {"SESSIONS.md": "# Sessions\n\n| S | Scope | Done |\n|---|---|---|\n| S1 | skeleton | ☑ |\n| S2 | schemas | ☑ |\n"})
        out = self.loom("mend", cwd=r)
        self.assertIn("progress: S2 schemas: next → done, line 4 → 6", out)
        self.assertIn("progress: S1 skeleton: line 3 → 5", out)
        text = (r / ".orchestrator/PROGRESS.md").read_text()
        self.assertIn("| S2 schemas | done | `SESSIONS.md:6` |", text)
        self.assertNotIn("STALE", self.loom("pattern", cwd=r))

    def test_guide_lines_are_reanchored_or_left_untouched(self):
        r = self.drawn([("API", "", ["src/api/**"]), ("Store", "", ["src/store/**"]), ("Web", "", ["web/**", "README.md"])])
        self.add(r, {"src/api/routes.py": "from src.store import db\n\ndef handle(req):\n    return db\n"})
        (r / ".orchestrator/unravel").mkdir(parents=True, exist_ok=True)
        g = r / ".orchestrator/unravel/api.md"
        g.write_text(GUIDE_OK.replace("`src/api/routes.py:3`", "`src/api/routes.py:3`").replace("| Models | request types | `src/api/models.kt` |\n", "")
                     .replace("| Routes | Models | builds |\n", "").replace("- `tests/test_routes.py` covers `handle`.", "- No tests yet."))
        self.loom("unravel", "check", "guide", "API", cwd=r)
        sh("git add -A && git commit -qm guide", r)
        self.add(r, {"src/api/routes.py": "# moved down\n\nfrom src.store import db\n\ndef handle(req):\n    return db\n"})
        self.assertIn("out of date", self.loom("unravel", "stale", cwd=r))
        out = self.loom("mend", cwd=r)
        self.assertIn("`src/api/routes.py:3` → `src/api/routes.py:5`", out)
        self.assertIn("up to date", self.loom("unravel", "stale", cwd=r))
        self.add(r, {"src/api/routes.py": "# moved down\n\nfrom src.store import db\n\ndef handle(request, user):\n    return db\n"})
        before = g.read_text()
        out = self.loom("mend", cwd=r)
        self.assertIn("`src/api/routes.py:5`: the cited line changed", out)
        self.assertEqual(g.read_text(), before)  # untouched, still out of date, until a model reads it
        self.assertIn("out of date", self.loom("unravel", "stale", cwd=r))


OWNED_PLAIN_MODULES = (
    "loom.py", "status.py", "harness.py", "models.py", "runtime.py", "external.py",
    "areas.py", "weft.py", "migrate.py", "motif.py", "changes.py", "ply.py",
    "unravel.py", "mend.py", "draft.py",
)

# Short exception list for old command names in non-brief strings, with a reason for each.
ALLOWED_OLD_COMMANDS = {
    ("changes.py", "On the user's yes: loom treadle --add "): "tests/test_ask_once.py, which no Ticket on texts owns, expects this line word for word",
    ("areas.py", "`loom mend` writes this file."): "the head of a generated CHANGELOG.md, compared byte for byte, also by older versions",
}

# Short exception list for the seven old words in non-brief strings where the word is technical syntax, a file/key name, or a non-printed reference.
ALLOWED_OLD_WORDS = {
    ("loom.py", 'hosts = ["'): "TOML config key name in config.toml",
    ("loom.py", "{harness}"): "a hole in the config template, not a word",
    ("loom.py", "(the hub's own files, at "): "agent brief helper line",
    ("loom.py", 'ssh = "user@host"'): "SSH hostname placeholder, not a weave app",
    ("loom.py", "[harness."): "TOML config table name in config.toml",
    ("loom.py", "harness ="): "TOML config key name in config.toml migration",
    ("loom.py", "harnesses = "): "TOML config key name in [machine.*]",
    ("loom.py", ".harness.<name>]"): "TOML config table name in [machine.*]",
    ("loom.py", "old top-level `harness`"): "migration message naming the old config.toml key",
    ("loom.py", "old `harness` and [models.*]"): "migration message naming the old config.toml key",
    ("loom.py", "[harness.*]"): "TOML config table name in config.toml",
    ("loom.py", "\\s*harness\\s*="): "regex matching old config.toml key",
    ("loom.py", "brief/hub"): "internal brief folder path",
    ("loom.py", "**Harness:**"): "Ticket markdown field name parsed by loom",
    ("loom.py", "- Repo: hub"): "agent brief helper line",
    ("loom.py", "Weave state stays in the hub"): "agent brief helper line",
    ("loom.py", "- Harness: "): "agent brief helper line",
    ("loom.py", "if your Harness doesn't show"): "agent brief helper line",
    ("loom.py", "files of the Hub, which isn't on this computer"): "agent brief helper line",
    ("loom.py", "- Hub files your Ticket names:"): "agent brief helper line",
    ("status.py", "Host ports"): "Docker network host port column, not a weave app",
    ("runtime.py", "both publish host port "): "Docker network host port, not a weave app",
    ("harness.py", "usage: harness.py herdr-launch"): "script filename harness.py",
    ("draft.py", "  hub  (this folder)"): "repo identifier `hub` in workspace outline",
    ("draft.py", " (hub)"): "repo identifier `hub` in mermaid frame label",
    ("loom.py", "top-level `harness`"): "a comment naming the old config.toml key",
    ("areas.py", "(not in this repo or hub)"): "a line of a generated INDEX.md, compared byte for byte, also by older versions",
}

PLAIN_WORD_EXPLANATIONS = (
    ("agent", "the AI that does the work, such as Claude Code, Codex or Antigravity"),
    ("app", "the window you see agents work in, such as T3 Code, Orca or herdr"),
    ("group of repos", "one folder over several git repos that belong together"),
    ("autorun", "weave works through approved work with nobody there"),
    ("waiting for your review", "merged into the Feature branch already, and you can still reject it"),
    ("waiting for your answer", "stopped at a question only you can answer; the rest goes on"),
    ("plan limit", "what is left of your subscription until it resets"),
)


def _non_brief_strings(path: Path) -> list[tuple[int, str, str]]:
    """Every non-docstring string literal in `path` outside `brief`, `brief_lines`, and `*_brief`."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[tuple[int, str, str]] = []

    def is_brief(name: str) -> bool:
        return name in ("brief", "brief_lines") or name.endswith("_brief")

    def skip_doc(body):
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            return body[1:]
        return body

    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.stack: list[str] = []

        def visit_Module(self, node):
            for s in skip_doc(node.body):
                self.visit(s)

        def visit_ClassDef(self, node):
            for s in skip_doc(node.body):
                self.visit(s)

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            if not is_brief(node.name):
                for s in skip_doc(node.body):
                    self.visit(s)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Constant(self, node):
            if isinstance(node.value, str):
                out.append((node.lineno, ".".join(self.stack) or "<module>", node.value))

    Visitor().visit(tree)
    return out


class PlainWordsTests(LoomTestCase):
    def test_named_commands_exist(self):
        import names as NM

        scripts_dir = Path(L.__file__).resolve().parent
        renamed = {r.old.split()[0] for r in NM.TABLE if r.old and r.words and r.old.split()[0] != r.words.split()[0]}
        named = renamed | {r.words.split()[0] for r in NM.TABLE if r.words and r.layer != NM.CHAT}
        # `loom` before any command, also one whose own name stayed, such as `loom collect`; `weave` before a name that changed
        old_re = re.compile(rf"\bloom(?:\.py)?\s+(?:{'|'.join(sorted(named))})\b|\bweave\s+(?:{'|'.join(sorted(renamed))})\b")
        table_cmds = {r.words for r in NM.rows() if r.words and not r.option and r.layer != NM.CHAT}
        table_cmds |= {"unravel"}  # top-level prefix for unravel subcommands
        weave_cmd_re = re.compile(r"(?:`|→\s*|:\s*|&&\s*|\brun\s+)weave\s+([a-z][a-z0-9-]*(?:\s+[a-z][a-z0-9-]*){0,2})")
        prose_after_weave = {"was", "in", "can", "is", "has", "does", "may", "will", "won", "didn", "doesn", "uses", "plans", "knows", "ended", "snapshot"}

        bad_old: list[str] = []
        bad_new: list[str] = []
        for mod in OWNED_PLAIN_MODULES:
            for lineno, fn, text in _non_brief_strings(scripts_dir / mod):
                if mod == "loom.py" and text == L.HELP:      # never printed: v0.33's list of commands, which other tests read
                    continue
                if m := old_re.search(text):
                    if not any(f == mod and sub in text for (f, sub) in ALLOWED_OLD_COMMANDS):
                        bad_old.append(f"{mod}:{lineno} ({fn}): {m.group(0)!r} in {text[:120]!r}")
                for m in weave_cmd_re.finditer(text):
                    words = m.group(1).split()
                    if words[0] in prose_after_weave:
                        continue
                    matched = [w for n in (3, 2, 1) if len(words) >= n and (w := " ".join(words[:n])) in table_cmds]
                    if not matched:
                        bad_new.append(f"{mod}:{lineno} ({fn}): unknown `weave {m.group(1)}` in {text[:120]!r}")

        self.assertEqual(bad_old, [], "Old command names found outside brief functions:\n" + "\n".join(bad_old[:30]))
        self.assertEqual(bad_new, [], "Unknown `weave ...` commands found:\n" + "\n".join(bad_new[:30]))

    def test_texts_use_the_new_words(self):
        scripts_dir = Path(L.__file__).resolve().parent
        old_word_re = re.compile(r"\b(harness(?:es)?|host(?:s)?|hub(?:s)?|unattended\s+run(?:s)?|provisional|parked|allowance(?:s)?)\b", re.I)

        bad: list[str] = []
        for mod in OWNED_PLAIN_MODULES:
            for lineno, fn, text in _non_brief_strings(scripts_dir / mod):
                if mod == "loom.py" and text == L.HELP:      # never printed: v0.33's list of commands, which other tests read
                    continue
                if re.fullmatch(r"[\w.-]+", text):          # a key or a file's name; "host " is a piece of a sentence
                    continue
                if m := old_word_re.search(text):
                    rest = text           # only the excused words themselves are excused, not the whole string round them
                    for f, sub in ALLOWED_OLD_WORDS:
                        if f == mod:
                            rest = rest.replace(sub, " ")
                    for m in old_word_re.finditer(rest):
                        bad.append(f"{mod}:{lineno} ({fn}): {m.group(0)!r} in {rest[max(0, m.start() - 60):m.end() + 60]!r}")

        self.assertEqual(bad, [], "Old words found in printed strings:\n" + "\n".join(bad[:30]))

        # Live answer: `weave settings apps` mentions app and agent, and explains each once.
        self.env["WEAVE_HOSTS"] = "herdr"          # one app to list, installed or not
        out = self.loom("host")
        self.assertNotRegex(out, r"(?m)\b(Harness|Host)\b|^\s*(harness|host) ")
        self.assertEqual(out.count("the window you see agents work in, such as T3 Code, Orca or herdr"), 1, out)
        self.assertEqual(out.count("the AI that does the work, such as Claude Code, Codex or Antigravity"), 1, out)

        # Every one of the seven new words gets its short explanation once in a multi-line answer.
        for word, explanation in PLAIN_WORD_EXPLANATIONS:
            sample = f"First line with {word}.\nSecond line with {word} again."
            explained = L.explain_words(sample)
            self.assertEqual(explained.count(explanation), 1, f"{word}: {explained!r}")

    def test_every_answer_with_room_explains_its_new_words(self):
        def answer(loom, a):
            print("First line.\nan agent in an app")
            if a.fails:
                sys.exit(1)

        def said(cmd, fails=False, **more):
            out = io.StringIO()
            with mock.patch.dict(L.COMMANDS, {cmd: answer}), contextlib.redirect_stdout(out):
                try:
                    L.run_command(None, argparse.Namespace(cmd=cmd, fails=fails, **more))
                    self.assertFalse(fails)
                except SystemExit as exc:
                    self.assertEqual((fails, exc.code), (True, 1))
            return out.getvalue()

        meaning = dict(PLAIN_WORD_EXPLANATIONS)
        for cmd in ("pattern", "host", "warp", "frame", "braid", "workspace", "adopt", "tie", "rethread", "thread", "lead", "draft", "collect", "wait"):
            for fails in (False, True):          # a list of what is wrong is an answer too
                with self.subTest(cmd=cmd, fails=fails):
                    out = said(cmd, fails)
                    self.assertEqual((out.count(meaning["agent"]), out.count(meaning["app"])), (1, 1), out)
        self.assertNotIn(meaning["agent"], said("pattern", json=True))
        for brief in ("cited", "nodes"):         # these print what an agent reads as its brief
            self.assertNotIn(meaning["agent"], said("draft", **{brief: True}))

    def test_a_path_is_not_a_new_word(self):
        self.assertEqual(L.explain_words("changed:\n  app/routes.py, agents/x.md"), "changed:\n  app/routes.py, agents/x.md")


if __name__ == "__main__":
    unittest.main()
