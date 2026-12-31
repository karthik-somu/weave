"""backup_when: when a backup is due, and keeping the newest seven (v0.34). Standard library only.

  place_of(loom, place)          where backups go, or None when no place is chosen
  due(loom, occasion, ...)       whether a backup is due now ("end", "pause", or "work")
  run(loom, occasion, ...)       make a backup when due, renew the check date when unchanged, keep the newest seven
  checked_at(backup_or_folder)   UTC timestamp of when a backup was made or last checked
  state(loom)                    local per-project backup schedule state under ~/.weave/backup/

All backups are made with `backup.make` and removed only with `backup.drop`.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import stat
import subprocess
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import backup
import spool_far as F
import system
import textio as T

END = "end"
PAUSE = "pause"
WORK = "work"
OCCASIONS = (END, PAUSE, WORK)

HOUR = 3600
DAY = 86400
KEEP = 7
CHECKED = "checked.txt"
_CHUNK = 1 << 20
_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}


@dataclass(frozen=True)
class Outcome:
    """What happened when weave checked whether a backup was due."""
    status: str                                 # "made", "unchanged", "skipped", "none", "busy", "failed"
    backup: backup.Backup | None = None         # the new backup, or the last one when unchanged
    checked_at: str = ""                        # UTC ISO timestamp of the backup or check
    dropped: tuple[Path, ...] = ()              # old backups removed with backup.drop
    note: str = ""                              # plain text for the user (empty when silent)
    error: str = ""                             # reason when status == "failed"


def _project_key(root: Path | str) -> str:
    return hashlib.sha256(os.path.normcase(os.path.realpath(root)).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _state_dir() -> Path:
    return Path.home() / ".weave" / "backup"


def _state_path(root: Path | str) -> Path:
    return _state_dir() / f"{_project_key(root)}.json"


def _lock_path(root: Path | str) -> Path:
    return _state_dir() / f"{_project_key(root)}.lock"


@contextlib.contextmanager
def _hold_lock(root: Path | str):
    """Non-blocking per-project lock across threads and processes. Yields True if acquired, False if busy."""
    key = _project_key(root)
    with _LOCKS_GUARD:
        tlock = _LOCKS.setdefault(key, threading.Lock())
    if not tlock.acquire(blocking=False):
        yield False
        return
    fh = None
    try:
        lp = _lock_path(root)
        lp.parent.mkdir(parents=True, exist_ok=True)
        fh = open(system.lock_file(lp), "a+b")
        if not system.lock(fh, wait=False):
            yield False
            return
        yield True
    except OSError:
        yield False
    finally:
        if fh is not None:
            with contextlib.suppress(OSError):
                fh.close()
        tlock.release()


def _iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).isoformat(timespec="microseconds")


def _load_state(root: Path | str) -> dict:
    p = _state_path(root)
    if not p.exists():
        return {}
    try:
        data = T.load_json(p)
        return data if isinstance(data, dict) else {}
    except T.BAD_FILE:
        return {}


def _save_state(root: Path | str, data: dict) -> None:
    p = _state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    T.write(tmp, json.dumps(data, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, p)


def state(loom) -> dict:
    """The local backup schedule state for this project, or {} when none exists."""
    return _load_state(Path(loom.root))


def _write_checked(folder: Path, iso_str: str) -> None:
    """Store the renewed UTC check date beside `backup.json` without touching checksummed files."""
    if not folder.is_dir():
        return
    tmp = folder / f".{CHECKED}.{os.getpid()}.tmp"
    try:
        T.write(tmp, iso_str + "\n")
        if not system.WINDOWS:
            with contextlib.suppress(OSError):
                os.chmod(tmp, 0o600)
        os.replace(tmp, folder / CHECKED)
    except OSError:
        with contextlib.suppress(OSError):
            if tmp.exists():
                os.unlink(tmp)


def checked_at(b: backup.Backup | Path) -> str:
    """The UTC ISO timestamp when `b` was made or last verified unchanged."""
    folder = b.folder if isinstance(b, backup.Backup) else Path(b)
    p = folder / CHECKED
    if p.is_file():
        with contextlib.suppress(T.BAD_FILE):
            text = T.read(p).strip()
            if text:
                return text
    if isinstance(b, backup.Backup):
        return b.at
    with contextlib.suppress(T.BAD_FILE):
        m = T.load_json(folder / backup.LIST)
        if isinstance(m, dict) and isinstance(m.get("at"), str):
            return m["at"]
    return ""


def place_of(loom, place: Path | str | None = None) -> Path | None:
    """The chosen backup folder for this project, or None when none is configured."""
    raw = place
    if raw is None and hasattr(loom, "c"):
        raw = loom.c("backup", "place", "")
    text = os.fspath(raw).strip() if raw is not None else ""
    if not text:
        return None
    return Path(os.path.expanduser(text))


def _check_occasion(occasion: str) -> None:
    if occasion not in OCCASIONS:
        raise ValueError(f"unknown backup occasion {occasion!r}; expected one of {OCCASIONS}")


def _elapsed(now: float, mono: float, prev_wall, prev_mono) -> float:
    """Seconds elapsed since `(prev_wall, prev_mono)`, resilient to a wall clock that jumped backwards."""
    if prev_wall is None:
        return float("inf")
    wall_dt = now - float(prev_wall)
    if wall_dt < 0:
        if prev_mono is not None and mono >= float(prev_mono):
            return mono - float(prev_mono)
        return 0.0
    return wall_dt


def _is_due(st: dict, occasion: str, now: float, mono: float) -> bool:
    if occasion in (END, PAUSE) or st.get("pending_retry"):
        return True
    return _elapsed(now, mono, st.get("last_ok_at"), st.get("last_ok_mono")) >= HOUR


def _clear_failure(st: dict) -> None:
    for k in ("pending_retry", "failed_at", "said_at", "said_mono", "last_error"):
        st.pop(k, None)


def _git_env() -> dict:
    return {**F.git_env(), "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1"}


def _git_run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-c", "log.showSignature=false", *args],
        cwd=cwd,
        capture_output=True,
        env=_git_env(),
    )


def _not_a_record(rel: str) -> bool:
    parts = rel.split("/")
    return rel.endswith(".tmp") or any("/".join(parts[:i]) in backup.NOT_RECORDS for i in range(1, len(parts) + 1))


def _real_folder(p: Path) -> bool:
    try:
        st = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and getattr(st, "st_reparse_tag", 0) not in (0xA0000003, 0xA000000C)


def _walk_rel(top: Path, rel: str) -> list[str]:
    p = top / rel
    if not _real_folder(p):
        return [rel]
    out = []
    for d, subs, names in os.walk(p):
        subs.sort()
        names.sort()
        for x in list(subs):
            if not _real_folder(Path(d, x)):
                subs.remove(x)
                names.append(x)
        out.extend(F.under(os.path.join(d, x), top) for x in sorted(names))
    return out


def _hash_file(h: hashlib._Hash, p: Path) -> None:
    try:
        st = os.lstat(p)
    except OSError:
        h.update(b"missing\0")
        return
    if stat.S_ISLNK(st.st_mode):
        with contextlib.suppress(OSError):
            h.update(b"link\0" + F.slash(os.readlink(p)).encode("utf-8", "surrogateescape") + b"\0")
            return
        h.update(b"link-err\0")
        return
    if not stat.S_ISREG(st.st_mode):
        h.update(f"other:{stat.S_IFMT(st.st_mode)}\0".encode())
        return
    run_bit = bool(st.st_mode & 0o100) and not system.WINDOWS
    h.update(f"file:{st.st_size}:{int(run_bit)}\0".encode())
    fh_hash = hashlib.sha256()
    try:
        with open(p, "rb") as fh:
            while b := fh.read(_CHUNK):
                fh_hash.update(b)
    except OSError:
        h.update(b"read-err\0")
        return
    h.update(fh_hash.hexdigest().encode() + b"\0")


def _checkouts(loom) -> list[tuple[Path, Path, Path]]:
    """Every checkout of the project: (path, git_dir, common_dir), in stable order."""
    root = Path(loom.root)
    tops = [r.path for r in loom.repos()] if hasattr(loom, "repos") else [root]
    todo = [(p, True) for p in tops]
    done: set[str] = set()
    out: list[tuple[Path, Path, Path]] = []
    while todo:
        path, own = todo.pop(0)
        real = os.path.normcase(os.path.realpath(path))
        if real in done or not path.is_dir():
            continue
        done.add(real)
        r = _git_run(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
        if r.returncode != 0:
            continue
        lines = F.decode(r.stdout).splitlines()
        if len(lines) < 3:
            continue
        top, git_dir, common_dir = lines[0], Path(os.path.realpath(lines[1])), Path(os.path.realpath(lines[2]))
        if os.path.normcase(os.path.realpath(top)) != real:
            continue
        out.append((path, git_dir, common_dir))
        if own or git_dir == common_dir:
            wt = _git_run(path, "worktree", "list", "--porcelain")
            if wt.returncode == 0:
                first = True
                for block in F.decode(wt.stdout).split("\n\n"):
                    row = dict(line.partition(" ")[::2] for line in block.splitlines())
                    if "worktree" in row:
                        if not first:
                            todo.append((Path(row["worktree"]), False))
                        first = False
        ls = _git_run(path, "ls-files", "-s", "-z")
        if ls.returncode == 0:
            for item in F.decode(ls.stdout).split("\0"):
                if not item:
                    continue
                meta, name = item.split("\t", 1)
                if meta.startswith("160000 ") and os.path.lexists(path / name / ".git"):
                    todo.append((path / name, False))
    out.sort(key=lambda x: os.path.normcase(os.path.realpath(x[0])))
    return out


def _fingerprint_project(loom, chosen: Iterable[str] = ()) -> str:
    """Deterministic SHA-256 of everything in `loom` that a backup captures."""
    root = Path(loom.root)
    h = hashlib.sha256()
    chosen_sorted = sorted(set(chosen))
    h.update(("chosen:" + "\0".join(chosen_sorted) + "\n").encode("utf-8", "surrogateescape"))
    seen_repos: set[Path] = set()
    for path, _git_dir, common in _checkouts(loom):
        rel_root = F.slash(os.path.relpath(os.path.normpath(path), os.path.normpath(root)))
        h.update(f"checkout:{rel_root}\0".encode("utf-8", "surrogateescape"))
        if common not in seen_repos:
            seen_repos.add(common)
            for cmd in (
                ("for-each-ref", "--format=%(refname)%00%(objectname)%00%(symref)"),
                ("stash", "list", "-z", "--format=%H%x09%gs"),
                ("config", "-z", "--get-regexp", r"^remote\..*\.url$"),
            ):
                r = _git_run(path, *cmd)
                h.update(r.stdout + b"\0")
        for ref in ("HEAD", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD"):
            r = _git_run(path, "rev-parse", "--verify", "-q", ref)
            h.update(f"{ref}:".encode() + r.stdout.strip() + b"\0")
        sym = _git_run(path, "symbolic-ref", "-q", "HEAD")
        h.update(b"sym:" + sym.stdout.strip() + b"\0")
        st = _git_run(path, "status", "--porcelain=v2", "-z", "--untracked-files=all", "--ignored=matching", "--no-renames", "--ignore-submodules=none")
        files_to_hash: set[str] = set()
        for entry in F.decode(st.stdout).split("\0"):
            if not entry:
                continue
            kind = entry[:1]
            if kind == "1":
                parts = entry.split(" ", 8)
                if len(parts) == 9:
                    h.update((entry + "\0").encode("utf-8", "surrogateescape"))
                    files_to_hash.add(parts[8])
            elif kind == "u":
                parts = entry.split(" ", 10)
                if len(parts) == 11:
                    h.update((entry + "\0").encode("utf-8", "surrogateescape"))
                    files_to_hash.add(parts[10])
            elif kind == "?":
                name = entry[2:]
                if not name.endswith("/"):
                    files_to_hash.add(name)
            elif kind == "!":
                name = entry[2:]
                top = name.split("/", 1)[0]
                if top in (".orchestrator", ".weave"):
                    for rel in _walk_rel(path, name.rstrip("/")):
                        if not (top == ".orchestrator" and _not_a_record(rel.split("/", 1)[1])):
                            files_to_hash.add(rel)
        for name in chosen_sorted:
            p = os.path.normpath(root / name)
            top_norm = os.path.normpath(path)
            if os.path.normcase(p).startswith(os.path.normcase(top_norm) + os.sep):
                files_to_hash.add(F.under(p, top_norm))
        for rel in sorted(files_to_hash):
            h.update(f"f:{rel}\0".encode("utf-8", "surrogateescape"))
            _hash_file(h, path / rel)
    return h.hexdigest()


def _belongs_to_project(b: backup.Backup, key: str, project_name: str) -> bool:
    p = b.folder / backup.LIST
    if p.is_file():
        with contextlib.suppress(T.BAD_FILE):
            m = T.load_json(p)
            if isinstance(m, dict) and "key" in m:
                return m["key"] == key
    return b.project == project_name


def _project_backups(listed_fn, target: Path, root: Path) -> list[backup.Backup]:
    key = _project_key(root)
    return [b for b in listed_fn(target) if _belongs_to_project(b, key, root.name)]


def _trim(target: Path, root: Path, newest: backup.Backup, listed_fn, drop_fn, keep: int = KEEP) -> list[Path]:
    """Keep `newest` plus the newest `keep - 1` other complete backups of this project; drop the rest via `backup.drop`."""
    complete = _project_backups(listed_fn, target, root)
    others = [b for b in complete if b.id != newest.id]
    stale = others[max(0, keep - 1):]
    dropped: list[Path] = []
    for old in stale:
        try:
            drop_fn(target, old)
            dropped.append(old.folder)
        except (backup.BackupError, OSError):
            continue
    return dropped


def due(loom, occasion: str, *, place: Path | str | None = None, now: float | None = None, mono: float | None = None) -> bool:
    """Whether a backup is due now for `occasion`."""
    _check_occasion(occasion)
    if place_of(loom, place) is None:
        return False
    now = time.time() if now is None else float(now)
    mono = time.monotonic() if mono is None else float(mono)
    return _is_due(_load_state(Path(loom.root)), occasion, now, mono)


def run(
    loom,
    occasion: str,
    *,
    place: Path | str | None = None,
    now: float | None = None,
    mono: float | None = None,
    make=None,
    listed=None,
    drop=None,
) -> Outcome:
    """Run a scheduled backup check for `occasion`."""
    _check_occasion(occasion)
    target = place_of(loom, place)
    if target is None:
        return Outcome("none")
    now = time.time() if now is None else float(now)
    mono = time.monotonic() if mono is None else float(mono)
    root = Path(loom.root)

    with _hold_lock(root) as acquired:
        if not acquired:
            return Outcome("busy")
        st = _load_state(root)
        if not _is_due(st, occasion, now, mono):
            return Outcome("skipped", checked_at=st.get("checked_at", ""))

        make_fn = backup.make if make is None else make
        listed_fn = backup.listed if listed is None else listed
        drop_fn = backup.drop if drop is None else drop

        try:
            existing = _project_backups(listed_fn, target, root)
            latest = existing[0] if existing else None
            chosen = latest.chosen if latest else ()
            fp = _fingerprint_project(loom, chosen)

            checked_iso = _iso(now)
            prev_checked = st.get("checked_at", "")
            if prev_checked and checked_iso < prev_checked:
                checked_iso = prev_checked

            if latest is not None and st.get("last_id") == latest.id and st.get("fingerprint") == fp:
                _write_checked(latest.folder, checked_iso)
                _clear_failure(st)
                st.update({
                    "last_ok_at": now,
                    "last_ok_mono": mono,
                    "checked_at": checked_iso,
                })
                _save_state(root, st)
                return Outcome("unchanged", backup=latest, checked_at=checked_iso)

            made = make_fn(loom, target)
            _write_checked(made.folder, checked_iso)
            dropped = _trim(target, root, made, listed_fn, drop_fn)
            _clear_failure(st)
            st.update({
                "last_id": made.id,
                "fingerprint": fp,
                "last_ok_at": now,
                "last_ok_mono": mono,
                "checked_at": checked_iso,
            })
            _save_state(root, st)
            return Outcome("made", backup=made, checked_at=checked_iso, dropped=tuple(dropped))
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
            should_say = _elapsed(now, mono, st.get("said_at"), st.get("said_mono")) >= DAY
            st["pending_retry"] = True
            st["failed_at"] = now
            st["last_error"] = reason
            note = ""
            if should_say:
                st["said_at"] = now
                st["said_mono"] = mono
                note = f"Backup didn't finish: {reason}. Work goes on; weave will try again at the next occasion"
            with contextlib.suppress(OSError):
                _save_state(root, st)
            return Outcome("failed", checked_at=st.get("checked_at", ""), note=note, error=reason)
