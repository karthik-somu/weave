"""Two copies of one project that both changed (v0.28, ADR-0032): the fake `ssh` of the Move tests, and two home folders."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import system
from test_loom import LOOM, TICKET, sh
from test_spool import SECRET, SpoolCase, state_of
import hubs
import spool  # noqa: F401  (first: it imports rejoin last)
import rejoin as R
import spool_far as F
from test_areas import entry, index


def tree(repo: Path) -> dict:
    """A copy and its worktrees as they are on disk, but for what git rewrites when it is only asked."""
    out = {}
    for top in (repo, repo.with_name(repo.name + ".weave")):
        for p in sorted(top.rglob("*")) if top.exists() else []:
            rel = p.relative_to(top.parent).as_posix()
            if p.is_file() and not p.is_symlink() and not rel.endswith("/index"):
                out[rel] = p.read_bytes()
    return out


class RejoinCase(SpoolCase):
    TICKETS = (("auth", 1, "Login form", None), ("auth", 2, "Session cookie", "01"), ("auth", 3, "Log out", None), ("mail", 1, "Send mail", None))

    ALSO: dict[str, str] = {}       # more files a Ticket owns

    def setUp(self):
        """The two copies just after a Move and an unlock. Made once per class and process, then copied."""
        super().setUp()
        for k in [k for k in self.env if k in hubs.SESSION_VARS or k == "CLAUDE_PID"]:      # the tests' own Session isn't one of these copies'
            del self.env[k]
        self.env.update(self.ME, TEST_BEFORE_V32="1")        # the copies hold work on two Features, as v0.31 left them
        made = quick.scratch() / f"rejoin-{type(self).__name__}"
        if not made.exists():
            self.part()
            for d in ("proj", "far home/proj", *self.EXTRA):
                shutil.copytree(self.base / d, made / d, symlinks=True)
            return
        system.rmtree(self.repo)
        for d in ("proj", "far home/proj", *self.EXTRA):
            shutil.copytree(made / d, self.base / d, symlinks=True)

    EXTRA: tuple[str, ...] = ()
    ME: dict[str, str] = {}          # the Session that runs loom, where it matters which one

    def part(self):
        self.set_config("suite = []", 'suite = ["sh check.sh"]')
        (self.repo / "check.sh").write_text("test ! -f bad.txt\n")
        (self.repo / ".gitignore").write_text(".env\nnotes/\nnode_modules/\n")
        for f, n, title, dep in self.TICKETS:
            slug = title.lower().replace(" ", "_")
            self.ticket(f, n, title, owns=f"src/{slug}.py, tests/test_{slug}.py" + self.ALSO.get(f"{f}/{n:02d}", ""), **({"blocked": dep} if dep else {}))
        for f in dict.fromkeys(t[0] for t in self.TICKETS):
            self.loom("thread", f, "--approve")
        self.before_the_move()
        sh("git add -A && (git reset -q loose.txt 2>/dev/null; git commit -q --allow-empty -m plan)", self.repo)     # loose.txt parts uncommitted
        self.go()
        self.tty("spool", "--unlock", answers="y\n")
        for r in (self.repo, self.there):
            self.at(r, "rethread", "--resume")

    def before_the_move(self):
        pass

    def at(self, repo, *args, **kw):
        """loom in one of the two copies, with that computer's home."""
        with mock.patch.dict(self.env, **quick.home(self.far if self.far in [repo, *repo.parents] else self.base)):
            return self.loom(*args, cwd=repo, **kw)

    def wt_of(self, repo, tid) -> Path:
        return repo.with_name(repo.name + ".weave") / tid.replace("/", "-")

    def start(self, repo, tid, files):
        self.at(repo, "shuttle", tid)
        for rel, text in files.items():
            p = self.wt_of(repo, tid) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def leave(self, repo, tid):
        """The worker of a started Ticket stops halfway."""
        wt = self.wt_of(repo, tid)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("NOT DONE\nhalf way\n")
        self.at(repo, "collect", tid)

    def do(self, repo, tid, files):
        """One Ticket from start to bound."""
        self.start(repo, tid, files)
        wt = self.wt_of(repo, tid)
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("DONE\n\n## Summary\nDone.")
        self.at(repo, "collect", tid)
        self.at(repo, "inspect", tid)
        said = self.at(repo, "inspect", tid, "--review", "pass")
        self.assertIn("VERIFIED", said.replace("AWAITING_VERIFICATION", ""), said)
        self.at(repo, "bind", tid)

    def pause(self, *repos):
        for r in repos or (self.repo, self.there):
            self.at(r, "tie", "--reason", "rejoin")

    def rejoin(self, answers="", **kw):
        return self.go("--rejoin", answers=answers, **kw)

    def states(self, repo=None) -> dict:
        s = json.loads(((repo or self.repo) / ".orchestrator/STATE.json").read_text())
        return {i: t["state"] for i, t in s["tickets"].items()}

    def on(self, ref, path, repo=None):
        return sh(f"git show '{ref}:{path}'", repo or self.repo)


class JoinTests(RejoinCase):
    def before_the_move(self):
        (self.repo / "app.txt").write_text("one\ntwo\nthree\nfour\nfive\n")
        (self.repo / ".env").write_text(f"API_KEY={SECRET}0\nPORT=1\nHOST=a\n")

    def test_work_of_both_sides_ends_up_in_one_copy(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "here\n"})
        self.do(self.there, "auth/03", {"src/log_out.py": "there\n"})
        self.start(self.there, "mail/01", {"src/send_mail.py": "half\n"})
        sh("git add src && echo more >> src/send_mail.py && echo x > stray.txt", self.wt_of(self.there, "mail/01"))
        self.leave(self.there, "mail/01")
        sh("sed -i.b 's/one/ONE/' app.txt && rm app.txt.b && git commit -qam 'their own commit' && git branch idea && echo loose > loose.txt && git stash -qu", self.there)
        sh("echo uncommitted > theirs.txt", self.there)
        sh("sed -i.b 's/five/FIVE/' app.txt && rm app.txt.b && echo mine > mine.txt && mkdir -p node_modules && echo d > node_modules/dep", self.repo)
        (self.repo / ".env").write_text(f"API_KEY={SECRET}1\nPORT=1\nHOST=b\n")
        (self.there / ".env").write_text(f"API_KEY={SECRET}2\nPORT=1\nHOST=a\nNEW_ONE={SECRET}3\n")
        (self.there / "notes").mkdir()
        (self.there / "notes/only.md").write_text("only there")
        cfg = self.there / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text().replace('autonomy = "supervised"', 'autonomy = "autonomous"'))
        self.pause()
        before, theirs = tree(self.repo), tree(self.there)
        self.assertIn("--rejoin", self.loom("spool", "--to", "mini"))
        plan = self.loom("spool", "--to", "mini", "--rejoin")
        self.assertEqual((before, theirs), (tree(self.repo), tree(self.there)))
        for x in ("finished: auth/03", "not finished: mail/01", "notes/only.md", "autonomy", "by setting name: .env"):
            self.assertIn(x, plan)
        out = self.rejoin("i\nk\ni\n")
        for x in ("API_KEY (different)", "HOST (only", "NEW_ONE (only in the other copy)"):
            self.assertIn(x, out.replace("HOST (different)", "HOST (only"))

        self.assertEqual(self.states(), {"auth/01": "INTEGRATED", "auth/02": "READY", "auth/03": "INTEGRATED", "mail/01": "PAUSED"})
        self.assertEqual(self.on("weave/auth", "src/login_form.py"), "here\n")
        self.assertEqual(self.on("weave/auth", "src/log_out.py"), "there\n")
        self.assertIn("weave: integrate auth/03", sh("git log --format=%s weave/auth", self.repo))
        # the user's own work
        self.assertEqual(self.on("main", "app.txt"), "ONE\ntwo\nthree\nfour\nfive\n")
        self.assertEqual((self.repo / "app.txt").read_text(), "ONE\ntwo\nthree\nfour\nFIVE\n")
        self.assertEqual((self.repo / "mine.txt").read_text(), "mine\n")
        self.assertFalse((self.repo / "theirs.txt").exists())
        saved = [b.strip() for b in sh("git branch --list 'weave-saved/*' --format='%(refname:short)'", self.repo).split()]
        edits = next(b for b in saved if b.endswith("/edits/main-checkout"))
        self.assertEqual(self.on(edits, "theirs.txt"), "uncommitted\n")
        stash = next(b for b in saved if "/stash/" in b)
        self.assertEqual(self.on(stash + "^3", "loose.txt"), "loose\n")
        self.assertIn("idea", sh("git branch", self.repo))
        # an unfinished Ticket as it was: staged, edited and new files
        wt = self.wt_of(self.repo, "mail/01")
        self.assertEqual(sh("git status --porcelain -uall", wt), sh("git status --porcelain -uall", self.wt_of(self.there, "mail/01")))
        self.assertEqual((wt / "src/send_mail.py").read_text(), "half\nmore\n")
        self.assertEqual(Path(sh("git rev-parse --path-format=absolute --git-common-dir", wt).strip()), self.repo / ".git")
        # settings
        self.assertEqual((self.repo / ".env").read_text(), f"API_KEY={SECRET}2\nPORT=1\nHOST=b\nNEW_ONE={SECRET}3\n")
        self.assertIn('autonomy = "supervised"', (self.repo / ".orchestrator/config.toml").read_text())
        self.assertIn("notes/only.md", out)
        self.assertTrue((self.repo / "node_modules/dep").exists())
        # both logs, in order, nothing dropped
        lines = (self.repo / ".orchestrator/events.jsonl").read_text().splitlines()
        for side in (before["proj/.orchestrator/events.jsonl"], theirs["proj/.orchestrator/events.jsonl"]):
            it = iter(lines)
            self.assertTrue(all(x in it for x in side.decode().splitlines()))
        stamps = [json.loads(x)["ts"] for x in lines]
        self.assertEqual(stamps, sorted(stamps))
        # the other copy: only the lock is new
        after = tree(self.there)
        self.assertEqual({k for k in after if after[k] != theirs.get(k)} | set(theirs) - set(after), {"proj/.orchestrator/move.json"})
        self.assertTrue(self.locked(self.there))
        self.assertFalse(self.locked())
        self.assertIn("was joined into the copy on", self.at(self.there, "spool"))
        # nothing left over, the record used up, and weave goes on
        self.assertEqual([p.name for p in self.base.iterdir() if ".rejoin-" in p.name], [])
        self.assertFalse((self.repo / ".orchestrator/moves").exists())
        self.assertNotIn("refs/weave", sh("git for-each-ref", self.repo))
        self.assertEqual(sh("git fsck --connectivity-only --no-dangling", self.repo), "")
        self.assertIn("Paused", self.loom("pattern"))
        self.loom("rethread", "--resume")
        self.do(self.repo, "auth/02", {"src/session_cookie.py": "x\n"})
        self.assertIn("no Split record", self.go("--rejoin", ok=False))
        self.assertIn("once per Move", self.tty("spool", "--unlock", answers="n\n", cwd=self.there, home=self.far))

    def test_the_same_ticket_finished_twice_and_the_other_side_chosen(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "here\n"})
        self.do(self.repo, "auth/03", {"src/log_out.py": "mine\n"})
        self.do(self.there, "auth/01", {"src/login_form.py": "there\n"})
        self.do(self.there, "auth/02", {"src/session_cookie.py": "cookie\n"})
        self.pause()
        out = self.rejoin("d\ni\n")
        self.assertIn("Ticket auth/01", out)
        self.assertEqual(self.states(), {"auth/01": "INTEGRATED", "auth/02": "INTEGRATED", "auth/03": "INTEGRATED", "mail/01": "READY"})
        self.assertEqual(self.on("weave/auth", "src/login_form.py"), "there\n")
        self.assertEqual(self.on("weave/auth", "src/log_out.py"), "mine\n")
        self.assertEqual(self.on("weave/auth", "src/session_cookie.py"), "cookie\n")
        kept = sh("git branch --list 'weave-saved/*/kept/*' --format='%(refname:short)'", self.repo).split()
        self.assertEqual({self.on(b, "src/login_form.py") for b in kept}, {"here\n"})
        self.assertTrue(all(b in out for b in kept), out)

    def test_the_same_ticket_finished_twice_and_this_side_kept(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "here\n"})
        self.do(self.there, "auth/01", {"src/login_form.py": "there\n"})
        self.do(self.there, "auth/02", {"src/session_cookie.py": "cookie\n"})
        self.pause()
        self.rejoin("k\n")
        self.assertEqual(self.states(), {"auth/01": "INTEGRATED", "auth/02": "INTEGRATED", "auth/03": "READY", "mail/01": "READY"})
        self.assertEqual(self.on("weave/auth", "src/login_form.py"), "here\n")
        self.assertEqual(self.on("weave/auth", "src/session_cookie.py"), "cookie\n")
        saved = next(b for b in sh("git branch --list 'weave-saved/*' --format='%(refname:short)'", self.repo).split() if b.endswith("weave/auth"))
        self.assertEqual(self.on(saved, "src/login_form.py"), "there\n")

    def test_the_furthest_along_is_suggested_but_not_for_finished_against_cancelled(self):
        self.start(self.repo, "auth/03", {"src/log_out.py": "started\n"})
        self.leave(self.repo, "auth/03")
        self.do(self.there, "auth/03", {"src/log_out.py": "done\n"})
        self.do(self.repo, "mail/01", {"src/send_mail.py": "done\n"})
        self.at(self.there, "cut", "mail/01", "--reason", "not needed")
        self.pause()
        plan = self.loom("spool", "--to", "mini", "--rejoin")
        self.assertRegex(plan, r"auth/03 Log out .*suggested: the other copy")
        self.assertNotRegex(plan, r"mail/01 .*suggested")
        out = self.rejoin("\n\nk\n")
        self.assertIn("loom suggests nothing", out)
        self.assertEqual(self.states()["auth/03"], "INTEGRATED")
        self.assertEqual(self.states()["mail/01"], "INTEGRATED")
        edits = next(b for b in sh("git branch --list 'weave-saved/*' --format='%(refname:short)'", self.repo).split() if "kept-edits" in b)
        self.assertEqual(self.on(edits, "src/log_out.py"), "started\n")


class PlanFileTests(RejoinCase):
    def before_the_move(self):
        o = self.repo / ".orchestrator"
        (o / "features/auth/spec.md").write_text("# Auth\n\nOld.\n")
        (o / "features/mail/spec.md").write_text("# Mail\n\nOld.\n")
        (self.repo / "INDEX.md").write_text(index("APP", "App"))
        (self.repo / "DECISIONS.md").write_text("# Decisions\n\n" + entry("APP-01", "First") + entry("APP-02", "Second"))
        (self.repo / "loose.txt").write_text("a\n")
        sh("git add -A && git commit -qm base && echo b >> loose.txt", self.repo)

    def test_whole_files_and_decisions_are_the_users_choice(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            (r / ".orchestrator/features/auth/spec.md").write_text(f"# Auth\n\nNew {w}.\n" + (f"Use {SECRET}.\n" if w == "there" else ""))
            d = r / "DECISIONS.md"
            d.write_text(d.read_text().replace("First\n- Status: accepted\n- Date: 2026-12-04", f"First\n- Status: accepted\n- Date: 2026-12-{10 if w == 'here' else 11}")
                         .replace("Because.", f"Because {w}.", 1))
            sh("git add DECISIONS.md && git commit -qm decide", r)
            (r / "loose.txt").write_text(f"a\nb {w}\n")
        (self.there / ".orchestrator/features/mail/spec.md").write_text("# Mail\n\nOnly there.\n")
        (self.there / ".env").write_text(f"API_KEY={SECRET}\n")         # only that copy knows it is a secret
        d = self.there / "DECISIONS.md"
        d.write_text(d.read_text() + entry("APP-03", "Third"))
        sh("git commit -qam third", self.there)
        self.pause()
        plan = self.loom("spool", "--to", "mini", "--rejoin")
        self.assertRegex(plan, r"you choose: Decision APP-01 .*2026-12-10.*2026-12-11")
        out = self.rejoin("d\ni\nd\ni\n")
        self.assertIn("[redacted: API_KEY]", out)
        self.assertEqual((self.repo / ".env").read_text(), f"API_KEY={SECRET}\n")
        self.assertIn("wasn't committed when the copies parted", out)
        self.assertRegex(out, r"(?s)original.*-b\n.*\+b here.*original.*-b\n.*\+b there")
        self.assertIn("New there", (self.repo / ".orchestrator/features/auth/spec.md").read_text())
        self.assertIn("Only there", (self.repo / ".orchestrator/features/mail/spec.md").read_text())
        text = self.on("main", "DECISIONS.md")
        for x in ("Because there.", "APP-02 Second", "APP-03 Third"):
            self.assertEqual(text.count(x), 1, text)
        self.assertNotIn("Because here.", text)
        self.assertEqual((self.repo / "DECISIONS.md").read_text(), text)
        self.assertEqual((self.repo / "loose.txt").read_text(), "a\nb here\n")
        self.assertIn("APP-03", (self.repo / "INDEX.md").read_text())
        # auth's plan arrived as it was approved there? Its spec is one side's, whole, so both approvals hold
        self.assertNotIn("approve this plan again", out)

    def test_clashing_numbers_get_the_next_free_one(self):
        for r, w in ((self.repo, "Here"), (self.there, "There")):
            with mock.patch.object(self, "repo", r):
                self.ticket("auth", 4, f"{w} four")
                self.ticket("pay", 1, f"{w} pay")
            self.at(r, "thread", "auth", "--approve")
            d = r / "DECISIONS.md"
            d.write_text(d.read_text() + entry("APP-03", f"{w} third"))
            (r / f"{w}.md").write_text("Old APP-02, new APP-03.\n")
            sh("git add DECISIONS.md *.md && git commit -qm decide", r)
        with mock.patch.object(self, "repo", self.there):
            self.ticket("auth", 5, "After four", blocked="04")
        self.at(self.there, "thread", "auth", "--approve")
        self.at(self.there, "thread", "pay", "--approve")
        self.pause()
        out = self.rejoin("\n")
        for x in ("Ticket auth/04 → auth/06", "Feature pay → pay-2", "Decision APP-03 → APP-04"):
            self.assertIn(x, out)
        o = self.repo / ".orchestrator/features"
        self.assertTrue((o / "auth/issues/04-here_four.md").exists())
        six = (o / "auth/issues/06-there_four.md").read_text()
        self.assertTrue(six.startswith("# 06"), six[:40])
        self.assertRegex((o / "auth/issues/05-after_four.md").read_text(), r"Blocked by:\*\* 06")
        self.assertTrue((o / "pay/issues/01-here_pay.md").exists())
        self.assertTrue((o / "pay-2/issues/01-there_pay.md").exists())
        self.assertEqual(self.on("main", "Here.md"), "Old APP-02, new APP-03.\n")
        self.assertEqual(self.on("main", "There.md"), "Old APP-02, new APP-04.\n")
        self.assertRegex(self.on("main", "DECISIONS.md"), r"(?s)APP-03 Here third.*APP-04 There third")
        # only the other side's `pay` was approved, and `auth` is now a mix nobody has seen
        self.assertIn("approve this plan again, it now mixes both copies' work: auth", out)
        st = self.states()
        self.assertEqual({k: v for k, v in st.items() if k.startswith(("pay", "auth/0"))},
                         {"auth/01": "PLANNED", "auth/02": "PLANNED", "auth/03": "PLANNED", "auth/04": "PLANNED", "auth/05": "PLANNED", "auth/06": "PLANNED",
                          "pay/01": "PLANNED", "pay-2/01": "READY"})
        self.loom("thread", "auth", "--approve")
        self.assertEqual(self.states()["auth/06"], "READY")


class MisfitTests(RejoinCase):
    ALSO = {"auth/01": ", y.txt", "auth/02": ", same.txt", "auth/03": ", x.txt, same.txt"}

    def before_the_move(self):
        (self.repo / "check.sh").write_text("test ! -f bad.txt && ! { test -f x.txt && test -f y.txt; }\n")

    def test_misfits_and_their_dependents_go_to_rework_and_the_rest_arrives(self):
        self.do(self.repo, "auth/03", {"src/log_out.py": "mine\n", "x.txt": "x\n"})
        self.do(self.there, "auth/01", {"src/login_form.py": "there\n", "y.txt": "y\n"})      # breaks the suite only together with ours
        self.do(self.there, "auth/02", {"src/session_cookie.py": "cookie\n"})                    # builds on it
        self.do(self.there, "mail/01", {"src/send_mail.py": "mail\n"})
        self.pause()
        out = self.rejoin()
        self.assertEqual(self.states(), {"auth/01": "REWORK", "auth/02": "REWORK", "auth/03": "INTEGRATED", "mail/01": "INTEGRATED"})
        self.assertIn("back to REWORK: auth/01", out)
        self.assertIn("builds on auth/01", out)
        files = sh("git ls-tree -r --name-only weave/auth", self.repo).split()
        self.assertNotIn("y.txt", files)
        self.assertNotIn("src/session_cookie.py", files)
        self.assertIn("src/log_out.py", files)
        self.assertEqual(self.on("weave/auth-01", "src/login_form.py"), "there\n")
        note = max((self.repo / ".orchestrator").rglob("*integration-darn*.md"), key=lambda p: p.name)
        self.assertIn("doesn't fit", note.read_text())
        self.loom("rethread", "--resume")
        self.loom("shuttle", "auth/01")             # it can go on

    def test_a_conflict_is_a_misfit_and_an_own_commit_stays_on_its_branch(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            (r / "README.md").write_text(w + "\n")
            sh("git commit -qam 'own words'", r)
        self.do(self.repo, "auth/01", {"src/login_form.py": "x\n"})
        self.do(self.repo, "auth/02", {"src/session_cookie.py": "x\n", "same.txt": "here\n"})
        self.do(self.there, "auth/03", {"src/log_out.py": "x\n", "same.txt": "there\n"})
        self.pause()
        out = self.rejoin()
        self.assertRegex(out, r"back to REWORK: auth/03: it conflicts in same\.txt")
        self.assertRegex(out, r"your own commit that didn't fit.*own words.*README\.md")
        self.assertEqual(self.on("main", "README.md"), "here\n")
        self.assertEqual(self.states()["auth/03"], "REWORK")

    def test_a_suite_that_already_failed_does_not_count(self):
        for r in (self.repo, self.there):
            sh("echo b > bad.txt && git add bad.txt && git commit -qm bad", r)
            sh("git branch -f weave/auth main && git branch -f weave/mail main", r)
        self.start(self.there, "auth/03", {"src/log_out.py": "x\n"})
        wt = self.wt_of(self.there, "auth/03")
        sh("git add -A && git commit -qm work", wt)
        self.leave(self.there, "auth/03")
        self.pause()
        sh("git checkout -q --detach && git merge -q --no-ff -m 'my merge' weave/auth-03 && git branch -f weave/auth HEAD && git checkout -q main", self.there)
        sh("echo z > z.txt && git add z.txt && git commit -qm z && git branch -f weave/auth", self.repo)
        out = self.rejoin()
        self.assertIn("isn't counted against incoming work", out)
        self.assertEqual(self.on("weave/auth", "src/log_out.py"), "x\n")


KILL = """
import os, sys
real, n = os.rename, [int(os.environ.get("KILL_AT", 0))]
def rename(a, b, **kw):
    if n[0] and sys._getframe(1).f_code.co_name == "rename_all":
        n[0] -= 1
        if not n[0]:
            os._exit(9)
    return real(a, b, **kw)
os.rename = rename
"""


SAVE = """
import os
real, n = os.replace, [int(os.environ["KILL_AT"])]
def replace(a, b, **kw):
    if str(b).endswith("state.json"):
        n[0] -= 1
        if not n[0]:
            os._exit(9)
    return real(a, b, **kw)
os.replace = replace
"""


class BreakTests(RejoinCase):
    def dies(self, code, n, *args, answers=""):
        d = self.base / "site"
        d.mkdir(exist_ok=True)
        (d / "sitecustomize.py").write_text(code)
        return self.tty("spool", *args, answers=answers, ok=False, env={"PYTHONPATH": str(d), "KILL_AT": str(n)})

    def two(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "here\n"})
        self.do(self.there, "mail/01", {"src/send_mail.py": "there\n"})
        self.pause()

    def test_work_done_after_a_break_at_the_end_of_the_swap_stays(self):
        self.two()
        for n in (1, 2, 3):                # reading, building, swapping: the copy is still the old one, and in use
            self.dies(SAVE, n, "--to", "mini", "--rejoin", "--go")
            self.assertEqual(self.states()["mail/01"], "READY")
            self.loom("rethread", "--resume")
            self.pause(self.repo)
        self.dies(SAVE, 4, "--to", "mini", "--rejoin", "--go")
        self.assertEqual(self.states()["mail/01"], "INTEGRATED")      # it is in place, only the note about it is missing
        for args in (("rethread", "--resume"), ("shuttle", "auth/02"), ("spool", "--to", "mini", "--rejoin"), ("spool",)):
            said = self.loom(*args, ok=False)
            self.assertIn("Don't work here yet", said)
            self.assertIn("--to mini --rejoin --go", said)
        self.loom("pattern")
        (self.repo / "later.txt").write_text("later\n")
        sh("git add later.txt && git commit -qm later", self.repo)
        self.assertIn("run its command again", self.tty("spool", "--undo-rejoin", ok=False))
        self.assertIn("Tickets that came across: mail/01", self.rejoin())
        self.assertEqual(self.on("main", "later.txt"), "later\n")
        self.assertIn("work has been done since the Rejoin", self.tty("spool", "--undo-rejoin", answers="n\n"))

    def test_work_done_in_a_copy_that_was_half_in_place_is_set_aside(self):
        self.both()
        self.dies(KILL, 4, "--to", "mini", "--rejoin", "--go")          # the project is in place, its worktrees aren't
        (self.repo / "later.txt").write_text("later\n")
        sh("git add later.txt && git commit -qm later", self.repo)
        self.assertIn("Don't work here yet", self.loom("rethread", "--resume", ok=False))
        out = self.rejoin()
        self.assertIn("work was done in the joined copy after the last run broke off", out)
        aside = next(p for p in self.base.iterdir() if p.name.startswith("proj.rejoined-"))
        self.assertEqual(self.on("main", "later.txt", aside), "later\n")
        self.assertEqual(self.states()["mail/01"], "INTEGRATED")
        self.assertIn("half", (self.wt_of(self.repo, "auth/03") / "src/log_out.py").read_text())

    def test_what_was_done_there_before_the_lock_is_named(self):
        self.two()
        self.trouble("lock", "before")
        self.rejoin(ok=False)
        self.at(self.there, "rethread", "--resume")
        self.start(self.there, "auth/03", {"src/log_out.py": "later\n"})
        self.assertRegex(self.rejoin(ok=False), "Sessions may still be running: Ticket auth/03")
        self.assertFalse(self.locked(self.there))
        self.leave(self.there, "auth/03")
        out = self.rejoin()
        said = re.search("Don't delete the copy on mini.*", out)[0]
        self.assertIn("isn't in the joined copy: Ticket auth/03, branches, ", said)
        self.assertRegex(said, r"\d files? in the worktree auth-03")
        self.assertNotIn(".orchestrator", said)
        self.assertNotIn(f"rm -rf '{self.there}", out)
        self.assertTrue(self.locked(self.there))
        self.tty("spool", "--undo-rejoin", answers="y\n")             # and what it says to do brings the work
        self.tty("spool", "--unlock", answers="y\n", cwd=self.there, home=self.far)
        self.pause(self.there)
        self.assertNotIn("Don't delete", self.rejoin())
        self.assertEqual((self.wt_of(self.repo, "auth/03") / "src/log_out.py").read_text(), "later\n")

    def test_a_rejoin_after_a_broken_undo(self):
        self.both()
        self.rejoin()
        self.dies(KILL, 4, "--undo-rejoin", answers="y\n")
        self.assertFalse(self.wt_of(self.repo, "auth/03").exists())
        self.assertIn("--undo-rejoin", self.loom("rethread", "--resume", ok=False))
        self.assertIn("Don't work here yet", self.loom("spool", "--to", "mini", "--rejoin", ok=False))
        self.tty("spool", "--unlock", answers="y\n", cwd=self.there, home=self.far)
        self.assertIn("the undo that broke off is finished now", self.rejoin())
        self.assertIn("half", (self.wt_of(self.repo, "auth/03") / "src/log_out.py").read_text())
        self.assertTrue((self.repo / "node_modules/dep").exists())
        self.assertEqual(self.states()["mail/01"], "INTEGRATED")

    @unittest.skipIf(R.system.WINDOWS, "nobody can make a symlink there")
    def test_a_link_that_became_a_folder_between_two_runs(self):
        self.two()
        out = self.base / "outside"
        out.mkdir()
        (out / "f.txt").write_text("precious\n")
        for n in ("a", "b", "c"):
            os.symlink(out, self.there / n)
        (self.there / "d").mkdir()
        (self.there / "d/x.txt").write_text("x\n")
        (self.there / "e").mkdir()
        self.trouble("give", "after")
        self.rejoin(ok=False)
        for n in ("a", "b"):
            (self.there / n).unlink()
        (self.there / "a").mkdir()
        (self.there / "a/f.txt").write_text("from there\n")
        (self.there / "b").write_text("a file now\n")
        shutil.rmtree(self.there / "d")
        os.symlink(out, self.there / "d")
        (self.there / "e").rmdir()
        (self.there / "e").write_text("also a file\n")
        self.trouble("give", "after")
        self.rejoin(ok=False)
        mirror = next(p for p in self.base.iterdir() if ".rejoin-" in p.name) / "there"
        got = next(mirror.rglob("send_mail.py"), None) and next(p for p in mirror.rglob("a") if p.is_dir() and ".git" not in p.parts)
        self.assertEqual((got / "f.txt").read_text(), "from there\n")
        self.assertEqual([(got.parent / n).is_symlink() for n in "abcde"], [False, False, True, True, False])
        self.rejoin()
        self.assertEqual([p.name for p in out.iterdir()], ["f.txt"])
        self.assertEqual((out / "f.txt").read_text(), "precious\n")

    def test_only_gits_own_index_may_change_meanwhile(self):
        was = {"files": {k: ["f", 1, 2, 3, "", ""] for k in ("0/index", "0/docs/index", "0/.git/index", "1/w/.git")}}
        self.assertEqual(sorted(R.plain(was)), ["0/docs/index", "0/index", "1/w/.git"])

    def both(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "here\n"})
        self.start(self.repo, "auth/03", {"src/log_out.py": "half\n"})
        self.leave(self.repo, "auth/03")
        self.do(self.there, "mail/01", {"src/send_mail.py": "there\n"})
        (self.repo / "node_modules").mkdir()
        (self.repo / "node_modules/dep").write_text("d")
        self.pause()

    def usable(self, before, theirs):
        self.assertEqual(before, tree(self.repo))
        self.assertEqual(theirs, tree(self.there))
        self.assertIn("auth/03", self.loom("pattern"))
        self.assertIn("half", (self.wt_of(self.repo, "auth/03") / "src/log_out.py").read_text())
        sh("git status", self.wt_of(self.repo, "auth/03"))

    def killed(self, n, *args, answers=""):
        """Run it, and let the process die just before its nth rename."""
        d = self.base / "site"
        d.mkdir(exist_ok=True)
        (d / "sitecustomize.py").write_text(KILL)
        out = self.tty("spool", *args, answers=answers, ok=False, env={"PYTHONPATH": str(d), "KILL_AT": str(n)})
        self.assertNotIn("Traceback", out)
        self.assertIn("If this breaks off", out)
        if not (self.repo / ".git").exists():       # the project folder is away, so loom can't be run there
            work = next(p for p in self.base.iterdir() if ".rejoin-" in p.name)
            self.assertRegex(out, rf"rejoin\.py['\"]? {re.escape(system.quote(work))}")       # quoted when weave's own path needs it
            sh(f"'{sys.executable}' '{LOOM.with_name('rejoin.py')}' '{work}' 2>&1 || true", self.base)

    def test_a_break_while_reading_and_a_second_run(self):
        self.both()
        self.loom("pattern")
        before, theirs = tree(self.repo), tree(self.there)
        for op, how in (("look", "before"), ("probe", "after"), ("survey", "before"), ("give", "before"), ("give", "half"), ("give", "after"), ("survey", "after")):
            with self.subTest(op=op, how=how):
                self.trouble(op, how)
                out = self.rejoin(ok=False)
                self.assertNotIn("Traceback", out)
                self.assertFalse(self.plan_file.exists(), out)
                self.usable(before, theirs)
        self.rejoin()
        self.assertEqual(self.states()["mail/01"], "INTEGRATED")

    def test_a_break_at_each_rename_and_before_the_lock(self):
        self.both()
        self.loom("pattern")
        before, theirs = tree(self.repo), tree(self.there)
        for n in range(1, 6):       # two folders away, two in place, node_modules
            with self.subTest(rename=n):
                self.killed(n, "--to", "mini", "--rejoin", "--go")
                if n < 4:
                    self.usable(before, theirs)
        self.trouble("lock", "before")
        out = self.rejoin(ok=False)
        self.assertIn("in place, but the copy on mini isn't locked yet", out)
        self.assertEqual(theirs, tree(self.there))
        self.assertIn("run its command again", self.tty("spool", "--undo-rejoin", answers="y\n", ok=False))
        self.trouble("lock", "after")
        self.rejoin(ok=False)
        out = self.rejoin()
        self.assertIn("Tickets that came across: mail/01", out)
        self.assertEqual(self.states(), {"auth/01": "INTEGRATED", "auth/02": "READY", "auth/03": "PAUSED", "mail/01": "INTEGRATED"})
        self.assertTrue(self.locked(self.there))
        self.assertTrue((self.repo / "node_modules/dep").exists())
        self.assertIn("half", (self.wt_of(self.repo, "auth/03") / "src/log_out.py").read_text())

    def test_undo_and_a_break_at_each_of_its_renames(self):
        self.both()
        self.loom("pattern")
        before = tree(self.repo)
        self.rejoin()
        for n in range(1, 6):
            with self.subTest(undo=n):
                self.killed(n, "--undo-rejoin", answers="y\n")
        self.assertNotIn("work has been done", self.tty("spool", "--undo-rejoin", answers="\n"))
        self.assertEqual(before, tree(self.repo))
        self.assertTrue((self.repo / "node_modules/dep").exists())
        self.assertIn("half", (self.wt_of(self.repo, "auth/03") / "src/log_out.py").read_text())
        sh("git status", self.wt_of(self.repo, "auth/03"))
        self.assertTrue(self.locked(self.there))
        self.assertEqual([p.name for p in self.base.iterdir() if ".rejoin-" in p.name], [])

    def test_undo_after_new_work_warns_and_sets_it_aside_and_a_rejoin_can_run_again(self):
        self.both()
        self.loom("pattern")
        before = tree(self.repo)
        self.rejoin()
        self.loom("rethread", "--resume")
        self.do(self.repo, "auth/02", {"src/session_cookie.py": "new\n"})
        out = self.tty("spool", "--undo-rejoin", answers="\n")
        self.assertIn("work has been done since the Rejoin", out)
        self.assertIn("nothing was changed", out)
        self.assertEqual(self.states()["auth/02"], "INTEGRATED")
        self.tty("spool", "--undo-rejoin", answers="y\n")
        self.assertEqual(before, tree(self.repo))
        aside = next(p for p in self.base.iterdir() if p.name.startswith("proj.rejoined-"))
        self.assertEqual(self.on("weave/auth", "src/session_cookie.py", aside), "new\n")
        self.assertIn("no Rejoin to undo", self.tty("spool", "--undo-rejoin", ok=False))
        self.assertIn("auth/03", sh("git worktree list", self.repo).replace("auth-03", "auth/03"))
        self.tty("spool", "--unlock", answers="y\n", cwd=self.there, home=self.far)
        self.rejoin()
        self.assertEqual(self.states()["mail/01"], "INTEGRATED")

    def test_what_stops_a_rejoin(self):
        log = self.there / ".orchestrator/events.jsonl"
        text = log.read_text()
        n = F.load(str(next((self.there / ".orchestrator/moves").glob("*.json"))))["events"]
        log.write_text("".join(text.splitlines(keepends=True)[:n]))          # as it was when the copies parted
        self.assertIn("the copy on mini hasn't changed since the two parted", self.loom("spool", "--to", "mini", "--rejoin", ok=False))
        log.write_text(text)
        self.both()
        self.at(self.there, "rethread", "--resume")
        theirs, before = tree(self.there), tree(self.repo)
        self.assertIn("weave isn't paused on mini: type /weave-pause there", self.loom("spool", "--to", "mini", "--rejoin"))
        self.assertIn("weave isn't paused on mini", self.rejoin(ok=False))
        self.assertEqual((before, theirs), (tree(self.repo), tree(self.there)))
        self.assertEqual([p.name for p in self.base.iterdir() if ".rejoin-" in p.name], [])
        self.loom("rethread", "--resume")
        self.assertIn("weave isn't paused here", self.rejoin(ok=False))
        self.pause()
        for x in (["--rejoin", "--go"], ["--undo-rejoin"]):
            self.assertIn("in your own terminal", self.loom("spool", "--to", "mini", *x, ok=False))
        self.assertIn("takes no other choices", self.loom("spool", "--to", "mini", "--rejoin", "--in-place", ok=False))
        shutil.rmtree(self.there / ".orchestrator/moves")
        self.assertIn("no Split record of one Move", self.rejoin(ok=False))
        self.assertNotIn("--rejoin", self.loom("spool", "--to", "mini"))


class DirtySuiteTests(RejoinCase):
    """The suite rewrites a tracked file and leaves a new one, and an incoming Ticket changes the same file."""
    TICKETS = (("auth", 2, "A two", None), ("auth", 3, "A three", None), ("auth", 4, "A four", None), ("mail", 1, "Send mail", None))
    ALSO = {"auth/03": ", x.txt", "auth/04": ", gen.txt, out.txt"}

    def before_the_move(self):
        (self.repo / "gen.txt").write_text("v0\n")
        (self.repo / "check.sh").write_text("echo ran >> gen.txt; echo ran > out.txt; ! { test -f x.txt && test -f y.txt; }\n")

    def joined(self, name, text):
        self.do(self.repo, "auth/03", {"src/a_three.py": "h\n", "x.txt": "x\n"})
        self.do(self.there, "auth/02", {"src/a_two.py": "t\n"})
        w = next(self.there.parent.rglob("auth--integration/.git")).parent
        sh("git checkout -q . && rm -f out.txt", w)
        self.do(self.there, "auth/04", {"src/a_four.py": "t\n", name: text})
        sh("git checkout -q . && echo y > y.txt && git add y.txt && git commit -qm 'my own y'", w)      # breaks the suite with x.txt
        self.pause()
        out = self.rejoin()
        self.assertIn("testing one Ticket at a time", out)
        on = re.search(r"your own commit that didn't fit: (\w+) .*my own y.*It is on (weave-saved/\S+)", out)
        sh(f"git merge-base --is-ancestor {on[1]} {on[2]}", self.repo)
        self.assertEqual([self.states()[f"auth/0{n}"] for n in (2, 3, 4)], ["INTEGRATED"] * 3)
        self.assertEqual([self.on("weave/auth", f) for f in ("src/a_two.py", "src/a_three.py", "src/a_four.py", name)], ["t\n", "h\n", "t\n", text])

    def test_a_tracked_file_the_suite_changed(self):
        self.joined("gen.txt", "v1\n")

    def test_a_new_file_the_suite_left(self):
        self.joined("out.txt", "mine\n")

    def test_a_pick_git_refuses_is_an_error(self):
        sh("echo z > z.txt && git add z.txt && git commit -qm z", self.repo)
        sh("echo w > w.txt && git add w.txt && git commit -qm w", self.there)
        self.pause()
        before = tree(self.repo)
        bad = "import subprocess\nreal = subprocess.run\ndef run(cmd, *a, **kw):\n    if 'cherry-pick' in cmd: cmd = ['git', 'no-such-command']\n    return real(cmd, *a, **kw)\nsubprocess.run = run\n"
        d = self.base / "site"
        d.mkdir()
        (d / "sitecustomize.py").write_text(bad)
        self.assertRegex(self.rejoin(ok=False, env={"PYTHONPATH": str(d)}), "git couldn't replay commit")
        self.assertEqual({k: v for k, v in before.items() if "STATE" not in k}, {k: v for k, v in tree(self.repo).items() if "STATE" not in k})


class DependTests(RejoinCase):
    ALSO = {"auth/01": ", same.txt", "auth/02": ", same.txt"}

    def test_a_misfits_dependents_finished_here_go_back_too(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "h\n"})
        self.do(self.repo, "auth/02", {"src/session_cookie.py": "h\n", "same.txt": "h\n"})
        self.do(self.repo, "auth/03", {"src/log_out.py": "h\n"})
        self.do(self.there, "auth/01", {"src/login_form.py": "t\n", "same.txt": "t\n"})
        self.pause()
        out = self.rejoin("i\n")
        self.assertEqual(self.states(), {"auth/01": "REWORK", "auth/02": "REWORK", "auth/03": "INTEGRATED", "mail/01": "READY"})
        self.assertRegex(out, "back to REWORK: auth/02: it builds on auth/01")
        files = sh("git ls-tree -r --name-only weave/auth", self.repo).split()
        self.assertIn("src/log_out.py", files)
        self.assertEqual({"same.txt", "src/login_form.py", "src/session_cookie.py"} & set(files), set())
        self.assertEqual(self.on("weave/auth-02", "same.txt"), "h\n")

    def test_a_dependent_goes_back_when_the_chosen_version_isnt_finished(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "h\n"})
        self.do(self.repo, "auth/02", {"src/session_cookie.py": "h\n"})
        self.start(self.there, "auth/01", {"src/login_form.py": "half\n"})
        self.leave(self.there, "auth/01")
        self.pause()
        self.rejoin("i\n")
        self.assertEqual([self.states()[f"auth/0{n}"] for n in (1, 2)], ["PAUSED", "REWORK"])
        self.assertNotIn("src/session_cookie.py", sh("git ls-tree -r --name-only weave/auth", self.repo).split())

    def test_a_version_not_chosen_that_is_on_main_is_named(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "h\n"})
        self.do(self.there, "auth/01", {"src/login_form.py": "t\n"})
        sh("git merge -q --no-ff weave/auth -m land", self.there)
        self.pause()
        out = self.rejoin("k\n")
        self.assertEqual(self.on("main", "src/login_form.py"), "t\n")
        self.assertEqual(self.on("weave/auth", "src/login_form.py"), "h\n")
        self.assertRegex(out, r"check main: it has the version of auth/01 finished in the other copy")


class GivenUpTests(RejoinCase):
    """A Ticket finished here, and the user takes the other copy's version, which isn't finished: this copy's leaves the Feature branch."""

    def gone(self, there, pushed=False, state="CANCELLED"):
        self.do(self.repo, "auth/01", {"src/login_form.py": "h\n"})
        self.do(self.repo, "auth/03", {"src/log_out.py": "h\n"})
        if pushed:
            sh("git init -q --bare ../o.git && git remote add origin ../o.git && git push -q origin weave/auth", self.repo)
        tip = sh("git rev-parse weave/auth", self.repo).strip()
        there()
        self.pause()
        out = self.rejoin("i\n")
        self.assertEqual([self.states()[f"auth/0{n}"] for n in (1, 3)], [state, "INTEGRATED"])
        files = sh("git ls-tree -r --name-only weave/auth", self.repo).split()
        self.assertNotIn("src/login_form.py", files)
        self.assertIn("src/log_out.py", files)
        w = next(self.repo.parent.glob("proj.weave/auth--integration"))
        self.assertFalse((w / "src/login_form.py").exists())
        self.assertNotIn("merged there with other work", out)
        self.assertEqual("take back weave: integrate auth/01" in sh("git log --format=%s weave/auth", self.repo), pushed)
        self.assertEqual(sh(f"git merge-base --is-ancestor {tip} weave/auth && echo yes || true", self.repo).strip(), "yes" if pushed else "")
        self.assertIn("weave-saved/", sh(f"git branch --contains {tip}", self.repo) if not pushed else "weave-saved/")
        return out

    def before_the_move(self):
        sh("git add -A && git commit -qm plan && git branch weave/auth", self.repo)       # it is there when the copies part

    def cut(self):
        self.at(self.there, "cut", "auth/01", "--reason", "not needed")

    def half(self):
        self.start(self.there, "auth/01", {"src/login_form.py": "half\n"})
        self.leave(self.there, "auth/01")

    def test_cancelled_there(self):
        self.gone(self.cut)

    def test_cancelled_there_and_pushed_here(self):
        self.gone(self.cut, pushed=True)

    def test_unfinished_there(self):
        self.gone(self.half, state="PAUSED")

    def test_unfinished_there_and_pushed_here(self):
        self.gone(self.half, pushed=True, state="PAUSED")

    def test_the_feature_branch_is_missing_there(self):
        def there():
            self.cut()
            for w in self.there.parent.glob("proj.weave/auth--integration"):
                sh(f"git worktree remove --force '{w}'", self.there)
            sh("git update-ref -d refs/heads/weave/auth", self.there)
            self.assertEqual(sh("git for-each-ref refs/heads/weave/auth", self.there), "")
        self.gone(there)

    def test_unfinished_work_begun_on_it_is_named(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "h\n"})
        self.start(self.repo, "auth/02", {"src/session_cookie.py": "half\n"})
        self.leave(self.repo, "auth/02")
        self.cut()
        self.pause()
        out = self.rejoin("i\n")
        self.assertRegex(out, "auth/02: begun after this copy's version of auth/01 was finished")


class EnvGoneTests(RejoinCase):
    def before_the_move(self):
        (self.repo / ".env").write_text("PORT=1\n")

    def test_settings_deleted_here_and_changed_there(self):
        self.do(self.there, "mail/01", {"src/send_mail.py": "t\n"})
        self.do(self.repo, "auth/01", {"src/login_form.py": "h\n"})
        (self.repo / ".env").unlink()
        (self.there / ".env").write_text(f"PORT=2\nAPI_KEY={SECRET}\n")
        self.pause()
        self.rejoin("i\ni\ni\n")
        self.assertIn(f"API_KEY={SECRET}", (self.repo / ".env").read_text())
        self.assertMode(self.repo / ".env", 0o600)


class GitHubTests(RejoinCase):
    def test_this_copys_own_commit_that_conflicts_with_pushed_work(self):
        (self.there / "README.md").write_text("there\n")
        sh("git commit -qam 'their words' && git push -q origin main", self.there)
        (self.repo / "README.md").write_text("here\n")
        sh("git commit -qam 'my own words'", self.repo)
        mine = sh("git rev-parse main", self.repo).strip()
        self.pause()
        out = self.rejoin()
        self.assertEqual(self.on("main", "README.md"), "there\n")
        b = sh(f"git branch --contains {mine} --format='%(refname:short)'", self.repo).split()
        self.assertEqual(len(b), 1)
        self.assertRegex(out, rf"my own words.*It is on {b[0]}")

    EXTRA = ("origin.git",)

    def before_the_move(self):
        sh("git add -A && git commit -qm plan && git init -q --bare ../origin.git && git remote add origin ../origin.git && git push -q -u origin main", self.repo)

    def part(self):
        super().part()
        for r in (self.repo, self.there):
            sh(f"git remote set-url origin '{self.base}/origin.git'", r)

    def setUp(self):
        super().setUp()
        for r in (self.repo, self.there):
            sh(f"git remote set-url origin '{self.base}/origin.git'", r)

    def test_pushed_work_is_taken_as_it_is_and_nothing_is_pushed(self):
        self.do(self.there, "mail/01", {"src/send_mail.py": "there\n"})
        self.do(self.there, "auth/03", {"src/log_out.py": "there\n"})
        sh("echo t > t.txt && git add t.txt && git commit -qm theirs && git push -q origin main weave/mail weave/auth", self.there)
        self.do(self.repo, "auth/01", {"src/login_form.py": "here\n"})
        sh("echo m > m.txt && git add m.txt && git commit -qm mine", self.repo)
        self.pause()
        refs = sh("git for-each-ref", self.base / "origin.git")
        self.rejoin()
        self.assertEqual(refs, sh("git for-each-ref", self.base / "origin.git"))
        for b in ("main", "weave/mail", "weave/auth"):
            sh(f"git merge-base --is-ancestor origin/{b} {b}", self.repo)
        self.assertEqual(sh("git log --format=%s -2 main", self.repo), "mine\ntheirs\n")
        self.assertEqual(sh("git rev-parse weave/mail", self.repo), sh("git rev-parse weave/mail", self.there))
        log = sh("git log --format=%s weave/auth", self.repo)
        self.assertEqual([log.count(f"weave: integrate auth/0{n}") for n in (1, 3)], [1, 1])
        self.assertEqual(self.states()["auth/01"], "INTEGRATED")
        self.assertEqual(sh("git status --porcelain", self.repo).replace(" M .orchestrator/events.jsonl\n", "").count("txt"), 0)
        # the joined copy goes on as a normal one: it can move
        (self.repo / "check.sh").touch()
        self.go("--set-aside")
        self.assertTrue(self.locked())

    def test_a_ticket_not_chosen_is_taken_back_when_github_has_it(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            self.do(r, "auth/01", {"src/login_form.py": w + "\n"})
        sh("git push -q origin weave/auth", self.repo)
        self.do(self.there, "auth/02", {"src/session_cookie.py": "there\n"})
        self.pause()
        self.rejoin("i\n")
        self.assertEqual(self.on("weave/auth", "src/login_form.py"), "there\n")
        self.assertEqual(self.on("weave/auth", "src/session_cookie.py"), "there\n")
        sh("git merge-base --is-ancestor origin/weave/auth weave/auth", self.repo)
        self.assertIn("weave: take back weave: integrate auth/01", sh("git log --format=%s weave/auth", self.repo))

    def test_a_ticket_not_chosen_that_the_other_copy_pushed(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            self.do(r, "auth/01", {"src/login_form.py": w + "\n"})
        sh("git push -q origin weave/auth", self.there)
        self.pause()
        self.rejoin("k\n")
        self.assertEqual(self.on("weave/auth", "src/login_form.py"), "here\n")
        sh("git merge-base --is-ancestor origin/weave/auth weave/auth", self.repo)

    def versions(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            sh(f"git checkout -q -b topic && echo {w} > topic.txt && git add topic.txt && git commit -qm 'topic {w}' && git push -qf origin topic && git checkout -q main", r)
        self.pause()

    def test_two_pushed_versions_of_one_branch(self):
        self.versions()
        out = self.rejoin("i\n")
        self.assertIn("Branch topic, pushed in two versions", out)
        self.assertEqual(sh("git rev-parse topic", self.repo), sh("git rev-parse topic", self.there))
        kept = sh("git branch --list 'weave-saved/*/kept/topic' --format='%(refname:short)'", self.repo).strip()
        self.assertEqual(self.on(kept, "topic.txt"), "here\n")

    def test_this_copys_pushed_version_can_stay(self):
        self.versions()
        was = sh("git rev-parse topic", self.repo)
        self.rejoin("\n")
        self.assertEqual(sh("git rev-parse topic", self.repo), was)
        saved = next(b for b in sh("git branch --list 'weave-saved/*' --format='%(refname:short)'", self.repo).split() if b.endswith("/topic"))
        self.assertEqual(self.on(saved, "topic.txt"), "there\n")

    def test_no_network_asks_and_no_is_the_default(self):
        self.do(self.there, "mail/01", {"src/send_mail.py": "there\n"})
        sh("echo m > m.txt && git add m.txt && git commit -qm mine", self.repo)
        self.pause()
        (self.base / "origin.git").rename(self.base / "gone.git")
        self.assertIn("couldn't fetch", self.rejoin("\n", ok=False))
        self.rejoin("y\n")
        self.assertEqual(self.states()["mail/01"], "INTEGRATED")


class NoSuiteTests(RejoinCase):
    """A repo whose suite nobody set: an incoming Ticket's own Verify commands are run instead."""
    ALSO = {"auth/01": ", x.txt", "auth/03": ", y.txt"}

    def part(self):
        with mock.patch.object(self, "set_config"):
            super().part()

    def before_the_move(self):
        o = self.repo / ".orchestrator/features/auth/issues"
        p = next(o.glob("03-*"))
        p.write_text(p.read_text().replace("test -f src/log_out.py", "test -f src/log_out.py && ! test -f x.txt"))
        (self.repo / "docs/adr").mkdir(parents=True)
        (self.repo / "docs/adr/0001-first.md").write_text("# First\n\n**Status:** accepted (2026-02-03)\n")
        (self.repo / "INDEX.md").write_text(index("ADR", "App"))

    def test_its_own_checks_find_the_misfit(self):
        self.do(self.repo, "auth/01", {"src/login_form.py": "x\n", "x.txt": "x\n"})
        self.do(self.there, "auth/03", {"src/log_out.py": "x\n"})
        self.pause()
        self.assertIn("back to REWORK: auth/03", self.rejoin())

    def test_a_clash_of_adr_files(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            (r / f"docs/adr/0002-{w}.md").write_text(f"# 2. Two {w}\n\n**Status:** accepted (2026-02-04)\n")
            (r / f"{w}.md").write_text(f"See ADR-0002 and [it](docs/adr/0002-{w}.md), after ADR-0001.\n")
            sh("git add -A docs *.md && git commit -qm adr", r)
        self.pause()
        out = self.rejoin("\n")
        self.assertIn("Decision ADR-0002 → ADR-0003", out)
        self.assertEqual(sorted(p.name for p in (self.repo / "docs/adr").glob("0*")), ["0001-first.md", "0002-here.md", "0003-there.md"])
        self.assertTrue(self.on("main", "docs/adr/0003-there.md").startswith("# 3. Two there"))
        self.assertEqual(self.on("main", "there.md"), "See ADR-0003 and [it](docs/adr/0003-there.md), after ADR-0001.\n")

    def test_a_worktree_in_the_middle_of_a_merge_and_a_locked_kept_copy(self):
        self.start(self.there, "auth/03", {"src/log_out.py": "mine\n"})
        wt = self.wt_of(self.there, "auth/03")
        sh("git add -A && git commit -qm work && git checkout -qb side HEAD~1 && mkdir -p src && echo side > src/log_out.py && git add -A && git commit -qm side "
           "&& git checkout -q weave/auth-03 && (git merge side || true)", wt)
        self.leave(self.there, "auth/03")
        self.start(self.repo, "mail/01", {"src/send_mail.py": "x\n"})
        self.leave(self.repo, "mail/01")
        self.pause()
        m = self.repo / ".orchestrator/move.json"
        m.write_text(json.dumps(dict(json.loads(m.read_text()), locked=True)))
        self.assertIn("comes across, not finished: auth/03", self.loom("spool", "--to", "mini", "--rejoin"))
        self.rejoin()
        mine = self.wt_of(self.repo, "auth/03")
        self.assertIn("UU src/log_out.py", sh("git status --porcelain", wt).replace("AA ", "UU "))
        self.assertEqual(sh("git status --porcelain", mine), sh("git status --porcelain", wt))
        self.assertIn("still merging", sh("git status", mine).replace("unmerged paths", "still merging"))
        self.assertFalse(self.locked())


class SubmoduleTests(RejoinCase):
    def before_the_move(self):
        sh("git init -q -b main ../lib && cd ../lib && git config user.email t@t && git config user.name t && echo l > l.txt && git add . && git commit -qm lib", self.repo)
        sh("git -c protocol.file.allow=always submodule -q add ../lib lib", self.repo)

    def test_a_changed_submodule_is_named_and_large_files_come_along(self):
        (self.there / "lib/l.txt").write_text("changed there\n")
        blob = self.there / ".git/lfs/objects/ab/cd/abcd"
        blob.parent.mkdir(parents=True)
        blob.write_text("large")
        self.do(self.there, "mail/01", {"src/send_mail.py": "there\n"})
        sh("echo m > m.txt && git add m.txt && git commit -qm mine", self.repo)
        self.pause()
        self.assertIn("the submodule lib was changed there", self.rejoin())
        self.assertEqual((self.repo / ".git/lfs/objects/ab/cd/abcd").read_text(), "large")
        self.assertEqual((self.repo / "lib/l.txt").read_text(), "l\n")
        self.assertEqual(sh("git submodule status", self.repo).split()[1], "lib")


class FiledTests(RejoinCase):
    """Finished Features file their Tickets in the Area they belong to (ADR-0029)."""
    TICKETS = (("auth", 1, "Login form", None), ("mail", 1, "Send mail", None), ("mail", 2, "Read mail", None))

    def before_the_move(self):
        (self.repo / "INDEX.md").write_text(index("APP", "App"))
        sh("git add -A && git commit -qm areas", self.repo)

    def test_filed_tickets_are_tickets(self):
        self.do(self.there, "auth/01", {"src/login_form.py": "there\n"})       # the whole Feature, filed there
        self.do(self.repo, "mail/01", {"src/send_mail.py": "here\n"})
        self.do(self.there, "mail/02", {"src/read_mail.py": "there\n"})        # together they finish it
        self.assertIn("tickets/auth-01-login_form.md", sh("git ls-tree -r --name-only weave/auth", self.there))
        self.pause()
        self.rejoin()
        self.assertEqual(set(self.states().values()), {"INTEGRATED"})
        self.assertIn("tickets/auth-01-login_form.md", sh("git ls-tree -r --name-only weave/auth", self.repo))
        files = sh("git ls-tree -r --name-only weave/mail", self.repo)
        for x in ("tickets/mail-01-send_mail.md", "tickets/mail-02-read_mail.md", "src/send_mail.py", "src/read_mail.py"):
            self.assertIn(x, files)

    def test_one_filed_on_both_sides(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            self.do(r, "auth/01", {"src/login_form.py": w + "\n"})
            sh("git merge -q weave/auth -m land", r)
            self.at(r, "pattern")
        self.pause()
        self.rejoin("i\n")
        self.assertEqual(self.states()["auth/01"], "INTEGRATED")
        self.assertEqual(self.on("weave/auth", "src/login_form.py"), "there\n")


class HubRejoin(RejoinCase):
    """A Hub `proj` with the repos `api` and `web`."""
    RECORDS = True

    def part(self):
        (self.repo / ".gitignore").write_text("/api/\n/web/\n")
        for name in ("api", "web"):
            (self.repo / name).mkdir()
            sh(f"git init -q -b main && git config user.email t@t && git config user.name t && echo {name} > README.md && git add . && git commit -qm init", self.repo / name)
        if self.RECORDS:
            self.set_config("[git]", '[workspace]\nrepos = { "api" = "api", "web" = "web" }\nrecords = "own"\n\n[git]')
        else:
            quick.one_record(self.repo, api="api", web="web")
        self.loom("warp")
        self.plan_hub()
        for r in (self.repo / "api", self.repo / "web", self.repo):
            sh("git add -A && git commit -q --allow-empty -m weave", r)
        self.go()
        self.tty("spool", "--unlock", answers="y\n")
        for r in (self.repo, self.there):
            self.at(r, "rethread", "--resume")

    def add(self, where, feature, num, title, owns, blocked="None (can start immediately)"):
        with mock.patch.object(self, "repo", where):
            self.ticket(feature, num, title, blocked=blocked, owns=owns, verify=f"test -f src/{Path(owns).name}")

    def wt_in(self, repo, child, tid):
        return repo / f"{child}.weave" / tid.replace("/", "-")


class HubTests(HubRejoin):
    def plan_hub(self):
        for c in ("api", "web"):
            for n in (1, 2):
                self.add(self.repo / c, "auth", n, f"{c} part {n}", f"src/{n}.txt")
            self.loom("thread", "auth", "--approve", cwd=self.repo / c)
        self.loom("braid", "launch", "--title", "Launch it", "--part", "api=auth")
        self.loom("braid", "later", "--title", "Later", "--part", "web=auth")

    def test_a_whole_hub_joins_record_by_record(self):
        self.do(self.repo / "api", "auth/01", {"src/1.txt": "here\n"})
        self.do(self.there / "api", "auth/02", {"src/2.txt": "there\n"})
        self.do(self.there / "web", "auth/01", {"src/1.txt": "there\n"})
        self.add(self.repo / "api", "pay", 1, "Pay here", "src/p.txt")
        self.add(self.there / "api", "pay", 1, "Pay there", "src/p.txt")
        self.at(self.repo, "braid", "launch", "--title", "Launch it here")
        self.at(self.there, "braid", "launch", "--title", "Launch it there")
        self.at(self.repo, "braid", "money", "--title", "Money here", "--part", "api=pay")
        self.at(self.there, "braid", "money", "--title", "Money there", "--part", "api=pay")
        self.at(self.there, "braid", "later", "--title", "Later there")
        self.pause()
        before, theirs = tree(self.repo), tree(self.there)
        out = self.rejoin("i\n\n")
        for x in ("Feature pay → pay-2 in api", "Hub task money → money-2", "tasks/launch.md"):
            self.assertIn(x, out)
        self.assertEqual({c: self.states(self.repo / c) for c in ("api", "web")},
                         {"api": {"auth/01": "INTEGRATED", "auth/02": "INTEGRATED", "pay/01": "PLANNED", "pay-2/01": "PLANNED"},
                          "web": {"auth/01": "INTEGRATED", "auth/02": "READY"}})
        self.assertEqual([self.on("weave/auth", f"src/{n}.txt", self.repo / "api") for n in (1, 2)], ["here\n", "there\n"])
        self.assertEqual(self.on("weave/auth", "src/1.txt", self.repo / "web"), "there\n")
        t = {p.stem: p.read_text() for p in (self.repo / ".orchestrator/tasks").glob("*.md")}
        self.assertIn("Launch it there", t["launch"])
        self.assertIn("Later there", t["later"])
        self.assertIn("Money here", t["money"])
        self.assertRegex(t["money-2"], r"api.*pay-2")
        self.assertIn("Money there", self.loom("braid"))
        for c in ("api/", "web/", ""):       # each log joins only its own
            lines = (self.repo / c / ".orchestrator/events.jsonl").read_text().splitlines()
            have = [x[f"proj/{c}.orchestrator/events.jsonl"].decode().splitlines() for x in (before, theirs)]
            both = [x for x in have[0] if x in have[1]]
            self.assertGreaterEqual(len(lines), len(have[0]) + len(have[1]) - len(both))
        self.tty("spool", "--undo-rejoin", answers="y\n")
        self.assertEqual(before.keys(), tree(self.repo).keys())

    def test_only_one_side_changed_its_layout_or_a_repo_is_new(self):
        new = self.there / "extra"
        new.mkdir()
        sh("git init -q -b main && git config user.email t@t && git config user.name t && echo d > d.txt && git add . && git commit -qm init", new)
        self.do(self.there / "web", "auth/01", {"src/1.txt": "there\n"})
        self.at(self.repo, "braid", "launch", "--title", "Launch it here")
        self.pause()
        out = self.rejoin()
        self.assertIn("extra is a repo only the other copy had", out)
        self.assertEqual((self.repo / "extra/d.txt").read_text(), "d\n")
        self.assertEqual(sh("git log --format=%s", self.repo / "extra"), "init\n")


class NewRepoTests(HubRejoin):
    def plan_hub(self):
        self.add(self.repo / "api", "auth", 1, "First", "src/1.txt")
        self.loom("thread", "auth", "--approve", cwd=self.repo / "api")

    def test_unfinished_work_in_a_repo_only_there(self):
        new = self.there / "extra"
        new.mkdir()
        sh("git init -q -b main && git config user.email t@t && git config user.name t && echo d > d.txt && git add . && git commit -qm init && echo '/extra/' >> ../.gitignore", new)
        self.at(self.there, "warp", "--repo", "extra=extra")
        self.add(new, "job", 1, "Job", "src/j.txt")
        self.at(new, "thread", "job", "--approve")
        self.at(new, "shuttle", "job/01")
        wt = self.wt_in(self.there, "extra", "job/01")
        (wt / "src").mkdir()
        (wt / "src/j.txt").write_text("half\n")
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("NOT DONE\nhalf\n")
        self.at(new, "collect", "job/01")
        self.do(self.repo / "api", "auth/01", {"src/1.txt": "h\n"})
        self.pause()
        self.assertIn("extra is a repo only the other copy had", self.rejoin("\n\n\n"))
        mine = self.wt_in(self.repo, "extra", "job/01")
        self.assertEqual((mine / "src/j.txt").read_text(), "half\n")
        self.assertIn("?? src/", sh("git status --porcelain", mine))
        self.assertIn(R.system.slash(mine), sh("git worktree list --porcelain -z", self.repo / "extra"))


class WaitingCase(HubRejoin):
    """A Ticket a Lead adds to an approved Feature waits for a new yes (ADR-0036), on whichever side it was added."""
    ME, LEAD = {"CLAUDE_CODE_SESSION_ID": "boss"}, {"CODEX_THREAD_ID": "lead"}

    def lead(self, repo, *args, **kw):
        with mock.patch.dict(self.env, self.LEAD):
            del self.env["CLAUDE_CODE_SESSION_ID"]
            return self.at(repo, *args, **kw)

    def plan_hub(self):
        self.add(self.repo / "api", "auth", 1, "First", "src/1.txt")
        self.loom("thread", "auth", "--approve", cwd=self.repo / "api")

    def govern(self, repo):
        """A Lead works in api, then ends its Session."""
        about = self.base / "about.md"
        about.write_text("Rework it.\n")
        self.at(repo, "lead", "api", "--tickets", "30", "--about", str(about))
        self.at(repo, "lead", "api", "--start")
        self.lead(repo / "api", "lead", "api", "--join")

    def close(self, repo):
        self.at(repo, "lead", "api", "--close", "--anyway")

    def late(self, repo, num, title):
        self.add(repo / "api", "auth", num, title, f"src/{num}.txt")
        self.lead(repo / "api", "thread", "auth")

    def held(self, tid):
        """Not approved, whatever its State says, and no Session starts."""
        api = self.repo / "api"
        self.loom("rethread", "--resume")
        self.loom("rethread", "--resume", cwd=api)
        self.assertNotEqual(self.states(api)[tid], "READY")
        self.assertIn("waits for the user's yes", self.loom("shuttle", tid, cwd=api, ok=False))


class WaitingTests(WaitingCase):
    def test_waiting_there(self):
        self.govern(self.there)
        self.late(self.there, 2, "Late there")
        self.close(self.there)
        self.do(self.repo / "api", "auth/01", {"src/1.txt": "x\n"})
        self.pause()
        self.rejoin()
        self.held("auth/02")

    def test_waiting_here(self):
        self.govern(self.repo)
        self.late(self.repo, 2, "Late here")
        self.close(self.repo)
        self.do(self.there / "api", "auth/01", {"src/1.txt": "x\n"})
        self.pause()
        self.rejoin()
        self.assertEqual(self.states(self.repo / "api")["auth/01"], "INTEGRATED")
        self.held("auth/02")

    def test_a_misfit_keeps_the_yes_it_had(self):
        self.govern(self.repo)
        self.do(self.there / "api", "auth/01", {"src/1.txt": "x\n"})
        sh("git branch -f weave/auth && git checkout -q weave/auth && mkdir -p src && echo mine > src/1.txt && git add src && git commit -qm own && git checkout -q main", self.repo / "api")
        self.close(self.repo)
        self.pause()
        self.assertIn("back to REWORK: api: auth/01", self.rejoin())
        self.loom("rethread", "--resume")
        self.loom("shuttle", "auth/01", cwd=self.repo / "api")

    def test_waiting_there_under_a_number_that_was_approved_here(self):
        self.add(self.repo / "api", "auth", 2, "Approved here", "src/2.txt")
        self.at(self.repo / "api", "thread", "auth", "--approve")
        self.govern(self.there)
        self.late(self.there, 2, "Late there")
        self.close(self.there)
        self.pause()
        out = self.rejoin("\n")
        self.assertIn("Ticket auth/02 → auth/03", out)
        self.held("auth/03")
        self.loom("thread", "auth", "--approve", cwd=self.repo / "api")
        self.assertEqual(self.states(self.repo / "api")["auth/03"], "READY")


class ChangedTests(WaitingCase):
    """An approved Ticket whose title, Owns or criteria change needs a new yes (ADR-0036), and a Rejoin neither adds nor loses one."""

    def issue(self, repo, tid="auth/01"):
        f, n = tid.split("/")
        return next((repo / f"api/.orchestrator/features/{f}/issues").glob(f"{n}-*"))

    def change(self, repo, tid="auth/01", old="** src/", new="** src/more/"):
        p = self.issue(repo, tid)
        self.assertIn(old, p.read_text())
        p.write_text(p.read_text().replace(old, new))

    def joined(self, answers="\n"):
        self.pause()
        out = self.rejoin(answers)
        self.loom("rethread", "--resume")
        self.loom("rethread", "--resume", cwd=self.repo / "api")
        return out

    def start_it(self, tid="auth/01", ok=True, *args):
        return self.loom("shuttle", tid, *args, cwd=self.repo / "api", ok=ok)

    def by_lead(self, tid="auth/01", ok=True):
        return self.lead(self.repo / "api", "shuttle", tid, ok=ok)

    def changed_in(self, repo, other):
        self.govern(repo)
        self.change(repo)
        self.close(repo)
        self.add(other / "api", "mail", 1, "Other work", "src/mail.txt")
        self.joined()
        self.assertIn("** src/more/", self.issue(self.repo).read_text())
        self.assertIn("files changed since", self.start_it(ok=False))
        self.change(self.repo, old="** src/more/", new="** src/")
        self.start_it()             # the text the yes was for is back

    def test_changed_here(self):
        self.changed_in(self.repo, self.there)

    def test_changed_there(self):
        self.changed_in(self.there, self.repo)

    def two_versions(self, answer, word):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            self.change(r, new=f"** src/{w}/")
            self.at(r / "api", "thread", "auth", "--approve")
        self.joined(answer)
        self.assertIn(f"** src/{word}/", self.issue(self.repo).read_text())
        self.govern(self.repo)
        self.by_lead()

    def test_two_approved_versions_and_this_one_kept(self):
        self.two_versions("k\n", "here")

    def test_two_approved_versions_and_the_other_chosen(self):
        self.two_versions("i\n", "there")

    def renumbered(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            self.add(r / "api", "auth", 2, f"Second {w}", f"src/two_{w}.txt")
            self.change(r, "auth/02", "- [ ] ", "- [ ] auth/02 is done: ")
            self.at(r / "api", "thread", "auth", "--approve")

    def test_a_new_number_needs_no_new_yes_and_a_later_change_does(self):
        self.renumbered()
        self.assertIn("Ticket auth/02 → auth/03", self.joined())
        self.assertIn("auth/03 is done: ", self.issue(self.repo, "auth/03").read_text())
        self.govern(self.repo)
        say = lambda tid: self.by_lead(tid, ok=False)  # noqa: E731
        self.assertNotIn("changed since", say("auth/03"))        # only the joined plan as a whole is asked about again
        self.change(self.repo, "auth/03", "** src/two_there", "** src/other")
        self.assertIn("files changed since", say("auth/03"))
        self.assertNotIn("changed since", say("auth/02"))

    def test_a_feature_with_a_new_name_needs_no_new_yes_and_a_later_change_does(self):
        for r, w in ((self.repo, "here"), (self.there, "there")):
            self.add(r / "api", "mail", 1, f"Mail {w}", f"src/mail_{w}.txt")
            self.change(r, "mail/01", "- [ ] ", "- [ ] mail/01 is done: ")
            self.at(r / "api", "thread", "mail", "--approve")
        self.joined()
        self.assertIn("- [ ] mail-2/01 is done: ", self.issue(self.repo, "mail-2/01").read_text())
        self.govern(self.repo)
        self.change(self.repo, "mail-2/01", "- [ ] mail-2/01", "- [ ] nearly mail-2/01")
        self.assertIn("criteria changed since", self.by_lead("mail-2/01", ok=False))
        self.change(self.repo, "mail-2/01", "- [ ] nearly mail-2/01", "- [ ] mail-2/01")
        self.by_lead("mail-2/01")
        self.by_lead("mail/01")

    def test_changed_there_and_renumbered(self):
        self.renumbered()
        self.govern(self.there)
        self.change(self.there, "auth/02", "** src/two_there", "** src/other")
        self.close(self.there)
        self.joined()
        self.assertIn("files changed since", self.start_it("auth/03", ok=False))

    def misfit(self, *late):
        self.do(self.there / "api", "auth/01", {"src/1.txt": "x\n"})
        for x in late:
            x()
        sh("git branch -f weave/auth && git checkout -q weave/auth && mkdir -p src && echo mine > src/1.txt && git add src && git commit -qm own && git checkout -q main", self.repo / "api")
        self.assertIn("back to REWORK: api: auth/01", self.joined())
        self.govern(self.repo)

    def test_sent_back_to_rework_needs_no_new_yes_and_a_later_change_does(self):
        self.misfit()
        self.change(self.repo, old="# 01: First", new="# 01: Another")
        self.assertIn("title changed since", self.by_lead(ok=False))
        self.change(self.repo, old="# 01: Another", new="# 01: First")
        self.by_lead()

    def test_changed_after_it_was_finished_and_sent_back(self):
        self.misfit(lambda: self.change(self.there, old="# 01: First", new="# 01: Another"))
        self.assertIn("title changed since", self.by_lead(ok=False))

    def test_a_yes_that_recorded_no_scope(self):
        """From before v0.27.2: the text counts as it is when a Lead next starts."""
        for r in (self.repo, self.there):
            p = r / "api/.orchestrator/events.jsonl"
            rows = [json.loads(x) for x in p.read_text().splitlines()]
            for e in rows:
                (e.get("data") or {}).pop("scope", None)
            p.write_text("".join(json.dumps(e) + "\n" for e in rows))
        self.add(self.there / "api", "mail", 1, "Other work", "src/mail.txt")
        self.joined()
        self.change(self.repo)
        self.govern(self.repo)
        self.change(self.repo, old="** src/more/", new="** src/other/")
        self.assertIn("files changed since", self.by_lead(ok=False))
        self.change(self.repo, old="** src/other/", new="** src/more/")
        self.by_lead()


class WaitingAtTheSplitTests(WaitingCase):
    def plan_hub(self):
        super().plan_hub()
        self.govern(self.repo)
        self.late(self.repo, 2, "Late")
        self.close(self.repo)

    def test_a_yes_here_does_not_cover_what_the_other_side_wrote(self):
        self.loom("thread", "auth", "--approve", cwd=self.repo / "api")
        self.assertEqual(self.states(self.repo / "api")["auth/02"], "READY")
        t = next((self.there / "api/.orchestrator/features/auth/issues").glob("02-*"))
        t.write_text(t.read_text().replace("src/2.txt", "src/other.txt"))
        self.pause()
        self.rejoin()
        self.assertIn("src/other.txt", next((self.repo / "api/.orchestrator/features/auth/issues").glob("02-*")).read_text())
        self.held("auth/02")

    def test_a_yes_there_covers_the_same_text(self):
        self.at(self.there / "api", "thread", "auth", "--approve")
        self.do(self.repo / "api", "auth/01", {"src/1.txt": "x\n"})
        self.pause()
        self.rejoin()
        self.loom("rethread", "--resume")
        self.loom("shuttle", "auth/02", cwd=self.repo / "api")


class OldHubTests(HubRejoin):
    """One record for every repo, as before v0.27."""
    RECORDS = False

    def plan_hub(self):
        for n, c in ((1, "api"), (2, "web"), (3, "api")):
            self.add(self.repo, "auth", n, f"{c} part {n}", f"{c}/src/{n}.txt")
            t = next((self.repo / ".orchestrator/features/auth/issues").glob(f"0{n}-*"))
            t.write_text(t.read_text().replace("**Owns:**", f"**Repo:** {c}\n\n**Owns:**", 1))
        self.loom("thread", "auth", "--approve")

    def wt_of(self, repo, tid):
        c = "web" if tid.endswith("2") else "api"
        return repo.parent / "proj.weave" / c / tid.replace("/", "-") if not (repo / f"{c}.weave").exists() else repo / f"{c}.weave" / tid.replace("/", "-")

    def test_one_record_for_the_whole_hub(self):
        self.do(self.repo, "auth/01", {"src/1.txt": "here\n"})
        self.do(self.there, "auth/02", {"src/2.txt": "there\n"})
        self.do(self.there, "auth/03", {"src/3.txt": "there\n"})
        self.pause()
        self.rejoin()
        self.assertEqual(set(self.states().values()), {"INTEGRATED"})
        self.assertEqual(self.on("weave/auth", "src/2.txt", self.repo / "web"), "there\n")
        self.assertEqual([self.on("weave/auth", f"src/{n}.txt", self.repo / "api") for n in (1, 3)], ["here\n", "there\n"])

    def test_the_layout_must_be_the_same_on_both(self):
        self.do(self.repo, "auth/01", {"src/1.txt": "here\n"})
        self.do(self.there, "auth/02", {"src/2.txt": "there\n"})
        self.at(self.there, "workspace", "records", "--apply")
        self.pause()
        self.assertIn("workspace records --apply` in this copy", self.rejoin(ok=False))
        self.loom("workspace", "records", "--apply")
        self.pause(self.repo)
        out = self.rejoin("\n" * 8)
        self.assertIn("Tickets that came across", out)
        self.assertEqual(self.states(self.repo / "web")["auth/02"], "INTEGRATED")
        self.assertEqual(self.states(self.repo / "api")["auth/01"], "INTEGRATED")


if __name__ == "__main__":
    unittest.main()
