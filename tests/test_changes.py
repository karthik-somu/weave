"""v0.32: a Feature that goes on after it is merged (ADR-0045): Changes, pages, one Change at a time, stacked Changes, joining a run.
Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import json
import re
import shutil
import sys
import unittest

from test_harness import fake_bin
from test_loom import sh
from test_pause_runtime import Case
import test_treadle
from test_treadle import QueueCase

import changes as CH  # noqa: E402  (test_loom put the scripts folder on sys.path)
import system  # noqa: E402
import motif as M  # noqa: E402

MAP = """# Weave map

## Components

| Component | Type | Purpose | Paths | Status |
| --- | --- | --- | --- | --- |
| Accounts | code | who someone is | src/login*.py, src/session*.py | built |
| Shop | code | what they buy | src/card*.py, src/cart*.py | built |

## Edges

| From | To | Label | Kind |
| --- | --- | --- | --- |
"""


class ChangeCase(Case):
    def build(self, tid, files=None, verdict="pass"):
        """One Ticket from start to merge, attended."""
        self.loom("shuttle", tid)
        slug = self.state(tid)["title"].lower().replace(" ", "_")
        self.implement(tid, files or {f"src/{slug}.py": f"x = '{tid}'\n"})
        self.loom("inspect", tid)
        self.loom("inspect", tid, "--review", verdict, "--note", "-", stdin="VERDICT: pass\n\nTried: ran it, and it works.")
        return self.loom("bind", tid)

    def add(self, feature, num, title, **k):
        self.ticket(feature, num, title, **k)
        return self.loom("thread", feature, "--approve")

    def merge_here(self, branch):
        sh(f"git merge -q --no-ff -m 'merge {branch}' {branch}", self.repo)

    def keep_records(self):
        sh("git add -A && git commit -qm records", self.repo)

    def page(self, feature="auth"):
        return (self.repo / f".orchestrator/features/{feature}/feature.md").read_text(encoding="utf-8")

    def map(self):
        (self.repo / ".orchestrator/weave-map.md").write_text(MAP)

    def first_merged(self):
        self.add("auth", 1, "Login form")
        self.build("auth/01")
        self.merge_here("weave/auth")
        self.loom("rethread")


class LevelTests(ChangeCase):
    def test_new_work_after_a_merge_is_a_change_of_the_same_feature(self):
        self.first_merged()
        self.assertIn("a new Change, 'auth.2'. Its first new Ticket is 02", self.loom("motif", "auth"))
        out = self.add("auth", 2, "Login by mail")
        self.assertIn("approved 'auth'", out)
        self.assertEqual(self.lm().ticket("auth/02").get("change"), "2")
        self.assertEqual(self.lm().features(), ["auth"])
        self.build("auth/02")
        s = json.loads((self.repo / ".orchestrator/STATE.json").read_text())
        self.assertEqual([c["slug"] for c in s["features"][0]["changes"]], ["auth", "auth.2"])
        self.assertIn("src/login_by_mail.py", sh("git ls-tree -r --name-only weave/auth.2", self.repo))
        self.assertNotIn("src/login_by_mail.py", sh("git ls-tree -r --name-only weave/auth", self.repo))
        self.assertIn("weave/auth.2", self.loom("pattern"))

    def test_a_ticket_added_while_a_change_is_open_stays_in_it(self):
        self.add("auth", 1, "Login form")
        self.add("auth", 2, "Session cookie")
        self.assertEqual(self.lm().ticket("auth/02").change, "auth")
        self.assertNotIn("**Change:**", self.lm().ticket("auth/02").text)

    def test_a_ticket_number_is_never_used_twice(self):
        self.first_merged()
        self.ticket("auth", 1, "Login by mail")
        self.assertIn("the next free one is 02", self.loom("thread", "auth", "--approve", ok=False))

    def test_a_number_whose_file_is_gone_stays_used(self):
        self.first_merged()
        next((self.repo / ".orchestrator/features/auth/issues").glob("01-*")).unlink()
        self.assertEqual(CH.next_number(self.lm(), "auth"), 2)

    def test_two_planned_changes_say_so_and_a_finished_one_takes_no_more(self):
        self.first_merged()
        self.ticket("auth", 2, "Login by mail")
        self.lm().ticket("auth/02").set_field("Change", "1")
        self.assertIn("Change 1 is finished", self.loom("thread", "auth", ok=False))
        self.lm().ticket("auth/02").set_field("Change", "4")
        self.assertIn("no Ticket is in Change 2", self.loom("thread", "auth", ok=False))
        self.lm().ticket("auth/02").set_field("Change", "2")
        self.ticket("auth", 3, "Login by phone")
        self.lm().ticket("auth/03").set_field("Change", "3")
        self.loom("thread", "auth", "--approve")
        self.assertEqual(sorted(self.lm().approved_features()), ["auth", "auth.2", "auth.3"])
        self.assertIn("'auth.2': 1 Tickets valid", self.loom("thread", "auth.2"))

    def test_a_yes_to_one_change_is_no_yes_to_the_next(self):
        self.first_merged()
        self.ticket("auth", 2, "Login by mail")
        self.loom("thread", "auth")
        self.assertEqual(self.state("auth/02")["state"], "PLANNED")
        self.assertIn("approve plan", self.loom("pattern"))
        self.loom("shuttle", "auth/02", ok=False)

    def test_undo_takes_a_ticket_out_of_the_second_change(self):
        self.set_config("suite = []", 'suite = ["true"]')
        self.first_merged()
        self.add("auth", 2, "Login by mail")
        self.build("auth/02")
        self.lm().ticket("auth/02").set_field("Provisional", "your review (Risk: high)")
        self.loom("inspect", "auth/02", "--human", "fail", "--undo", "--note", "-", stdin="not wanted")
        self.assertNotIn("src/login_by_mail.py", sh("git ls-tree -r --name-only weave/auth.2", self.repo))
        self.assertIn("src/login_form.py", sh("git ls-tree -r --name-only weave/auth", self.repo))


    def test_undo_in_the_first_change_leaves_the_second_ones_tickets(self):
        self.set_config("suite = []", 'suite = ["true"]')
        self.add("auth", 1, "Login form")
        self.build("auth/01")
        self.add("auth", 2, "Login by mail")
        self.build("auth/02")
        self.lm().ticket("auth/01").set_field("Provisional", "your review (Risk: high)")
        out = self.loom("inspect", "auth/01", "--human", "fail", "--undo", "--note", "-", stdin="not wanted")
        self.assertIn("stopped, since they rest on it: auth.2", out)
        self.assertEqual((self.state("auth/01")["state"], self.state("auth/02")["state"]), ("CANCELLED", "INTEGRATED"))
        self.assertIn("src/login_by_mail.py", sh("git ls-tree -r --name-only weave/auth.2", self.repo))


class PageTests(ChangeCase):
    def test_a_merge_brings_the_page_up_to_date(self):
        self.map()
        self.add("auth", 1, "Login form")
        self.build("auth/01")
        self.assertFalse((self.repo / ".orchestrator/features/auth/feature.md").exists())
        self.loom("motif", "auth", "--pull", "https://github.com/acme/app/pull/7")
        self.merge_here("weave/auth")
        self.assertIn("'auth' is merged", self.loom("rethread"))
        self.assertIn("- Login form works", self.page())
        self.assertIn("| auth | auth | auth/01 | https://github.com/acme/app/pull/7 |", self.page())
        self.ticket("auth", 2, "Login by mail")
        t = self.lm().ticket("auth/02")
        t.path.write_text(t.text + "\n## What it does now\n\nPeople sign in with a form or by mail.\n")
        self.loom("thread", "auth", "--approve")
        self.build("auth/02", {"src/login_by_mail.py": "x = 1\n"})
        self.merge_here("weave/auth.2")
        self.loom("rethread")
        self.assertIn("People sign in with a form or by mail.", self.page())
        self.assertNotIn("- Login form works", self.page())
        self.assertIn("| auth.2 | Login by mail | auth/02 |", self.page())
        before = self.page()
        self.loom("rethread")
        self.assertEqual(self.page(), before)

    def test_what_the_user_wrote_on_a_page_stays(self):
        self.first_merged()
        p = self.repo / ".orchestrator/features/auth/feature.md"
        p.write_text(self.page().replace("# auth", "# Signing in\n\nAsk Sam about this one.") + "\n## Notes\n\nmine\n")
        self.loom("motif", "auth", "--idea", "Login with a passkey")
        for x in ("# Signing in", "Ask Sam about this one.", "## Notes\n\nmine", "- Login with a passkey", "- Login form works"):
            self.assertIn(x, self.page())

    def test_components_are_suggested_until_the_user_confirms_them(self):
        self.map()
        self.add("auth", 1, "Login form")
        self.assertIn("Components: Accounts  (suggested", self.loom("motif", "auth"))
        self.assertIn("no Component 'Acounts'", self.loom("motif", "auth", "--components", "Acounts", ok=False))
        self.loom("motif", "auth", "--components", "Accounts")
        self.assertRegex(self.loom("motif", "auth"), r"Components: Accounts\n")
        self.ticket("auth", 2, "Card form")
        self.assertIn("this also changes Shop", self.loom("thread", "auth"))
        f = json.loads((self.repo / ".orchestrator/STATE.json").read_text())["features"][0]["page"]
        self.assertEqual((f["components"], f["confirmed"]), (["Accounts"], True))

    def test_the_map_has_a_features_lens(self):
        self.map()
        self.add("auth", 1, "Login form")
        self.loom("tapestry", "--no-launch")
        page = (self.repo / ".orchestrator/dashboard.html").read_text(encoding="utf-8")
        self.assertIn('features: ["Features",', page)
        self.assertIn("function featurePage()", page)
        self.assertEqual(self.lm().snapshot()["features"][0]["page"]["components"], ["Accounts"])

    def test_the_feature_is_found_first(self):
        self.map()
        self.first_merged()
        for words in (["Accounts"], ["src/login_form.py"], ["login"]):
            out = self.loom("motif", "--find", *words)
            self.assertIn("auth: auth", out)
            self.assertIn("is this part of one of these?", out)
            self.assertIn("'auth.2'", out)
        self.assertIn("No Feature has this yet", self.loom("motif", "--find", "Shop"))
        self.ticket("mail", 1, "Login by mail")
        self.assertIn("is this part of it?", self.loom("thread", "mail"))

    def test_upkeep_is_always_there_and_never_joined(self):
        self.assertIn("upkeep: Upkeep", self.loom("motif"))
        self.map()
        self.add("upkeep", 1, "Login form")
        self.assertNotIn("is this part of", self.loom("thread", "upkeep"))
        self.add("auth", 1, "Login page")
        self.assertIn("stays on its own", self.loom("motif", "auth", "--join", "upkeep", ok=False))

    def test_only_an_orchestrator_writes_on_a_page(self):
        self.add("auth", 1, "Login form")
        self.assertIn("may not do this", self.loom("motif", "auth", "--idea", "x", role="implementer", ok=False))


class OldProjectTests(ChangeCase):
    def test_a_project_from_before_opens_unchanged(self):
        self.map()
        self.add("login-form", 1, "Login form")
        self.build("login-form/01")
        self.add("login-mail", 1, "Login by mail")
        files = {p: p.read_bytes() for p in (self.repo / ".orchestrator/features").rglob("*") if p.is_file()}
        heads = sh("git for-each-ref refs/heads", self.repo)
        for args in (["pattern"], ["rethread"], ["motif"], ["motif", "login-form"], ["tapestry", "--no-launch"]):
            self.loom(*args)
        self.assertEqual({p: p.read_bytes() for p in (self.repo / ".orchestrator/features").rglob("*") if p.is_file()}, files)
        self.assertEqual(sh("git for-each-ref refs/heads", self.repo), heads)
        s = self.lm().snapshot()
        self.assertEqual([(f["slug"], f["branch"], "changes" in f, len(f["page"]["changes"])) for f in s["features"]],
                         [("login-form", "weave/login-form", False, 1), ("login-mail", "weave/login-mail", False, 1)])

    def test_features_are_joined_only_on_a_yes_and_keep_their_names(self):
        self.map()
        self.add("login-form", 1, "Login form")
        self.build("login-form/01")
        self.add("login-mail", 1, "Login by mail")
        self.assertIn("do 'login-form' and 'login-mail' belong together?", self.loom("motif"))
        self.assertEqual(M.joined(self.lm()), {})
        self.loom("motif", "login-form", "--join", "login-mail")
        self.assertEqual(M.joined(self.lm()), {"login-mail": "login-form"})
        self.assertNotIn("belong together", self.loom("motif"))
        self.assertIn("login-mail  ", self.loom("motif", "login-form"))
        self.assertEqual(self.lm().ticket("login-mail/01").change, "login-mail")
        self.assertIn("Part of 'login-form' now", self.loom("motif", "login-mail"))

    def test_a_no_is_remembered(self):
        self.map()
        self.add("login-form", 1, "Login form")
        self.add("login-mail", 1, "Login by mail")
        self.loom("motif", "login-form", "--apart", "login-mail")
        self.assertNotIn("belong together", self.loom("motif"))


class TurnTests(ChangeCase):
    def test_a_second_change_waits_until_the_first_is_built(self):
        self.add("auth", 1, "Login form")
        self.add("auth", 2, "Session cookie")
        self.add("pay", 1, "Card form")
        self.loom("shuttle", "auth/01")
        self.assertIn("one Change at a time", self.loom("shuttle", "pay/01", ok=False))
        self.assertIn("one Change at a time", self.loom("pick", "pay/01", role="implementer", agent="w", ok=False))
        self.assertNotIn("pay/01", self.lm().frontier())
        self.loom("shuttle", "auth/02")              # within a Change side by side, as before
        self.implement("auth/01", {"src/login_form.py": "x = 1\n"})
        self.assertIn("one Change at a time", self.loom("shuttle", "pay/01", ok=False))

    def test_the_next_change_goes_on_once_the_one_before_is_built(self):
        self.add("auth", 1, "Login form")
        self.add("pay", 1, "Card form")
        self.build("auth/01")
        self.loom("shuttle", "pay/01")

    def test_the_user_may_start_with_either(self):
        self.add("auth", 1, "Login form")
        self.add("pay", 1, "Card form")
        self.loom("shuttle", "pay/01")
        self.assertIn("one Change at a time", self.loom("shuttle", "auth/01", ok=False))

    def test_a_change_waiting_for_another_does_not_lock_the_repo(self):
        self.add("auth", 1, "Login form")
        self.add("pay", 1, "Card form")
        self.add("auth", 2, "Session cookie", blocked="pay/01")
        self.build("auth/01")
        self.build("pay/01")
        self.assertIn("auth/02", self.lm().frontier())


class StackTests(ChangeCase):
    SHARED = dict(owns="src/login_form.py", verify="test -f src/login_form.py")

    def two(self, second="auth", num=2):
        """Two Changes to one file, the first not merged."""
        self.set_config("suite = []", 'suite = ["true"]')
        self.keep_records()
        self.add("auth", 1, "Login form", **self.SHARED)
        self.build("auth/01", {"src/login_form.py": "a = 1\nb = 1\nc = 1\n"})
        self.add(second, num, "Login colours", owns="src/login_form.py", verify="grep -q 'b = 2' src/login_form.py")
        self.build(f"{second}/{num:02d}", {"src/login_form.py": "a = 1\nb = 2\nc = 1\n"})

    def clean(self, branch):
        """Would GitHub merge it into main now?"""
        sh(f"git merge -q --no-ff -m 'merge {branch}' {branch}", self.repo)
        return sh("git show HEAD:src/login_form.py", self.repo)

    def test_a_change_to_the_same_feature_starts_from_the_unmerged_one(self):
        self.two()
        sh("git merge-base --is-ancestor weave/auth weave/auth.2", self.repo)
        self.assertEqual(CH.first(self.lm(), "auth.2", self.lm().repos()[0] if self.lm().ws else CH.repos(self.lm())[0])[0][0], "auth")
        self.assertIn("b = 2", self.clean("weave/auth") and self.clean("weave/auth.2"))

    def test_a_change_that_shares_files_does_too_and_another_starts_from_the_base(self):
        self.two(second="look", num=1)
        sh("git merge-base --is-ancestor weave/auth weave/look", self.repo)
        self.add("pay", 1, "Card form")
        self.build("pay/01")
        self.assertNotIn("src/login_form.py", sh("git ls-tree -r --name-only weave/pay", self.repo))

    def test_it_merges_cleanly_after_a_squash_merge(self):
        self.two()
        sh("git merge -q --squash weave/auth && git commit -qm squashed", self.repo)
        self.loom("motif", "auth", "--merged")
        self.assertIn("rests on main now", self.loom("rethread"))
        self.assertIn("b = 2", self.clean("weave/auth.2"))
        self.assertNotIn("rests on main now", self.loom("rethread"))

    def test_a_fix_to_the_earlier_change_reaches_the_later_one(self):
        self.two()
        wt = self.base / "proj.weave/auth--integration"
        if not wt.exists():
            sh(f"git worktree add -q '{wt}' weave/auth", self.repo)
        (wt / "src/other.py").write_text("fixed = 1\n")
        sh("git add -A && git commit -qm fix", wt)
        self.assertIn("weave/auth.2 has the latest of weave/auth", self.loom("rethread"))
        self.assertIn("src/other.py", sh("git ls-tree -r --name-only weave/auth.2", self.repo))

    def test_a_rejected_change_stops_what_rests_on_it_and_asks(self):
        self.two()
        self.add("auth", 3, "Login sounds", owns="src/login_form.py, src/sounds.py", verify="test -f src/sounds.py")
        self.loom("shuttle", "auth/03")
        self.implement("auth/03", {"src/sounds.py": "x = 1\n"})
        out = self.loom("motif", "auth", "--reject", "the colours are wrong")
        self.assertIn("stopped, since they rest on it: auth.2", out)
        self.assertIn("'auth.2' has stopped", self.loom("pattern"))
        self.assertIn("rests on 'auth', which was rejected", "\n".join(CH.questions(self.lm())))
        self.loom("motif", "auth.2", "--keep")
        self.assertEqual([q for q in CH.questions(self.lm()) if "'auth.2'" in q], [])


class MergedElsewhereTests(ChangeCase):
    """A Change that rests on another one, whose pull request was merged on origin and not fetched here."""

    def stacked(self, squash=True):
        self.set_config("suite = []", 'suite = ["true"]')
        self.keep_records()
        sh(f"git init -q --bare '{self.base}/o.git' && git remote add origin '{self.base}/o.git' && git push -q origin main", self.repo)
        self.add("auth", 1, "Login form")
        self.build("auth/01")
        self.add("auth", 2, "Login by mail")
        self.build("auth/02")
        sh("git push -q origin weave/auth", self.repo)
        sh(f"git clone -q '{self.base}/o.git' '{self.base}/c'", self.base)
        sh("git config user.email a@example.com && git config user.name a && git checkout -q main && "
           + ("git merge -q --squash origin/weave/auth && git commit -qm squashed" if squash else "git merge -q --no-ff -m pr origin/weave/auth") + " && git push -q origin main", self.base / "c")

    def files(self, ref="weave/auth.2", where=None):
        return sh(f"git ls-tree -r --name-only {ref} src", where or self.repo).split()

    def test_the_earlier_work_stays_whatever_was_fetched(self):
        for n, (squash, first) in enumerate(((True, ""), (False, ""), (True, "echo x > local.txt && git add local.txt && git commit -qm local"))):
            if n:
                self.tearDown()
                self.setUp()
            with self.subTest(squash=squash, first=first):
                self.stacked(squash)
                if first:
                    sh(first, self.repo)
                self.loom("motif", "auth", "--merged")
                self.loom("rethread")
                self.assertIn("src/login_form.py", self.files())
                sh("git push -q origin weave/auth.2", self.repo)
                sh("git fetch -q && git merge -q --no-ff -m second origin/weave/auth.2", self.base / "c")
                self.assertEqual(len(self.files("HEAD", self.base / "c")), 2)

    def test_merged_by_word_only_changes_nothing_and_says_so(self):
        self.stacked()
        sh("git reset -q --hard HEAD~1 && git push -qf origin main", self.base / "c")
        self.loom("motif", "auth", "--merged")
        tip = sh("git rev-parse weave/auth.2", self.repo)
        self.assertIn("Pull main first", self.loom("rethread"))
        self.assertEqual(sh("git rev-parse weave/auth.2", self.repo), tip)
        self.add("auth", 3, "Login sounds")              # and a new one starts from the work, not from a base without it
        self.loom("shuttle", "auth/03")
        self.assertIn("src/login_form.py", self.files("weave/auth.3"))

    def test_a_rejected_change_is_not_published(self):
        self.add("auth", 1, "Login form")
        self.build("auth/01")
        self.assertEqual([f["slug"] for f in CH.finished(self.lm(), {"auth"})], ["auth"])
        self.loom("motif", "auth", "--reject", "not wanted")
        self.assertEqual(CH.finished(self.lm(), {"auth"}), [])

    def test_a_stopped_change_leaves_the_repo_to_others(self):
        self.stacked()
        self.add("auth", 3, "Login sounds")
        self.loom("shuttle", "auth/03")
        self.implement("auth/03", {"src/login_sounds.py": "x = 1\n"})
        self.add("pay", 1, "Card form")
        self.loom("motif", "auth", "--reject", "no")
        self.assertIn("pay/01", self.loom("shuttle", "--frontier"))

    def test_a_hub_goes_by_the_word_too(self):
        import hubs
        self.stacked()
        self.loom("motif", "auth", "--merged")
        self.assertTrue(hubs.finished(self.lm(), "auth")[0])


class RunChangeTests(QueueCase):
    def order(self):
        """The Tickets in the order in which their builds started."""
        return list(dict.fromkeys(c["id"] for c in self.calls("implementer")))

    def test_two_changes_of_one_repo_are_built_one_after_the_other(self):
        self.plan("Login form", "Session cookie")
        self.plan("Card form", feature="pay")
        self.start()
        self.does(claude=["wait"] * 9, codex=["wait"] * 9)
        out = self.loom("treadle", "--step")
        live = {i for i, t in self.lm().tickets().items() if t.state == "IN_PROGRESS"}
        self.assertTrue(live and all(i.startswith("auth/") for i in live), live)
        self.assertIn("pay waits: one Change at a time in a repo, and 'auth' comes first", out)
        self.does()
        (self.ctl / "go").touch()
        self.sessions_over()
        self.assertIn("the run is over", self.steps(20))
        self.assertEqual(self.order()[-1], "pay/01")
        ev = [(e["ticket"], e["data"]["to"]) for e in self.lm().events()[0] if e["ev"] == "transition"]
        self.assertGreater(ev.index(("pay/01", "IN_PROGRESS")), max(ev.index((i, "INTEGRATED")) for i in ("auth/01", "auth/02")))

    def test_tickets_join_a_run_only_on_a_yes(self):
        self.plan("Login form")
        self.start()
        self.plan("Card form", feature="pay")
        self.assertIn("Nothing has changed", out := self.loom("treadle", "--add", "pay"))
        self.assertIn("pay/01", out)
        self.assertNotIn("pay/01", CH.U.active(self.lm())["tickets"])
        self.does(claude=["wait"] * 9, codex=["wait"] * 9)          # the run can't be over before the next one joins
        self.loom("treadle", "--step")
        self.assertEqual((self.state("auth/01")["state"], self.state("pay/01")["state"]), ("IN_PROGRESS", "READY"))
        self.assertIn("They are in the Queue", self.loom("treadle", "--add", "pay", "--yes"))
        self.does()
        (self.ctl / "go").touch()
        self.sessions_over()
        self.steps(20)
        self.assertEqual(self.state("pay/01")["state"], "INTEGRATED")

    def test_an_unapproved_ticket_cannot_join(self):
        self.plan("Login form")
        self.start()
        self.ticket("pay", 1, "Card form")
        self.loom("thread", "pay")
        self.assertIn("its plan isn't approved", self.loom("treadle", "--add", "pay", "--yes", ok=False))
        self.assertIn("no Feature or Ticket 'nope'", self.loom("treadle", "--add", "nope", ok=False))

    def test_an_urgent_one_goes_next_but_never_into_the_middle_of_a_change(self):
        self.plan("Login form", "Session cookie", blocked={2: "01"})
        self.plan("Card form", feature="pay")
        self.start()
        self.step()
        self.plan("Cart page", feature="cart")
        self.loom("treadle", "--add", "cart", "--next", "--yes")
        self.steps(30)
        self.assertEqual(self.order(), ["auth/01", "auth/02", "cart/01", "pay/01"])

    def test_nothing_joins_when_no_run_goes_on(self):
        self.plan("Login form")
        self.assertIn("no autorun goes on", self.loom("treadle", "--add", "auth", "--yes", ok=False))


# test_treadle's stand-in for `gh`, which also says how each pull request ended
OLD = '[{"url": p["url"], "baseRefName": p["base"]} for p in prs if p["head"] == opt("--head")]'
GH = test_treadle.GH.replace(OLD, OLD.replace('"baseRefName": p["base"]', '"baseRefName": p["base"], "headRefOid": git("rev-parse", p["head"]).stdout.strip(), "state": p.get("state") or "OPEN"'))


class PullChangeTests(QueueCase):
    prs, merged, switch_on, minutes_pass = (getattr(test_treadle.PullTests, x) for x in ("prs", "merged", "switch_on", "minutes_pass"))

    def setUp(self):
        super().setUp()
        self.assertNotEqual(GH, test_treadle.GH)
        self.bare = self.base / "gh/acme/app.git"
        self.bare.parent.mkdir(parents=True)
        sh(f"git clone -q --bare . '{self.bare}'", self.repo)
        ssh = fake_bin(self.bin, "fake-ssh", f'for x; do last="$x"; done; cd "{self.base}/gh" && eval "$last"')     # GitHub over ssh is a folder here
        self.env["GIT_SSH_COMMAND"] = system.quote(ssh)
        sh("git remote add origin git@github.com:acme/app.git", self.repo)
        (self.ctl / "gh.py").write_text(GH)
        fake_bin(self.bin, "gh", f'exec "{sys.executable}" "{self.ctl}/gh.py" "{self.ctl}" "{self.bare}" "$@"')

    def shared(self, *features):
        for f, n in features:
            self.ticket(f, n, f"Login {f} {n}", owns=f"src/login.py, src/{f}_{n}.py", verify=f"test -f src/login.py && test -f src/{f}_{n}.py")
            if n > 1:
                self.lm().ticket(f"{f}/{n:02d}").set_field("Change", str(n))
            self.loom("thread", f, "--approve")

    def on_github(self, how, n, *, state="MERGED"):
        """The user merges or closes a pull request there."""
        ps, other = self.prs(), self.base / f"user{n}"
        p = ps[n]
        if state == "MERGED":
            do = f"git merge -q --squash origin/{p['head']} && git commit -qm squashed" if how == "squash" else f"git merge -q --no-ff -m merged origin/{p['head']}"
            sh(f"git clone -q '{self.bare}' '{other}' && cd '{other}' && git config user.name o && git config user.email o@o && {do} && git push -q", self.base)
        p["state"] = state
        (self.ctl / "prs").write_text(json.dumps(ps))

    def merges_clean(self, n):
        p = self.prs()[n]
        return sh(f"git merge-tree --write-tree {p['base']} {p['head']} >/dev/null && echo clean || echo conflict", self.bare).strip() == "clean"

    def test_the_second_pull_request_names_the_first_and_merges_after_it(self):
        self.shared(("auth", 1), ("auth", 2))
        self.start()
        self.steps(20)
        self.assertEqual([(p["head"], p["base"]) for p in self.prs()], [("weave/auth", "main"), ("weave/auth.2", "main")])
        self.assertTrue(self.prs()[1]["body"].startswith("**Merge first:** https://github.com/acme/app/pull/1."))
        self.assertNotIn("Merge first", self.prs()[0]["body"])
        self.on_github("merge", 0)
        self.assertTrue(self.merges_clean(1))

    def test_after_a_squash_merge_it_is_clean_again_by_the_next_step(self):
        self.shared(("auth", 1), ("auth", 2))
        self.start()
        self.steps(20)
        self.on_github("squash", 0)
        self.loom("rethread")
        sh(f"git push -q '{self.bare}' weave/auth.2", self.repo)
        self.assertTrue(self.merges_clean(1))
        page = (self.repo / ".orchestrator/features/auth/feature.md").read_text()
        self.assertIn("| auth/01 | https://github.com/acme/app/pull/1 |", page)
        self.assertNotIn("pull/2", page)

    def test_a_closed_pull_request_stops_what_rests_on_it(self):
        self.shared(("auth", 1), ("auth", 2))
        self.start()
        self.steps(20)
        self.on_github("", 0, state="CLOSED")
        self.assertIn("was closed without merging", self.loom("rethread"))
        self.assertIn("'auth.2' has stopped", self.loom("pattern"))

    def test_switched_on_the_first_is_merged_before_the_second(self):
        self.shared(("auth", 1), ("auth", 2))
        self.switch_on()
        self.start()
        for _ in range(8):
            self.step()
            self.minutes_pass("pushed")
        self.steps(12)
        self.assertEqual([self.merged(0), self.merged(1)], [True, True])
        merged = [e["data"]["branch"] for e in self.lm().events()[0] if e["ev"] == "base-merged"]
        self.assertEqual(merged, ["weave/auth", "weave/auth.2"])

    def test_the_next_change_waits_for_the_pull_request_of_the_first(self):
        self.shared(("auth", 1), ("pay", 1))
        self.start()
        shutil.move(self.ctl / "gh.py", self.ctl / "gh.off")
        (self.ctl / "gh.py").write_text("import sys\nsys.exit('the network is down')\n")
        for _ in range(6):
            self.step()
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual(self.state("pay/01")["state"], "READY")
        shutil.move(self.ctl / "gh.off", self.ctl / "gh.py")
        self.steps(20)
        self.assertEqual(self.state("pay/01")["state"], "INTEGRATED")


class ProseTests(unittest.TestCase):
    def test_keys(self):
        self.assertEqual([CH.key("a", 1), CH.key("a", 2), CH.feature_of("a.2"), CH.number("a.2"), CH.number("a")], ["a", "a.2", "a", 2, 1])
        self.assertTrue(re.fullmatch(CH.KEY, "auth.12"))


if __name__ == "__main__":
    unittest.main()
