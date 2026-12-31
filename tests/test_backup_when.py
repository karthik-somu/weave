"""v0.34: when a backup is made, and the last seven (docs/proposals/v0-34.md, section 2).
Run: python3 -m unittest discover -s tests -p "test_backup_when.py"
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

import quick  # noqa: F401  (puts skills/weave/scripts on sys.path and gives an empty home)
from test_loom import LoomTestCase

import backup  # noqa: E402
import loom as L  # noqa: E402


class BackupWhenTests(LoomTestCase):
    def setUp(self):
        super().setUp()
        self.base = Path(os.path.realpath(self.base))
        self.repo = self.base / "proj"
        self.place = self.base / "disk"
        self.place.mkdir()
        self.home_dir = self.base / "home"
        self.home_dir.mkdir()
        self.env = {**self.env, **quick.home(self.home_dir), "GIT_ALLOW_PROTOCOL": "file"}
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))

    def put(self, rel: str, text: str) -> Path:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def set_place(self, place: Path | str) -> None:
        cfg = self.repo / ".orchestrator" / "config.toml"
        escaped = str(place).replace("\\", "\\\\").replace('"', '\\"')
        cfg.write_text(cfg.read_text(encoding="utf-8").rstrip() + f'\n\n[backup]\nplace = "{escaped}"\n', encoding="utf-8")

    def test_occasions(self):
        """Once a place is chosen, one is due at the end of an autorun, at a pause, and at most once an hour while work goes on. Without a place nothing happens."""
        import backup_when as W

        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        # Without a place configured or passed: nothing is due and nothing happens
        for occ in (W.END, W.PAUSE, W.WORK):
            self.assertFalse(W.due(lm, occ, now=t0))
            out = W.run(lm, occ, now=t0)
            self.assertEqual(out.status, "none")
            self.assertIsNone(out.backup)
        self.assertEqual(backup.listed(self.place), [])

        # Choose a place in project config
        self.set_place(self.place)
        lm = L.Loom(root=self.repo)

        # While work goes on: first one is due and makes a backup
        self.assertTrue(W.due(lm, W.WORK, now=t0))
        out = W.run(lm, W.WORK, now=t0)
        self.assertEqual(out.status, "made")
        self.assertIsNotNone(out.backup)
        self.assertEqual(len(backup.listed(self.place)), 1)

        # Within the hour: another WORK occasion is not due and does nothing
        self.put("a.txt", "changed within the hour\n")
        self.assertFalse(W.due(lm, W.WORK, now=t0 + W.HOUR - 1))
        out = W.run(lm, W.WORK, now=t0 + W.HOUR - 1)
        self.assertEqual(out.status, "skipped")
        self.assertEqual(len(backup.listed(self.place)), 1)

        # After an hour: WORK is due again and makes a backup
        self.assertTrue(W.due(lm, W.WORK, now=t0 + W.HOUR))
        out = W.run(lm, W.WORK, now=t0 + W.HOUR)
        self.assertEqual(out.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 2)

        # At a pause: due even immediately within the hour
        self.put("b.txt", "changed before pause\n")
        self.assertTrue(W.due(lm, W.PAUSE, now=t0 + W.HOUR + 10))
        out = W.run(lm, W.PAUSE, now=t0 + W.HOUR + 10)
        self.assertEqual(out.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 3)

        # At the end of an autorun: due even immediately within the hour
        self.put("c.txt", "changed before end\n")
        self.assertTrue(W.due(lm, W.END, now=t0 + W.HOUR + 20))
        out = W.run(lm, W.END, now=t0 + W.HOUR + 20)
        self.assertEqual(out.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 4)


if __name__ == "__main__":
    unittest.main()
