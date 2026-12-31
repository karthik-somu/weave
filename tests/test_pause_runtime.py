"""v0.20: a safe pause, STATUS.md, runtime isolation and the multi-repo layout (ADR-0024–0026).
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from unittest import mock

from quick import bin_of, slash, system
from test_loom import L, LoomTestCase, sh
from test_harness import fake_bin

import harness as H  # noqa: E402  (test_loom put the scripts folder on sys.path)
import nodes  # noqa: E402
import runtime  # noqa: E402
import status as ST  # noqa: E402
import workspace  # noqa: E402


class Case(LoomTestCase):
    def setUp(self):
        super().setUp()
        self.bin = bin_of(self.env)

    def lm(self) -> L.Loom:
        with mock.patch.dict(os.environ, dict(self.env, WEAVE_ROLE="orchestrator")):
            return L.Loom(self.repo)

    def commit(self, rel: str, text: str) -> None:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        sh(f"git add {rel} && git commit -qm 'add {rel}'", self.repo)

    def session_file(self, tid: str) -> Path:
        f, n = tid.split("/")
        return next((self.repo / ".orchestrator/features" / f / "sessions").glob(f"{n}-*.json"))

    def fake_docker(self, ls: str = "[]") -> Path:
        calls = self.base / "docker-calls"
        (self.base / "compose-ls.json").write_text(ls)
        fake_bin(self.bin, "docker", f'''printf "%s\\n" "$*" >> '{calls}'
case "$1 $2" in
  "compose ls") cat '{self.base / "compose-ls.json"}' ;;
  "volume ls") case "$*" in *project=proj-auth-01\\ *|*project=proj-auth-01) echo proj-auth-01_data ;; esac ;;
esac
exit 0''')
        return calls


# ---------------------------------------------------------------- pause and resume

class PauseTests(Case):
    def test_tie_blocks_shuttle_not_wait_and_never_touches_the_users_changes(self):
        self.plan_two()
        (self.repo / "README.md").write_text("my edit\n")
        (self.repo / "notes.txt").write_text("mine\n")
        before = sh("git status --porcelain", self.repo)
        out = self.loom("tie", "--reason", "back on Monday")
        self.assertIn("paused", out)
        self.assertRegex(out, r"proj: \d+ files")
        self.assertEqual(sh("git status --porcelain", self.repo), before)
        self.assertEqual((self.repo / "README.md").read_text(), "my edit\n")
        self.assertIn("Paused since", self.loom("shuttle", "auth/01", ok=False))
        listed = self.loom("shuttle", "--frontier")   # listing starts nothing, so it still works
        self.assertIn("auth/01\t", listed)
        self.assertIn("note: Paused since", listed)
        w = self.loom("wait", "auth/01", "--timeout", "0", ok=False)   # waits and collects; never refused
        self.assertNotIn("Paused", w)
        self.assertIn("no report", w)
        self.assertIn("back on Monday", self.loom("pattern"))
        self.assertIn("resumed", self.loom("rethread", "--resume"))
        self.assertIn("You are the implementer", self.loom("shuttle", "auth/01"))

    def test_a_reviewer_brief_is_refused_while_paused_but_checks_run(self):
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("tie")
        self.loom("inspect", "auth/01")   # machine checks still run
        self.assertIn("Paused since", self.loom("inspect", "auth/01", "--brief", ok=False))

    def test_checkpoint_goes_only_through_hosts_that_can_send(self):
        self.plan_two()
        self.ticket("auth", 3, "Card form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.loom("shuttle", "auth/03")
        sf = self.session_file("auth/01")   # as if herdr had started it
        s = json.loads(sf.read_text()); s.update(route="herdr", ref="proj-auth-01-imp"); sf.write_text(json.dumps(s))
        calls = self.base / "hc-calls"
        fake_bin(self.bin, "hc", f'''printf "%s\\n" "$*" >> '{calls}'
[ "$1" = get ] && echo '{{"state":"live","status":{{"state":"working"}}}}'
exit 0''')
        out = self.loom("tie")
        self.assertIn("auth/01 implementer · herdr", out)
        self.assertIn("auth/03 implementer · ", out)   # a pasted or native brief: no Host to message
        self.assertIn("(listed only)", out)
        self.assertIn("question: ask this Session to commit", out)
        self.assertNotIn("send", calls.read_text())
        out = self.loom("tie", "--checkpoint")
        sends = [x for x in calls.read_text().splitlines() if x.startswith("send")]
        self.assertEqual(len(sends), 1)
        self.assertIn("send proj-auth-01-imp Commit your work now", sends[0])
        self.assertIn("asked to commit", out)

    def test_send_checkpoint_per_host(self):
        self.assertTrue(H.can_send("herdr", "x"))
        self.assertTrue(H.can_send("t3", "thread-1"))
        self.assertTrue(H.can_send("orca", "d1", "worker"))
        for route, via in (("orca", "launch"), ("native", ""), ("acp", ""), ("hermes", ""), ("vscode", "")):
            self.assertFalse(H.can_send(route, "ref", via), route)
        self.assertFalse(H.can_send("herdr", ""))
        self.assertIn("can't deliver", H.send_checkpoint("native", "x"))


class ResumeCheckTests(Case):
    def paused_with_worktree(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        return self.wt("auth/01")

    def checks(self) -> str:
        return self.loom("rethread", "--resume")

    def test_resume_clears_the_pause(self):
        self.plan_two()
        self.loom("tie")
        self.assertIsNotNone(self.lm().paused())
        self.checks()
        self.assertIsNone(self.lm().paused())
        self.assertIn("was not paused", self.checks())

    def test_a_branch_moved_by_someone_else(self):
        self.paused_with_worktree()
        self.loom("tie")
        self.commit("other.txt", "x\n")
        sh("git branch -f weave/auth main", self.repo)
        self.assertIn("branch weave/auth moved since the pause", self.checks())

    def test_a_worktree_changed_outside_a_session(self):
        wt = self.paused_with_worktree()
        self.lm().claim_path("auth/01").unlink()          # the Session is gone and was never listed
        self.session_file("auth/01").unlink()
        self.loom("tie")
        (wt / "stray.py").write_text("x\n")
        self.assertIn("auth/01: its worktree has 1 uncommitted changes", self.checks())

    def test_new_uncommitted_changes_in_the_main_checkout(self):
        self.plan_two()
        self.loom("tie")
        (self.repo / "new.txt").write_text("x\n")
        self.assertIn("uncommitted files in the main checkout", self.checks())

    def test_session_state_is_listed(self):
        self.paused_with_worktree()
        self.loom("tie")
        self.assertRegex(self.checks(), r"Session auth/01 implementer · \S+ · .* · unknown")

    def test_a_stack_that_isnt_running(self):
        self.commit("compose.yml", "services:\n  db:\n    image: postgres:16\n")
        self.fake_docker('[{"Name": "proj-auth-01", "Status": "exited(1)"}]')
        self.paused_with_worktree()
        self.loom("tie")
        self.assertIn("auth/01: its stack proj-auth-01 is exited(1)", self.checks())

    def test_a_missing_sign_in_setting_is_named_never_valued(self):
        lm = self.lm()
        facts = {"deploy": {"picture": {"facts": {"Stripe": {"keys": [{"value": "WEAVE_TEST_STRIPE_KEY"}]}}}}}
        with mock.patch.object(L.Loom, "lens_data", return_value=facts), mock.patch.dict(os.environ, self.env):
            lines = L.resume_checks(lm, None)
        self.assertIn("Stripe signs in with WEAVE_TEST_STRIPE_KEY, which isn't set here (name only)", lines)
        with mock.patch.object(L.Loom, "lens_data", return_value=facts), \
                mock.patch.dict(os.environ, dict(self.env, WEAVE_TEST_STRIPE_KEY="sk_live_abc")):
            self.assertFalse([x for x in L.resume_checks(lm, None) if "Stripe" in x])


# ---------------------------------------------------------------- STATUS.md

class StatusTests(Case):
    def test_rebuilt_gitignored_every_section_and_redacted(self):
        self.env["MY_SERVICE_TOKEN"] = "zq9-very-secret-value-77"
        self.ticket("auth", 1, "Login zq9-very-secret-value-77")
        self.loom("thread", "auth", "--approve")
        p = self.repo / ".orchestrator" / "STATUS.md"
        self.assertTrue(p.exists())
        self.assertIn("STATUS.md", (self.repo / ".orchestrator" / ".gitignore").read_text())
        self.assertNotIn("STATUS.md", sh("git status --porcelain --ignored=no", self.repo))
        text = p.read_text()
        for sec in ST.SECTIONS[1:]:
            self.assertIn(f"## {sec}", text)
        self.assertNotIn("## Paused", text)
        self.assertNotIn("zq9-very-secret-value-77", text)
        self.loom("tie", "--reason", "holiday")
        text = p.read_text()
        self.assertIn("## Paused", text)
        self.assertIn("holiday", text)
        self.assertNotIn("zq9-very-secret-value-77", text)
        self.assertIn("Docker not found: runtime checks skipped", text)

    def test_no_environment_values(self):
        self.env["SOME_PLAIN_SETTING"] = "value-that-must-not-show-42"
        self.plan_two()
        self.loom("tie")
        self.assertNotIn("value-that-must-not-show-42", (self.repo / ".orchestrator" / "STATUS.md").read_text())

    def test_build_is_pure(self):
        text = ST.build({"project": "p", "tickets": {}, "features": []}, {})
        for sec in ST.SECTIONS[1:]:
            self.assertIn(f"## {sec}", text)


# ---------------------------------------------------------------- Compose isolation

class ComposeTests(Case):
    COMPOSE = "services:\n  db:\n    image: postgres:16\n    ports:\n      - \"5432:5432\"\n    volumes:\n      - data:/var/lib/postgresql/data\nvolumes:\n  data:\n"

    def test_a_ticket_uses_the_stacks_whose_folder_holds_its_owns(self):
        cf = {"compose.yml": {"dir": ""}, "api/compose.yml": {"dir": "api"}, "api-gateway/compose.yml": {"dir": "api-gateway"}}
        self.assertEqual(runtime.stack(cf, ["api/x.py"]), ["api/compose.yml", "compose.yml"])
        self.assertEqual(runtime.stack(cf, ["api"]), ["api/compose.yml", "compose.yml"])       # not api-gateway
        self.assertEqual(runtime.stack(cf, ["ap*"]), sorted(cf))                               # a glob reaches both
        self.assertEqual(runtime.stack({"src/ab/compose.yml": {"dir": "src/ab"}}, ["src/a"]), [])
        self.assertEqual(runtime.stack({"src/ab/compose.yml": {"dir": "src/ab"}}, ["src"]), ["src/ab/compose.yml"])

    def test_names_for_every_worktree(self):
        self.assertEqual(runtime.project_name("proj", "auth-01"), "proj-auth-01")
        self.assertEqual(runtime.project_name("proj", "auth-01--can-fail"), "proj-auth-01-canfail")
        self.assertEqual(runtime.project_name("proj", "auth--integration"), "proj-auth-integration")
        self.assertEqual(runtime.project_name("My.Repo", "x-01"), "my-repo-x-01")

    def test_project_name_in_commands_and_launches_only_with_a_compose_file(self):
        self.fake_docker()
        self.ticket("auth", 1, "Login form", owns="src/login_form.py, tests/test_login_form.py, compose.yml",
                    verify='test -f src/login_form.py && test "$COMPOSE_PROJECT_NAME" = proj-auth-01')
        self.loom("thread", "auth", "--approve")
        brief = self.loom("shuttle", "auth/01")
        self.assertNotIn("COMPOSE_PROJECT_NAME", brief)   # no compose file yet
        lm = self.lm()
        hub = workspace.hub(self.repo)
        with mock.patch.dict(os.environ, self.env):
            self.assertNotIn("COMPOSE_PROJECT_NAME", lm.cmd_env(hub, self.wt("auth/01")))
        self.implement("auth/01", {"src/login_form.py": "x = 1\n", "compose.yml": self.COMPOSE})
        lm = self.lm()
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(lm.cmd_env(hub, self.wt("auth/01"))["COMPOSE_PROJECT_NAME"], "proj-auth-01")
            self.assertNotIn("COMPOSE_PROJECT_NAME", lm.cmd_env(hub, self.repo))   # the main checkout: untouched
            self.assertIn("export COMPOSE_PROJECT_NAME=proj-auth-01",
                          "\n".join(L.stack_line(lm, self.wt("auth/01"), hub)))
        out = self.loom("inspect", "auth/01")   # Verify passes only when loom set the variable
        self.assertNotIn("✗", out.split("can fail")[0])
        self.set_config("isolate = true", "isolate = false")
        with mock.patch.dict(os.environ, self.env):
            self.assertNotIn("COMPOSE_PROJECT_NAME", self.lm().cmd_env(hub, self.wt("auth/01")))

    def frontier(self) -> list[str]:
        return [x.split("\t")[0] for x in self.loom("shuttle", "--frontier").splitlines() if "\t" in x]

    def two(self):
        self.ticket("auth", 1, "Login form")
        self.ticket("auth", 2, "Signup form")
        return self.loom("thread", "auth", "--approve")

    def test_shared_host_ports_conflict_and_a_port_variable_lifts_it(self):
        self.fake_docker()
        self.commit("compose.yml", self.COMPOSE)
        out = self.two()
        self.assertIn("auth/01 and auth/02 both publish host port 5432", out)
        self.assertEqual(self.frontier(), ["auth/01"])
        self.commit("compose.yml", self.COMPOSE.replace('"5432:5432"', '"${WEAVE_PORT_5432:-5432}:5432"'))
        self.assertEqual(self.frontier(), ["auth/01", "auth/02"])
        self.loom("shuttle", "auth/01")
        self.loom("shuttle", "auth/02")
        hub = workspace.hub(self.repo)
        with mock.patch.dict(os.environ, self.env):
            lm = self.lm()
            e1, e2 = lm.cmd_env(hub, self.wt("auth/01")), lm.cmd_env(hub, self.wt("auth/02"))
        self.assertEqual((e1["WEAVE_PORT_5432"], e2["WEAVE_PORT_5432"]), ("5432", "5532"))   # P + 100 × slot
        self.assertNotIn("WEAVE_PORT_OFFSET", e2)
        with mock.patch.dict(os.environ, self.env):
            line = "\n".join(L.stack_line(lm, self.wt("auth/02"), hub))
        self.assertIn("WEAVE_PORT_5432=5532", line)

    def test_a_port_that_would_pass_65535_waits_under_the_port_rule(self):
        self.fake_docker()
        self.commit("compose.yml", self.COMPOSE.replace('"5432:5432"', '"${WEAVE_PORT_65500:-65500}:5432"'))
        self.two()
        self.loom("shuttle", "auth/01")                      # slot 0: 65500 itself
        self.assertEqual(self.frontier(), [])                # auth/02's slot would give 65600
        out = self.loom("thread", "auth")
        self.assertIn("WEAVE_PORT_65500 would pass port 65535", out)
        self.assertEqual(runtime.port_env({65500, 8080}, 1), ({"WEAVE_PORT_8080": "8180"}, [65500]))

    def test_isolate_false_turns_off_clashes_and_compose_down(self):
        calls = self.fake_docker()
        self.commit("compose.yml", self.COMPOSE)
        self.set_config("isolate = true", "isolate = false")
        out = self.two()
        self.assertNotIn("both publish", out)
        self.assertEqual(self.frontier(), ["auth/01", "auth/02"])
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin="fine")
        self.loom("bind", "auth/01")
        self.assertNotIn("down", calls.read_text() if calls.exists() else "")

    def test_each_warning_makes_its_ticket_run_alone(self):
        self.fake_docker()
        for extra in ("    container_name: fixed-db\n", "    volumes:\n      - /var/data:/data\n"):
            with self.subTest(extra=extra.strip()):
                self.commit("compose.yml", "services:\n  db:\n    image: postgres:16\n" + extra)
                out = self.two()
                self.assertIn("Tickets using this stack run one at a time", out)
                self.assertEqual(self.frontier(), ["auth/01"])
        self.commit("compose.yml", "services:\n  db:\n    image: x\n    networks: [outer]\nnetworks:\n  outer:\n    external: true\n")
        self.assertEqual(self.frontier(), ["auth/01"])
        self.commit("compose.yml", "services:\n  db:\n    image: x\n")   # nothing shared: both run
        self.assertEqual(self.frontier(), ["auth/01", "auth/02"])

    def test_bind_runs_down_without_v_and_records_the_volumes(self):
        calls = self.fake_docker()
        self.commit("compose.yml", self.COMPOSE)
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n", "tests/test_login_form.py": "pass\n"})
        self.loom("inspect", "auth/01")
        self.assertIn("compose -p proj-auth-01-canfail down", calls.read_text())   # the can-fail check's own project
        self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin="fine")
        out = self.loom("bind", "auth/01")
        log = calls.read_text()
        self.assertIn("compose -p proj-auth-01 down", log)
        self.assertIn("compose -p proj-auth-integration down", log)
        self.assertFalse([x for x in log.splitlines() if "down" in x and re.search(r"(^| )-v( |$)|--volumes", x)])
        self.assertIn("kept its volumes proj-auth-01_data", out)
        self.assertEqual(self.lm().volumes_left(), [{"project": "proj-auth-01", "volumes": ["proj-auth-01_data"]}])
        self.assertIn("proj-auth-01: proj-auth-01_data", (self.repo / ".orchestrator/STATUS.md").read_text())
        self.assertNotIn("volume rm", log)
        self.loom("bind", "--remove-volumes", "proj-auth-01")
        self.assertIn("volume rm proj-auth-01_data", calls.read_text())
        self.assertEqual(self.lm().volumes_left(), [])

    def test_no_docker_skips_everything(self):
        self.commit("compose.yml", self.COMPOSE.replace("    image", "    container_name: x\n    image"))
        out = self.two()
        self.assertNotIn("one at a time", out)
        self.assertEqual(self.frontier(), ["auth/01", "auth/02"])
        self.loom("shuttle", "auth/01")
        with mock.patch.dict(os.environ, self.env):
            self.assertNotIn("COMPOSE_PROJECT_NAME", self.lm().cmd_env(workspace.hub(self.repo), self.wt("auth/01")))
        self.assertIn("Docker not found", (self.repo / ".orchestrator/STATUS.md").read_text())

    def test_compose_facts_reads_ports_and_warnings(self):
        d = Path(self.tmp.name) / "cf"
        d.mkdir()
        (d / "compose.yml").write_text(
            "services:\n  a:\n    container_name: fixed\n    ports:\n      - \"127.0.0.1:8080-8081:80-81\"\n      - 9000\n"
            "      - target: 80\n        published: 7000\n    volumes:\n      - ./src:/src\n      - ../outside:/o\n"
            "volumes:\n  ext:\n    external: true\n")
        f = nodes.compose_facts(d, ["compose.yml"])["compose.yml"]
        self.assertEqual(f["ports"], [7000, 8080, 8081])
        self.assertEqual(len(f["warnings"]), 3)
        self.assertEqual(f["services"], ["a"])
        (d / "compose.yml").write_text('services:\n  a:\n    ports:\n      - "${WEAVE_PORT_5432:-5432}:5432"\n'
                                       '      - target: 80\n        published: ${WEAVE_PORT_8080:-8080}\n      - "9090:90"\n')
        f = nodes.compose_facts(d, ["compose.yml"])["compose.yml"]
        self.assertEqual((f["ports"], f["opted"]), ([9090], [5432, 8080]))


# ---------------------------------------------------------------- the multi-repo layout

def git_repo(p: Path, files: dict[str, str] | None = None) -> Path:
    p.mkdir(parents=True)
    sh("git init -q -b main && git config user.email t@t && git config user.name t", p)
    for rel, text in (files or {"README.md": "x\n"}).items():
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_text(text)
    sh("git add -A && git commit -qm init", p)
    return p


class SiblingTests(unittest.TestCase):
    def test_finds_each_manifest_kind_and_only_git_repos(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            for n in ("a", "b", "c", "d", "e"):
                git_repo(base / n)
            (base / "plain").mkdir()
            web = git_repo(base / "web", {
                "compose.yml": "services:\n  api:\n    build: ../a\n  w:\n    build:\n      context: ../plain\n",
                "package.json": '{"dependencies": {"x": "file:../b"}}\n',
                "py/pyproject.toml": '[tool.uv.sources]\nc = { path = "../../c" }\n',
                "go.mod": "module w\nreplace example.com/d => ../d\n",
                "Cargo.toml": '[dependencies]\ne = { path = "../e" }\n'})
            found = workspace.siblings(web)
            self.assertEqual([x["name"] for x in found], ["a", "b", "c", "d", "e"])
            self.assertEqual(found[0]["via"], "compose.yml:3")


class LayoutTests(Case):
    def setUp(self):
        super().setUp()
        sh("git add -A && git commit -qm weave", self.repo)
        (self.base / "other-project").mkdir()              # their common folder holds more than them
        self.api = git_repo(self.base / "api").resolve()
        self.acme = self.base.resolve() / "acme"
        self.here = self.repo.resolve()

    def plan(self, *extra, ok=True):
        return self.loom("workspace", "plan", str(self.api), "--parent", str(self.acme), *extra, ok=ok)

    def test_plan_prints_the_steps(self):
        self.commit("compose.yml", "services:\n  api:\n    build: ../api\n")
        self.assertIn("siblings: api", self.loom("pattern"))
        out = self.loom("workspace", "plan")
        self.assertIn("Name a new parent folder", out)
        out = self.plan()
        for want in (f"mv {system.quote(self.here)} {system.quote(self.acme / 'proj')}", "git init", "/proj/", "/api/", "/proj.weave/",
                     "weave settings project --repo api=api --repo proj=proj", "--apply"):
            self.assertIn(want, out)
        self.assertFalse(self.acme.exists())   # printing never moves anything

    def test_apply_moves_worktrees_and_repairs_them_and_never_inits(self):
        self.plan_two()
        self.loom("shuttle", "auth/01")
        sh("git add -A && git commit -qm plan", self.repo)
        self.assertIn("Sessions running", self.plan("--apply", ok=False))
        self.loom("cut", "auth/01", "--reason", "test")       # no live Claim now
        sh("git add -A && git commit -qm cut", self.repo)
        (self.repo / "dirty.txt").write_text("x\n")
        self.assertIn("uncommitted", self.plan("--apply", ok=False))
        (self.repo / "dirty.txt").unlink()
        if system.WINDOWS:           # the folder can't move while something works in it, as this loom does
            with subprocess.Popen([sys.executable, "-c", "input()"], cwd=self.repo, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
                self.assertIn("not moving anything: a program or a terminal has", self.plan("--apply", ok=False))
                p.stdin.write(b"\n")
            self.assertTrue(self.api.exists())
        out = self.plan("--apply")
        self.assertIn("moved", out)
        self.assertFalse(self.repo.exists())
        new_wt = self.acme / "proj.weave" / "auth-01"
        self.assertTrue(new_wt.exists())
        self.assertEqual(sh("git rev-parse --abbrev-ref HEAD", new_wt).strip(), "weave/auth-01")   # repaired
        self.assertIn(slash(new_wt.resolve()), sh("git worktree list --porcelain -z", self.acme / "proj"))
        self.assertFalse((self.acme / ".git").exists())   # loom never runs git init
        self.assertIn("isn't a git repo yet", out)

    def test_apply_refuses_two_repos_with_one_name(self):
        twin = git_repo(self.base / "other-project" / "proj").resolve()
        out = self.loom("workspace", "plan", str(twin), "--parent", str(self.acme), "--apply", ok=False)
        self.assertIn("share a folder name", out)
        self.assertTrue(self.repo.exists())
        self.assertFalse(self.acme.exists())

    def test_warp_repo_outside_the_hub_recommends_the_layout(self):
        out = self.loom("warp", "--repo", f"api={self.api}", ok=False)
        self.assertIn("must be a folder inside the group's folder", out)
        self.assertIn(f"mv {system.quote(self.api)} {system.quote(self.here / 'api')}", out)


class SessionNameTests(unittest.TestCase):
    def test_titles_and_herdr_names(self):
        self.assertEqual(H.session_title("acme-api", "auth/03", "reviewer"), "acme-api — auth/03 — Reviewer")
        self.assertEqual(H.herdr_session("acme-api", "auth/03", "reviewer"), "acme-api-auth-03-rev")
        self.assertEqual(H.herdr_session("acme-api", "auth/03", "implementer", 2), "acme-api-auth-03-imp-d2")
        long = H.herdr_session("a-really-long-repository-name", "authentication-flow/12", "test-author", 3)
        self.assertRegex(long, r"^[a-z][a-z0-9_-]{0,31}$")
        self.assertNotEqual(long, H.herdr_session("a-really-long-repository-name", "authentication-flow/12", "test-author", 4))


if __name__ == "__main__":
    unittest.main()
