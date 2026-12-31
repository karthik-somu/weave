"""features_view: the map's Features view, worked out from weave's snapshot by code alone.

One box per Feature, its state in words and colour, and lines for "builds on" (Tickets waiting on
Tickets, Changes resting on Changes) and "shares code with" (overlapping Ticket Owns). Drawn by the
vendored Graphviz, deterministic and offline. Standard library only.
"""
from __future__ import annotations

from collections import defaultdict

import changes
import draft
import loom
import unattended

STATE_STYLE: dict[str, tuple[str, str]] = {
    "blocked": ("blocked", "#b3261e"),
    "rework": ("rework", "#e0652b"),
    "stopped": ("stopped, waiting for your answer", "#8f3f71"),
    "rejected": ("rejected", "#6e473b"),
    "attention": ("waiting for your review", "#c2185b"),
    "checking": ("being checked", "#1f9fa6"),
    "paused": ("paused", "#b07ad9"),
    "in_progress": ("in progress", "#d18a1f"),
    "ready": ("ready", "#2f7fd1"),
    "planned": ("planned", "#9a968e"),
    "done": ("ready for PR", "#3d9a50"),
    "merged": ("merged", "#24693a"),
    "cancelled": ("cancelled", "#b8b4ac"),
}

MAX_FEATURES_PER_FILE = 6
MAX_SHARES_PER_FEATURE = 4

DOT_HEAD = (
    '  graph [rankdir=LR, splines=true, concentrate=false, nodesep=0.45, ranksep=0.85, '
    'bgcolor="transparent", fontname="Helvetica", pad=0.25];\n'
    '  node [shape=box, style="rounded,filled", fillcolor="white", fontname="Helvetica", '
    'fontsize=11, margin="0.20,0.10"];\n'
    '  edge [fontname="Helvetica", fontsize=9, arrowsize=0.75];\n'
)


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _h(s: str) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def _cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def _norm_path(p: str) -> str:
    return draft.strip_dot_slash(p.strip().replace("\\", "/")).lstrip("/")


def _globs_overlap(a: str, b: str) -> bool:
    a, b = _norm_path(a), _norm_path(b)
    if not a or not b:
        return False
    return loom.globs_overlap(a, b)


def _visible_features(state: dict) -> tuple[list[dict], dict[str, str]]:
    """Return (visible features sorted by slug, map of any slug -> its visible home slug)."""
    feats = state.get("features") or []
    visible = [f for f in feats if not ((f.get("page") or {}).get("joined_to"))]
    visible.sort(key=lambda f: f.get("slug", ""))
    home = {f.get("slug", ""): f.get("slug", "") for f in visible}
    for f in feats:
        slug = f.get("slug", "")
        jt = (f.get("page") or {}).get("joined_to")
        if jt and jt in home:
            home[slug] = home[jt]
    return visible, home


def _waits_for_user(t: dict) -> bool:
    """Whether the agents' checks of a Ticket all passed, so that only the user's review, sign-off or answer is left."""
    if t.get("state") != "AWAITING_VERIFICATION" or not t.get("rounds"):
        return False
    r = t["rounds"][-1]
    return (
        bool((r.get("machine") or {}).get("pass"))
        and (not t.get("proof") or bool((r.get("proof") or {}).get("pass")))
        and (r.get("review") or {}).get("verdict") == "pass"
        and (r.get("human") or {}).get("verdict", "pass") == "pass"
    )


def _feature_state(f: dict, rows: list[dict], tix: dict[str, dict], home: dict[str, str]) -> tuple[str, str, str]:
    """Return (state_key, state_words, hex_color) for a Feature. `rows`: its own row and those of Features joined to it."""
    slug = f.get("slug", "")
    ids = set(f.get("tickets") or []) | {i for i, t in tix.items() if home.get(t.get("feature", "")) == slug}
    mine = [tix[i] for i in ids if i in tix]
    states = {t["state"] for t in mine}
    final = states <= {"INTEGRATED", "CANCELLED"}
    page_changes = (f.get("page") or {}).get("changes") or []
    change_states = [c.get("state") for c in page_changes]
    kept = [s for s in change_states if s != "cancelled"]
    if any(t["state"] == "BLOCKED" and unattended.parked(t) for t in mine):
        key = "stopped"
    elif "BLOCKED" in states:
        key = "blocked"
    elif "REWORK" in states:
        key = "rework"
    elif any(r.get("provisional") for r in rows) or any(_waits_for_user(t) for t in mine):
        key = "attention"
    elif "PAUSED" in states:
        key = "paused"
    elif states & {"IN_PROGRESS", "VERIFIED"}:
        key = "in_progress"
    elif "AWAITING_VERIFICATION" in states:
        key = "checking"
    elif "stopped" in change_states:
        key = "stopped"
    elif change_states and change_states[-1] == "rejected":
        key = "rejected"
    elif final and (all(s == "merged" for s in kept) if kept else f.get("merged")):
        key = "merged"
    elif final and "INTEGRATED" in states:
        key = "done"
    elif states == {"CANCELLED"}:
        key = "cancelled"
    elif "READY" in states or any(r.get("approved") for r in rows if not r.get("done")):
        key = "ready"
    else:
        key = "planned"
    label, color = STATE_STYLE[key]
    return key, label, color


def _owns_by_feature(tix: dict[str, dict], home: dict[str, str]) -> dict[str, list[str]]:
    owns_by: dict[str, list[str]] = defaultdict(list)
    for tid in sorted(tix):
        t = tix[tid]
        if t.get("state") == "CANCELLED":
            continue
        fa = home.get(t.get("feature", ""))
        if fa:
            for pat in t.get("owns") or []:
                norm = _norm_path(str(pat))
                if norm and norm not in owns_by[fa]:
                    owns_by[fa].append(norm)
    return owns_by


def _components_for(slug: str, f: dict, owns_by: dict[str, list[str]], map_comps: list[dict]) -> list[str]:
    page_comps = (f.get("page") or {}).get("components") or []
    if page_comps:
        return list(dict.fromkeys(str(c) for c in page_comps))
    mine = owns_by.get(slug) or []
    if not mine or not map_comps:
        return []
    return [
        str(c["name"])
        for c in map_comps
        if c.get("name") and any(_globs_overlap(o, str(p)) for o in mine for p in (c.get("paths") or []))
    ]


def _common_files(slugs: list[str], owns_by: dict[str, list[str]]) -> tuple[set[str], list[dict]]:
    """Return (widely-shared patterns, sorted [{path, count}]) for files owned by too many Features."""
    all_pats = sorted({p for s in slugs for p in owns_by[s]})
    wide: set[str] = set()
    rows: list[dict] = []
    for p in all_pats:
        owners = [s for s in slugs if any(_globs_overlap(p, q) for q in owns_by[s])]
        if len(owners) > MAX_FEATURES_PER_FILE:
            wide.add(p)
            rows.append({"path": p, "count": len(owners)})
    return wide, rows


def _edges(
    state: dict,
    visible: list[dict],
    home: dict[str, str],
    owns_by: dict[str, list[str]],
    wide: set[str],
) -> tuple[list[dict], int]:
    """Return ('builds_on' and bounded 'shares_code' edges, none twice; how many 'shares_code' pairs the bound left out)."""
    tix = state.get("tickets") or {}
    builds: dict[tuple[str, str], list[str]] = defaultdict(list)

    def add_build(fa: str | None, fb: str | None, reason: str) -> None:
        if fa and fb and fa != fb and reason not in builds[(fa, fb)]:
            builds[(fa, fb)].append(reason)

    # 1. Tickets waiting on Tickets
    for tid in sorted(tix):
        t = tix[tid]
        if t.get("state") == "CANCELLED":
            continue
        fa = home.get(t.get("feature", ""))
        for dep in sorted(t.get("deps") or []):
            if dep in tix:
                fb = home.get(tix[dep].get("feature", ""))
            elif "/" in str(dep):
                fb = home.get(str(dep).split("/", 1)[0])
            else:
                fb = None
            add_build(fa, fb, f"{tid} waits for {dep}")

    # 2. Changes resting on Changes (from rests_on on Feature/Change rows in the snapshot)
    def add_rests(ch_name: str, rests) -> None:
        if not rests:
            return
        fa = home.get(changes.feature_of(str(ch_name)))
        others = list(rests.keys()) if isinstance(rests, dict) else list(rests)
        for other in sorted(str(x) for x in others):
            fb = home.get(changes.feature_of(other))
            add_build(fa, fb, f"Change {ch_name} rests on {other}")

    for f in state.get("features") or []:
        slug = f.get("slug", "")
        add_rests(slug, f.get("rests_on"))
        for c in list(f.get("changes") or []) + list((f.get("page") or {}).get("changes") or []):
            add_rests(str(c.get("key") or c.get("slug") or slug), c.get("rests_on"))

    # 3. Shares code with (from overlapping Ticket Owns, excluding CANCELLED tickets)
    slugs = [f.get("slug", "") for f in visible]
    out: list[dict] = []
    for (fa, fb) in sorted(builds):
        out.append({
            "from": fa,
            "to": fb,
            "kind": "builds_on",
            "label": "builds on",
            "reasons": sorted(builds[(fa, fb)])[:6],
        })
    candidates: list[tuple[int, str, str, list[str]]] = []
    for i, a in enumerate(slugs):
        a_pats = [p for p in owns_by[a] if p not in wide]
        if not a_pats:
            continue
        for b in slugs[i + 1:]:
            b_pats = [q for q in owns_by[b] if q not in wide]
            if not b_pats:
                continue
            shared = sorted({p for p in a_pats if any(_globs_overlap(p, q) for q in b_pats)})
            if shared:
                candidates.append((-len(shared), a, b, shared))
    candidates.sort()
    deg: dict[str, int] = defaultdict(int)
    kept: list[tuple[str, str, list[str]]] = []
    for _, a, b, shared in candidates:
        if deg[a] < MAX_SHARES_PER_FEATURE and deg[b] < MAX_SHARES_PER_FEATURE:
            deg[a] += 1
            deg[b] += 1
            kept.append((a, b, shared))
    kept.sort(key=lambda x: (x[0], x[1]))
    for a, b, shared in kept:
        out.append({
            "from": a,
            "to": b,
            "kind": "shares_code",
            "label": "shares code with",
            "reasons": [f"shares {p}" for p in shared[:5]],
        })
    return out, len(candidates) - len(kept)


def _dot(items: list[dict], edges: list[dict]) -> str:
    if not items:
        return ""
    fid = {it["slug"]: it["id"] for it in items}
    out = ["digraph features {", DOT_HEAD.rstrip("\n")]
    for it in items:
        style = "rounded,dashed,filled" if it["state"] == "planned" else "rounded,filled"
        label = (
            f'<<b>{_h(_cut(it["title"], 34))}</b>'
            f'<br/><font point-size="9">{_h(it["state_label"])}</font>>'
        )
        tip = f'{it["title"]} ({it["state_label"]})' + (
            f' · parts: {", ".join(it["components"])}' if it.get("components") else ""
        ) + (
            f' · widely shared: {", ".join(it["common_files"][:4])}' if it.get("common_files") else ""
        )
        out.append(
            f'  {it["id"]} [id={_q("n-" + it["id"])}, class={_q("feat state-" + it["state"])}, '
            f'style="{style}", color="{it["color"]}", label={label}, tooltip={_q(_h(tip))}];'
        )
    for e in edges:
        a, b = fid.get(e["from"]), fid.get(e["to"])
        if not a or not b:
            continue
        tip = "; ".join(e["reasons"]) or e["label"]
        if e["kind"] == "builds_on":
            out.append(
                f'  {a} -> {b} [id={_q(f"e-bo-{a}-{b}")}, class="builds-on", '
                f'label="builds on", tooltip={_q(_h(tip))}];'
            )
        else:
            out.append(
                f'  {a} -> {b} [id={_q(f"e-sc-{a}-{b}")}, class="shares-code", '
                f'style=dashed, dir=none, constraint=false, label="shares code with", tooltip={_q(_h(tip))}];'
            )
    out.append("}")
    return "\n".join(out)


def build(state: dict) -> dict:
    """Build the Features view payload from a tapestry snapshot dict."""
    feats, home = _visible_features(state)
    tix = state.get("tickets") or {}
    owns_by = _owns_by_feature(tix, home)
    map_comps = (state.get("map") or {}).get("components") or []
    slugs = [f.get("slug", "") for f in feats]
    wide, common_files = _common_files(slugs, owns_by)
    rows_of: dict[str, list[dict]] = defaultdict(list)
    for row in state.get("features") or []:
        rows_of[home.get(row.get("slug", ""), "")].append(row)
    items: list[dict] = []
    for idx, f in enumerate(feats, 1):
        slug = f.get("slug", f"feature-{idx}")
        page = f.get("page") or {}
        title = str(page.get("title") or f.get("title") or slug)
        st_key, st_label, color = _feature_state(f, rows_of[slug], tix, home)
        comps = _components_for(slug, f, owns_by, map_comps)
        item = {
            "slug": slug,
            "id": f"f{idx}",
            "title": title,
            "state": st_key,
            "state_label": st_label,
            "color": color,
            "components": comps,
        }
        feat_common = sorted(p for p in owns_by.get(slug, []) if p in wide)
        if feat_common:
            item["common_files"] = feat_common
        items.append(item)
    edges, left_out = _edges(state, feats, home, owns_by, wide)
    by_id = {
        "n-" + it["id"]: {"slug": it["slug"], "components": it["components"]}
        for it in items
    }
    has_features = bool(items)
    return {
        "has_features": has_features,
        "default_lens": "features" if has_features else "deps",
        "features": items,
        "by_id": by_id,
        "edges": edges,
        "common_files": common_files,
        "shares_left_out": left_out,
        "dot": _dot(items, edges),
    }
