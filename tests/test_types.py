"""v0.16 (ADR-0020, Stage A): Component Types, shapes, the repo frame, the arrow rule and checks by Type."""
from __future__ import annotations

import sys
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_loom import LOOM, LoomTestCase, sh  # noqa: E402

sys.path.insert(0, str(LOOM.parent))
import draft  # noqa: E402
import lenses  # noqa: E402
import mend  # noqa: E402

OLD_MAP = textwrap.dedent("""\
    # Weave map: shop

    ## Components

    | Component | Purpose | Paths | Status | Also called |
    |---|---|---|---|---|
    | API | routes | `api/**` | built | backend |
    | Deploy | ships it | `infra/**` | built | |

    ## Edges

    | From | To | Label |
    |---|---|---|
    | API | Deploy | uses |
    """)

NEW_MAP = textwrap.dedent("""\
    # Weave map: shop

    ## Components

    | Component | Type | Purpose | Paths | Status | Also called |
    |---|---|---|---|---|---|
    | API | code | routes | `api/**` | built | backend |
    | Deploy | infra | ships it | `infra/**` | built | |
    | Schema | data | tables | `db/**` | built | |
    | Runbook | doc | how to restore | `docs/**` | planned | |
    | Web |  | pages | `web/**` | built | |

    ## Edges

    | From | To | Label |
    |---|---|---|
    | API | Schema | stores orders in |
    | Web | API | calls |
    | API | Web | |
    """)


class TypeColumnTests(unittest.TestCase):
    def test_a_map_without_a_type_column_reads_as_all_code(self):
        m = draft.parse(OLD_MAP)
        self.assertEqual([c["type"] for c in m["components"]], ["code", "code"])
        self.assertFalse(any(c["type_written"] for c in m["components"]))
        self.assertEqual(m["components"][0]["aliases"], ["backend"])  # old columns still line up
        self.assertEqual(m["components"][1]["paths"], ["infra/**"])

    def test_the_type_column_is_read_by_its_header(self):
        m = draft.parse(NEW_MAP)
        self.assertEqual([c["type"] for c in m["components"]], ["code", "infra", "data", "doc", "code"])
        self.assertEqual([c["type_written"] for c in m["components"]], [True, True, True, True, False])
        self.assertEqual(m["components"][3]["status"], "planned")
        self.assertEqual(m["components"][0]["purpose"], "routes")

    def test_validate_rejects_an_unknown_type_and_warns_when_files_disagree(self):
        files = ["api/app.py", "infra/main.tf", "db/001.sql", "web/index.ts"]
        errors, warnings, _ = draft.validate(draft.parse(NEW_MAP.replace("| Deploy | infra |", "| Deploy | cloud |")),
                                             files, "standard")
        self.assertTrue(any("unknown Type 'cloud'" in e for e in errors), errors)
        errors, warnings, _ = draft.validate(draft.parse(NEW_MAP.replace("| Schema | data |", "| Schema | infra |")),
                                             files, "standard")
        self.assertEqual(errors, [])
        self.assertTrue(any("Schema' is Type infra, but its files look data" in w for w in warnings), warnings)
        # a written Type with some files of its kind is fine, and the default code never warns
        _, warnings, _ = draft.validate(draft.parse(NEW_MAP), files + ["api/Dockerfile"], "standard")
        self.assertFalse(any("files look" in w for w in warnings), warnings)

    def test_suggest_type_follows_the_majority_and_a_mixed_code_folder_stays_code(self):
        self.assertEqual(draft.suggest_type(["api/a.py", "api/b.py", "api/Dockerfile"])[0], "code")
        self.assertEqual(draft.suggest_type(["api/a.py", "api/Dockerfile"])[0], "code")  # a tie goes to code
        self.assertEqual(draft.suggest_type(["infra/main.tf", "infra/vars.tf", "infra/README.md"])[0], "infra")
        self.assertEqual(draft.suggest_type(["compose.yml", ".github/workflows/ci.yml"])[0], "infra")
        self.assertEqual(draft.suggest_type(["db/migrations/0001.py", "db/schema.sql"])[0], "data")
        self.assertEqual(draft.suggest_type(["docs/a.md", "docs/b.png"])[0], "doc")
        self.assertEqual(draft.suggest_type(["docs/a.md", "docs/build.py"])[0], "code")  # only documents make doc
        self.assertEqual(draft.type_of_file("src/infra/db.py"), "code")  # an infrastructure layer in code is code

    def test_template_has_the_type_column(self):
        t = draft.template("shop", "standard")
        self.assertIn("| Component | Type | Purpose | Paths | Status | Also called |", t)


class MendTypeTests(unittest.TestCase):
    def test_mend_keeps_each_type_as_written_and_old_maps_keep_five_columns(self):
        m = draft.parse(NEW_MAP)
        table = mend.render_components(m["components"], True)
        self.assertIn("| Component | Type | Purpose |", table)
        self.assertIn("| Deploy | infra | ships it |", table)
        self.assertIn("| Web | | pages |", table)  # never filled in by mend
        self.assertEqual([c["type"] for c in draft.parse("## Components\n\n" + table + "\n")["components"]],
                         ["code", "infra", "data", "doc", "code"])
        old = mend.render_components(draft.parse(OLD_MAP)["components"])
        self.assertIn("| Component | Purpose | Paths | Status | Also called |", old)
        self.assertNotIn("Type", old)


class ShapeTests(unittest.TestCase):
    def test_mermaid_draws_each_type_in_its_shape_inside_a_repo_frame(self):
        mm = draft.mermaid(draft.parse(NEW_MAP), [{"name": "shop", "components": ["API", "Deploy", "Schema", "Runbook", "Web"]}])
        self.assertIn('c1["API<br/><small><i>code</i></small>', mm)
        self.assertIn('c2[["Deploy<br/><small><i>infra</i></small>', mm)
        self.assertIn('c3[("Schema<br/><small><i>data</i></small>', mm)
        self.assertIn('c4[/"Runbook<br/><small><i>doc</i></small>', mm)
        self.assertIn('"/]', mm)
        self.assertIn('subgraph r1["shop"]', mm)
        self.assertIn("style r1 fill:none,stroke-dasharray:3 3", mm)
        self.assertIn("class c4 planned", mm)  # dashed still means planned

    def test_dot_draws_shapes_a_frame_and_two_edges_for_a_two_way_exchange(self):
        m = draft.parse(NEW_MAP)
        data = {"services": [{"name": "Stripe", "kind": "payments", "status": "found",
                              "uses": [{"component": "API", "evidence": [{"kind": "import", "what": "api imports stripe"}]}]}],
                "code_edges": [], "comp_coupling": []}
        dot = lenses.map_dot(m, data, [{"name": "shop", "components": [c["name"] for c in m["components"]]}])
        self.assertIn("shape=box3d", dot)
        self.assertIn("shape=cylinder", dot)
        self.assertIn("shape=note", dot)
        self.assertIn('style="rounded,filled"', dot)  # code
        self.assertIn('style="dashed,filled"', dot)  # a planned doc
        self.assertIn('color="#8a8a8a">infra</font>', dot)
        frame = dot[dot.index("subgraph cluster_r1"):dot.index("  }")]
        self.assertIn('label="shop"', frame)
        self.assertIn("dotted", frame)
        self.assertIn("c1 [", frame)
        self.assertNotIn("s1 [", frame)  # Outside services sit outside the frame
        self.assertIn("s1 [", dot)
        self.assertIn("c5 -> c1", dot)
        self.assertIn("c1 -> c5", dot)
        self.assertNotIn("dir=both", dot)

    def test_generic_labels_are_listed_never_rewritten(self):
        m = draft.parse(NEW_MAP)
        self.assertEqual([(e["from"], e["to"]) for e in draft.generic_labels(m)], [("Web", "API"), ("API", "Web")])
        self.assertEqual(m["edges"][1]["label"], "calls")


class WorkspaceFrameTests(LoomTestCase):
    def test_each_child_repo_gets_its_own_frame(self):
        hub = self.base / "hub"
        for name in ("app", "ops"):
            (hub / name).mkdir(parents=True)
            sh(f"git init -q -b main && git config user.email t@t && git config user.name t && echo x > {name}.txt "
               "&& git add . && git commit -qm i", hub / name)
        sh("git init -q -b main && git config user.email t@t && git config user.name t && echo '*' > /dev/null "
           "&& printf 'app/\\nops/\\n' > .gitignore && git add . && git commit -qm i", hub)
        self.loom("warp", "--repo", "app=app", "--repo", "ops=ops", cwd=hub)
        m = {"components": [{"name": "App", "paths": ["app/**"]}, {"name": "Ops", "paths": ["ops/**"]},
                            {"name": "Plan", "paths": []}], "edges": []}
        fr = draft.frames(m, hub)
        self.assertEqual([(f["name"], f["components"]) for f in fr],
                         [("hub (hub)", ["Plan"]), ("app", ["App"]), ("ops", ["Ops"])])




class TicketTypeTests(LoomTestCase):
    def path(self, num=1, slug="login_form"):
        return self.repo / f".orchestrator/features/auth/issues/{num:02d}-{slug}.md"

    def edit(self, old, new, num=1, slug="login_form"):
        p = self.path(num, slug)
        text = p.read_text()
        self.assertIn(old, text)
        p.write_text(text.replace(old, new))

    def test_a_ticket_with_no_type_line_fails(self):
        self.ticket("auth", 1, "Login form")
        self.edit("**Type:** code\n\n", "")
        self.assertIn("no **Type:** line", self.loom("thread", "auth", ok=False))

    def test_by_type_off_restores_the_old_checks(self):
        self.set_config("by_type = true", "by_type = false")
        self.ticket("auth", 1, "Login form")
        self.edit("**Type:** code\n\n", "")
        self.loom("thread", "auth")

    def test_unknown_type_and_a_missing_check_line_fail(self):
        self.ticket("auth", 1, "Login form")
        self.edit("**Type:** code", "**Type:** code, cloud")
        self.assertIn("Type 'cloud' is not one of", self.loom("thread", "auth", ok=False))
        self.edit("**Type:** code, cloud", "**Type:** code, infra")
        out = self.loom("thread", "auth", ok=False)
        self.assertIn("Type infra needs an `infra:` line", out)
        self.edit("- `test_login_form`: asserts Login form works.",
                  "- `test_login_form`: asserts Login form works.\n- infra: `docker compose config -q`: the stack is valid.")
        self.loom("thread", "auth")
        self.assertEqual(self.state("auth/01")["types"], ["code", "infra"])

    def test_data_needs_an_up_and_down_migration_test(self):
        self.ticket("auth", 1, "Login form")
        self.edit("**Type:** code", "**Type:** data")
        self.edit("- `test_login_form`: asserts", "- data: `pytest tests/test_m.py`: 0042 applies. Login form works; asserts")
        self.assertIn("Type data needs a `data:` line", self.loom("thread", "auth", ok=False))
        self.edit("0042 applies.", "0042 runs up and down on a scratch database.")
        self.loom("thread", "auth")

    def test_owns_reaching_a_component_of_another_type_warns(self):
        (self.repo / "infra").mkdir()
        (self.repo / "infra/main.tf").write_text("x\n")
        (self.repo / "src").mkdir()
        (self.repo / "src/a.py").write_text("x\n")
        (self.repo / ".orchestrator/weave-map.md").write_text(NEW_MAP.replace("`api/**`", "`src/**`"))
        self.ticket("auth", 1, "Login form", owns="src/login_form.py, infra/login.tf")
        out = self.loom("thread", "auth")
        self.assertIn("warning: auth/01: Owns `infra/login.tf` is in Deploy (Type infra)", out)

    def test_a_doc_ticket_needs_no_verify_and_waits_for_its_sign_off_even_when_autonomous(self):
        self.set_config('autonomy = "supervised"', 'autonomy = "autonomous"')
        self.ticket("auth", 1, "Runbook", owns="docs/runbook.md")
        self.edit("**Type:** code", "**Type:** doc\n\n**Sign-off:** Priya", slug="runbook")
        self.edit("**Verify:**\n- `test -f src/runbook.py`\n", "", slug="runbook")
        self.edit("- `test_runbook`: asserts Runbook works.", "- doc: the runbook covers restore, step by step.", slug="runbook")
        self.loom("thread", "auth")
        self.assertEqual(self.state("auth/01")["sign_off"], "Priya")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"docs/runbook.md": "# Restore\n"})
        out = self.loom("inspect", "auth/01")
        self.assertNotIn("FAILED machine", out)
        brief = self.loom("inspect", "auth/01", "--brief")
        self.assertIn("doc (Type): your verdict is this Ticket's check", brief)
        out = self.loom("inspect", "auth/01", "--review", "pass", "--note", "-", stdin="reads well")
        self.assertIn("needs sign-off from Priya", out)
        self.assertEqual(self.state("auth/01")["state"], "AWAITING_VERIFICATION")
        out = self.loom("inspect", "auth/01", "--human", "pass", "--note", "-", stdin="ok")
        self.assertEqual(self.state("auth/01")["state"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
