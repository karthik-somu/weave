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
        state = sample_state(
            features=[
                make_feature("auth", "User login", tickets=["auth/01"]),
                make_feature("billing", "Card billing", tickets=["billing/01"]),
                make_feature("search", "Fast search", tickets=["search/01"], done=True, merged=True),
                old_auth,
            ],
            tickets={
                "auth/01": {"id": "auth/01", "feature": "auth", "title": "Login", "state": "IN_PROGRESS", "deps": [], "owns": ["auth/a.py"]},
                "billing/01": {"id": "billing/01", "feature": "billing", "title": "Charge", "state": "BLOCKED", "deps": [], "owns": ["pay/b.py"]},
                "search/01": {"id": "search/01", "feature": "search", "title": "Index", "state": "INTEGRATED", "deps": [], "owns": ["search/c.py"]},
                "old-auth/01": {"id": "old-auth/01", "feature": "old-auth", "title": "Old", "state": "INTEGRATED", "deps": [], "owns": ["auth/old.py"]},
            },
        )
        fv = features_view.build(state)
        self.assertEqual([f["slug"] for f in fv["features"]], ["auth", "billing", "search"])
        by_slug = {f["slug"]: f for f in fv["features"]}
        self.assertEqual(by_slug["auth"]["state_label"], "in progress")
        self.assertEqual(by_slug["billing"]["state_label"], "blocked")
        self.assertEqual(by_slug["search"]["state_label"], "merged")
        for f in fv["features"]:
            self.assertTrue(f["color"])
            self.assertIn(f["title"], fv["dot"])
            self.assertIn(f["state_label"], fv["dot"])
            self.assertIn(f'class="feat state-{f["state"]}"', fv["dot"])
        self.assertNotIn("Legacy login", fv["dot"])


if __name__ == "__main__":
    unittest.main()
