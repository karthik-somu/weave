"""Every setting, with its value and meaning (settings.py). Run: python3 -m unittest discover -s tests -p "test_settings.py" """
from __future__ import annotations

import os
import re
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import RUN_LOOM
from test_loom import L, LoomTestCase

import settings as S  # noqa: E402  (test_loom put the scripts folder on sys.path)


def template_keys() -> set[str]:
    """Every key that the `config.toml` template names, set or commented out, as dotted paths."""
    section, out = "", set()
    for line in L.DEFAULT_CONFIG.splitlines():
        if m := re.match(r"(?:# )?\[([a-z_.]+)\](?:\s|$)", line):
            section = m[1]
        elif m := re.match(r"(?:# )?([a-z_]+) *=", line):
            out.add(f"{section}.{m[1]}" if section else m[1])
    return out


# the switches of "Where every command of v0.33 goes" (docs/proposals/v0-34.md) that are settings, with those of this computer
SWITCHES = ("lock", "paid.claude-code", "paid.codex", "paid.antigravity", "secrets.hidden", "secrets.names", "secrets.tests", "sessions", "base_merge",
            "token_mode", "orca.allowed", "repos", "computers", "computer.work", "computer.app", "tasks.in_git",
            "copies.default", "copies.auto", "copies.main", "copies.folders")


class SettingsCase(LoomTestCase):
    SCRIPT = RUN_LOOM

    def run_(self, *args, cwd=None, **env):
        """As typed in a terminal, with no Session of an agent around it."""
        import subprocess
        import sys
        return subprocess.run([sys.executable, str(self.SCRIPT), *args], cwd=cwd or self.repo, env={**self.env, **env}, capture_output=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL)

    def person(self, *args, **env):
        return self.run_(*args, **{"TEST_TERMINAL": "1", "TEST_PERSON": "1", **env})

    def every(self) -> dict:
        with mock.patch.dict(os.environ, {**quick.home(self.base / "a home"), "WEAVE_ROLE": "orchestrator"}):
            return {s.key: s for s in S.every(L.Loom(self.repo))}

    @property
    def cfg(self) -> Path:
        return self.repo / ".orchestrator" / "config.toml"


class CatalogueTests(SettingsCase):
    def test_every_key_is_listed(self):
        keys = template_keys()
        self.assertGreater(len(keys), 55)
        got = self.every()
        self.assertEqual(sorted((keys | set(SWITCHES)) - set(got)), [])
        for s in got.values():
            with self.subTest(s.key):
                self.assertIsNotNone(s.value)
                self.assertIsNotNone(s.default)
                self.assertTrue(s.meaning.endswith(".") and ". " not in s.meaning, s.meaning)
                self.assertIn("weave ", s.how)
                self.assertIn(s.level, ("common", "advanced"))


if __name__ == "__main__":
    unittest.main()
