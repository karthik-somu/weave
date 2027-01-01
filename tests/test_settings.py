"""Every setting, with its value and meaning (settings.py). Run: python3 -m unittest discover -s tests -p "test_settings.py" """
from __future__ import annotations

import contextlib
import difflib
import io
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import RUN_LOOM
from test_hubs import HubCase
from test_loom import LOOM, L, LoomTestCase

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
            "token_mode", "phone.short", "phone.quiet", "orca.allowed", "repos.names", "computers.names", "computer.work", "computer.app", "tasks.in_git",
            "copies.default", "copies.auto", "copies.main", "copies.folders")


class SettingsCase(LoomTestCase):
    SCRIPT = RUN_LOOM

    def run_(self, *args, cwd=None, **env):
        """As typed in a terminal, with no Session of an agent around it."""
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

    def files(self) -> dict:
        roots = (self.repo / ".orchestrator", self.base / "a home" / ".weave", self.base / "a home" / ".claude")
        return {str(p): p.read_bytes() for r in roots for p in r.rglob("*") if p.is_file() and p.suffix in (".toml", ".json") and p.name != "STATE.json"}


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


class TopicTests(SettingsCase):
    def test_topic_or_command(self):
        quick.fake_bin(quick.bin_of(self.env), "claude")
        (self.repo / ".env").write_text("TOKEN=made-up-value\n")
        (self.repo / ".gitignore").write_text(".env\n")
        before = self.files()
        for topic in S.TOPICS:
            with self.subTest(topic):
                r = self.person("settings", topic)
                self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
                for key, s in S.BY_KEY.items():
                    (self.assertIn if s.topic == topic else self.assertNotIn)(f"\n  {key} = ", "\n" + r.stdout)
        self.assertEqual(self.files(), before)
        self.assertIn("lock: off", self.person("settings", "spending").stdout)                      # what `loom guard` alone showed
        self.assertIn("Sessions at once", self.person("settings", "limits").stdout)
        self.assertIn("home:", self.person("settings", "apps").stdout)
        for topic, old, said in (("spending", ["guard", "--on"], "To put the lock in"), ("secrets", ["selvage", "--on"], ".env"),
                                 ("merging", ["bind", "--base-merge", "on"], "origin isn't on GitHub")):
            with self.subTest(topic):
                self.person(*old)                                   # an old name is mentioned the first time only
                new, was = self.person("settings", topic, "on"), self.person(*old)
                self.assertEqual((new.returncode, new.stdout), (was.returncode, was.stdout), new.stderr)
                self.assertIn(said, new.stdout)
                self.assertNotIn(f"\n  {topic}.", new.stdout)

    def test_a_modules_own_row_wins(self):
        scripts = self.base / "app" / "skills" / "weave" / "scripts"
        shutil.copytree(LOOM.parent, scripts, ignore=shutil.ignore_patterns("__pycache__"))
        for topic in ("phone", "leftovers"):                    # also where weave has a module of that name itself
            (scripts / f"{topic}.py").write_text(f'ROWS = [("settings {topic}", "", "x", 3, False)]\ndef command(loom, args):\n    print("own:", args)\n')
        (scripts / "settings.py").write_text((scripts / "settings.py").read_text() + "\n\ndef command(loom, args):\n    print('settings.py:', args)\n")
        self.SCRIPT = scripts / "loom.py"
        for words in (["settings", "phone"], ["settings", "leftovers"]):
            r = self.run_(*words)
            self.assertEqual(r.stdout, f"own: {words}\n", r.stderr)
        self.assertEqual(self.run_("settings", "spending").stdout, "settings.py: ['settings', 'spending']\n")


class ChangeTests(SettingsCase):
    def changed(self, before: str) -> tuple[list[str], list[str]]:
        d = list(difflib.ndiff(before.split("\n"), self.cfg.read_text().split("\n")))
        return [x[2:] for x in d if x.startswith("- ")], [x[2:] for x in d if x.startswith("+ ")]

    def test_change_keeps_the_file(self):
        self.cfg.write_text(self.cfg.read_text() + '\n# my own note\n[mine]\nkept = "#1"  # and this\n')
        for key, value, gone, new in (
                ("run.concurrency", "5", "concurrency = 3       # Tickets in flight at once", "concurrency = 5       # Tickets in flight at once"),
                ("verify.test_globs", "a/**,b/#*", 'test_globs = ["**/*test*", "**/*spec*", "test/**", "tests/**", "__tests__/**"]', 'test_globs = ["a/**", "b/#*"]'),
                ("autonomy", "autonomous", 'autonomy = "supervised"   # "supervised" | "autonomous" (autonomous skips plan + scope gates)',
                 'autonomy = "autonomous"   # "supervised" | "autonomous" (autonomous skips plan + scope gates)'),
                ("map.detail", "full", None, 'detail = "full"'),                      # only a commented line of the template so far
                ("queue.reserve", "20", None, "reserve = 20"),                       # a table that is only there as a comment
                ("queue.prefer.code", "codex,claude-code", None, 'code = ["codex", "claude-code"]')):
            with self.subTest(key):
                before = self.cfg.read_text()
                r = self.person("settings", key, value, *["--yes"] * key.startswith("queue."))
                self.assertEqual(r.returncode, 0, r.stderr)
                removed, added = self.changed(before)
                self.assertEqual(removed, [gone] if gone else [])
                self.assertIn(new, added)
                self.assertEqual([x for x in added if x.strip() and not x.startswith("[")], [new])
        got = self.every()
        self.assertEqual((got["run.concurrency"].value, got["map.detail"].value, got["queue.reserve"].value), (5, "full", 20))
        self.cfg.write_bytes(self.cfg.read_bytes().replace(b"\n", b"\r\n"))
        before = self.cfg.read_bytes()
        self.assertEqual(self.person("settings", "run.concurrency", "4").returncode, 0)
        self.assertEqual(self.cfg.read_bytes(), before.replace(b"concurrency = 5", b"concurrency = 4"))
        self.assertEqual(self.person("settings", "token_mode", "high").returncode, 0)
        self.assertEqual(self.every()["token_mode"].value, "high")

    def test_wrong_value(self):
        before = self.files()
        for key, value, allowed in (
                ("run.concurrency", "many", "a whole number, 1 or more"), ("run.concurrency", "0", "1 or more"),
                ("gates.plan_approval", "maybe", "on or off"), ("autonomy", "wild", "supervised or autonomous"),
                ("run.hosts", "t3,emacs", "t3, orca, herdr, hermes"), ("run.home", "nobody", "claude-code"), ("run.room", "XL=1", "XS=12000"),
                ("queue.reserve", "200", "0 to 100"), ("sessions", "-1", "auto"), ("lock", "perhaps", "on or off"),
                ("base_merge", "1", "on or off"), ("unravel.ai_patterns", "(", "regular expressions"), ("copies.default", "both", "test or move"),
                ("phone.quiet", "late", "22:00-07:00"), ("phone.quiet", "25:00-07:00", "22:00-07:00"), ("phone.short", "maybe", "on or off"),
                ("queue.prefer.code", "nonsense", "claude-code"), ("run.prefer", "claude-code,nonsense", "codex"), ("git.base", " ", "name of a branch"),
                ("secrets.names", "X", "weave settings secrets on")):
            with self.subTest(key=key, value=value):
                r = self.person("settings", key, value)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stdout)
                self.assertIn(allowed, r.stderr)
        self.assertIn("quotes", self.person("settings", "verify.suite", "make", "test").stderr)
        worker = self.person("settings", "gates.plan_approval", "off", WEAVE_ROLE="implementer")
        self.assertEqual(worker.returncode, 2, worker.stdout)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.person("settings", "run.concurrencyy", "5").returncode, 2)

    def test_user_only_stays_so(self):
        quick.fake_bin(quick.bin_of(self.env), "claude")
        (self.repo / ".env").write_text("TOKEN=made-up-value\n")
        (self.repo / ".gitignore").write_text(".env\n")
        before = self.files()
        agent = {"CLAUDE_CODE_SESSION_ID": "s1", "WEAVE_UNATTENDED": "1"}
        for typed_, old in ((["lock", "off", "--yes"], ["guard", "--off", "--yes"]),
                            (["paid.claude-code", "on", "--yes"], ["guard", "--paid", "claude-code", "--yes"]),
                            (["secrets.hidden", "on", "--yes"], ["selvage", "--on", "--yes"]),
                            (["base_merge", "on"], ["bind", "--base-merge", "on"]),
                            (["tasks.in_git", "on"], ["creel", "--in-git", "on"])):
            with self.subTest(typed_[0]):
                new, was = self.person("settings", *typed_, **agent), self.person(*old, **agent)
                self.assertEqual((new.returncode, was.returncode), (2, 2), new.stdout + new.stderr)
                self.assertEqual(new.stderr, was.stderr)
        self.assertEqual(self.files(), before)

    def test_the_phones_choices_hold_for_this_computer(self):
        before = self.cfg.read_bytes()
        for key, value, kept in (("phone.short", "on", True), ("phone.quiet", " 23:30-06:00 ", "23:30-06:00"), ("phone.quiet", "off", "off")):
            r = self.person("settings", key, value)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.every()[key].value, kept)
        self.assertEqual(self.cfg.read_bytes(), before)             # not in the project, which others may share
        self.assertIn("phone.short = on (default: off)", self.run_("settings", cwd=self.base).stdout)
        self.assertEqual(self.run_("settings", "phone.quiet", "21:00-08:00", cwd=self.base).returncode, 0)
        for env in ({"WEAVE_UNATTENDED": "1"}, {"WEAVE_ROLE": "implementer"}):
            self.assertEqual(self.run_("settings", "phone.quiet", "off", **env).returncode, 2)
        self.assertEqual(self.every()["phone.quiet"].value, "21:00-08:00")

    def test_queue_and_gates_stay_the_users(self):
        """Rules of an autorun and the approvals, with no run active: an agent that nobody watches, and a worker's folder."""
        worker = self.repo / "a worker"
        (worker / ".weave").mkdir(parents=True)
        (worker / ".weave" / "worker").write_text("")
        before = self.files()
        old = ["treadle", "--rule", "reserve=5", "--yes"]
        for name, cwd, env in (("unattended", self.repo, {"WEAVE_UNATTENDED": "1"}), ("worker's folder", worker, {})):
            for typed_ in (["queue.reserve", "5", "--yes"], ["gates.plan_approval", "off"]):
                with self.subTest(name, key=typed_[0]):
                    new = self.run_("settings", *typed_, cwd=cwd, **env)
                    was = self.run_(*old, cwd=cwd, **env)
                    self.assertEqual((new.returncode, was.returncode), (2, 2), new.stdout + new.stderr)
                    self.assertEqual(new.stderr.splitlines()[-1], was.stderr.splitlines()[-1])
        self.assertEqual(self.files(), before)
        shown = self.person("settings", "queue.reserve", "5")             # as before: nothing without --yes
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("weave settings queue.reserve 5 --yes", shown.stdout)
        self.assertEqual(self.files(), before)

    def test_no_secret_values(self):
        secret = "sk-made-up-0123456789abcdef"
        (self.repo / ".env").write_text(f"SERVICE_TOKEN={secret}\n")
        (self.repo / ".gitignore").write_text(".env\n")
        self.cfg.write_text(self.cfg.read_text().replace("[verify]\nsuite = []", f'[verify]\nsuite = ["TOKEN_HERE={secret} make test"]')
                            + f'\n[machine.main]\nlabels = ["from-the-environment-0987654321"]\n')
        self.assertIn(secret, self.cfg.read_text())
        env = {"OTHER_API_KEY": "from-the-environment-0987654321"}
        said = [self.person("settings", *x, **env) for x in ([], ["advanced"], ["secrets"], ["tests"], ["verify.suite"], ["computers"],
                                                             ["fibre.pack", secret], ["run.concurrency", secret])]
        for r in said:
            self.assertNotIn(secret, r.stdout + r.stderr)
            self.assertNotIn(env["OTHER_API_KEY"], r.stdout + r.stderr)
        self.assertIn("file: .env", said[2].stdout)                # names are shown
        self.assertIn("variable: OTHER_API_KEY", said[2].stdout)

    def test_offline(self):
        with mock.patch.dict(os.environ, {**quick.home(self.base / "a home"), "WEAVE_ROLE": "orchestrator"}), mock.patch.object(L, "fibre_pack") as pack, contextlib.redirect_stdout(io.StringIO()):
            S.command(L.Loom(self.repo), ["settings", "offline"])
            S.command(L.Loom(self.repo), ["settings", "offline", str(self.base / "pack")])
            self.assertEqual([c.args[0] for c in pack.call_args_list], [self.base / "a home" / ".weave" / "skill-pack", self.base / "pack"])
        help_ = self.run_("help", "--all").stdout
        self.assertIn("weave settings offline [FOLDER]", help_)
        self.assertIn("weave settings advanced", help_)

    def test_no_name_means_two_things(self):
        self.assertEqual(set(S.BY_KEY) & {*S.TOPICS, "advanced", "offline"}, set())


class GroupTests(HubCase):
    def test_a_shared_limit_is_changed_in_the_groups_file(self):
        mine = self.infra / ".orchestrator" / "config.toml"
        before = mine.read_bytes()
        for key, value in (("run.concurrency", "5"), ("machine.main.cap", "2")):
            with self.subTest(key):
                r = subprocess.run([sys.executable, str(RUN_LOOM), "settings", key, value], cwd=self.infra, env=self.env, capture_output=True,
                                   encoding="utf-8", stdin=subprocess.DEVNULL)
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.cfg(self.hub)["run"]["concurrency"], self.cfg(self.hub)["machine"]["main"]["cap"]), (5, 2))
        self.assertEqual(mine.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
