"""Workspace mode (v0.9): one hub repo holds weave state for child repos. Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import quick
from quick import RUN_LOOM, isolated_path, sh, slash, system

LOOM = Path(__file__).resolve().parent.parent / "skills" / "weave" / "scripts" / "loom.py"


def git_init(d: Path, files: dict[str, str], branch: str = "main") -> None:
    d.mkdir(parents=True, exist_ok=True)
    for rel, body in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(body)
    sh(f"git init -q -b {branch} && git config user.email t@t && git config user.name t "
       "&& git add -A && git commit -qm init", d)


def commit(d: Path, path: str, body: str, msg: str) -> None:
    (d / path).parent.mkdir(parents=True, exist_ok=True)
    (d / path).write_text(body)
    sh(f"git add -A && git commit -qm '{msg}'", d)


TICKET = """\
# {num}: {title}

**What to build:** {title}.

**Repo:** {repo}

**Blocked by:** {blocked}

**Status:** ready-for-agent

**Type:** code

**Owns:** {owns}

**Size:** S

**Risk:** low

**Tier:** standard

**Verify:**
- `{verify}`

- [ ] {title} works

## Test contract

- `test_{slug}`: asserts {title} works.
"""

MAP = """\
# Weave map: hub

The hub plans; the infra repo runs the stacks.

## Components

| Component | Purpose | Paths | Status | Also called |
|---|---|---|---|---|
| Hub | manager notes | `CLAUDE.md`, `hub/**`, `docs/**`, `.gitignore` | built | |
| Plan | strategy docs and scripts | `northwind-plan/**` | built | strategy |
| Edge | the edge stack | `northwind-infra/stacks/**` | built | proxy |
| Infra docs | how infra runs | `northwind-infra/README.md`, `northwind-infra/CLAUDE.md` | built | |

## Edges

| From | To | Label |
|---|---|---|
| Plan | Edge | deploys |
"""


GUIDE = """\
# Component guide: Edge

<!-- weave:guide commit=none level=guide -->

## Purpose

Runs the edge proxy.

## Inside

| Part | Purpose | Files |
|---|---|---|
| compose | the stack | `northwind-infra/stacks/edge/compose.yml` |

## How a call moves through it

1. A request reaches the proxy (`northwind-infra/stacks/edge/compose.yml:1`)

## Talks to

| Component | Direction | Mechanism |
|---|---|---|
| Plan | in | deploys |
"""


class WorkspaceCase(unittest.TestCase):
    """A hub folder (its own git repo) holding two child repos it gitignores, like the Northwind layout."""
    kind = ""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.hub = self.base / "hub"
        self.plan = self.hub / "northwind-plan"
        self.infra = self.hub / "northwind-infra"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("WEAVE_", "CLAUDECODE", "CODEX_", "CURSOR_", "GROK_", "ANTIGRAVITY_", "PI_"))}
        self.env["XDG_CACHE_HOME"] = str(self.base / "cache")
        self.env.update(isolated_path(self.base), WEAVE_HOSTS="", WEAVE_MODELS_OFFLINE="1", CODEX_HOME=str(self.base / "codex-home"))
        quick.copy_of(self.hub, self.first_hub, self.kind)

    def first_hub(self, hub: Path) -> None:
        """The three repos, then a real `loom warp`; nothing in them holds an absolute path, so a copy is the same hub."""
        plan, infra = hub / "northwind-plan", hub / "northwind-infra"
        git_init(plan, {"README.md": "# plan\n", "docs/strategy.md": "# Strategy\n", "CLAUDE.md": "plan rules\n"})
        sh("git remote add origin git@github.com:acme/northwind-plan.git", plan)
        git_init(infra, {"README.md": "# infra\n", "stacks/edge/compose.yml": "services: {}\n",
                              "CLAUDE.md": "infra rules\n"})
        sh("git remote add origin git@github.com:acme/northwind-infra.git", infra)
        git_init(hub, {".gitignore": "/northwind-plan/\n/northwind-infra/\n", "CLAUDE.md": "manager\n",
                            "hub/status.sh": "echo ok\n"})
        self.warp_hub(hub)

    def warp_hub(self, hub: Path) -> None:
        """A Hub from before v0.27: these tests show that one works as it always did."""
        self.loom("warp", cwd=hub)
        quick.one_record(hub, plan="northwind-plan", infra="northwind-infra")
        self.loom("warp", cwd=hub)

    def tearDown(self):
        self.tmp.cleanup()

    def loom(self, *args, role="orchestrator", agent=None, cwd=None, ok=True, stdin=None, env=None):
        e = dict(self.env, WEAVE_ROLE=role, WEAVE_AGENT=agent or role, **(env or {}))
        r = subprocess.run([sys.executable, str(RUN_LOOM), *args], cwd=cwd or self.hub, env=e,
                           capture_output=True, encoding="utf-8", input=stdin)
        if ok and r.returncode != 0:
            self.fail(f"loom {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
        if not ok and r.returncode == 0:
            self.fail(f"loom {' '.join(args)} unexpectedly succeeded:\n{r.stdout}")
        return r.stdout + r.stderr

    def ticket(self, feature, num, title, repo, owns, verify, blocked="None (can start immediately)"):
        d = self.hub / ".orchestrator" / "features" / feature / "issues"
        d.mkdir(parents=True, exist_ok=True)
        slug = title.lower().replace(" ", "_")
        p = d / f"{num:02d}-{slug}.md"
        p.write_text(TICKET.format(num=f"{num:02d}", title=title, repo=repo, blocked=blocked, owns=owns,
                                   verify=verify, slug=slug))
        return p

    def state(self) -> dict:
        return json.loads((self.hub / ".orchestrator" / "STATE.json").read_text())

    def config(self) -> str:
        return (self.hub / ".orchestrator" / "config.toml").read_text()

    def set_config(self, old, new):
        p = self.hub / ".orchestrator" / "config.toml"
        self.assertIn(old, p.read_text())
        p.write_text(p.read_text().replace(old, new))

    def write_map(self, text=MAP):
        (self.hub / ".orchestrator" / "weave-map.md").write_text(text)

    def assert_child_clean(self, child: Path):
        self.assertFalse((child / ".orchestrator").exists())
        self.assertFalse((child / "AGENTS.md").exists())
        self.assertFalse((child / "docs" / "agents").exists())
        self.assertNotIn("weave", (child / "CLAUDE.md").read_text())
        self.assertEqual(sh("git status --porcelain", child), "")


class WarpTests(WorkspaceCase):
    def test_warp_writes_only_to_the_hub_and_fills_per_child_settings(self):
        cfg = self.config()
        self.assertIn("[workspace]", cfg)
        self.assertIn('"plan" = "northwind-plan"', cfg)
        self.assertIn("[workspace.infra]", cfg)
        self.assertIn('base = "main"', cfg.split("[workspace.infra]")[1])
        for child in (self.plan, self.infra):
            self.assert_child_clean(child)
        self.assertIn("<!-- weave:start -->", (self.hub / "CLAUDE.md").read_text())
        self.assertIn("northwind-infra", (self.hub / "CLAUDE.md").read_text())  # the block names the children
        gi = (self.hub / ".gitignore").read_text()
        self.assertIn("/northwind-plan.weave/", gi)  # worktree folders inside the hub stay out of its git
        self.loom("warp")  # idempotent
        self.assertEqual(self.config().count("[workspace.infra]"), 1)
        self.assertEqual((self.hub / ".gitignore").read_text().count("/northwind-plan.weave/"), 1)

    def test_bad_children_are_refused(self):
        self.assertIn("missing", self.loom("warp", "--repo", "web=nope", ok=False))
        self.assertNotIn("nope", self.config())  # refused before anything was written
        self.set_config('"infra" = "northwind-infra"', '"infra" = "northwind-infra", "nope" = "missing"')
        self.assertIn("missing", self.loom("pattern", ok=False))
        self.set_config(', "nope" = "missing"', ', "out" = "../elsewhere"')
        self.assertIn("inside the group's folder", self.loom("pattern", ok=False))
        self.set_config(', "out" = "../elsewhere"', ', "hub" = "northwind-plan"')
        self.assertIn("reserved", self.loom("pattern", ok=False))

    def test_loom_finds_the_hub_from_inside_a_child(self):
        out = self.loom("pattern", cwd=self.infra)
        self.assertIn("workspace", out)
        self.assertIn("infra", out)


class OldHarnessLineTests(WorkspaceCase):
    """A Hub whose config.toml is from before v0.13: `harness` is one name, and models are in [models.*]."""

    OLD = """\
autonomy = "supervised"
harness = "auto"

[run]
concurrency = 3

[models.claude-code]
deep = "opus"
standard = "sonnet"
fast = "haiku"

[models.codex]
standard = "sol"

# this repo is a hub: weave runs here
[workspace]
repos = { "plan" = "northwind-plan", "infra" = "northwind-infra" }

[workspace.infra]
base = "main"
"""

    def test_a_hub_works_with_the_old_line_and_rethread_moves_it(self):
        p = self.hub / ".orchestrator" / "config.toml"
        self.env["CLAUDECODE"] = "1"
        self.ticket("ops", 1, "Edge stack", "infra", "northwind-infra/stacks/**", "true")
        for name in ("auto", "codex"):
            with self.subTest(name):
                p.write_text(self.OLD.replace('"auto"', f'"{name}"'))
                home = "claude-code" if name == "auto" else name
                for args in (("pattern",), ("warp",), ("pattern",)):
                    out = self.loom(*args)
                    self.assertNotIn("not rebuilt", out)
                self.assertIn(f"weave · {home} (", out)
                before = tomllib.loads(self.config())
                self.loom("rethread")
                text = self.config()
                cfg = tomllib.loads(text)
                self.assertEqual(cfg["workspace"], before["workspace"])
                self.assertEqual(cfg["run"]["home"], name)
                self.assertEqual(cfg["harness"]["claude-code"]["models"]["deep"], "opus")
                self.assertIn("\n# this repo is a hub: weave runs here\n[workspace]\n", text)
                self.loom("rethread")
                self.assertEqual(self.config(), text)
                self.assertIn(f"weave · {home} (", self.loom("pattern"))


class MapTests(WorkspaceCase):
    def test_outline_and_map_span_every_child(self):
        out = self.loom("draft", "--outline")
        self.assertIn("northwind-infra/  3", out)
        self.assertIn("  stacks/  1", out)
        self.assertIn("northwind-infra/README.md", out)
        self.assertIn("## Repos", out)
        self.assertNotIn(".weave", out)
        self.write_map()
        out = self.loom("draft")
        self.assertIn("4 Components, 1 edges", out)
        self.assertNotIn("belong to no Component", out)
        text = (self.hub / ".orchestrator/weave-map.md").read_text()
        self.assertRegex(text, r"commit=hub@[0-9a-f]{7,}\+plan@[0-9a-f]{7,}\+infra@[0-9a-f]{7,} ")
        s = self.loom("pattern", "--json")
        comps = {c["name"]: c for c in json.loads(s)["map"]["components"]}
        self.assertEqual(comps["Edge"]["files"], 1)
        self.assertEqual(comps["Plan"]["files"], 3)
        self.assertNotIn("STALE", self.loom("pattern"))

    def test_drift_and_mend_follow_each_child(self):
        self.write_map()
        self.loom("draft")
        commit(self.infra, "backups/run.sh", "echo backup\n", "add backups")
        out = self.loom("pattern")
        self.assertIn("STALE", out)
        self.assertIn("northwind-infra/backups", out)
        out = self.loom("mend")
        self.assertIn("added Component Backups for `northwind-infra/backups/**`", out)
        self.assertNotIn("STALE", self.loom("pattern"))
        commit(self.plan, "docs/roadmap.md", "# Roadmap\n", "roadmap")  # covered by Plan: not stale
        self.assertNotIn("STALE", self.loom("pattern"))

    def test_unravel_glance_estimate_and_stale_across_children(self):
        self.write_map()
        self.loom("draft")
        out = self.loom("unravel", "glance", "Edge")
        self.assertIn("northwind-infra/stacks/edge/compose.yml", out)
        self.assertIn("estimate", self.loom("unravel", "estimate", "all"))
        self.loom("unravel", "new", "guide", "Edge")
        (self.hub / ".orchestrator/unravel/edge.md").write_text(GUIDE)
        self.assertIn("1 parts, 1 steps", self.loom("unravel", "check", "guide", "Edge"))
        self.assertIn("cites=northwind-infra/stacks/edge/compose.yml",
                      (self.hub / ".orchestrator/unravel/edge.md").read_text())
        self.assertIn("up to date", self.loom("unravel", "stale"))
        commit(self.infra, "stacks/edge/compose.yml", "services: {proxy: {}}\n", "edge change")
        self.assertIn("changed since it was written: northwind-infra/stacks/edge/compose.yml",
                      self.loom("unravel", "stale"))

    def test_plan_items_link_by_commits_in_a_child(self):
        self.write_map()
        self.loom("draft")
        commit(self.infra, "stacks/edge/tls.yml", "tls: on\n", "D4: edge TLS")
        (self.hub / ".orchestrator/PROGRESS.md").write_text(
            "# Progress: hub\n\n## Milestones\n\n| Milestone | Status | Source | Note |\n|---|---|---|---|\n"
            "| D4 edge TLS | done | `northwind-plan/docs/strategy.md:1` | |\n")
        self.loom("draft", "--progress")
        st = json.loads(self.loom("pattern", "--json"))
        comps = {c["name"]: c for c in st["map"]["components"]}
        self.assertEqual([(i["id"], i["how"]) for i in comps["Edge"]["plan_items"]], [("progress: D4 edge TLS", "commit")])
        self.assertFalse(st["progress"]["drift"]["stale"])
        commit(self.plan, "docs/strategy.md", "# Strategy v2\n", "strategy")
        self.assertTrue(json.loads(self.loom("pattern", "--json"))["progress"]["drift"]["stale"])


class ThreadTests(WorkspaceCase):
    def test_repo_is_required_and_owns_stays_in_one_repo(self):
        self.ticket("ops", 1, "No repo", "", "northwind-infra/stacks/**", "true")
        self.ticket("ops", 2, "Two repos", "infra", "northwind-infra/stacks/**, northwind-plan/docs/**", "true")
        self.ticket("ops", 3, "Wrong folder", "infra", "stacks/**", "true")
        self.ticket("ops", 4, "Unknown repo", "web", "northwind-infra/stacks/**", "true")
        self.ticket("ops", 5, "Fine", "infra", "northwind-infra/stacks/**", "true")
        out = self.loom("thread", "ops", ok=False)
        self.assertIn("ops/01: Repo is required", out)
        self.assertIn("ops/02: Owns spans two repos (infra, plan)", out)
        self.assertIn("ops/03: Owns `stacks/**` is not under northwind-infra/", out)
        self.assertIn("ops/04: Repo 'web' is not a declared repo", out)
        self.assertNotIn("ops/05", out)

    def test_single_repo_mode_rejects_a_repo_field(self):
        solo = self.base / "solo"
        git_init(solo, {"README.md": "hi\n"})
        self.loom("warp", cwd=solo)
        d = solo / ".orchestrator/features/x/issues"
        d.mkdir(parents=True)
        (d / "01-a.md").write_text(TICKET.format(num="01", title="A", repo="infra", blocked="None", owns="src/**",
                                                 verify="true", slug="a"))
        self.assertIn("no [workspace]", self.loom("thread", "x", cwd=solo, ok=False))


class FeatureEndToEndTests(WorkspaceCase):
    """One Feature across both children: thread → dispatch → verify → integrate, each in its own repo."""

    def setUp(self):
        super().setUp()
        self.set_config('[workspace.infra]\nbase = "main"', '[workspace.infra]\nbase = "prod"')
        sh("git checkout -q -b prod && echo prod > PROD && git add -A && git commit -qm prod && git checkout -q main",
           self.infra)
        head, infra = self.config().split("[workspace.infra]")
        (self.hub / ".orchestrator/config.toml").write_text(
            head + "[workspace.infra]" + infra.replace("suite = []", 'suite = ["test -f PROD"]', 1))
        self.ticket("audit", 1, "Intake doc", "plan", "northwind-plan/docs/intake.md, northwind-plan/tests/**",
                    "test -f docs/intake.md")
        self.ticket("audit", 2, "Intake stack", "infra", "northwind-infra/stacks/intake/**, northwind-infra/tests/**",
                    "test -f stacks/intake/compose.yml", blocked="01")
        self.ticket("audit", 3, "Hub status", "hub", "hub/**", "test -f hub/intake.sh")

    def work(self, tid: str, wt: Path, files: dict[str, str], via_brief: str | None = None):
        """A v0.15 worker in a child repo's worktree: commits and writes its note there; the hub collects it."""
        if via_brief:
            self.assertIn(f"{slash(wt)}/.weave/handover.md", via_brief)
            self.assertNotIn("WEAVE_ROOT", via_brief)
        for rel, body in files.items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_text(body)
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("DONE\n\n## Summary\nDone.")
        self.assertIn(f"{tid} is done", self.loom("collect", tid))

    def test_feature_runs_end_to_end_in_each_child(self):
        self.loom("thread", "audit", "--approve")
        brief = self.loom("shuttle", "audit/01")
        wt1 = self.hub / "northwind-plan.weave" / "audit-01"
        self.assertIn(f"Worktree (work only here): {slash(wt1)}", brief)
        self.assertIn("Repo: plan", brief)
        self.assertIn("CLAUDE.md", brief)  # the child's own rules apply
        self.assertTrue(wt1.exists())
        self.assertIn("weave/audit", sh("git branch", self.plan))
        self.assertNotIn("weave/audit", sh("git branch", self.hub))
        self.work("audit/01", wt1, {"docs/intake.md": "# Intake\n", "tests/test_intake.sh": "test -f docs/intake.md\n"},
                  via_brief=brief)
        out = self.loom("inspect", "audit/01")
        self.assertIn("✓ can fail", out)
        self.assertIn("needs Reviewer", out)
        self.assertIn(f"git -C {system.quote(wt1)}", self.loom("inspect", "audit/01", "--brief"))
        self.loom("inspect", "audit/01", "--review", "pass")
        self.assertIn("INTEGRATED into weave/audit", self.loom("bind", "audit/01"))
        self.assertIn("docs/intake.md", sh("git ls-tree -r --name-only weave/audit", self.plan))
        self.assertFalse(wt1.exists())

        st = self.state()
        self.assertEqual(st["tickets"]["audit/02"]["state"], "READY")
        self.assertEqual(st["tickets"]["audit/02"]["repo"], "infra")
        self.loom("shuttle", "audit/02")
        wt2 = self.hub / "northwind-infra.weave" / "audit-02"
        self.assertIn("PROD", sh("git ls-files", wt2))  # branched from infra's own base, prod
        self.work("audit/02", wt2, {"stacks/intake/compose.yml": "services: {}\n", "tests/intake.sh": "true\n",
                                    "README.md": "# infra, touched outside Owns\n"})
        out = self.loom("inspect", "audit/02")
        self.assertIn("outside Owns: northwind-infra/README.md", out)
        self.loom("darn", "audit/02", "--note", "-", stdin="Leave the README alone.")
        self.loom("shuttle", "audit/02")
        agent = "implementer-audit/02"
        self.loom("pick", "audit/02", role="implementer", agent=agent, cwd=wt2)  # finds the hub on its own
        sh("git checkout prod -- README.md && git commit -qam revert", wt2)
        self.loom("splice", "audit/02", "--note", "-", "--done", role="implementer", agent=agent, cwd=wt2, stdin="ok")
        self.assertIn("needs Reviewer", self.loom("inspect", "audit/02"))
        self.loom("inspect", "audit/02", "--review", "pass")
        self.loom("bind", "audit/02")  # runs infra's suite (test -f PROD) in infra's integration worktree
        self.assertIn("stacks/intake/compose.yml", sh("git ls-tree -r --name-only weave/audit", self.infra))
        self.assertNotIn("intake.md", sh("git ls-tree -r --name-only weave/audit", self.infra))

        self.loom("shuttle", "audit/03")
        wt3 = self.hub.parent / "hub.weave" / "audit-03"
        self.work("audit/03", wt3, {"hub/intake.sh": "echo intake\n", "hub/tests/t.sh": "true\n"})
        self.loom("inspect", "audit/03")
        self.loom("inspect", "audit/03", "--review", "pass")
        self.loom("bind", "audit/03")
        self.assertIn("hub/intake.sh", sh("git ls-tree -r --name-only weave/audit", self.hub))

        st = self.state()
        self.assertTrue(all(t["state"] == "INTEGRATED" for t in st["tickets"].values()))
        f = st["features"][0]
        self.assertEqual(sorted(f["repos"]), ["hub", "infra", "plan"])
        nxt = "\n".join(st["next"])
        self.assertIn("open a PR in infra (git@github.com:acme/northwind-infra.git): weave/audit → prod", nxt)
        self.assertIn("open a PR in plan (git@github.com:acme/northwind-plan.git): weave/audit → main", nxt)
        for child in (self.plan, self.infra):
            self.assert_child_clean(child)
        js = (self.hub / ".orchestrator/state.js").read_text()
        self.assertIn('"repo": "infra"', js)

    def test_frontier_runs_different_repos_side_by_side(self):
        self.ticket("audit", 2, "Intake stack", "infra", "northwind-infra/stacks/intake/**", "true")  # unblocked
        self.loom("thread", "audit", "--approve")
        front = self.loom("shuttle", "--frontier")
        self.assertIn("audit/01", front)
        self.assertIn("audit/02", front)

    def test_feature_proofs_rerun_in_each_repo(self):
        p = self.ticket("audit", 1, "Intake doc", "plan", "northwind-plan/docs/intake.md, northwind-plan/tests/**",
                        "test -f docs/intake.md")
        p.write_text(p.read_text().replace("**Tier:** standard",
                                           "**Tier:** standard\n\n**Proof:**\n- `sh tests/proof.sh`"))
        for n in (2, 3):
            next((self.hub / ".orchestrator/features/audit/issues").glob(f"0{n}-*")).unlink()
        self.loom("thread", "audit", "--approve")
        self.loom("shuttle", "audit/01")
        wt1 = self.hub / "northwind-plan.weave" / "audit-01"
        self.work("audit/01", wt1, {"docs/intake.md": "x\n", "tests/test_intake.sh": "test -f docs/intake.md\n"})
        self.loom("inspect", "audit/01")
        brief = self.loom("inspect", "audit/01", "--proof", "--brief")
        self.assertIn(f"{slash(wt1)}/.weave/proof.md", brief)
        (wt1 / "tests/proof.sh").write_text("test -f docs/intake.md\n")
        sh("git add -A && git commit -qm proof", wt1)
        (wt1 / ".weave/proof.md").write_text("sh tests/proof.sh: 0\n\nPROOF: pass")
        self.assertIn("needs Reviewer", self.loom("collect", "audit/01"))
        self.loom("inspect", "audit/01", "--review", "pass")
        self.loom("bind", "audit/01")
        out = self.loom("inspect", "--feature", "audit")
        self.assertIn("✓ audit/01: sh tests/proof.sh", out)
        self.assertIn("plan@", out)
        self.assertIn("open a PR in plan", self.loom("pattern"))


class AdoptTests(WorkspaceCase):
    """A child warped on its own before workspace mode moves its weave state into the hub."""

    def setUp(self):
        super().setUp()
        solo = {"WEAVE_ROOT": str(self.plan)}  # the old way: the child warped on its own, weave files inside it
        self.loom("warp", cwd=self.plan, env=solo)
        orch = self.plan / ".orchestrator"
        (orch / "weave-map.md").write_text(MAP.replace("northwind-plan/", "").split("## Components")[0] +
                                           "## Components\n\n| Component | Purpose | Paths | Status | Also called |\n"
                                           "|---|---|---|---|---|\n| Strategy | docs | `docs/**` | built | |\n\n"
                                           "## Edges\n\n| From | To | Label |\n|---|---|---|\n")
        (orch / "PROGRESS.md").write_text("# Progress: plan\n\n## Milestones\n\n| Milestone | Status | Source | Note |\n"
                                          "|---|---|---|---|\n| Strategy | done | `docs/strategy.md:1` | |\n")
        d = orch / "features" / "northwind-order-intake" / "issues"
        d.mkdir(parents=True)
        (d / "01-intake.md").write_text(TICKET.format(num="01", title="Intake", repo="x", blocked="None",
                                                      owns="docs/intake.md, tests/**", verify="true", slug="intake")
                                        .replace("**Repo:** x\n\n", ""))
        (orch / "features" / "northwind-order-intake" / "spec.md").write_text("# Order intake\n")
        self.loom("thread", "northwind-order-intake", cwd=self.plan, env=solo)
        sh("git add -A && git commit -qm 'weave state'", self.plan)

    def test_adopt_moves_state_into_the_hub(self):
        out = self.loom("adopt", "plan")
        self.assertIn("northwind-order-intake", out)
        t = (self.hub / ".orchestrator/features/northwind-order-intake/issues/01-intake.md").read_text()
        self.assertIn("**Repo:** plan", t)
        self.assertIn("**Owns:** northwind-plan/docs/intake.md, northwind-plan/tests/**", t)
        self.assertIn("`northwind-plan/docs/**`", (self.hub / ".orchestrator/weave-map.md").read_text())
        self.assertIn("`northwind-plan/docs/strategy.md:1`", (self.hub / ".orchestrator/PROGRESS.md").read_text())
        self.assertIn("northwind-order-intake", self.loom("pattern"))
        self.loom("thread", "northwind-order-intake")  # valid in the hub as it stands
        self.loom("draft")  # the adopted map validates against the workspace's files
        self.assertTrue((self.plan / ".orchestrator").exists())  # without --clean the child is left alone
        self.loom("adopt", "plan", ok=False)  # a second adopt would duplicate the Feature

    def test_adopt_brings_the_task_list_along(self):
        self.loom("creel", "--add", "The Hub's own")
        self.loom("creel", "--add", "The repo's own", "--asked", cwd=self.plan, env={"WEAVE_ROOT": str(self.plan)})
        self.assertIn("Task list: 1 task added", self.loom("adopt", "plan", "--clean"))
        got = [(r["id"], r["text"]) for r in json.loads(self.loom("creel", "--json"))["tasks"] if r["kind"] == "task"]
        self.assertEqual(sorted(i for i, _ in got), ["T1", "T2"])
        self.assertEqual({t for _, t in got}, {"The Hub's own", "The repo's own"})

    def test_adopt_merges_into_an_existing_hub_map_and_clean_strips_the_child(self):
        self.write_map(MAP.replace("| Plan | strategy docs and scripts | `northwind-plan/**` | built | strategy |\n", ""))
        self.loom("adopt", "plan", "--clean")
        m = (self.hub / ".orchestrator/weave-map.md").read_text()
        self.assertIn("| Edge |", m)
        self.assertIn("| Strategy | docs | `northwind-plan/docs/**`", m)
        self.assertFalse((self.plan / ".orchestrator").exists())
        self.assertFalse((self.plan / "docs/agents").exists())
        self.assertNotIn("weave:start", (self.plan / "CLAUDE.md").read_text())
        self.assertIn("plan rules", (self.plan / "CLAUDE.md").read_text())
        self.assertIn("D .orchestrator/weave-map.md", sh("git status --porcelain", self.plan))  # left to commit


if __name__ == "__main__":
    unittest.main()
