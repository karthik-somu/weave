"""v0.17 (ADR-0020, Stage B): Nodes, the Deployment and Runs on tables, environments, the model pass and Impact."""
from __future__ import annotations

import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_loom import LOOM, LoomTestCase, sh  # noqa: E402

sys.path.insert(0, str(LOOM.parent))
import draft  # noqa: E402
import lenses  # noqa: E402
import nodes  # noqa: E402

COMPOSE = textwrap.dedent("""\
    services:
      api:
        build: ./api
        ports:
          - "8000:8000"
        depends_on:
          db:
            condition: service_healthy
        environment:
          DATABASE_URL: postgres://db/app   # a comment
      db:
        image: postgres:16
        ports: ["5432:5432"]
      worker:
        build:
          context: ./worker
          dockerfile: Dockerfile.worker
        depends_on: [db, api]
        environment:
          - QUEUE=jobs
    volumes:
      data: {}
    """)

COMPOSE_PROD = textwrap.dedent("""\
    services:
      api:
        image: ghcr.io/acme/api:1
    """)

WORKFLOW = textwrap.dedent("""\
    name: deploy
    on: push
    jobs:
      test:
        runs-on: ubuntu-latest
        steps:
          - run: make test
      deploy:
        runs-on: ubuntu-latest
        environment:
          name: production
        steps:
          - uses: actions/checkout@v4
          - working-directory: web
            run: gcloud run deploy web-svc --source .
    """)

MAP = textwrap.dedent("""\
    # Weave map: shop

    ## Components

    | Component | Type | Purpose | Paths | Status | Also called |
    |---|---|---|---|---|---|
    | API | code | routes | `api/**` | built | backend |
    | Worker | code | jobs | `worker/**` | built | |
    | Web | code | pages | `web/**` | built | site |
    | Deploy | infra | ships it | `compose*.yml`, `.github/**`, `infra/**`, `k8s/**` | built | |

    ## Edges

    | From | To | Label | Evidence |
    |---|---|---|---|
    | Web | API | fetches orders from | |
    """)


def write(root: Path, files: dict[str, str]) -> None:
    for f, body in files.items():
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)


REPO = {
    "compose.yml": COMPOSE,
    "compose.prod.yml": COMPOSE_PROD,
    "api/Dockerfile": "FROM python:3.12\nWORKDIR /app\nCOPY . /app\nCMD python app.py\n",
    "api/app.py": "import os\nprint(os.environ['DATABASE_URL'])\n",
    "worker/Dockerfile.worker": "FROM python:3.12 AS build\nCOPY jobs.py /w/\nFROM python:3.12-slim\nCOPY --from=build /w /w\n",
    "worker/jobs.py": "print('jobs')\n",
    "web/Dockerfile": "FROM node:20\nCOPY src ./src\n",
    "web/src/app.ts": "const where = process.env.K_SERVICE;\nexport default where;\n",
    ".github/workflows/deploy.yml": WORKFLOW,
    ".env.staging": "SECRET=never-read\n",
    "infra/prod.tfvars": 'region = "eu"\n',
    "infra/main.tf": 'resource "google_cloud_run_service" "web" {\n  name = "web-svc"\n}\n',
}


def scan_repo(root: Path, text: str = MAP) -> tuple[dict, dict]:
    m = draft.parse(text)
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    owned, _, _ = draft.assign(files, m["components"], root)
    return nodes.scan(root, files, m["components"], owned, lenses.SOURCE_EXT, repo="shop"), m


class ComposeTests(unittest.TestCase):
    def test_the_simple_parts_of_a_compose_file_are_read_line_by_line(self):
        s = nodes.compose_services(COMPOSE.splitlines())
        self.assertEqual(sorted(s), ["api", "db", "worker"])
        self.assertEqual(s["api"]["build"], "./api")
        self.assertEqual(s["api"]["ports"], ["8000:8000"])
        self.assertEqual(s["api"]["depends_on"], ["db"])  # the condition under it is not a service
        self.assertEqual(s["api"]["env"], ["DATABASE_URL"])
        self.assertEqual(s["db"]["image"], "postgres:16")
        self.assertEqual(s["db"]["ports"], ["5432:5432"])
        self.assertEqual(s["worker"]["build"], "./worker")
        self.assertEqual(s["worker"]["dockerfile"], "Dockerfile.worker")
        self.assertEqual(s["worker"]["depends_on"], ["db", "api"])
        self.assertEqual(s["worker"]["env"], ["QUEUE"])
        self.assertEqual(s["api"]["line"], 2)

    def test_environment_names_come_from_file_names_and_ci_jobs(self):
        self.assertEqual(nodes.compose_env("deploy/compose.prod.yml"), "prod")
        self.assertEqual(nodes.compose_env("docker-compose.staging.yaml"), "staging")
        self.assertIsNone(nodes.compose_env("docker-compose.override.yml"))
        self.assertIsNone(nodes.compose_env("compose.yml"))
        self.assertEqual(nodes.env_name("production"), "prod")
        self.assertIsNone(nodes.env_name("${{ inputs.env }}"))
        jobs = nodes.ci_jobs(".github/workflows/deploy.yml", WORKFLOW.splitlines())
        self.assertEqual([j["name"] for j in jobs], ["test", "deploy"])
        self.assertEqual(jobs[1]["env"], "prod")
        self.assertEqual(jobs[1]["deploys"][0]["name"], "web-svc")
        self.assertEqual(jobs[1]["dirs"], [("web", 14)])


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write(self.root, REPO)

    def tearDown(self):
        self.tmp.cleanup()

    def test_free_facts_give_nodes_runs_on_and_environments_with_evidence(self):
        got, _ = scan_repo(self.root)
        by = {n["name"]: n for n in got["nodes"]}
        self.assertEqual(got["envs"], ["prod", "staging"])  # compose.prod.yml, production in CI, prod.tfvars, .env.staging
        self.assertEqual(by["prod"]["is"], "environment")
        self.assertEqual(by["staging"]["is"], "environment")
        self.assertEqual(by["api"]["is"], "container")
        self.assertEqual(by["api"]["defined_by"], "Deploy")
        self.assertTrue(by["api"]["evidence"].startswith("read: `compose.yml:2`"), by["api"])
        self.assertEqual(by["db"]["is"], "store")
        self.assertEqual(by["prod/api"]["inside"], "prod")
        self.assertEqual(by["prod/web-svc"]["inside"], "prod")
        self.assertEqual(by["web"]["is"], "container")  # a Dockerfile no compose file builds
        self.assertEqual(by["web"]["defined_by"], "Web")
        self.assertNotIn("worker (image)", by)  # compose builds it, so it is not a Node of its own
        runs = {(r["component"], r["node"]): r["evidence"] for r in got["runs_on"]}
        self.assertIn(("API", "api"), runs)
        self.assertIn("`api/Dockerfile:3`", runs[("API", "api")])
        self.assertIn(("API", "prod/api"), runs)  # the prod file overrides a service the base file builds
        self.assertIn(("Worker", "worker"), runs)
        self.assertIn(("Web", "web"), runs)
        self.assertIn(("Web", "prod/web-svc"), runs)  # the deploy job's working-directory
        self.assertNotIn(("API", "db"), runs)
        self.assertEqual(got["extra"]["api"]["depends_on"], ["db"])
        self.assertIn("never-read", (self.root / ".env.staging").read_text())  # the file exists…
        self.assertNotIn("SECRET", json.dumps(got))  # …but only its name was used

    def test_a_platform_variable_read_by_code_joins_the_deploy_node_for_that_platform(self):
        write(self.root, {".github/workflows/deploy.yml": WORKFLOW.replace("gcloud run deploy web-svc --source .", "echo hi")})
        got, _ = scan_repo(self.root)
        runs = {(r["component"], r["node"]): r["evidence"] for r in got["runs_on"]}
        self.assertEqual(runs[("Web", "Cloud Run")], "read: `web/src/app.ts:1`")
        self.assertEqual({n["name"]: n["is"] for n in got["nodes"]}["Cloud Run"], "container")

    def test_a_platform_variable_named_only_in_a_test_file_makes_no_node(self):
        write(self.root, {
            ".github/workflows/deploy.yml": WORKFLOW.replace("gcloud run deploy web-svc --source .", "echo hi"),
            "web/src/app.ts": "export default 1;\n",
            "web/tests/app.ts": "process.env.K_SERVICE = 'x';\n",
            "web/src/app.test.ts": "process.env.VERCEL_ENV = 'preview';\n",
        })
        got, _ = scan_repo(self.root)
        self.assertFalse({"Cloud Run", "Vercel"} & {n["name"] for n in got["nodes"]}, got["nodes"])

    def test_a_built_database_is_a_store_and_a_copied_build_output_means_the_context_code(self):
        write(self.root, {
            "compose.yml": "services:\n  pg:\n    build:\n      context: ./api\n      dockerfile: db/Dockerfile\n"
                           "  api:\n    build: ./api\n",
            "api/db/Dockerfile": "FROM postgres:17\n",
            "api/Dockerfile": "FROM eclipse-temurin:21\nCOPY build/libs/app.jar /app.jar\n",  # made by a build, not in git
            ".github/workflows/release.yml": "jobs:\n  ship:\n    environment: release\n    steps:\n      - run: ./gradlew assemble\n",
        })
        (self.root / ".github/workflows/deploy.yml").unlink()
        got, _ = scan_repo(self.root)
        by = {n["name"]: n for n in got["nodes"]}
        self.assertEqual(by["pg"]["is"], "store")
        runs = {(r["component"], r["node"]): r["evidence"] for r in got["runs_on"]}
        self.assertNotIn(("API", "pg"), runs)
        self.assertEqual(runs[("API", "api")], "read: `compose.yml:7`, `api/Dockerfile:2`")
        self.assertNotIn("release", got["envs"])  # a job that only builds is no deployment

    def test_no_environments_means_no_environment_nodes(self):
        for f in ("compose.prod.yml", ".env.staging", "infra/prod.tfvars"):
            (self.root / f).unlink()
        write(self.root, {".github/workflows/deploy.yml": WORKFLOW.replace("name: production", "name: ${{ inputs.env }}")})
        got, _ = scan_repo(self.root)
        self.assertEqual(got["envs"], [])
        self.assertFalse(any(n["is"] == "environment" for n in got["nodes"]))
        self.assertTrue(all(not n["inside"] for n in got["nodes"]))


class MergeTests(unittest.TestCase):
    def test_read_rows_are_re_read_and_user_and_cited_rows_are_kept(self):
        text = MAP + textwrap.dedent("""
            ## Deployment

            | Node | Is | Inside | Defined by | Evidence |
            |---|---|---|---|---|
            | api | container | | Deploy | read: `compose.yml:2` |
            | old | container | | Deploy | read: `compose.yml:40` |
            | laptop | host | | | my machine |
            | prod/k8s | cluster | prod | Deploy | cited: `k8s/prod.yaml:3` (`prod-cluster`) |

            ## Runs on

            | Component | Node | Evidence |
            |---|---|---|
            | API | old | read: `compose.yml:40` |
            | Web | laptop | |
            """)
        m = draft.parse(text)
        self.assertEqual([n["origin"] for n in m["nodes"]], ["read", "read", "user", "cited"])
        fresh = {"nodes": [{"name": "api", "is": "container", "inside": "", "defined_by": "Deploy", "evidence": "read: `compose.yml:3`"},
                           {"name": "db", "is": "store", "inside": "", "defined_by": "Deploy", "evidence": "read: `compose.yml:9`"}],
                 "runs_on": [{"component": "API", "node": "api", "evidence": "read: `compose.yml:3`"}]}
        ns, rs, notes = nodes.merge(m["nodes"], m["runs_on"], fresh)
        self.assertEqual([n["name"] for n in ns], ["api", "laptop", "prod/k8s", "db"])
        self.assertEqual(ns[0]["evidence"], "read: `compose.yml:3`")
        self.assertEqual([(r["component"], r["node"]) for r in rs], [("Web", "laptop"), ("API", "api")])
        self.assertTrue(any("old: dropped" in x for x in notes), notes)
        out = draft.parse(nodes.replace(text, ns, rs))
        self.assertEqual(len(out["nodes"]), 4)
        self.assertEqual(out["nodes"][1]["evidence"], "my machine")  # a user's words, exactly as written
        self.assertEqual(out["components"][0]["name"], "API")

    def test_validate_errors_on_unknown_is_and_warns_on_user_rows_that_name_what_is_gone(self):
        ns = [{"name": "a", "is": "vm", "inside": "", "defined_by": "", "evidence": "", "origin": "user", "stale": False},
              {"name": "b", "is": "host", "inside": "gone", "defined_by": "Nope", "evidence": "", "origin": "user", "stale": False}]
        rs = [{"component": "Ghost", "node": "b", "evidence": "", "origin": "user", "stale": False},
              {"component": "API", "node": "nowhere", "evidence": "read: `x:1`", "origin": "read", "stale": False}]
        errors, warnings = nodes.validate(ns, rs, {"API"})
        self.assertTrue(any("unknown Is 'vm'" in e for e in errors), errors)
        self.assertTrue(any("Inside 'gone'" in w for w in warnings), warnings)
        self.assertTrue(any("Defined by 'Nope'" in w for w in warnings), warnings)
        self.assertTrue(any("'Ghost | b'" in w for w in warnings), warnings)
        self.assertFalse(any("nowhere" in w for w in warnings))  # loom's own rows are fixed by re-reading, not warned on


class LoomNodesTests(LoomTestCase):
    def build(self, files: dict[str, str] | None = None) -> Path:
        r = self.base / "shop"
        write(r, dict(REPO, **(files or {})))
        write(r, {"k8s/prod.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: prod-cluster\n"
                  "spec:\n  template:\n    spec:\n      containers:\n        - image: ghcr.io/acme/backend:1\n"})
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        (r / ".orchestrator").mkdir()
        (r / ".orchestrator/weave-map.md").write_text(MAP)
        self.loom("warp", cwd=r)
        return r

    def map(self, r: Path) -> dict:
        return draft.parse((r / ".orchestrator/weave-map.md").read_text())

    def lens(self, r: Path) -> dict:
        return json.loads((r / ".orchestrator/lenses.json").read_text())["data"]

    def test_draft_fills_the_tables_keeps_user_rows_and_warns_on_gone_names(self):
        r = self.build()
        out = self.loom("draft", cwd=r)
        self.assertIn("Node api (container): added", out)
        self.assertIn("3 Terraform, Helm or Kubernetes files could add Nodes", out)  # main.tf, prod.tfvars, k8s/prod.yaml
        text = (r / ".orchestrator/weave-map.md").read_text()
        self.assertIn("## Deployment", text)
        self.assertLess(text.index("## Edges"), text.index("## Deployment"))
        self.assertLess(text.index("## Runs on"), text.index("## Diagram"))
        self.assertNotIn("prod-cluster", text.split("## Diagram")[1])  # no Node in the Mermaid diagram
        m = self.map(r)
        self.assertIn(("API", "api"), [(x["component"], x["node"]) for x in m["runs_on"]])
        # the user's rows: kept exactly, even when they name something that is gone
        text = text.replace("| Component | Node | Evidence |\n|---|---|---|\n",
                            "| Component | Node | Evidence |\n|---|---|---|\n| Ghost | api | I said so |\n")
        text = text.replace("| Node | Is | Inside | Defined by | Evidence |\n|---|---|---|---|---|\n",
                            "| Node | Is | Inside | Defined by | Evidence |\n|---|---|---|---|---|\n| laptop | host | | | my machine |\n")
        (r / ".orchestrator/weave-map.md").write_text(text)
        out = self.loom("draft", cwd=r)
        self.assertIn("your Runs on row 'Ghost | api' names a Component that is not on the Weave map", out)
        text2 = (r / ".orchestrator/weave-map.md").read_text()
        self.assertIn("| Ghost | api | I said so |", text2)
        self.assertIn("| laptop | host | | | my machine |", text2)
        # an unknown Is is an error, like an unknown Type
        (r / ".orchestrator/weave-map.md").write_text(text2.replace("| laptop | host |", "| laptop | vm |"))
        self.assertIn("unknown Is 'vm'", self.loom("draft", cwd=r, ok=False))

    def test_mend_re_reads_free_rows_and_the_lens_shows_freshness(self):
        r = self.build()
        self.loom("draft", cwd=r)
        data = self.lens(r)["deploy"]
        self.assertEqual(data["envs"], ["prod", "staging"])
        self.assertEqual(data["fresh"]["nodes"]["behind"], 0)
        self.assertEqual({n["name"]: n["env"] for n in data["nodes"]}["prod/api"], "prod")
        self.assertEqual({n["name"]: n["ports"] for n in data["nodes"] if n["name"] == "api"}["api"], ["8000:8000"])
        write(r, {"compose.yml": COMPOSE.replace("  db:\n    image: postgres:16\n", "  cache:\n    image: redis:7\n")})
        sh("git add . && git commit -qm swap", r)
        pat = self.loom("pattern", cwd=r)
        self.assertIn("deployment · Nodes", pat)
        self.assertIn("to re-read", pat)
        out = self.loom("mend", cwd=r)
        self.assertIn("deployment: Node db: dropped", out)
        self.assertIn("deployment: Node cache (store): added", out)
        names = [n["name"] for n in self.map(r)["nodes"]]
        self.assertIn("cache", names)
        self.assertNotIn("db", names)
        self.assertEqual(self.lens(r)["deploy"]["fresh"]["nodes"]["behind"], 0)
        html = (r / ".orchestrator/dashboard.html").read_text()
        self.assertIn('runs: ["Runs on"', html)
        self.assertIn("a Node it runs on (click to select it)", html)

    def test_the_model_pass_is_checked_strictly_and_goes_stale(self):
        r = self.build()
        self.loom("draft", cwd=r)
        brief = self.loom("draft", "--nodes", cwd=r)
        self.assertIn("k8s/prod.yaml", brief)
        self.assertIn("infra/main.tf", brief)
        self.assertIn("Deployment | <Node> | <Is>", brief)
        props = r.parent / "nodes.txt"
        props.write_text("Deployment | prod-cluster | cluster | prod | Deploy | `k8s/prod.yaml:4` (`prod-cluster`)\n"
                         "Runs on | API | prod-cluster | `k8s/prod.yaml:9` (`backend`)\n"
                         "Deployment | web-svc | function | - | Deploy | `infra/main.tf:2` (`nothing-here`)\n"
                         "Runs on | Worker | prod-cluster | `k8s/prod.yaml:9` (`backend`)\n"
                         "Deployment | api | container | | Deploy | `k8s/prod.yaml:4` (`prod-cluster`)\n")
        out = self.loom("draft", "--node", str(props), cwd=r)
        self.assertIn("kept Node prod-cluster: cited: `k8s/prod.yaml:4` (`prod-cluster`)", out)
        self.assertIn("kept API runs on prod-cluster", out)  # `backend` is an Also called word of API
        self.assertIn("turned down Node web-svc: `infra/main.tf:2` doesn't contain `nothing-here`", out)
        self.assertIn("turned down Worker runs on prod-cluster: `backend` doesn't name Worker", out)
        self.assertIn("turned down Node api: already in the table (read), so not used", out)
        self.assertNotIn("could add Nodes", out)  # read once; not offered again until the files change
        m = self.map(r)
        row = next(n for n in m["nodes"] if n["name"] == "prod-cluster")
        self.assertEqual((row["origin"], row["inside"], row["defined_by"]), ("cited", "prod", "Deploy"))
        self.assertIn("deploy.json", (r / ".orchestrator/.gitignore").read_text())
        imp = self.lens(r)["impact"]["Deploy"]
        self.assertIn("prod-cluster", [i["name"] for i in imp["must"] if i["kind"] == "node"])
        self.assertIn("API", [i["name"] for i in imp["must"]])
        out = self.loom("unravel", "impact", "Deploy", cwd=r)
        self.assertIn("prod-cluster (Node)", out)
        api = self.lens(r)["impact"]["API"]
        self.assertIn("api", [i["name"] for i in api["fyi"] if i["kind"] == "node"])
        why = next(i for i in api["fyi"] if i["name"] == "Deploy")["why"][0]
        self.assertTrue(why.startswith("defines "), why)
        # the cited line changes: the row goes stale, leaves Impact, and the file is offered again
        write(r, {"k8s/prod.yaml": (r / "k8s/prod.yaml").read_text().replace("prod-cluster", "main-cluster")})
        out = self.loom("mend", cwd=r)
        self.assertIn("Node prod-cluster: stale (`prod-cluster` is no longer in `k8s/prod.yaml`)", out)
        self.assertIn("| stale: cited: `k8s/prod.yaml:4`", (r / ".orchestrator/weave-map.md").read_text())
        self.assertNotIn("prod-cluster", [i["name"] for i in self.lens(r)["impact"]["Deploy"]["must"]])
        self.assertIn("k8s/prod.yaml (a row citing it went stale)", self.loom("draft", "--nodes", cwd=r))

    def test_no_deployable_files_leaves_an_old_map_alone_and_the_switch_turns_it_off(self):
        r = self.base / "plain"
        write(r, {"api/app.py": "print(1)\n"})
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        (r / ".orchestrator").mkdir()
        (r / ".orchestrator/weave-map.md").write_text(
            "# Weave map: plain\n\n## Components\n\n| Component | Purpose | Paths | Status | Also called |\n"
            "|---|---|---|---|---|\n| API | routes | `api/**` | built | |\n\n## Edges\n\n| From | To | Label |\n|---|---|---|\n")
        self.loom("warp", cwd=r)
        self.loom("draft", cwd=r)
        self.assertNotIn("## Deployment", (r / ".orchestrator/weave-map.md").read_text())
        r2 = self.build()
        cfg = r2 / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text() + "\n[lenses]\ndeployment = \"off\"\n")
        self.loom("draft", cwd=r2)
        self.assertNotIn("## Deployment", (r2 / ".orchestrator/weave-map.md").read_text())
        self.assertIn("Nodes are off", self.loom("draft", "--nodes", cwd=r2))


if __name__ == "__main__":
    unittest.main()
