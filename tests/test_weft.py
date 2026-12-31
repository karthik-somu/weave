"""Recording and accepting Decisions, verifying and filing Tickets without code, migration and offers (ADRs 0029-0030)."""
import re
import unittest

from test_areas import AreaCase, PRC, entry, index
from test_loom import sh
from test_workspace import WorkspaceCase

import areas as A  # noqa: E402
import migrate as MG  # noqa: E402
import weft as W  # noqa: E402

BLOCK = """# Round 2

```decisions
- supersede PRC-07: Flat rate
  as: PRC-NEW1
  evidence: pricing/research/rates.md
  Everyone pays US$70/h.
- open PRC: Who signs off a discount
```

We now charge US$70/h (PRC-NEW1).
"""


class WeftCase(AreaCase):
    def decisions(self) -> str:
        return (self.repo / "pricing/DECISIONS.md").read_text()

    def block(self, text=BLOCK, ok=True):
        return self.loom("weft", "-", stdin=text, ok=ok)


class BlockTests(unittest.TestCase):
    def test_a_block_is_read_and_an_example_in_a_longer_fence_is_not(self):
        items = W.parse("````markdown\n```decisions\n- new PRC: An example\n```\n````\n" + BLOCK)
        self.assertEqual([(x.do, x.code, x.title) for x in items],
                         [("supersede", "PRC", "Flat rate"), ("open", "PRC", "Who signs off a discount")])
        self.assertEqual((items[0].old, items[0].mark, items[0].statement), (("PRC", 7), "PRC-NEW1", ["Everyone pays US$70/h."]))

    def test_bad_blocks_are_refused_with_the_line(self):
        for bad in ("- decide PRC: x", "- new prc: x", "- supersede PRC: x", "- new PRC:", "stray words",
                    "- new PRC: x\n  date: soon", "- new PRC: x\n  Status: accepted", "- new PRC: x\n  ## OPS-01 sneaky"):
            with self.assertRaises(W.WeftError, msg=bad) as c:
                W.parse(f"```decisions\n{bad}\n```\n")
            self.assertIn("line ", str(c.exception))


class RecordTests(WeftCase):
    def test_ids_are_issued_once_and_nothing_is_accepted(self):
        self.pricing()
        self.commit()
        out = self.block()
        self.assertIn("PRC-08 Flat rate · proposed", out)
        self.assertIn("PRC-09 Who signs off a discount · left open", out)
        text = self.decisions()
        self.assertIn("## PRC-08 Flat rate\n- Status: proposed\n", text)
        self.assertIn("- Evidence: `research/rates.md`", text)
        self.assertRegex(text, r"## PRC-07 New rates\n- Status: accepted\n(?s:.*?)- Superseded by: PRC-08")
        self.assertIn("**Still open:**", (self.repo / "pricing/INDEX.md").read_text())
        self.assertIn("already recorded", self.block())
        self.assertEqual(self.decisions(), text)

    def test_the_id_replaces_its_mark_and_the_file_can_be_read_again(self):
        self.pricing()
        self.put("notes.md", BLOCK)
        self.loom("weft", "notes.md")
        self.assertIn("US$70/h (PRC-08)", (self.repo / "notes.md").read_text())
        before = self.decisions()
        self.assertIn("already recorded", self.loom("weft", "notes.md"))
        self.assertEqual(self.decisions(), before)
        self.assertEqual([x for x in self.lines() if "stale tag" in x and "notes.md" in x], [])

    def test_a_tracker_file_is_never_edited(self):
        self.pricing()
        self.put(".scratch/x/issues/01-a.md", BLOCK)
        self.loom("weft", ".scratch/x/issues/01-a.md")
        self.assertEqual((self.repo / ".scratch/x/issues/01-a.md").read_text(), BLOCK)

    def test_ids_on_another_branch_are_taken(self):
        self.pricing()
        self.commit()
        sh("git checkout -q -b weave/other", self.repo)
        self.put("pricing/DECISIONS.md", PRC + entry("PRC-08", "On a branch", "proposed"))
        self.commit("b")
        sh("git checkout -q main", self.repo)
        self.assertIn("PRC-09 Flat rate", self.block())

    def test_one_bad_item_records_nothing(self):
        self.pricing()
        before = self.decisions()
        for bad in ("- new ZZZ: No such Area", "- supersede PRC-99: Gone", "- supersede PRC-03: Already replaced", "- new PRC-55: My own id"):
            out = self.block(f"```decisions\n- new PRC: Fine\n{bad}\n```\n", ok=False)
            self.assertIn("nothing recorded", out)
            self.assertEqual(self.decisions(), before)

    def test_an_adr_folder_gets_a_file(self):
        self.put("docs/adr/INDEX.md", index("ADR", "Architecture decisions", "feature"))
        self.put("docs/adr/0001-a.md", "# A\n\n**Status:** accepted\n\nBecause.\n")
        self.block("```decisions\n- supersede ADR-01: Use one queue\n  It is simpler.\n```\n")
        self.loom("weft", "--accept", "ADR-0002")
        self.assertIn("**Status:** accepted", (self.repo / "docs/adr/0002-use-one-queue.md").read_text())
        self.assertIn("**Status:** superseded", (self.repo / "docs/adr/0001-a.md").read_text())

    def test_a_repo_with_no_area_is_refused(self):
        self.assertIn("no Area yet", self.block(ok=False))


class AcceptTests(WeftCase):
    def test_only_accepting_replaces_the_old_one(self):
        self.pricing()
        self.block()
        status = (self.repo / ".orchestrator/STATUS.md").read_text()
        self.assertIn("Decisions waiting for you: 1", status)
        self.assertIn("PRC-08 Flat rate", self.loom("weft"))
        self.assertIn("still open", self.loom("weft", "--accept", "PRC-09", ok=False))
        out = self.loom("weft", "--accept", "PRC-08")
        self.assertIn("PRC-07 New rates is superseded", out)
        self.assertRegex(self.decisions(), r"## PRC-07 New rates\n- Status: superseded")
        self.assertIn("already", self.loom("weft", "--accept", "PRC-08", ok=False))
        self.assertNotIn("Decisions waiting", (self.repo / ".orchestrator/STATUS.md").read_text())

    def test_retiring_waits_for_a_yes(self):
        self.pricing()
        self.block("```decisions\n- retire PRC-07: we sell nothing now\n```\n")
        self.assertRegex(self.decisions(), r"PRC-07 New rates\n- Status: accepted")
        self.loom("weft", "--accept", "PRC-07")
        self.assertRegex(self.decisions(), r"PRC-07 New rates\n- Status: retired")

    def test_a_worker_cannot_accept(self):
        self.pricing()
        self.block()
        self.loom("weft", "--accept", "PRC-08", role="implementer", ok=False)


class TicketTests(WeftCase):
    """A Ticket in a product Area: no code, checked by the Decisions and a person's yes."""

    def plan(self, n=1):
        self.pricing()
        self.commit()
        for i in range(1, n + 1):
            self.ticket("rates", i, f"Set rate {i}", owns="pricing/**")
            p = self.repo / f".orchestrator/features/rates/issues/{i:02d}-set_rate_{i}.md"
            text = re.sub(r"\*\*Type:\*\*.*", "**Type:** doc", p.read_text())
            text = re.sub(r"## Test contract.*", "## Test contract\n\n- doc: the rate is stated once.\n", text, flags=re.S)
            p.write_text(re.sub(r"\*\*Verify:\*\*\n(?:- .*\n)+", "", text))
        self.loom("thread", "rates", "--approve")

    def work(self, tid="rates/01", note=BLOCK, files=None):
        self.loom("shuttle", tid, "--no-launch")
        wt = self.wt(tid)
        for f, text in (files or {"pricing/notes.md": "US$70/h (PRC-NEW1)\n"}).items():
            (wt / f).write_text(text)
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("DONE\n\n## Summary\nSet it.\n\n" + note)
        return self.loom("collect", tid)

    def review(self, tid="rates/01"):
        self.loom("inspect", tid)
        return self.loom("inspect", tid, "--review", "pass", "--note", "-", stdin="Fine.")

    def test_collect_records_on_the_branch_and_the_ticket_waits_for_the_person(self):
        self.plan()
        out = self.work()
        self.assertIn("PRC-08 Flat rate · proposed", out)
        wt = self.wt("rates/01")
        self.assertEqual((wt / "pricing/notes.md").read_text(), "US$70/h (PRC-08)\n")
        self.assertEqual(sh("git status --porcelain", wt), "")
        self.assertNotIn("PRC-08", self.decisions())
        self.assertIn("needs the user's answer on 1 Decision", self.review())
        self.assertEqual(self.state("rates/01")["state"], "AWAITING_VERIFICATION")
        out = self.loom("weft", "--accept", "PRC-08")
        self.assertIn("rates/01 is VERIFIED", out)
        self.assertRegex((wt / "pricing/DECISIONS.md").read_text(), r"PRC-08 Flat rate\n- Status: accepted")

    def test_left_proposed_with_a_note_is_enough(self):
        self.plan()
        self.work(note=BLOCK.replace("  as: PRC-NEW1\n", "  as: PRC-NEW1\n  left_proposed: legal must see it\n"))
        self.review()
        self.assertEqual(self.state("rates/01")["state"], "VERIFIED")

    def test_an_entry_a_worker_marked_accepted_still_needs_the_person(self):
        self.plan()
        self.work(note="", files={"pricing/DECISIONS.md": PRC + entry("PRC-08", "Sneaked in")})
        self.assertIn("no person said so", self.review())
        self.assertIn("rates/01 is VERIFIED", self.loom("weft", "--accept", "PRC-08"))

    def test_a_stale_tag_the_ticket_wrote_fails_it(self):
        self.plan()
        self.work(note="", files={"pricing/notes.md": "US$40/h (PRC-03)\n"})
        out = self.loom("inspect", "rates/01")
        self.assertIn("stale tag · pricing/notes.md:1", out)
        self.assertIn("FAIL", out.upper())

    def test_a_bad_block_pauses_the_ticket(self):
        self.plan()
        self.assertIn("can't be recorded", self.work(note="```decisions\n- new ZZZ: x\n```\n"))
        self.assertEqual(self.state("rates/01")["state"], "PAUSED")

    def test_the_last_ticket_files_them_all(self):
        self.plan(2)
        for tid in ("rates/01", "rates/02"):
            self.work(tid, note="", files={f"pricing/n{tid[-1]}.md": "x\n"})
            self.review(tid)
            out = self.loom("bind", tid)
            self.assertEqual("filed 2 Ticket" in out, tid == "rates/02", out)
        issues = self.repo / ".orchestrator/features/rates/issues"
        self.assertEqual(len(list(issues.glob("*.md"))), 2)   # kept until the branch reaches this checkout
        self.commit("state")
        sh("git merge -q --no-edit weave/rates", self.repo)
        self.assertTrue((self.repo / "pricing/tickets/rates-01-set_rate_1.md").exists())
        self.loom("rethread")
        self.assertEqual(list(issues.glob("*.md")), [])
        self.assertEqual({t: self.state(t)["state"] for t in ("rates/01", "rates/02")},
                         {"rates/01": "INTEGRATED", "rates/02": "INTEGRATED"})


class MigrateTests(AreaCase):
    def shop(self):
        self.put("README.md", "# Shop\n\n## Pricing\n\nUS$60/h. [bench](docs/research/bench.md) [both](docs/both.md)\n\n"
                              "## Who runs it\n\n[runbook](runbook.md#start) [both](docs/both.md)\n")
        self.put("docs/research/bench.md", "# Bench\n\n[both](../both.md) and `docs/both.md`\n\n```\n[x](../both.md)\n```\n")
        self.put("docs/both.md", "# Both\n\n[bench](research/bench.md)\n")
        self.put("docs/lost.md", "# Lost\n")
        self.put("runbook.md", "# Runbook\n\n## start\n")
        self.put(".scratch/x/issues/01-a.md", "# 01: Prices\n\nStatus: open\n\nSee `docs/research/bench.md`.\n")
        self.commit()

    def test_the_list_says_where_and_why_and_moves_nothing(self):
        self.shop()
        out = self.loom("migrate")
        self.assertIn("docs/research/bench.md → pricing/research/bench.md · `README.md` § Pricing links it · stub", out)
        self.assertIn("docs/both.md → docs/both.md · cited by PRC, WHR", out)
        self.assertIn("docs/lost.md → ? · nothing says which Area", out)
        self.assertRegex(out, r"pricing/  code PRC · .* about \d+k tokens")
        self.assertFalse((self.repo / "pricing").exists())

    def test_the_move_keeps_every_link_and_the_prose(self):
        self.shop()
        self.loom("migrate")
        self.loom("migrate", "--tickets")
        self.loom("thread", "decisions", "--approve")
        self.assertIn("migrate decisions --move", self.loom("shuttle", "decisions/01", "--no-launch"))
        wt = self.wt("decisions/01")
        self.loom("migrate", "--check", cwd=wt, ok=False)
        self.loom("migrate", "--move", cwd=wt)
        self.assertIn("0 files moved", self.loom("migrate", "--move", cwd=wt))
        self.loom("migrate", "--check", cwd=wt)
        self.assertEqual((wt / "pricing/research/bench.md").read_text(),
                         "# Bench\n\n[both](../../docs/both.md) and `docs/both.md`\n\n```\n[x](../both.md)\n```\n")
        self.assertIn("[runbook](who-runs-it/runbook.md#start)", (wt / "README.md").read_text())
        self.assertIn("weave:start areas", (wt / "README.md").read_text())
        self.assertEqual((wt / "docs/research/bench.md").read_text(), "Moved to `pricing/research/bench.md`.\n")
        self.assertFalse((wt / "runbook.md").exists())
        sh("git add -A && git commit -qm move", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("DONE\n\n## Summary\nMoved.\n")
        self.loom("collect", "decisions/01")
        self.assertNotIn("out of scope", self.loom("inspect", "decisions/01").lower())

    def test_the_main_checkout_is_never_moved(self):
        self.shop()
        self.loom("migrate")
        self.assertIn("worktree", self.loom("migrate", "--move", ok=False))

    def test_a_bad_list_is_refused(self):
        for bad in ("- `a.md` → `../b.md` · x", "- `a.md` to b", "- `a.md` → `c.md`\n- `b.md` → `c.md`", "- Area `x/` · XXX · thing · X"):
            with self.assertRaises(MG.MigrateError, msg=bad):
                MG.parse_list(bad, self.repo)

    def test_stubs_are_followed_and_listed_once_idle(self):
        self.pricing()
        self.put("docs/old.md", "Moved to `pricing/README.md`.\n")
        self.put(".scratch/x/issues/01-a.md", "# 01: A\n\nStatus: open\n\nSee `docs/old.md`.\n")
        self.commit()
        self.assertNotIn("docs/old.md", self.loom("pattern"))
        self.put("docs/old.md", "Moved to `pricing/gone.md`.\n")
        self.assertIn("moved to `pricing/gone.md`, which doesn't exist", self.loom("pattern"))
        self.put(".scratch/x/issues/01-a.md", "# 01: A\n\nStatus: open\n")
        self.assertIn("nothing names docs/old.md any more", self.loom("pattern"))


class HubTests(WorkspaceCase):
    def test_a_child_with_no_code_gets_the_layout_only_on_a_yes(self):
        out = self.loom("warp", "--repo", "plan=northwind-plan")
        self.assertIn("weave settings project --decisions plan", out)
        self.assertNotIn("--decisions infra", out)
        self.assert_child_clean(self.plan)
        self.loom("warp", "--decisions", "plan")
        self.assertIn('kind = "decisions"', self.config())
        self.assertIn("weave:start areas", (self.plan / "README.md").read_text())
        for f in ("INDEX.md", "DECISIONS.md", "CHANGELOG.md"):
            self.assertTrue((self.plan / f).exists(), f)
        self.assertNotIn("--decisions plan", self.loom("warp", "--repo", "plan=northwind-plan"))

    def test_another_repos_links_are_fixed_in_its_own_ticket(self):
        (self.plan / "README.md").write_text("# Plan\n\n## Pricing\n\n[s](docs/strategy.md)\n")
        sh("git add -A && git commit -qm r", self.plan)
        (self.infra / "README.md").write_text("[a](../northwind-plan/docs/strategy.md) "
                                              "[b](https://github.com/acme/northwind-plan/blob/main/docs/strategy.md#x)\n")
        sh("git add -A && git commit -qm l", self.infra)
        self.assertIn("docs/strategy.md → northwind-plan/pricing/strategy.md", self.loom("migrate", "--repo", "plan"))
        self.loom("migrate", "--tickets")
        issues = self.hub / ".orchestrator/features/decisions/issues"
        self.assertEqual(list(issues.glob("*links-in-hub*")), [])
        text = (issues / "02-fix-links-in-infra.md").read_text()
        self.assertIn("**Repo:** infra", text)
        self.assertIn("**Blocked by:** 01", text)
        self.loom("thread", "decisions", "--approve")
        wt = self.base / "wt"
        sh(f"git worktree add -q -b t '{wt}'", self.infra)
        self.loom("migrate", "--links", cwd=wt, env={"WEAVE_ROOT": str(self.hub)})
        self.assertEqual((wt / "README.md").read_text(), "[a](../northwind-plan/pricing/strategy.md) "
                         "[b](https://github.com/acme/northwind-plan/blob/main/pricing/strategy.md#x)\n")


    def test_a_hub_that_is_a_submodule_is_still_a_hub(self):
        import workspace as ws
        sh("mv .git ../hubgit && echo 'gitdir: ../hubgit' > .git", self.hub)
        self.assertTrue(ws.is_workspace(self.hub))
        wt = self.base / "hub-wt"
        sh(f"git add -f .orchestrator/config.toml && git commit -qm c && git worktree add -q -b w '{wt}'", self.hub)
        self.assertFalse(ws.is_workspace(wt))


class NewProjectTests(AreaCase):
    def test_new_areas_start_with_their_kinds_headings(self):
        self.loom("draft", "--areas", "nowhere", ok=False)
        self.loom("draft", "--areas", ".=SHP", "pricing=PRC:product", "survey=SUR:study", "--approve")
        self.assertIn("## Who it's for", (self.repo / "pricing/README.md").read_text())
        self.assertIn("## Findings", (self.repo / "survey/README.md").read_text())
        self.assertEqual((self.repo / "pricing/DECISIONS.md").read_text(), "# Decisions\n")
        self.assertIn("| [Pricing](pricing/INDEX.md) | PRC |", (self.repo / "README.md").read_text())
        self.assertIn("### Areas", (self.repo / "AGENTS.md").read_text())
        self.assertEqual(self.lines(), [])

    def test_without_an_area_the_agents_block_says_nothing_of_them(self):
        self.assertNotIn("### Areas", (self.repo / "AGENTS.md").read_text())

    def test_offers_come_once_and_return_when_a_signal_doubles(self):
        self.put("README.md", "# P\n" + "x\n" * 320)
        ask = ("draft", "--offers", "--objective", "decisions")
        out = self.loom(*ask)
        self.assertIn("doc lines is 321 in README.md", out)
        self.assertLess(out.index("1. free"), out.index("2. as its own Feature"))
        self.loom("draft", "--offers", "--declined")
        self.assertIn("nothing to offer", self.loom(*ask))
        self.put("README.md", "# P\n" + "x\n" * 700)
        self.assertIn("doc lines is 701", self.loom(*ask))

    def test_a_code_repo_is_offered_only_a_home_for_its_decisions(self):
        self.put("app.py", "x = 1\n")
        self.put("README.md", "x\n" * 900)
        self.assertIn("nothing to offer", self.loom("draft", "--offers"))
        self.assertIn("docs/adr=ADR:feature", self.loom("draft", "--offers", "--objective", "decisions"))

    def test_a_split_keeps_every_id(self):
        self.pricing()
        head, seven = PRC.split("## PRC-07")
        self.put("pricing/DECISIONS.md", head)
        self.put("pricing/rates/INDEX.md", index("RAT", "Rates"))
        self.put("pricing/rates/DECISIONS.md", "# Decisions\n\n## PRC-07" + seven)
        self.put("note.md", "US$60/h (PRC-07)\n")
        self.loom("mend")
        self.assertEqual([x for x in self.lines() if "PRC-07" in x and ("unknown" in x or "clash" in x)], [])
        out = self.loom("weft", "-", stdin="```decisions\n- supersede PRC-07: New rate\n  US$1.\n- new PRC: Other\n```\n")
        self.assertIn("RAT-01 New rate", out)
        self.assertIn("PRC-08 Other", out)


if __name__ == "__main__":
    unittest.main()
