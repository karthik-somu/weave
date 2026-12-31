"""v0.18 (ADR-0020, Stage C): the Deployment picture, its Outside service facts and the dashboard tab."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_loom import LOOM, LoomTestCase, sh  # noqa: E402
from test_nodes import REPO, MAP, write  # noqa: E402

sys.path.insert(0, str(LOOM.parent))
import draft  # noqa: E402
import lenses  # noqa: E402
import nodes  # noqa: E402
import picture  # noqa: E402
import tapestry  # noqa: E402

SECRET = "s3cr3t-Value-0f-th3-key-xyz"
FCM = textwrap.dedent("""\
    package push

    object Fcm {
        val sa = System.getenv("APP_FCM_SERVICE_ACCOUNT")
        const val URL = "https://fcm.googleapis.com/v1/projects/x/messages:send"
        val claims = mapOf("scope" to "https://www.googleapis.com/auth/firebase.messaging")
    }
    """)
S3 = textwrap.dedent("""\
    import boto3
    import os
    s3 = boto3.client("s3", region_name="eu-west-1")
    key = os.environ["AWS_SECRET_ACCESS_KEY"]
    """)


def node(name, is_, inside="", env="", **kw):
    return dict({"name": name, "is": is_, "inside": inside, "defined_by": "", "evidence": "read: `x:1`", "origin": "read",
                 "stale": False, "env": env}, **kw)


def run(comp, nd, ev="read: `x:1`"):
    return {"component": comp, "node": nd, "evidence": ev, "origin": "read", "stale": False}


COMPS = {"components": [{"name": "API", "type": "code", "purpose": "routes"}, {"name": "Web", "type": "code", "purpose": "pages"},
                        {"name": "DB schema", "type": "data", "purpose": "tables"}],
         "edges": [{"from": "Web", "to": "API", "label": "fetches orders from"}]}
DEPLOY = {
    "nodes": [node("prod", "environment", env="prod"), node("prod/gke", "cluster", "prod", "prod"),
              node("prod/api", "container", "prod/gke", "prod", depends_on=["prod/db"]), node("prod/db", "store", "prod", "prod"),
              node("prod/web", "function", "prod", "prod"), node("staging", "environment", env="staging"),
              node("staging/api", "container", "staging", "staging"), node("laptop", "host"),
              node("prod/old", "container", "prod", "prod", stale=True)],
    "runs_on": [run("API", "prod/api"), run("Web", "prod/web"), run("API", "staging/api"), run("API", "laptop"),
                run("Web", "prod/old")],
    "envs": ["prod", "staging"],
}
SERVICES = [{"name": "Firebase", "kind": "messaging", "status": "found", "uses": [{"component": "API", "evidence": []}]},
            {"name": "Sentry", "kind": "monitoring", "status": "possible", "uses": [{"component": "API", "evidence": []}]},
            {"name": "Stripe", "kind": "payments", "status": "found", "uses": [{"component": "Worker", "evidence": []}]}]
FACTS = {"Firebase": {"endpoints": [{"value": "fcm.googleapis.com", "cite": "api/push.kt:5", "component": "API"}],
                      "regions": [], "keys": [{"value": "APP_FCM_SERVICE_ACCOUNT", "cite": "api/push.kt:4", "component": "API"}],
                      "scopes": [{"value": "https://www.googleapis.com/auth/firebase.messaging", "cite": "api/push.kt:6", "component": "API"}]}}


def blocks(dot: str) -> list[tuple[int, str]]:
    """(depth, line) for every line, depth counted in open subgraph braces."""
    out, d = [], 0
    for line in dot.splitlines():
        d -= line.count("}") if line.strip().startswith("}") else 0
        out.append((d, line))
        if "subgraph cluster" in line:
            d += 1
    return out


class FactsTests(unittest.TestCase):
    """Outside services show only what the repo cites: endpoint or region, and how we sign in, by name."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write(self.root, {"api/push.kt": FCM, "api/store.py": S3, "api/.env": f"APP_FCM_SERVICE_ACCOUNT={SECRET}\n",
                          "api/test/PushTest.kt": FCM})

    def tearDown(self):
        self.tmp.cleanup()

    def facts(self):
        files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        owned = {"API": files}
        svcs = lenses.find_services(self.root, files, owned, lenses.load_services())
        return picture.service_facts(self.root, files, owned, svcs), svcs

    def test_endpoint_key_name_and_scope_are_cited_and_never_a_value(self):
        f, svcs = self.facts()
        fb = f["Firebase"]
        self.assertEqual([(x["value"], x["cite"]) for x in fb["endpoints"]], [("fcm.googleapis.com", "api/push.kt:5")])
        self.assertEqual([(x["value"], x["cite"]) for x in fb["keys"]], [("APP_FCM_SERVICE_ACCOUNT", "api/push.kt:4")])
        self.assertEqual([x["value"] for x in fb["scopes"]], ["https://www.googleapis.com/auth/firebase.messaging"])
        self.assertNotIn(SECRET, json.dumps(f))

    def test_a_region_on_a_line_of_a_file_that_uses_the_service(self):
        f, _ = self.facts()
        aws = f["Amazon Web Services"]
        self.assertEqual([(x["value"], x["cite"]) for x in aws["regions"]], [("eu-west-1", "api/store.py:3")])
        self.assertEqual([x["value"] for x in aws["keys"]], ["AWS_SECRET_ACCESS_KEY"])

    def test_the_redactor_keeps_key_names_and_hides_a_value_that_slips_in(self):
        f, _ = self.facts()
        import redact
        r = redact.Redactor({"APP_FCM_SERVICE_ACCOUNT": SECRET})
        planted = dict(f["Firebase"], endpoints=[{"value": f"fcm.googleapis.com?key={SECRET}", "cite": "x:1"}])
        clean = json.dumps(r.clean_obj(planted))
        self.assertIn("APP_FCM_SERVICE_ACCOUNT", clean)
        self.assertNotIn(SECRET, clean)


class OverrideStoreTests(unittest.TestCase):
    def test_a_store_in_the_base_compose_file_stays_a_store_in_an_override_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write(root, {"compose.yml": "services:\n  db:\n    build: ./db\n", "db/Dockerfile": "FROM postgres:17\n",
                         "compose.prod.yml": "services:\n  db:\n    image: acme-db:1\n"})
            files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
            got = nodes.scan(root, files, [], {}, lenses.SOURCE_EXT, repo="x")
            self.assertEqual({n["name"]: n["is"] for n in got["nodes"]}["prod/db"], "store")


class SceneTests(unittest.TestCase):
    def test_nodes_nest_from_the_environment_down_and_components_sit_in_their_node(self):
        p = picture.build(COMPS, DEPLOY, SERVICES, FACTS)
        self.assertEqual(p["default"], "prod")
        self.assertEqual([e["env"] for e in p["envs"]], ["prod", "staging", ""])  # "" holds Nodes in no environment
        dot = p["pictures"]["prod"]["dot"]
        ids = p["pictures"]["prod"]["ids"]
        name = {v.get("node") or v.get("comp") or v.get("service"): k for k, v in ids.items() if "comp" not in v}
        depth = {}
        for d, line in blocks(dot):
            m = re.search(r'id="([dps]-\d+)"', line)
            if m:
                depth[m.group(1)] = d
        self.assertEqual(depth[name["prod"]], 0)  # a frame's own line sits at the depth around it
        self.assertEqual(depth[name["prod/gke"]], 1)
        self.assertEqual(depth[name["prod/api"]], 2)
        inst = next(k for k, v in ids.items() if v.get("comp") == "API")
        self.assertEqual(ids[inst]["node"], "prod/api")
        self.assertEqual(depth[inst], 3)  # the Component runs inside its Node's frame
        self.assertNotIn("prod/old", json.dumps(ids))  # a stale Node is left out
        self.assertNotIn("staging/api", json.dumps(ids))  # one environment at a time
        self.assertNotIn("laptop", json.dumps(ids))
        self.assertIn('shape=cylinder', next(l for l in dot.splitlines() if f'id="{name["prod/db"]}"' in l))

    def test_outside_services_sit_outside_every_environment_with_cited_facts_and_arrows_from_the_caller(self):
        p = picture.build(COMPS, DEPLOY, SERVICES, FACTS)
        dot, ids = p["pictures"]["prod"]["dot"], p["pictures"]["prod"]["ids"]
        sid = next(k for k, v in ids.items() if v.get("service") == "Firebase")
        line = next((d, l) for d, l in blocks(dot) if f'id="{sid}"' in l and "->" not in l)
        self.assertEqual(line[0], 0)  # at the top level: in no environment frame
        self.assertGreater(dot.index(line[1]), dot.rindex("\n  }"))  # after the last frame closes
        self.assertIn("fcm.googleapis.com", line[1])
        self.assertIn("APP_FCM_SERVICE_ACCOUNT", line[1])
        self.assertIn("firebase.messaging", line[1])
        self.assertIn("peripheries=2", line[1])  # a closed box
        self.assertNotIn("Sentry", dot)  # only possible: left out
        self.assertNotIn("Stripe", dot)  # used by no Component in this environment
        inst = next(k for k, v in ids.items() if v.get("comp") == "API")
        self.assertRegex(dot, rf'p{inst[2:]} -> s{sid[2:]} \[[^\]]*label="sends messages via"')
        # a map Edge between two Components here goes from the caller, with the map's words
        web = next(k for k, v in ids.items() if v.get("comp") == "Web")
        self.assertRegex(dot, rf'p{web[2:]} -> p{inst[2:]} \[[^\]]*label="fetches orders from"')
        self.assertIn("rank=sink", dot)

    def test_a_component_on_a_cluster_and_a_pod_inside_it_is_drawn_once_and_facts_come_from_what_is_drawn(self):
        dep = dict(DEPLOY, runs_on=DEPLOY["runs_on"] + [run("API", "prod/gke")])
        facts = {"Firebase": dict(FACTS["Firebase"], endpoints=FACTS["Firebase"]["endpoints"]
                                  + [{"value": "console.firebase.google.com", "cite": "tools/setup.sh:3", "component": "Tools"}])}
        p = picture.build(COMPS, dep, SERVICES, facts)["pictures"]["prod"]
        self.assertEqual([v["node"] for v in p["ids"].values() if v.get("comp") == "API"], ["prod/api"])
        self.assertNotIn("console.firebase.google.com", p["dot"])  # cited by a Component that isn't in this picture
        self.assertEqual(p["dot"].count(" -> s1 "), 1)

    def test_no_environment_named_gives_one_picture_and_no_rows_give_none(self):
        dep = {"nodes": [node("api", "container"), node("db", "store")], "runs_on": [run("API", "api")], "envs": []}
        p = picture.build(COMPS, dep, SERVICES, FACTS)
        self.assertEqual(p["default"], "")
        self.assertEqual([e["env"] for e in p["envs"]], [""])
        self.assertIsNone(picture.build(COMPS, {"nodes": [], "runs_on": [], "envs": []}, SERVICES, FACTS))
        self.assertIsNone(picture.build(COMPS, None, SERVICES, FACTS))

    def test_default_is_prod_then_production_like_then_the_first(self):
        dep = {"nodes": [node("dev", "environment", env="dev"), node("staging", "environment", env="staging")],
               "runs_on": [], "envs": ["dev", "staging"]}
        self.assertEqual(picture.build(COMPS, dep, [], {})["default"], "dev")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_vendored_graphviz_draws_it(self):
        p = picture.build(COMPS, DEPLOY, SERVICES, FACTS)
        js = textwrap.dedent("""\
            const Viz = require(process.argv[1]); let dot = ""; process.stdin.on("data", d => dot += d);
            process.stdin.on("end", async () => { const v = await Viz.instance(); process.stdout.write(v.renderString(dot, {format: "svg"})); });
            """)
        out = subprocess.run(["node", "-e", js, str(LOOM.parent / "vendor" / "viz-global.js")], input=p["pictures"]["prod"]["dot"],
                             capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('class="cluster dnode is&#45;environment"', out.stdout)
        self.assertIn("APP_FCM_SERVICE_ACCOUNT", out.stdout)


class LoomPictureTests(LoomTestCase):
    def build(self) -> Path:
        r = self.base / "shop"
        write(r, dict(REPO, **{"api/push.py": "import os\nkey = os.environ['STRIPE_SECRET_KEY']\n"
                               "URL = 'https://api.stripe.com/v1/charges'\n", "api/.env": f"STRIPE_SECRET_KEY={SECRET}\n",
                               "k8s/prod.yaml": "apiVersion: apps/v1\nkind: Deployment\n"}))
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        (r / ".orchestrator").mkdir()
        (r / ".orchestrator/weave-map.md").write_text(MAP)
        self.loom("warp", cwd=r)
        return r

    def state(self, r: Path) -> dict:
        js = (r / ".orchestrator/state.js").read_text()
        return json.loads(js[js.index("(") + 1: js.rindex(")")])

    def test_the_dashboard_gets_one_picture_per_environment_with_named_sign_in_and_no_values(self):
        r = self.build()
        self.loom("draft", cwd=r)
        self.loom("tapestry", cwd=r)
        st = self.state(r)
        pic = st["lenses"]["deploy"]["picture"]
        self.assertEqual(pic["default"], "prod")
        self.assertEqual({e["env"] for e in pic["envs"]}, {"prod", "staging", ""})
        self.assertIn("STRIPE_SECRET_KEY", json.dumps(pic))
        self.assertIn("api.stripe.com", pic["facts"]["Stripe"]["endpoints"][0]["value"])
        js = (r / ".orchestrator/state.js").read_text()
        self.assertNotIn(SECRET, js)
        html = (r / ".orchestrator/dashboard.html").read_text()
        self.assertTrue("deploy()" in html and "Beside the Weave map" in html)

    def test_no_deployment_rows_say_so_and_point_to_draft(self):
        write(self.repo, {"app/main.py": "print('hi')\n"})
        sh("git add . && git commit -qm app", self.repo)
        (self.repo / ".orchestrator/weave-map.md").write_text(
            "# Weave map: proj\n\n## Components\n\n| Component | Type | Purpose | Paths | Status | Also called |\n"
            "|---|---|---|---|---|---|\n| App | code | says hi | `app/**`, `*.md`, `docs/**`, `AGENTS.md`, `CLAUDE.md` | built | |\n\n"
            "## Edges\n\n| From | To | Label | Evidence |\n|---|---|---|---|\n")
        self.loom("draft")
        st = self.state(self.repo)
        self.assertIsNone((st["lenses"]["deploy"] or {}).get("picture"))
        html = tapestry.render(st)
        self.assertTrue("No Deployment rows yet" in html)
        self.assertTrue("weave map draw --nodes" in html)

if __name__ == "__main__":
    unittest.main()
