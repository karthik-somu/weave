"""Tests for features_view.py and the Features view on the Weave map. Stdlib unittest, no network."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(ROOT / "skills" / "weave" / "scripts"))

import quick  # noqa: E402
import features_view  # noqa: E402
import loom  # noqa: E402
import tapestry  # noqa: E402


def _extract_page_js() -> str:
    shell = tapestry.render_shell(viz=False)
    m = re.search(r"<script>\n(let S = null.*)</script>\n<script src=\"state\.js\">", shell, re.S)
    if not m:
        raise AssertionError("could not find inline dashboard script")
    return m.group(1)


def _run_page_js(scenario_js: str, state: dict, with_viz: bool = False, viz_throws: bool = False) -> dict:
    """Run tapestry's inline JS against a minimal DOM stub under node and return JSON output."""
    if not shutil.which("node"):
        raise unittest.SkipTest("node not available")
    page_js = _extract_page_js()
    state_with_fv = tapestry.read_state(tapestry.render_state(state))
    harness = r"""
const vm = require('vm');
const payload = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const mkClassList = (init = []) => {
  const s = new Set(init);
  return {
    add: (...xs) => xs.forEach(x => s.add(x)),
    remove: (...xs) => xs.forEach(x => s.delete(x)),
    toggle: (x, f) => (f === undefined ? (s.has(x) ? s.delete(x) : s.add(x)) : (f ? s.add(x) : s.delete(x))),
    contains: x => s.has(x),
    list: () => Array.from(s),
  };
};
const scrollLog = [];
const mkEl = (id = "", classes = []) => {
  const el = {
    id, textContent: "", title: "", innerHTML: "", dataset: {},
    scrollLeft: 0, scrollTop: 0,
    classList: mkClassList(classes), children: [], listeners: {},
    onclick: null,
    scrollIntoView() {
      const fw = dynEls['featwrap'];
      scrollLog.push({id: this.id, hasSvg: !!(fw && fw.children.length > 0)});
    },
    addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
    replaceChildren(...cs) { this.children = cs; this.innerHTML = ""; },
    querySelector() { return null; },
    removeAttribute() {},
    setAttribute() {},
    querySelectorAll(sel) {
      if (sel === 'g.node') return this.children.filter(c => c.classList.contains('node'));
      if (sel === 'g.edge') return this.children.filter(c => c.classList.contains('edge'));
      return [];
    },
    cloneNode() {
      const c = mkEl(this.id, this.classList.list());
      c.children = this.children.map(ch => ch.cloneNode());
      return c;
    },
  };
  return el;
};
const viewEl = mkEl('view');
const fixed = { proj: mkEl('proj'), meta: mkEl('meta'), tabs: mkEl('tabs'), view: viewEl, toast: mkEl('toast') };
let dynEls = {};
let lensButtons = [];
function refreshDom() {
  dynEls = {};
  for (const m of viewEl.innerHTML.matchAll(/id="([^"]+)"/g)) dynEls[m[1]] = mkEl(m[1]);
  lensButtons = [];
  for (const m of viewEl.innerHTML.matchAll(/<button[^>]*data-lens="([^"]+)"[^>]*>([^<]*)<\/button>/g)) {
    const b = mkEl(); b.dataset.lens = m[1]; b.textContent = m[2]; b.raw = m[0];
    lensButtons.push(b);
  }
}
Object.defineProperty(viewEl, 'innerHTML', {
  get() { return this._html || ""; },
  set(v) { this._html = String(v); refreshDom(); },
});
const sandbox = {
  console, setTimeout, Promise, Date, Object, Array, Set, Map, JSON, Math, RegExp, String, Number, Boolean, Error,
  setInterval: () => 0,
  location: { hash: "#map" },
  history: { replaceState() {} },
  window: { scrollY: 0, scrollTo() {}, addEventListener() {} },
  document: {
    title: "",
    body: { contains: el => el && (Object.values(fixed).includes(el) || Object.values(dynEls).includes(el)) },
    getElementById: id => fixed[id] || dynEls[id] || null,
    querySelectorAll: sel => sel === '.lenses button[data-lens]' ? lensButtons : [],
    createElement: () => mkEl(),
  },
  _getButtons: () => lensButtons,
  _getDyn: id => dynEls[id] || null,
  _getViewHtml: () => viewEl.innerHTML,
  _getScrollLog: () => scrollLog,
  _state: payload.state,
};
if (payload.with_viz) {
  sandbox.Viz = {
    instance: async () => ({
      renderSVGElement(dot) {
        if (payload.viz_throws) throw new Error("viz boom");
        const svg = mkEl('svg');
        for (const m of dot.matchAll(/id="(n-[^"]+)"/g)) {
          svg.children.push(mkEl(m[1], ['node']));
        }
        for (const m of dot.matchAll(/id="(e-[^"]+)"/g)) {
          svg.children.push(mkEl(m[1], ['edge']));
        }
        return svg;
      },
    }),
  };
}
vm.createContext(sandbox);
vm.runInContext(payload.page_js, sandbox);
(async () => {
  const res = await vm.runInContext(`(async () => { ${payload.scenario_js} })()`, sandbox);
  process.stdout.write(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
    inp = json.dumps({
        "page_js": page_js,
        "scenario_js": scenario_js,
        "state": state_with_fv,
        "with_viz": with_viz,
        "viz_throws": viz_throws,
    })
    out = subprocess.run(["node", "-e", harness], input=inp, capture_output=True, encoding="utf-8", timeout=30)
    if out.returncode != 0:
        raise AssertionError(f"node harness failed: {out.stderr}")
    return json.loads(out.stdout)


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
        with_feat_no_map = sample_state(
            features=[make_feature("auth", "User login", tickets=["auth/01"])],
            tickets={"auth/01": {"id": "auth/01", "feature": "auth", "title": "Login", "state": "READY", "deps": [], "owns": ["auth/login.py"]}},
        )
        fv_with = features_view.build(with_feat_no_map)
        self.assertTrue(fv_with["has_features"])
        self.assertEqual(fv_with["default_lens"], "features")

        # Features + no map: opens on Features view, shows fallback when Viz absent,
        # and one click switches to Parts of the code ("No Weave map yet") and back.
        res_no_map = _run_page_js(
            """
            window.weaveState(_state);
            await new Promise(r => setTimeout(r, 0));
            const openLens = LENS;
            const openHtml = _getViewHtml();
            const openBtns = _getButtons().map(b => [b.dataset.lens, b.textContent]);
            const fallbackHtml = _getDyn('featwrap') ? _getDyn('featwrap').innerHTML : "";
            const toParts = _getButtons().find(b => b.dataset.lens === 'deps');
            if (toParts && toParts.onclick) toParts.onclick();
            const partsLens = LENS;
            const partsHtml = _getViewHtml();
            const partsBtns = _getButtons().map(b => [b.dataset.lens, b.textContent]);
            const backFeat = _getButtons().find(b => b.dataset.lens === 'features');
            if (backFeat && backFeat.onclick) backFeat.onclick();
            return {openLens, openHtml, openBtns, fallbackHtml, partsLens, partsHtml, partsBtns, backLens: LENS};
            """,
            with_feat_no_map,
            with_viz=False,
        )
        self.assertEqual(res_no_map["openLens"], "features")
        self.assertIn('id="featwrap"', res_no_map["openHtml"])
        self.assertIn("Click a Feature box above to see its page.", res_no_map["openHtml"])
        self.assertEqual(res_no_map["openBtns"], [["features", "Features"], ["deps", "Parts of the code"]])
        self.assertIn("The map could not be drawn here.", res_no_map["fallbackHtml"])
        self.assertIn("User login", res_no_map["fallbackHtml"])
        self.assertIn("ready", res_no_map["fallbackHtml"])
        self.assertEqual(res_no_map["partsLens"], "deps")
        self.assertIn("No Weave map yet.", res_no_map["partsHtml"])
        self.assertEqual(res_no_map["partsBtns"], [["features", "Features"], ["deps", "Parts of the code"]])
        self.assertEqual(res_no_map["backLens"], "features")

        # Features + map without lenses (mapView): one click switches to mapView and back
        with_feat_and_map = sample_state(
            features=[make_feature("auth", "User login", tickets=["auth/01"])],
            tickets={"auth/01": {"id": "auth/01", "feature": "auth", "title": "Login", "state": "READY", "deps": [], "owns": ["auth/login.py"]}},
            map_data={
                "components": [{"name": "Accounts", "purpose": "Auth", "paths": ["auth/**"], "files": 1, "tickets": [], "status": "built"}],
                "edges": [],
                "commit": "abc1234",
                "detail": "standard",
            },
        )
        res_with_map = _run_page_js(
            """
            window.weaveState(_state);
            await new Promise(r => setTimeout(r, 0));
            const fallbackHtml = _getDyn('featwrap') ? _getDyn('featwrap').innerHTML : "";
            const toParts = _getButtons().find(b => b.dataset.lens === 'deps');
            if (toParts && toParts.onclick) toParts.onclick();
            const partsHtml = _getViewHtml();
            const backFeat = _getButtons().find(b => b.dataset.lens === 'features');
            if (backFeat && backFeat.onclick) backFeat.onclick();
            return {fallbackHtml, partsHtml, backLens: LENS};
            """,
            with_feat_and_map,
            with_viz=True,
            viz_throws=True,
        )
        self.assertIn("The map could not be drawn here.", res_with_map["fallbackHtml"])
        self.assertIn("User login", res_with_map["fallbackHtml"])
        self.assertIn('id="mapsvg"', res_with_map["partsHtml"])
        self.assertEqual(res_with_map["backLens"], "features")

        # Without Features: opens on parts of the code (deps), not Features view
        without_feat = sample_state(features=[], tickets={})
        fv_without = features_view.build(without_feat)
        self.assertFalse(fv_without["has_features"])
        self.assertEqual(fv_without["default_lens"], "deps")
        res_empty = _run_page_js(
            """
            window.weaveState(_state);
            return {openLens: LENS, openHtml: _getViewHtml()};
            """,
            without_feat,
            with_viz=False,
        )
        self.assertEqual(res_empty["openLens"], "deps")
        self.assertNotIn('id="featwrap"', res_empty["openHtml"])
        self.assertIn("No Weave map yet.", res_empty["openHtml"])

        # Without Features but with map + lenses: lensView hides the Features button
        without_feat_with_map = sample_state(
            features=[],
            tickets={},
            map_data={
                "components": [{"name": "Core", "purpose": "Core", "paths": ["core/**"], "files": 1, "tickets": [], "status": "built"}],
                "edges": [],
                "commit": "abc1234",
                "detail": "standard",
            },
        )
        without_feat_with_map["lenses"] = {
            "dot": 'digraph m { c1 [id="n-c1"]; }',
            "services": [],
            "code_edges": [],
            "comp_coupling": [],
            "methods": {},
            "impact": {},
        }
        res_no_feat_lens = _run_page_js(
            """
            window.weaveState(_state);
            await new Promise(r => setTimeout(r, 0));
            return {openLens: LENS, btns: _getButtons().map(b => b.dataset.lens)};
            """,
            without_feat_with_map,
            with_viz=True,
        )
        without_feat_with_map["map"]["drift"] = {"stale": False}
        # An open Features view whose last Feature goes away falls back to the parts of the code
        res_gone = _run_page_js(
            """
            window.weaveState({..._state, version: "before", features_view: {has_features: true, default_lens: "features", features: [], edges: [], by_id: {}, dot: ""}});
            const before = LENS;
            window.weaveState(_state);
            await new Promise(r => setTimeout(r, 0));
            return {before, after: LENS, html: _getViewHtml()};
            """,
            without_feat_with_map,
            with_viz=True,
        )
        self.assertEqual([res_gone["before"], res_gone["after"]], ["features", "deps"])
        self.assertIn('data-lens="deps" class="on"', res_gone["html"])
        self.assertEqual(res_no_feat_lens["openLens"], "deps")
        self.assertNotIn("features", res_no_feat_lens["btns"])

    def test_box_and_state(self):
        old_auth = make_feature("old-auth", "Legacy login", tickets=["old-auth/01"])
        old_auth["page"]["joined_to"] = "auth"
        old_search = make_feature("old-search", "Legacy search", tickets=["old-search/01"])
        old_search["page"]["joined_to"] = "search"
        rejected_feat = make_feature(
            "reject-me", "Rejected work", tickets=["reject-me/01"], done=True,
            changes=[{"key": "reject-me", "title": "Rejected work", "tickets": ["reject-me/01"], "state": "rejected", "url": ""}],
        )
        stopped_feat = make_feature(
            "stop-me", "Stopped work", tickets=["stop-me/01"], approved=True,
            changes=[{"key": "stop-me", "title": "Stopped work", "tickets": ["stop-me/01"], "state": "stopped", "url": ""}],
        )
        ready_feat = make_feature("ready-one", "Ready work", tickets=["ready-one/01"], approved=True)
        state = sample_state(
            features=[
                make_feature("auth", "User login", tickets=["auth/01"]),
                make_feature("billing", "Card billing", tickets=["billing/01"]),
                make_feature("search", "Fast search", tickets=["search/01"], done=True, merged=True),
                make_feature("notes", "Team notes", tickets=["notes/01"], done=True, merged=True),
                rejected_feat,
                stopped_feat,
                ready_feat,
                old_auth,
                old_search,
            ],
            tickets={
                "auth/01": {"id": "auth/01", "feature": "auth", "title": "Login", "state": "IN_PROGRESS", "deps": [], "owns": ["auth/a.py"]},
                "billing/01": {"id": "billing/01", "feature": "billing", "title": "Charge", "state": "BLOCKED", "deps": [], "owns": ["pay/b.py"]},
                "search/01": {"id": "search/01", "feature": "search", "title": "Index", "state": "INTEGRATED", "deps": [], "owns": ["search/c.py"]},
                "notes/01": {"id": "notes/01", "feature": "notes", "title": "Note", "state": "INTEGRATED", "deps": [], "owns": ["notes/n.py"]},
                "reject-me/01": {"id": "reject-me/01", "feature": "reject-me", "title": "Rej", "state": "INTEGRATED", "deps": [], "owns": ["rej/r.py"]},
                "stop-me/01": {"id": "stop-me/01", "feature": "stop-me", "title": "Stop", "state": "READY", "deps": [], "owns": ["stop/s.py"]},
                "ready-one/01": {"id": "ready-one/01", "feature": "ready-one", "title": "Go", "state": "READY", "deps": [], "owns": ["go/g.py"]},
                "old-auth/01": {"id": "old-auth/01", "feature": "old-auth", "title": "Old", "state": "INTEGRATED", "deps": [], "owns": ["auth/old.py"]},
                "old-search/01": {"id": "old-search/01", "feature": "old-search", "title": "Old search", "state": "BLOCKED", "deps": [], "owns": ["search/old.py"]},
            },
        )
        fv = features_view.build(state)
        self.assertEqual([f["slug"] for f in fv["features"]], ["auth", "billing", "notes", "ready-one", "reject-me", "search", "stop-me"])
        by_slug = {f["slug"]: f for f in fv["features"]}
        self.assertEqual(by_slug["auth"]["state_label"], "in progress")
        self.assertEqual(by_slug["billing"]["state_label"], "blocked")
        self.assertEqual(by_slug["notes"]["state_label"], "merged")
        self.assertEqual(by_slug["search"]["state_label"], "blocked")
        self.assertEqual(by_slug["ready-one"]["state_label"], "ready")
        self.assertEqual(by_slug["reject-me"]["state"], "rejected")
        self.assertEqual(by_slug["reject-me"]["state_label"], "rejected")
        self.assertEqual(by_slug["stop-me"]["state"], "stopped")
        self.assertEqual(by_slug["stop-me"]["state_label"], "stopped, waiting for your answer")
        # distinct colours aligned with dashboard --s-* palette
        self.assertNotEqual(by_slug["ready-one"]["color"], by_slug["auth"]["color"])
        self.assertEqual(by_slug["ready-one"]["color"], "#2f7fd1")
        self.assertEqual(by_slug["auth"]["color"], "#d18a1f")
        self.assertEqual(by_slug["billing"]["color"], "#b3261e")
        all_colors = [c for _, c in features_view.STATE_STYLE.values()]
        self.assertEqual(len(all_colors), len(set(all_colors)), "every state must have its own colour")
        for f in fv["features"]:
            self.assertTrue(f["color"])
            self.assertIn(f["title"], fv["dot"])
            self.assertIn(f["state_label"], fv["dot"])
            self.assertIn(f'class="feat state-{f["state"]}"', fv["dot"])
        self.assertNotIn("Legacy login", fv["dot"])
        self.assertNotIn("Legacy search", fv["dot"])

        # The user is only told to act when nothing is left for an agent to do
        label = self._one_state
        ok, no = {"pass": True}, {"pass": False}
        passed, failed = {"verdict": "pass"}, {"verdict": "fail"}
        yours, checked = "waiting for your review", "being checked"
        for want, extra in [
            (checked, {}),
            (checked, {"sign_off": "Asha"}),
            (checked, {"risk": "high", "rounds": [{"machine": ok}]}),
            (checked, {"rounds": [{"machine": no, "review": passed}]}),
            (checked, {"rounds": [{"machine": ok, "review": failed}]}),
            (checked, {"proof": ["tests/p.py"], "rounds": [{"machine": ok, "review": passed}]}),
            (checked, {"rounds": [{"machine": ok, "review": passed, "human": failed}]}),
            (checked, {"rounds": [{"machine": ok, "review": passed}, {"machine": ok}]}),
            (yours, {"sign_off": "Asha", "rounds": [{"machine": ok, "review": passed}]}),
            (yours, {"risk": "high", "rounds": [{"machine": ok, "review": passed}]}),
            (yours, {"proof": ["tests/p.py"], "rounds": [{"machine": ok, "proof": ok, "review": passed}]}),
        ]:
            with self.subTest(want=want, extra=extra):
                self.assertEqual(label(["AWAITING_VERIFICATION"], extra), want)
        self.assertEqual(label(["AWAITING_VERIFICATION", "IN_PROGRESS"]), "in progress")
        self.assertEqual(label(["INTEGRATED"], provisional=["one/01"]), yours)
        self.assertEqual(label(["INTEGRATED"]), "ready for PR")
        self.assertEqual(label(["CANCELLED"]), "cancelled")

        # A Ticket set aside with a question waits for the user; any other blocked one is just blocked
        asks = {"snag": "Parked (question): which colour? (was IN_PROGRESS)"}
        self.assertEqual(label(["BLOCKED"], asks), "stopped, waiting for your answer")
        self.assertEqual(label(["BLOCKED", "IN_PROGRESS"], asks), "stopped, waiting for your answer")
        self.assertEqual(label(["BLOCKED"], {"snag": "the staging server is down"}), "blocked")
        self.assertEqual(label(["BLOCKED"], {"snag": None}), "blocked")

        # A cancelled Change doesn't hide that the others are merged
        partly = make_feature("one", "one", tickets=["one/01", "one/02"], done=True,
                              changes=[{"key": "one", "state": "merged"}, {"key": "one.2", "state": "cancelled"}])
        partly_fv = features_view.build(sample_state(features=[partly], tickets={
            "one/01": {"id": "one/01", "feature": "one", "state": "INTEGRATED"},
            "one/02": {"id": "one/02", "feature": "one", "state": "CANCELLED"}}))
        self.assertEqual(partly_fv["features"][0]["state_label"], "merged")

        # A joined Feature's work counts as the home Feature's own
        self.assertEqual(label(["INTEGRATED"], joined=["READY"]), "ready")
        self.assertEqual(label(["INTEGRATED"], joined=["READY"], merged=True), "ready")
        self.assertEqual(label(["INTEGRATED"], joined=["PLANNED"], joined_approved=False), "planned")
        self.assertEqual(label(["INTEGRATED"], joined=["INTEGRATED"]), "ready for PR")
        self.assertEqual(label(["INTEGRATED"], joined=["INTEGRATED"], joined_provisional=["old/01"]), yours)

    def _one_state(self, states, extra=None, provisional=None, merged=False, joined=(), joined_approved=True, joined_provisional=None):
        """The words on the box of Feature `one`, with a Feature `old` joined to it when `joined` has states."""
        feats, tix = [], {}
        for slug, sts, owes, yes in (("one", states, provisional, True), ("old", joined, joined_provisional, joined_approved)):
            if not sts:
                continue
            ids = [f"{slug}/{n:02d}" for n in range(1, len(sts) + 1)]
            done = all(x in ("INTEGRATED", "CANCELLED") for x in sts) and not owes     # as loom.snapshot() sets it
            f = make_feature(slug, slug, tickets=ids, done=done, approved=yes, merged=merged and slug == "one")
            if owes:
                f["provisional"] = owes
            if slug == "old":
                f["page"]["joined_to"] = "one"
            feats.append(f)
            for i, x in zip(ids, sts):
                tix[i] = {"id": i, "feature": slug, "title": i, "state": x, "deps": [], "owns": [f"{i}.py"],
                          "risk": "low", "sign_off": "", "proof": [], "rounds": [], **(extra or {})}
        fv = features_view.build(sample_state(features=feats, tickets=tix))
        self.assertEqual([f["slug"] for f in fv["features"]], ["one"])
        return fv["features"][0]["state_label"]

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
        # a cancelled Ticket waits for nothing
        state["tickets"]["reports/02"]["deps"] = ["ui/01"]
        self.assertEqual([(e["from"], e["to"]) for e in features_view.build(state)["edges"] if e["kind"] == "builds_on"], builds)
        state["tickets"]["reports/02"]["state"] = "READY"
        self.assertIn(("reports", "ui"), [(e["from"], e["to"]) for e in features_view.build(state)["edges"] if e["kind"] == "builds_on"])
        state["tickets"]["reports/02"].update(state="CANCELLED", deps=[])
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

        # 6 Features that own one file make 15 pairs: those not drawn are counted, and the page says so
        six = [f"six-{i}" for i in range(6)]
        six_state = sample_state(
            features=[make_feature(x, x, tickets=[f"{x}/01"]) for x in six],
            tickets={f"{x}/01": {"id": f"{x}/01", "feature": x, "title": x, "state": "READY", "deps": [], "owns": ["one.py"]} for x in six},
        )
        six_fv = features_view.build(six_state)
        self.assertGreater(six_fv["shares_left_out"], 0)
        self.assertEqual(len(six_fv["edges"]) + six_fv["shares_left_out"], 15)
        self.assertEqual(fv["shares_left_out"], 0)
        if shutil.which("node"):
            open_page = "window.weaveState(_state); return {html: _getViewHtml()};"
            self.assertIn(f"{six_fv['shares_left_out']} more pairs of Features share code", _run_page_js(open_page, six_state)["html"])
            self.assertNotIn("of Features share code", _run_page_js(open_page, state)["html"])

        # Real loom record: Change resting on Change survives more than 60 later events
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "demo"
            repo.mkdir()
            quick.sh("git init -b main && git config user.name test && git config user.email test@example.com", repo)
            (repo / "README.md").write_text("hi\n", encoding="utf-8")
            quick.sh("git add -A && git commit -qm init", repo)
            orch = repo / ".orchestrator"
            (orch / "features" / "core" / "issues").mkdir(parents=True)
            (orch / "features" / "ui" / "issues").mkdir(parents=True)
            (orch / "config.toml").write_text('[project]\nname = "demo"\nbase_branch = "main"\n', encoding="utf-8")
            (orch / "features" / "core" / "issues" / "01-base.md").write_text(
                "# 01: Base\n\n**State:** INTEGRATED\n\n**Owns:** src/core.py\n\n- [x] done\n",
                encoding="utf-8",
            )
            (orch / "features" / "ui" / "issues" / "01-screen.md").write_text(
                "# 01: Screen\n\n**State:** READY\n\n**Owns:** src/ui.py\n\n- [ ] works\n",
                encoding="utf-8",
            )
            lm = loom.Loom(repo)
            lm.event("branch", None, change="ui", rests_on={"core": "abc1234"})
            for i in range(65):
                lm.event("note", None, n=i)
            snap = lm.snapshot()
            self.assertFalse(any(e.get("ev") == "branch" for e in snap["events_tail"]))
            real_fv = features_view.build(snap)
            self.assertIn(
                ("ui", "core"),
                [(e["from"], e["to"]) for e in real_fv["edges"] if e["kind"] == "builds_on"],
            )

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
            self.assertNotIn("page", f)
            self.assertIn(node_id, fv["by_id"])
            self.assertEqual(fv["by_id"][node_id]["slug"], f["slug"])
            self.assertEqual(fv["by_id"][node_id]["components"], f["components"])
            self.assertIn(f'id="{node_id}"', fv["dot"])

        # Execute the real click handler under node: sets FEAT, renders #featpage and #featparts, lights parts
        state["lenses"] = {
            "dot": 'digraph m { c1 [id="n-c1"]; c2 [id="n-c2"]; c3 [id="n-c3"]; }',
            "services": [],
            "code_edges": [],
            "comp_coupling": [],
            "methods": {},
            "impact": {},
        }
        res = _run_page_js(
            """
            window.weaveState(_state);
            await new Promise(r => setTimeout(r, 0));
            const wrap = _getDyn('featwrap');
            wrap.scrollLeft = 180;
            wrap.scrollTop = 95;
            const svg = wrap.children[0];
            const authNode = svg.children.find(g => g.id === 'n-f1');
            authNode.listeners.click[0]({ stopPropagation() {} });
            await new Promise(r => setTimeout(r, 0));
            const wrapAfterClick = _getDyn('featwrap');
            const clickScroll = [wrapAfterClick.scrollLeft, wrapAfterClick.scrollTop];
            const scrollEventsAfterClick = _getScrollLog().slice();
            const pwrap = _getDyn('featpartswrap');
            const psvg = pwrap && pwrap.children[0];
            const lit = psvg ? psvg.children.filter(g => g.classList.contains('lit')).map(g => g.dataset.n) : [];
            const dim = psvg ? psvg.children.filter(g => g.classList.contains('dim')).map(g => g.dataset.n) : [];
            // Live state update must also keep scroll position and not jump to #featpage
            window.weaveState(_state);
            await new Promise(r => setTimeout(r, 0));
            const wrapAfterUpdate = _getDyn('featwrap');
            const updateScroll = [wrapAfterUpdate.scrollLeft, wrapAfterUpdate.scrollTop];
            const scrollEventsAfterUpdate = _getScrollLog().slice();
            return {feat: FEAT, html: _getViewHtml(), lit, dim, clickScroll, scrollEventsAfterClick, updateScroll, scrollEventsAfterUpdate};
            """,
            state,
            with_viz=True,
        )
        self.assertEqual(res["feat"], "auth")
        self.assertIn('id="featpage"', res["html"])
        self.assertIn("User login", res["html"])
        self.assertIn('id="featparts"', res["html"])
        self.assertEqual(res["lit"], ["Accounts"])
        self.assertEqual(res["dim"], ["Payments", "Store"])
        self.assertEqual(res["clickScroll"], [180, 95])
        self.assertEqual(res["scrollEventsAfterClick"], [{"id": "featpage", "hasSvg": True}])
        self.assertEqual(res["updateScroll"], [180, 95])
        self.assertEqual(res["scrollEventsAfterUpdate"], [{"id": "featpage", "hasSvg": True}])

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

    def test_outside_services_keep_their_look(self):
        """The general box rule must weigh no more than the later rule for Outside services, or it wins over it."""
        shell = tapestry.render_shell(viz=False)
        general = shell.index(".vizwrap:where(:not(.featwrap)) svg g.node path, .vizwrap:where(:not(.featwrap)) svg g.node polygon, "
                              ".vizwrap:where(:not(.featwrap)) svg g.node ellipse {")
        self.assertGreater(shell.index(".vizwrap svg g.svc path, .vizwrap svg g.svc polygon {"), general)
        self.assertNotIn(".vizwrap:not(", shell)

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
        narrow = re.search(r"@media \(max-width: 640px\) \{(.*?\})\s*\}", shell, re.S)
        self.assertIsNotNone(narrow)
        self.assertEqual(re.findall(r"([^{}]+)\{", narrow[1].replace("\n", "")), ["  .featwrap "], "other tabs keep their look")

        # 40 Features all owning one common file (e.g. loom.py) must not produce 780 lines
        shared_feats = []
        shared_tix = {}
        for i in range(1, 41):
            slug = f"shared-{i:02d}"
            tid = f"{slug}/01"
            shared_feats.append(make_feature(slug, f"Shared {i:02d}", tickets=[tid]))
            owns = ["skills/weave/scripts/loom.py"]
            if i in (1, 2):
                owns.append("skills/weave/scripts/special.py")
            shared_tix[tid] = {
                "id": tid,
                "feature": slug,
                "title": f"Touch {i:02d}",
                "state": "READY",
                "deps": [f"shared-{i - 1:02d}/01"] if i > 1 and i % 8 == 0 else [],
                "owns": owns,
            }
        shared_fv = features_view.build(sample_state(features=shared_feats, tickets=shared_tix))
        shares_edges = [e for e in shared_fv["edges"] if e["kind"] == "shares_code"]
        self.assertLessEqual(len(shares_edges), 40)
        self.assertEqual([(e["from"], e["to"]) for e in shares_edges], [("shared-01", "shared-02")])
        self.assertTrue(any(c["path"] == "skills/weave/scripts/loom.py" and c["count"] == 40 for c in shared_fv.get("common_files", [])))
        self.assertIn("skills/weave/scripts/loom.py", shared_fv["dot"])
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
            out = subprocess.run(["node", "-e", js, str(viz)], input=shared_fv["dot"], capture_output=True, encoding="utf-8", timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            m_h = re.search(r'<svg[^>]*height="([0-9.]+)pt"', out.stdout)
            self.assertIsNotNone(m_h)
            self.assertLess(float(m_h.group(1)), 4000.0)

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
