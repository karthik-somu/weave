"""Tests for the hygiene checks (v0.22, ADR-0027). Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import unittest
from pathlib import Path

from test_loom import LOOM, LoomTestCase, sh
from test_workspace import WorkspaceCase

sys.path.insert(0, str(LOOM.parent))
import external as X  # noqa: E402

OLD = "GIT_COMMITTER_DATE='2026-01-05T10:00:00Z' GIT_AUTHOR_DATE='2026-01-05T10:00:00Z' "


def issue(status: str = "open", body: str = "") -> str:
    return f"# A ticket\n\nType: task\nStatus: {status}\n\n{body}\n"


class HygieneCase(LoomTestCase):
    def setUp(self):
        super().setUp()
        self.repo = Path(os.path.realpath(self.repo))
        self.effort = self.repo / ".scratch" / "biz"

    def put(self, path: str, text: str) -> Path:
        p = self.repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def issues(self, **files: str) -> None:
        for name, text in files.items():
            self.put(f".scratch/biz/issues/{name[1:].replace('_', '-')}.md", text)

    def commit(self, msg: str = "x", old: bool = False) -> None:
        sh(f"git add -A && {OLD if old else ''}git commit -qm '{msg}'", self.repo)

    def found(self, check: str | None = None, **cfg) -> list[dict]:
        fs = X.hygiene(self.repo, X.tracker_plans(self.repo), cfg)
        return [f for f in fs if check is None or f["check"] == check]


class DuplicateNumberTests(HygieneCase):
    def test_one_number_on_two_branches_is_found_once(self):
        self.issues(_01_first=issue())
        self.commit()
        sh("git checkout -qb other", self.repo)
        self.issues(_02_pricing=issue())
        self.commit()
        sh("git branch copy && git checkout -q main", self.repo)   # a second branch with the same tree adds nothing
        self.issues(_02_hiring=issue())
        self.commit()
        (f,) = self.found("duplicate-number")
        self.assertEqual(f["file"], ".scratch/biz/issues/02-hiring.md")
        self.assertRegex(f["what"], r"^number 02 is also 02-pricing.md on branch (copy|other)$")
        self.assertEqual(f["plan"], ".scratch/biz")

    def test_two_files_here_with_one_number(self):
        self.issues(_03_a=issue(), _03_b=issue(), _04_c=issue())
        (f,) = self.found("duplicate-number")
        self.assertEqual((f["file"], f["what"]), (".scratch/biz/issues/03-a.md", "number 03 is also 03-b.md"))

    def test_a_clash_between_two_other_branches(self):
        self.issues(_01_first=issue())
        self.commit()
        for b in ("x", "y"):
            sh(f"git checkout -qb {b} main", self.repo)
            self.put(f".scratch/biz/issues/02-{b}.md", issue())
            self.commit()
        sh("git checkout -q main", self.repo)
        (f,) = self.found("duplicate-number")
        self.assertEqual(f["what"], "number 02 on branch x is also 02-y.md on branch y")

    def test_a_rename_on_either_side_is_not_a_clash(self):
        self.issues(_01_old=issue(), _02_old=issue())
        self.commit()
        sh("git branch behind && git checkout -qb renames && git mv .scratch/biz/issues/02-old.md .scratch/biz/issues/02-new.md "
           "&& git commit -qm r && git checkout -q main && git mv .scratch/biz/issues/01-old.md .scratch/biz/issues/01-new.md "
           "&& git commit -qm r", self.repo)
        self.assertEqual(self.found("duplicate-number"), [])


class MapGapTests(HygieneCase):
    def test_each_form_names_a_ticket_and_gaps_and_repeats_are_found(self):
        self.issues(_01_a=issue("done"), _02_b=issue("done"), _03_c=issue("done"), _04_d=issue("done"), _05_e=issue("open"))
        self.put(".scratch/biz/map.md", "# Map\n\n## Decisions so far\n\n- [Ladder](issues/01-a.md): yes\n- #02 no\n- `03-c`: maybe\n"
                 "- **[Ladder](issues/01-a.md)**: yes, still\n- [Plan](x.md) after #02 and #02\n\n## Out of scope\n\n- #02 too\n"
                 "<!-- #04 -->\n\na 4-year plan\n")
        fs = self.found("map-gap")
        self.assertEqual([(f["line"], f["what"]) for f in fs],
                         [(None, "never names 04-d.md (done)"), (8, "lists 01 twice (also line 5)")])

    def test_open_tickets_are_a_gap_only_where_the_map_lists_open_ones(self):
        self.issues(_01_a=issue("done"), _02_b=issue("open"), _03_c=issue("open"))
        self.put(".scratch/biz/map.md", "# Map\n\n- #01\n")
        self.assertEqual(self.found("map-gap"), [])   # a wayfinder map leaves open tickets off on purpose
        self.put(".scratch/biz/map.md", "# Map\n\n- #01\n- #02\n")
        self.assertEqual([f["what"] for f in self.found("map-gap")], ["never names 03-c.md"])


class StatusTests(HygieneCase):
    def test_free_text_and_missing_statuses_and_the_extra_words(self):
        self.issues(_01_a=issue("rounds 1–3 answered"), _02_b=issue("parked until May"), _03_c="# No status\n", _04_d=issue("done"))
        self.assertEqual([(f["file"][-7:], f["line"], f["what"]) for f in self.found("unknown-status")], [
            ("01-a.md", 4, 'Status "rounds 1–3 answered" is no state weave knows'),
            ("02-b.md", 4, 'Status "parked until May" is no state weave knows'),
            ("03-c.md", None, "has no Status")])
        self.assertEqual(len(self.found("unknown-status", statuses=["Parked", "round"])), 2)   # whole words only


class StaleClaimTests(HygieneCase):
    def test_only_a_claim_nobody_committed_to_is_stale(self):
        self.issues(_01_a=issue("claimed (by me)"), _02_b=issue("claimed"), _03_c=issue("open"), _04_d=issue("claimed"))
        self.commit(old=True)
        sh("git checkout -qb work/02-b && git commit -q --allow-empty -m w && git checkout -q main", self.repo)
        self.put("README.md", "unrelated work\n")
        self.commit()   # a fresh commit on main says nothing about the claim
        self.issues(_04_d=issue("claimed", "a note, not committed"))
        (f,) = self.found("stale-claim")
        self.assertEqual((f["file"], f["line"]), (".scratch/biz/issues/01-a.md", 4))
        self.assertRegex(f["what"], r"^claimed, with no commit for \d+ days$")
        self.assertEqual(self.found("stale-claim", claim_days=100_000), [])

    def test_an_untracked_ticket_counts_from_its_last_save(self):
        self.issues(_01_a=issue("claimed"))
        self.assertEqual(self.found("stale-claim"), [])
        p = self.effort / "issues/01-a.md"
        os.utime(p, (time.time() - 9 * 86400,) * 2)
        self.assertIn("for 9 days", self.found("stale-claim")[0]["what"])


class DeadPathTests(HygieneCase):
    def test_hub_docs(self):
        self.put(".gitignore", "dist/\n")
        self.put("docs/agents/domain.md",
                 "See `docs/gone.md:12` and `docs/gone.md`, `README.md`, `docs/adr/`, `src/<name>/x.py`, `src/*.py`.\n"
                 "Not paths: `owner/repo`, `and/or`, `text/html`, `https://x.dev/a.html`, `example.com/a.html`, `@scope/pkg`, `/api/x`.\n"
                 "Built: `dist/app.js`. Beside this file: `issue-tracker.md`, `./issue-tracker.md`.\n"
                 "```\n`docs/in-a-block.md`\n```\n`lost/`\n")
        self.assertEqual([(f["file"], f["line"], f["what"], f["plan"]) for f in self.found("dead-path")], [
            ("docs/agents/domain.md", 1, "`docs/gone.md` doesn't exist", None),
            ("docs/agents/domain.md", 7, "`lost` doesn't exist", None)])

    def test_a_ticket_may_name_a_file_its_work_will_add(self):
        self.put("src/moved.py", "x\n")
        self.commit()
        sh("git rm -q src/moved.py && git commit -qm gone", self.repo)
        self.issues(_01_a=issue("open", "Add `src/new.py` beside `src/moved.py`."))
        self.put(".scratch/biz/map.md", "# Map\n\nSee `issues/01-a.md` and `issues/09-z.md`. #01\n")
        self.assertEqual([(f["file"], f["what"]) for f in self.found("dead-path")], [
            (".scratch/biz/issues/01-a.md", "`src/moved.py` is no longer in the repo"),
            (".scratch/biz/map.md", "`issues/09-z.md` doesn't exist")])


class CommandTests(HygieneCase):
    def drift(self) -> None:
        self.issues(_01_a=issue("claimed"), _02_b=issue("half settled"), _02_c=issue("done"))
        self.put(".scratch/biz/map.md", "# Map\n\n- nothing yet\n")
        self.put("docs/agents/domain.md", "See `docs/gone.md`.\n")
        self.commit(old=True)

    def digest(self) -> dict:
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for d in (".scratch", "docs") for p in (self.repo / d).rglob("*") if p.is_file()}

    def test_a_fresh_repo_has_no_findings(self):
        self.assertNotIn("hygiene", self.loom("pattern"))
        self.assertEqual(json.loads(self.loom("pattern", "--json"))["hygiene"], [])

    def test_pattern_dashboard_and_glance_and_nothing_is_edited(self):
        self.drift()
        before = self.digest()
        out = self.loom("pattern")
        self.assertIn("hygiene · 5 findings", out)
        lines = [l for l in out.splitlines() if l.startswith("hygiene: ")]
        self.assertEqual([l.split(" · ")[0][9:] for l in lines], list(X.HYGIENE))   # each found once, in order
        self.assertIn("hygiene: dead-path · docs/agents/domain.md:1 · `docs/gone.md` doesn't exist", lines)
        self.loom("tapestry")
        js = (self.repo / ".orchestrator/state.js").read_text()
        self.assertEqual(len(json.loads(js[len("weaveState("):js.rstrip().rindex(")")])["hygiene"]), 5)
        self.assertEqual(self.digest(), before)
        self.assertEqual(sh("git status --porcelain .scratch docs", self.repo), "")

    def test_off_silences_a_check_and_a_wrong_name_is_said(self):
        self.drift()
        for check in X.HYGIENE:
            self.assertEqual(self.found(check, off=[check]), [])
            self.assertEqual(len(self.found(off=[check])), 4)
        self.set_config('off = []', 'off = ["dead-path", "deadpath"]')
        out = self.loom("pattern")
        self.assertNotIn("hygiene: dead-path", out)
        self.assertIn("off names no check 'deadpath'", out)

    def test_a_long_list_is_cut_in_pattern_but_whole_in_json(self):
        self.issues(**{f"_{n:02d}_x": issue("hm") for n in range(1, 14)})
        out = self.loom("pattern")
        self.assertEqual(out.count("hygiene: unknown-status"), 11)
        self.assertIn("unknown-status · 3 more", out)
        self.assertEqual(len(json.loads(self.loom("pattern", "--json"))["hygiene"]), 13)


class HubTests(WorkspaceCase):
    def test_a_childs_tracker_and_docs_resolve_from_the_child_and_the_hub(self):
        name, child = next(iter((r.name, r.path) for r in __import__("workspace").children(self.hub)))
        pre = child.relative_to(self.hub).as_posix()
        (child / "docs/agents").mkdir(parents=True, exist_ok=True)
        real = next(p for p in child.iterdir() if p.is_file())
        (child / "docs/agents/x.md").write_text(f"`./{real.name}` `{pre}/{real.name}` `docs/none.md`\n")
        idir = child / ".scratch/e/issues"
        idir.mkdir(parents=True)
        sh("git add -A && git commit -qm a && git checkout -qb o", child)
        (idir / "01-p.md").write_text(issue())
        sh("git add -A && git commit -qm b && git checkout -q -", child)
        idir.mkdir(parents=True, exist_ok=True)
        (idir / "01-q.md").write_text(issue())
        fs = X.hygiene(self.hub, X.tracker_plans(self.hub))
        self.assertEqual([(f["check"], f["file"]) for f in fs],
                         [("duplicate-number", f"{pre}/.scratch/e/issues/01-q.md"), ("dead-path", f"{pre}/docs/agents/x.md")])


if __name__ == "__main__":
    unittest.main()
