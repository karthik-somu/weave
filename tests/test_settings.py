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
            "token_mode", "orca.allowed", "repos.names", "computers.names", "computer.work", "computer.app", "tasks.in_git",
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

    def test_common_and_advanced(self):
        common = self.run_("settings")
        self.assertEqual(common.returncode, 0, common.stderr)
        self.assertIn("\napprovals\n  autonomy = supervised (default)\n", common.stdout)
        self.assertIn("gates.plan_approval = on (default)", common.stdout)
        self.assertIn("weave settings secrets on", common.stdout)
        self.assertNotIn("gates.max_rework", common.stdout)
        everything = self.run_("settings", "advanced").stdout
        for key in template_keys():
            self.assertIn(f"  {key} = ", everything)
        self.assertIn("gates.max_rework = 2 (default)", everything)
        self.set_config("max_rework = 2", "max_rework = 3")
        self.assertIn("gates.max_rework = 3 (default: 2)", self.run_("settings", "advanced").stdout)
        outside = self.run_("settings", cwd=self.base)
        self.assertEqual(outside.returncode, 0, outside.stderr)
        self.assertIn("No project here", outside.stdout)


ON = {"spending": "nothing to change|To put the lock in", "secrets": "Nothing has changed|loom selvage", "merging": "origin isn't on GitHub"}


class TopicTests(SettingsCase):
    def snapshot(self) -> dict:
        roots = (self.repo / ".orchestrator", self.base / "a home" / ".weave", self.base / "a home" / ".claude")
        return {str(p): p.read_bytes() for r in roots for p in r.rglob("*") if p.is_file() and p.suffix in (".toml", ".json") and p.name != "STATE.json"}

    def test_topic_or_command(self):
        quick.fake_bin(quick.bin_of(self.env), "claude")
        before = self.snapshot()
        for topic in S.TOPICS:
            with self.subTest(topic):
                r = self.person("settings", topic)
                self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
                for key, s in S.BY_KEY.items():
                    (self.assertIn if s.topic == topic else self.assertNotIn)(f"\n  {key} = ", "\n" + r.stdout)
        self.assertEqual(self.snapshot(), before)
        self.assertIn("lock: off", self.person("settings", "spending").stdout)                      # what `loom guard` alone showed
        self.assertIn("Sessions at once", self.person("settings", "limits").stdout)
        self.assertIn("home:", self.person("settings", "apps").stdout)
        on = self.person("settings", "spending", "on")
        self.assertIn("loom guard --on --yes", on.stdout, on.stderr)
        on = self.person("settings", "secrets", "on")
        self.assertIn("loom selvage", on.stdout + on.stderr)
        self.assertNotIn("\n  secrets.hidden = ", on.stdout)
        self.assertIn("origin isn't on GitHub", self.person("settings", "merging", "on").stdout)

    def test_a_modules_own_row_wins(self):
        import shutil
        from test_loom import LOOM
        scripts = self.base / "app" / "skills" / "weave" / "scripts"
        shutil.copytree(LOOM.parent, scripts, ignore=shutil.ignore_patterns("__pycache__"))
        (scripts / "phone.py").write_text('ROWS = [("settings phone", "", "news on your phone", 3, False), ("settings leftovers", "", "x", 3, False)]\n'
                                          'def command(loom, args):\n    print("own:", args)\n')
        (scripts / "settings.py").write_text((scripts / "settings.py").read_text() + "\n\ndef command(loom, args):\n    print('settings.py:', args)\n")
        self.SCRIPT = scripts / "loom.py"
        for words in (["settings", "phone"], ["settings", "leftovers"]):
            r = self.run_(*words)
            self.assertEqual(r.stdout, f"own: {words}\n", r.stderr)
        self.assertEqual(self.run_("settings", "spending").stdout, "settings.py: ['settings', 'spending']\n")


if __name__ == "__main__":
    unittest.main()
