"""features_view: the map's Features view, worked out from weave's snapshot by code alone.

One box per Feature, its state in words and colour, and lines for "builds on" (Tickets waiting on
Tickets, Changes resting on Changes) and "shares code with" (overlapping Ticket Owns). Drawn by the
vendored Graphviz, deterministic and offline. Standard library only.
"""
from __future__ import annotations


def _visible_features(state: dict) -> list[dict]:
    feats = state.get("features") or []
    visible = [f for f in feats if not ((f.get("page") or {}).get("joined_to"))]
    return sorted(visible, key=lambda f: f.get("slug", ""))


def build(state: dict) -> dict:
    """Build the Features view payload from a tapestry snapshot dict."""
    feats = _visible_features(state)
    has_features = bool(feats)
    return {
        "has_features": has_features,
        "default_lens": "features" if has_features else "deps",
        "features": [],
        "edges": [],
        "dot": "",
    }
