"""leftovers.py (v0.34, section 6): the list of what weave made for a test, and removing it.
Run: python3 -m unittest discover -s tests -p "test_leftovers.py"

Everything here is in a throwaway folder with a throwaway home. What the tests ask of the module:

  note(kind, what, why)        writes down one thing, before it is made. `why` is what it is for, such as the name of a test. Kinds:
                                 "folder"   its path
                                 "process"  its number, noted as soon as it runs; the module looks up the start time itself
                                 "session"  "APP ID": a Session that another app than Claude Code keeps a record of
  folder(path, why)            notes a folder, then makes it with weave's marker in it, and gives its path
  clear(why, passed=True)      removes what is on the list for `why`, and gives (gone, stayed): what was removed, and pairs of what
                               stayed and the reason. `passed=False`: the test failed, so all of it stays until a later clear(why)
  ROWS, command(loom, args)    `weave settings leftovers`, as names.py describes them
"""
from __future__ import annotations

import contextlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import quick
import system

SCRIPTS = Path(system.__file__).resolve().parent
AGENTS = ("WEAVE_", "CLAUDECODE", "CLAUDE_", "CODEX_", "CURSOR_", "GROK_", "ANTIGRAVITY_", "PI_")      # what tells loom that an agent types
SLEEP = [sys.executable, "-c", "import time; time.sleep(120)"]


def tree(top: Path) -> dict[str, bytes | None]:
    """Everything in a folder, to see that nothing in it changed."""
    return {p.relative_to(top).as_posix(): p.read_bytes() if p.is_file() else None for p in top.rglob("*") if ".git" not in p.relative_to(top).parts}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.home = self.dir / "home"
        self.home.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith(AGENTS)}
        env.update(quick.isolated_path(self.dir), **quick.home(self.home))
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.left = importlib.import_module("leftovers")

    # ------------------------------------------------ what a test makes

    def folder(self, name: str, why: str = "this test") -> Path:
        """One that weave made and noted, with a file in it."""
        p = self.dir / name
        self.left.folder(p, why)
        self.assertTrue(p.is_dir())
        (p / "a file.txt").write_text("made for a test\n", encoding="utf-8")
        return p

    def plain(self, name: str) -> Path:
        """One that weave did not make."""
        p = self.dir / name
        p.mkdir(parents=True)
        (p / "mine.txt").write_text("the user's own\n", encoding="utf-8")
        return p

    def repo(self, p: Path) -> Path:
        """A git repo in a folder that is there, with all of the test's own files committed. weave's marker is not among them."""
        p.mkdir(exist_ok=True)
        (p / "README.md").write_text("a trial\n", encoding="utf-8")
        for f in p.glob("a file.txt"):
            f.unlink()
        quick.sh("git init -q -b main && git config user.email t@t && git config user.name t && git add README.md && git commit -qm init", p)
        return p

    def claude_record(self, folder: Path, session: str, ran_in: Path | None = None) -> Path:
        """What Claude Code keeps of a Session: one folder for each path, every sign but letters and digits a `-`. Two paths can
        share one, and only `cwd` in the file tells which it was."""
        d = self.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(folder))
        d.mkdir(parents=True, exist_ok=True)
        cwd = os.path.realpath(ran_in or folder)
        lines = [{"type": "summary", "summary": "a trial"}, {"type": "user", "sessionId": session, "cwd": cwd}, {"type": "assistant", "sessionId": session, "cwd": cwd}]
        f = d / f"{session}.jsonl"
        f.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
        return f

    def process(self) -> subprocess.Popen:
        p = system.start(SLEEP, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        threading.Thread(target=p.wait, daemon=True).start()       # so that an ended one is gone at once, as with any other parent
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    # ------------------------------------------------ what a test looks at

    def clear(self, why: str = "this test", **kw) -> tuple[str, dict[str, str]]:
        """(what went, {what stayed: why})"""
        gone, stayed = self.left.clear(why, **kw)
        return "\n".join(str(x) for x in gone), {str(what): str(reason) for what, reason in stayed}

    def reason(self, stayed: dict[str, str], name: str) -> str:
        """Why the thing with this name stayed. It has to be named, with a reason."""
        got = [r for what, r in stayed.items() if Path(what).name == name or what == name]
        self.assertEqual(len(got), 1, f"{name} should be named once in {stayed}")
        self.assertTrue(got[0].strip(), f"no reason for {name}")
        return got[0]

    def child(self, code: str, *args) -> subprocess.Popen:
        """Another program that uses the list."""
        code = f"import os, sys\nsys.path.insert(0, {str(SCRIPTS)!r})\nimport leftovers\nfrom pathlib import Path\n{code}"
        p = subprocess.Popen([sys.executable, "-c", code, *map(str, args)], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        return p

    def weave(self, *args, person: bool = True, typed: str = "") -> subprocess.CompletedProcess:
        """`weave …` as the user types it in a terminal of their own; not a `person`: as an agent or a script runs it."""
        env = {**os.environ, **({"TEST_TERMINAL": "1", "TEST_PERSON": "1"} if person else {})}
        return subprocess.run([sys.executable, str(quick.RUN_LOOM), *args], cwd=self.dir, env=env, input=typed, capture_output=True, encoding="utf-8", timeout=60)


class ListTests(Base):
    def test_list_survives_a_crash(self):
        with self.subTest("a break before the making"):
            p = self.child("leftovers.note('folder', Path(sys.argv[1]), 'crash'); os._exit(9)", self.dir / "never made")
            self.assertEqual((p.wait(60), p.stderr.read()), (9, ""))
            self.assertEqual(self.clear("crash")[1], {})

        with self.subTest("a break after the making"):
            made = self.dir / "made"
            p = self.child("p = Path(sys.argv[1]); leftovers.folder(p, 'crash'); (p / 'x').write_text('x'); os._exit(9)", made)
            self.assertEqual((p.wait(60), p.stderr.read()), (9, ""))
            self.assertTrue(made.is_dir())
            gone, stayed = self.clear("crash")
            self.assertFalse(made.exists())
            self.assertIn(str(made), gone)
            self.assertEqual(stayed, {})

        with self.subTest("killed at any moment"):
            made = []
            for n in range(6):
                p = self.child("for i in range(100000):\n    p = Path(f'{sys.argv[1]}-{i}'); leftovers.folder(p, 'killed'); print(p, flush=True)", self.dir / f"kill-{n}")
                made += [p.stdout.readline().strip() for _ in range(3 + n)]
                p.kill()
                made += [x.strip() for x in p.stdout.read().splitlines()]       # those it made until the end came
            self.assertGreaterEqual(len([x for x in made if x]), 6 * 3)
            made.append(str(self.folder("after the kills", "killed")))           # a line that broke off doesn't spoil the next one
            self.clear("killed")
            self.assertEqual([x for x in made if Path(x).exists()], [])

        with self.subTest("two writers, while a third program clears"):
            loop = "for i in range(25):\n    leftovers.folder(Path(f'{sys.argv[1]}-{i}'), 'two')"
            two = [self.child(loop, self.dir / f"writer-{n}") for n in "ab"]
            while any(p.poll() is None for p in two):
                self.folder("in between", "third")
                self.clear("third")
            self.assertEqual([(p.returncode, p.stderr.read()) for p in two], [(0, ""), (0, "")])
            self.assertEqual(len(list(self.dir.glob("writer-*"))), 50)
            self.assertEqual(self.clear("two")[1], {})
            self.assertEqual(list(self.dir.glob("writer-*")), [])

        self.assertTrue(any((self.home / ".weave").rglob("*")), "the list is in ~/.weave")

    def test_list_survives_a_crash_while_the_marker_is_written(self):
        p = self.dir / "crashed-mid-make"
        self.left.note("folder", p, "crash")
        e = next(iter(self.left._listed().values()))
        part = self.left._part(e)
        part.mkdir()
        (part / self.left.MARKER).write_text("", encoding="utf-8")      # the file is there, and the id isn't in it yet

        _, stayed = self.left.clear("crash")
        self.assertEqual(stayed, [])
        self.assertFalse(part.exists())

    def test_two_writers_of_one_path(self):
        self.folder("first", "warm up")                 # makes ~/.weave/leftovers
        target = self.dir / "shared"
        code = "try:\n    leftovers.folder(Path(sys.argv[1]), 'same')\nexcept OSError:\n    pass"
        with open(self.home / ".weave" / "leftovers" / "list.lock", "a+", encoding="utf-8") as fh:
            system.lock(fh)                             # both get as far as waiting for the list
            two = [self.child(code, target) for _ in range(2)]
            time.sleep(3)
        self.assertEqual([(p.wait(60), p.stderr.read()) for p in two], [(0, ""), (0, "")])
        self.assertTrue(target.is_dir())
        self.clear("same")
        self.assertFalse(target.exists(), "the folder weave made was struck off the list, and stays for good")

    def test_only_what_is_listed(self):
        listed = self.folder("weave-trial-1")
        twin = self.dir / "weave-trial-1-copy"
        shutil.copytree(listed, twin)                   # it has the marker, and is not on the list
        old = self.plain("weave-trial-0")
        os.utime(old, (1, 1))
        others = [twin, old, self.plain("weave-trial-2"), self.plain("weave-trial-10"), self.folder("weave-trial-3", "another test")]

        bare = self.dir / "weave-trial-4"               # on the list, and made by someone else since
        self.left.note("folder", bare, "this test")
        self.plain(bare.name)
        again = self.folder("weave-trial-5")            # removed, and made anew without the marker
        shutil.rmtree(again)
        self.plain(again.name)
        swapped = self.folder("weave-trial-6")          # it holds a marker of weave's, with the id of another folder
        shutil.rmtree(swapped)
        shutil.copytree(listed, swapped)

        stay = {p: tree(p) for p in [*others, bare, again, swapped]}
        gone, stayed = self.clear()
        self.assertFalse(listed.exists())
        self.assertEqual({p: tree(p) for p in stay}, stay)
        for p in (bare, again, swapped):
            self.reason(stayed, p.name)
        self.assertEqual(len(stayed), 3, stayed)        # what is not on the list for this is not named either
        self.assertEqual([x for x in gone.splitlines() if Path(x).name != listed.name], [])

    def test_links_are_not_followed(self):
        with self.subTest("a link in the folder"):
            target = self.plain("the user's folder")
            before = tree(target)
            listed = self.folder("with links")
            quick.folder_link(listed / "to a folder", target)
            (listed / "deep" / "er").mkdir(parents=True)
            quick.folder_link(listed / "deep" / "er" / "again", target)
            with contextlib.suppress(unittest.SkipTest):        # some Windows accounts may not make one
                quick.link(listed / "to a file", target / "mine.txt")
            self.clear()
            self.assertFalse(os.path.lexists(listed))
            self.assertEqual(tree(target), before)

        with self.subTest("a link in place of the folder"):
            listed = self.folder("replaced")
            moved = self.dir / "moved away"
            listed.rename(moved)                                # with its marker, so only the link itself gives it away
            quick.folder_link(listed, moved)
            before = tree(moved)
            gone, _ = self.clear()
            self.assertTrue(moved.is_dir())
            self.assertEqual(tree(moved), before)
            self.assertNotIn(str(moved), gone)

    def test_work_is_never_removed(self):
        changed = self.repo(self.folder("changed file"))
        (changed / "README.md").write_text("half a thought\n", encoding="utf-8")
        new = self.repo(self.folder("new file"))
        (new / "idea.py").write_text("x = 1\n", encoding="utf-8")
        deeper = self.folder("repo inside")
        (self.repo(deeper / "shop") / "idea.py").write_text("x = 1\n", encoding="utf-8")
        quick.sh("git add idea.py", deeper / "shop")

        branch = self.repo(self.folder("unmerged branch"))
        quick.sh("git checkout -q -b half-done && echo more >> README.md && git commit -qam more && git checkout -q main", branch)

        built = self.repo(self.folder("build session"))         # as weave leaves it: git ignores these files
        sessions = built / ".orchestrator" / "features" / "shop" / "sessions"
        sessions.mkdir(parents=True)
        (built / ".orchestrator" / ".gitignore").write_text("features/*/sessions/\n", encoding="utf-8")
        (sessions / "01-implementer.json").write_text(json.dumps({"role": "implementer", "started": "2026-05-01T00:00:00Z", "harness": "claude-code"}), encoding="utf-8")
        (sessions / "01-implementer.log").write_text("built it\n", encoding="utf-8")
        quick.sh("git add .orchestrator/.gitignore && git commit -qm record", built)
        record = self.claude_record(built, "made-up-build")

        clean = self.repo(self.folder("nothing to lose"))       # a trial's repo with all committed and merged is no work
        quick.sh("git checkout -q -b finished && echo more >> README.md && git commit -qam more && git checkout -q main && git merge -q finished", clean)

        stay = {p: tree(p) for p in (changed, new, deeper, branch, built)}
        for turn in ("first", "second"):                        # still on the list, and still refused
            with self.subTest(turn):
                _, stayed = self.clear()
                self.assertEqual({p: tree(p) for p in stay}, stay)
                self.assertTrue(record.exists())
                self.assertFalse(clean.exists())
                for p in (changed, new, deeper):
                    self.assertRegex(self.reason(stayed, p.name), r"(?i)commit")
                self.assertRegex(self.reason(stayed, branch.name), r"(?i)branch|merged")
                self.assertRegex(self.reason(stayed, built.name), r"(?i)session")
        self.assertIn("half-done", quick.sh("git branch", branch))

    def test_process_by_number_and_start(self):
        with self.subTest("the one that was noted"):
            p = self.process()
            self.left.note("process", p.pid, "this test")
            gone, stayed = self.clear()
            p.wait(15)
            self.assertIn(str(p.pid), gone)
            self.assertEqual(stayed, {})

        with self.subTest("one that is ending while it is asked to"):       # Windows refuses that, and it is gone a moment later
            p = self.process()
            self.left.note("process", p.pid, "this test")

            real = os.kill

            def late(pid, sig):
                if not sig:                         # a Mac and Linux ask so whether it runs
                    return real(pid, sig)
                p.kill() if system.WINDOWS else real(pid, 9)
                p.wait(15)
                raise PermissionError(13, "Access is denied") if system.WINDOWS else ProcessLookupError(3, "No such process")
            with mock.patch.object(system, "end_tree", lambda *a: None), mock.patch.object(os, "kill", late):
                gone, stayed = self.clear()
            self.assertIn(str(p.pid), gone)
            self.assertEqual(stayed, {})

        with self.subTest("another one with its number"):
            p = self.process()
            earlier = "Mon Jan 1 00:00:00 2001"
            with mock.patch.object(system, "born", return_value=earlier), mock.patch.object(system, "table", return_value={p.pid: (1, "python3", earlier)}):
                self.left.note("process", p.pid, "reused")
            gone, _ = self.clear("reused")
            self.assertNotIn(str(p.pid), gone)
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(1)

        with self.subTest("a start time that can't be read is no match"):
            p = self.process()
            self.left.note("process", p.pid, "unread")
            with mock.patch.object(system, "born", return_value=""), mock.patch.object(system, "table", return_value={}):
                gone, _ = self.clear("unread")
            self.assertNotIn(str(p.pid), gone)
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(1)

    def test_app_records(self):
        trial = self.folder("trial one")
        mine = self.claude_record(trial, "made-up-1")
        longer = self.claude_record(self.plain("trial one 2"), "made-up-2")
        outside = self.claude_record(self.dir, "made-up-3")

        other = self.folder("trial two")                # its record folder would have the same name as that of `trial-two`
        same_name = self.claude_record(other, "made-up-4", ran_in=self.plain("trial-two"))
        shared = self.folder("trial three")             # and here both ran
        self.claude_record(shared, "made-up-5")
        beside = self.claude_record(shared, "made-up-6", ran_in=self.plain("trial-three"))

        self.left.note("session", "made-up-app made-up-session-7", "this test")
        stay = {f: f.read_bytes() for f in (longer, outside, same_name, beside)}
        _, stayed = self.clear()
        self.assertEqual([p for p in (trial, other, shared) if p.exists()], [])
        self.assertFalse(mine.parent.exists())
        self.assertEqual({f: f.read_bytes() for f in stay if f.exists()}, stay)
        named = [what for what in stayed if "made-up-session-7" in what]
        self.assertEqual(len(named), 1, stayed)
        self.assertIn("made-up-app", named[0] + stayed[named[0]])
        self.assertTrue(stayed[named[0]].strip())

    def test_app_records_leave_a_dotted_session_of_another_folder(self):
        trial = self.left.folder(self.dir / "trial two", "t")
        mine = self.claude_record(trial, "s1")
        other = self.claude_record(trial, "s1.backup", ran_in=self.plain("trial-two"))
        self.assertEqual(other.parent, mine.parent)
        content = other.read_text(encoding="utf-8")

        self.left.clear("t")

        self.assertFalse(trial.exists())
        self.assertTrue(other.exists(), "user session record for another folder was deleted")
        self.assertEqual(other.read_text(encoding="utf-8"), content)

    def test_app_records_include_a_dotted_session_of_the_folder(self):
        trial = self.left.folder(self.dir / "trial dot", "t")
        rec = self.claude_record(trial, "sess.1")

        self.left.clear("t")

        self.assertFalse(trial.exists())
        self.assertFalse(rec.exists(), "trial session record with a dot in its id was left behind")

    def test_failed_tests_files_stay(self):
        failed = self.folder("of the failed test", "test a")
        _, stayed = self.clear("test a", passed=False)
        self.assertTrue((failed / "a file.txt").exists())
        self.reason(stayed, failed.name)

        other = self.folder("of another test", "test b")
        self.clear("test b")
        self.assertFalse(other.exists())
        self.assertTrue((failed / "a file.txt").exists())

        second = self.folder("of its next run", "test a")
        self.clear("test a")                                    # it passed
        self.assertEqual([p for p in (failed, second) if p.exists()], [])

        failed = self.folder("failed again", "test a")
        self.clear("test a", passed=False)
        r = self.weave("settings", "leftovers", typed="y\n")    # or the user removes it
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(failed.exists())

    def test_failed_tests_files_stay_with_nothing_noted_yet(self):
        gone, stayed = self.left.clear("failed before setup", passed=False)
        self.assertEqual((gone, stayed), ([], []))


class EdgeTests(Base):
    """What the contract doesn't name, and what would lose work or leave something behind."""

    def test_work_that_status_does_not_show(self):
        stash = self.repo(self.folder("stashed"))
        quick.sh("echo more >> README.md && git stash -q", stash)
        loose = self.repo(self.folder("on no branch"))
        quick.sh("git checkout -q --detach && echo more >> README.md && git commit -qam more", loose)
        ahead = self.repo(self.folder("on the branch itself"))
        quick.sh("git checkout -q -b half-done && echo more >> README.md && git commit -qam more", ahead)
        broken = self.folder("broken repo")
        (broken / ".git").mkdir()
        _, stayed = self.clear()
        self.assertRegex(self.reason(stayed, stash.name), "stash")
        self.assertRegex(self.reason(stayed, loose.name), "no branch")
        self.assertRegex(self.reason(stayed, ahead.name), "half-done")
        self.assertRegex(self.reason(stayed, broken.name), "can't read")
        self.assertEqual([p for p in (stash, loose, ahead, broken) if not p.exists()], [])

    def test_a_worktree_goes_before_its_repo(self):
        repo = self.repo(self.folder("shop"))
        trees = self.folder("shop trees")
        quick.sh(f"git worktree add -q -b one '{quick.slash(trees)}/one'", repo)
        self.assertEqual(self.clear()[1], {})
        self.assertFalse(repo.exists() or trees.exists())

    def test_uncommitted_files_in_a_worktree_outside_the_folder(self):
        repo = self.repo(self.folder("shop"))
        tree = self.dir / "shop.weave-one"
        quick.sh(f"git worktree add -q -b one '{quick.slash(tree)}'", repo)
        (tree / "idea.py").write_text("x = 1\n", encoding="utf-8")
        quick.sh("git add idea.py", tree)
        _, stayed = self.clear()
        self.assertTrue((repo / ".git").is_dir(), "the repo of a worktree with uncommitted work was removed")
        self.assertIn(tree.name, self.reason(stayed, repo.name))

    def test_commits_of_a_detached_worktree_outside_the_folder(self):
        repo = self.repo(self.folder("shop"))
        tree = self.dir / "shop.weave-two"
        quick.sh(f"git worktree add -q --detach '{quick.slash(tree)}'", repo)
        quick.sh("echo more >> README.md && git commit -qam more", tree)
        self.clear()
        self.assertTrue((repo / ".git").is_dir(), "commits that are on no branch were removed with the repo")

    def test_a_worktree_outside_of_a_bare_repo_or_on_a_disk_that_is_away(self):
        source = self.repo(self.plain("source"))
        bare = self.folder("bare")
        quick.sh(f"git clone -q --bare '{quick.slash(source)}' '{quick.slash(bare)}/shop.git'", bare)
        tree = self.dir / "beside"
        quick.sh(f"git worktree add -q --detach '{quick.slash(tree)}'", bare / "shop.git")
        self.assertIn(tree.name, self.reason(self.clear()[1], bare.name))
        shutil.move(tree, self.dir / "away")
        quick.sh(f"git worktree lock '{quick.slash(tree)}'", bare / "shop.git")       # what git has for a disk that isn't always there
        self.assertIn(tree.name, self.reason(self.clear()[1], bare.name))
        quick.sh(f"git worktree unlock '{quick.slash(tree)}'", bare / "shop.git")
        self.assertEqual(self.clear()[1], {})                   # one that is gone holds nothing back
        self.assertFalse(bare.exists())

    @unittest.skipIf(system.WINDOWS or not getattr(os, "getuid", int)(), "needs a folder that its owner can't read")
    def test_a_worktree_outside_where_weave_cannot_look(self):
        repo = self.repo(self.folder("shop"))
        shut = self.plain("shut")
        quick.sh(f"git worktree add -q -b one '{shut}/tree'", repo)
        self.addCleanup(shut.chmod, 0o700)
        shut.chmod(0)
        self.assertTrue(self.reason(self.clear()[1], repo.name))
        self.assertTrue((repo / ".git").is_dir())

    def test_what_a_process_started_goes_with_it_or_is_named(self):
        if system.WINDOWS:
            self.skipTest("a process that was ended by hand takes its job with it there")
        def leader(then: str) -> tuple[subprocess.Popen, int]:
            """A process whose child doesn't end when it is asked to."""
            child = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); time.sleep(120)"
            code = f"import subprocess, sys, time\nc = subprocess.Popen([sys.executable, '-c', {child!r}], stdout=subprocess.PIPE)\nc.stdout.readline()\nprint(c.pid, flush=True)\n{then}"
            p = system.start([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
            self.addCleanup(p.communicate)
            self.addCleanup(system.end_tree, p, True)
            return p, int(p.stdout.readline())

        with self.subTest("the noted one has ended by itself"):
            p, child = leader("sys.stdin.readline()")
            self.left.note("process", p.pid, "ended")
            p.stdin.write("\n")
            p.stdin.flush()
            p.wait(15)
            for _ in range(2):                                  # it stays on the list
                gone, stayed = self.clear("ended")
                self.assertEqual(gone, "")
                self.assertIn(str(child), self.reason(stayed, f"process {p.pid}"))
                self.assertTrue(system.alive(child))            # its own number isn't on the list
            self.assertIn(f"process {p.pid}", self.weave("settings", "leftovers", typed="n\n").stdout)
            os.kill(child, 9)
            self.wait_for(lambda: not system.alive(child))
            self.assertEqual(self.clear("ended"), ("", {}))
            self.assertNotIn(f"process {p.pid}", self.weave("settings", "leftovers", typed="n\n").stdout)

        with self.subTest("the noted one still runs"):
            p, child = leader("time.sleep(120)")
            threading.Thread(target=p.wait, daemon=True).start()
            self.left.note("process", p.pid, "runs")
            self.assertEqual(self.clear("runs"), (f"process {p.pid}", {}))
            self.wait_for(lambda: not system.alive(child))

    def wait_for(self, true) -> None:
        end = time.monotonic() + 15
        while not true():
            self.assertLess(time.monotonic(), end, "it took too long")
            time.sleep(0.05)

    def test_a_removal_that_broke_off(self):
        p = self.folder("half gone")
        part = p.with_name(f".weave-{(p / self.left.MARKER).read_text(encoding='utf-8').strip()}")
        p.rename(part)
        self.assertEqual(self.clear()[1], {})
        self.assertFalse(part.exists())

    def test_a_failed_tests_folder_in_another(self):
        outer = self.folder("outer", "test b")
        inner = self.folder("outer/inner", "test a")
        self.clear("test a", passed=False)
        self.assertRegex(self.reason(self.clear("test b")[1], outer.name), "inner")
        self.assertTrue((inner / "a file.txt").exists())
        self.assertEqual((self.clear("test a")[1], self.clear("test b")[1]), ({}, {}))
        self.assertFalse(outer.exists())

    def test_records_of_a_folder_that_is_gone(self):
        p = self.folder("gone already")
        deeper = p / "shop"
        deeper.mkdir()
        mine, inside = self.claude_record(p, "made-up-1"), self.claude_record(deeper, "made-up-2")
        before = self.claude_record(p, "made-up-3")             # the user ran one at this path before weave made it
        os.utime(before, (1, 1))
        notes = mine.parent / "memory" / "MEMORY.md"
        notes.parent.mkdir()
        notes.write_text("the user's\n", encoding="utf-8")
        shutil.rmtree(p)
        self.clear()
        self.assertFalse(mine.exists() or inside.parent.exists())
        self.assertTrue(before.exists() and notes.exists())

    def test_a_making_that_broke_off(self):
        def half(name: str, marker: str) -> Path:
            p = self.dir / name
            with contextlib.suppress(OSError), mock.patch.object(os, "rename", side_effect=OSError), mock.patch.object(shutil, "rmtree"):
                self.left.folder(p, "this test")            # as if it was killed before the folder got its name
            part, = (x for x in self.dir.glob(".weave-*") if x not in seen)
            seen.append(part)
            (part / self.left.MARKER).write_text(marker or (part / self.left.MARKER).read_text(encoding="utf-8")[:9], encoding="utf-8")
            return part
        seen: list[Path] = []
        cut = half("half a marker", "")
        full = half("something else in it", "")
        (full / "mine.txt").write_text("the user's own\n", encoding="utf-8")
        other = half("another marker", "not an id of weave's\n")
        _, stayed = self.clear()
        self.assertFalse(cut.exists())
        self.assertEqual((full / "mine.txt").read_text(encoding="utf-8"), "the user's own\n")
        self.assertTrue(other.exists())
        self.assertEqual({Path(x).name for x in stayed}, {"something else in it", "another marker"})

    def test_only_a_sessions_own_files_go(self):
        trial = self.folder("trial two")
        mine = self.claude_record(trial, "s1")
        (mine.parent / "s1" / "subagents").mkdir(parents=True)
        dotted = self.claude_record(trial, "s2.jsonl")              # s2.jsonl.jsonl, beside the user's s2.jsonl
        theirs = [self.claude_record(trial, s, ran_in=self.dir / "trial-two") for s in ("s1.backup", "s2")]
        (mine.parent / "s1.backup").mkdir()
        self.assertEqual(self.clear()[1], {})
        self.assertEqual({p.name for p in mine.parent.iterdir()}, {"s1.backup", *(f.name for f in theirs)})
        self.assertFalse(dotted.exists())

    def test_records_that_cannot_be_read(self):
        trial = self.folder("trial one")
        mine, locked, marked = (self.claude_record(trial, s) for s in ("made-up-1", "made-up-2", "made-up-3"))
        marked.write_text(json.dumps({"cwd": str(trial)}) + "\n", encoding="utf-8-sig")       # with a byte order mark
        real = Path.read_bytes

        def read_bytes(p: Path) -> bytes:
            if p == locked:
                raise PermissionError(13, "Permission denied", str(p))
            return real(p)
        with mock.patch.object(Path, "read_bytes", read_bytes):
            for _ in range(2):                                  # still on the list, and still named
                _, stayed = self.clear()
                self.assertEqual(list(stayed), [str(locked)])
                self.assertRegex(stayed[str(locked)], "can't be read.*Permission denied")
        self.assertFalse(trial.exists())
        self.assertEqual([f for f in (mine, locked, marked) if f.exists()], [locked])
        self.assertEqual(self.clear()[1], {})                   # it can be read again
        self.assertFalse(locked.parent.exists())

    def test_a_record_from_before_the_folder_is_not_named(self):
        trial = self.folder("trial one")
        before = self.claude_record(trial, "made-up-1")
        os.utime(before, (1, 1))
        real = Path.read_bytes

        def read_bytes(p: Path) -> bytes:
            if p == before:
                raise PermissionError(13, "Permission denied", str(p))
            return real(p)
        with mock.patch.object(Path, "read_bytes", read_bytes):
            self.assertEqual(self.clear()[1], {})
        self.assertTrue(before.exists())

    @unittest.skipIf(system.WINDOWS or not getattr(os, "getuid", int)(), "needs a folder that its owner can't read")
    def test_a_record_folder_that_cannot_be_read(self):
        trial = self.folder("trial one")
        shut = self.claude_record(self.plain("trial one 2"), "made-up-1").parent
        self.addCleanup(shut.chmod, 0o700)
        shut.chmod(0)
        r = self.weave("settings", "leftovers", typed="y\n")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertFalse(trial.exists())
        self.assertTrue(shut.exists())
        self.assertRegex(r.stdout.rpartition("Still there:")[2], re.escape(str(shut)) + ".*can't be read")

    def test_an_app_that_can_delete(self):
        log = self.dir / "codex.log"
        quick.fake_bin(quick.bin_of(os.environ), "codex", f"echo \"$@\" >> '{quick.slash(log)}'")
        ref = "0198c0de-0000-7000-8000-000000000001"
        self.left.note("session", f"codex {ref}", "this test")
        self.left.note("session", "codex my-plan", "this test")     # Codex would look for the user's Session with this name
        gone, stayed = self.clear()
        self.assertEqual(log.read_text(encoding="utf-8").split(), ["delete", "--force", ref])
        self.assertIn(ref, gone)
        self.assertEqual(list(stayed), ["codex my-plan"])
        r = self.weave("settings", "leftovers", typed="y\ny\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("my-plan", self.weave("settings", "leftovers").stdout)       # deleted there by hand, the user said


class CommandTests(Base):
    def test_by_hand(self):
        big = self.folder("big one", "test a")
        (big / "data.bin").write_bytes(b"\0" * 3_100_000)
        work = self.repo(self.folder("with work", "test b"))
        (work / "idea.py").write_text("x = 1\n", encoding="utf-8")
        neighbour = self.plain("big one 2")

        for said, how in (("no", {"typed": "n\n"}), ("nobody is there", {"person": False})):
            with self.subTest(answer=said):
                self.weave("settings", "leftovers", **how)
                self.assertEqual([p for p in (big, work, neighbour) if not p.exists()], [])
        r = self.weave("settings", "leftovers", typed="n\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        line = next((x for x in r.stdout.splitlines() if "big one" in x), "")
        self.assertRegex(line, r"\b(2\.9\d?|3(\.[01]\d?)?) ?Mi?B\b", r.stdout)
        self.assertIn("with work", r.stdout)
        self.assertNotIn("big one 2", r.stdout)
        self.assertIn("?", r.stdout)                            # it asks

        r = self.weave("settings", "leftovers", typed="y\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(big.exists())
        self.assertTrue((work / "idea.py").exists())
        self.assertTrue(neighbour.exists())
        after = r.stdout.rpartition("?")[2]                     # what it says once it has the answer
        self.assertIn("with work", after)
        self.assertRegex(after, r"(?i)commit")

        r = self.weave("settings", "leftovers", typed="n\n")
        self.assertNotIn("big one", r.stdout)
        self.assertIn("with work", r.stdout)

    def test_words_reach_it(self):
        self.assertIn("settings leftovers", [row[0] for row in self.left.ROWS])
        self.assertIn("weave settings leftovers", self.weave("help", "--all").stdout)
        r = self.weave("settings", "leftovers")                 # nothing is left, so there is nothing to ask
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertTrue(r.stdout.strip())
        self.folder("only this module knows it")
        r = self.weave("settings", "leftovers", typed="n\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("only this module knows it", r.stdout)


if __name__ == "__main__":
    unittest.main()
