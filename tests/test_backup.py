"""v0.34: what goes into a backup (docs/proposals/v0-34.md, section 2). Every secret here is made up.
Run: python3 -m unittest discover -s tests -p "test_backup.py"

These tests say what a backup holds, not how: `Inside` reads loose files, archives, git bundles, packs and repos alike.
What they take as given, beside `make(loom, place)`, `listed(place)` and `drop(place, backup)`:
  - a backup is one folder somewhere under `place`, with files that hold the SHA-256 of what is in it, in hex
  - `listed` gives the finished backups of a place, and each of them can be given to `drop` as it is
  - `make(loom, place, add=[NAME])` is how the user adds a secret file, named from the project's folder
  - what `make` names, it prints, returns, raises or has in what `listed` gives
"""
from __future__ import annotations

import contextlib
import fnmatch
import gzip
import hashlib
import inspect
import io
import json
import os
import random
import select
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import quick
from test_loom import LoomTestCase, sh

import allowance  # noqa: E402  (quick put the scripts folder on sys.path)
import hidden  # noqa: E402
import loom as L  # noqa: E402
import system  # noqa: E402

SCRIPTS = Path(L.__file__).resolve().parent
VALUE = "madeup-51c0ffee77"                     # in an ignored file
OTHER = "madeup-0ddba11c0de"
AWS = "AKIA" + "MADEUP" + "0123456789"          # the shape of a key, in files with harmless names
PEM = "-----BEGIN " + "PRIVATE KEY-----\n{}\n-----END " + "PRIVATE KEY-----\n"


def words(x, seen=()) -> str:
    """Every text in what a function gave back, whatever it is made of."""
    if id(x) in seen:
        return ""
    seen = (*seen, id(x))
    if isinstance(x, bytes):
        return x.decode("utf-8", "replace")
    if isinstance(x, dict):
        return "\n".join(words(v, seen) for kv in x.items() for v in kv)
    if isinstance(x, (list, tuple, set, frozenset)):
        return "\n".join(words(v, seen) for v in x)
    return "\n".join([str(x), *(words(v, seen) for v in getattr(x, "__dict__", {}).values())])


# Runs `make` in a process of its own, which can be ended at any step, watched, or told who started it.
DRIVER = '''
import json, os, sys
how = json.loads(sys.argv[1])
sys.path.insert(0, how["scripts"])
import backup, hubs, spool
import loom as L

place, tmp = how["place"], how.get("tmp", "")
WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT
CHANGES = {"os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.link", "os.symlink", "os.chmod", "os.truncate"}

def here(p, tops):
    if isinstance(p, bytes):
        p = os.fsdecode(p)
    return isinstance(p, (str, os.PathLike)) and any(os.path.abspath(p).startswith(t) for t in tops if t)

def on_step(do, always=False):
    """`do` is called before each change to a file in the place, each program that is started, and each write."""
    busy = []
    def step():
        if not busy:
            busy.append(1)
            try:
                do()
            finally:
                busy.clear()
    def hook(name, args):
        if name == "subprocess.Popen" and always or name in CHANGES and any(here(a, (place, tmp)) for a in args[:2]) \\
                or name == "open" and isinstance(args[2], int) and args[2] & WRITES and here(args[0], (place, tmp)):
            step()
    def profile(frame, event, arg):
        if event == "c_call" and getattr(arg, "__name__", "") in ("write", "writelines", "close", "__exit__", "fsync", "truncate"):
            me = getattr(arg, "__self__", None)
            if arg.__name__ == "fsync" or me is os or here(getattr(me, "name", None), (place, tmp)):
                step()
    sys.addaudithook(hook)
    sys.setprofile(profile)

if how["mode"] == "end":
    n = [0]
    def end():
        n[0] += 1
        if n[0] == how["at"]:
            os._exit(9)
    on_step(end, always=True)

if how["mode"] == "watch":
    os.umask(0)
    open_to_all = set()
    def look():
        for top in (place, tmp):
            for d, subs, files in os.walk(top):
                for x in list(subs) + files:
                    p = os.path.join(d, x)
                    try:
                        wide = os.lstat(p).st_mode & 0o077 and not os.path.islink(p)
                    except OSError:
                        continue
                    if wide:
                        open_to_all.add(p)
                        # what is inside a folder that is private can't be reached
                    elif x in subs:
                        subs.remove(x)
    on_step(look, always=True)

if how["mode"] == "wide":            # a disk that keeps no permissions, such as a memory stick
    os.umask(0)
    real_open, real_mkdir = os.open, os.mkdir
    os.open = lambda p, flags, mode=0o777, **kw: real_open(p, flags, 0o666, **kw)
    os.mkdir = lambda p, mode=0o777, **kw: real_mkdir(p, 0o777, **kw)
    os.chmod = os.fchmod = lambda *a, **kw: None
    os.umask = lambda mask: 0

if how["mode"] == "change":
    seen = []
    def change():
        seen.append(1)
        if len(seen) == how["at"]:
            with open(how["file"], "w") as f:
                f.write(how["text"])
    on_step(change, always=True)

if "above" in how:                   # the agent that runs these tests isn't above what they try as the user
    hubs.above = lambda: [hubs.Proc(1, name, "") for name in how["above"]]
if how.get("terminal"):              # on Windows, where a test can't give a terminal
    spool.terminal = lambda: True

rc = 0
try:
    got = backup.make(L.Loom(root=how["root"]), how_place := __import__("pathlib").Path(place), **how.get("more", {}))
    print(words(got))
    print(words(list(backup.listed(how_place))))
except (Exception, SystemExit) as exc:
    print("REFUSED", type(exc).__name__, exc)
    rc = 3
sys.setprofile(None)
if how["mode"] == "end":
    print("STEPS", n[0])
if how["mode"] == "watch":
    look()
    print("OPEN", json.dumps(sorted(open_to_all)))
sys.exit(rc)
'''


class Inside:
    """All that can be got out of a backup, by someone who has the remote too."""

    def __init__(self, folder: Path, scratch: Path, remote: Path | None = None):
        self.files = {p: p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()}
        self.size = sum(map(len, self.files.values()))
        self.parts: dict[Path, list[bytes]] = {}        # a file → what it holds
        self.oids: set[str] = set()
        self.git = scratch
        if scratch.exists():
            system.rmtree(scratch)
        sh(f"git clone -q --bare {system.quote(remote)} {system.quote(scratch)}" if remote else f"git init -q --bare {system.quote(scratch)}", folder)
        repos = [p.parent for p in folder.rglob("HEAD") if (p.parent / "objects").is_dir()]
        late = []
        for p, raw in self.files.items():
            self.parts[p] = [str(p.relative_to(folder)).encode()]
            if not any(p.is_relative_to(r) for r in repos):
                late += [(p, x) for x in self.open(p, raw)]
        for r in repos:
            self.parts[r / "HEAD"] += self.objects(r)[1]
        while late:             # a bundle can need the commits of another one
            left = [(p, x) for p, x in late if not self.take(p, x)]
            if len(left) == len(late):
                raise AssertionError(f"git can't read what is in {[str(p) for p, _ in left]}")
            late = left

    def open(self, p: Path, raw: bytes, deep: int = 0) -> list[bytes]:
        """Puts what a file holds into `parts`. Returns the bundles and packs in it."""
        self.parts[p].append(raw)
        if raw.startswith((b"# v2 git bundle", b"# v3 git bundle", b"PACK")):
            return [raw]
        inner = []
        if deep < 4:
            with contextlib.suppress(tarfile.TarError, zipfile.BadZipFile, EOFError, OSError):
                if raw.startswith(b"PK"):
                    with zipfile.ZipFile(io.BytesIO(raw)) as z:
                        inner = [(n, z.read(n)) for n in z.namelist()]
                elif raw.startswith(b"\x1f\x8b"):
                    inner = [("", gzip.decompress(raw))]
                elif len(raw) >= 512 and raw[257:262] == b"ustar" or p.suffix == ".tar":
                    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                        inner = [(m.name, t.extractfile(m).read() if m.isfile() else b"") for m in t]
        out = []
        for name, data in inner:
            self.parts[p].append(name.encode())
            out += self.open(p, data, deep + 1)
        return out

    def objects(self, repo: Path, known: frozenset = frozenset()) -> tuple[set[str], list[bytes]]:
        ask = lambda *a, stdin=b"": subprocess.run(["git", "--git-dir", str(repo), "cat-file", *a], input=stdin, capture_output=True, check=True).stdout  # noqa: E731
        new = [x for x in ask("--batch-all-objects", "--batch-check=%(objectname)").decode().split() if x not in known]
        self.oids |= set(new)
        return set(new), [ask("--batch", stdin="\n".join(new).encode() + b"\n")] if new else []

    def take(self, p: Path, raw: bytes) -> bool:
        before = frozenset(subprocess.run(["git", "--git-dir", str(self.git), "cat-file", "--batch-all-objects", "--batch-check=%(objectname)"],
                                          capture_output=True, check=True).stdout.decode().split())
        f = self.git / "taken"
        f.write_bytes(raw)
        argv = ["index-pack", "--stdin", "--fix-thin"] if raw.startswith(b"PACK") else ["bundle", "unbundle", str(f)]
        r = subprocess.run(["git", "--git-dir", str(self.git), *argv], cwd=self.git, input=raw if raw.startswith(b"PACK") else b"", capture_output=True)
        if r.returncode:
            return False
        self.parts[p] += self.objects(self.git, before)[1]
        return True

    def has(self, text: str) -> bool:
        return any(text.encode() in x for xs in self.parts.values() for x in xs)

    def holders(self, texts) -> list[Path]:
        return [p for p, xs in self.parts.items() if any(t.encode() in x for t in texts for x in xs)]


def tree(top: Path, but=()) -> dict:
    """Each file, folder and link under `top`, with what is in it."""
    out = {}
    for d, subs, files in os.walk(top):
        for x in subs + files:
            p = Path(d, x)
            rel = p.relative_to(top).as_posix()
            if rel not in but:
                out[rel] = os.readlink(p) if p.is_symlink() else "" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class BackupTests(LoomTestCase):
    def setUp(self):
        super().setUp()
        import backup               # here, so that each test says for itself that the module is missing
        self.backup = backup
        self.base = Path(os.path.realpath(self.base))
        self.repo = self.base / "proj"
        self.place, self.origin, self.wt1 = self.base / "disk", self.base / "origin.git", self.base / "proj.weave" / "auth-01"
        self.place.mkdir()
        agents = (*allowance.SESSION_ENV, "GROK_*", "WEAVE_*", "OPENCODE", "HERMES_AGENT")
        self.env = {k: v for k, v in self.env.items() if not any(fnmatch.fnmatch(k, g) for g in agents)}
        self.env["GIT_ALLOW_PROTOCOL"] = "file"         # nothing here reaches for a network
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))

    # ------------------------------------------------ the project

    def put(self, rel: str, text: str, top: Path | None = None) -> Path:
        p = (top or self.repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def commit(self, rel: str, text: str, top: Path | None = None) -> str:
        """One file in one commit; its name."""
        self.put(rel, text, top)
        sh(f"git add -f -- {system.quote(rel)} && git commit -qm {system.quote('add ' + rel)}", top or self.repo)
        return sh("git rev-parse HEAD", top or self.repo).strip()

    def pushed(self) -> None:
        """All there is so far goes to a remote."""
        sh("git add -A && git commit -qm weave", self.repo)
        sh(f"git init -q --bare -b main {system.quote(self.origin)} && git remote add origin {system.quote(self.origin)} && git push -q origin main", self.repo)

    def work(self) -> tuple[list[str], list[str]]:
        """Work of every kind that no remote has: what must be found in a backup, and the commits."""
        commits = [self.commit("committed.txt", "text-committed\n")]
        sh("git checkout -qb idea-never-pushed", self.repo)
        commits.append(self.commit("branch.txt", "text-on-a-branch\n"))
        sh("git checkout -q main", self.repo)
        self.put("README.md", "text-stashed\n")
        sh("git stash push -q", self.repo)
        commits.append(sh("git rev-parse stash@{0}", self.repo).strip())
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        commits.append(self.commit("ticket.txt", "text-of-a-ticket\n", self.wt1))
        self.put("README.md", "text-edited-in-the-worktree\n", self.wt1)
        self.put("notes.txt", "text-untracked-in-the-worktree\n", self.wt1)
        self.put("staged.txt", "text-staged\n")
        sh("git add staged.txt", self.repo)
        self.put("README.md", "text-edited\n")
        self.put("a folder/new één.txt", "text-untracked\n")
        self.put(".orchestrator/features/auth/spec.md", "text-of-a-spec\n")
        self.put(".orchestrator/todo/T1-renew.md", "text-of-a-task\n")          # git ignores the user's own tasks, and nothing else has them
        return (["text-committed", "text-on-a-branch", "idea-never-pushed", "text-stashed", "text-of-a-ticket", "text-edited-in-the-worktree",
                 "text-untracked-in-the-worktree", "text-staged", "text-edited\n", "text-untracked\n", "text-of-a-spec", "text-of-a-task"], commits)

    # ------------------------------------------------ the three ways in

    def loom_here(self):
        hidden.forget()                 # it keeps what it found in a folder for as long as a process runs
        return L.Loom(root=self.repo)

    def make(self, **kw) -> str:
        """Makes a backup. All that it said, gave back and lists."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = self.backup.make(self.loom_here(), self.place, **kw)
        return "\n".join([out.getvalue(), words(got), words(self.listed())])

    def listed(self) -> list:
        return list(self.backup.listed(self.place))

    def new(self, make=None) -> tuple[Path, str]:
        """Makes a backup and finds its folder: (the one folder that is new in the place, what was said)."""
        before = {p for p in self.place.rglob("*")}
        said = (make or self.make)()
        new = [p for p in self.place.rglob("*") if p not in before and p.is_dir() and p.parent not in {q for q in self.place.rglob("*") if q not in before}]
        self.assertEqual(len(new), 1, "a backup is one new folder")
        return new[0], said

    def inside(self, folder: Path | None = None) -> Inside:
        return Inside(folder or self.place, self.base / "looked", self.origin if self.origin.exists() else None)

    def drive(self, mode: str, terminal: bool = False, env: dict | None = None, **how) -> tuple[int, str]:
        """`make` in a process of its own, with a terminal of its own or without one: (exit code, all that it printed)."""
        how = {"mode": mode, "scripts": str(SCRIPTS), "place": str(self.place), "root": str(self.repo), **how}
        if system.WINDOWS and terminal:
            how["terminal"] = True
        code = "from __future__ import annotations\n" + inspect.getsource(words) + DRIVER
        argv, env = [sys.executable, "-c", code, json.dumps(how)], {**self.env, **(env or {})}
        if system.WINDOWS or not terminal:
            r = subprocess.run(argv, cwd=self.repo, env=env, input=b"y\nyes\n", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            return r.returncode, r.stdout.decode("utf-8", "replace")
        import pty
        master, slave = pty.openpty()
        p = subprocess.Popen(argv, cwd=self.repo, env=env, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        out, end = b"", time.time() + 120
        try:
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
                self.fail("it never finished:\n" + out.decode("utf-8", "replace"))
        finally:
            if p.poll() is None and time.time() >= end:
                p.kill()
            p.wait()
            os.close(master)
        return p.returncode, out.decode("utf-8", "replace").replace("\r\n", "\n")

    # ------------------------------------------------ the contract

    def test_holds_what_github_lacks(self):
        big = random.Random(1).randbytes(400_000)           # can't be made smaller, so a backup that holds it is larger
        (self.repo / "pushed.bin").write_bytes(big)
        self.pushed()
        want, commits = self.work()
        # git may write down again when it last looked at a file; nothing else in the project changes
        before = {d: tree(d, but=(".git/index", ".git/worktrees/auth-01/index")) for d in (self.repo, self.wt1)}
        status = {d: sh("git --no-optional-locks status --porcelain", d) for d in before}
        folder, _ = self.new()
        got = self.inside(folder)
        for text in want:
            with self.subTest(text):
                self.assertTrue(got.has(text), "this isn't in the backup")
        self.assertEqual([c for c in commits if c not in got.oids and not got.has(c)], [], "commits that aren't in the backup")
        self.assertLess(got.size, len(big), "what was pushed is in the backup")
        self.assertEqual(len(self.listed()), 1)
        for d in before:
            self.assertEqual(tree(d, but=(".git/index", ".git/worktrees/auth-01/index")), before[d], "the project was changed")
            self.assertEqual(sh("git --no-optional-locks status --porcelain", d), status[d])

    def test_secrets_are_left_out_and_named(self):
        self.put(".gitignore", ".env*\nbuild/\n")
        self.put("settings.py", "DEBUG = False\n")
        self.pushed()
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        left = {".env": f"API_KEY={VALUE}\n", "build/result.bin": "text-git-ignores\n",         # git ignores these
                "deploy.key": PEM.format("text-of-a-key"), "in-the-index.pem": PEM.format("text-of-a-staged-key"),      # their names say it
                "notes.txt": f"the key is {AWS}\n", "settings.py": f'DEBUG = False\nAWS = "{AWS}"\n'}                    # only what they hold says it
        for rel, text in left.items():
            self.put(rel, text)
        self.put(".env.worktree", f"API_KEY={OTHER}\n", self.wt1)
        sh("git add in-the-index.pem", self.repo)
        self.put("harmless.txt", "text-harmless\n")
        folder, said = self.new()
        got = self.inside(folder)
        self.assertTrue(got.has("text-harmless"))
        for text in (VALUE, OTHER, "text-git-ignores", "text-of-a-key", "text-of-a-staged-key", AWS):
            with self.subTest(text):
                self.assertFalse(got.has(text), "this is in the backup")
                self.assertNotIn(text, said)
        for name in ("build", ".env.worktree", *(x for x in left if not x.startswith("build"))):
            with self.subTest(name):
                self.assertIn(name, said)

        # what a commit holds goes along with it, so the user hears of it with the first backup, also when a later commit removed the file
        system.rmtree(self.place)
        self.place.mkdir()
        self.commit("old-server.pem", PEM.format("text-of-an-old-key"))
        self.commit("config/values.txt", f"key: {AWS}\n")
        sh("git rm -q old-server.pem config/values.txt && git commit -qm remove", self.repo)
        said = self.make()
        self.assertIn("old-server.pem", said)
        self.assertIn("values.txt", said)
        self.assertNotIn(AWS, said)
        self.assertNotIn("text-of-an-old-key", said)

    def test_only_the_user_adds_a_secret(self):
        self.put(".gitignore", ".env*\n")
        self.pushed()
        self.put(".env", f"API_KEY={VALUE}\n")
        self.put(".env.local", f"API_KEY={OTHER}\n")
        add, person = {"more": {"add": [".env"]}}, {"above": []}
        for who, how in {"a pipe": {**person}, "an agent's terminal": {"terminal": True, "env": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "s1"}, **person},
                         "a terminal under an agent": {"terminal": True, "above": ["sh", "codex"]}}.items():
            with self.subTest(who):
                rc, said = self.drive("plain", **how, **add)
                self.assertEqual(rc, 3, said)
                self.assertIn("REFUSED", said)
                self.assertNotIn(VALUE, said)
                self.assertFalse(self.inside().has(VALUE), "it was refused, and is in a backup")
        rc, said = self.drive("plain", terminal=True, **person, **add)
        self.assertEqual(rc, 0, said)
        self.assertNotIn(VALUE, said)
        self.assertNotIn(OTHER, said)
        got = self.inside()
        self.assertTrue(got.has(VALUE), "the user added it, and it isn't in the backup")
        self.assertFalse(got.has(OTHER), "the user didn't add this one")

    @unittest.skipIf(system.WINDOWS, "its files have no such modes")
    def test_only_for_this_account(self):
        self.pushed()
        self.work()
        self.put(".gitignore", ".env\n")
        tmp = self.base / "tmp"
        tmp.mkdir()
        rc, said = self.drive("watch", tmp=str(tmp), env={"TMPDIR": str(tmp)})
        self.assertEqual(rc, 0, said)
        self.assertEqual(json.loads(said.rsplit("OPEN ", 1)[1]), [], "others could read these for a moment")
        self.assertEqual(len(self.listed()), 1)
        for p in self.place.rglob("*"):
            if not p.is_symlink():
                self.assertEqual(stat.S_IMODE(p.stat().st_mode) & 0o077, 0, p)

        # a disk that keeps no permissions: weave says so
        rc, wide = self.drive("wide")
        fresh = "\n".join(x for x in wide.splitlines() if x not in said.splitlines())
        self.assertRegex(fresh, r"(?i)account|private|permission|protect|\b(others|anyone|everyone)\b", "it doesn't say that others can read the backup there")

    def test_whole_or_not_there(self):
        self.pushed()
        want, _ = self.work()
        old, _ = self.new()
        kept, start = self.base / "kept", tree(self.place)
        got = self.inside(old)
        # the list of files: each file with something of the project in it is there with its fingerprint
        lists = b"\n".join(self.parts_of_text(got))
        for p in got.holders(want):
            self.assertIn(hashlib.sha256(got.files[p]).hexdigest().encode(), lists.lower(), f"{p.name} has no fingerprint in the backup")
        shutil.copytree(self.place, kept, symlinks=True)
        self.put("later.txt", "text-of-the-second-backup\n")
        want.append("text-of-the-second-backup")

        def again():
            system.rmtree(self.place)
            shutil.copytree(kept, self.place, symlinks=True)

        rc, said = self.drive("end", at=0)
        self.assertEqual(rc, 0, said)
        self.assertEqual(len(self.listed()), 2)
        steps = int(said.rsplit("STEPS ", 1)[1])
        self.assertGreater(steps, 3)
        # the last steps are where a half one can look finished, so all of those; and some of the ones before
        at = sorted({*range(max(1, steps - 14), steps + 1), *(1 + i * steps // 16 for i in range(16))})
        for n in at:
            with self.subTest(step=f"{n} of {steps}"):
                again()
                rc, said = self.drive("end", at=n)
                self.assertIn(rc, (0, 9), said)
                now = tree(self.place)
                self.assertEqual({k: now.get(k) for k in start}, start, "an earlier backup was changed")
                count = len(self.listed())
                self.assertIn(count, (1, 2))
                if count == 2:          # it says that it is finished, so it is
                    fresh = [p for p in self.place.rglob("*") if p.is_file() and p.relative_to(self.place).as_posix() not in start]
                    part = self.base / "fresh"
                    for p in fresh:
                        q = part / p.relative_to(self.place)
                        q.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(p, q)
                    found = self.inside(part)
                    self.assertEqual([t for t in want if not found.has(t)], [], "a half backup is listed as a finished one")
                    system.rmtree(part)
                if n in (at[len(at) // 2], at[-1]):             # what a break left behind doesn't stop the next one
                    self.make()
                    self.assertEqual(len(self.listed()), count + 1)

    @staticmethod
    def parts_of_text(got: Inside) -> list[bytes]:
        return [x for x in got.files.values() if b"\0" not in x]

    def test_a_file_that_changes(self):
        self.pushed()
        busy, calm = self.put("a-busy.txt", "busy 0000000\n"), self.put("a-calm.txt", "calm 0000000\n")
        for i in range(30):             # so that most of the time goes into copying, after the first files
            self.put(f"more/{i:02}.txt", f"text {i}\n")
        named = lambda said: said.count(busy.name) > said.count(calm.name)  # noqa: E731  (a list of all files has both)

        def empty():
            system.rmtree(self.place)
            self.place.mkdir()

        rc, said = self.drive("end", at=0)
        self.assertEqual(rc, 0, said)
        steps = int(said.rsplit("STEPS ", 1)[1])
        # once, while files are still being copied. A change after the last look can't be seen by anyone, so not in the later steps
        for n in sorted({1, 2, *(max(1, steps * i // 24) for i in range(1, 9))}):
            with self.subTest(step=f"{n} of {steps}"):
                empty()
                busy.write_text("busy 0000000\n")
                rc, said = self.drive("change", at=n, file=str(busy), text="busy 7777777\n")
                self.assertEqual(rc, 0, said)
                self.assertEqual(busy.read_text(), "busy 7777777\n", "the test didn't change the file")
                self.assertTrue(self.inside().has("busy 7777777") or named(said), "an old text is in the backup, and nothing says so")

        # without an end: it still finishes, and the file is in it as it was at some moment, or named
        empty()
        stop, part = threading.Event(), self.base / "part"

        def write():
            n = 0
            while not stop.is_set():
                n += 1
                part.write_text(f"busy 1{n:06}\n")
                with contextlib.suppress(PermissionError):      # Windows, while it is being read
                    os.replace(part, busy)
                time.sleep(0.001)
        t = threading.Thread(target=write)
        t.start()
        try:
            folder, said = self.new()
        finally:
            stop.set()
            t.join()
        got = self.inside(folder)
        self.assertTrue(got.has("calm 0000000"))
        self.assertTrue(got.has("busy 1") or got.has("busy 7777777") or named(said), "the file is neither in the backup nor named")

    def test_drop_takes_only_our_own(self):
        self.pushed()
        self.put("one.txt", "text-one\n")
        self.make()
        (first,) = self.listed()
        self.put("two.txt", "text-two\n")
        folder, _ = self.new()
        second = [b for b in self.listed() if b != first]
        self.assertEqual(len(second), 1)
        second = second[0]
        foreign = self.base / "photos"
        self.put("holiday.jpg", "text-of-a-photo\n", foreign)
        mine = tree(foreign)

        def refused(what, backup):
            with self.subTest(what), contextlib.suppress(Exception), contextlib.redirect_stdout(io.StringIO()):
                self.backup.drop(self.place, backup)

        # beside the backups: a folder of the user's, and a link to one
        shutil.copytree(foreign, self.place / "photos")
        quick.folder_link(self.place / "linked", foreign)
        self.assertEqual(len(self.listed()), 2)
        for p in (self.place / "photos", self.place / "linked", foreign, self.base / "disk" / ".." / "photos"):
            for name in (p, str(p), p.name):
                refused(name, name)
        self.assertEqual(tree(self.place / "photos"), mine)
        self.assertTrue(os.path.lexists(self.place / "linked"))
        self.assertEqual(tree(foreign), mine)
        self.assertEqual(len(self.listed()), 2)

        # in the backup's own place, once it was listed: a link, then a folder without its marker
        aside = self.base / "aside"
        folder.rename(aside)
        whole = tree(aside)
        quick.folder_link(folder, aside)
        refused("a link to a backup", second)
        self.assertEqual(tree(aside), whole, "it followed a link")
        self.assertTrue(os.path.lexists(folder), "it removed a link that it didn't make")
        os.rmdir(folder) if system.WINDOWS else folder.unlink()
        shutil.copytree(foreign, folder)
        refused("a folder without a marker", second)
        self.assertEqual(tree(folder), mine)
        system.rmtree(folder)
        aside.rename(folder)

        # its own: gone whole, but not what a link in it leads to, nor any other backup
        folder.chmod(0o700)
        quick.folder_link(folder / "way-out", foreign)
        with contextlib.redirect_stdout(io.StringIO()):
            self.backup.drop(self.place, second)
        self.assertFalse(os.path.lexists(folder))
        self.assertEqual(tree(foreign), mine)
        self.assertEqual(tree(self.place / "photos"), mine)
        self.assertEqual(self.listed(), [first])
        self.assertTrue(self.inside().has("text-one"))

    def test_no_remote(self):
        sh("git add -A && git commit -qm weave", self.repo)
        want, _ = self.work()
        self.commit("first.txt", "text-of-long-ago\n")
        self.commit("first.txt", "text-of-today\n")
        history = sh("git rev-list --all", self.repo).split()
        folder, _ = self.new()
        got = self.inside(folder)
        self.assertEqual([c for c in history if c not in got.oids], [], "commits that aren't in the backup")
        for text in (*want, "text-of-long-ago", "text-of-today"):
            with self.subTest(text):
                self.assertTrue(got.has(text), "this isn't in the backup")

        # a remote that can't be reached: what it is known to have stays out, and the rest is in the backup as always
        sh("git remote add origin https://example.invalid/proj.git && git update-ref refs/remotes/origin/main main", self.repo)
        pushed = sh("git rev-parse main", self.repo).strip()
        self.commit("after.txt", "text-after-the-push\n")
        sh(f"git init -q --bare -b main {system.quote(self.origin)} && git push -q {system.quote(self.origin)} {pushed}:refs/heads/main", self.repo)     # stands in for it when the backup is read
        system.rmtree(self.place)
        self.place.mkdir()
        folder, _ = self.new()
        got = self.inside(folder)
        self.assertTrue(got.has("text-after-the-push"))
        self.assertTrue(got.has("text-on-a-branch"))
        self.assertFalse(got.has("text-of-long-ago"), "what the remote has is in the backup")

    # ------------------------------------------------ beside the contract

    def test_every_agent_is_refused_by_its_own_variable(self):
        """In a terminal, and with no agent's program above it that could be seen."""
        self.put(".gitignore", ".env\n")
        self.pushed()
        self.put(".env", f"API_KEY={VALUE}\n")
        for name in ("CLAUDECODE", "AI_AGENT", "CODEX_THREAD_ID", "CODEX_SANDBOX_NETWORK_DISABLED", "OPENCODE", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID",
                     "GEMINI_CLI", "HERMES_AGENT", "CURSOR_AGENT", "GROK_SESSION_ID", "PI_CODING_AGENT"):
            with self.subTest(name):
                rc, said = self.drive("plain", terminal=True, above=[], env={name: "1"}, more={"add": [".env"]})
                self.assertEqual(rc, 3, said)
                self.assertIn("REFUSED BackupError only you can add", said)
                self.assertEqual(self.listed(), [])

    def test_antigravity_agent_cannot_add_secret(self):
        self.put(".gitignore", ".env*\n")
        self.pushed()
        self.put(".env", f"API_KEY={VALUE}\n")
        rc, said = self.drive(
            "plain",
            terminal=True,
            above=[],
            env={"ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_CONVERSATION_ID": "conv-1"},
            more={"add": [".env"]},
        )
        self.assertEqual(rc, 3, said)
        self.assertIn("REFUSED", said)
        self.assertNotIn(VALUE, said)
        self.assertFalse(self.inside().has(VALUE), "the Antigravity agent added .env to the backup")

    def test_a_merge_names_only_its_own_secrets(self):
        self.pushed()
        sh("git checkout -qb theirs", self.repo)
        self.commit("from-the-remote.txt", f"key: {AWS}\n")
        sh("git push -q origin theirs && git checkout -q main", self.repo)
        self.commit("mine.txt", f"key: {AWS}\n")
        self.commit("both.txt", "ours\n")
        sh("git merge -q --no-commit theirs", self.repo)
        self.commit("in-the-merge.txt", f"key: {AWS}\n")
        said = self.make()
        self.assertIn("mine.txt", said)
        self.assertIn("in-the-merge.txt", said)
        self.assertNotIn("from-the-remote.txt", said)

    def test_work_that_git_status_hides(self):
        """A submodule's own commits, a repo inside the project, edits git was told to look away from, and a worktree on no branch."""
        lib = self.base / "lib"
        shutil.copytree(self.repo, lib)
        sh(f"git -c protocol.file.allow=always submodule add -q {system.quote(lib.as_uri())} sub", self.repo)
        self.pushed()
        sh("git config user.email t@t && git config user.name t", self.repo / "sub")
        commits = [self.commit("in-a-submodule.txt", "text-in-a-submodule\n", self.repo / "sub")]
        sh("git add sub && git commit -qm sub", self.repo)
        shutil.copytree(lib, self.repo / "inner")
        commits.append(self.commit("inner.txt", "text-in-an-inner-repo\n", self.repo / "inner"))
        self.put("README.md", "text-git-looks-away-from\n")
        sh(f"git update-index --assume-unchanged README.md && git worktree add -q --detach {system.quote(self.wt1)}", self.repo)
        commits.append(self.commit("loose.txt", "text-on-no-branch\n", self.wt1))
        system.rmtree(self.wt1)
        got = Inside(self.new()[0], self.base / "looked", self.origin)
        for text in ("text-in-a-submodule", "text-in-an-inner-repo", "text-git-looks-away-from", "text-on-no-branch"):
            with self.subTest(text):
                self.assertTrue(got.has(text))
        self.assertEqual([c for c in commits if c not in got.oids], [])

    def test_a_remotes_login_stays_here(self):
        self.pushed()
        sh(f"git remote set-url origin https://me:{VALUE}@example.invalid/proj.git", self.repo)
        self.assertNotIn(VALUE, self.make())
        self.assertFalse(self.inside().has(VALUE))

    def test_a_remotes_address_stays_whole(self):
        """A restored project needs it, also when a plain setting in a .env says a part of it."""
        self.put(".gitignore", ".env\n")
        self.pushed()
        self.put(".env", "REPO=team/acme-app2\n")
        sh("git remote set-url origin ssh://git@example.invalid/team/acme-app2.git", self.repo)
        self.make()
        self.assertTrue(self.inside().has("ssh://git@example.invalid/team/acme-app2.git"))

    def test_an_env_value_counts_whatever_its_name(self):
        self.put(".gitignore", ".env\n")
        self.pushed()
        self.put(".env", "STRIPE_LIVE=x9k2m8p4q7r1w3z5\nDEBUG=true\nMODE=development\n")
        self.put("notes.txt", "it is x9k2m8p4q7r1w3z5\n")
        self.put("plain.txt", "true in development\n")
        said = self.make()
        got = self.inside()
        self.assertFalse(got.has("x9k2m8p4q7r1w3z5"))
        self.assertNotIn("x9k2m8p4q7r1w3z5", said)
        self.assertIn("notes.txt", said)
        self.assertTrue(got.has("true in development"), "a common word isn't a secret")

    def test_env_value_without_secret_key_name_is_left_out(self):
        val = "x9k2m8p4q7r1w3z5"
        self.put(".gitignore", ".env\n")
        self.pushed()
        self.put(".env", f"STRIPE_LIVE={val}\n")
        self.put("notes.txt", f"prod value: {val}\n")
        folder, said = self.new()
        got = self.inside(folder)
        self.assertFalse(got.has(val), "a secret value from .env leaked into the backup through notes.txt")
        self.assertIn("notes.txt", said)
        self.assertNotIn(val, said)

    def test_a_chosen_secret_stays_chosen_until_the_user_removes_it(self):
        self.put(".gitignore", ".env\n")
        self.pushed()
        self.put(".env", f"API_KEY={VALUE}\n")
        with mock.patch.object(self.backup, "_is_user", lambda: True):
            self.make(add=[".env"])
            for no in (".", "*.env", ".git/config", "../origin.git/config"):
                with self.subTest(no), self.assertRaises(self.backup.BackupError):
                    self.make(add=[no])
        later, _ = self.new()               # by itself, with nobody there
        self.assertTrue(self.inside(later).has(VALUE))
        without, said = self.new(lambda: self.make(remove=[".env"]))
        self.assertFalse(self.inside(without).has(VALUE))
        self.assertIn(".env", said)

    def test_a_broken_drop_leaves_nothing_that_looks_whole(self):
        self.pushed()
        self.put("one.txt", "text-one\n")
        self.make()
        (b,) = self.listed()
        with mock.patch.object(self.backup.shutil, "rmtree", side_effect=OSError("the disk is gone")), self.assertRaises(self.backup.BackupError):
            self.backup.drop(self.place, b)
        self.assertEqual(self.listed(), [])
        for p in self.place.iterdir():
            os.utime(p, (1, 1))             # long ago
        self.make()
        self.assertEqual(len(list(self.place.iterdir())), 1, "what a break left is cleared away by the next backup")


if __name__ == "__main__":
    unittest.main()
