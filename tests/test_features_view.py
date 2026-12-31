"""Tests for features_view.py and the Features view on the Weave map. Stdlib unittest, no network."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "weave" / "scripts"))

import features_view  # noqa: E402
import tapestry  # noqa: E402


def sample_state(features=None, tickets=None, map_data=None, events_tail=None):
    return {
        "project": "demo",
        "root": "/tmp/demo",
        "generated": "2027-01-01T00:00:00Z",
        "harness": "antigravity",
        "tier": "standard",
        "autonomy": "supervised",
        "concurrency": 2,
        "default_tab": "map",
        "features": features if features is not None else [],
        "tickets": tickets if tickets is not None else {},
        "map": map_data,
        "lenses": None,
        "events_tail": events_tail if events_tail is not None else [],
        "next": [],
    }


def make_feature(slug, title=None, tickets=None, approved=True, done=False, merged=False, components=None, changes=None):
    tids = list(tickets or [])
    return {
        "slug": slug,
        "title": title or slug,
        "approved": approved,
        "tickets": tids,
        "counts": {},
        "branch": f"weave/{slug}",
        "repos": [],
        "done": done,
        "merged": merged,
        "page": {
            "title": title or slug,
            "components": list(components or []),
            "confirmed": bool(components),
            "now": "",
            "ideas": [],
            "changes": list(changes or []),
        },
    }


class FeaturesViewTests(unittest.TestCase):
    def test_opens_first(self):
        with_feat = sample_state(
            features=[make_feature("auth", "User login", tickets=["auth/01"])],
            tickets={"auth/01": {"id": "auth/01", "feature": "auth", "title": "Login", "state": "READY", "deps": [], "owns": ["auth/login.py"]}},
        )
        fv_with = features_view.build(with_feat)
        self.assertTrue(fv_with["has_features"])
        self.assertEqual(fv_with["default_lens"], "features")

        st_with = tapestry.read_state(tapestry.render_state(with_feat))
        self.assertTrue(st_with["features_view"]["has_features"])
        self.assertEqual(st_with["features_view"]["default_lens"], "features")

        without_feat = sample_state(features=[], tickets={})
        fv_without = features_view.build(without_feat)
        self.assertFalse(fv_without["has_features"])
        self.assertEqual(fv_without["default_lens"], "deps")

        st_without = tapestry.read_state(tapestry.render_state(without_feat))
        self.assertFalse(st_without["features_view"]["has_features"])
        self.assertEqual(st_without["features_view"]["default_lens"], "deps")

        html = tapestry.render_shell(viz=False)
        self.assertIn("S.features_view", html)
        self.assertIn('data-lens="features"', html)

    def test_box_and_state(self):
        old_auth = make_feature("old-auth", "Legacy login", tickets=["old-auth/01"])
        old_auth["page"]["joined_to"] = "auth"
        old_search = make_feature("old-search", "Legacy search", tickets=["old-search/01"])
        old_search["page"]["joined_to"] = "search"
        state = sample_state(
            features=[
                make_feature("auth", "User login", tickets=["auth/01"]),
                make_feature("billing", "Card billing", tickets=["billing/01"]),
                make_feature("search", "Fast search", tickets=["search/01"], done=True, merged=True),
                make_feature("notes", "Team notes", tickets=["notes/01"], done=True, merged=True),
                old_auth,
                old_search,
            ],
            tickets={
                "auth/01": {"id": "auth/01", "feature": "auth", "title": "Login", "state": "IN_PROGRESS", "deps": [], "owns": ["auth/a.py"]},
                "billing/01": {"id": "billing/01", "feature": "billing", "title": "Charge", "state": "BLOCKED", "deps": [], "owns": ["pay/b.py"]},
                "search/01": {"id": "search/01", "feature": "search", "title": "Index", "state": "INTEGRATED", "deps": [], "owns": ["search/c.py"]},
                "notes/01": {"id": "notes/01", "feature": "notes", "title": "Note", "state": "INTEGRATED", "deps": [], "owns": ["notes/n.py"]},
                "old-auth/01": {"id": "old-auth/01", "feature": "old-auth", "title": "Old", "state": "INTEGRATED", "deps": [], "owns": ["auth/old.py"]},
                "old-search/01": {"id": "old-search/01", "feature": "old-search", "title": "Old search", "state": "BLOCKED", "deps": [], "owns": ["search/old.py"]},
            },
        )
        fv = features_view.build(state)
        self.assertEqual([f["slug"] for f in fv["features"]], ["auth", "billing", "notes", "search"])
        by_slug = {f["slug"]: f for f in fv["features"]}
        self.assertEqual(by_slug["auth"]["state_label"], "in progress")
        self.assertEqual(by_slug["billing"]["state_label"], "blocked")
        self.assertEqual(by_slug["notes"]["state_label"], "merged")
        self.assertEqual(by_slug["search"]["state_label"], "blocked")
        for f in fv["features"]:
            self.assertTrue(f["color"])
            self.assertIn(f["title"], fv["dot"])
            self.assertIn(f["state_label"], fv["dot"])
            self.assertIn(f'class="feat state-{f["state"]}"', fv["dot"])
        self.assertNotIn("Legacy login", fv["dot"])
        self.assertNotIn("Legacy search", fv["dot"])

    def test_lines(self):
        api_feat = make_feature("api", "API", tickets=["api/01", "api/02"])
        api_feat["changes"] = [{"slug": "api.2", "rests_on": ["core"]}]
        ui_feat = make_feature("ui", "UI", tickets=["ui/01"])
        ui_feat["rests_on"] = ["api"]
        state = sample_state(
            features=[
                make_feature("core", "Core", tickets=["core/01"]),
                api_feat,
                ui_feat,
                make_feature("reports", "Reports", tickets=["reports/01", "reports/02"]),
            ],
            tickets={
                "core/01": {"id": "core/01", "feature": "core", "title": "Base", "state": "INTEGRATED", "deps": [], "owns": ["src/shared.py", "src/core.py"]},
                "api/01": {"id": "api/01", "feature": "api", "title": "Endpoints", "state": "IN_PROGRESS", "deps": ["core/01"], "owns": ["src/shared.py", "src/api/routes.py"]},
                "api/02": {"id": "api/02", "feature": "api", "title": "Auth", "state": "READY", "deps": ["core/01"], "owns": ["src/api_auth.py"]},
                "ui/01": {"id": "ui/01", "feature": "ui", "title": "Screens", "state": "READY", "deps": [], "owns": ["web/app.ts"]},
                "reports/01": {"id": "reports/01", "feature": "reports", "title": "Export", "state": "PLANNED", "deps": [], "owns": ["src/api/**"]},
                "reports/02": {"id": "reports/02", "feature": "reports", "title": "Dropped", "state": "CANCELLED", "deps": [], "owns": ["src/core.py"]},
            },
        )
        fv = features_view.build(state)
        builds = [(e["from"], e["to"]) for e in fv["edges"] if e["kind"] == "builds_on"]
        shares = [(e["from"], e["to"]) for e in fv["edges"] if e["kind"] == "shares_code"]
        self.assertEqual(builds, [("api", "core"), ("ui", "api")])
        self.assertEqual(shares, [("api", "core"), ("api", "reports")])
        # none twice
        self.assertEqual(len(fv["edges"]), 4)
        # uses the same glob-overlap rule as loom.globs_overlap (e.g. *.md vs docs/**)
        glob_state = sample_state(
            features=[
                make_feature("docs", "Docs", tickets=["docs/01"]),
                make_feature("notes", "Notes", tickets=["notes/01"]),
            ],
            tickets={
                "docs/01": {"id": "docs/01", "feature": "docs", "title": "Guide", "state": "READY", "deps": [], "owns": ["docs/**"]},
                "notes/01": {"id": "notes/01", "feature": "notes", "title": "Notes", "state": "READY", "deps": [], "owns": ["*.md"]},
            },
        )
        glob_fv = features_view.build(glob_state)
        self.assertEqual(
            [(e["from"], e["to"]) for e in glob_fv["edges"] if e["kind"] == "shares_code"],
            [("docs", "notes")],
        )
        self.assertIn("builds on", fv["dot"])
        self.assertIn("shares code with", fv["dot"])
        # two lines between api and core must not lie on each other when rendered by vendored Graphviz
        import html as html_mod
        import re
        import shutil
        import subprocess
        if shutil.which("node"):
            js = (
                "const Viz = require(process.argv[1]);\n"
                "let dot = ''; process.stdin.on('data', d => dot += d);\n"
                "process.stdin.on('end', async () => {\n"
                "  const v = await Viz.instance();\n"
                "  process.stdout.write(v.renderString(dot, {format: 'svg'}));\n"
                "});\n"
            )
            viz = ROOT / "skills" / "weave" / "scripts" / "vendor" / "viz-global.js"
            out = subprocess.run(["node", "-e", js, str(viz)], input=fv["dot"], capture_output=True, encoding="utf-8", timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            svg = html_mod.unescape(out.stdout)
            by_slug = {f["slug"]: f["id"] for f in fv["features"]}
            a_id, c_id = by_slug["api"], by_slug["core"]
            m1 = re.search(rf'id="e-bo-{a_id}-{c_id}".*?<path[^>]* d="([^"]+)"', svg, re.S)
            m2 = re.search(rf'id="e-sc-{a_id}-{c_id}".*?<path[^>]* d="([^"]+)"', svg, re.S)
            self.assertIsNotNone(m1, "builds-on edge SVG path missing")
            self.assertIsNotNone(m2, "shares-code edge SVG path missing")
            self.assertNotEqual(m1.group(1), m2.group(1))

    def test_click_target(self):
        state = sample_state(
            features=[
                make_feature("auth", "User login", tickets=["auth/01"], components=["Accounts", "API"]),
                make_feature("billing", "Card billing", tickets=["billing/01"], components=[]),
            ],
            tickets={
                "auth/01": {"id": "auth/01", "feature": "auth", "title": "Login", "state": "IN_PROGRESS", "deps": [], "owns": ["auth/login.py"]},
                "billing/01": {"id": "billing/01", "feature": "billing", "title": "Charge", "state": "READY", "deps": [], "owns": ["pay/charge.py"]},
            },
            map_data={
                "components": [
                    {"name": "Accounts", "paths": ["auth/**"]},
                    {"name": "Payments", "paths": ["pay/**"]},
                    {"name": "Store", "paths": ["store/**"]},
                ],
                "edges": [],
            },
        )
        fv = features_view.build(state)
        by_slug = {f["slug"]: f for f in fv["features"]}
        self.assertEqual(by_slug["auth"]["components"], ["Accounts", "API"])
        self.assertEqual(by_slug["billing"]["components"], ["Payments"])
        for f in fv["features"]:
            node_id = "n-" + f["id"]
            self.assertEqual(f["page"], f"feature:{f['slug']}")
            self.assertIn(node_id, fv["by_id"])
            self.assertEqual(fv["by_id"][node_id]["slug"], f["slug"])
            self.assertEqual(fv["by_id"][node_id]["page"], f["page"])
            self.assertEqual(fv["by_id"][node_id]["components"], f["components"])
            self.assertIn(f'id="{node_id}"', fv["dot"])
        html = tapestry.render_shell(viz=False)
        self.assertIn("fv.by_id", html)
        self.assertIn("featpage", html)
        self.assertIn("lightFeature", html)

    def test_same_input_same_picture(self):
        fa = make_feature("alpha", "Alpha", tickets=["alpha/01"])
        fb = make_feature("beta", "Beta", tickets=["beta/01"])
        ta = {"id": "alpha/01", "feature": "alpha", "title": "A", "state": "READY", "deps": [], "owns": ["shared.py"]}
        tb = {"id": "beta/01", "feature": "beta", "title": "B", "state": "IN_PROGRESS", "deps": ["alpha/01"], "owns": ["shared.py"]}
        s1 = sample_state(features=[fa, fb], tickets={"alpha/01": ta, "beta/01": tb})
        s2 = sample_state(features=[fb, fa], tickets={"beta/01": tb, "alpha/01": ta})

        fv1 = features_view.build(s1)
        fv2 = features_view.build(s2)
        self.assertEqual(fv1, fv2)
        self.assertEqual(tapestry.render_state(s1), tapestry.render_state(s1))

        page = tapestry.render(s1, viz=True)
        shell = tapestry.render_shell(viz=False)
        self.assertNotIn("fetch(", shell)
        self.assertNotRegex(shell, r'<script[^>]+src=["\']https?://')
        self.assertNotRegex(shell, r'<link[^>]+href=["\']https?://')
        self.assertIn("Viz", page)

    def test_forty_features(self):
        states = ["PLANNED", "READY", "IN_PROGRESS", "BLOCKED", "INTEGRATED"]
        feats = []
        tix = {}
        for i in range(1, 41):
            slug = f"feat-{i:02d}"
            tid = f"{slug}/01"
            feats.append(make_feature(slug, f"Feature {i:02d}", tickets=[tid], done=(states[i % len(states)] == "INTEGRATED")))
            tix[tid] = {
                "id": tid,
                "feature": slug,
                "title": f"Work {i:02d}",
                "state": states[i % len(states)],
                "deps": [f"feat-{i - 1:02d}/01"] if i > 1 and i % 4 == 0 else [],
                "owns": [f"mod_{i // 5}/file.py"],
            }
        fv = features_view.build(sample_state(features=feats, tickets=tix))
        self.assertEqual(len(fv["features"]), 40)
        self.assertIn("digraph features {", fv["dot"])
        self.assertIn("Feature 40", fv["dot"])

        import shutil
        import subprocess
        if shutil.which("node"):
            js = (
                "const Viz = require(process.argv[1]);\n"
                "let dot = ''; process.stdin.on('data', d => dot += d);\n"
                "process.stdin.on('end', async () => {\n"
                "  const v = await Viz.instance();\n"
                "  process.stdout.write(v.renderString(dot, {format: 'svg'}));\n"
                "});\n"
            )
            viz = ROOT / "skills" / "weave" / "scripts" / "vendor" / "viz-global.js"
            out = subprocess.run(["node", "-e", js, str(viz)], input=fv["dot"], capture_output=True, encoding="utf-8", timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("<svg", out.stdout)

        shell = tapestry.render_shell(viz=False)
        self.assertIn(".featwrap {", shell)
        self.assertIn("overflow: auto", shell)
        self.assertIn(".featwrap svg { max-width: none;", shell)
        self.assertIn("prefers-color-scheme: dark", shell)
        self.assertIn('data-theme="dark"', shell)
        self.assertIn("@media (max-width: 640px)", shell)

    def test_titles_are_text(self):
        evil = "<script>alert(1)</script>"
        state = sample_state(
            features=[make_feature("xss", evil, tickets=["xss/01"])],
            tickets={"xss/01": {"id": "xss/01", "feature": "xss", "title": evil, "state": "READY", "deps": [], "owns": ["a.py"]}},
        )
        fv = features_view.build(state)
        self.assertNotIn("<script>", fv["dot"])
        self.assertNotIn("</script>", fv["dot"])
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", fv["dot"])
        self.assertNotIn("</script>", tapestry.render_state(state))

        import shutil
        import subprocess
        if shutil.which("node"):
            js = (
                "const Viz = require(process.argv[1]);\n"
                "let dot = ''; process.stdin.on('data', d => dot += d);\n"
                "process.stdin.on('end', async () => {\n"
                "  const v = await Viz.instance();\n"
                "  process.stdout.write(v.renderString(dot, {format: 'svg'}));\n"
                "});\n"
            )
            viz = ROOT / "skills" / "weave" / "scripts" / "vendor" / "viz-global.js"
            out = subprocess.run(["node", "-e", js, str(viz)], input=fv["dot"], capture_output=True, encoding="utf-8", timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertNotIn("<script>", out.stdout)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", out.stdout)


if __name__ == "__main__":
    unittest.main()
