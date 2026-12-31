"""features_view: the map's Features view, worked out from weave's snapshot by code alone.

One box per Feature, its state in words and colour, and lines for "builds on" (Tickets waiting on
Tickets, Changes resting on Changes) and "shares code with" (overlapping Ticket Owns). Drawn by the
vendored Graphviz, deterministic and offline. Standard library only.
"""
from __future__ import annotations

STATE_STYLE: dict[str, tuple[str, str]] = {
    "blocked": ("blocked", "#c62f26"),
    "rework": ("rework", "#d1493f"),
    "attention": ("waiting for your review", "#d18a1f"),
    "paused": ("paused", "#b07ad9"),
    "in_progress": ("in progress", "#2f7fd1"),
    "ready": ("ready", "#2f7fd1"),
    "planned": ("planned", "#9b6fe0"),
    "done": ("ready for PR", "#2f8a4a"),
    "merged": ("merged", "#24693a"),
    "cancelled": ("cancelled", "#b8b4ac"),
}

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


def _visible_features(state: dict) -> list[dict]:
    feats = state.get("features") or []
    visible = [f for f in feats if not ((f.get("page") or {}).get("joined_to"))]
    return sorted(visible, key=lambda f: f.get("slug", ""))


def _feature_state(f: dict, tix: dict[str, dict]) -> tuple[str, str, str]:
    """Return (state_key, state_words, hex_color) for a Feature."""
    ids = f.get("tickets") or []
    states = [tix[i]["state"] for i in ids if i in tix]
    if "BLOCKED" in states:
        key = "blocked"
    elif "REWORK" in states:
        key = "rework"
    elif f.get("provisional") or "AWAITING_VERIFICATION" in states:
        key = "attention"
    elif "PAUSED" in states:
        key = "paused"
    elif "IN_PROGRESS" in states or "VERIFIED" in states:
        key = "in_progress"
    else:
        page_changes = (f.get("page") or {}).get("changes") or []
        all_merged = bool(page_changes) and all(c.get("state") == "merged" for c in page_changes)
        if f.get("merged") or all_merged:
            key = "merged"
        elif f.get("done") or (states and all(s in ("INTEGRATED", "CANCELLED") for s in states) and "INTEGRATED" in states):
            key = "done"
        elif states and all(s == "CANCELLED" for s in states):
            key = "cancelled"
        elif f.get("approved") or "READY" in states:
            key = "ready"
        else:
            key = "planned"
    label, color = STATE_STYLE[key]
    return key, label, color


def _dot(items: list[dict], edges: list[dict]) -> str:
    if not items:
        return ""
    out = ["digraph features {", DOT_HEAD.rstrip("\n")]
    for it in items:
        style = "rounded,dashed,filled" if it["state"] == "planned" else "rounded,filled"
        label = (
            f'<<b>{_h(_cut(it["title"], 34))}</b>'
            f'<br/><font point-size="9" color="{it["color"]}">{_h(it["state_label"])}</font>>'
        )
        tip = f'{it["title"]} ({it["state_label"]})'
        out.append(
            f'  {it["id"]} [id={_q("n-" + it["id"])}, class={_q("feat state-" + it["state"])}, '
            f'style="{style}", color="{it["color"]}", label={label}, tooltip={_q(tip)}];'
        )
    out.append("}")
    return "\n".join(out)


def build(state: dict) -> dict:
    """Build the Features view payload from a tapestry snapshot dict."""
    feats = _visible_features(state)
    tix = state.get("tickets") or {}
    items: list[dict] = []
    for idx, f in enumerate(feats, 1):
        slug = f.get("slug", f"feature-{idx}")
        page = f.get("page") or {}
        title = str(page.get("title") or f.get("title") or slug)
        st_key, st_label, color = _feature_state(f, tix)
        items.append({
            "slug": slug,
            "id": f"f{idx}",
            "title": title,
            "state": st_key,
            "state_label": st_label,
            "color": color,
        })
    edges: list[dict] = []
    has_features = bool(items)
    return {
        "has_features": has_features,
        "default_lens": "features" if has_features else "deps",
        "features": items,
        "edges": edges,
        "dot": _dot(items, edges),
    }
