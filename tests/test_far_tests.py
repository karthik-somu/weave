"""far_tests.py (v0.34): a full test run on another computer counts, and this one doesn't repeat it (docs/proposals/v0-34.md, section 4).

Two homes on one computer play the main computer and the other one, as in test_helper.py, with a real shared folder, real git and real
signatures; a Test copy is reached through the fake `ssh` of test_spool.py. Run: python3 -m unittest discover -s tests -p test_far_tests.py"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import system
import test_copies
import test_helper
import test_treadle
from test_loom import L, sh

import far_tests as FT  # noqa: E402  (test_loom put the scripts folder on sys.path)
import learn  # noqa: E402
import limits  # noqa: E402
import mail  # noqa: E402


class Far(test_helper.Pair):
    """A project whose full tests note the home folder they ran in, and a paired computer `box` that the user ranked first."""

    def setUp(self):
        super().setUp()
        self.ran = self.base / "ran"
        self.suite = f"python3 {quick.slash(self.base)}/suite.py"
        self.suite_does("")
        self.set_config('suite = ["true"]', f"suite = [{json.dumps(self.suite)}]")

    def suite_does(self, more: str) -> None:
        (self.base / "suite.py").write_text(f"import os\nopen({str(self.ran)!r}, 'a').write(os.path.expanduser('~') + chr(10))\n{more}\n")

    def where(self) -> list[str]:
        """Where the full tests ran, in order."""
        rows = self.ran.read_text().splitlines() if self.ran.exists() else []
        return ["box" if Path(x) == self.far else "here" for x in rows]

    def first(self, *names):
        """The user's ranking."""
        mail.save(self.home / ".weave/fastest.json", {"order": list(names)})

    @contextlib.contextmanager
    def stepping(self):
        """The other computer's timer goes on meanwhile."""
        stop = threading.Event()

        def go():
            while not stop.is_set():
                self.heddle("--step")
                time.sleep(0.05)
        th = threading.Thread(target=go)
        th.start()
        try:
            yield
        finally:
            stop.set()
            th.join()

    def verified(self, tid="auth/01", name="login_form"):
        self.loom("shuttle", tid, "--no-launch")
        self.implement(tid, {f"src/{name}.py": "ok = True\n"})
        self.loom("inspect", tid)
        self.loom("inspect", tid, "--review", "pass")

    def ready(self, *titles):
        """A Ticket that was built here and waits for its merge, and then the other computer, paired and ranked first."""
        titles = titles or ("Login form",)
        self.plan(*titles)
        for n, title in enumerate(titles, 1):
            self.verified(f"auth/{n:02}", title.lower().replace(" ", "_"))
        self.pair()
        self.first("box", "main")
        self.ran.unlink(missing_ok=True)

    @contextlib.contextmanager
    def at_home(self):
        """This process as the main computer, with its home."""
        with mock.patch.dict(os.environ, {**self.env, "WEAVE_ROLE": "orchestrator"}, clear=True):
            yield self.lm()

    @property
    def iw(self) -> Path:
        return self.base / "proj.weave/auth--integration"

    def tip(self, ref="weave/auth") -> str:
        return sh(f"git rev-parse {ref}", self.repo).strip()

    def runs(self) -> list:
        with self.at_home() as lm:
            return FT.runs(lm, lm.repos()[0], self.tip())

    def times(self) -> dict:
        p = self.home / ".weave/learn/times.json"
        return json.loads(p.read_text()) if p.exists() else {}


class SameCodeTests(Far):
    def test_same_code_only(self):
        self.ready()
        with self.stepping():
            self.loom("bind", "auth/01")
        self.assertEqual(self.where(), ["box"])
        with self.at_home() as lm:
            repo = lm.repos()[0]
            self.assertTrue(FT.counted(lm, repo, self.tip(), [self.suite]))
            self.assertIsNone(FT.counted(lm, repo, self.tip("main"), [self.suite]), "another commit")
            self.assertIsNone(FT.counted(lm, repo, self.tip(), [self.suite, "more"]), "other tests")
            self.assertTrue(FT.elsewhere(lm, repo, self.iw, [self.suite]))
            (self.iw / "extra.txt").write_text("x\n")
            self.assertIsNone(FT.elsewhere(lm, repo, self.iw, [self.suite]), "an extra file")
            (self.iw / "extra.txt").unlink()
            (self.iw / "src/login_form.py").write_text("changed = 1\n")
            self.assertIsNone(FT.elsewhere(lm, repo, self.iw, [self.suite]), "a changed file")
            sh("git checkout -q src/login_form.py", self.iw)
            run = FT.counted(lm, repo, self.tip(), [self.suite])
            self.assertFalse(FT.keep(lm, repo, self.tip("main"), run), "a run isn't noted for a commit with other files")
        self.assertEqual(self.where(), ["box"])

    def test_files_that_change_while_it_runs_there(self):
        self.ready()
        self.suite_does(f"open({str(self.iw / 'late.txt')!r}, 'w').write('x')")
        with self.stepping():
            out = self.loom("bind", "auth/01")
        self.assertEqual(self.where(), ["box", "here"])
        self.assertIn("changed", out)


class OwnScriptTests(Far):
    def test_only_our_own_script(self):
        keys, other = mail.Keys(mail.new_code()), mail.Keys(mail.new_code())
        good = {"id": "j1", "kind": "check", "checks": [{"cmd": "a", "rc": 0, "tail": "fine"}, {"cmd": "b", "rc": 0, "tail": ""}]}
        seal = lambda k, d, name="result-j1": k.seal(mail.RESULTS, name, d)  # noqa: E731
        self.assertEqual([c["rc"] for c in FT.answer(keys, "result-j1", seal(keys, good), "j1", ["a", "b"])], [0, 0])
        for what, data in {"by hand": json.dumps(good).encode(), "signed by someone else": seal(other, good), "of another job": seal(keys, {**good, "id": "j2"}),
                           "moved here from another job": seal(keys, good, "result-j2"), "changed since": seal(keys, good).replace(b"fine", b"five")}.items():
            with self.subTest(what), self.assertRaises(mail.Refused):
                FT.answer(keys, "result-j1", data, "j1", ["a", "b"])
        for what, d in {"stopped after the first": {**good, "checks": good["checks"][:1]}, "no exit code": {**good, "checks": [{"cmd": "a", "rc": None}, {"cmd": "b", "rc": 0}]},
                        "turned off": {"id": "j1", "kind": "check", "error": "it was turned off"}, "no checks": {"id": "j1", "kind": "check"}}.items():
            with self.subTest(what), self.assertRaises(FT.NotCounted):
                FT.answer(keys, "result-j1", seal(keys, d), "j1", ["a", "b"])

    def test_a_note_made_by_hand(self):
        with self.at_home() as lm:
            lm.ensure_feature_branch("auth")
            repo, commit = lm.repos()[0], self.tip()
            tree, parents = FT._of(repo.path, commit)
            run = FT.Run([self.suite], "box", "Linux", 60.0, True, at=time.time(), tree=tree, parents=parents)
            mail.save(self.home / ".weave/paired.json", {"box": {"code": mail.new_code(), "way": "folder", "place": str(self.share), "at": 1, "projects": {}}})
            self.assertTrue(FT.keep(lm, repo, commit, run))
            self.assertTrue(FT.counted(lm, repo, commit, [self.suite]))
            f = next(x for x in FT.folder().glob("*.json") if x.name != "key.json")
            sealed = f.read_bytes()
            f.write_bytes(json.dumps({"weave": 1, "mac": "0" * 64, "body": json.loads(sealed)["body"]}).encode())
            self.assertIsNone(FT.counted(lm, repo, commit, [self.suite]), "a wrong signature")
            f.write_bytes(sealed)
            f.rename(f.with_name("0" * 32 + ".json"))
            self.assertIsNone(FT.counted(lm, repo, commit, [self.suite]), "another place")
            FT.keep(lm, repo, commit, run)
            mail.save(self.home / ".weave/paired.json", {})
            self.assertIsNone(FT.counted(lm, repo, commit, [self.suite]), "a computer that isn't the user's any more")

    def test_a_failure_there_is_decided_here(self):
        self.ready()
        self.suite_does(f"raise SystemExit(os.path.expanduser('~') == {str(self.far)!r})")
        with self.stepping():
            out = self.loom("bind", "auth/01")
        self.assertEqual(self.where(), ["box", "here"])
        self.assertIn("failed there", out)
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertEqual([(r.on, r.ok) for r in self.runs()], [("main", True)])

    def test_skipped_tests_that_run_here(self):
        for text, n, which in (("Ran 3 tests\n\nOK (skipped=2)", 2, []), ("5 passed, 1 skipped in 0.1s", 1, []), ("5 passed in 0.1s", 0, []), ("# pass 4\n# skipped 0", 0, []),
                               ("skipped test_x (m.C.test_x): only on Windows\nOK (skipped=1)", 1, ["test_x (m.C.test_x)"]),
                               ("SKIPPED [2] t/a.py:3: no\n4 passed, 2 skipped in 1s", 2, ["t/a.py:3 0", "t/a.py:3 1"]), ("--- SKIP: TestA (0.00s)\nPASS", 1, ["TestA"])):
            with self.subTest(text):
                self.assertEqual(FT.skipped(text), (n, which))
        self.ready("Login form", "Session cookie")
        self.suite_does("print('skipped test_x (m.C.test_x): not here')\nprint('OK (skipped=1)')")
        with self.stepping():
            out = self.loom("bind", "auth/01")
            self.assertEqual(self.where(), ["box", "here"])             # nobody knew yet whether that test runs here
            self.assertIn("skipped 1 test", out)
            self.ran.unlink()
            out = self.loom("bind", "auth/02")
        self.assertEqual(self.where(), ["box"], out)                         # it is skipped here too


class OnceTests(Far):
    def test_not_repeated(self):
        self.ready()
        with self.stepping():
            out = self.loom("bind", "auth/01")
        self.assertEqual(self.where(), ["box"])
        self.assertEqual(self.state("auth/01")["state"], "INTEGRATED")
        self.assertRegex(out, r"its full tests passed on box \(\w+\)")
        with self.at_home() as lm:                                      # asked again for the same commit, nothing is sent
            run, failed = FT.suite(lm, lm.repos()[0], self.iw, [self.suite], "auth")
        self.assertEqual((run.on, failed), ("box", None))
        self.assertEqual(self.where(), ["box"])

    def test_when_it_is_off_or_says_nothing(self):
        self.ready()
        self.heddle("--off")
        with self.at_home() as lm, mock.patch.object(FT, "UNTAKEN", 0.5):
            lm.ensure_feature_branch("auth")
            lm.ensure_worktree(self.iw, "weave/auth", repo=lm.repos()[0])
            run, failed = FT.suite(lm, lm.repos()[0], self.iw, [self.suite], "auth")
        self.assertEqual((run.on, failed), ("main", None))
        self.assertEqual(self.where(), ["here"])
        self.assertEqual([x.name for x in self.share.rglob("job-*")], [], "nothing is left for it to do later")

    def test_with_no_other_computer_nothing_is_said(self):
        self.plan("Login form")
        self.verified()
        self.ran.unlink(missing_ok=True)
        out = self.loom("bind", "auth/01")
        self.assertEqual(self.where(), ["here"])
        self.assertNotIn("full tests", out)


class SaidTests(Far):
    def test_says_where(self):
        self.ready()
        with self.stepping():
            self.loom("bind", "auth/01")
        out = self.loom("review")
        self.assertRegex(out, rf"Full tests: passed on box \({system.TITLE}\) on \d{{4}}-\d\d-\d\d at \d\d:\d\d, in \d+ (s|min)")
        self.assertIn("weave check full auth", out)
        with self.at_home() as lm:
            text = FT.for_pull(lm, "auth")
        self.assertRegex(text, rf"^Full tests passed on {system.TITLE} on \d{{4}}-\d\d-\d\d at \d\d:\d\d UTC, in \d+ (s|min)\.$")
        self.assertNotIn("box", text)


class PullTests(test_treadle.PullTests):
    """The pull request of a run, with a far run that was noted for the Feature's commit."""

    locals().update({k: None for k in dir(test_treadle.PullTests) if k.startswith("test_")})     # those run in test_treadle

    def test_the_pull_request_has_only_the_system(self):
        self.plan("Login form")
        self.start()
        real = FT.__file__
        # the run of the full tests as if another computer had taken it: what open_one gets is what is looked at
        script = self.base / "far_run.py"
        script.write_text(f"""
import sys
sys.path.insert(0, {str(Path(real).parent)!r})
import loom, far_tests as FT
FT._others = lambda _: {{"secret-box": None}}
FT.fastest.choose = lambda *a, **k: FT.fastest.Answer("secret-box", "it is the first")
FT._by_helper = lambda loom, repo, wt, cmds, name, commit: ([{{"cmd": c, "rc": 0, "tail": ""}} for c in cmds], "Linux")
sys.exit(loom.main(sys.argv[1:]))
""")
        env = {**self.env, "WEAVE_ROLE": "orchestrator", "WEAVE_AGENT": "orchestrator"}
        out = ""
        for _ in range(10):
            r = test_treadle.Q.subprocess.run([sys.executable, str(script), "treadle", "--step"], cwd=self.repo, env=env, capture_output=True, encoding="utf-8")
            out += r.stdout + r.stderr
            self.sessions_over()
            if "the run is over" in out:
                break
        self.assertEqual(len(self.prs()), 1, out)
        self.assertRegex(self.prs()[0]["body"], r"Full tests passed on Linux on .* UTC, in \d+ s\.")
        self.assertNotIn("secret-box", json.dumps(self.prs()))
        self.assertRegex(out, r"Full tests: passed on secret-box \(Linux\)")


class MoreTests(Far):
    def test_more_tests_first(self):
        self.ready()
        with self.stepping():
            self.loom("bind", "auth/01")
            self.ran.unlink()
            self.assertIn("passed on box", self.loom("check", "full", "auth", "box"))
            self.assertEqual(self.where(), ["box"])
            self.assertIn("passed on this computer", self.loom("check", "full", "auth", "here"))
            self.assertEqual(self.where(), ["box", "here"])
            self.loom("check", "full", "auth")                          # the user's order of computers
            self.assertEqual(self.where(), ["box", "here", "box"])
            self.assertIn("It can on: here, box", self.loom("check", "full", "auth", "nobody", ok=False))
        self.suite_does("print('it broke'); raise SystemExit(3)")
        self.assertIn("it broke", self.loom("check", "full", "auth", "here", ok=False))
        out = self.loom("review")
        self.assertIn("failed on this computer", out)
        with self.at_home() as lm:
            self.assertIsNone(FT.counted(lm, lm.repos()[0], self.tip(), [self.suite]), "it failed since")
        self.suite_does("print('OK (skipped=1)')")
        with self.stepping():
            self.assertIn("it skipped 1 test that may run here", self.loom("check", "full", "auth", "box"))
        with self.at_home() as lm:
            self.assertIn("but it skipped 1 test", FT.for_pull(lm, "auth"))


class SecretTests(Far):
    def test_secrets_stay(self):
        self.ready()
        approved = {"commands": [self.suite], "secrets": [], "files": [], "repos": {}}
        sent = []
        with self.at_home() as lm, mock.patch.object(FT.hidden, "of", lambda _: approved), mock.patch.object(FT.outpost.Outpost, "send", lambda *a, **k: sent.append(a)):
            lm.ensure_worktree(self.iw, "weave/auth", repo=lm.repos()[0])
            self.assertIsNone(FT.elsewhere(lm, lm.repos()[0], self.iw, [self.suite]))
            state = FT._state(self.iw)
            with self.assertRaises(FT.NotCounted):                      # also when the user names that computer
                FT.run_on(lm, lm.repos()[0], self.iw, [self.suite], "box", self.tip(), state)
        self.assertEqual(sent, [])
        self.assertEqual(self.where(), [])


class MergedHereTests(Far):
    def test_merged_work_is_tested_here(self):
        self.ready()
        import changes
        import lend
        with self.at_home() as lm:
            repo = lm.repos()[0]
            sh("git checkout -q -b other && echo x > x.txt && git add x.txt && git commit -qm x && git checkout -q main", self.repo)
            with mock.patch.object(FT, "elsewhere", side_effect=AssertionError("nothing is sent")):
                before = len(self.times().get("main", {}).get("full", []))
                changes._merge(lm, "auth", repo, "other", "other", test=True)
                self.assertEqual(self.where(), ["here"])
                self.assertEqual(len(self.times()["main"]["full"]), before + 1)
                with lm.suite_turn(repo, "auth"):                       # as lend.py does
                    next(((c, t) for c in [self.suite] for rc, t, _ in [lm.sh(c, self.iw, repo)] if rc), None)
                self.assertEqual(self.where(), ["here", "here"])
                self.assertEqual(len(self.times()["main"]["full"]), before + 2)
        self.assertIn("rec.suite_turn(", Path(lend.__file__).read_text(encoding="utf-8"))


class TimeTests(Far):
    def kinds(self, name="main") -> dict[str, list[bool]]:
        return {k: [ok for _, ok in v] for k, v in self.times().get(name, {}).items()}

    def test_times_are_noted(self):
        self.plan("Login form")
        self.loom("shuttle", "auth/01", "--no-launch")
        self.assertEqual(self.kinds(), {"setup": [True]})
        self.implement("auth/01", {"src/login_form.py": "ok = True\n"})
        self.assertEqual(self.kinds(), {"setup": [True], "build": [True]})
        self.loom("inspect", "auth/01")
        self.assertEqual(self.kinds(), {"setup": [True], "build": [True], "check": [True]})
        self.loom("inspect", "auth/01", "--review", "pass")
        self.loom("bind", "auth/01")                                    # a worktree for the merge, and the full tests
        self.assertEqual(self.kinds(), {"setup": [True, True], "build": [True], "check": [True], "full": [True]})
        self.suite_does("raise SystemExit(1)")
        self.loom("check", "full", "auth", "here", ok=False)
        self.assertEqual(self.kinds()["full"], [True, False])           # noted, and never used for the time
        self.suite_does("")
        for broken in ("[1, 2", '{"main": []}', '{"main": {"full": 3}}'):
            with self.subTest(broken):
                (self.home / ".weave/learn/times.json").write_text(broken)
                self.loom("check", "full", "auth", "here")
        with self.at_home(), mock.patch.object(learn, "took", side_effect=RuntimeError("anything")):
            limits.took("full", 1.0, True)

    def test_part_of_the_tests_is_no_full_run(self):
        with self.at_home():
            for cmds, want in ((["a"], None), (["a", "b"], [True])):
                with limits.suite_turn(what="x"):
                    for c in cmds:
                        limits.ran(c, 1.0, True, 2)
                self.assertEqual(self.kinds().get("full"), want)
            with limits.suite_turn(wait=False):                         # only a look
                pass
            self.assertEqual(self.kinds()["full"], [True])
            with self.assertRaises(KeyboardInterrupt), limits.suite_turn(what="x"):
                limits.ran("a", 1.0, True, 1)
                raise KeyboardInterrupt
            self.assertEqual(self.kinds()["full"], [True, False])

    def test_a_far_run_is_noted_there(self):
        self.ready()
        with self.stepping():
            self.loom("bind", "auth/01")
        self.assertEqual(self.kinds("box")["full"], [True])
        self.assertNotIn("full", self.kinds())


class CopyTests(test_copies.TestCopyCase):
    """A Test copy's computer, over the user's ssh."""

    def setUp(self):
        super().setUp()
        (self.repo / "suite.py").write_text("import pathlib\nprint('at', pathlib.Path.cwd().name, pathlib.Path('src/new.py').exists(), pathlib.Path('.env').exists())\n")
        cfg = self.repo / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text().replace("suite = []", 'suite = ["python3 suite.py"]'))
        sh("git add -A && git commit -qm suite", self.repo)
        self.make()
        sh("mkdir -p src && echo 1 > src/new.py && git add src && git commit -qm new", self.repo)

    def lm(self):
        return L.Loom(self.repo)

    def test_it_runs_exactly_this_commit_beside_the_copy(self):
        before = sh("git status --porcelain && git for-each-ref && git worktree list", self.test)
        with mock.patch.dict(os.environ, {**self.env, "WEAVE_ROLE": "orchestrator"}, clear=True):
            lm = self.lm()
            repo = lm.repos()[0]
            wt = self.base / "clean"
            sh(f"git worktree add -q --detach '{quick.slash(wt)}' main", self.repo)
            commit = sh("git rev-parse main", self.repo).strip()
            run, why = FT.run_on(lm, repo, wt, ["python3 suite.py"], "mini", commit, FT._state(wt))
            self.assertEqual((run.ok, why, run.on), (True, "", "mini"))
            self.assertTrue(FT.keep(lm, repo, commit, run))
            self.assertEqual(FT.counted(lm, repo, commit, ["python3 suite.py"]).on, "mini")
            e = {**FT._others(lm)["mini"], "id": "another"}
            with self.assertRaises(FT.spool.SpoolError):
                FT._in_copy(lm, repo, wt, ["python3 suite.py"], e, commit)
            with self.assertRaises(FT.NotCounted):
                FT._in_copy(lm, repo, wt, ["python3 suite.py"], {**FT._others(lm)["mini"], "secrets": [".env"]}, commit)
        self.assertEqual(sh("git status --porcelain && git for-each-ref && git worktree list", self.test), before)
        self.assertEqual([p.name for p in self.test.parent.iterdir() if ".tests-" in p.name], [])

    def test_what_the_user_makes_in_the_copy_meanwhile_stays_theirs(self):
        """The run has a worktree of its own, so nothing that appears in the Test copy is noted as left by weave's tests (v0-34/17)."""
        theirs, moves = self.test / "theirs.txt", self.test / ".orchestrator/moves"
        (self.repo / "suite.py").write_text(f"import pathlib\npathlib.Path({str(theirs)!r}).write_text('mine')\n")
        sh("git add -A && git commit -qm theirs", self.repo)
        before = {p.name: p.read_bytes() for p in moves.iterdir()}
        self.assertTrue(before)
        with mock.patch.dict(os.environ, {**self.env, "WEAVE_ROLE": "orchestrator"}, clear=True):
            lm = self.lm()
            wt = self.base / "clean"
            sh(f"git worktree add -q --detach '{quick.slash(wt)}' main", self.repo)
            run, why = FT.run_on(lm, lm.repos()[0], wt, ["python3 suite.py"], "mini", sh("git rev-parse main", self.repo).strip(), FT._state(wt))
        self.assertEqual((run.ok, why), (True, ""))
        self.assertEqual(theirs.read_text(), "mine")
        self.assertEqual({p.name: p.read_bytes() for p in moves.iterdir()}, before)


if __name__ == "__main__":
    unittest.main()
