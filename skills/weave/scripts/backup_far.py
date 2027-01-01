"""backup_far: a backup on another computer of the user's (v0.34). Standard library only.

  make, listed, drop    those of backup.py, for a place that is a folder on a disk or `computer:folder`

To another computer, `backup.make` first writes the backup into a folder of this one that only this account can read. It goes
over the ssh connection that Test copies use, in one piece, to a folder that is `.weave-unfinished-<id>` until the other
computer has compared each file with its fingerprint. There the checks of backup.py run on what is there: their source is
sent along, so nothing is installed.
"""
from __future__ import annotations

import contextlib
import hashlib
import inspect
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path

import backup
import spool
import spool_far as F
import system
import textio as T
from backup import (CHUNK, LIST, MARKS, OPEN, PART, STALE, SUMS, Backup, BackupError, _finished, _fingerprint, _id_of, _keep,
                    _load, _only_mine, _place, _real_file, _real_folder, _remove, _shown, _size, _sweep, _text)

REACH = 25                  # seconds to reach the other computer when nobody is there to see it wait


# ---------------------------------------------------------------- the three ways in

def make(loom, place: Path | str, add: Iterable[str] = (), remove: Iterable[str] = ()) -> Backup:
    """`backup.make`. A folder that a cloud service syncs is refused."""
    far = _elsewhere(place)
    if not far:
        if why := cloud(os.fspath(place)):
            raise BackupError(why)
        return backup.make(loom, place, add, remove)
    target, folder = far
    with _writing(), _reached(target, "there is no new backup") as there, _staging() as staging:
        for name, m in there.ask("list", folder=folder, making=True):
            _stub(staging, m)               # `backup.make` reads from it what was chosen and told before
        made = backup.make(loom, staging, add, remove)
        m = T.load_json(made.folder / LIST)

        def send(w):
            for rel, x in sorted(m["files"].items()):
                with open(made.folder / rel, "rb") as fh:
                    while b := fh.read(CHUNK):
                        w.write(b)
        try:
            where, m = there.ask("put", send, folder=folder, name=made.folder.name, manifest=m)
        except spool.SpoolError as exc:             # the answer can be lost after all of it arrived
            raise BackupError(_sentence(exc, "the new backup may not be there")) from None
    return _shown(Path(where), m)


def listed(place: Path | str) -> list[Backup]:
    """`backup.listed`."""
    far = _elsewhere(place)
    if not far:
        return backup.listed(place)
    with _reached(far[0], "the backups there couldn't be listed") as there:
        return [_shown(Path(where), m) for where, m in there.ask("list", folder=far[1])]


def drop(place: Path | str, which: Backup | Path | str) -> None:
    """`backup.drop`."""
    far = _elsewhere(place)
    if not far:
        return backup.drop(place, which)
    where, id_ = (which.folder, which.id) if isinstance(which, Backup) else (Path(which), "")
    with _reached(far[0], "the backup may not be deleted") as there:
        there.ask("drop", folder=far[1], backup=where.as_posix(), id=id_)


def _elsewhere(place: Path | str) -> tuple[str, str] | None:
    """(computer, folder) for `computer:folder`, None for a folder here. As for scp, a `/` before the `:` means a folder."""
    if not isinstance(place, str) or ":" not in place or re.match(r"[^:]*[/\\]", place) or system.WINDOWS and re.match(r"[A-Za-z]:", place):
        return None
    target, _, folder = place.partition(":")
    if not target or target.startswith("-") or re.search(r"[\s;&|<>$`'\"]", target) or not folder:
        raise BackupError(f"{_text(place)} isn't `computer:folder`, with a computer as ssh takes it, such as `mini` or `me@mini`. Nothing was done")
    return target, folder


# ---------------------------------------------------------------- a folder that a cloud service syncs (runs on both computers)

def cloud(folder: str) -> str:
    """Why this folder can't hold a backup, or "" when weave can't tell that a cloud service syncs it."""
    names = {"dropbox", "onedrive", "google drive", "googledrive", "my drive", "icloud drive", "iclouddrive", "pcloud drive",
             "pclouddrive", "nextcloud", "owncloud", "megasync", "box sync", "proton drive", "protondrive"}
    given = os.path.abspath(os.path.expanduser(folder))
    set_up = [os.environ.get(x) for x in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")]
    for p in (Path(given), Path(os.path.realpath(given))):
        parts = [x.lower() for x in p.parts]
        found = any(x in names or x.startswith(("onedrive - ", "onedrive-", "dropbox (", "googledrive-"))
                    or i and parts[i - 1] == "library" and x in ("mobile documents", "cloudstorage") for i, x in enumerate(parts))
        for d in (p, *p.parents):
            with contextlib.suppress(OSError):
                # `.dropbox` as a folder is the program's own settings, in the home folder
                found = found or (d / ".dropbox.cache").is_dir() or (d / ".dropbox").is_file() or (d / ".owncloudsync.log").is_file() \
                    or any(d.glob(".sync_*.db"))
        for top in filter(None, set_up):
            a, b = os.path.normcase(str(p)), os.path.normcase(os.path.realpath(top))
            found = found or a == b or a.startswith(b + os.sep)
        if found:
            return f"{folder} is in a folder that a cloud service syncs, so a backup there would go to the cloud. Choose another folder. Nothing was done"
    return ""


# ---------------------------------------------------------------- this side of the connection

class _Far(spool.Ssh):
    """The connection of Test copies, for this module's own code on the other computer."""

    def __init__(self, target: str):
        # pythonw.exe has no stdin or stdout, which `spool.person` can't take: nobody is there
        nobody = not (sys.stdin and sys.stdout and spool.person())
        super().__init__(target, batch=nobody)          # batch mode: ssh asks nothing
        # ssh keeps the first value it gets: a connection that went silent ends after 20 seconds
        self.opts = ["-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=4", *self.opts]
        self.until = time.monotonic() + REACH if nobody else 0

    def _run(self, what: str, command: str, feed=None) -> tuple[int, str]:
        if what != "look" or not self.until:
            return super()._run(what, command, feed)
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errs:     # a shared connection keeps it open
            try:
                p = system.start(self.argv(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errs)
            except FileNotFoundError:
                raise spool.SpoolError("ssh isn't installed on this computer") from None
            try:
                out, _ = p.communicate(timeout=max(0.1, self.until - time.monotonic()))
            except BaseException as exc:
                system.end_tree(p, hard=True)       # what ssh started too, such as a ProxyCommand: it can hold the answer open
                p.wait()
                p.stdout.close()
                if isinstance(exc, subprocess.TimeoutExpired):
                    raise spool.SpoolError(f"{self.target} didn't answer") from None
                raise
            system.let_go(p)
            errs.seek(0)
            if p.returncode == 255:
                raise spool.SpoolError(self._why(errs.read()))
        return p.returncode, out.decode("utf-8", "replace")

    def ask(self, op: str, feed=None, **req):
        self.find()
        code = _far_code()

        def send(w):
            w.write(b"%d\n" % len(code) + code + json.dumps({"op": op, **req}).encode() + b"\n")
            if feed:
                feed(w)
            w.flush()
        rc, out = self._run(op, self.far(op), send)
        line = next((x for x in out.splitlines() if x.startswith(F.MARK)), None)
        if line is None:
            raise spool.SpoolError(f"{self.target} stopped half-way (exit {rc})")
        answer = json.loads(line[len(F.MARK):])
        if "far" in answer:
            raise BackupError(f"on {self.target}: {answer['far']}")
        return answer["ok"]


def _sentence(exc: Exception, then: str) -> str:
    """Of what ssh said, the first sentence, and what that means here."""
    return f"{str(exc).split('. ')[0].rstrip('.?')}, so {then}"


@contextlib.contextmanager
def _writing():
    try:
        yield
    except OSError as exc:
        raise BackupError(f"the backup couldn't be made: {T.explain(exc)}") from None


@contextlib.contextmanager
def _reached(target: str, then: str):
    there = _Far(target)
    try:
        yield there
    except spool.SpoolError as exc:
        raise BackupError(_sentence(exc, then)) from None
    finally:
        there.close()


@contextlib.contextmanager
def _staging():
    """A folder for one backup on its way. A break can leave one behind, which the next removes."""
    top = Path.home() / ".weave" / "backup-staging"
    top.mkdir(mode=0o700, parents=True, exist_ok=True)
    for d in top.iterdir():
        with contextlib.suppress(OSError):
            if time.time() - os.lstat(d).st_mtime < STALE:
                continue
            with open(d / "lock", "ab") as mark:
                if not system.lock(mark, wait=False):
                    continue
            system.rmtree(d)
    d = Path(tempfile.mkdtemp(dir=top))             # only this account can read it
    try:
        with open(d / "lock", "wb") as mark:
            system.lock(mark, wait=False)
            (d / "place").mkdir(mode=0o700)
            yield d / "place"
    finally:
        system.rmtree(d, ignore_errors=True)


def _stub(staging: Path, m: dict) -> None:
    """The list of a backup that is over there, without its files."""
    d = staging / f"before-{m['id']}"
    d.mkdir(mode=0o700)
    text = json.dumps({**m, "files": {}}).encode()
    (d / LIST).write_bytes(text)
    (d / SUMS).write_bytes(f"{hashlib.sha256(text).hexdigest()}  {LIST}\n".encode())


# ---------------------------------------------------------------- the other side: only what `_far_code` sends runs there

def _far_list(q: dict, src) -> list:
    if q.get("making") and (why := cloud(q["folder"])):
        raise BackupError(why)
    return [[folder.as_posix(), m] for folder, m in _finished(_place(q["folder"]))]


def _far_put(q: dict, src) -> list:
    """Take one backup off the connection. It counts when each file has its fingerprint."""
    place, m = _place(q["folder"]), q["manifest"]
    _sweep(place)
    part = place / f"{PART}{m['id']}"

    def new(rel: str):
        return os.fdopen(os.open(part / rel, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb")

    def keep(fh) -> None:
        fh.flush()
        os.fsync(fh.fileno())

    os.mkdir(part, 0o700)
    try:
        m["private"] = _only_mine(part)
        with new(OPEN) as mark:                         # locked while it arrives, so no other backup clears it away
            mark.write(b"weave: this backup isn't finished\n")
            mark.flush()
            with contextlib.suppress(OSError):          # a disk without locks
                system.lock(mark, wait=False)
            folders = {part}
            for rel, x in sorted(m["files"].items()):
                for d in reversed(Path(rel).parents[:-1]):
                    if (part / d) not in folders:
                        os.mkdir(part / d, 0o700)
                        folders.add(part / d)
                with new(rel) as fh:
                    left = x["size"]
                    while left and (b := src.read(min(left, CHUNK))):
                        fh.write(b)
                        left -= len(b)
                    keep(fh)
                if left:
                    raise BackupError("the backup didn't arrive whole. There is no new backup")
            for rel, x in m["files"].items():
                if _fingerprint(part / rel) != x["sha256"]:
                    raise BackupError("what arrived isn't what was sent. There is no new backup")
            text = json.dumps(m, indent=1).encode()
            sums = {LIST: hashlib.sha256(text).hexdigest(), **{rel: x["sha256"] for rel, x in m["files"].items()}}
            for name, raw in ((LIST, text), (SUMS, "".join(f"{sha}  {rel}\n" for rel, sha in sums.items()).encode())):
                with new(name) as fh:
                    fh.write(raw)
                    keep(fh)
            if _load(part) != json.loads(text):
                raise BackupError("the list reads back differently, so that disk can't be trusted. There is no new backup")
        os.unlink(part / OPEN)
        for d in folders:
            _keep(d)
        os.rename(part, place / q["name"])
    except BaseException:
        with contextlib.suppress(OSError):
            _remove(part)
        raise
    _keep(place)
    return [(place / q["name"]).as_posix(), m]


def _far_drop(q: dict, src) -> None:
    where = Path(q["backup"])
    backup.drop(q["folder"], Backup(where, q["id"], "", "", 0, False) if q["id"] else where)


def _far_main() -> None:
    src = sys.stdin.buffer
    q = json.loads(src.readline())
    try:
        out = {"ok": {"list": _far_list, "put": _far_put, "drop": _far_drop}[q["op"]](q, src)}
    except BackupError as exc:
        out = {"far": str(exc)}
    except OSError as exc:
        out = {"far": T.explain(exc)}
    print(F.MARK + json.dumps(out), flush=True)


# what stands there for the modules that the sent functions use
_FAR_HEAD = r'''from __future__ import annotations
import contextlib, hashlib, json, os, re, shutil, stat, subprocess, sys, time, types
from pathlib import Path

def _lock(fh, wait=True):
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True

class BackupError(Exception):
    pass

class Backup:
    def __init__(self, folder, id, *_):
        self.folder, self.id = folder, id

system = types.SimpleNamespace(WINDOWS=os.name == "nt", lock=_lock)
T = types.ModuleType("textio")
'''


def _far_code() -> bytes:
    """One program for the other computer: textio, the checks and deleting of backup.py, and this module's far side."""
    parts = [_FAR_HEAD, f"exec(compile({inspect.getsource(T)!r}, 'textio', 'exec'), T.__dict__)\n"]
    parts += [f"{n} = {getattr(backup, n)!r}\n" for n in ("LIST", "SUMS", "OPEN", "PART", "MARKS", "CHUNK", "STALE")]
    parts.append(f"F = types.SimpleNamespace(MARK={F.MARK!r})\n")
    parts += [inspect.getsource(f) for f in (_text, _place, _real_folder, _real_file, _id_of, _fingerprint, _load, _finished, _size, _remove,
                                             _sweep, _only_mine, _keep, backup.drop, cloud, _far_list, _far_put, _far_drop, _far_main)]
    parts.append("backup = types.SimpleNamespace(drop=drop)\n_far_main()\n")     # last: a program that arrived in part does nothing
    return "\n".join(parts).encode()
