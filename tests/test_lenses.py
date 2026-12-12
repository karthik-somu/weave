"""Tests for lenses.py: links found by code alone (ADRs 0012, 0013). Stdlib unittest, no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_loom import LOOM, LoomTestCase, map_md, sh  # noqa: E402

sys.path.insert(0, str(LOOM.parent))
import draft  # noqa: E402
import lenses  # noqa: E402


def write(root: Path, files: dict[str, str]) -> None:
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)


class ImportGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_python_js_and_go_imports_resolve_inside_the_repo(self):
        write(self.root, {
            "app/__init__.py": "", "app/api.py": "from app import store\nfrom .util import helper\nimport requests\n",
            "app/store.py": "X = 1\n", "app/util.py": "def helper(): pass\n",
            "web/main.ts": "import { x } from './lib/x'\nimport React from 'react'\n", "web/lib/x.ts": "export const x = 1\n",
            "go.mod": "module example.com/svc\n\ngo 1.22\n",
            "cmd/run.go": 'package main\n\nimport (\n  "fmt"\n  "example.com/svc/internal/db"\n)\n',
            "internal/db/db.go": "package db\n",
        })
        files = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file())
        pairs, methods = lenses.import_graph(self.root, files)
        self.assertIn(("app/api.py", "app/store.py"), pairs)  # absolute, via ast
        self.assertIn(("app/api.py", "app/util.py"), pairs)  # relative
        self.assertIn(("web/main.ts", "web/lib/x.ts"), pairs)
        self.assertIn(("cmd/run.go", "internal/db/db.go"), pairs)  # go.mod module path
        self.assertFalse(any(b.endswith("requests") for _, b in pairs))  # outside packages are not repo links
        self.assertEqual(methods["Python"], "built-in (ast)")
        self.assertIn("built-in scan", methods["JS/TS"])
        self.assertIn("Go", methods)

    def test_unparseable_python_falls_back_to_a_scan(self):
        self.assertEqual(lenses.py_modules("from .x import y\nthis is not python ("), [(1, "x")])


class ServicesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_evidence_decides_found_or_possible(self):
        write(self.root, {
            "pay/charge.py": "import stripe\nKEY = os.environ['STRIPE_SECRET']\n",
            "mail/send.ts": "const k = process.env.SENDGRID_API_KEY\n",
            "requirements.txt": "stripe==9.0\nopenai>=1\n",
            "store/db.py": "import psycopg\n",
        })
        files = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file())
        owned = {"Payments": ["pay/charge.py"], "Mail": ["mail/send.ts"], "Store": ["store/db.py"]}
        found = {s["name"]: s for s in lenses.find_services(self.root, files, owned, lenses.load_services())}
        self.assertEqual(found["Stripe"]["status"], "found")
        self.assertEqual(found["Stripe"]["uses"][0]["component"], "Payments")
        kinds = {e["kind"] for e in found["Stripe"]["uses"][0]["evidence"]}
        self.assertEqual(kinds, {"import", "setting"})
        self.assertEqual(found["SendGrid"]["status"], "possible")  # one setting name alone is a weak clue
        self.assertEqual(found["OpenAI API"]["status"], "possible")  # listed in a manifest, never imported
        self.assertEqual(found["OpenAI API"]["uses"], [])
        self.assertEqual(found["PostgreSQL"]["kind"], "data")


class CouplingTests(unittest.TestCase):
    def commits(self, groups):
        return [{"added": {f: 1 for f in g}} for g in groups]

    def test_thresholds_follow_code_maat(self):
        h = self.commits([["a.py", "b.py"]] * 5 + [["a.py"]] * 2 + [["c.py", "d.py"]] * 4)
        out = lenses.coupling(h, {"a.py", "b.py", "c.py", "d.py"})
        self.assertEqual([(x["a"], x["b"]) for x in out], [("a.py", "b.py")])  # c/d share only 4 commits
        self.assertAlmostEqual(out[0]["degree"], round(5 / 6, 2))

    def test_big_commits_are_ignored(self):
        big = [f"f{i}.py" for i in range(40)]
        out = lenses.coupling(self.commits([big] * 6), set(big))
        self.assertEqual(out, [])


class ImpactTests(unittest.TestCase):
    def data(self):
        pairs = [("b/b.py", "a/a.py"), ("c/c.py", "b/b.py"), ("d/d.py", "c/c.py"), ("e/e.py", "d/d.py"),
                 ("tests/test_a.py", "a/a.py")]
        return {"pairs": pairs, "coupling": [{"a": "a/a.py", "b": "x/x.py", "shared": 6, "degree": 0.6}],
                "tests": lenses.test_map(pairs, ["a/a.py", "b/b.py", "tests/test_a.py"]),
                "services": [{"name": "Stripe", "kind": "payments", "status": "found",
                              "uses": [{"component": "A", "evidence": [{"kind": "import", "what": "a/a.py imports stripe"}]}]}]}

    def test_groups_by_distance_and_evidence(self):
        owned = {n: [f"{n.lower()}/{n.lower()}.py"] for n in "ABCDEX"}
        owned["Tests"] = ["tests/test_a.py"]
        m = {"components": [{"name": n} for n in owned], "edges": []}
        flows = [{"title": "Checkout", "steps": [{"component": "B"}]}]
        imp = lenses.impact(self.data(), m, owned, ["a/a.py"], flows, start_comps=["A"])
        names = lambda g: [i["name"] for i in imp[g]]  # noqa: E731
        self.assertIn("B", names("must"))  # imports the change directly
        self.assertIn("tests/test_a.py", names("must"))
        self.assertIn("Checkout", names("must"))  # a journey through a directly affected Component
        self.assertIn("C", names("should"))  # two steps away
        self.assertIn("D", names("should"))  # three steps away
        self.assertIn("X", names("should"))  # changes together, no import
        self.assertIn("E", names("fyi"))  # four steps away
        self.assertIn("Stripe", names("fyi"))
        x = next(i for i in imp["should"] if i["name"] == "X")
        self.assertIn("60% of their commits", x["why"][0])
        c = next(i for i in imp["should"] if i["name"] == "C")
        self.assertIn("2 steps away", c["why"][0])

    def test_weave_map_edges_count_as_direct_use(self):
        owned = {"A": ["a/a.py"], "Docs": ["docs/x.md"]}
        m = {"components": [{"name": "A"}, {"name": "Docs"}], "edges": [{"from": "Docs", "to": "A", "label": "describes"}]}
        imp = lenses.impact({"pairs": [], "coupling": [], "tests": {}, "services": []}, m, owned, ["a/a.py"], [], ["A"])
        self.assertEqual(imp["must"][0]["why"], ["the Weave map says Docs uses A (describes)"])

    def test_checklist_lines_come_from_templates(self):
        owned = {n: [f"{n.lower()}/{n.lower()}.py"] for n in "ABCDEX"}
        m = {"components": [{"name": "B", "purpose": "billing"}] + [{"name": n} for n in "ACDEX"], "edges": []}
        flows = [{"title": "Checkout", "steps": [{"component": "B"}]}]
        imp = lenses.impact(self.data(), m, owned, ["a/a.py"], flows, ["A"])
        md = lenses.checklist_md("Pay faster", imp, m, flows, "main", "proj@abc")
        self.assertIn("# Release checklist: Pay faster", md)
        self.assertIn("- [ ] **B** (billing) may be affected: b/b.py imports a/a.py. Check: *Checkout* still works.", md)
        self.assertIn("Check: no journey recorded", md)  # never invents a check
        self.assertIn("## Must check", md)
        self.assertIn("## FYI", md)


class WorkOrderTests(unittest.TestCase):
    def t(self, state, deps=()):
        return {"state": state, "deps": list(deps)}

    def test_critical_path_is_the_longest_unfinished_chain(self):
        tix = {"f/01": self.t("INTEGRATED"), "f/02": self.t("READY", ["f/01"]), "f/03": self.t("PLANNED", ["f/02"]),
               "f/04": self.t("PLANNED", ["f/03"]), "f/05": self.t("READY")}
        w = lenses.work_order(tix)
        self.assertEqual(w["critical"], ["f/02", "f/03", "f/04"])
        self.assertEqual(w["ready"], ["f/02", "f/05"])
        self.assertEqual(w["cycle"], [])

    def test_a_cycle_is_named(self):
        w = lenses.work_order({"f/01": self.t("READY", ["f/02"]), "f/02": self.t("READY", ["f/01"])})
        self.assertTrue(w["cycle"])
        self.assertEqual(w["critical"], [])


class DotTests(unittest.TestCase):
    def test_one_stable_graph_for_every_lens(self):
        m = {"components": [{"name": "API", "purpose": "routes", "status": "built"},
                            {"name": "Store", "purpose": 'db "main"', "status": "planned"}],
             "edges": [{"from": "API", "to": "Store", "label": "SQL"}]}
        data = {"services": [{"name": "Redis", "kind": "data", "status": "found",
                              "uses": [{"component": "API", "evidence": [{"kind": "import", "what": "api imports redis"}]}]}],
                "code_edges": [{"from": "API", "to": "Store", "count": 3, "examples": ["a imports b"]}],
                "comp_coupling": [{"a": "API", "b": "Store", "degree": 0.5, "pairs": [{"a": "x", "b": "y", "degree": 0.5}]}]}
        dot = lenses.map_dot(m, data)
        self.assertEqual(dot, lenses.map_dot(m, data))  # deterministic
        self.assertIn('class="uses map code"', dot)  # the table edge and the code edge are one line
        self.assertIn('label="SQL"', dot)  # stored words only; the count is in the hover text
        self.assertIn("API imports Store 3×", dot)
        self.assertIn("shape=cylinder", dot)  # data store
        self.assertIn('class="together"', dot)
        self.assertIn("constraint=false", dot)  # coupling never moves Components
        self.assertIn("dashed", dot)  # planned
        self.assertIn('db \\"main\\"', dot)  # quotes escaped


class LoomLensTests(LoomTestCase):
    def build(self) -> Path:
        r = self.base / "shop"
        write(r, {
            "pay/__init__.py": "", "pay/charge.py": "import stripe\nfrom store import db\n",
            "store/__init__.py": "", "store/db.py": "X = 1\n",
            "web/app.py": "from pay import charge\n",
            "tests/test_db.py": "from store import db\n",
        })
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        (r / ".orchestrator").mkdir()
        (r / ".orchestrator/weave-map.md").write_text(map_md(
            [("Payments", "takes money", ["pay/**"]), ("Store", "keeps data", ["store/**"]),
             ("Web", "pages", ["web/**"]), ("Tests", "checks", ["tests/**"])], [("Web", "Payments", "")]))
        self.loom("warp", cwd=r)
        self.loom("draft", cwd=r)
        return r

    def test_pattern_impact_and_dashboard_state(self):
        r = self.build()
        out = self.loom("pattern", cwd=r)
        self.assertIn("links · 3 code links between Components (2 not in the Edges table), 1 Outside services", out)
        out = self.loom("unravel", "impact", "Store", cwd=r)
        self.assertIn("impact of Store:", out)
        self.assertIn("must: Payments, Tests, tests/test_db.py (test)", out)
        self.assertIn("should: Web", out)
        self.assertNotIn("imports", out)  # counts and names only: evidence stays out of agent context
        self.assertIn("impact of store/db.py", self.loom("unravel", "impact", "store/db.py", cwd=r))
        self.loom("unravel", "impact", "nothing/here.py", cwd=r, ok=False)
        self.loom("tapestry", cwd=r)
        js = (r / ".orchestrator/state.js").read_text()
        s = json.loads(js[len("weaveState("):js.rstrip().rindex(")")])
        self.assertIn("digraph weave", s["lenses"]["dot"])
        self.assertEqual([x["name"] for x in s["lenses"]["services"]], ["Stripe"])
        self.assertNotIn("pairs", s["lenses"])  # file-level lists stay in the cache
        self.assertIn("lenses.json", (r / ".orchestrator/.gitignore").read_text().split())
        self.assertFalse((r / ".orchestrator/unravel/lenses.json").exists())  # the cache lives beside state.js

    def test_checklist_from_a_feature_diff(self):
        r = self.build()
        d = r / ".orchestrator/features/speed/issues"
        d.mkdir(parents=True)
        (r / ".orchestrator/features/speed/spec.md").write_text("# Faster storage\n")
        (d / "01-db.md").write_text("# 01: db\n\n**Blocked by:** None\n\n**Owns:** store/db.py\n\n**Size:** S\n\n**Risk:** low\n")
        sh("git add -A && git commit -qm plan && git switch -qc weave/speed && echo 'X = 2' > store/db.py "
           "&& git commit -qam faster && git switch -q main", r)
        out = self.loom("checklist", "speed", cwd=r)
        self.assertIn("1 changed files", out)
        md = (r / ".orchestrator/features/speed/release-checklist.md").read_text()
        self.assertIn("# Release checklist: Faster storage", md)
        self.assertIn("**Payments** (takes money) may be affected: pay/charge.py imports store/db.py", md)
        self.assertIn("Run `tests/test_db.py`", md)
        self.assertIn("features/*/release-checklist.md", (r / ".orchestrator/.gitignore").read_text())

    def test_unlabeled_links_are_listed_for_words(self):
        r = self.build()
        sys.path.insert(0, str(LOOM.parent))
        import loom as L
        import os
        cwd = os.getcwd()
        os.chdir(r)
        try:
            links = L.unlabeled_links(L.Loom())
        finally:
            os.chdir(cwd)
        self.assertIn("Payments → Store: pay/charge.py imports store/db.py", links)
        self.assertIn("Payments → Stripe (payments): pay/charge.py imports stripe", links)
        self.assertFalse(any(x.startswith("Web → Payments") for x in links))  # already in the Edges table


if __name__ == "__main__":
    unittest.main()


class ContextTests(LoomLensTests):
    """Context files, the Context index and the routing block (ADRs 0014, 0015)."""
    test_pattern_impact_and_dashboard_state = None
    test_checklist_from_a_feature_diff = None
    test_unlabeled_links_are_listed_for_words = None

    def test_every_component_gets_a_context_file_with_links_from_code(self):
        r = self.build()
        p = r / ".orchestrator/unravel/payments.md"
        text = p.read_text()
        self.assertIn("level=links", text)
        self.assertIn("- **Uses:** Store (1 imports)", text)
        self.assertIn("- **Used by:** Web (1 imports)", text)
        self.assertIn("- **Outside services:** Stripe", text)
        self.assertIn("If it changes:", text)
        # prose added by hand survives a refresh; only Links is rewritten
        p.write_text(text.replace("## Links", "## Purpose\n\nTakes card payments.\n\n## Links"))
        (r / "pay/refund.py").write_text("from store import db\n")
        sh("git add -A && git commit -qm refund", r)
        out = self.loom("mend", cwd=r)
        self.assertIn("links refreshed", out)
        text = p.read_text()
        self.assertIn("Takes card payments.", text)
        self.assertIn("- **Uses:** Store (2 imports)", text)
        self.assertNotIn("payments", self.loom("pattern", cwd=r).split("unravel ·")[-1].split("\n")[0].lower())

    def test_new_guide_keeps_the_links(self):
        r = self.build()
        self.loom("unravel", "new", "guide", "Payments", cwd=r)
        text = (r / ".orchestrator/unravel/payments.md").read_text()
        self.assertIn("## Purpose", text)
        self.assertIn("- **Uses:** Store", text)
        self.assertNotIn("level=links", text)

    def test_index_lists_files_and_keeps_the_users_rows(self):
        r = self.build()
        mp = r / ".orchestrator/weave-map.md"
        text = mp.read_text()
        self.assertIn("## Context index", text)
        self.assertIn("| `.orchestrator/unravel/payments.md` | Component Payments: takes money |  | links only (no prose yet) |", text)
        text = text.replace("| `.orchestrator/unravel/store.md` | Component Store: keeps data |  |",
                            "| `.orchestrator/unravel/store.md` | Component Store: keeps data | schema changes |")
        text = text.rstrip() + "\n| `docs/api.md` | the public API contract | API work | mine |\n"
        mp.write_text(text)
        self.loom("draft", cwd=r)
        text = mp.read_text()
        self.assertIn("| `.orchestrator/unravel/store.md` | Component Store: keeps data | schema changes |", text)
        self.assertIn("| `docs/api.md` | the public API contract | API work | user-added |", text)
        self.assertEqual(text.count("## Context index"), 1)
        self.assertEqual(text.count("## Diagram"), 1)

    def test_routing_block_goes_into_the_existing_instruction_file(self):
        r = self.build()
        before = (r / "AGENTS.md").read_text()
        self.assertIn("Read `.orchestrator/weave-map.md` first", before)  # warp writes it with the weave block
        out = self.loom("draft", "--routing", cwd=r)
        self.assertIn("routing rules written to AGENTS.md", out)
        self.assertEqual((r / "AGENTS.md").read_text().count("Reading only what a task needs"), 1)

    def test_routing_alone_in_an_unwarped_repo(self):
        r = self.base / "plain"
        write(r, {"a.py": "x = 1\n", "CLAUDE.md": "# Rules\n"})
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        self.loom("draft", "--routing", cwd=r)
        text = (r / "CLAUDE.md").read_text()
        self.assertTrue(text.startswith("# Rules"))
        self.assertIn("## Weave map", text)
        self.assertFalse((r / "AGENTS.md").exists())  # never AGENTS.md beside a lone CLAUDE.md

    def test_planned_component_gets_a_folder_with_an_in_place_context_file(self):
        r = self.build()
        mp = r / ".orchestrator/weave-map.md"
        mp.write_text(mp.read_text().replace("| Tests | checks | `tests/**` |",
                                             "| Tests | checks | `tests/**` |\n| Mailer | sends receipts | `mailer/**` | planned |"))
        self.loom("draft", cwd=r)
        agents = r / "mailer/AGENTS.md"
        self.assertIn("<!-- weave:context -->", agents.read_text())
        self.assertEqual((r / "mailer/CLAUDE.md").read_text(), "@AGENTS.md\n")
        self.assertFalse((r / ".orchestrator/unravel/mailer.md").exists())
        self.assertIn("| `mailer/AGENTS.md` | Component Mailer: sends receipts |", mp.read_text())
        # an existing folder is never given an AGENTS.md: weave doesn't add files to code it didn't create
        self.assertFalse((r / "store/AGENTS.md").exists())

    def test_rethread_moves_old_records_into_the_feature_folder(self):
        r = self.build()
        d = r / ".orchestrator/features/speed/issues"
        d.mkdir(parents=True)
        (d / "01-db.md").write_text("# 01: db\n\n**Blocked by:** None\n\n**Owns:** store/db.py\n")
        old = r / ".orchestrator/handovers/speed/01"
        old.mkdir(parents=True)
        (old / "x.md").write_text("# Handover\n")
        out = self.loom("rethread", cwd=r)
        self.assertIn("moved handovers/speed/ → features/speed/handovers/", out)
        self.assertTrue((r / ".orchestrator/features/speed/handovers/01/x.md").exists())
        self.assertFalse((r / ".orchestrator/handovers").exists())


class PipelineTests(LoomTestCase):
    def test_offer_answer_and_template(self):
        out = self.loom("pattern")
        self.assertIn("pipeline · no CI yet", out)
        out = self.loom("pipeline")
        self.assertIn("decision ask · CI found: none", out)
        self.assertIn("offer:", out)
        self.set_config('suite = []', 'suite = ["python3 -m pytest -q"]')
        (self.repo / "requirements.txt").write_text("pytest\n")
        y = self.loom("pipeline", "--template")
        self.assertIn("uses: actions/setup-python@v5", y)
        self.assertIn("python -m pip install -r requirements.txt", y)
        self.assertIn("          python3 -m pytest -q", y)
        self.assertIn("branches: [main]", y)
        self.assertNotIn("loom", y.split("\n", 1)[1])  # CI runs plain commands; weave isn't needed there
        self.loom("pipeline", "--decide", "declined")
        self.assertIn('decision = "declined"', (self.repo / ".orchestrator/config.toml").read_text())
        self.assertNotIn("pipeline ·", self.loom("pattern"))

    def test_existing_ci_means_no_offer(self):
        (self.repo / ".github/workflows").mkdir(parents=True)
        (self.repo / ".github/workflows/ci.yml").write_text("name: ci\n")
        self.assertNotIn("offer:", self.loom("pipeline"))
        self.assertIn("CI found: .github/workflows", self.loom("pipeline"))


class DepcruiseTests(unittest.TestCase):
    """dependency-cruiser is used only when the repo has it installed; a stand-in script plays it here (no Node needed)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write(self.root, {
            "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["src/*"]}}}',
            "src/lib/util.ts": "export const x = 1\n",
            "src/api/routes.ts": 'import { x } from "@/lib/util"\n',  # an alias the built-in scan can't resolve
        })
        self.files = ["src/api/routes.ts", "src/lib/util.ts", "tsconfig.json"]

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, modules: list) -> Path:
        exe = self.root / "node_modules/.bin/depcruise"
        exe.parent.mkdir(parents=True, exist_ok=True)
        log = self.root.parent / (self.root.name + "-args.txt")
        payload = json.dumps({"modules": modules}).replace("'", "'\\''")
        exe.write_text(f"#!/bin/sh\necho \"$@\" > '{log}'\ncat \"$2\" >> '{log}'\necho '{payload}'\n")
        exe.chmod(0o755)
        return log

    def test_exact_links_from_dependency_cruiser(self):
        log = self.fake([{"source": "src/api/routes.ts", "dependencies": [{"resolved": "src/lib/util.ts"}]},
                         {"source": "src/lib/util.ts", "dependencies": []}])
        pairs, methods = lenses.import_graph(self.root, self.files)
        self.assertEqual(pairs, [("src/api/routes.ts", "src/lib/util.ts")])
        self.assertEqual(methods["JS/TS"], "dependency-cruiser (exact)")
        args = log.read_text()
        self.assertIn("--config", args)
        self.assertIn('"tsConfig": {"fileName": "tsconfig.json"}', args)  # weave's temporary config, outside the repo
        self.assertFalse(any(p.name.startswith("weave-depcruise") for p in self.root.rglob("*")))

    def test_an_empty_result_falls_back_and_says_why(self):
        self.fake([])
        pairs, methods = lenses.import_graph(self.root, self.files)
        self.assertEqual(pairs, [])  # the alias stays unresolved by the built-in scan
        self.assertIn("read no files", methods["JS/TS"])

    def test_the_repos_own_config_wins(self):
        (self.root / ".dependency-cruiser.cjs").write_text("module.exports = {}\n")
        log = self.fake([{"source": "src/lib/util.ts", "dependencies": []}])
        lenses.import_graph(self.root, self.files)
        self.assertIn(str(self.root / ".dependency-cruiser.cjs"), log.read_text())
