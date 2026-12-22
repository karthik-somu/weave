"""Tests for Areas and Decisions (v0.23, ADR-0028). Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

from test_loom import LOOM, LoomTestCase, sh
from test_workspace import WorkspaceCase

sys.path.insert(0, str(LOOM.parent))
import areas as A  # noqa: E402
import draft  # noqa: E402

REPO = LOOM.parents[3]


def index(code: str, name: str, kind: str = "product") -> str:
    return f"---\ncode: {code}\nkind: {kind}\nsummary: About {name.lower()}.\ngenerated: weave\n---\n# {name}\n"


def entry(id_: str, title: str, status: str = "accepted", date: str = "2026-12-04", more: str = "", says: str = "Because.") -> str:
    return f"## {id_} {title}\n- Status: {status}\n- Date: {date}\n{more}\n{says}\n\n"


PRC = ("# Decisions\n\n" + entry("PRC-03", "Launch rate", "superseded", "2026-11-02", "- Superseded by: PRC-07\n")
       + entry("PRC-07", "New rates", more="- Supersedes: PRC-03\n- Evidence: `research/rates.md`\n", says="This replaces PRC-03."))


class AreaCase(LoomTestCase):
    def setUp(self):
        super().setUp()
        self.repo = Path(os.path.realpath(self.repo))

    def put(self, path: str, text: str, root: Path | None = None) -> Path:
        p = (root or self.repo) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def commit(self, msg: str = "x", cwd: Path | None = None) -> None:
        sh(f"git add -A && git commit -qm '{msg}'", cwd or self.repo)

    def pricing(self) -> None:
        self.put("pricing/INDEX.md", index("PRC", "Pricing"))
        self.put("pricing/DECISIONS.md", PRC)
        self.put("pricing/README.md", "# Price sheet\n\nWhat we charge. More.\n\nRepairs: US$60/h (PRC-07).\n")
        self.put("pricing/research/rates.md", "Competitor rates, Nov 2026. Long.\n")

    def ops(self) -> None:
        self.put("ops/INDEX.md", index("OPS", "Operations"))
        self.put("ops/DECISIONS.md", entry("OPS-01", "Partner signs off"))
        self.put("ops/README.md", "# How we work\n\nRepairs cost US$5k (PRC-07).\n")

    def lines(self, but: tuple = ("stale index",), **bases) -> list[str]:
        return [f["text"] for f in A.check(A.load(self.repo), bases) if f["check"] not in but]


class NoAreaTests(AreaCase):
    def test_nothing_happens_without_an_area(self):
        self.put("docs/INDEX.md", "# A plain index\n\nNo code: here. PRC-07\n")
        self.put("DECISIONS.md", PRC)
        self.assertIsNone(A.load(self.repo))
        before = sh("git status --porcelain", self.repo)
        out = self.loom("pattern")
        self.assertNotIn("areas ·", out)
        self.assertNotIn("decisions:", out)
        self.assertNotIn("decisions", self.loom("mend"))
        self.assertEqual(sh("git status --porcelain", self.repo), before)
        s = json.loads(self.loom("pattern", "--json"))
        self.assertEqual((s["areas"], s["decisions"]), ([], []))
        self.assertIn("has no Area yet", self.loom("unravel", "impact", "PRC-07", ok=False))


class CheckTests(AreaCase):
    def test_a_sound_area_has_no_findings(self):
        self.pricing()
        self.ops()
        self.assertEqual(self.lines(), [])

    def test_stale_and_unknown_tags(self):
        self.pricing()
        self.put("ops/run.md", "US$50/h (PRC-03)\nUS$60/h (PRC-07, which replaced PRC-03)\nsee PRC-12\nISO-9001, UTF-8, X-PRC-07, PRC-07-1\n")
        self.put("app/x.py", "RATE = 100  # PRC-03\n")
        self.put("CHANGELOG.md", "- PRC-03 was the rate then\n")
        self.assertEqual(self.lines(), [
            "decisions: stale tag · app/x.py:1 · PRC-03 → PRC-07", "decisions: stale tag · ops/run.md:1 · PRC-03 → PRC-07",
            "decisions: unknown id · ops/run.md:3 · PRC-12"])

    def test_a_retired_id_and_a_chain_of_replacements(self):
        self.put("pricing/INDEX.md", index("PRC", "Pricing"))
        self.put("pricing/DECISIONS.md", entry("PRC-01", "A", "superseded", more="- Superseded by: PRC-02\n")
                 + entry("PRC-02", "B", "superseded", more="- Supersedes: PRC-01\n- Superseded by: PRC-03\n")
                 + entry("PRC-03", "C", more="**Supersedes:** PRC-02\n") + entry("PRC-04", "D", "retired"))
        self.put("x.txt", "PRC-01\nPRC-04\n")
        self.assertEqual(self.lines(), ["decisions: stale tag · x.txt:1 · PRC-01 → PRC-03",
                                        "decisions: stale tag · x.txt:2 · PRC-04 is retired"])

    def test_tracker_maps_are_flagged_and_done_tickets_are_not(self):
        self.pricing()
        self.put(".scratch/biz/map.md", "# Map\n\n- [Rate](issues/01-rate.md): US$50/h (PRC-03)\n")
        self.put(".scratch/biz/issues/01-rate.md", "# Rate\n\nStatus: done\n\nPRC-03\n")
        self.put(".scratch/biz/issues/02-next.md", "# Next\n\nStatus: open\n\nPRC-03\n")
        self.assertEqual(self.lines(), ["decisions: stale tag · .scratch/biz/issues/02-next.md:5 · PRC-03 → PRC-07",
                                        "decisions: stale tag · .scratch/biz/map.md:3 · PRC-03 → PRC-07"])

    def test_clashes_layouts_and_links_between_entries(self):
        self.put("a/INDEX.md", index("AAA", "A"))
        self.put("a/DECISIONS.md", entry("AAA-01", "One") + entry("AAA-01", "Again")
                 + entry("AAA-02", "Two", more="- Supersedes: AAA-03\n") + entry("AAA-03", "Three")
                 + entry("AAA-04", "Four", "superseded") + entry("AAA-05", "Five", more="- Supersedes: AAA-99\n")
                 + "## AAA-06 Six\n- Status: maybe\n\n## AAA-07 Seven\n- Status: proposed\n- Date: 2026-12-01\n")
        self.put("a/adr/0009-nine.md", "# Nine\n\n**Status:** accepted\n")
        self.put("b/INDEX.md", index("AAA", "B"))
        self.assertEqual(sorted(self.lines()), sorted([
            "decisions: id clash · AAA-01 · a/DECISIONS.md:1, a/DECISIONS.md:7",
            "decisions: code clash · AAA · a/, b/",
            "decisions: two layouts · a/ · DECISIONS.md, adr/",
            "decisions: broken link · AAA-02 · Supersedes AAA-03, which has no Superseded by AAA-02",
            "decisions: still accepted · AAA-03 · replaced by AAA-02",
            "decisions: broken link · AAA-04 · superseded, but names no Superseded by",
            "decisions: broken link · AAA-05 · Supersedes AAA-99, which doesn't exist",
            "decisions: incomplete · AAA-06 · Status \"maybe\" is none of proposed, accepted, superseded, retired",
            "decisions: incomplete · AAA-06 · no Date", "decisions: incomplete · AAA-06 · no statement"]))

    def test_paths_that_leave_an_area(self):
        self.pricing()
        self.ops()
        self.put("pricing/notes.md", "[in](research/rates.md) [web](https://x.dev) [top](#a) [out](../ops/README.md) `[no](../x)`\n")
        self.put("pricing/DECISIONS.md", PRC.replace("`research/rates.md`", "`ops/README.md`"))
        self.assertEqual(self.lines(), ["decisions: not self-contained · pricing/notes.md:1 · ../ops/README.md",
                                        "decisions: not self-contained · pricing/DECISIONS.md:14 · ops/README.md"])

    def test_an_id_the_base_branch_took_meanwhile(self):
        self.pricing()
        self.commit()
        sh("git checkout -qb mine", self.repo)
        self.put("pricing/DECISIONS.md", PRC + entry("PRC-08", "Mine") + entry("PRC-09", "Both"))
        self.commit()
        sh("git checkout -q main", self.repo)
        self.assertEqual(self.lines(hub="main"), [])
        self.put("pricing/DECISIONS.md", PRC + entry("PRC-08", "Theirs") + entry("PRC-09", "Both"))
        self.commit()
        sh("git checkout -q mine", self.repo)
        self.assertEqual(self.lines(hub="main"), ["decisions: id clash · PRC-08 · also on main, as “Theirs”"])


class GeneratedTests(AreaCase):
    def test_the_index_the_changelog_and_a_region(self):
        self.pricing()
        self.ops()
        self.put("pricing/tiers/INDEX.md", index("TIR", "Tiers"))
        self.put("pricing/made.md", "<!-- weave:generated -->\n# Made\n")
        self.put("pricing/pic.png", "x")
        readme = "# Us\n\nMine | stays.\n<!-- weave:start areas -->\nold\n<!-- weave:end areas -->\n```\n<!-- weave:start changelog -->\nkept\n<!-- weave:end changelog -->\n```\nEnd"
        self.put("README.md", readme)
        self.assertEqual(sum(x.startswith("STALE: index ·") for x in self.lines(but=())), 3)
        self.loom("mend")
        self.assertEqual(self.lines(but=()), [])
        self.assertEqual((self.repo / "pricing/INDEX.md").read_text(), """\
---
code: PRC
kind: product
summary: About pricing.
generated: weave
---
# Pricing

## Contents
| File | Summary | By | Status |
|---|---|---|---|
| tiers/ | Area TIR: About tiers. | loom | |
| DECISIONS.md | 2 decisions, 1 accepted. | human | |
| README.md | Price sheet: What we charge. | human | |
| made.md | Made | loom | |
| pic.png | no summary | human | |
| research/rates.md | Competitor rates, Nov 2026. | human | |

## Current decisions
- PRC-07 New rates
""")
        self.assertIn("## Cites\n- PRC-07 New rates\n", (self.repo / "ops/INDEX.md").read_text())
        new = (self.repo / "README.md").read_text()
        self.assertEqual(new.split("<!-- weave:start areas -->")[0], readme.split("<!-- weave:start areas -->")[0])
        self.assertEqual(new.split("<!-- weave:end areas -->")[1], readme.split("<!-- weave:end areas -->")[1])
        self.assertIn("| [Pricing](pricing/INDEX.md) | PRC | About pricing. | 1 |", new)
        log = (self.repo / "CHANGELOG.md").read_text()
        self.assertLess(log.index("PRC-07 New rates · accepted · replaces PRC-03"), log.index("PRC-03 Launch rate · superseded by PRC-07"))
        self.assertIn("nothing was out of date", self.loom("mend"))

    def test_a_persons_files_are_left_alone(self):
        self.pricing()
        self.put("CHANGELOG.md", "# Releases\n\n1.0\n")
        mine = "---\ncode: OPS\n---\n# Ops\n\nMy own index.\n"
        self.put("ops/INDEX.md", mine)
        out = self.loom("mend")
        self.assertIn("ops/INDEX.md has no `generated: weave`", out)
        self.assertEqual((self.repo / "ops/INDEX.md").read_text(), mine)
        self.assertEqual((self.repo / "CHANGELOG.md").read_text(), "# Releases\n\n1.0\n")

    def test_a_moved_area_keeps_its_ids_and_says_what_it_lost(self):
        self.pricing()
        self.ops()
        self.put("ops/more.md", "[shared](../pricing/README.md)\n")
        self.loom("mend")
        self.commit()
        sh("mkdir -p co && git mv ops co/operations && git rm -rqf pricing && rm -rf pricing", self.repo)
        self.loom("mend")
        text = (self.repo / "co/operations/INDEX.md").read_text()
        self.assertIn("code: OPS", text)
        self.assertIn("- PRC-07 (not in this repo or hub)", text)
        self.assertEqual(self.lines(but=()), ["decisions: unknown id · co/operations/README.md:3 · PRC-07",
                                              "decisions: not self-contained · co/operations/more.md:1 · ../pricing/README.md"])
        self.assertIn("OPS-01 Partner signs off", self.loom("unravel", "impact", "OPS-01"))

    def test_adr_folder(self):
        self.put("docs/adr/INDEX.md", index("ADR", "Decisions", "feature"))
        self.put("docs/adr/0001-first-way.md", "# ADR 1: First way\n\n**Status:** Superseded by ADR-0002 (2026-01-02)\n")
        self.put("docs/adr/0002-second-way.md", "# Second way\n\n**Status:** accepted, built (2026-02-03)\n**Supersedes:** ADR-0001\n")
        self.put("docs/notes.md", "as ADR-0001 says\n")
        self.assertEqual(self.lines(), ["decisions: stale tag · docs/notes.md:1 · ADR-0001 → ADR-0002"])
        self.loom("mend")
        self.assertIn("| 0001-first-way.md | First way | human | superseded |", (self.repo / "docs/adr/INDEX.md").read_text())
        self.assertIn("## 2026-02-03\n\n- ADR-0002 Second way · accepted · replaces ADR-0001", (self.repo / "CHANGELOG.md").read_text())


class ProposeTests(AreaCase):
    def test_proposals_are_printed_and_written_only_on_approve(self):
        self.put("pricing/README.md", "# Prices\n\nNote: what we charge.\n")
        self.put("lib/a.py", "x = 1\n")
        self.put("lib/a.md", "x\n")
        self.put("site/index.md", "# Home\n")
        self.put("docs/adr/0001-a.md", "# A\n\n**Status:** accepted\n")
        out = self.loom("draft", "--areas")
        self.assertIn("pricing/  code PRC · product · 1 files · Note: what we charge.", out)
        self.assertIn("docs/adr/  code ADR · feature", out)
        self.assertIn("site/ has its own index.md", out)
        self.assertNotIn("lib/", out)
        self.assertFalse((self.repo / "pricing/INDEX.md").exists())
        self.loom("draft", "--areas", "pricing=RATE:study", "--approve")
        text = (self.repo / "pricing/INDEX.md").read_text()
        self.assertTrue(text.startswith('---\ncode: RATE\nkind: study\nsummary: "Note: what we charge."\ngenerated: weave\n---\n# Pricing\n'), text)
        self.assertFalse((self.repo / "docs/adr/INDEX.md").exists())
        self.assertIn("pricing/ is already an Area", self.loom("draft", "--areas", "pricing"))
        for bad in ("nope", "lib=x", "lib=RATE", "lib=ISO"):
            self.loom("draft", "--areas", bad, ok=False)
        self.loom("draft", "--approve", ok=False)

    def test_codes(self):
        self.assertEqual(A.propose_code("pricing", set()), "PRC")
        self.assertEqual(A.propose_code("pricing", {"PRC"}), "PRCN")
        self.assertEqual(A.propose_code("ops", set()), "OPS")
        self.assertNotIn(A.propose_code("iso", set()), A.NOT_CODES)


MAP = """\
# Weave map: proj

One paragraph.

## Components

| Component | Type | Purpose | Paths | Status | Also called |
|---|---|---|---|---|---|
| App | code | The app | `src/**` | built | |
| Rest | doc | Everything else | `*` | built | |

## Edges

| From | To | Label | Evidence |
|---|---|---|---|
"""


class MapTests(AreaCase):
    def test_areas_are_components_with_edges_from_tags(self):
        self.pricing()
        self.ops()
        self.put("src/app.py", "RATE = 180  # PRC-07\n")
        self.put(".orchestrator/weave-map.md", MAP)
        self.commit()
        out = self.loom("draft")
        self.assertIn("added Area Pricing for `pricing/**`", out)
        text = (self.repo / ".orchestrator/weave-map.md").read_text()
        self.assertIn("| Pricing | area | About pricing. | `pricing/**` | built |", text)
        self.assertRegex(text, r'c\d+ -\.->\|"cites PRC-07"\| c\d+')
        self.assertIn("| `pricing/INDEX.md` | Area Pricing: About pricing. |", text)
        self.assertFalse((self.repo / ".orchestrator/unravel/pricing.md").exists())
        s = json.loads(self.loom("pattern", "--json"))
        self.assertFalse(s["map"]["drift"]["stale"], s["map"]["drift"])
        self.assertIn("shape=folder", s["lenses"]["dot"])
        self.assertIn('label="cites PRC-07"', s["lenses"]["dot"])
        hit = {i["name"]: i["why"] for i in s["lenses"]["impact"]["Pricing"]["should"]}
        self.assertEqual(hit["App"], ["cites PRC-07 at src/app.py:1 (PRC-07)"])
        self.assertIn("Operations", hit)
        self.assertNotIn("added Area", self.loom("draft"))
        self.put("src/app.py", "RATE = 180\n")   # not committed: the edge goes at once
        self.assertNotIn('cites PRC-07 at src', json.dumps(json.loads(self.loom("pattern", "--json"))["lenses"]["impact"]))

    def test_a_ticket_cannot_be_type_area(self):
        self.assertNotIn("area", draft.TYPES)

    def test_type_area_without_an_index_warns(self):
        self.put("src/a.py", "x = 1\n")
        self.put(".orchestrator/weave-map.md", MAP.replace("| App | code", "| App | area"))
        self.assertIn("Type area, but its folder has no INDEX.md", self.loom("draft"))


class BindTests(AreaCase):
    def test_a_branch_with_a_taken_id_goes_back_to_renumber(self):
        self.pricing()
        self.commit()
        self.ticket("auth", 1, "Login form", owns="src/**, pricing/**")
        self.loom("thread", "auth", "--approve")
        self.loom("shuttle", "auth/01")
        self.implement("auth/01", {"src/login_form.py": "x = 1\n", "pricing/DECISIONS.md": PRC + entry("PRC-08", "Ours")})
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--review", "pass")
        self.loom("weft", "--accept", "PRC-08")   # only a person accepts (v0.24)
        self.put("pricing/DECISIONS.md", PRC + entry("PRC-08", "Theirs"))
        self.commit()
        self.assertEqual(self.state("auth/01")["state"], "VERIFIED")
        out = self.loom("bind", "auth/01")
        self.assertIn("PRC-08 Ours (`pricing/DECISIONS.md`) is taken by “Theirs” on main → use PRC-09", out)
        self.assertEqual(self.state("auth/01")["state"], "REWORK")
        self.assertEqual(self.state("auth/01")["attempts"], 0)
        self.assertNotIn("Ours", sh("git show weave/auth:pricing/DECISIONS.md", self.repo))


class HubTests(WorkspaceCase):
    put = AreaCase.put

    def test_impact_and_checks_cross_repos(self):
        self.put("pricing/INDEX.md", index("PRC", "Pricing"), self.plan)
        self.put("pricing/DECISIONS.md", PRC, self.plan)
        self.put("pricing/research/rates.md", "Rates.\n", self.plan)
        self.put("stacks/edge/rate.json", '{"note": "PRC-07"}\n{"old": "PRC-03"}\n', self.infra)
        self.put("INDEX.md", index("HUB", "Whole"), self.hub)
        self.put("DECISIONS.md", entry("HUB-01", "Across"), self.hub)
        self.put("README.md", "<!-- weave:start areas -->\n<!-- weave:end areas -->\n", self.hub)
        out = self.loom("unravel", "impact", "PRC-07")
        self.assertIn("northwind-infra/stacks/edge/rate.json:1", out)
        found = [f["text"] for f in A.check(A.load(self.hub)) if f["check"] != "stale index"]
        self.assertEqual(found, ["decisions: stale tag · northwind-infra/stacks/edge/rate.json:2 · PRC-03 → PRC-07"])
        self.loom("mend")
        self.assertIn("(northwind-plan/pricing/INDEX.md) | PRC", (self.hub / "README.md").read_text())
        self.assertIn("PRC-07", (self.plan / "CHANGELOG.md").read_text())
        self.assertNotIn("PRC-07", (self.hub / "CHANGELOG.md").read_text())
        self.assertFalse((self.infra / "CHANGELOG.md").exists())
        self.assertNotIn("northwind", (self.plan / "pricing/INDEX.md").read_text())   # nothing hub-relative in an Area
        self.assertIn("nothing was out of date", self.loom("mend"))


class OwnRepoTests(unittest.TestCase):
    def test_weaves_own_adrs_are_an_area_with_no_findings(self):
        st = A.load(REPO)
        self.assertEqual([a.path for a in st.areas], ["docs/adr"])
        self.assertEqual([f["text"] for f in A.check(st)], [])


if __name__ == "__main__":
    unittest.main()
