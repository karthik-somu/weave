"""Moves to another app or computer (v0.25, ADR-0031), with a fake `ssh` whose other computer is a second home folder."""
from __future__ import annotations

import json
import os
import re
import select
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import RUN_LOOM, system
from test_loom import LOOM, L, LoomTestCase, sh
import hubs
import spool as S
import spool_far as F

SECRET = "s3cr3t-Zq81-do-not-print"

FAKE_SSH = r'''#!{python}
"""ssh for tests: the other computer is $FAR_HOME on this one. $SSH_PLAN names one thing to go wrong; $FAR_SYSTEM is what it says it runs.
On Windows a command goes to cmd, as Windows' own sshd does it."""
import os, subprocess, sys
NT = os.name == "nt"
a, exiting = sys.argv[1:], False
while a and a[0].startswith("-"):
    exiting |= a[0] == "-O"
    batch = a[1] == "BatchMode=yes" or os.environ.get("_B")
    if batch: os.environ["_B"] = "1"
    a = a[2:]
if exiting:
    sys.exit(0)
target, command = a[0], a[1]
op = command.rsplit(" ", 1)[1] if "spool_far" in command or "fromhex" in command else "look"
with open(os.environ["SSH_LOG"], "a") as fh:
    fh.write(op + "\n")
plan = os.environ.get("SSH_PLAN", "")
if os.path.exists(plan):
    want, _, how = open(plan).read().strip().partition(" ")
else:
    want = how = ""
if target == "down" or (want == op and how == "before"):
    if want: os.unlink(plan)
    sys.stderr.write("ssh: connect to host mini port 22: Operation timed out {secret}\n"); sys.exit(255)
if target == "locked-out" and os.environ.get("_B"):
    sys.stderr.write("me@mini: Permission denied (publickey,password).\n"); sys.exit(255)
if target == "windows":
    sys.stderr.write("'sh' is not recognized\n"); sys.exit(1)
env = {k: v for k, v in os.environ.items() if k.startswith("GIT_CONFIG_") or not k.startswith(("WEAVE", "GIT_", "SSH_PLAN"))}
env["HOME"] = os.environ["FAR_HOME"]
if NT: env["USERPROFILE"] = env["HOME"]
def start(command, **kw):
    return subprocess.Popen(command if NT else ["sh", "-c", command], shell=NT, env=env, cwd=env["HOME"], **kw)
if NT and op == "look" and not os.environ.get("SSH_REAL_LOOK"):       # PowerShell takes a second or two to start
    if command.startswith("sh "): sys.stderr.write("'sh' is not recognized\n"); sys.exit(1)
    print("Windows\n" + sys.executable); sys.exit(0)
if os.environ.get("FAR_PATH"): env["PATH"] = os.environ["FAR_PATH"]
if want == op and how == "half":
    os.unlink(plan)
    p = start(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    n = 0
    limit = int(os.environ.get("SSH_HALF", "150000"))
    while n < limit and (b := sys.stdin.buffer.read(min(4096, limit - n))):
        p.stdin.write(b); n += len(b)
    p.stdin.close(); p.wait()
    sys.stderr.write("Connection to mini closed by remote host. {secret}\n"); sys.exit(255)
far = os.environ.get("FAR_SYSTEM") if op == "look" else ""
r = start(command, stdout=subprocess.PIPE if far else None)
if far: print("\n".join([far, *r.communicate()[0].decode().splitlines()[1:]]))
r.wait()
if want == op and how == "after":
    os.unlink(plan)
    sys.stderr.write("client_loop: send disconnect: Broken pipe {secret}\n"); sys.exit(255)
if want == op and how.startswith("run "):
    os.unlink(plan)
    subprocess.run([os.environ["REAL_SH"], "-c", how[4:] + " "], env=env, cwd=env["HOME"])
sys.exit(r.returncode)
'''


class SpoolCase(LoomTestCase):
    def setUp(self):
        super().setUp()
        self.base = self.base.resolve()
        self.repo = self.base / "proj"
        self.far = self.base / "far home"
        (self.far / ".claude/skills").mkdir(parents=True)
        quick.folder_link(self.far / ".claude/skills/weave", LOOM.parent.parent)
        self.program("ssh", FAKE_SSH)
        self.plan_file, self.ssh_log = self.base / "ssh-plan", self.base / "ssh-log"
        self.env.update(quick.home(self.base), REAL_SH=system.shell("")[0], FAR_HOME=str(self.far), SSH_PLAN=str(self.plan_file), SSH_LOG=str(self.ssh_log))
        for d in (self.base, self.far):
            quick.roomy(d)
        sh("git add -A && git commit -qm weave", self.repo)

    def program(self, name, text):
        p = self.base / "bin" / name
        p.write_text(text.replace("{python}", sys.executable).replace("{secret}", SECRET))
        p.chmod(0o755)
        if system.WINDOWS:
            quick.launcher(p.with_name(f"{name}.exe"), [sys.executable, "-X", "utf8", str(p)])

    def assertMode(self, path, mode):
        if not system.WINDOWS:          # its files have no such modes
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode, path)

    @property
    def there(self) -> Path:
        return self.far / "proj"

    def tty(self, *args, answers="\n", ok=True, cwd=None, home=None, script=RUN_LOOM, env=None):
        """Run loom in a terminal of its own, typing `answers`."""
        e = {**{k: v for k, v in self.env.items() if k not in hubs.SESSION_VARS}, "WEAVE_ROLE": "orchestrator", "WEAVE_AGENT": "orchestrator", "TEST_PERSON": "1", **(env or {})}
        if home:
            e.update(quick.home(home))
        if system.WINDOWS:          # no terminal of its own to be had there, so loom is told that it has one
            p = subprocess.run([sys.executable, str(script), *args], cwd=cwd or self.repo, env=dict(e, TEST_TERMINAL="1"), input=answers.replace("\x04", "").encode(),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
            return self.said(p.returncode, p.stdout, ok)
        import pty
        master, slave = pty.openpty()
        p = subprocess.Popen([sys.executable, str(script), *args], cwd=cwd or self.repo, env=e, stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        os.close(slave)
        os.write(master, answers.encode())
        out, end = b"", time.time() + 120
        while time.time() < end:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    b = os.read(master, 65536)
                except OSError:
                    break
                if not b:
                    break
                out += b
            elif p.poll() is not None:
                break
        else:
            p.kill()
            self.fail("loom never finished:\n" + out.decode())
        rc = p.wait()
        os.close(master)
        return self.said(rc, out, ok)

    def said(self, rc, out, ok):
        text = out.decode().replace("\r\n", "\n")
        self.assertEqual(rc == 0, ok, text)
        self.assertNotIn(SECRET, text)
        self.assertNotRegex(text, r"\b[0-9a-f]{64}\b")   # a fingerprint of a short secret gives it away
        return text

    def go(self, *args, to="mini", **kw):
        return self.tty("spool", "--to", to, *args, "--go", **kw)

    def trouble(self, op, how):
        self.plan_file.write_text(f"{op} {how}")

    def locked(self, repo=None):
        return bool(F.load(str((repo or self.repo) / ".orchestrator/move.json")).get("locked"))

    def unlock(self, repo=None):
        """A copy as v0.32 left it once the user had unlocked it: both copies then accepted work."""
        repo = repo or self.repo
        self.env["TEST_BEFORE_V33"] = "1"
        m = F.load(str(repo / ".orchestrator/move.json"))
        F.save(str(repo / ".orchestrator/move.json"), {**m, "locked": False})
        for f in ("copy.json", "COPY.md"):
            (repo / ".orchestrator" / f).unlink(missing_ok=True)
        for g in [repo / ".git", *repo.glob("*/.git"), *repo.glob("*/*/.git")]:
            if g.is_dir():
                F.pushing(str(g.parent), True)

    def far_loom(self, *args, **kw):
        with mock.patch.dict(self.env, **quick.home(self.far)):
            return self.loom(*args, cwd=kw.pop("cwd", self.there), **kw)


def state_of(repo: Path) -> dict:
    """What must survive a Move, per checkout."""
    out = {"refs": {k: v for k, v in F.refs_of(repo).items() if not k.startswith(F.SPLIT_REFS)}, "stash": F.stashes(repo)}
    out["status"] = sh("git status --porcelain=v2 --branch --untracked-files=all", repo)
    out["diff"], out["staged"] = sh("git diff", repo), sh("git diff --cached", repo)
    return out


class AppSwitchTests(SpoolCase):
    NOTE = "## Open questions\nWhich port?\n## Choices not recorded yet\nnone\n## Next step\nRun auth/01\n"

    def test_switch_plan_changes_nothing_and_note_is_read_once(self):
        before = (self.repo / ".orchestrator/events.jsonl").read_text()
        self.assertIn("nothing is copied, paused or locked", self.loom("spool"))
        self.assertEqual((self.repo / ".orchestrator/events.jsonl").read_text(), before)
        self.loom("spool", "--note", "-", stdin=self.NOTE)
        self.assertIn("another", self.loom("spool", "--note", "-", stdin=self.NOTE.replace("Which", "another"), ok=False)
                      + "another")
        out = self.loom("spool", "--note", "-", stdin=self.NOTE, ok=False)
        self.assertIn("Which port?", out)
        self.loom("spool", "--note", "-", "--replace", stdin=self.NOTE.replace("Which port", "Which host"))
        self.assertEqual(sh("git status --porcelain", self.repo), "")   # ignored
        self.assertIn("Which host?", self.loom("rethread", "--resume"))
        self.assertNotIn("Which host?", self.loom("rethread", "--resume"))
        self.assertTrue((self.repo / ".orchestrator/move-note.read.md").exists())

    def test_note_limits_and_redaction(self):
        self.assertIn("at most 40", self.loom("spool", "--note", "-", stdin=self.NOTE + "x\n" * 50, ok=False))
        self.assertIn("Next step", self.loom("spool", "--note", "-", stdin="## Open questions\nx\n## Choices not recorded yet\nnone", ok=False))
        (self.repo / ".env").write_text(f"API_KEY={SECRET}\n")
        self.loom("spool", "--note", "-", stdin=self.NOTE + SECRET)
        self.assertNotIn(SECRET, (self.repo / ".orchestrator/move-note.md").read_text())


class PlanTests(SpoolCase):
    def test_plan_writes_nothing_on_either_side(self):
        before = {p: p.stat().st_mtime_ns for p in self.repo.rglob("*") if p.is_file()}
        far = sorted(self.far.rglob("*"))
        out = self.loom("spool", "--to", "mini")
        self.assertIn("nothing has changed", out)
        self.assertIn("--go", out)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.repo.rglob("*") if p.is_file()})
        self.assertEqual(far, sorted(self.far.rglob("*")))

    def test_sign_in_needed_windows_and_unreachable(self):
        out = self.loom("spool", "--to", "locked-out")
        self.assertIn("couldn't sign in", out)
        self.assertIn("--go", out)
        self.assertIn("runs no commands over ssh", self.loom("spool", "--to", "windows", ok=False))
        out = self.loom("spool", "--to", "down", ok=False)
        self.assertIn("didn't answer", out)
        self.assertNotIn(SECRET, out)

    def test_versions_must_match(self):
        (self.far / ".claude/skills/weave").unlink()
        self.assertIn("install weave", self.loom("spool", "--to", "mini"))
        d = self.far / ".claude/skills/weave/scripts"
        d.mkdir(parents=True)
        (d / "loom.py").write_text('LOOM_VERSION = "0.1.0"\n')
        self.assertIn("make them the same", self.loom("spool", "--to", "mini"))
        self.assertIn("nothing was copied", self.go(ok=False))
        self.assertFalse(self.there.exists())

    def test_stops(self):
        (self.repo / ".git/index.lock").touch()
        self.assertIn("index.lock", self.loom("spool", "--to", "mini"))
        self.assertIn("index.lock", self.go(ok=False))
        (self.repo / ".git/index.lock").unlink()
        (self.repo / ".git/objects/info").mkdir(exist_ok=True)
        (self.repo / ".git/objects/info/alternates").write_text("/elsewhere\n")
        self.assertIn("borrows git objects", self.go(ok=False))
        (self.repo / ".git/objects/info/alternates").unlink()
        cfg = self.repo / ".orchestrator/config.toml"
        old = cfg.read_text()
        cfg.write_text(re.sub(r"(?m)^#?\s*worktree_dir.*$", "", old).replace("[git]", '[git]\nworktree_dir = "/abs"', 1))
        self.assertIn("absolute path", self.go(ok=False))
        self.assertFalse(self.there.exists())
        self.assertFalse(self.locked())

    def test_go_and_unpack_need_a_terminal(self):
        for x in (["--to", "mini", "--go"], ["--unpack"]):
            self.assertIn("in your own terminal", self.loom("spool", *x, ok=False))

    def test_target_is_never_an_option(self):
        self.assertIn("takes what ssh accepts", self.loom("spool", "--to=-oProxyCommand=x", ok=False))


class MoveTests(SpoolCase):
    def busy(self):
        """A repo with every kind of unfinished work."""
        self.plan_two()
        sh("git add -A && git commit -qm plan", self.repo)
        sh("echo a > gone && git add gone && git commit -qm gone && git branch other && git reset -q --hard HEAD~1", self.repo)
        sh("echo stash >> README.md && git stash -q", self.repo)
        self.loom("shuttle", "auth/01")
        wt = self.wt("auth/01")
        (wt / ".weave").mkdir(exist_ok=True)
        (wt / ".weave/handover.md").write_text("NOT DONE\nhalf way\n")
        (wt / "src").mkdir(exist_ok=True)
        (wt / "src/half.py").write_text("x = 1\n")
        sh("printf 'node_modules/\\n.env\\n.venv/\\nbuild/\\n__pycache__/\\n' > .gitignore && git add .gitignore", self.repo)
        sh("echo edited >> README.md && echo new > 'new file.txt' && ln -s README.md link && printf x > run.sh && chmod 755 run.sh", self.repo)
        (self.repo / ".env").write_text(f"API_KEY={SECRET}\n")
        (self.repo / ".env").chmod(0o600)
        for d, f in (("node_modules/x", "i.js"), (".venv", "pyvenv.cfg"), ("build", "out")):
            (self.repo / d).mkdir(parents=True)
            (self.repo / d / f).write_text("x")
        sh(f"git remote add origin https://user:{SECRET}@example.invalid/x.git", self.repo)

    def test_everything_arrives_and_only_then_is_the_new_copy_live(self):
        self.busy()
        out = self.loom("spool", "--to", "mini")
        self.assertIn("node_modules", out)
        out = self.go()
        self.assertTrue(self.locked())
        self.assertFalse(self.locked(self.there))
        a, b = state_of(self.repo), state_of(self.there)
        self.assertEqual(a, b)
        self.assertEqual(len(b["stash"]), 1)
        wt = self.far / "proj.weave/auth-01"
        self.assertEqual(state_of(self.wt("auth/01")), state_of(wt))
        self.assertIn("src/", sh("git status --porcelain", wt))
        self.assertEqual(Path(sh("git rev-parse --path-format=absolute --git-common-dir", wt).strip()).resolve(), self.there / ".git")
        self.assertEqual(Path(sh("git rev-parse --path-format=absolute --git-common-dir", self.wt("auth/01")).strip()).resolve(), self.repo / ".git")
        self.assertIn(SECRET, (self.there / ".env").read_text())
        self.assertMode(self.there / ".env", 0o600)
        self.assertMode(self.there / "run.sh", 0o755)
        if not system.WINDOWS:              # where `ln -s` makes a copy
            self.assertEqual(os.readlink(self.there / "link"), "README.md")
        self.assertTrue((self.there / "build/out").exists())       # loom can't tell that it can be rebuilt
        self.assertFalse((self.there / "node_modules").exists())
        self.assertFalse((self.there / ".venv").exists())
        self.assertEqual([p.name for p in self.far.iterdir() if "incoming" in p.name], [])
        self.assertIn("/weave-run", out)
        self.assertIn("node_modules", out)
        self.assertIn("auth/01", self.far_loom("rethread", "--resume"))
        self.assertEqual(json.loads((self.there / ".orchestrator/STATE.json").read_text())["tickets"]["auth/01"]["state"], "PAUSED")

    def test_the_old_copy_refuses_changes_and_shows_things(self):
        self.go()
        for a in (["rethread"], ["warp"], ["tie"], ["shuttle", "auth/01"], ["weft"], ["mend"], ["unravel", "check", "guide", "X"], ["unravel", "new", "guide", "X"]):
            self.assertIn("this is a Test copy", self.loom(*a, ok=False))
        before = (self.repo / ".orchestrator/events.jsonl").read_bytes()
        self.assertIn("This is a Test copy", self.loom("pattern"))
        self.assertIn("Remove-Item -Recurse" if system.WINDOWS else "rm -rf", self.loom("spool"))
        self.loom("tapestry")
        self.loom("selvage", "--print")
        self.assertIn("This is a Test copy", (self.repo / ".orchestrator/STATUS.md").read_text())
        self.assertIn("moving from here would replace", self.loom("spool", "--to", "other", "--go", ok=False))
        self.assertEqual((self.repo / ".orchestrator/events.jsonl").read_bytes(), before)

    def test_fibre_in_a_locked_copy_records_nothing(self):
        self.go()
        before = (self.repo / ".orchestrator/events.jsonl").read_bytes()
        with mock.patch.dict(self.env, WEAVE_TICKET="auth/01"):
            self.loom("fibre", "tdd")
        self.assertEqual((self.repo / ".orchestrator/events.jsonl").read_bytes(), before)

    def test_a_break_at_each_step_leaves_the_old_copy_usable_and_a_rerun_finishes(self):
        self.busy()
        want = None
        for op, how in (("look", "before"), ("probe", "before"), ("id", "before"), ("have", "before"), ("recv", "before"), ("recv", "half"), ("recv", "after"),
                        ("check", "before"), ("check", "after"), ("place", "before"), ("place", "after"), ("gitcheck", "before"), ("gitcheck", "after")):
            with self.subTest(op=op, how=how):
                self.trouble(op, how)
                out = self.go(ok=False)
                self.assertFalse(self.locked(), out)
                self.assertFalse(self.there.exists(), out)
                self.loom("spool", "--to", "mini")
        want = state_of(self.repo)
        out = self.go()
        self.assertTrue(self.locked(), out)
        self.assertEqual(want, state_of(self.there))
        self.assertEqual(len(list((self.there / ".orchestrator/moves").glob("*.json"))), 1)

    def test_leftovers_of_a_broken_try_go(self):
        if system.WINDOWS:                                  # which lets nobody make a symlink
            (self.repo / "old-link").write_text("x")
        else:
            (self.repo / "old-link").symlink_to("README.md")
        (self.repo / "old-dir").mkdir()
        (self.repo / "old-dir/f").write_text("x")
        self.trouble("check", "before")
        self.go(ok=False)
        (self.repo / "old-link").unlink()
        system.rmtree(self.repo / "old-dir")
        out = self.go()
        self.assertNotIn("left from an earlier Move", out)
        self.assertFalse(os.path.lexists(self.there / "old-link"))
        self.assertFalse((self.there / "old-dir").exists())

    def test_a_worktree_without_its_dependencies_is_set_up_again(self):
        sh("echo node_modules/ > .gitignore && git add . && git commit -qm i", self.repo)
        self.plan_two()
        sh("git add -A && git commit -qm plan", self.repo)
        self.loom("shuttle", "auth/01")
        wt = self.wt("auth/01")
        (wt / "node_modules").mkdir()
        (wt / "node_modules/x").write_text("x")
        gd = Path(sh("git rev-parse --absolute-git-dir", wt).strip())
        (gd / F.SETUP_MARKER).write_text("{}")
        self.assertEqual(F.SETUP_MARKER, L.wtsetup.MARKER)
        self.go(answers="y\n\n")
        self.assertTrue((self.there / ".git/worktrees" / gd.name).exists())
        self.assertFalse((self.there / ".git/worktrees" / gd.name / F.SETUP_MARKER).exists())

    def test_two_at_once(self):
        with mock.patch.dict(os.environ, quick.home(self.base)), S.only_one(mock.Mock(orch=self.repo / ".orchestrator")):
            self.assertIn("another `weave copies move --go`", self.go(ok=False))

    def test_a_break_after_the_check_only_locks_on_the_rerun(self):
        for how in ("before", "after"):
            with self.subTest(how=how):
                self.trouble("finish", how)
                self.assertIn("may already be in place", self.go(ok=False))
                self.assertFalse(self.locked())
                self.ssh_log.write_text("")
                out = self.go()
                self.assertTrue(self.locked(), out)
                if how == "after":
                    self.assertNotIn("recv", self.ssh_log.read_text())
                self.unlock()
                system.rmtree(self.there)

    def test_a_changed_byte_on_arrival_is_sent_again_or_stops_the_move(self):
        self.trouble("recv", "run printf X | dd of=proj.incoming-*/0/README.md bs=1 conv=notrunc 2>/dev/null; "
                             "f=$(echo proj.incoming-*/0/README.md); printf X | dd of=\"$f\" bs=1 conv=notrunc 2>/dev/null")
        self.go()
        self.assertEqual((self.there / "README.md").read_text(), "hi\n")

    def test_files_that_change_during_the_copy_are_sent_again(self):
        self.trouble("recv", f"run echo late >> '{self.repo}/README.md'")
        self.assertIn("changed meanwhile", self.go())
        self.assertIn("late", (self.there / "README.md").read_text())

    def test_waits_for_enter_before_it_copies(self):
        self.go(answers="\x04", ok=False)      # end of input instead of Enter
        self.assertNotIn("recv", self.ssh_log.read_text())
        self.assertFalse(self.locked())


class ThereAlreadyTests(SpoolCase):
    def test_another_project_stops(self):
        self.there.mkdir()
        sh("git init -q -b main && git config user.email t@t && git config user.name t && echo z > z && git add . && git commit -qm z", self.there)
        self.assertIn("another project", self.loom("spool", "--to", "mini"))
        self.go("--set-aside", ok=False)
        self.assertEqual(sorted(p.name for p in self.there.iterdir()), [".git", "z"])
        self.go(to="mini:elsewhere/proj2")
        self.assertTrue((self.far / "elsewhere/proj2/README.md").exists())

    def clone_there(self):
        sh(f"git clone -q '{self.repo}' '{self.there}' && cd '{self.there}' && git config user.email t@t && git config user.name t "
           "&& git checkout -qb old-branch && echo only > only.txt && git add . && git commit -qm there && git checkout -q main "
           "&& echo dirty >> README.md && echo x > stray.txt && echo node_modules > .git/info/exclude && mkdir node_modules && echo d > node_modules/dep", self.base)

    def test_plan_names_what_only_the_other_copy_has(self):
        self.clone_there()
        out = self.loom("spool", "--to", "mini")
        self.assertIn("old-branch", out)
        self.assertIn("stray.txt", out)
        self.assertIn("uncommitted", out)
        self.assertIn("--set-aside", out)

    def test_set_aside(self):
        self.clone_there()
        out = self.go("--set-aside")
        kept = next(p for p in self.far.iterdir() if ".before-" in p.name)
        self.assertEqual((kept / "stray.txt").read_text(), "x\n")
        self.assertIn(kept.name, out)
        self.assertFalse((self.there / "stray.txt").exists())
        self.assertNotIn("old-branch", sh("git branch", self.there))

    def test_in_place_keeps_dependencies_and_no_old_branch_returns(self):
        self.clone_there()
        sh("printf 'node_modules\\n' > .gitignore && git add . && git commit -qm ignore", self.repo)
        self.go("--in-place")
        kept = next(p for p in self.far.iterdir() if ".before-" in p.name)
        self.assertEqual((self.there / "node_modules/dep").read_text(), "d\n")
        self.assertNotIn("old-branch", sh("git branch -a", self.there))
        self.assertIn("old-branch", sh("git branch -a", kept))
        self.assertEqual((kept / "stray.txt").read_text(), "x\n")
        self.assertIn("dirty", (kept / "README.md").read_text())
        self.assertEqual(state_of(self.repo), state_of(self.there))

    def test_a_failed_check_puts_the_old_folder_back(self):
        self.clone_there()
        before = state_of(self.there)
        self.trouble("place", "run git -C proj branch intruder")
        out = self.go("--in-place", ok=False)
        self.assertIn("its branches differ", out)
        self.assertEqual(before, state_of(self.there))
        self.assertTrue((self.there / "stray.txt").exists())
        self.assertTrue((self.there / "node_modules/dep").exists())
        self.assertFalse(self.locked())

    def test_moving_back(self):
        self.plan_two()
        sh("git add -A && git commit -qm plan", self.repo)
        self.go()
        self.far_loom("rethread", "--resume")
        self.far_loom("shuttle", "auth/01")
        wt = self.far / "proj.weave/auth-01"
        (wt / ".weave/handover.md").write_text("NOT DONE\nmore\n")
        sh("echo back >> README.md && git commit -qam back", self.there)
        out = self.back()
        self.assertIn("unchanged since", out)
        self.assertIn("using --in-place", out)
        self.assertFalse(self.locked())
        self.assertTrue(self.locked(self.there))
        self.assertIn("back", (self.repo / "README.md").read_text())
        self.assertTrue(self.wt("auth/01").exists())
        self.assertEqual(state_of(self.repo), state_of(self.there))
        self.assertEqual(len(list((self.repo / ".orchestrator/moves").glob("*.json"))), 1)   # the finished Move replaced the first
        self.assertEqual(len([r for r in F.refs_of(self.repo) if r.startswith(F.SPLIT_REFS)]), 2)
        self.loom("rethread", "--resume")

    def back(self, *args, answers="\n\n", **kw):
        (self.base / ".claude/skills").mkdir(parents=True, exist_ok=True)
        if not (self.base / ".claude/skills/weave").exists():
            quick.folder_link(self.base / ".claude/skills/weave", LOOM.parent.parent)
        return self.tty("spool", "--to", "book", *args, "--go", answers=answers, cwd=self.there, home=self.far, env={"FAR_HOME": str(self.base)}, **kw)

    def test_moving_back_onto_a_copy_that_was_worked_on(self):
        self.go()
        self.unlock()
        self.loom("rethread", "--resume")
        sh("echo mine > mine.txt && git add . && git commit -qm mine", self.repo)
        out = self.back(answers="\n\n")
        self.assertIn("commits only there, on: main", out)
        self.assertIn("using --set-aside", out)
        kept = next(p for p in self.base.iterdir() if p.name.startswith("proj.before-"))
        self.assertTrue((kept / "mine.txt").exists())


class RecordTests(SpoolCase):
    def setup_files(self):
        self.ticket("auth", 1, "Login form")
        (self.repo / ".gitignore").write_text(".env\nprivate.txt\n")
        sh("git add -A && git commit -qm plan && git branch tip && git checkout -q tip && echo t > t && git add t && git commit -qm t && git checkout -q main", self.repo)
        (self.repo / ".env").write_text(f"K={SECRET}\n")
        (self.repo / "private.txt").write_text(SECRET)
        (self.repo / "server.pem").write_text(SECRET)     # not ignored, but it looks like a secret
        (self.repo / "README.md").write_text("edited, not committed\n")
        (self.repo / "fresh.txt").write_text("new file\n")
        sh("git add fresh.txt", self.repo)

    def test_record_and_snapshot(self):
        self.setup_files()
        look = lambda: [sh(c, self.repo) for c in ("git status --porcelain=v2 --branch -- . ':!.orchestrator'", "git ls-files -s", "git branch -v")]  # noqa: E731
        before = look()
        self.go()
        self.assertEqual(before, look())
        r = next((self.repo / ".orchestrator/moves").glob("*.json"))
        self.assertEqual(r.read_bytes(), (self.there / ".orchestrator/moves" / r.name).read_bytes())
        self.assertMode(r, 0o600)
        self.assertMode(r.parent, 0o700)
        self.assertMode(self.there / ".orchestrator/moves", 0o700)
        self.assertNotIn(SECRET, r.read_text())
        d = json.loads(r.read_text())
        self.assertIn(".orchestrator/features/auth/issues/01-login_form.md", d["plans"])
        self.assertIn("0/.env", d["files"])
        self.assertEqual(d["events"], F.event_count(str(self.repo)))
        self.assertEqual(d["events"], F.event_count(str(self.there)))
        ev = (self.repo / ".orchestrator/events.jsonl").read_text()
        self.assertIn('"ev": "move"', ev)
        self.assertNotIn("mini", ev)
        for repo in (self.repo, self.there):
            ref = f"refs/weave/split/{d['id']}/main"
            self.assertEqual(sh(f"git show {ref}:README.md", repo), "edited, not committed\n")
            self.assertEqual(sh(f"git show {ref}:fresh.txt", repo), "new file\n")
            tree = sh(f"git ls-tree -r --name-only {ref}", repo).split()
            for f in (".env", "private.txt", "server.pem"):
                self.assertNotIn(f, tree)
            objects = subprocess.run("git cat-file --batch-all-objects --batch", shell=True, cwd=repo, capture_output=True).stdout
            self.assertNotIn(SECRET.encode(), objects)
        tip = sh("git rev-parse tip", self.there).strip()
        sh("git branch -D tip && git reflog expire --expire=now --all && git gc -q --prune=now", self.there)
        sh(f"git cat-file -e {tip}", self.there)
        sh(f"git init -q --bare '{self.base}/pushed.git' && git push -q --all '{self.base}/pushed.git'", self.there)
        self.assertNotIn("weave/split", sh("git for-each-ref", self.base / "pushed.git"))

    def test_mirror_remote_is_asked_about(self):
        sh("git remote add --mirror=push m /nowhere", self.repo)
        self.assertIn("mirror remote", self.loom("spool", "--to", "mini"))
        self.go(answers="n\n\n")
        self.assertFalse([r for r in F.refs_of(self.there) if r.startswith(F.SPLIT_REFS)])

    def test_plan_files_of_an_ignored_orchestrator(self):
        sh("echo .orchestrator/ > .gitignore && git rm -rq --cached .orchestrator && git add .gitignore && git commit -qm ignore", self.repo)
        self.ticket("auth", 1, "Login form")
        self.go()
        ref = next(r for r in F.refs_of(self.there) if r.startswith(F.SPLIT_REFS))
        self.assertIn("issues/01-login_form.md", sh(f"git ls-tree -r --name-only {ref}", self.there))

    def test_a_second_move_that_breaks_off_keeps_the_first_record(self):
        self.go()
        self.unlock()
        first = next((self.repo / ".orchestrator/moves").glob("*.json")).name
        self.trouble("gitcheck", "before")
        self.go("--set-aside", ok=False)
        self.assertTrue((self.repo / ".orchestrator/moves" / first).exists())
        self.assertTrue([r for r in F.refs_of(self.repo) if first[:-5] in r])

    def test_selvage_covers_carried_and_moves(self):
        out = self.loom("selvage", "--print")
        self.assertIn(".orchestrator/carried/**", out)
        self.assertIn(".orchestrator/moves/**", out)


class SessionTests(SpoolCase):
    def start(self):
        self.plan_two()
        sh("git add -A && git commit -qm plan", self.repo)
        self.loom("shuttle", "auth/01")

    def test_unknown_session_is_asked_about(self):
        self.start()
        out = self.go(answers="n\n", ok=False)
        self.assertIn("Is it closed?", out)
        self.assertIn("still running", out)
        self.assertNotIn("recv", self.ssh_log.read_text())
        self.go(answers="y\n\n")
        self.assertEqual(json.loads((self.there / ".orchestrator/STATE.json").read_text())["tickets"]["auth/01"]["state"], "PAUSED")

    def test_a_reviewers_ticket_keeps_its_state(self):
        self.start()
        wt = self.wt("auth/01")
        (wt / "src").mkdir(exist_ok=True)
        (wt / "src/login_form.py").write_text("x = 1\n")
        (wt / "tests").mkdir(exist_ok=True)
        (wt / "tests/test_login_form.py").write_text("def test_login_form(): pass\n")
        sh("git add -A && git commit -qm work", wt)
        (wt / ".weave/handover.md").write_text("DONE\nall of it\n")
        self.loom("collect", "auth/01")
        self.loom("inspect", "auth/01")
        self.loom("inspect", "auth/01", "--brief")
        self.go(answers="y\n\n")
        self.assertEqual(json.loads((self.there / ".orchestrator/STATE.json").read_text())["tickets"]["auth/01"]["state"], "AWAITING_VERIFICATION")

    def rows(self, state):
        return [{"id": "auth/01", "role": "implementer", "route": "herdr", "harness": "x", "model": "m", "ref": "r", "via": "", "state": state, "detail": ""}]

    def test_working_and_unreachable_block_and_are_never_offered(self):
        for state in ("working", "stopped", "unreachable"):
            api = mock.Mock(open_sessions=lambda lm, s=state: self.rows(s), session_text=L.session_text)
            with mock.patch.object(S, "ask", side_effect=AssertionError("asked")), self.assertRaises(S.SpoolError):
                S.settle_sessions(LM, api)

    def test_ended_is_collected_and_does_not_block(self):
        api = mock.Mock(open_sessions=lambda lm: self.rows("ended"), session_text=L.session_text)
        S.settle_sessions(LM, api)
        self.assertEqual(api.collect.call_args.kwargs["ended"], {"auth/01"})

    def test_work_left_on_a_worker_is_named(self):
        self.start()
        self.loom("snag", "auth/01", "--reason", "x")
        f = next((self.repo / ".orchestrator/features/auth/sessions").glob("01-*.json"))
        d = json.loads(f.read_text())
        f.write_text(json.dumps(dict(d, machine="studio", kept="2 uncommitted files")))
        self.assertIn("2 uncommitted files still on studio", self.loom("spool", "--to", "mini"))


LM = mock.Mock(every_record=lambda: [None], split=False)       # a repo with one record, as any without a Hub


class HubTests(SpoolCase):
    def test_a_hub_with_child_repos(self):
        for n in ("api", "web"):
            d = self.repo / n
            d.mkdir()
            sh(f"git init -q -b main && git config user.email t@t && git config user.name t && echo {n} > f && git add . && git commit -qm {n}", d)
        self.loom("warp", "--repo", "api=api", "--repo", "web=web")
        sh("git add -A . && git commit -qm hub", self.repo)
        sh("echo e >> f && git checkout -qb side && git worktree add -q ../user-wt main", self.repo / "api")
        self.go()
        for n in ("", "api", "web", "user-wt"):
            self.assertEqual(state_of(self.repo / n), state_of(self.there / n), n)
        self.assertTrue([r for r in F.refs_of(self.there / "web") if r.startswith(F.SPLIT_REFS)])


class OwnRecordsTests(SpoolCase):
    """A Hub whose repos keep their own records (ADR-0035): one Move takes them all, and its Split record says so."""

    def test_every_record_moves_and_the_split_record_covers_them(self):
        api = self.repo / "api"
        api.mkdir()
        sh("git init -q -b main && git config user.email t@t && git config user.name t && echo a > f && git add . && git commit -qm a", api)
        self.loom("warp", "--repo", "api=api")
        d = api / ".orchestrator/features/auth/issues"
        d.mkdir(parents=True)
        (d / "01-login.md").write_text("# 01: Login\n\n**What to build:** x\n\n**Blocked by:** None\n\n**Status:** ready-for-agent\n\n**Type:** code\n\n"
                                       "**Owns:** `f`\n\n**Size:** S\n\n**Risk:** low\n\n**Tier:** standard\n\n**Verify:**\n- `true`\n\n- [ ] works\n\n"
                                       "## Test contract\n\n- `test_x`: asserts it works.\n")
        self.loom("thread", "auth", "--approve", cwd=api)
        self.loom("braid", "launch", "--part", "api=auth")
        with open(api / ".git/info/exclude", "a") as fh:       # a record kept out of git still travels, snapshot included
            fh.write("/.orchestrator/\n")
        (api / ".orchestrator/claims/seat.seat").write_text("{}")
        self.go()
        self.assertEqual((self.there / "api/.orchestrator/events.jsonl").read_bytes(), (api / ".orchestrator/events.jsonl").read_bytes())
        self.assertFalse((self.there / "api/.orchestrator/claims/seat.seat").exists())
        rec = next(json.loads(p.read_text()) for p in (self.there / ".orchestrator/moves").glob("*.json") if p.name != "pending.json")
        ticket = "api/.orchestrator/features/auth/issues/01-login.md"
        self.assertEqual(rec["plans"][ticket], (self.repo / ticket).read_text())
        self.assertIn(".orchestrator/tasks/launch.md", rec["plans"])
        self.assertEqual(rec["records"], {"api/": F.event_count(str(api))})
        ref = rec["repos"]["0/api"]["snapshots"]["0/api"]
        self.assertIn("features/auth/issues/01-login.md", sh(f"git ls-tree -r --name-only {ref}", self.there / "api"))
        tops = [str(self.there), str(self.there) + ".weave"]
        self.assertEqual(F.changed_since(rec, tops), [])
        self.assertIn("on mini", self.loom("shuttle", "--frontier", cwd=api, ok=False))
        self.far_loom("rethread", "--resume")
        self.far_loom("shuttle", "auth/01", cwd=self.there / "api")
        self.assertIn("weave's history in api", F.changed_since(rec, tops))


class CarriedTests(SpoolCase):
    def setUp(self):
        super().setUp()
        (self.base / ".aws").mkdir()
        for n, t in (("config", "region=x"), ("credentials", SECRET), ("same", "same"), ("no", "no")):
            (self.base / ".aws" / n).write_text(t)
            (self.base / ".aws" / n).chmod(0o600)

    def unpack(self, answers, ok=True):
        return self.tty("spool", "--unpack", answers=answers, cwd=self.there, home=self.far, ok=ok)

    def test_signs(self):
        (self.repo / "main.tf").write_text('provider "aws" {}\n')
        (self.repo / "docker-compose.yml").write_text("services:\n  a:\n    image: x\n    volumes:\n      - ~/.aws:/root/.aws\n      - /etc/hosts:/h\n")
        sh("git add . && git commit -qm tf", self.repo)
        out = self.loom("spool", "--to", "mini")
        self.assertIn("--also ~/.aws", out)
        self.assertRegex(out, r"[/\\]etc[/\\]hosts")
        self.assertNotIn(SECRET, out)

    def test_carry_and_unpack(self):
        self.plan_two()
        (self.far / ".aws").mkdir()
        (self.far / ".aws/credentials").write_text("older")
        (self.far / ".aws/same").write_text("same")
        out = self.go("--also", str(self.base / ".aws"))
        self.assertIn("copies unpack", out)
        self.assertFalse((self.repo / ".orchestrator/carried").exists())
        c = self.there / ".orchestrator/carried"
        self.assertMode(c, 0o700)
        for p in c.rglob("*"):
            if p.is_file():
                self.assertMode(p, 0o600)
        self.assertNotIn(SECRET, (self.there / ".orchestrator/carried.json").read_text())
        self.assertEqual(sh("git status --porcelain -- .orchestrator/carried", self.there), "")
        self.far_loom("rethread", "--resume")
        c.chmod(0)         # as when `loom selvage` keeps an agent's loom out of the folder
        self.assertIn("copies unpack", self.far_loom("shuttle", "auth/01", ok=False))
        c.chmod(0o700)
        self.assertIn("wait to be put back", self.far_loom("pattern"))
        # config: new → yes. credentials: different → replace. no: new → no. same: nothing to ask. Then: delete the declined one? no
        self.unpack("y\ny\nn\nn\n")
        self.assertEqual((self.far / ".aws/config").read_text(), "region=x")
        self.assertEqual((self.far / ".aws/credentials").read_text(), SECRET)
        self.assertMode(self.far / ".aws/credentials", 0o600)
        self.assertEqual(next((self.far / ".aws").glob("credentials.before-*")).read_text(), "older")
        self.assertFalse((self.far / ".aws/no").exists())
        self.assertEqual(len(list((c / "files").iterdir())), 1)      # only the declined one
        self.far_loom("shuttle", "auth/01")                          # an answer, so Sessions start
        self.unpack("y\n")
        self.assertFalse(c.exists())
        self.assertIn("nothing is waiting", self.unpack(""))

    def test_only_from_home(self):
        self.assertIn("isn't under your home", self.loom("spool", "--to", "mini", "--also", r"C:\Windows\System32\drivers\etc\hosts" if system.WINDOWS else "/etc/hosts", ok=False))
        self.assertIn("holds it", self.loom("spool", "--to", "mini", "--also", str(self.base), ok=False))


FAKE_DOCKER = r'''#!{python}
"""docker for tests: each home folder is a daemon of its own; a volume is a folder with a labels.json beside it."""
import json, os, shutil, sys, tarfile
from pathlib import Path
d = Path(os.environ["HOME"]) / "docker-daemon"; (d / "v").mkdir(parents=True, exist_ok=True); (d / "c").mkdir(exist_ok=True)
a = sys.argv[1:]
def opts(flag): return [a[i + 1] for i, x in enumerate(a[:-1]) if x == flag]
def labels(n): return json.loads((d / f"{n}.labels").read_text())
def die(): sys.stderr.write("Error response from daemon: {secret}\n"); sys.exit(1)
if a[0] == "info": print("aarch64")
elif a[:2] == ["volume", "create"]:
    (d / "v" / a[-1]).mkdir(); (d / f"{a[-1]}.labels").write_text(json.dumps(dict(x.split("=", 1) for x in opts("--label"))))
elif a[:2] == ["volume", "inspect"]:
    if not (d / "v" / a[2]).exists(): die()
    print(json.dumps([{"Name": a[2], "Labels": labels(a[2]), "Driver": "local", "Options": None}]))
elif a[:2] == ["volume", "rm"]: shutil.rmtree(d / "v" / a[2]); (d / f"{a[2]}.labels").unlink()
elif a[:2] == ["volume", "ls"]: pass
elif a[0] == "import": sys.stdin.buffer.read()
elif a[0] == "create":
    cid = f"c{len(list((d / 'c').iterdir()))}{os.getpid()}"; (d / "c" / cid).write_text(opts("-v")[0].split(":")[0]); print(cid)
elif a[0] == "rm": (d / "c" / a[1]).unlink()
elif a[0] == "rmi": pass
elif a[0] == "ps":
    f = d / "held.json"; held = json.loads(f.read_text()) if f.exists() else {}
    print("\n".join(held.get(opts("--filter")[0].split("=", 1)[1], [])))
elif a[0] == "cp":
    if a[-1] == "-":
        v = d / "v" / (d / "c" / a[1].split(":")[0]).read_text()
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as t: t.add(v, "v")
    else:
        v = d / "v" / (d / "c" / a[-1].split(":")[0]).read_text()
        if (d / "break-cp").exists(): (d / "break-cp").unlink(); sys.stdin.buffer.read(); die()
        with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as t:
            for m in t:
                m.name = m.name[1:].lstrip("/") or "."
                t.extract(m, v, filter="fully_trusted")
elif a[0] == "compose" and "config" in a:
    print(json.dumps({"name": "proj", "volumes": {"db": {"name": "proj_db"}, "shared": {"name": "shared", "external": True}}}))
elif a[0] == "compose": print("[]")
else: die()
'''


class VolumeTests(SpoolCase):
    def setUp(self):
        super().setUp()
        self.program("docker", FAKE_DOCKER)
        (self.repo / "docker-compose.yml").write_text("services:\n  a:\n    image: x\nvolumes:\n  db:\n  shared:\n    external: true\n")
        sh("git add . && git commit -qm compose", self.repo)
        for v in ("proj_db", "shared"):
            self.volume(self.base, v, "mine", {"com.docker.compose.project": "proj", "com.docker.compose.volume": "db"})

    def daemon(self, home):
        return home / "docker-daemon"

    def volume(self, home, name, text, labels):
        v = self.daemon(home) / "v" / name
        v.mkdir(parents=True)
        (v / "data").write_text(text)
        (v / "data").chmod(0o640)
        (self.daemon(home) / f"{name}.labels").write_text(json.dumps(labels))

    def test_plan_names_them(self):
        out = self.loom("spool", "--to", "mini")
        self.assertIn("proj_db · not included", out)
        self.assertIn("never copied: shared", out)
        self.assertIn("must keep its name", self.loom("spool", "--to", "mini:elsewhere", "--volumes"))

    def test_volumes_arrive_with_their_labels(self):
        self.go("--volumes")
        v = self.daemon(self.far)
        self.assertEqual((v / "v/proj_db/data").read_text(), "mine")
        self.assertMode(v / "v/proj_db/data", 0o640)
        self.assertEqual(json.loads((v / "proj_db.labels").read_text())["com.docker.compose.project"], "proj")
        self.assertEqual([p.name for p in (v / "v").iterdir()], ["proj_db"])
        self.assertEqual(list((v / "c").iterdir()), [])
        self.assertIn("docker volume rm proj_db", self.loom("spool"))

    def test_a_running_stack_is_refused_and_named(self):
        (self.daemon(self.base) / "held.json").write_text('{"proj_db": ["proj-db-1"]}')
        self.assertIn("docker compose -p proj stop", self.go("--volumes", ok=False))
        self.assertNotIn("recv", self.ssh_log.read_text())

    def test_one_in_the_way_is_kept_and_comes_back_when_the_move_fails(self):
        self.volume(self.far, "proj_db", "theirs", {"x": "y"})
        v = self.daemon(self.far)
        for how in ("before", "after"):
            with self.subTest(how=how):
                self.trouble("volplace", how)
                self.go("--volumes", ok=False)
                self.assertEqual((v / "v/proj_db/data").read_text(), "theirs")
                self.assertEqual(json.loads((v / "proj_db.labels").read_text()), {"x": "y"})
                self.assertEqual([p.name for p in (v / "v").iterdir()], ["proj_db"])
                self.assertFalse(self.there.exists())
                self.assertFalse(self.locked())
        self.go("--volumes")
        self.assertEqual((v / "v/proj_db/data").read_text(), "mine")
        kept = next(p for p in (v / "v").iterdir() if "before" in p.name)
        self.assertEqual((kept / "data").read_text(), "theirs")

    def test_a_failed_volume_copy_stops_the_move_quietly(self):
        self.daemon(self.far).mkdir(parents=True)
        (self.daemon(self.far) / "break-cp").touch()
        out = self.go("--volumes", ok=False)
        self.assertIn("docker cp failed", out)
        self.assertFalse(self.there.exists())
        self.assertEqual(list((self.daemon(self.far) / "v").iterdir()), [])


class FarTests(unittest.TestCase):
    """The receiver by itself."""
    def test_names_that_leave_the_folder_are_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            os.makedirs(f"{d}/0")
            quick.link(Path(d, "0/out"), "/tmp")
            for bad in ("/etc/x", "../x", "0/../../x", "0//x", "x/y", "0/out/x"):
                with self.assertRaises(F.Far, msg=bad):
                    F.inside(d, bad)
            F.inside(d, "0/fine")


class PackagesTests(unittest.TestCase):
    def test_packages_built_for_one_system_are_known(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for x in ("ios/Pods", "web/vendor/bundle", "other/Pods", "lib/vendor/bundle"):
                (d / x).mkdir(parents=True)
            (d / "ios/Podfile").touch()
            (d / "web/Gemfile").touch()
            self.assertEqual([F.is_cache(str(d / x)) for x in ("ios/Pods", "web/vendor/bundle", "other/Pods", "lib/vendor/bundle")], ["packages", "packages", "", ""])


if __name__ == "__main__":
    unittest.main()


class OtherSystemTests(SpoolCase):
    """The other computer says that it runs another system (ADR-0041)."""

    def setUp(self):
        super().setUp()
        if system.WINDOWS:
            self.skipTest("a played Linux needs a Unix shell")
        self.env["FAR_SYSTEM"] = "Darwin" if system.NAME == "linux" else "Linux"

    def packages(self, *scripts):
        (self.repo / ".gitignore").write_text("node_modules/\n")
        (self.repo / "node_modules").mkdir()
        (self.repo / "node_modules/x.node").write_text("built here")
        if scripts:
            (self.repo / "t3.json").write_text(json.dumps({"scripts": [{"name": n, "command": c, "runOnWorktreeCreate": True} for n, c in scripts]}))
        self.plan_two()
        sh("git add -A && git commit -qm setup", self.repo)

    def test_packages_stay_and_the_setup_steps_run_there(self):
        self.packages(("install", "mkdir -p node_modules && uname > node_modules/made"))
        self.loom("shuttle", "auth/01")
        self.assertIn("left out, since mini runs another system: installed packages", self.loom("spool", "--to", "mini"))
        out = self.go(answers="y\n\n")
        self.assertIn("the project: install: done", out)
        self.assertIn("worktree auth-01: done", out)
        self.assertIn("left out: installed packages, which the project's setup steps bring back: node_modules", out)
        for d in (self.there, self.far / "proj.weave/auth-01"):
            self.assertTrue((d / "node_modules/made").exists())
            self.assertFalse((d / "node_modules/x.node").exists())
        self.assertFalse((self.repo / "node_modules/made").exists())

    def test_a_setup_step_that_fails_doesnt_undo_the_move(self):
        self.packages(("install", f"echo {SECRET[:4]}oops; exit 3"))
        out = self.go()
        self.assertTrue(self.locked())
        self.assertIn("the project: install: failed (exit 3)", out)
        self.assertNotIn("oops", out)
        self.assertRegex(out, r"copies set-up")
        said = self.there / ".orchestrator/moves/set-up.txt"
        self.assertIn("oops", said.read_text())
        self.assertMode(said, 0o600)
        self.assertNotIn("set-up", sh("git status --porcelain -uall", self.there))

    def test_a_project_without_setup_steps_says_so(self):
        self.packages()
        self.assertIn("it names no setup steps (t3.json), so install its packages yourself", self.go())

    def test_the_same_system_runs_no_setup(self):
        del self.env["FAR_SYSTEM"]
        self.packages(("install", "touch node_modules/made"))
        out = self.go()
        self.assertNotIn("another system", out)
        self.assertNotIn("setting the project up", out)


class OtherSystemVolumeTests(VolumeTests):
    def setUp(self):
        super().setUp()
        if system.WINDOWS:
            self.skipTest("a played Linux needs a Unix shell")
        self.env["FAR_SYSTEM"] = "Darwin" if system.NAME == "linux" else "Linux"

    def test_docker_data_is_left_out_and_listed(self):
        out = self.loom("spool", "--to", "mini", "--volumes")
        self.assertIn("left out, since mini runs another system: Docker volumes: proj_db", out)
        self.assertNotIn("add `--volumes`", out)
        out = self.go("--volumes")
        self.assertIn("left out: Docker volumes: proj_db", out)
        self.assertFalse((self.daemon(self.far) / "v/proj_db").exists())
        self.assertFalse(self.locked(self.there))


for _name in [n for n in dir(VolumeTests) if n.startswith("test_")]:       # those are for two computers of one system
    setattr(OtherSystemVolumeTests, _name, None)


class WindowsViewTests(unittest.TestCase):
    """What a copy on Windows says of its files, and what Windows can't hold. None of it needs a Windows to be checked."""

    def test_only_text_that_git_converts_is_read_as_git_has_it(self):
        row = lambda mode, index, work, attr, name: f"{mode} {'0' * 40} 0\ti/{index:<5} w/{work:<5} attr/{attr:<17}\t{name}"  # noqa: E731
        listed = "\0".join([row("100644", "lf", "crlf", "", "a"), row("100755", "lf", "crlf", "", "run me.sh"), row("100644", "crlf", "crlf", "", "stays"),
                            row("100644", "-text", "-text", "", "pic"), row("100644", "lf", "crlf", "text=auto", "auto"), row("100644", "lf", "lf", "-text", "raw"),
                            row("100644", "lf", "crlf", "text eol=crlf", "x.bat"), row("120000", "", "", "", "link"), ""])
        self.assertEqual(F.view_of(listed, True), {"a": " text", "run me.sh": "run text", "auto": " text", "link": "link"})
        self.assertEqual(F.view_of(listed, False), {"run me.sh": "run", "auto": " text", "link": "link"})

    def test_modes_for_what_comes_from_windows(self):
        for rel, how, folder, want in (("a.py", "", False, 0o644), ("run.sh", "run", False, 0o755), (".env", "", False, 0o600), ("k/x.pem", "", False, 0o600), ("d", "", True, 0o755),
                                       (".orchestrator/moves", "", True, 0o700), (".orchestrator/moves/x.json", "", False, 0o600), (".git/hooks/pre-commit", "", False, 0o755),
                                       (".git/hooks/x.sample", "", False, 0o644), (".git/objects/aa/b", "", False, 0o444), (".git/config", "", False, 0o644)):
            self.assertEqual(F.unix_mode(rel, how, folder), want, rel)

    def here(self, *rels, on="Darwin", far="Windows"):
        h = S.Here.__new__(S.Here)
        h.system, h.far, h.walks = on, far, [{"files": {r: ["f", 0o644, 0, 0, ""] for r in rels}, "repos": [], "linked": []}]
        return h

    def test_names_windows_cant_hold_stop_the_move(self):
        d = {"long": False, "folder": "C:/Users/me/proj"}
        self.assertEqual(self.here("a.py", "con_x/b", ".git/refs/heads/x").stops_for(d), [])
        for bad in ("a:b", "what?", "x/ends.", "x/ends ", "aux", "sub/NUL.txt", 'q"q', "a\\b"):
            self.assertIn("can't hold these names", " ".join(self.here(bad).stops_for(d)), bad)
        self.assertIn("up to 259", " ".join(self.here("d/" * 130 + "f").stops_for(d)))
        self.assertEqual(self.here("d/" * 130 + "f").stops_for(dict(d, long=True)), [])
        self.assertIn("upper and lower case", " ".join(self.here("A", "a", on="Linux").stops_for(d)))
        self.assertIn("a Mac can't hold", " ".join(self.here("A", "a", on="Linux", far="Darwin").stops_for(d)))
        self.assertEqual(self.here("a:b", far="Linux").stops_for(d), [])

    def test_the_command_for_windows_reads_the_same_in_cmd_and_powershell(self):
        ssh = S.Ssh.__new__(S.Ssh)
        ssh.system, ssh.python = "Windows", r"C:\Py\python.exe"
        c = ssh.far("probe")
        self.assertRegex(c, r"""^C:\\Py\\python\.exe -c "exec\(bytes\.fromhex\('[0-9a-f]+'\)\)" probe$""")
        self.assertEqual(bytes.fromhex(re.search(r"'([0-9a-f]+)'", c)[1]).decode(), S.BOOT)

    def test_a_worktree_is_joined_again_whatever_system_its_paths_came_from(self):
        import tempfile
        for was in ("C:/Users/me/proj/.git/worktrees/x", r"D:\w\x", "/Users/me/proj/.git/worktrees/x"):
            with tempfile.TemporaryDirectory() as d:
                repo, wt = Path(d, "r"), Path(d, "w")
                (repo / ".git/worktrees/x").mkdir(parents=True)
                wt.mkdir()
                (wt / ".git").write_text(f"gitdir: {was}\n")
                (repo / ".git/worktrees/x/gitdir").write_text("../../../../w/.git\n")
                F.join(str(repo), str(wt), "x")
                self.assertEqual((wt / ".git").read_text(), f"gitdir: {quick.slash(repo / '.git' / 'worktrees' / 'x')}\n")
                self.assertEqual((repo / ".git/worktrees/x/gitdir").read_text(), "../../../../w/.git\n")     # a relative one is right already


# ---------------------------------------------------------------- the words a person reads (v0.34)

import ast  # noqa: E402

import names as N  # noqa: E402
import share_out  # noqa: E402
import workspace  # noqa: E402
import leads  # noqa: E402
import machines  # noqa: E402

OWNED = ("spool", "spool_far", "switch", "live", "lend", "share_out", "copies", "mark", "rejoin", "rejoin_build", "rejoin_diff",
         "machines", "helper", "outpost", "mail", "hubs", "leads", "workspace", "rehome")
SECOND_RUN = "names.Offer reads the old command off this line to choose its yes/no question, and test_ask_once.py compares it"
# (module, text or command, why it keeps the old name)
KEPT = (
    ("spool", "spool … --go", SECOND_RUN),
    ("switch", "spool … --go", SECOND_RUN),
    ("rejoin", "spool … --go", SECOND_RUN),
    ("share_out", "Nothing has changed. To lend them all: loom lend --suggest --yes", SECOND_RUN),
    ("helper", "`loom treadle`", "not said: the words of system.timer_note() that this line replaces"),
)
COMMANDS = ("loom_cmd", "outside_cmd", "let_go", "there", "loom")


def printed(module: str):
    """(line, text) for each string in a module that a person may read: not docstrings, and not the texts of briefs."""
    tree = ast.parse(Path(S.__file__).with_name(f"{module}.py").read_text(encoding="utf-8"))
    skip: set[int] = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr):
            skip.add(id(n.body[0].value))
        if isinstance(n, ast.FunctionDef) and (n.name in ("brief", "brief_lines") or n.name.endswith("_brief")):
            skip |= {id(k) for k in ast.walk(n)}
    for n in ast.walk(tree):
        if id(n) in skip:
            continue
        if isinstance(n, ast.JoinedStr):
            skip |= {id(v) for v in n.values}
            yield n.lineno, "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            yield n.lineno, n.value


def typed(parts: list) -> list[list[str]]:
    """The words these parts of a call can put together: one list for each side of an `a if b else c`. What isn't written out is left out."""
    out = [[]]
    for p in parts:
        if isinstance(p, ast.Constant):
            more = [[p.value]] if isinstance(p.value, str) else [[]]
        elif isinstance(p, ast.Starred):
            more = typed([p.value])
        elif isinstance(p, ast.IfExp):
            more = typed([p.body]) + typed([p.orelse])
        elif isinstance(p, (ast.List, ast.ListComp)):
            more = typed(p.elts if isinstance(p, ast.List) else [p.elt])
        else:
            more = [[]]
        out = [a + b for a in out for b in more]
    return out


def built(module: str):
    """(line, words) for each command put together from parts, such as `loom_cmd(loom, "spool", "--live")`."""
    tree = ast.parse(Path(S.__file__).with_name(f"{module}.py").read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in COMMANDS:
            for words in typed(n.args):
                if words:
                    yield n.lineno, words
        elif isinstance(n, ast.List) and n.elts and isinstance(n.elts[0], ast.Constant) and n.elts[0].value in N.OLD:
            yield from ((n.lineno, words) for words in typed([n]))


class PlainWordsTests(unittest.TestCase):
    def test_named_commands_exist(self):
        olds = "|".join(sorted(map(re.escape, N.OLD - {"help", "update", "unravel"}), key=len, reverse=True))
        old_name = re.compile(rf"\bloom (?:(?:{olds})\b(?!\.py)|\{{)")
        new_words = {r.words.split()[0] for r in N.rows() if r.words and r.layer != N.CHAT}
        kept = {(m, t) for m, t, _ in KEPT}
        wrong, used = [], set()
        for m in OWNED:
            for line, text in printed(m):
                if old_name.search(text):
                    used.add((m, text))
                    if (m, text) not in kept:
                        wrong.append(f"{m}:{line} old name: {text!r}")
                for quoted, bare in re.findall(r"`weave ([^`]+)`|\bweave ([a-z-]+[^`.;:,()\n]*)", text):
                    words = (quoted or bare).split()
                    if quoted or words[0] in new_words and words[0] not in ("review", "status", "map", "pause", "resume", "update", "help"):
                        if not self._exists(words):
                            wrong.append(f"{m}:{line} no such command: weave {' '.join(words)}")
            for line, words in built(m):
                if words[0] in N.OLD:
                    said = f"{words[0]} … --go" if words[-1] == "--go" else " ".join(words)      # a second run, with what was typed before
                    used.add((m, said))
                    if (m, said) not in kept:
                        wrong.append(f"{m}:{line} old name: {said}")
                elif not self._exists(words):
                    wrong.append(f"{m}:{line} no such command: {' '.join(words)}")
        self.assertEqual(wrong, [])
        self.assertEqual(kept - used, set(), "an exception that is no longer needed")

    def _exists(self, words: list[str]) -> bool:
        """Is this a command of the table, with no word after it where it takes none?"""
        rows = [r for r in N.rows() if r.words and r.layer != N.CHAT]
        row = max((r for r in rows if not r.option and words[:len(r.words.split())] == r.words.split()), key=lambda r: len(r.words.split()), default=None)
        if words[0] == "{}":
            return True
        if not row:
            return False
        rest = words[len(row.words.split()):]
        if rest and not rest[0].startswith(("-", "{")) and not N.takes_a_word(row):
            return False
        return True

    def test_texts_use_the_new_words(self):
        old = re.compile(r"\bHarness(?:es)?\b|\bHosts?\b|\bHubs?\b|(?<![\"/])\bhubs?\b(?![\"/])|\b[Uu]nattended (?:run|Session)s?\b|\bProvisional\b|\bParked\b|\bAllowances?\b")
        wrong = [f"{m}:{line} {text!r}" for m in OWNED for line, text in printed(m) if " " in text and old.search(text)]
        self.assertEqual(wrong, [])

        meaning = {"group of repos": "one folder over several git repos that belong together",
                   "plan limit": "what is left of your subscription until it resets",
                   "agent": "the AI that does the work, such as Claude Code, Codex or Antigravity"}
        split = share_out.render(share_out.Plan(local_allowances={"codex": {"windows": []}}), now=0)
        grouped = "\n".join(workspace.plan_text({"hub": "/x/shop", "in_place": True, "repairs": [], "hub_is_repo": False,
                                                 "gitignore": ["/api/"], "repos": [{"name": "api"}], "pins": {}, "adopts": ["api"], "notes": [], "moves": []}))
        none = machines.no_harness(machines.Machine("mini"), [], False)
        for answer, word in ((split, "plan limit"), (grouped, "group of repos"), (none, "agent")):
            self.assertIn(word, answer.lower())
            self.assertEqual(answer.count(meaning[word]), 1, answer)
        for m in OWNED:
            for line, text in printed(m):
                for said in meaning.values():
                    self.assertLessEqual(text.count(said), 1, f"{m}:{line}")
