"""v0.26: SHARED.md and SPECIALTY.md in briefs (ADR-0034). Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import json
import re
import sys
import unittest

from quick import git_ssh, home, link, slash, told_by_sh
from test_loom import LoomTestCase, sh
from test_harness import fake_bin, wait_for
from test_workspace import WorkspaceCase
import test_machines as TM

import ply  # noqa: E402

USER = "# Ours\n\n- Brand voice: `brand/voice.md`\n"


class TextTests(unittest.TestCase):
    def add(self, text, fact="Prices exclude VAT", by="orchestrator · codex"):
        return ply.add(text, fact, by, "2026-12-23")

    def test_the_users_part_comes_back_byte_for_byte(self):
        for mine in (USER, USER.replace("\n", "\r\n"), "no newline at the end", "", USER + "\n\n", "é — ☃\n"):
            one = self.add(mine)
            self.assertTrue(one.startswith(mine))
            two = self.add(one + "\nmine, below\n", "Second")
            self.assertTrue(two.startswith(mine))
            self.assertTrue(two.endswith("\nmine, below\n"))
            self.assertEqual(ply.facts(two), ["Prices exclude VAT", "Second"])

    def test_a_fact_says_who_wrote_it(self):
        self.assertIn("- Prices exclude VAT (orchestrator · codex, 2026-12-23)\n", self.add(None))
        self.assertIn("## Yours", self.add(None))

    def test_what_it_refuses(self):
        full = "x\n" * 96
        for text, fact, why in ((None, " ", "no fact"), (None, "a\nb", "one line"), (None, "x" * 301, "301 characters"),
                                (None, "<!-- /weave:facts -->", "comment"), (self.add(USER), "prices  EXCLUDE vat", "already there"),
                                (full, "one more", "it is full (96 of 100 lines)"), (USER + ply.BEGIN, "x", "damaged"),
                                (ply.END + "\n" + ply.BEGIN, "x", "damaged")):
            with self.assertRaisesRegex(ply.PlyError, re.escape(why)):
                self.add(text, fact)

    def test_it_can_be_filled_to_the_last_line(self):
        text = self.add("x\n" * 90)
        while ply.lines(text) < 100:
            text = self.add(text, f"fact {ply.lines(text)}")
        with self.assertRaisesRegex(ply.PlyError, "it is full"):
            self.add(text, "too many")


class HubTests(WorkspaceCase):
    def setUp(self):
        super().setUp()
        self.ticket("edge", 1, "Edge box", "infra", "northwind-infra/stacks/edge/**", "true")

    def brief(self):
        self.loom("thread", "edge", "--approve")
        return self.loom("shuttle", "edge/01")

    def test_without_the_files_no_brief_mentions_them(self):
        out = self.brief()
        for word in ("Shared facts", "How this field works", "SHARED.md", "SPECIALTY.md"):
            self.assertNotIn(word, out)

    def test_every_brief_names_them(self):
        (self.hub / "SHARED.md").write_text(USER)
        (self.hub / "SPECIALTY.md").write_text("the hub's own\n")
        (self.infra / "SPECIALTY.md").write_text("infra\n")
        (self.infra / "stacks/SPECIALTY.md").write_text("stacks\n")
        p = next((self.hub / ".orchestrator/features/edge/issues").glob("01-*"))
        p.write_text(p.read_text().replace("- `true`", "- `test -f stacks/edge/new.yml`\n\n**Proof:**\n- `test -f stacks/edge/new.yml`"))
        out = self.brief()
        self.assertIn(f"- Shared facts (read them): {slash(self.hub)}/SHARED.md. Paths in it start at {slash(self.hub)}/.", out)
        self.assertIn("own rules win", out)
        self.assertIn(f"- How this field works (read it): {slash(self.infra)}/stacks/SPECIALTY.md\n", out)
        self.assertNotIn(f"{slash(self.infra)}/SPECIALTY.md", out)   # only the nearest
        self.assertNotIn(f"{self.hub}/SPECIALTY.md", out)      # a child doesn't get the Hub's
        wt = next(self.hub.glob("*.weave/edge-01"))
        (wt / "stacks/edge/new.yml").write_text("a: 1\n")
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("DONE\n")
        self.loom("collect", "edge/01")
        self.loom("inspect", "edge/01")
        proof = self.loom("inspect", "edge/01", "--proof", "--brief", "--no-launch")
        out = self.loom("inspect", "edge/01", "--brief", "--no-launch")
        self.assertIn("Shared facts", out)
        self.assertIn("Check what it says a Reviewer checks", out)
        self.assertIn("Shared facts", proof)

    def test_a_file_that_is_too_long_is_still_named_with_a_note(self):
        (self.infra / "SPECIALTY.md").write_text("x\n" * 61)
        out = self.brief()
        self.assertIn("SPECIALTY.md has 61 lines, over its 60", out)
        self.assertIn("How this field works", out)

    def test_ply(self):
        self.assertIn("none yet", self.loom("ply"))
        self.assertIn("added to SHARED.md", self.loom("ply", "Prices", "exclude", "VAT", env={"WEAVE_HARNESS": "codex"}))
        text = (self.hub / "SHARED.md").read_text()
        self.assertRegex(text, r"(?m)^- Prices exclude VAT \(orchestrator · codex, \d{4}-\d\d-\d\d\)$")
        ev = [json.loads(x) for x in (self.hub / ".orchestrator/events.jsonl").read_text().splitlines()]
        self.assertEqual(ev[-1]["ev"], "ply")
        self.assertIn("already there", self.loom("ply", "Prices exclude VAT", ok=False))
        self.assertEqual((self.hub / "SHARED.md").read_text(), text)
        self.assertIn("1 fact(s)", self.loom("ply"))
        self.assertIn("may not do this", self.loom("ply", "x", role="implementer", ok=False))
        self.loom("ply", "the key is sk-ant-api03-" + "a1B2" * 20)
        self.assertNotIn("a1B2a1B2", (self.hub / "SHARED.md").read_text())

    def test_it_never_writes_through_a_link(self):
        (self.base / "outside.md").write_text("mine\n")
        link(self.hub / "SHARED.md", self.base / "outside.md")
        self.assertIn("plain file", self.loom("ply", "x", ok=False))
        self.assertEqual((self.base / "outside.md").read_text(), "mine\n")


class RemoteTests(WorkspaceCase):
    """A worker on another Machine gets copies of the two files and of the Hub files its Ticket names."""

    def setUp(self):
        super().setUp()
        self.hc = self.base / "hc"
        (self.hc / "homes/mini").mkdir(parents=True)
        b = self.base / "bin"
        self.env.update(FAKE_HC=str(self.hc), CLAUDECODE="1", **home(self.base))
        for name in ("hc", "ssh"):
            fake_bin(b, name, f'exec "{sys.executable}" -X utf8 "{TM.FAKE}" {name} "$@"')
        self.env.update(git_ssh(b))
        for name in ("claude", "codex"):
            fake_bin(b, name, f"echo {name} 1.0")
        (self.hc / "machines.json").write_text(json.dumps({"mini": {"state": "connected", "target": "me@mini"}}))
        p = self.hub / ".orchestrator/config.toml"
        text = re.sub(r"(?ms)^\[harness\..*?(?=^\[(?!harness)|\Z)", "", p.read_text())
        p.write_text(text + '\n[harness.codex]\nmodels = { standard = "sol" }\ncontext = 272000\n\n[machine.mini]\nharnesses = ["codex", "claude-code"]\n')
        (self.hub / "brand").mkdir()
        (self.hub / "brand/voice.md").write_text("plain words\n")
        (self.hub / "brand/logo.png").write_bytes(b"\x89PNG\x00\xff")
        (self.hub / "brand/other.md").write_text("not named\n")
        sh("git add brand && git commit -qm brand", self.hub)
        (self.hub / "brand/private.md").write_text("not in git\n")
        p = self.ticket("edge", 1, "Edge box", "infra", "northwind-infra/stacks/edge/**", "true")
        p.write_text(p.read_text().replace("**Repo:**", "**Machine:** mini\n\nUse `brand/voice.md`, [the logo](brand/logo.png) and "
                                           "`brand/private.md`.\n\n**Repo:**"))

    def sent(self):
        self.loom("thread", "edge", "--approve")
        self.loom("shuttle", "edge/01")
        self.assertTrue(wait_for(lambda: list(self.hc.glob("sent-*.txt"))))
        return next(self.hc.glob("sent-*.txt")).read_text(), next((self.hc / "homes/mini/.weave/worktrees").glob("*/*"))

    def test_copies_go_along(self):
        (self.hub / "SHARED.md").write_text(USER)
        (self.infra / "SPECIALTY.md").write_text("infra\n")
        brief, there = self.sent()
        hub = there / ".weave/brief/hub"
        self.assertIn(f"{told_by_sh(hub)}/SHARED.md", brief)
        self.assertIn(f"{told_by_sh(hub)}/northwind-infra/SPECIALTY.md", brief)
        self.assertNotIn(f"{slash(self.hub)}/SHARED.md", brief)
        self.assertNotIn(f"{slash(self.infra)}/SPECIALTY.md", brief)
        self.assertIn(f"`brand/voice.md` at {told_by_sh(hub)}/brand/voice.md", brief)
        self.assertEqual((hub / "SHARED.md").read_text(), USER)
        self.assertEqual((hub / "brand/logo.png").read_bytes(), b"\x89PNG\x00\xff")
        self.assertEqual(sorted(x.name for x in (hub / "brand").iterdir()), ["logo.png", "voice.md"])
        self.assertEqual(sh("git status --porcelain", there), "")

    def test_with_only_a_specialty_the_brief_says_where_hub_files_are(self):
        (self.infra / "SPECIALTY.md").write_text("infra\n")
        brief, there = self.sent()
        self.assertIn(f"- Hub files your Ticket names: `brand/logo.png` at {told_by_sh(there)}/.weave/brief/hub/brand/logo.png, `brand/voice.md`", brief)

    def test_a_linked_file_never_leaves_this_computer(self):
        (self.base / "secret.md").write_text("not for others\n")
        link(self.hub / "SHARED.md", self.base / "secret.md")
        link(self.infra / "SPECIALTY.md", self.base / "secret.md")
        brief, there = self.sent()
        self.assertFalse((there / ".weave/brief/hub").exists())
        self.assertNotIn("SHARED.md", brief)
        self.assertNotIn("SPECIALTY.md", brief)

    def test_without_the_files_nothing_of_the_hub_goes(self):
        brief, there = self.sent()
        self.assertFalse((there / ".weave/brief/hub").exists())
        self.assertNotIn("Shared facts", brief)


class OneRepoTests(LoomTestCase):
    def test_a_specialty_works_and_ply_says_where_facts_go(self):
        (self.repo / "SPECIALTY.md").write_text("x\n")
        (self.repo / "SHARED.md").write_text("x\n")
        self.ticket("auth", 1, "Login form")
        self.loom("thread", "auth", "--approve")
        out = self.loom("shuttle", "auth/01")
        self.assertIn(f"How this field works (read it): {slash(self.repo.resolve())}/SPECIALTY.md", out)
        self.assertNotIn("Shared facts", out)
        self.assertIn("is for a group of repos", self.loom("ply", "x", ok=False))


if __name__ == "__main__":
    unittest.main()
