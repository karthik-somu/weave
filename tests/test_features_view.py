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


if __name__ == "__main__":
    unittest.main()
