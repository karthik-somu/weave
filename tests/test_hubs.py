"""A Hub whose repos each keep their own record (v0.27, ADR-0035). Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import quick  # first: it decides where compiled files go
from quick import bin_of, fake_bin, shell_path, system
from test_workspace import MAP, WorkspaceCase, commit, git_init, sh

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "weave" / "scripts"))
import hubs  # noqa: E402
import loom as L  # noqa: E402
import spool_far as F  # noqa: E402
import workspace  # noqa: E402

TICKET = """\
# {num}: {title}

**What to build:** {title}.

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


class HubCase(WorkspaceCase):
    """The same three repos, warped by v0.27: `plan` and `infra` get records of their own."""
    kind = "own"

    def setUp(self):
        super().setUp()
        for k in [k for k in self.env if k in hubs.SESSION_VARS or k == "CLAUDE_PID"]:
            del self.env[k]

    def first_hub(self, hub: Path) -> None:
        for name, files in (("northwind-plan", {"README.md": "# plan\n", "docs/strategy.md": "# Strategy\n", "CLAUDE.md": "plan rules\n"}),
                            ("northwind-infra", {"README.md": "# infra\n", "stacks/edge/compose.yml": "services: {}\n", "CLAUDE.md": "infra rules\n"})):
            git_init(hub / name, files)
        git_init(hub, {".gitignore": "/northwind-plan/\n/northwind-infra/\n", "CLAUDE.md": "manager\n", "hub/status.sh": "echo ok\n"})
        self.warp_hub(hub)

    def warp_hub(self, hub: Path) -> None:
        self.loom("warp", "--repo", "plan=northwind-plan", "--repo", "infra=northwind-infra", cwd=hub)
        for d in (hub / "northwind-plan", hub / "northwind-infra", hub):
            sh("git add -A && git commit -qm weave", d)

    def put(self, where: Path, feature, num, title, owns, verify="true", blocked="None (can start immediately)"):
        d = where / ".orchestrator/features" / feature / "issues"
        d.mkdir(parents=True, exist_ok=True)
        slug = title.lower().replace(" ", "_")
        p = d / f"{num:02d}-{slug}.md"
        p.write_text(TICKET.format(num=f"{num:02d}", title=title, blocked=blocked, owns=owns, verify=verify, slug=slug))
        return p

    def plan_in(self, where: Path, feature, title, owns, **kw):
        p = self.put(where, feature, 1, title, owns, **kw)
        self.loom("thread", feature, "--approve", cwd=where)
        return p

    def do(self, where: Path, tid: str, files: dict[str, str]) -> None:
        """One Ticket from start to bound, as its Implementer and Reviewer would."""
        self.loom("shuttle", tid, cwd=where)
        wt = self.hub / f"{where.name}.weave" / tid.replace("/", "-")
        for rel, body in files.items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_text(body)
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("DONE\n\n## Summary\nDone.")
        self.loom("collect", tid, cwd=where)
        self.loom("inspect", tid, cwd=where)
        self.loom("inspect", tid, "--review", "pass", cwd=where)
        self.loom("bind", tid, cwd=where)

    def child_state(self, child: Path) -> dict:
        return json.loads((child / ".orchestrator/STATE.json").read_text())

    def cfg(self, repo: Path) -> dict:
        return tomllib.loads((repo / ".orchestrator/config.toml").read_text())


class WarpTests(HubCase):
    def test_each_repo_gets_a_record_of_its_own(self):
        self.assertEqual(self.cfg(self.hub)["workspace"]["records"], "own")
        for child in (self.plan, self.infra):
            self.assertEqual(self.cfg(child)["settings"], "hub")
            self.assertEqual(self.cfg(child)["git"]["base"], "main")
            self.assertTrue((child / ".orchestrator/events.jsonl").exists())
            self.assertIn("<!-- weave:start -->", (child / "CLAUDE.md").read_text())
            self.assertIn(".orchestrator/config.toml", sh("git ls-files", child))   # committed by default
        self.assertNotIn("[workspace.plan]", self.config())
        before = {c: (c / ".orchestrator/config.toml").read_text() for c in (self.hub, self.plan, self.infra)}
        self.loom("warp")
        self.assertEqual(before, {c: (c / ".orchestrator/config.toml").read_text() for c in before})
        for c in before:
            self.assertEqual(sh("git status --porcelain", c).replace(" M .orchestrator/events.jsonl\n", ""), "", c)

    def test_a_repo_under_a_hub_with_the_old_harness_line(self):
        """Before v0.13 `harness` was one name; the Hub's settings reach its repos, that line too."""
        hub, child = self.hub / ".orchestrator/config.toml", self.infra / ".orchestrator/config.toml"
        c = self.cfg(self.hub)
        repos = ", ".join(f'"{k}" = "{v}"' for k, v in c["workspace"]["repos"].items())
        hub.write_text('harness = "codex"\n\n[models.codex]\nstandard = "sol"\n\n'
                       f'[workspace]\nrecords = "own"\nrepos = {{ {repos} }}\n')
        before = child.read_text()
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.assertIn("weave · codex (", self.loom("pattern", cwd=self.infra))
        self.assertNotIn("not rebuilt", self.loom("rethread", cwd=self.infra))
        self.assertEqual(child.read_text(), before)
        self.loom("rethread")
        self.assertEqual(self.cfg(self.hub)["run"]["home"], "codex")
        self.assertIn("weave · codex (", self.loom("pattern", cwd=self.infra))

    def test_a_command_in_a_repo_uses_that_repos_record(self):
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.assertIn("edge/01", self.child_state(self.infra)["tickets"])
        self.assertEqual(self.state()["tickets"], {})
        self.assertNotIn("records", self.state())     # other repos' status is never kept
        self.assertNotIn("hub_tasks", self.state())
        out = self.loom("pattern", cwd=self.infra)
        self.assertIn("part of the group of repos hub", out)
        out = self.loom("pattern")
        self.assertIn("1 Feature, 0 of 1 Tickets integrated", out)
        self.assertIn("infra: 1 Ticket can go on", out)

    def test_a_repo_with_no_record_yet_says_what_to_do(self):
        web = self.hub / "web"
        git_init(web, {"a.txt": "a\n"})
        self.set_config('"infra" = "northwind-infra"', '"infra" = "northwind-infra", "web" = "web"')
        self.assertIn("run `weave settings project` in the folder over its group of repos", self.loom("pattern", cwd=web, ok=False))
        self.assertIn("record: web has none yet", self.loom("pattern"))
        self.assertIn("web: new record", self.loom("warp"))
        self.loom("pattern", cwd=web)

    def test_a_base_that_is_not_the_usual_branch_is_named(self):
        sh("rm -rf .orchestrator", self.infra)
        self.assertNotIn("base branch is set to", self.loom("warp"))
        sh("rm -rf .orchestrator && git checkout -q -b wip", self.infra)
        self.assertIn("infra's base branch is set to 'wip'", self.loom("warp"))

    def test_a_repo_that_is_not_cloned_does_not_stop_the_others(self):
        self.set_config('"infra" = "northwind-infra"', '"infra" = "northwind-infra", "web" = "web"')
        self.assertIn("not in this clone: web (web)", self.loom("pattern"))
        self.loom("pattern", cwd=self.infra)

    def test_a_repo_that_had_its_own_record_keeps_it(self):
        web = self.hub / "web"
        git_init(web, {"a.txt": "a\n"})
        self.loom("warp", cwd=web, env={"WEAVE_ROOT": str(web)})
        before = (web / ".orchestrator/config.toml").read_text()
        self.loom("warp", "--repo", "web=web")
        self.assertEqual((web / ".orchestrator/config.toml").read_text(), before)
        self.assertIn("nothing to adopt", self.loom("adopt", "web", ok=False))


class ExposureTests(HubCase):
    def remote(self, child: Path) -> None:
        sh("git remote add origin git@github.com:acme/northwind-web.git", child)

    def web(self) -> Path:
        web = self.hub / "web"
        git_init(web, {"a.txt": "a\n", "CLAUDE.md": "rules\n"})
        self.remote(web)
        return web

    def gh(self, view: str, people: str = "[]") -> None:
        fake_bin(bin_of(self.env), "gh", f"if [ \"$1\" = api ]; then echo '{people}'; else echo '{view}'; fi")

    def test_a_repo_loom_cannot_check_waits_for_the_answer(self):
        web = self.web()
        out = self.loom("warp", "--repo", "web=web")
        self.assertIn("question: web: it is on GitHub, and loom couldn't check who reads it", out)
        self.assertIn("--records web=commit", out)
        self.assertFalse((web / ".orchestrator").exists())
        self.assertEqual(sh("git status --porcelain", web), "")
        self.assertIn("NAME=commit", self.loom("warp", "--records", "web=maybe", ok=False))
        self.loom("warp", "--records", "web=commit")
        self.assertIn(".orchestrator/", sh("git status --porcelain", web))
        self.assertEqual(self.cfg(self.hub)["workspace"]["web"]["record"], "commit")

    def test_a_private_record_leaves_nothing_in_tracked_files(self):
        web = self.web()
        self.loom("warp", "--repo", "web=web", "--records", "web=private")
        self.assertTrue((web / ".orchestrator/config.toml").exists())
        self.assertEqual(sh("git status --porcelain", web), "")
        self.assertEqual((web / "CLAUDE.md").read_text(), "rules\n")
        self.plan_in(web, "a", "Letter", "`a.txt`")
        self.loom("warp")
        self.assertEqual(sh("git status --porcelain", web), "")
        self.loom("warp", "--records", "web=commit")
        self.assertIn(".orchestrator/", sh("git status --porcelain", web))

    def test_only_a_personal_private_repo_goes_without_a_question(self):
        web = self.web()
        r = workspace.Repo("web", web, "web/", {})
        old = os.environ["PATH"]
        os.environ["PATH"] = self.env["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", old)
        for view, people, want in (
                ('{"visibility":"PRIVATE","isInOrganization":false}', "[1]", ""),
                ('{"visibility":"PRIVATE","isInOrganization":false}', "[1,2]", "shared"),
                ('{"visibility":"PRIVATE","isInOrganization":true}', "[1]", "organization"),
                ('{"visibility":"PUBLIC","isInOrganization":false}', "[1]", "public"),
                ("nonsense", "[1]", "couldn't check")):
            self.gh(view, people)
            got = hubs.exposure(r)
            self.assertTrue(want in got if want else got == "", (view, got))


class SettingsTests(HubCase):
    def child(self, repo: Path) -> L.Loom:
        workspace.forget()
        old = os.environ.get("WEAVE_ROOT")
        os.environ.pop("WEAVE_ROOT", None)
        if old:
            self.addCleanup(os.environ.__setitem__, "WEAVE_ROOT", old)
        return L.Loom(root=repo)

    def test_the_repos_own_key_wins_and_a_missing_one_is_the_hubs(self):
        cfg = self.hub / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text().replace("concurrency = 3", "concurrency = 2", 1))
        self.assertEqual(self.cfg(self.hub)["run"]["concurrency"], 2)
        mine = self.infra / ".orchestrator/config.toml"
        mine.write_text(mine.read_text() + "\n[run]\nconcurrency = 9\nsession_timeout = 7\n")
        lm = self.child(self.infra)
        self.assertEqual(lm.c("run", "session_timeout", 240), 7)
        self.assertEqual(lm.c("run", "concurrency", 3), 2)            # a shared limit is the Hub's alone
        self.assertEqual(lm.token_mode, self.child(self.hub).token_mode)
        self.assertIn("[run] concurrency in this repo's config does nothing", self.loom("pattern", cwd=self.infra))

    def test_what_describes_the_hubs_own_repo_is_not_inherited(self):
        self.assertEqual(hubs.effective({}, {"git": {"base": "x"}, "workspace": {}, "pipeline": {"a": 1}, "verify": {"suite": ["s"], "k": 1},
                                             "areas": {"declined": "d", "off": []}, "harness": {"c": {"concurrency": 2, "m": 1}}}),
                         {"verify": {"k": 1}, "areas": {"off": []}, "harness": {"c": {"concurrency": 2, "m": 1}}})
        self.assertEqual(hubs.effective({"harness": {"c": {"concurrency": 5}}, "machine": {"mini": {"cap": 4}}}, {}),
                         {"harness": {"c": {}}, "machine": {"mini": {}}})

    def test_a_repo_cloned_without_its_hub_still_works(self):
        alone = self.base / "alone"
        sh(f"git clone -q '{self.infra}' '{alone}'", self.base)
        self.loom("pattern", cwd=alone)
        self.plan_in(alone, "edge", "Edge rules", "`stacks/edge/**`")
        self.assertIn("edge/01", self.loom("shuttle", "--frontier", cwd=alone))

    def test_loom_writes_no_defaults_into_a_repos_config(self):
        before = (self.infra / ".orchestrator/config.toml").read_text()
        self.loom("rethread", cwd=self.infra)
        self.loom("warp", cwd=self.infra)
        self.assertEqual((self.infra / ".orchestrator/config.toml").read_text(), before)


class LimitTests(HubCase):
    def test_sessions_in_every_repo_count_against_the_hubs_limit(self):
        cfg = self.hub / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text().replace("concurrency = 3", "concurrency = 1", 1))
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.plan_in(self.plan, "words", "New words", "`docs/**`")
        self.assertIn("words/01", self.loom("shuttle", "--frontier", cwd=self.plan))
        self.loom("shuttle", "edge/01", cwd=self.infra)
        self.assertEqual(self.loom("shuttle", "--frontier", cwd=self.plan).strip(), "note: words/01 waits: [run] concurrency (1)")

    def test_ports_are_shared_out_across_the_hub(self):
        kid, hub = SettingsTests.child(self, self.infra), SettingsTests.child(self, self.hub)
        self.assertEqual(kid.top.orch, hub.orch)
        self.assertEqual(kid.mark("edge/01"), "infra:edge/01")
        self.assertEqual(kid.whose("plan:words/01")[0].root, self.plan)
        self.assertEqual(kid.whose("edge/01"), (kid, "edge/01"))


class DashboardTests(HubCase):
    def live(self, repo: Path) -> dict:
        from tapestry import read_state
        return read_state((repo / ".orchestrator/state.js").read_text())

    def test_the_hubs_dashboard_follows_its_repos(self):
        self.loom("braid", "launch", "--part", "infra=edge")
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        r = next(x for x in self.live(self.hub)["records"] if x["name"] == "infra")
        self.assertEqual((r["features"], r["tickets"], r["counts"]["READY"]), (1, 1, 1))
        self.loom("shuttle", "edge/01", cwd=self.infra)
        d = self.live(self.hub)
        self.assertEqual(next(x for x in d["records"] if x["name"] == "infra")["running"][0]["id"], "edge/01")
        self.assertIn("1 under way", d["hub_tasks"][0]["parts"][0]["words"])
        self.assertEqual(self.live(self.infra)["under"]["name"], "hub")

    def test_status_of_another_repo_is_in_no_kept_file(self):
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.plan_in(self.plan, "words", "New words", "`docs/**`")
        self.loom("braid", "launch", "--part", "infra=edge", "--part", "plan=words", "--after", "plan=infra")
        self.assertIn("waiting: 'words'", self.loom("pattern", cwd=self.plan))
        for d in (self.hub, self.plan):
            for f in ("STATE.json", "STATUS.md"):
                self.assertNotIn("Tickets integrated", (d / ".orchestrator" / f).read_text(), (d, f))

    def test_agents_are_kept_from_the_hubs_carried_secrets(self):
        self.assertIn(f"{shell_path(self.hub)}/.orchestrator/carried/**", json.loads('"' + self.loom("selvage", "--print", cwd=self.infra).replace('"', "").replace("\n", "") + '"'))


class MigrateTests(HubCase):
    def test_a_decisions_repo_migrates_in_its_own_record(self):
        (self.plan / "README.md").write_text("# Plan\n\n## Pricing\n\n[s](docs/strategy.md)\n")
        sh("git add -A && git commit -qm r", self.plan)
        self.assertIn("run this there", self.loom("migrate", "--repo", "plan", ok=False))
        self.loom("migrate", cwd=self.plan)
        self.loom("migrate", "--tickets", cwd=self.plan)
        self.assertNotIn("**Repo:**", next((self.plan / ".orchestrator/features/decisions/issues").glob("01-*")).read_text())


class ThreadTests(HubCase):
    def test_a_ticket_changes_only_the_repo_it_is_in(self):
        self.put(self.hub, "x", 1, "Edge rules", "`northwind-infra/stacks/**`")
        out = self.loom("thread", "x", ok=False)
        self.assertIn("is in infra, which keeps its own Tickets", out)
        self.assertIn("weave across-repos", out)
        p = self.put(self.infra, "x", 1, "Edge rules", "`stacks/**`")
        p.write_text(p.read_text().replace("**Status:**", "**Repo:** plan\n\n**Status:**"))
        self.assertIn("each repo keeps its own Tickets", self.loom("thread", "x", ok=False, cwd=self.infra))

    def test_a_ticket_says_which_area_it_is_in(self):
        commit(self.infra, "pricing/README.md", "# Pricing\n\nHow we price.\n", "pricing")
        self.loom("draft", "--areas", "pricing=PRC:feature", "--approve", cwd=self.infra)
        p = self.put(self.infra, "p", 1, "Price list", "`pricing/list.md`")
        q = self.put(self.infra, "p", 2, "Edge rules", "`stacks/edge/**`")
        self.loom("thread", "p", cwd=self.infra)
        self.assertIn("**Area:** PRC", p.read_text())
        self.assertNotIn("**Area:**", q.read_text())
        t = self.child_state(self.infra)["tickets"]["p/01"]
        self.assertEqual(t["area"], "PRC")


class BraidTests(HubCase):
    def setUp(self):
        super().setUp()
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`", verify="test -f stacks/edge/new.yml")
        self.plan_in(self.plan, "words", "New words", "`docs/**`", verify="test -f docs/words.md")
        self.loom("braid", "launch", "--title", "Launch it", "--part", "infra=edge", "--part", "plan=words", "--after", "plan=infra")

    def merge(self, repo: Path, branch="weave/edge", how="merge"):
        if how == "squash":
            sh(f"git merge -q --squash {branch} && git commit -qm squashed", repo)
        else:
            sh(f"git merge -q --no-edit {branch}", repo)

    def test_the_hub_lists_parts_with_their_paths_and_keeps_no_status(self):
        text = (self.hub / ".orchestrator/tasks/launch.md").read_text()
        self.assertIn("| plan | `northwind-plan/.orchestrator/features/words` | infra |", text)
        self.assertNotIn("integrated", text)
        out = self.loom("braid", "launch")
        self.assertIn("0 of 2 parts merged", out)
        self.assertIn("waits for infra", out)
        self.assertIn("Launch it", self.loom("pattern", cwd=self.plan))
        self.assertIn("changed in the folder over the group", self.loom("braid", "launch", "--close", cwd=self.plan, ok=False))

    def test_a_waiting_part_starts_nowhere_until_the_first_is_merged(self):
        self.assertNotIn("words/01", self.loom("shuttle", "--frontier", cwd=self.plan))
        self.assertIn("waiting: 'words': infra's part", self.loom("pattern", cwd=self.plan))
        for args in (("shuttle", "words/01"), ("shuttle", "words/01", "--force")):
            self.assertIn("infra's part of the group task 'launch' comes first", self.loom(*args, cwd=self.plan, ok=False))
        self.assertIn("comes first", self.loom("pick", "words/01", cwd=self.plan, role="implementer", ok=False))
        self.do(self.infra, "edge/01", {"stacks/edge/new.yml": "a: 1\n"})
        out = self.loom("shuttle", "words/01", cwd=self.plan, ok=False)     # integrated isn't merged
        self.assertIn("not merged: weave/edge isn't in main yet", out)
        self.assertIn("git fetch", out)
        self.assertIn("can't close yet", self.loom("braid", "launch", "--close", ok=False))
        self.merge(self.infra)
        self.assertIn("words/01", self.loom("shuttle", "--frontier", cwd=self.plan))
        self.loom("shuttle", "words/01", cwd=self.plan)

    def test_close_runs_the_checks_and_needs_every_part(self):
        self.do(self.infra, "edge/01", {"stacks/edge/new.yml": "a: 1\n"})
        self.merge(self.infra, how="squash")
        self.do(self.plan, "words/01", {"docs/words.md": "words\n"})
        self.merge(self.plan, "weave/words")
        self.loom("braid", "launch", "--check", "test -f go")
        self.assertIn("close it → weave across-repos launch --close", self.loom("pattern"))
        self.assertIn("stays open", self.loom("braid", "launch", "--close", ok=False))
        (self.hub / "go").write_text("")
        self.assertIn("closed", self.loom("braid", "launch", "--close"))
        self.assertIn("**Status:** closed 20", (self.hub / ".orchestrator/tasks/launch.md").read_text())
        self.assertIn("start a new task across repos", self.loom("braid", "launch", "--title", "x", ok=False))

    def test_the_user_can_say_a_part_is_merged(self):
        self.assertIn("still has open Tickets", self.loom("braid", "launch", "--merged", "infra", ok=False))
        self.do(self.infra, "edge/01", {"stacks/edge/new.yml": "a: 1\n"})
        self.loom("braid", "launch", "--merged", "infra")
        self.assertIn("words/01", self.loom("shuttle", "--frontier", cwd=self.plan))

    def test_the_users_word_covers_only_what_was_integrated_then(self):
        self.do(self.infra, "edge/01", {"stacks/edge/new.yml": "a: 1\n"})
        self.loom("braid", "launch", "--merged", "infra")
        self.assertIn("merged (you said so)", self.loom("braid", "launch"))
        p = self.put(self.infra, "edge", 2, "More rules", "`stacks/more/**`", verify="test -f stacks/more/x.yml")
        L.Ticket(p, "edge").set_field("State", "PLANNED")        # already in this Change, as a fix is; new work would be the next one
        self.loom("thread", "edge", "--approve", cwd=self.infra)
        self.do(self.infra, "edge/02", {"stacks/more/x.yml": "a: 1\n"})
        self.assertIn("not merged", self.loom("braid", "launch"))
        self.assertIn("comes first", self.loom("shuttle", "words/01", cwd=self.plan, ok=False))
        self.loom("braid", "launch", "--merged", "infra")
        self.assertIn("words/01", self.loom("shuttle", "--frontier", cwd=self.plan))

    def finish_both(self):
        self.do(self.infra, "edge/01", {"stacks/edge/new.yml": "a: 1\n"})
        self.merge(self.infra)
        self.do(self.plan, "words/01", {"docs/words.md": "words\n"})
        self.merge(self.plan, "weave/words")

    def test_a_check_can_run_loom_in_the_hub(self):
        self.finish_both()
        cmd = f"{system.join([sys.executable, Path(L.__file__).resolve()])} pattern > seen.txt"
        self.loom("braid", "launch", "--check", f"{cmd} & p=$!; (sleep 20; kill $p) 2>/dev/null & wait $p")
        self.assertIn("closed", self.loom("braid", "launch", "--close"))
        self.assertIn("Tasks across repos", (self.hub / "seen.txt").read_text())

    def test_a_task_changed_while_its_checks_run_stays_open(self):
        self.finish_both()
        p = self.hub / ".orchestrator/tasks/launch.md"
        self.loom("braid", "launch", "--check", f"{system.join([sys.executable, Path(L.__file__).resolve()])} braid launch --title Other")
        self.assertIn("changed while its checks ran", self.loom("braid", "launch", "--close", ok=False))
        self.assertIn("**Status:** open", p.read_text())

    def test_a_circle_is_refused_also_across_tasks(self):
        self.assertIn("wait for each other", self.loom("braid", "launch", "--after", "infra=plan", ok=False))
        self.assertIn("wait for each other", self.loom("braid", "other", "--part", "infra=edge", "--part", "plan=words", "--after", "infra=plan", ok=False))
        self.assertFalse((self.hub / ".orchestrator/tasks/other.md").exists())
        self.assertIn("with a repo of this group of repos", self.loom("braid", "launch", "--part", "web=x", ok=False))

    def test_text_and_order_survive_a_rewrite(self):
        self.loom("braid", "launch", "--about", "-", stdin="Why we do it.\n\nTwo lines.\n")
        self.loom("braid", "launch", "--part", "hub=notes", "--after", "hub=plan,infra")
        t = hubs.read_task(self.hub / ".orchestrator/tasks/launch.md")
        self.assertEqual((t.title, t.about), ("Launch it", "Why we do it.\n\nTwo lines."))
        self.assertEqual([(p.repo, p.feature, p.after) for p in t.parts],
                         [("infra", "edge", []), ("plan", "words", ["infra"]), ("hub", "notes", ["plan", "infra"])])
        self.loom("braid", "launch", "--drop", "infra")
        self.assertEqual([(p.repo, p.after) for p in hubs.read_task(self.hub / ".orchestrator/tasks/launch.md").parts],
                         [("plan", []), ("hub", ["plan"])])


class MergedTests(unittest.TestCase):
    """A Feature counts as merged however its pull request was merged."""

    def setUp(self):
        self.d = quick.scratch() / f"merged-{self.id().rsplit('.', 1)[-1]}"
        git_init(self.d, {"a.txt": "1\n2\n3\n", "b.txt": "b\n"})
        sh("git checkout -qb weave/f && echo 4 >> a.txt && git commit -qam one && echo c > c.txt && git add . && git commit -qm two "
           "&& git checkout -q main && echo x > other && git add . && git commit -qm other", self.d)

    def how(self, branch="weave/f", recorded=""):
        return hubs.merged(self.d, branch, "main", recorded)[0]

    def test_ways(self):
        self.assertEqual(self.how(), "no")
        tip = sh("git rev-parse weave/f", self.d).strip()
        for cmd in ("git merge -q --no-edit weave/f", "git cherry-pick weave/f~1 weave/f",
                    "git merge -q --squash weave/f && git commit -qm s && echo later >> a.txt && git commit -qam later"):
            sh(f"git checkout -q main && git checkout -qb try && {cmd}", self.d)
            self.assertEqual(hubs.merged(self.d, "weave/f", "try")[0], "here", cmd)
            sh("git checkout -q main && git branch -qD try", self.d)
        sh("git cherry-pick weave/f~1", self.d)
        self.assertEqual(self.how(), "no")            # half of it
        sh("git cherry-pick weave/f && git branch -qD weave/f", self.d)
        self.assertEqual(self.how(recorded=tip), "here")
        self.assertEqual(self.how(recorded="0" * 40), "unknown")

    def test_merged_on_the_remote_but_not_pulled(self):
        far = self.d.with_name(self.d.name + "-far")
        sh(f"git clone -q --bare . '{far}' && git remote add origin '{far}' && git fetch -q", self.d)
        sh("git checkout -qb up && git merge -q --no-edit weave/f && git push -q origin up:main && git fetch -q && git checkout -q main", self.d)
        self.assertEqual(self.how(), "remote")


class SeatTests(HubCase):
    A, B = {"CLAUDE_CODE_SESSION_ID": "a"}, {"CODEX_THREAD_ID": "b"}

    def setUp(self):
        super().setUp()
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.loom("rethread", cwd=self.infra, env=self.A)

    def test_a_second_session_looks_but_does_not_work(self):
        for args in (("pattern",), ("shuttle", "--frontier"), ("thread", "edge"), ("tie",)):
            self.loom(*args, cwd=self.infra, env=self.B)
        self.assertIn("another Session manages infra", self.loom("shuttle", "edge/01", cwd=self.infra, env=self.B, ok=False))
        self.assertIn("not approve a plan", self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.B, ok=False))
        self.loom("thread", "edge", "--approve", cwd=self.infra, env=self.A)
        self.loom("rethread", cwd=self.plan, env=self.B)      # another repo is free
        self.loom("rethread", env=self.B)

    def test_approving_a_plan_leaves_the_seat_free(self):
        self.plan_in(self.plan, "words", "New words", "`docs/**`")
        self.loom("thread", "words", "--approve", cwd=self.plan, env=self.A)
        self.loom("rethread", cwd=self.plan, env=self.B)

    def test_takeover_when_the_first_has_stopped(self):
        p = self.infra / ".orchestrator/claims/seat.seat"
        s = json.loads(p.read_text())
        p.write_text(json.dumps({**s, "beat": "2020-01-01T00:00:00Z"}))
        self.assertIn("the one before has stopped", self.loom("rethread", cwd=self.infra, env=self.B))
        self.assertIn("another Session manages", self.loom("rethread", cwd=self.infra, env=self.A, ok=False))
        self.assertIn("now manages infra", self.loom("seat", "--take", cwd=self.infra, env=self.A))
        self.loom("seat", "--leave", cwd=self.infra, env=self.A)
        self.loom("rethread", cwd=self.infra, env=self.B)

    def test_a_session_whose_program_ended_has_stopped(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        s = {"id": "x", "pid": child.pid, "born": "then", "host": hubs.platform.node(), "beat": L.iso()}
        self.assertEqual(hubs.stopped(None, s), "its program has ended")

    def test_an_area_has_a_seat_of_its_own(self):
        self.loom("seat", "--leave", cwd=self.infra, env=self.A)
        commit(self.infra, "pricing/README.md", "# Pricing\n\nHow we price.\n", "pricing")
        self.loom("draft", "--areas", "pricing=PRC:feature", "--approve", cwd=self.infra)
        sh("git add -A && git commit -qm area", self.infra)
        self.put(self.infra, "p", 1, "Price list", "`pricing/list.md`")
        self.loom("thread", "p", "--approve", cwd=self.infra)
        self.assertIn("no Area NOPE", self.loom("seat", "NOPE", cwd=self.infra, env=self.B, ok=False))
        self.loom("seat", "PRC", cwd=self.infra, env=self.B)
        self.assertIn("manages Area PRC only", self.loom("shuttle", "edge/01", cwd=self.infra, env=self.B, ok=False))
        self.assertIn("another Session manages Area PRC", self.loom("shuttle", "p/01", cwd=self.infra, env=self.A, ok=False))
        self.loom("shuttle", "p/01", cwd=self.infra, env=self.B)
        self.assertIn("one Change at a time in a repo", self.loom("shuttle", "edge/01", cwd=self.infra, env=self.A, ok=False))


class PauseTests(HubCase):
    def test_a_pause_in_the_hub_covers_every_repo_and_one_in_a_repo_covers_it(self):
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.plan_in(self.plan, "words", "New words", "`docs/**`")
        self.assertIn("covers infra only", self.loom("tie", cwd=self.infra))
        self.assertIn("aused", self.loom("shuttle", "edge/01", cwd=self.infra, ok=False))
        self.loom("shuttle", "words/01", cwd=self.plan)
        out = self.loom("tie")
        self.assertIn("covers the group's folder and plan, infra", out)
        self.assertIn("plan:words/01", out)
        out = self.loom("rethread", "--resume", cwd=self.infra)
        self.assertIn("the whole group of repos is still paused", out)
        self.assertIn("whole group of repos is paused", self.loom("shuttle", "edge/01", cwd=self.infra, ok=False))
        self.loom("tie", cwd=self.plan)
        out = self.loom("rethread", "--resume")
        self.assertIn("plan has a pause of its own", out)
        self.loom("shuttle", "edge/01", cwd=self.infra)

    def test_a_move_takes_the_whole_hub(self):
        self.assertIn("a Move always takes the whole group of repos", self.loom("spool", cwd=self.infra, ok=False))
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.loom("shuttle", "edge/01", cwd=self.infra)
        self.assertIn("infra:edge/01", self.loom("spool"))
        (self.hub / ".orchestrator/move.json").write_text(json.dumps({"role": "old", "locked": True, "to": "mini", "at": "2026-01-01", "id": "x", "folder": "f"}))
        self.assertIn("this is a Test copy", self.loom("shuttle", "--frontier", cwd=self.infra, ok=False))


class SharedContextTests(HubCase):
    def test_a_brief_in_a_repo_names_the_hubs_file(self):
        self.loom("ply", "Prices are in euros", cwd=self.infra)
        self.assertIn("Prices are in euros", (self.hub / L.ply.SHARED).read_text())
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        out = self.loom("shuttle", "edge/01", cwd=self.infra)
        self.assertIn(system.slash(self.hub / L.ply.SHARED), out)


class MapTests(HubCase):
    OVERVIEW = """\
# Weave map: hub

<!-- weave:map commit=none detail=standard -->

All of it.

## Components

| Component | Type | Purpose | Paths | Status | Also called |
|---|---|---|---|---|---|
| Hub | code | notes | `CLAUDE.md`, `hub/**`, `.gitignore`, `docs/**` | built | |
| Plan | doc | strategy | `northwind-plan/**` | built | |

## Edges

| From | To | Label | Evidence |
|---|---|---|---|
"""

    def test_the_hubs_map_has_one_box_per_repo(self):
        self.write_map(self.OVERVIEW)
        (self.infra / ".orchestrator/weave-map.md").write_text(self.OVERVIEW.replace("`CLAUDE.md`, `hub/**`, `.gitignore`, `docs/**`", "`**`").replace(
            "| Plan | doc | strategy | `northwind-plan/**` | built | |\n", ""))
        self.loom("draft", cwd=self.infra)
        self.loom("draft")
        commit(self.infra, "backups/run.sh", "echo\n", "backups")
        self.assertIn("northwind-infra", self.loom("pattern"))
        out = self.loom("mend")
        self.assertIn("for `northwind-infra/**`", out)          # the whole repo, not its folders
        text = (self.hub / ".orchestrator/weave-map.md").read_text()
        self.assertIn("| `northwind-infra/.orchestrator/weave-map.md` | Repo", text)
        self.assertFalse((self.hub / ".orchestrator/unravel/plan.md").exists())


class RehomeTests(WorkspaceCase):
    """`loom workspace records` on a Hub from before v0.27."""

    PROGRESS = textwrap.dedent("""\
        # Progress

        <!-- weave:progress commit=none drawn=none sources=none -->

        ## Milestones

        | Milestone | Status | Source | Note |
        |---|---|---|---|
        | Strategy | next | `northwind-plan/docs/strategy.md:1` | n |
        | Status | next | `hub/status.sh:1` | n |

        ## Next

        - go
        """)

    def setUp(self):
        super().setUp()
        sh("git remote remove origin", self.plan)
        sh("git remote remove origin", self.infra)
        self.write_map(MAP)
        (self.hub / ".orchestrator/PROGRESS.md").write_text(self.PROGRESS)
        self.ticket("audit", 1, "Edge audit", "infra", "`northwind-infra/stacks/edge/**`", "test -f stacks/edge/new.yml")
        self.ticket("audit", 2, "Plan audit", "plan", "`northwind-plan/docs/**`", "true", blocked="01")
        self.ticket("notes", 1, "Notes", "hub", "`hub/**`", "true")
        self.ticket("words", 1, "Words", "plan", "`northwind-plan/README.md`", "true", blocked="audit/01")
        for f in ("audit", "notes", "words"):
            self.loom("thread", f, "--approve")
        (self.hub / ".orchestrator/features/audit/spec.md").write_text("# The audit\n\nSee `northwind-infra/README.md`.\n")
        sh("git add -A && git commit -qm hub", self.hub)

    def tree(self, d: Path) -> dict[str, str]:
        return {p.relative_to(d).as_posix(): p.read_text() for p in sorted(d.rglob("*")) if p.is_file()
                and p.name not in (".lock", ".opened") and "claims" not in p.parts}

    def check_moved(self, before: dict[str, str]):
        self.assertEqual((self.hub / ".orchestrator/before-records/.gitignore").read_text(), "*\n")
        kept = self.tree(self.hub / ".orchestrator/before-records")
        self.assertEqual({k: v for k, v in kept.items() if k.startswith("features/") or k in ("weave-map.md", "PROGRESS.md", "config.toml")},
                         {k: v for k, v in before.items() if k.startswith("features/") or k in ("weave-map.md", "PROGRESS.md", "config.toml")})
        t = (self.infra / ".orchestrator/features/audit/issues/01-edge_audit.md").read_text()
        self.assertIn("**Owns:** stacks/edge/**", t)
        self.assertNotIn("**Repo:**", t)
        self.assertFalse(list((self.infra / ".orchestrator/features/audit/issues").glob("02-*")))
        self.assertIn("`README.md`", (self.infra / ".orchestrator/features/audit/spec.md").read_text())
        t = (self.plan / ".orchestrator/features/audit/issues/02-plan_audit.md").read_text()
        self.assertIn("**Blocked by:** None", t)
        self.assertEqual(sorted(p.name for p in (self.hub / ".orchestrator/features").iterdir()), ["notes"])
        tasks = {t.slug: [(p.repo, p.feature, p.after) for p in t.parts] for t in map(hubs.read_task, (self.hub / ".orchestrator/tasks").glob("*.md"))}
        self.assertEqual(tasks, {"audit": [("plan", "audit", ["infra"]), ("infra", "audit", [])],
                                 "words-after-audit": [("infra", "audit", []), ("plan", "words", ["infra"])]})
        old = before["events.jsonl"].splitlines()
        self.assertEqual((self.hub / ".orchestrator/events.jsonl").read_text().splitlines()[:len(old)], old)   # every line stays
        self.assertIn("audit/01", self.loom("shuttle", "--frontier", cwd=self.infra))      # approved there still
        self.assertNotIn("audit/02", self.loom("shuttle", "--frontier", cwd=self.plan))
        self.assertIn("notes/01", self.loom("shuttle", "--frontier"))
        self.assertEqual(list(self.state()["tickets"]), ["notes/01"])
        self.assertFalse((self.hub / ".orchestrator.switch.json").exists())
        for d in (self.hub, self.plan, self.infra):
            self.assertFalse((d / ".orchestrator.moving").exists())
            self.assertFalse((d / ".orchestrator.before").exists())

    def test_a_task_still_names_its_tickets_after_the_move(self):
        self.loom("creel", "--add", "Audit it all", "--for", "agent")
        self.loom("creel", "T1", "--tickets", "audit/01", "notes/01")
        self.loom("workspace", "records", "--apply")
        self.assertIn("**Tickets:** infra:audit/01, notes/01", next((self.hub / ".orchestrator/todo").glob("T1-*")).read_text())
        self.assertIn("goes on as infra:audit/01, notes/01", self.loom("creel", "T1"))

    def test_the_plan_changes_nothing_and_the_move_loses_nothing(self):
        before = self.tree(self.hub / ".orchestrator")
        out = self.loom("workspace", "records")
        self.assertIn("infra  → northwind-infra/.orchestrator/  1 Feature, 1 Ticket (audit)", out)
        self.assertIn("group task audit", out)
        self.assertIn("On a yes: weave settings repos records --apply", out)
        self.assertEqual(self.tree(self.hub / ".orchestrator"), before)
        self.assert_child_clean(self.infra)
        self.loom("workspace", "records", "--apply")
        self.check_moved(before)
        m = (self.infra / ".orchestrator/weave-map.md").read_text()
        self.assertIn("| the edge stack | `stacks/**`", m)
        self.assertNotIn("| Plan |", m)
        m = (self.hub / ".orchestrator/weave-map.md").read_text()
        self.assertIn("`northwind-infra/**`", m)
        self.assertRegex(m, r"\| plan \| infra \| deploys")
        self.assertIn("`docs/strategy.md:1`", (self.plan / ".orchestrator/PROGRESS.md").read_text())
        self.assertNotIn("strategy", (self.hub / ".orchestrator/PROGRESS.md").read_text())
        self.loom("draft", cwd=self.infra)
        self.loom("draft")
        self.assertIn("already keeps its own record", self.loom("workspace", "records", "--apply"))

    def test_a_break_anywhere_can_be_run_again(self):
        import rehome
        before = self.tree(self.hub / ".orchestrator")
        old = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.env, WEAVE_ROLE="orchestrator")
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        (self.hub / ".orchestrator/moves").mkdir()
        (self.hub / ".orchestrator/moves/split.json").write_text("{}")
        real, calls = Path.rename, []

        def breaks(at):
            def rename(p, target):
                if len(calls) == at:
                    raise KeyboardInterrupt
                calls.append(p)
                return real(p, target)
            return rename
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.hub)
        done = False
        for at in range(20):
            calls.clear()
            Path.rename = breaks(at)
            try:
                workspace.forget()
                lm = L.Loom()
                args = L.build_parser().parse_args(["workspace", "records", "--apply"])
                with open(os.devnull, "w") as null, L.contextlib.redirect_stdout(null):
                    L.cmd_workspace(lm, args)
                done = True
            except KeyboardInterrupt:
                pass
            finally:
                Path.rename = real
            if done:
                break
            self.assertTrue((self.hub / rehome.STAGE).exists())
            for d in (self.hub, self.plan, self.infra):      # nothing half moved is there for `git add -A`
                self.assertNotRegex(sh("git status --porcelain -uall", d), r"before|moving|switch|moves/|carried")
            self.assertEqual(len([*self.hub.rglob("split.json")]), 1)
            for d in (self.hub, self.infra):
                self.assertIn("part-way through moving", self.loom("pattern", cwd=d, ok=False))
        self.assertTrue(done)
        os.chdir(cwd)            # Windows removes no folder that is somebody's current one
        self.check_moved(before)
        self.assertTrue((self.hub / ".orchestrator/moves/split.json").exists())
        for d in (self.hub, self.plan, self.infra):
            self.assertNotIn("being moved", (d / ".git/info/exclude").read_text())

    def test_a_break_right_after_the_old_record_is_set_aside_keeps_it_out_of_git(self):
        import rehome
        old, now = self.hub / ".orchestrator.before", self.hub / ".orchestrator"
        old.mkdir()
        (old / "x").write_text("")
        real = Path.rename

        def rename(p, target):
            real(p, target)
            if Path(target).name == "before-records":
                raise KeyboardInterrupt
        Path.rename = rename
        try:
            self.assertRaises(KeyboardInterrupt, rehome.swap, self.hub)
        finally:
            Path.rename = real
        rehome.swap(self.hub)
        self.assertEqual((now / "before-records/.gitignore").read_text(), "*\n")

    def test_carried_secrets_stop_it_and_are_never_copied(self):
        import rehome
        orch = self.hub / ".orchestrator"
        (orch / "carried").mkdir()
        (orch / "carried/key").write_text("secret")
        (orch / "carried.json").write_text(json.dumps({"files": [{"path": "~/.aws/key"}]}))
        self.assertIn("must be put back, or declined", self.loom("workspace", "records", "--apply", ok=False))
        (orch / "carried.json").write_text(json.dumps({"files": [{"path": "~/.aws/key", "answer": "no"}]}))
        self.loom("workspace", "records", "--apply")
        self.assertEqual([p.relative_to(orch).as_posix() for p in orch.rglob("key")], ["carried/key"])

    JOURNEY = "# Audit\n\n**Journey repo:** {}\n**Journey:**\n- `sh e2e/run.sh`\n**Journey owns:** `northwind-infra/e2e/**`\n\n- `kept` as text\n\nThe end.\n"

    def test_a_journey_stays_in_the_one_repo_it_names(self):
        (self.hub / ".orchestrator/features/audit/spec.md").write_text(self.JOURNEY.format("infra"))
        self.assertIn("audit's journey goes to infra only", self.loom("workspace", "records"))
        self.loom("workspace", "records", "--apply")
        spec = lambda d: (d / ".orchestrator/features/audit/spec.md").read_text()  # noqa: E731
        self.assertNotIn("Journey repo", spec(self.infra))
        self.assertIn("**Journey:**\n- `sh e2e/run.sh`\n**Journey owns:** e2e/**\n", spec(self.infra))
        self.assertNotIn("Journey", spec(self.plan))
        self.assertNotIn("run.sh", spec(self.plan))
        self.assertIn("- `kept` as text\n\nThe end.", spec(self.plan))

    def test_a_journey_with_no_repo_to_run_in_is_noted_in_the_hub_task(self):
        (self.hub / ".orchestrator/features/audit/spec.md").write_text(self.JOURNEY.format("hub"))
        self.assertIn("audit's journey goes to no repo", self.loom("workspace", "records"))
        self.loom("workspace", "records", "--apply")
        self.assertIn("`sh e2e/run.sh`", hubs.read_task(self.hub / ".orchestrator/tasks/audit.md").about)
        for d in (self.infra, self.plan):
            self.assertNotIn("Journey", (d / ".orchestrator/features/audit/spec.md").read_text())

    def test_old_note_folders_are_split_too(self):
        for n in ("01", "02"):
            d = self.hub / ".orchestrator/handovers/audit" / n
            d.mkdir(parents=True)
            (d / "x.md").write_text(n)
        self.loom("workspace", "records", "--apply")
        at = lambda d: sorted(p.name for p in (d / ".orchestrator/features/audit/handovers").iterdir())  # noqa: E731
        self.assertEqual((at(self.infra), at(self.plan)), (["01"], ["02"]))

    def test_a_break_while_building_leaves_the_hub_as_it_was(self):
        before = self.tree(self.hub / ".orchestrator")
        (self.infra / ".orchestrator.moving").mkdir()
        (self.infra / ".orchestrator.moving/half").write_text("")
        self.loom("pattern")
        self.loom("workspace", "records", "--apply")
        self.assertFalse((self.infra / ".orchestrator/half").exists())
        self.check_moved(before)

    def test_what_stops_it(self):
        self.loom("shuttle", "audit/01")
        self.assertIn("a Session still works from this record", self.loom("workspace", "records", "--apply", ok=False))
        self.assertFalse((self.infra / ".orchestrator").exists())

    def test_waits_in_a_circle_and_public_repos_stop_it(self):
        self.ticket("audit", 3, "Edge again", "infra", "`northwind-infra/README.md`", "true", blocked="02")
        self.loom("thread", "audit")
        self.assertIn("wait for each other in a circle", self.loom("workspace", "records", "--apply", ok=False))
        (self.hub / ".orchestrator/features/audit/issues/03-edge_again.md").unlink()
        sh("git remote add origin git@github.com:acme/northwind-plan.git", self.plan)
        self.assertIn("--records plan=commit", self.loom("workspace", "records", "--apply", ok=False))
        import rehome
        lm = L.Loom(root=self.hub)
        stop = rehome.shutil.rmtree
        rehome.shutil.rmtree = lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt)
        try:                                                # a break before anything is written: git ignores it all already
            self.assertRaises(KeyboardInterrupt, rehome.build, rehome.Plan(lm), {"plan": "private"}, None)
        finally:
            rehome.shutil.rmtree = stop
        self.assertIn("/.orchestrator.moving/", (self.plan / ".git/info/exclude").read_text())
        self.loom("workspace", "records", "--apply", "--records", "plan=private")
        self.assertEqual(sh("git status --porcelain", self.plan), "")
        self.assertIn(".orchestrator/", sh("git status --porcelain", self.infra))

    def test_a_feature_under_way_goes_on_in_its_repo(self):
        self.loom("shuttle", "audit/01")
        wt = self.hub / "northwind-infra.weave/audit-01"
        (wt / "stacks/edge/new.yml").write_text("a: 1\n")
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("DONE\n\n## Summary\nDone.")
        self.loom("collect", "audit/01")
        self.loom("workspace", "records", "--apply")
        self.loom("inspect", "audit/01", cwd=self.infra)
        self.loom("inspect", "audit/01", "--review", "pass", cwd=self.infra)
        self.loom("bind", "audit/01", cwd=self.infra)
        self.assertIn("a: 1", sh("git show weave/audit:stacks/edge/new.yml", self.infra))
        self.assertEqual(self.child_events(self.infra, "transition")[-1]["data"]["to"], "INTEGRATED")

    def child_events(self, child: Path, ev: str) -> list[dict]:
        return [e for e in map(json.loads, (child / ".orchestrator/events.jsonl").read_text().splitlines()) if e["ev"] == ev]

    def test_a_hub_that_has_not_moved_says_nothing_new(self):
        out = self.loom("pattern")
        self.assertNotIn("each keeps its own record", out)
        self.assertIn("`weave settings repos records`", self.loom("braid", "x", "--part", "infra=y", ok=False))


class OneStepTests(unittest.TestCase):
    """Files another repo's loom reads with no lock are never seen half-written."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def while_writing(self, write, read) -> set:
        """What `read` saw while `write(0)`, `write(1)`, … ran."""
        stop, seen = threading.Event(), set()

        def reader():
            while not stop.is_set():
                seen.add(read())
                time.sleep(0.001 if system.WINDOWS else 0)      # there a file that is always open can't be replaced
        ts = [threading.Thread(target=reader) for _ in range(2)]
        for t in ts:
            t.start()
        try:
            for i in range(300 if system.WINDOWS else 1500):
                write(i)
        finally:
            stop.set()
            for t in ts:
                t.join()
        return seen

    def test_a_ticket_read_while_it_is_rewritten_has_one_of_its_states(self):
        p = self.dir / "01-x.md"
        p.write_text(TICKET.format(num="01", title="X", blocked="None", owns="`f`", verify="true", slug="x") + "More.\n" * 2000)
        t = L.Ticket(p, "auth")
        t.set_field("State", "IN_PROGRESS")
        seen = self.while_writing(lambda i: t.set_field("State", ("IN_PROGRESS", "AWAITING_VERIFICATION")[i % 2]), lambda: L.Ticket(p, "auth").state)
        self.assertLessEqual(seen, {"IN_PROGRESS", "AWAITING_VERIFICATION"})
        self.assertEqual([x.name for x in self.dir.iterdir()], ["01-x.md"])

    def test_ticking_criteria_replaces_the_file_too(self):
        p = self.dir / "01-x.md"
        p.write_text(TICKET.format(num="01", title="X", blocked="None", owns="`f`", verify="true", slug="x"))
        with mock.patch.object(Path, "write_text", autospec=True, side_effect=Path.write_text) as w:
            self.assertEqual(L.Ticket(p, "auth").tick(["X works"]), 1)
        self.assertNotIn(p, [c.args[0] for c in w.call_args_list])
        self.assertIn("- [x] X works", p.read_text())

    def test_windows_waits_for_a_reader_and_others_do_not(self):
        p, real, tries = self.dir / "f", os.replace, []

        def busy(a, b):
            tries.append(a)
            if len(tries) < 3:
                raise PermissionError("in use")
            real(a, b)
        p.write_text("old")
        with mock.patch.object(workspace.os, "replace", busy), mock.patch.object(workspace.time, "sleep"):
            with mock.patch.object(workspace, "WINDOWS", False):
                self.assertRaises(PermissionError, workspace.put, p, "new")
            self.assertEqual((p.read_text(), [x.name for x in self.dir.iterdir()]), ("old", ["f"]))
            tries.clear()
            with mock.patch.object(workspace, "WINDOWS", True):
                workspace.put(p, "new")
        self.assertEqual((p.read_text(), len(tries)), ("new", 3))

    def test_a_link_and_the_files_mode_stay(self):
        p, link = self.dir / "f", self.dir / "link"
        p.write_text("old")
        p.chmod(0o600)
        quick.link(link, p)
        workspace.put(link, "new")
        self.assertTrue(link.is_symlink())
        self.assertEqual((p.read_text(), p.stat().st_mode & 0o777), ("new", 0o600 if os.name == "posix" else 0o666))


class SlotTests(HubCase):
    def test_two_repos_taking_a_port_slot_at_once_get_two(self):
        ks = [L.Loom(root=d) for d in (self.infra, self.plan)]
        got = []
        ts = [threading.Thread(target=lambda k=k, i=i: got.append(k.slot(f"{k.name}-{i}"))) for i in range(15) for k in ks]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(sorted(got), list(range(30)))


class FarTests(unittest.TestCase):
    def test_weaves_own_files_in_a_child(self):
        self.assertTrue(F.own("infra/.orchestrator/claims"))
        self.assertTrue(F.own(".orchestrator/.lock"))
        self.assertFalse(F.own("infra/.orchestrator/features"))
        self.assertTrue(F.weaves("infra/.orchestrator/events.jsonl", ["infra/"]))
        self.assertFalse(F.weaves("infra/.orchestrator/events.jsonl"))


if __name__ == "__main__":
    unittest.main()
