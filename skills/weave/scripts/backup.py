"""backup: saves what a project has only on this computer in a folder the user chose (v0.34). Standard library only.

  make(loom, place)     writes one new backup, and changes nothing in the project. `add` and `remove`: secret files, by name
  listed(place)         the finished backups there, the newest first
  drop(place, backup)   deletes one of them. Nothing else deletes a backup

One backup is one folder in the place, which only this account can read where the disk can do that:

  backup.json           what is in it (below)
  fingerprints.txt      the SHA-256 of every other file, backup.json's too, as `sha256sum -c` reads it. The two, when they agree, are
                        the mark of a folder that weave made
  files/ab/cdef…        each content once, by its SHA-256: a file, a file as it was staged, or a git bundle of a repo's commits

  backup.json   {weave: "backup", format, id, project, key, at, private, chosen, left_out, in_commits, uncertain, missed,
                 repos: [{name, objects, shallow, remotes, refs, heads, stashes, bundle}],
                 checkouts: [{path, repo, head, branch, files, staged}], files: {path in the backup: {sha256, size}}}

A bundle holds what no remote is known to have, by this computer's own notes (`refs/remotes/`): nothing here asks a network.
Its extra branches under `refs/weave-backup/` are the stashes and the commits that worktrees stand on.

Until it is whole and was read back, a backup is a folder called `.weave-unfinished-<id>`, which `listed` never shows.
Every text of a file goes through `Secrets` before any of it is written, so what looks secret never touches the place.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fnmatch
import functools
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
import unicodedata
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import creel
import harness
import hidden
import redact
import spool_far as F
import system
import textio as T
import wtsetup

FORMAT = 1
LIST, SUMS, OPEN, PART = "backup.json", "fingerprints.txt", ".unfinished", ".weave-unfinished-"
MARKS = {LIST, SUMS, OPEN}
OURS = "refs/weave-backup/"
CHUNK, HOLD = 4 << 20, 64 << 10     # how much is read at once, and how much of it waits until the next part was looked at too
ROUNDS = 5                          # how often what changed meanwhile is taken again
RECENT = 3.0                        # seconds: a file this new can change again and still show the same time
STALE = 60                          # seconds: an unfinished folder without a lock may belong to a backup that starts right now
ZERO = re.compile(r"0+")
# in weave's record, but only for this copy (some hold secrets of other places), or made again by loom from the rest
NOT_RECORDS = {x.removeprefix(".orchestrator/") for x in F.OWN} | {
    "moves", "todo.lock", ".opened", "STATE.json", "state.js", "STATUS.md", "dashboard.html", "welcome.html", "lenses.json", "cited.json", "deploy.json",
    "runtime.json", "unravel/facts.json", "move-note.md", "move-note.read.md"}
# variables that an app sets for its agents and nobody sets for themselves. Not all of `ANTIGRAVITY_*` or `CLAUDE_CODE_*`: a
# terminal or a setting of the user's own can have others of those
AGENTS = ("AI_AGENT", "CODEX_SANDBOX*", *(v for k in harness.KNOWN.values() for v in k["env"]))
IGNORED, SECRET, LOCAL = "git ignores it", "looks like a secret", "only for this copy, or weave makes it again"


class BackupError(Exception):
    pass


class _Secret(Exception):
    """What is being read looks like a secret."""


@dataclass(frozen=True)
class Backup:
    """A finished backup. Names are from the project's folder; no text of a file is in here."""
    folder: Path
    id: str
    project: str
    at: str                                             # UTC
    size: int
    private: bool                                       # only this account can read it
    chosen: tuple[str, ...] = ()                        # secret files that the user added
    left_out: tuple[tuple[str, str], ...] = ()          # (name, why)
    in_commits: tuple[str, ...] = ()                    # secrets that went along inside commits
    uncertain: tuple[str, ...] = ()                     # changed all the time while the backup was made
    missed: tuple[tuple[str, str], ...] = ()            # (name, why it couldn't be read)
    notes: tuple[str, ...] = ()                         # what the user should know, in words


# ---------------------------------------------------------------- the three ways in

def make(loom, place: Path | str, add: Iterable[str] = (), remove: Iterable[str] = ()) -> Backup:
    """Back up a project. `add`: secret files that go along from now on, one by one, which only the user may say in their own
    terminal. `remove`: those that no longer do. What was chosen before is read from the newest backup in this place."""
    add, remove = ([x] if isinstance(x, (str, Path)) else list(x) for x in (add, remove))
    if add and not _is_user():
        raise BackupError("only you can add a secret file to a backup, in your own terminal. No agent, script or timer can. Nothing was done")
    place, root = _place(place), Path(loom.root)
    key = hashlib.sha256(os.path.normcase(os.path.realpath(root)).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    before = next((m for _, m in _finished(place) if m["key"] == key), {})
    off = {_name(root, root / x) for x in remove}
    _sweep(place)
    with _open_folder(place) as work:
        t = _Taking(loom, work, place, before)
        t.chosen = {x for x in before.get("chosen", []) if x not in off} | {t.choose(x) for x in add}
        m = {"weave": "backup", "format": FORMAT, "id": work.id, "project": root.name, "key": key, "at": work.at, "private": work.private, **t.run()}
        work.finish(m, re.sub(r"[^\w.-]+", "-", root.name).strip("-.") or "project")
    return _shown(work.folder, m)


def listed(place: Path | str) -> list[Backup]:
    """The finished backups in a place, the newest first."""
    return [_shown(folder, m) for folder, m in _finished(_place(place))]


def drop(place: Path | str, backup: Backup | Path | str) -> None:
    """Delete one backup. It has to be a folder in this place with weave's own list in it. A link is never followed."""
    place = _place(place)
    p = backup.folder if isinstance(backup, Backup) else Path(backup)
    if p.name in ("", ".", "..") or p != Path(p.name) and os.path.realpath(p.parent) != str(place):
        raise BackupError(f"{_text(p)} isn't a backup in {_text(place)}. Nothing was deleted")
    folder = place / p.name
    if not _load(folder) or isinstance(backup, Backup) and not folder.name.endswith(backup.id):
        raise BackupError(f"{_text(folder)} isn't a backup that weave made. Nothing was deleted")
    part = place / f"{PART}{_id_of(folder)}"
    try:
        os.rename(folder, part)             # from here on it isn't listed, also when this breaks off
        _remove(part)
    except OSError as exc:
        raise BackupError(f"the backup couldn't be deleted: {T.explain(exc)}") from None


def _is_user() -> bool:
    return creel.is_person() and not any(v and fnmatch.fnmatchcase(k, g) for k, v in os.environ.items() for g in AGENTS)


# ---------------------------------------------------------------- the place, and the folders in it

def _text(x) -> str:
    """A name as a terminal can show it."""
    s = os.fspath(x).encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    return "".join(c if c.isprintable() else "?" for c in s)


def _place(place: Path | str) -> Path:
    p = Path(os.path.realpath(os.path.expanduser(place)))
    if not p.is_dir():          # never made here: without its disk, the folder's name leads to this computer's own disk
        raise BackupError(f"there is no folder {_text(p)}. Is its disk connected?")
    return p


def _by_that_name(top: Path, rel: str) -> bool:
    """Is it on the disk with these very letters? A Mac's and Windows' disk also finds `Notes.txt` under `notes.txt`."""
    if not os.path.lexists(top / rel):
        return False
    same, p = functools.partial(unicodedata.normalize, "NFC"), top
    for part in rel.split("/"):
        if same(part) not in map(same, os.listdir(p)):
            return False
        p = p / part
    return True


def _real_folder(p: Path) -> bool:
    """A folder itself, not a link to one, nor a junction on Windows."""
    try:
        st = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and getattr(st, "st_reparse_tag", 0) not in (0xA0000003, 0xA000000C)


def _real_file(p: Path) -> bool:
    with contextlib.suppress(OSError):
        return stat.S_ISREG(os.lstat(p).st_mode)
    return False


def _id_of(folder: Path) -> str:
    m = re.search(r"-([0-9a-f]{12})$", folder.name)
    return m[1] if m else ""


def _load(folder: Path) -> dict:
    """The list of a backup that weave made, or {}: also for a link, and for a folder or a list that was changed."""
    if not _id_of(folder) or not _real_folder(folder) or not _real_file(folder / LIST) or not _real_file(folder / SUMS):
        return {}
    try:
        if f"{_fingerprint(folder / LIST)}  {LIST}" not in T.read(folder / SUMS).splitlines():
            return {}
        m = T.load_json(folder / LIST)
    except T.BAD_FILE:
        return {}
    ok = isinstance(m, dict) and m.get("weave") == "backup" and m.get("id") == _id_of(folder)
    return m if ok else {}


def _finished(place: Path) -> list[tuple[Path, dict]]:
    out = []
    for name in os.listdir(place):
        if not name.startswith(PART) and (m := _load(place / name)) and all(_size(place / name / f) == x["size"] for f, x in m["files"].items()):
            out.append((place / name, m))
    return sorted(out, key=lambda x: (x[1]["at"], x[1]["id"]), reverse=True)


def _size(p: Path) -> int:
    with contextlib.suppress(OSError):
        st = os.lstat(p)
        return st.st_size if stat.S_ISREG(st.st_mode) else -1
    return -1


def _remove(folder: Path) -> None:
    """Delete one of our folders, what marks it as ours last: a break half-way leaves something that is still known as ours."""
    for name in sorted(os.listdir(folder), key=lambda n: n in MARKS):
        p = folder / name
        if _real_folder(p):
            for left in ((3, 2, 1, 0) if system.WINDOWS else (0,)):         # a scanner may hold a file for a moment
                try:
                    shutil.rmtree(p)                                        # it deletes a link, and not what the link leads to
                    break
                except OSError:
                    if not left:
                        raise
                    time.sleep(0.2)
        elif system.WINDOWS and stat.S_ISDIR(os.lstat(p).st_mode):
            os.rmdir(p)                                                     # a junction
        else:
            os.unlink(p)
    os.rmdir(folder)


def _sweep(place: Path) -> None:
    """Delete what a break left behind. Not the folder of a backup that is being made now: its mark is locked."""
    for name in os.listdir(place):
        p = place / name
        with contextlib.suppress(OSError):
            if not re.fullmatch(re.escape(PART) + "[0-9a-f]{12}", name) or not _real_folder(p) or time.time() - os.lstat(p).st_mtime < STALE:
                continue
            if _real_file(p / OPEN):
                with open(p / OPEN, "r+b") as fh:
                    if not system.lock(fh, wait=False):
                        continue
            elif set(os.listdir(p)) - MARKS and not _load(p):
                continue
            _remove(p)


def _only_mine(folder: Path) -> bool:
    """Whether only this account can read a folder that was just made, after doing what this system has for that."""
    if not system.WINDOWS:
        st = os.lstat(folder)
        return not st.st_mode & 0o077 and st.st_uid == os.geteuid()
    import ctypes
    top, flags = ctypes.create_unicode_buffer(1024), ctypes.c_ulong()
    k = ctypes.windll.kernel32
    if not k.GetVolumePathNameW(str(folder), top, 1024) or not k.GetVolumeInformationW(top, None, 0, None, None, ctypes.byref(flags), None, 0) \
            or not flags.value & 0x8:           # FILE_PERSISTENT_ACLS: a disk without it, such as a memory stick, lets everyone read
        return False
    tools = Path(os.environ.get("SystemRoot", "C:/Windows"), "System32")
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        me = re.search(rb"S-1-[\d-]+", subprocess.run([str(tools / "whoami.exe"), "/user"], capture_output=True, timeout=20).stdout)
        return bool(me) and subprocess.run([str(tools / "icacls.exe"), str(folder), "/inheritance:r", "/grant:r", f"*{me[0].decode()}:(OI)(CI)F"],
                                           capture_output=True, timeout=20).returncode == 0
    return False


def _keep(folder: Path) -> None:
    """Have the disk remember the names in a folder. Windows does so by itself, and some disks can't."""
    if not system.WINDOWS:
        with contextlib.suppress(OSError):
            fd = os.open(folder, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


class _Work:
    """The folder of a backup while it is made. What can't be written ends the backup."""

    def __init__(self, place: Path):
        self.place, self.id = place, uuid.uuid4().hex[:12]
        self.at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")
        self.folder = place / f"{PART}{self.id}"
        self.private, self.mark = False, None

    def new(self, rel: str):
        """A new file, private from its first byte."""
        return os.fdopen(os.open(self.folder / rel, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb")

    def write(self, rel: str, data: bytes) -> None:
        with self.new(rel) as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())

    def store(self, chunks: Iterable[bytes]) -> tuple[str, int]:
        """Write one content under its fingerprint: (SHA-256, size)."""
        h, n, part = hashlib.sha256(), 0, self.folder / "part"
        source = iter(chunks)
        out = None
        try:
            while (b := next(source, None)) is not None:        # what goes wrong in reading is the caller's
                with _writing():
                    out = out or self.new("part")
                    out.write(b)
                h.update(b)
                n += len(b)
            with _writing():
                out = out or self.new("part")
                out.flush()
                os.fsync(out.fileno())
                out.close()
                to = self.folder / _at(h.hexdigest())
                if to.exists():
                    os.unlink(part)
                else:
                    to.parent.mkdir(mode=0o700, exist_ok=True)
                    os.rename(part, to)
        except BaseException:
            if out:
                with contextlib.suppress(OSError):
                    out.close()
                with contextlib.suppress(OSError):
                    os.unlink(part)
            raise
        return h.hexdigest(), n

    def finish(self, m: dict, name: str) -> None:
        """Everything in it is read back and compared once, and then it gets the name under which it is listed."""
        with _writing():
            shutil.rmtree(self.folder / "git", ignore_errors=True)
            if (self.folder / "git").exists():
                system.rmtree(self.folder / "git")
            for d in (self.folder / "files").iterdir():
                for f in list(d.iterdir()):
                    if f"files/{d.name}/{f.name}" not in m["files"]:       # what a file held before it was taken again
                        os.unlink(f)
                if not any(d.iterdir()):
                    os.rmdir(d)
                else:
                    _keep(d)
            text = json.dumps(m, indent=1).encode()
            self.write(LIST, text)
            sums = {LIST: hashlib.sha256(text).hexdigest(), **{rel: x["sha256"] for rel, x in m["files"].items()}}
            self.write(SUMS, "".join(f"{sha}  {rel}\n" for rel, sha in sums.items()).encode())
            _keep(self.folder / "files")
            for rel, sha in sums.items():
                if _fingerprint(self.folder / rel) != sha:
                    raise BackupError(f"what was written to {_text(self.place)} reads back differently, so this disk can't be trusted. There is no new backup")
            if _load(self.folder) != json.loads(text):
                raise BackupError(f"the list written to {_text(self.place)} reads back differently, so this disk can't be trusted. There is no new backup")
            self.close()
            os.unlink(self.folder / OPEN)
            _keep(self.folder)
            to = self.place / f"{name}-{self.at[:19].replace(':', '').replace('T', '-')}-{self.id}"
            os.rename(self.folder, to)
            self.folder = to
            _keep(self.place)

    def close(self) -> None:
        if self.mark:
            self.mark.close()
            self.mark = None


def _at(sha: str) -> str:
    return f"files/{sha[:2]}/{sha[2:]}"


@contextlib.contextmanager
def _writing():
    try:
        yield
    except OSError as exc:
        raise BackupError(f"the backup couldn't be written: {T.explain(exc)}. The earlier ones are as they were") from None


@contextlib.contextmanager
def _open_folder(place: Path):
    work = _Work(place)
    try:
        with _writing():
            os.mkdir(work.folder, 0o700)
            work.private = _only_mine(work.folder)
            work.mark = work.new(OPEN)
            work.mark.write(b"weave: this backup isn't finished\n")
            work.mark.flush()
            with contextlib.suppress(OSError):          # a disk without locks
                system.lock(work.mark, wait=False)
            os.mkdir(work.folder / "files", 0o700)
        yield work
    except BaseException:
        work.close()
        with contextlib.suppress(OSError):
            if work.folder.name.startswith(PART):
                _remove(work.folder)
        raise


def _fingerprint(p: Path) -> str:
    """Of what is on the disk, where the system lets go of what it still has in memory."""
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        if hasattr(os, "posix_fadvise"):
            with contextlib.suppress(OSError):
                os.posix_fadvise(fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        while b := fh.read(CHUNK):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------- what looks like a secret

class Secrets:
    """By name: the same names as elsewhere in weave, and the project's own approved list. By content: what `redact` knows,
    and the values in the project's own `.env` files, which stay in memory."""

    def __init__(self, root: Path, tops: list[Path]):
        self.approved = {os.path.normcase(x) for x in hidden.files(root) or []}
        here = [(k, v) for k, v in os.environ.items() if k not in ("PWD", "OLDPWD") and redact.secret_name(k)]
        files = redact.env_values(*tops)
        self.red = redact.Redactor(here + files)        # of a .env each value that `redact` hides, whatever its name
        # an address is needed again when a project is restored, so a plain setting that says a part of it doesn't blank that out
        self.address = redact.Redactor(here + [(k, v) for k, v in files if redact.secret_name(k)])

    def named(self, name: str, head: bytes = b"") -> bool:
        """`head`: how the file starts. A `.pem` can be a certificate, which everyone may read."""
        n = name.rsplit("/", 1)[-1]
        if any(f"/{os.path.normcase(name)}".endswith(f"/{x}") for x in self.approved):         # in a worktree too
            return True
        if n.endswith(redact.NOT_REAL) or not (wtsetup.secret_names([n]) or any(fnmatch.fnmatchcase(n.lower(), g) for g in hidden.MORE)):
            return False
        return not (n.lower().endswith(".pem") and b"-----BEGIN CERTIFICATE" in head and b"PRIVATE KEY" not in head)

    def held(self, raw: bytes) -> bool:
        text = raw.decode("utf-8", "replace")
        return bool(self.red.scan(text)[1] or "\0" in text and self.red.scan(text.replace("\0", ""))[1])       # UTF-16 has one beside each letter

    def through(self, chunks: Iterable[bytes], name: str) -> Iterator[bytes]:
        """The same bytes, each given on only after it was looked at together with what follows it."""
        held, first = b"", True
        for b in chunks:
            held += b
            if first and self.named(name, held) or self.held(held):
                raise _Secret
            first = False
            if len(held) > HOLD:
                yield held[:-HOLD]
                held = held[-HOLD:]
        if first and self.named(name):
            raise _Secret
        yield held


# ---------------------------------------------------------------- git, which is only asked

def _env(**more: str) -> dict:
    return {**F.git_env(), "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", **more}


def _run(cwd: Path, *args: str, stdin: bytes = b"", env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-c", "log.showSignature=false", *args], cwd=cwd,
                          input=stdin, capture_output=True, env=env or _env())


def _git(cwd: Path, *args: str, stdin: bytes = b"", env: dict | None = None) -> str:
    r = _run(cwd, *args, stdin=stdin, env=env)
    if r.returncode:
        raise BackupError(f"git {args[0]} failed in {_text(cwd)} (exit {r.returncode}), so there is no new backup")
    return F.decode(r.stdout)


class _Objects:
    """Git's objects by name, from one `git cat-file` that stays open."""

    def __init__(self, cwd: Path):
        self.p = subprocess.Popen(["git", "cat-file", "--batch"], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_env())

    def get(self, oid: str) -> bytes | None:
        self.p.stdin.write(oid.encode() + b"\n")
        self.p.stdin.flush()
        head = self.p.stdout.readline().split()
        if len(head) != 3:
            return None
        b = self.p.stdout.read(int(head[2]))
        self.p.stdout.read(1)
        return b

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        with contextlib.suppress(OSError):
            self.p.stdin.close()
        self.p.stdout.close()
        self.p.wait()


@dataclass
class _Checkout:
    """A folder with files of a repo in it: the main one, a worktree, a submodule, or a repo inside another."""
    path: Path
    git: Path                                           # its own git folder
    common: Path                                        # the repo's
    objects: str                                        # sha1 or sha256
    head: str = ""
    branch: str = ""
    files: dict[str, bool] = field(default_factory=dict)                # name here → git has it
    staged: dict[tuple[str, int], tuple[str, str]] = field(default_factory=dict)    # (name here, stage) → (mode, object); no object: deleted
    ignored: list[str] = field(default_factory=list)
    inner: list[Path] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)


@dataclass
class _Repo:
    """What a repo has besides files. Two that are equal have the same bundle."""
    refs: tuple[tuple[str, str, str], ...]              # (name, object, the ref it stands for)
    heads: tuple[tuple[str, str], ...]                  # (checkout, commit): also of a worktree whose folder is gone
    stashes: tuple[tuple[str, str], ...]                # (commit, message)
    remotes: tuple[tuple[str, str], ...]                # (name, address without a login)

    def known(self, name: str) -> bool:
        """Is this a note of what a remote has? Those of a remote that was removed say nothing any more."""
        return any(name.startswith(f"refs/remotes/{r}/") for r, _ in self.remotes)

    def tips(self) -> dict[str, str]:
        out = {name: oid for name, oid, _ in self.refs if not self.known(name)}
        out |= {f"{OURS}head/{i}": oid for i, (_, oid) in enumerate(self.heads)}
        return out | {f"{OURS}stash/{i}": oid for i, (oid, _) in enumerate(self.stashes)}


# ---------------------------------------------------------------- making one

@dataclass
class _Taken:
    sig: tuple | None                                   # how the file looked when it was read; None: it changed meanwhile
    entry: dict = field(default_factory=dict)           # for the list; {} when it was left out
    out: str = ""                                       # why it was left out
    missed: str = ""
    recent: bool = False


def _sig(st: os.stat_result) -> tuple:
    return stat.S_IFMT(st.st_mode), st.st_mode & 0o111, st.st_size, st.st_mtime_ns, st.st_ino, 0 if system.WINDOWS else st.st_ctime_ns


def _look(p: Path) -> tuple | None:
    """How a file looks now, or None when there is none. A folder isn't one."""
    try:
        st = os.lstat(p)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        return ("can't be read",)
    return None if stat.S_ISDIR(st.st_mode) else _sig(st)


def _name(root: Path, p: Path) -> str:
    """A file as the user names it: from the project's folder."""
    p = os.path.normpath(p)
    try:
        return F.slash(os.path.relpath(p, os.path.normpath(root)))
    except ValueError:                                  # another drive on Windows
        return F.slash(p)


class _Taking:
    def __init__(self, loom, work: _Work, place: Path, before: dict):
        self.root, self.work, self.place = Path(loom.root), work, place
        self.tops = [r.path for r in loom.repos()]
        self.chosen: set[str] = set()
        self.told = set(before.get("in_commits", []))
        self.taken: dict[tuple, _Taken] = {}
        self.repos: dict[Path, tuple[_Repo, dict]] = {}             # a repo's git folder → what was bundled, and its entry
        self.seen: dict[Path, dict[str, str]] = {}                  # a repo → its objects that were looked at, and the names of those that are secret
        self.in_commits: dict[str, str] = {}
        self.broken: dict[str, str] = {}                            # checkouts and branches that git can't read
        self.found = self.look()
        self.secrets = Secrets(self.root, [c.path for c in self.found])
        for c in self.found:
            if any(system.inside(place, x) for x in (c.path, c.common)):
                raise BackupError(f"{_text(place)} is inside the project. Choose a folder outside it, best on another disk")

    # -- what there is

    def look(self) -> list[_Checkout]:
        """Every checkout of the project as it is now."""
        todo, done, out = [(p, True) for p in self.tops], set(), []
        while todo:
            path, own = todo.pop(0)
            real = os.path.normcase(os.path.realpath(path))
            if real in done or not path.is_dir():
                continue
            done.add(real)
            try:
                c = self.checkout(path)
            except BackupError:
                if path in self.tops:
                    raise
                self.broken[_name(self.root, path)] = "git can't read this worktree or repo"
                continue
            out.append(c)
            if own or c.git == c.common:                # not those of another project whose worktree is in this one
                todo += [(p, False) for p, _ in self.worktrees(c)[1:]]
            todo += [(p, False) for p in c.inner]
        for c in out:           # a repo or worktree in a folder that git ignores is there as itself
            c.ignored = [x for x in c.ignored if os.path.normcase(os.path.realpath(c.path / x)) not in done]
        return out

    @staticmethod
    def worktrees(c: _Checkout) -> list[tuple[Path, str]]:
        """The repo's main folder, then its worktrees: (folder, the commit it stands on)."""
        out = []
        for x in _git(c.path, "worktree", "list", "--porcelain").split("\n\n"):
            row = dict(line.partition(" ")[::2] for line in x.splitlines())
            if "worktree" in row:
                oid = row.get("HEAD", "")
                out.append((Path(row["worktree"]), "" if ZERO.fullmatch(oid) else oid))
        return out

    def checkout(self, path: Path) -> _Checkout:
        top, git, common, objects = _git(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir",
                                         "--show-object-format").splitlines()
        if os.path.normcase(os.path.realpath(top)) != os.path.normcase(os.path.realpath(path)):
            raise BackupError(f"{_text(path)} isn't a git repo of its own, so there is no new backup")
        c = _Checkout(path, Path(os.path.realpath(git)), Path(os.path.realpath(common)), objects)
        flagged = []
        for x in _git(path, "ls-files", "-v", "-s", "-z").split("\0"):
            if not x:
                continue
            meta, name = x.split("\t", 1)
            if meta[2:8] == "160000" and os.path.lexists(path / name / ".git"):
                c.inner.append(path / name)
            elif (meta[0].islower() or meta[0] == "S") and os.path.lexists(path / name):
                flagged.append(name)
        env = self.plain_index(c, flagged) if flagged else _env()
        r = _run(path, "status", "--porcelain=v2", "-z", "--untracked-files=all", "--ignored=matching", "--no-renames", "--ignore-submodules=none", env=env)
        if r.returncode:
            raise BackupError(f"git status failed in {_text(path)} (exit {r.returncode}), so there is no new backup")
        c.unread = re.findall(r"could not open directory '(.+?)/?'", F.decode(r.stderr))
        for x in F.decode(r.stdout).split("\0"):
            self.entry(c, x)
        for name in self.chosen:                        # the user's own choice, also when git ignores it
            if (at := self.home_of(name, [c.path])) is not None:
                c.files.setdefault(at[1], False)
        c.head = F.decode(_run(path, "rev-parse", "--verify", "-q", "HEAD").stdout).strip()
        c.branch = F.decode(_run(path, "symbolic-ref", "-q", "HEAD").stdout).strip()
        return c

    def plain_index(self, c: _Checkout, names: list[str]) -> dict:
        """git was told to look away from edits to these files. A copy of the index without that shows them."""
        self.scratch(c)
        index = self.work.folder / "git" / "index"
        with contextlib.suppress(FileNotFoundError):
            os.unlink(index)
        with _writing():
            self.work.write("git/index", (c.git / "index").read_bytes())
        env = _env(GIT_INDEX_FILE=str(index))
        for how in ("--no-assume-unchanged", "--no-skip-worktree"):
            _git(c.path, "update-index", how, "-z", "--stdin", stdin=F.encode("\0".join(names) + "\0"), env=env)
        return env

    def entry(self, c: _Checkout, x: str) -> None:
        """One line of `git status`."""
        kind = x[:1]
        if kind == "1":
            _, xy, _, _, mode, _, _, oid, name = x.split(" ", 8)
            if xy[0] != ".":
                c.staged[name, 0] = (mode, "" if ZERO.fullmatch(oid) else oid)
            if mode != "160000" and (mode != "000000" or xy[1] != "." or _by_that_name(c.path, name)):
                c.files[name] = True
        elif kind == "u":
            _, _, _, *modes, _, h1, h2, h3, name = x.split(" ", 10)
            for i, (mode, oid) in enumerate(zip(modes, (h1, h2, h3)), 1):
                if not ZERO.fullmatch(oid):
                    c.staged[name, i] = (mode, oid)
            c.files[name] = True
        elif kind == "?":
            name = x[2:]
            if name.endswith("/"):
                c.inner.append(c.path / name)
            else:
                c.files[name] = False
        elif kind == "!":
            name = x[2:]
            top = name.split("/", 1)[0]
            if top in (".orchestrator", ".weave"):      # weave's records, whether or not git may have them
                for rel in self.under(c, name.rstrip("/")):
                    if top == ".orchestrator" and self.not_a_record(rel.split("/", 1)[1]):
                        c.ignored.append(rel)
                    else:
                        c.files[rel] = False
            else:
                c.ignored.append(name)

    @staticmethod
    def not_a_record(rel: str) -> bool:
        parts = rel.split("/")
        return rel.endswith(".tmp") or any("/".join(parts[:i]) in NOT_RECORDS for i in range(1, len(parts) + 1))

    @staticmethod
    def under(c: _Checkout, rel: str) -> list[str]:
        """The files and links in a folder, or the file itself."""
        if not _real_folder(c.path / rel):
            return [rel]
        out = []
        for d, subs, names in os.walk(c.path / rel, onerror=lambda exc: c.unread.append(F.under(exc.filename, c.path))):
            for x in list(subs):
                if not _real_folder(Path(d, x)):        # a link
                    subs.remove(x)
                    names.append(x)
            out += [F.under(os.path.join(d, x), c.path) for x in names]
        return out

    def repo(self, c: _Checkout) -> _Repo:
        refs = []
        for x in _git(c.path, "for-each-ref", "--format=%(refname)%00%(objectname)%00%(symref)").splitlines():
            refs.append(tuple(x.split("\0")))
        heads = [(_name(self.root, p), oid) for p, oid in self.worktrees(c) if oid]
        for o in self.found:                            # the other side of a merge, or what a pick or rebase stopped at
            if o.common == c.common:
                for x in ("HEAD", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD"):
                    if oid := F.decode(_run(o.path, "rev-parse", "--verify", "-q", x).stdout).strip():
                        heads.append((_name(self.root, o.path), oid))
        r = _run(c.path, "stash", "list", "-z", "--format=%H%x09%gs")
        stashes = [tuple(x.split("\t", 1)) for x in F.decode(r.stdout).split("\0") if "\t" in x]
        remotes = []
        for x in F.decode(_run(c.path, "config", "-z", "--get-regexp", r"^remote\..*\.url$").stdout).split("\0"):
            name, _, url = x.partition("\n")
            if url:                                     # https://user:token@host/…: the login stays here
                remotes.append((name[len("remote."):-len(".url")], re.sub(r"^(\w+://)[^/@]*@", r"\1", url) if url.lower().startswith("http") else self.secrets.address.clean(url)))
        return _Repo(tuple(refs), tuple(dict.fromkeys(heads)), tuple(stashes), tuple(remotes))

    # -- what the user chose

    def home_of(self, name: str, tops: Iterable[Path]) -> tuple[Path, str] | None:
        """The checkout that a file named from the project is in, and its name there."""
        p = os.path.normpath(self.root / name)
        for top in sorted((os.path.normpath(t) for t in tops), key=len, reverse=True):
            if os.path.normcase(p).startswith(os.path.normcase(top) + os.sep):
                return Path(top), F.under(p, top)
        return None

    def choose(self, name: str) -> str:
        """The name of one secret file that the user adds, once it is known to be a file of this project."""
        at = self.home_of(name, [c.path for c in self.found])
        if not at or ".git" in at[1].split("/"):
            raise BackupError(f"{_text(name)} isn't a file in this project. Nothing was done")
        p = at[0]
        for x in at[1].split("/")[:-1]:
            if not _real_folder(p := p / x):
                raise BackupError(f"{_text(name)}: there is no such folder here, or it is a link. Nothing was done")
        if not _real_file(p / at[1].split("/")[-1]):
            raise BackupError(f"{_text(name)} isn't a file: name each secret file itself, not a folder, a pattern or a link. Nothing was done")
        return _name(self.root, self.root / name)

    # -- taking it

    def run(self) -> dict:
        uncertain: list[str] = []
        for _ in range(ROUNDS):
            self.found = self.look()
            if not self.take():
                break
        else:                   # it doesn't come to rest: say what is newer now than what was taken
            self.found = self.look()
            uncertain = self.changed()
        return self.entries(uncertain)

    def by_repo(self) -> dict[Path, _Checkout]:
        out: dict[Path, _Checkout] = {}
        for c in self.found:
            out.setdefault(c.common, c)
        return out

    def items(self) -> Iterator[tuple[tuple, _Checkout]]:
        for c in self.found:
            yield from (((c.path, name, -1), c) for name in c.files)
            yield from (((c.path, *k), c) for k in c.staged)

    def take(self) -> bool:
        """Take all that is new or has changed since it was taken. False when there is nothing like that."""
        repos = {k: (c, self.repo(c)) for k, c in self.by_repo().items()}
        new = {k: v for k, v in repos.items() if k not in self.repos or self.repos[k][0] != v[1]}
        for k, (c, r) in new.items():
            self.look_into(k, c, r)
        fresh = [x for x in self.in_commits.values() if x not in self.told]
        if fresh:               # before any of it is copied
            print("These look like secrets and are already in commits that no remote has, so they go into the backup with them:")
            print("\n".join(f"  {_text(x)}" for x in fresh))
            self.told |= set(fresh)
        for k, (c, r) in new.items():
            self.repos[k] = r, self.bundle(c, r)
        todo = [(k, c) for k, c in self.items() if not self.same(k, c)]
        by: dict[Path, list] = {}
        for k, c in todo:
            if k[2] < 0:
                self.taken[k] = self.file(c, k[1])
            else:
                by.setdefault(c.path, []).append((k, c))
        for path, rows in by.items():
            with _Objects(path) as objects:
                for k, c in rows:
                    self.taken[k] = self.in_index(objects, c, k)
        return bool(new or todo)

    def same(self, k: tuple, c: _Checkout) -> bool:
        t = self.taken.get(k)
        if not t:
            return False
        if k[2] >= 0:
            return t.sig == c.staged[k[1], k[2]]
        p = c.path / k[1]
        if t.sig is None and not t.entry.get("deleted") or t.sig != _look(p):
            return False
        if t.recent and "sha256" in t.entry:            # a second edit in the same moment shows the same time
            with contextlib.suppress(OSError):
                return F.digest(str(p), raw=True) == t.entry["sha256"]
            return False
        return True

    def changed(self) -> list[str]:
        out = [f"the branches of {_name(self.root, c.path)}" for k, c in self.by_repo().items() if k not in self.repos or self.repos[k][0] != self.repo(c)]
        return out + [_name(self.root, c.path / k[1]) for k, c in self.items() if not self.same(k, c)]

    def file(self, c: _Checkout, rel: str) -> _Taken:
        p, name = c.path / rel, _name(self.root, c.path / rel)
        for _ in range(3):
            sig, entry = _look(p), {"path": rel}
            if sig is None:
                return _Taken(None, {**entry, "deleted": True})
            try:
                st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode):
                    if name not in self.chosen and self.secrets.named(name):
                        return _Taken(sig, out=SECRET)
                    return _Taken(sig, {**entry, "link": F.slash(os.readlink(p))})
                if not stat.S_ISREG(st.st_mode):
                    return _Taken(sig, missed="it is no plain file")
                fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
                with os.fdopen(fd, "rb") as fh:
                    st = os.fstat(fd)
                    sig = _sig(st)
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    chunks = self.read(fh, st.st_size)
                    try:
                        sha, size = self.work.store(chunks if name in self.chosen else self.secrets.through(chunks, name))
                    except _Secret:
                        return _Taken(sig, out=SECRET)
                    whole = _sig(os.fstat(fd)) == sig
            except FileNotFoundError:
                continue
            except OSError:
                return _Taken(_look(p), missed="it can't be read")
            entry |= {"sha256": sha, "size": size, "run": bool(st.st_mode & 0o100) and not system.WINDOWS, "mtime": st.st_mtime_ns}
            if whole:
                break
        else:
            return _Taken(("changing",), entry if "sha256" in entry else {}, missed="" if "sha256" in entry else "it came and went")
        return _Taken(sig, entry, recent=abs(time.time() - st.st_mtime) < RECENT)

    @staticmethod
    def read(fh, size: int) -> Iterator[bytes]:
        """As much as the file had when it was opened: one that grows all the time would never end."""
        while size > 0 and (b := fh.read(min(size, CHUNK))):
            size -= len(b)
            yield b

    def in_index(self, objects: _Objects, c: _Checkout, k: tuple) -> _Taken:
        """A file as it was staged, which can differ from the one in the folder and from every commit."""
        mode, oid = sig = c.staged[k[1], k[2]]
        entry, name = {"path": k[1], "stage": k[2], "mode": mode}, _name(self.root, c.path / k[1])
        if not oid:
            return _Taken(sig, {**entry, "deleted": True})
        if mode == "160000":
            return _Taken(sig, {**entry, "commit": oid})
        if (b := objects.get(oid)) is None:
            return _Taken(sig, missed="git doesn't have what was staged")
        chunks = (b[i:i + CHUNK] for i in range(0, len(b), CHUNK))
        try:
            sha, size = self.work.store(chunks if name in self.chosen else self.secrets.through(chunks, name))
        except _Secret:
            return _Taken(sig, out=SECRET)
        return _Taken(sig, {**entry, "sha256": sha, "size": size})

    # -- commits

    def ends(self, c: _Checkout, r: _Repo) -> tuple[dict[str, str], set[str]]:
        """What the bundle starts from and where it stops: only what git has here."""
        tips, known = r.tips(), {oid for name, oid, _ in r.refs if r.known(name)}
        asked = sorted({*tips.values(), *known})
        rows = _git(c.path, "cat-file", "--batch-check=%(objectname)", stdin="\n".join(asked).encode() + b"\n").splitlines() if asked else []
        here = {x for x in rows if " " not in x}
        for name, oid in tips.items():
            if oid not in here:
                self.broken[f"{name} in {_name(self.root, c.path)}"] = "git doesn't have its commit here"
        return {name: oid for name, oid in tips.items() if oid in here}, known & here

    def look_into(self, k: Path, c: _Checkout, r: _Repo) -> None:
        """Name the secrets in the commits that a bundle will hold, also those that a later commit removed."""
        tips, known = self.ends(c, r)
        seen = self.seen.setdefault(k, {})
        if not tips:
            return
        # `-c`: of a merge only what differs from both sides. The rest is in their own commits, or a remote has it
        shas = _git(c.path, "rev-list", "--stdin", stdin="\n".join([*sorted(set(tips.values())), *(f"^{x}" for x in sorted(known))]).encode() + b"\n")
        rows = _git(c.path, "diff-tree", "--stdin", "--root", "-r", "-c", "--raw", "-z", "--no-renames", "--no-abbrev", "--no-ext-diff",
                    "--diff-filter=d", stdin=shas.encode()).split("\0")
        prefix = c.path if c.git == c.common else k.parent
        commit, i = "", 0
        with _Objects(c.path) as objects:
            for sha in shas.split():
                if sha not in seen:
                    seen[sha] = ""
                    if self.secrets.held((objects.get(sha) or b"").partition(b"\n\n")[2]):
                        self.in_commits[sha] = f"the message of commit {sha[:9]}"
            while i < len(rows):
                if not rows[i].startswith(":"):
                    commit = rows[i].split(" ", 1)[0].strip() or commit
                    i += 1
                    continue
                meta = rows[i].lstrip(":").split(" ")       # a mode and an object for each parent, then the file's own
                mode, oid = meta[len(meta) // 2 - 1], meta[-2]
                rel, i = rows[i + 1], i + 2
                name = _name(self.root, prefix / rel)
                if mode == "160000" or ZERO.fullmatch(oid) or name in self.in_commits:
                    continue
                if oid not in seen:
                    b = objects.get(oid) or b""
                    seen[oid] = "held" if self.secrets.held(b) else "lfs" if b.startswith(b"version https://git-lfs") else "cert" if b"-----BEGIN CERTIFICATE" in b else ""
                if seen[oid] == "held" or self.secrets.named(name, b"-----BEGIN CERTIFICATE" if seen[oid] == "cert" else b""):
                    self.in_commits[name] = f"{name} (commit {commit[:9]})"
                elif seen[oid] == "lfs":
                    self.broken[name] = f"Git LFS keeps what it holds in commit {commit[:9]}, and only its name is in the backup"

    def scratch(self, c: _Checkout) -> Path:
        """An empty repo beside the backup's files. It reads the project's objects, so that names can be given to them without
        writing in the project."""
        d = self.work.folder / "git"
        with _writing():
            if d.exists():
                shutil.rmtree(d)
            for x in (d, d / "refs", d / "objects"):
                os.mkdir(x, 0o700)
            self.work.write("git/HEAD", b"ref: refs/heads/none\n")
            sha1 = c.objects == "sha1"
            self.work.write("git/config", f"[core]\n\trepositoryformatversion = {0 if sha1 else 1}\n\tbare = true\n".encode()
                            + (b"" if sha1 else f"[extensions]\n\tobjectformat = {c.objects}\n".encode()))
        return d

    def bundle(self, c: _Checkout, r: _Repo) -> dict:
        """The repo's entry, with its bundle written: every commit that no remote is known to have."""
        tips, known = self.ends(c, r)
        d, shallow = self.scratch(c), b""
        with contextlib.suppress(FileNotFoundError):
            shallow = (c.common / "shallow").read_bytes()
        with _writing():
            if shallow:
                self.work.write("git/shallow", shallow)
            names = {**tips, **{f"{OURS}known/{i}": oid for i, oid in enumerate(sorted(known))}}
            self.work.write("git/packed-refs", "".join(f"{oid} {name}\n" for name, oid in sorted(names.items())).encode("utf-8", "surrogateescape"))
            errors = self.work.new("git/said")
        sha = None
        with errors:
            p = subprocess.Popen(["git", "bundle", "create", "-q", "-", f"--exclude={OURS}known/*", "--all", "--not", f"--glob={OURS}known/*"], cwd=d,
                                 env=_env(GIT_DIR=str(d), GIT_OBJECT_DIRECTORY=str(c.common / "objects")), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=errors)
            try:
                got = self.work.store(iter(lambda: p.stdout.read(CHUNK), b""))
            finally:
                p.stdout.close()
                rc = p.wait()
        if rc == 0:
            sha = got[0]
        elif b"empty bundle" not in (d / "said").read_bytes():
            raise BackupError(f"git can't read all commits in {_text(c.path)}, so there is no new backup. `git fsck` there says more")
        return {"name": _name(self.root, c.path), "objects": c.objects, "shallow": bool(shallow), "remotes": dict(r.remotes),
                "refs": [list(x) for x in r.refs], "heads": [list(x) for x in r.heads], "stashes": [list(x) for x in r.stashes],
                "bundle": sha, "size": got[1] if sha else 0}

    # -- the list

    def left(self, c: _Checkout) -> Iterator[tuple[str, str]]:
        """What git ignores, by name: a folder by its own, and what looks secret in it each by its own too."""
        for x in c.ignored:
            name = _name(self.root, c.path / x)
            if name in self.chosen:
                continue
            record = x.startswith(".orchestrator/")
            yield name + ("/" if x.endswith("/") else ""), LOCAL if record else SECRET if self.secrets.named(name) else IGNORED
            if x.endswith("/") and not record:
                for d, subs, files in os.walk(c.path / x):
                    subs[:] = [] if "pyvenv.cfg" in files or Path(d).name in hidden.SKIP else [s for s in subs if s not in hidden.SKIP]
                    for f in files:
                        if (n := _name(self.root, Path(d, f))) not in self.chosen and self.secrets.named(n):
                            yield n, SECRET

    def entries(self, uncertain: list[str]) -> dict:
        repos = {k: self.repos[k][1] for k in self.by_repo() if k in self.repos}
        order = {k: i for i, k in enumerate(repos)}
        files = {_at(r["bundle"]): {"sha256": r["bundle"], "size": r["size"]} for r in repos.values() if r["bundle"]}
        left, missed, checkouts = {}, dict(self.broken), []
        for c in self.found:
            left |= dict(self.left(c))
            missed |= {_name(self.root, c.path / x): "it can't be read" for x in c.unread}
            row = {"path": _name(self.root, c.path), "repo": order.get(c.common), "head": c.head, "branch": c.branch, "files": [], "staged": []}
            for rel, stage in [*((x, -1) for x in c.files), *c.staged]:
                name = _name(self.root, c.path / rel)
                if not (t := self.taken.get((c.path, rel, stage))):
                    continue                            # it came after the last look that took anything, and is in `uncertain`
                if t.out:
                    left[name] = t.out
                elif t.missed:
                    missed[name] = t.missed
                elif stage >= 0 or not t.entry.get("deleted") or c.files[rel]:
                    row["files" if stage < 0 else "staged"].append(t.entry)
                    if "sha256" in t.entry:
                        files[_at(t.entry["sha256"])] = {"sha256": t.entry["sha256"], "size": t.entry["size"]}
            checkouts.append(row)
        gone = [x for x in self.chosen if _look(self.root / x) is None]
        missed |= {x: "you added it, and it isn't there any more" for x in gone}
        return {"chosen": sorted(self.chosen), "left_out": sorted(map(list, left.items())), "in_commits": sorted(self.in_commits.values()),
                "uncertain": sorted(set(uncertain)), "missed": sorted(map(list, missed.items())), "repos": list(repos.values()),
                "checkouts": checkouts, "files": files}


# ---------------------------------------------------------------- what the user reads

def _some(names: Iterable[str], most: int = 20) -> str:
    names = list(names)
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _shown(folder: Path, m: dict) -> Backup:
    pairs = lambda k: tuple((_text(a), b) for a, b in m[k])  # noqa: E731
    left, missed = pairs("left_out"), pairs("missed")
    one = {k: tuple(map(_text, m[k])) for k in ("chosen", "in_commits", "uncertain")}
    secret, plain = [a for a, b in left if b == SECRET], [a for a, b in left if b == IGNORED]
    notes = []
    if not m["private"]:
        notes.append("Others can read this backup: its disk keeps no permissions, or not for your account alone. Keep the disk where only you can use it")
    if secret:
        notes.append(f"Left out, since they look like secrets: {_some(secret, 100)}. You can add them one by one, in your own terminal")
    if plain:
        notes.append(f"Left out, since git ignores them: {_some(plain)}")
    if one["chosen"]:
        notes.append(f"Secret files that you added: {_some(one['chosen'], 100)}")
    if one["in_commits"]:
        notes.append(f"These look like secrets and are in it, inside commits: {_some(one['in_commits'], 100)}")
    if one["uncertain"]:
        notes.append(f"Changed all the time while the backup was made, so it may hold an older text of: {_some(one['uncertain'], 100)}")
    if missed:
        notes.append("Not in the backup: " + "; ".join(f"{a} ({b})" for a, b in missed[:100]))
    return Backup(folder, m["id"], _text(m["project"]), m["at"], sum(x["size"] for x in m["files"].values()), m["private"], one["chosen"], left,
                  one["in_commits"], one["uncertain"], missed, tuple(notes))
