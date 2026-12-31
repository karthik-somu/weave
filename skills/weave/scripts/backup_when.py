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
import math
import os
import stat
import threading
import time
import types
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
UNSAVED = "unsaved.txt"         # a backup's project fingerprint, kept beside it when the schedule couldn't be saved.
                                # While it is there, the backup's check date counts for the hour too
_TIMES = ("last_ok_at", "last_ok_mono", "failed_at", "said_at", "said_mono")      # numbers in the schedule file
_TEXTS = ("last_id", "fingerprint", "checked_at", "last_error")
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
        acquired = system.lock(fh, wait=False)
        yield acquired
    finally:
        if fh is not None:
            with contextlib.suppress(OSError):
                fh.close()
        tlock.release()


def _iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).isoformat(timespec="microseconds")


def _load_state(root: Path | str) -> dict:
    """What the schedule file says. A damaged one counts as none, and a value that can't be right as absent."""
    try:
        data = T.load_json(_state_path(root))
    except T.BAD_FILE:
        return {}
    if not isinstance(data, dict):
        return {}
    for k in _TIMES:
        if type(data.get(k)) not in (int, float) or not math.isfinite(data[k]):
            data.pop(k, None)
    for k in _TEXTS:
        if not isinstance(data.get(k), str):
            data.pop(k, None)
    history = data.get("history")
    data["history"] = [x for x in history if isinstance(x, str)] if isinstance(history, list) else []
    return data


def _save_state(root: Path | str, data: dict) -> None:
    p = _state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    T.write(tmp, json.dumps(data, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, p)


def state(loom) -> dict:
    """The local backup schedule state for this project, or {} when none exists."""
    return _load_state(Path(loom.root))


def _write_beside(folder: Path, name: str, text: str) -> None:
    """Keep a line of text beside `backup.json` without touching checksummed files. Best effort."""
    if not folder.is_dir():
        return
    tmp = folder / f".{name}.{os.getpid()}.tmp"
    try:
        T.write(tmp, text + "\n")
        if not system.WINDOWS:
            with contextlib.suppress(OSError):
                os.chmod(tmp, 0o600)
        os.replace(tmp, folder / name)
    except OSError:
        with contextlib.suppress(OSError):
            if tmp.exists():
                os.unlink(tmp)


def _read_beside(folder: Path, name: str) -> str:
    with contextlib.suppress(*T.BAD_FILE):
        return T.read(folder / name).strip()
    return ""


def _write_checked(folder: Path, iso_str: str) -> None:
    """Store the renewed UTC check date."""
    _write_beside(folder, CHECKED, iso_str)


def checked_at(b: backup.Backup | Path) -> str:
    """The UTC ISO timestamp when `b` was made or last verified unchanged."""
    folder = b.folder if isinstance(b, backup.Backup) else Path(b)
    text = _read_beside(folder, CHECKED)
    if text:
        return text
    if isinstance(b, backup.Backup):
        return b.at
    with contextlib.suppress(*T.BAD_FILE):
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
        return float("inf")
    return wall_dt


def _is_due(st: dict, occasion: str, now: float, mono: float) -> bool:
    if occasion in (END, PAUSE) or st.get("pending_retry"):
        return True
    return _elapsed(now, mono, st.get("last_ok_at"), st.get("last_ok_mono")) >= HOUR


def _last_ok_beside(target: Path, root: Path, st: dict, now: float, listed_fn) -> float | None:
    """When the newest backup was last found up to date, if the schedule couldn't save that. Else None."""
    with contextlib.suppress(backup.BackupError, ValueError, *T.BAD_FILE):
        order = _newest_first(_project_backups(listed_fn, target, root), st.get("history", []), _iso(now))
        if order and _read_beside(order[0].folder, UNSAVED):
            at = dt.datetime.fromisoformat(checked_at(order[0])).timestamp()
            if at > st.get("failed_at", float("-inf")):         # a failure after it is tried again
                return at
    return None


def _due_now(target: Path, root: Path, st: dict, occasion: str, now: float, mono: float, listed_fn) -> bool:
    if not _is_due(st, occasion, now, mono):
        return False
    return occasion != WORK or _elapsed(now, mono, _last_ok_beside(target, root, st, now, listed_fn), None) >= HOUR


def _clear_failure(st: dict) -> None:
    for k in ("pending_retry", "failed_at", "said_at", "said_mono", "last_error"):
        st.pop(k, None)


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


def _checkouts(loom) -> list[tuple[Path, Path, Path, bytes, list[str]]]:
    """Every checkout of the project: (path, git_dir, common_dir, status_stdout, flagged_files), in stable order."""
    root = Path(loom.root)
    tops = [r.path for r in loom.repos()] if hasattr(loom, "repos") else [root]
    todo = [(p, True) for p in tops]
    done: set[str] = set()
    out: list[tuple[Path, Path, Path, bytes, list[str]]] = []
    while todo:
        path, own = todo.pop(0)
        real = os.path.normcase(os.path.realpath(path))
        if real in done or not path.is_dir():
            continue
        done.add(real)
        r = backup._run(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
        if r.returncode != 0:
            continue
        lines = F.decode(r.stdout).splitlines()
        if len(lines) < 3:
            continue
        top, git_dir, common_dir = lines[0], Path(os.path.realpath(lines[1])), Path(os.path.realpath(lines[2]))
        if os.path.normcase(os.path.realpath(top)) != real:
            continue
        if own or git_dir == common_dir:
            wt = backup._run(path, "worktree", "list", "--porcelain")
            if wt.returncode == 0:
                first = True
                for block in F.decode(wt.stdout).split("\n\n"):
                    row = dict(line.partition(" ")[::2] for line in block.splitlines())
                    if "worktree" in row:
                        if not first:
                            todo.append((Path(row["worktree"]), False))
                        first = False
        flagged: list[str] = []
        ls = backup._run(path, "ls-files", "-v", "-s", "-z")
        if ls.returncode == 0:
            for item in F.decode(ls.stdout).split("\0"):
                if not item:
                    continue
                meta, name = item.split("\t", 1)
                if meta[2:8] == "160000" and os.path.lexists(path / name / ".git"):
                    todo.append((path / name, False))
                elif meta[0].islower() or meta[0] == "S":
                    flagged.append(name)
        st = backup._run(path, "status", "--porcelain=v2", "-z", "--untracked-files=all", "--ignored=matching", "--no-renames", "--ignore-submodules=none")
        for entry in F.decode(st.stdout).split("\0"):
            if entry.startswith("? ") and entry[2:].endswith("/"):
                todo.append((path / entry[2:], False))
        out.append((path, git_dir, common_dir, st.stdout, flagged))
    out.sort(key=lambda x: os.path.normcase(os.path.realpath(x[0])))
    return out


def _fingerprint_project(loom, chosen: Iterable[str] = ()) -> str:
    """Deterministic SHA-256 of everything in `loom` that a backup captures."""
    root = Path(loom.root)
    h = hashlib.sha256()
    chosen_sorted = sorted(set(chosen))
    h.update(("chosen:" + "\0".join(chosen_sorted) + "\n").encode("utf-8", "surrogateescape"))
    seen_repos: set[Path] = set()
    for path, _git_dir, common, st_stdout, flagged in _checkouts(loom):
        rel_root = F.slash(os.path.relpath(os.path.normpath(path), os.path.normpath(root)))
        h.update(f"checkout:{rel_root}\0".encode("utf-8", "surrogateescape"))
        if common not in seen_repos:
            seen_repos.add(common)
            for cmd in (
                ("for-each-ref", "--format=%(refname)%00%(objectname)%00%(symref)"),
                ("stash", "list", "-z", "--format=%H%x09%gs"),
                ("config", "-z", "--get-regexp", r"^remote\..*\.url$"),
            ):
                r = backup._run(path, *cmd)
                h.update(r.stdout + b"\0")
        for ref in ("HEAD", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD"):
            r = backup._run(path, "rev-parse", "--verify", "-q", ref)
            h.update(f"{ref}:".encode() + r.stdout.strip() + b"\0")
        sym = backup._run(path, "symbolic-ref", "-q", "HEAD")
        h.update(b"sym:" + sym.stdout.strip() + b"\0")
        files_to_hash: set[str] = set(flagged)
        for entry in F.decode(st_stdout).split("\0"):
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
                    for rel in backup._Taking.under(types.SimpleNamespace(path=path, unread=[]), name.rstrip("/")):
                        if not (top == ".orchestrator" and backup._Taking.not_a_record(rel.split("/", 1)[1])):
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
        with contextlib.suppress(*T.BAD_FILE):
            m = T.load_json(p)
            if isinstance(m, dict) and "key" in m:
                return m["key"] == key
    return b.project == project_name


def _project_backups(listed_fn, target: Path, root: Path) -> list[backup.Backup]:
    key = _project_key(root)
    return [b for b in listed_fn(target) if _belongs_to_project(b, key, root.name)]


def _newest_first(complete: list[backup.Backup], history: Iterable[str], now_iso: str) -> list[backup.Backup]:
    """`complete` in the order they were made, the newest first.

    `history` holds that order for the ones the schedule has seen. Any other (made by hand, say) is newer than
    those, unless its date is before one of theirs that isn't ahead of the clock. With no history, dates
    decide, and dates ahead of the clock go last.
    """
    by_id = {b.id: b for b in complete}
    known = [by_id.pop(bid) for bid in history if bid in by_id]
    others = sorted(by_id.values(), key=lambda b: (b.at, b.id), reverse=True)
    if not known:
        return sorted(others, key=lambda b: b.at <= now_iso, reverse=True)
    before: list[list[backup.Backup]] = [[] for _ in range(len(known) + 1)]
    for b in others:
        pos = next((i for i, k in enumerate(known) if not b.at < k.at <= now_iso), len(known))
        before[pos].append(b)
    out: list[backup.Backup] = []
    for i, k in enumerate(known):
        out += [*before[i], k]
    return out + before[-1]


def _trim(
    target: Path,
    root: Path,
    newest: backup.Backup,
    history: Iterable[str],
    now_iso: str,
    listed_fn,
    drop_fn,
    keep: int = KEEP,
) -> tuple[list[Path], list[str]]:
    """Keep the newest `keep` complete backups of this project by creation order; drop the rest via `backup.drop`."""
    others = [b for b in _project_backups(listed_fn, target, root) if b.id != newest.id]
    ranked = [newest, *_newest_first(others, history, now_iso)]
    dropped: list[Path] = []
    dropped_ids: set[str] = set()
    for old in ranked[max(0, keep):]:
        try:
            drop_fn(target, old)
            dropped.append(old.folder)
            dropped_ids.add(old.id)
        except (backup.BackupError, OSError):
            continue
    kept_history = [b.id for b in ranked if b.id not in dropped_ids]
    return dropped, kept_history


def due(loom, occasion: str, *, place: Path | str | None = None, now: float | None = None, mono: float | None = None) -> bool:
    """Whether a backup is due now for `occasion`."""
    _check_occasion(occasion)
    target = place_of(loom, place)
    if target is None:
        return False
    now = time.time() if now is None else float(now)
    mono = time.monotonic() if mono is None else float(mono)
    root = Path(loom.root)
    return _due_now(target, root, _load_state(root), occasion, now, mono, backup.listed)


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
    listed = backup.listed if listed is None else listed

    try:
        with _hold_lock(root) as acquired:
            if not acquired:
                return Outcome("busy")
            st: dict = {}
            try:
                st = _load_state(root)
                if not _due_now(target, root, st, occasion, now, mono, listed):
                    return Outcome("skipped", checked_at=st.get("checked_at", ""))
                return _back_up(
                    loom, target, st, now, mono,
                    backup.make if make is None else make,
                    listed,
                    backup.drop if drop is None else drop,
                )
            except Exception as exc:
                return _failed(root, st, now, mono, exc)        # saved while the lock is still held
    except Exception as exc:                                    # the lock itself failed
        return _failed(root, _load_state(root), now, mono, exc)


def _back_up(loom, target: Path, st: dict, now: float, mono: float, make_fn, listed_fn, drop_fn) -> Outcome:
    """Make a backup, or renew the check date of the newest one when nothing changed since. The lock is held."""
    root = Path(loom.root)
    checked_iso = _iso(now)
    history = st.get("history", [])
    order = _newest_first(_project_backups(listed_fn, target, root), history, checked_iso)
    newest = order[0] if order else None
    fp = _fingerprint_project(loom, newest.chosen if newest else ())

    # A backup the schedule didn't record proves nothing, unless its own fingerprint was kept beside it
    saved = ""
    if newest is not None:
        saved = st.get("fingerprint") if newest.id == st.get("last_id") else _read_beside(newest.folder, UNSAVED)

    dropped: list[Path] = []
    if newest is not None and saved == fp:
        status, last = "unchanged", newest
        _write_checked(last.folder, checked_iso)
        kept_history = [b.id for b in order]
    else:
        if newest is not None:              # out of date from here on, so it no longer holds back the next occasion
            with contextlib.suppress(OSError):
                os.unlink(newest.folder / UNSAVED)
        status, last = "made", make_fn(loom, target)
        _write_checked(last.folder, checked_iso)
        dropped, kept_history = _trim(target, root, last, history, checked_iso, listed_fn, drop_fn)

    _clear_failure(st)
    st.update({
        "last_id": last.id,
        "history": kept_history,
        "fingerprint": fp,
        "last_ok_at": now,
        "last_ok_mono": mono,
        "checked_at": checked_iso,
    })
    note = ""
    try:
        _save_state(root, st)
    except OSError as exc:
        _write_beside(last.folder, UNSAVED, fp)
        note = f"The backup is up to date, but weave couldn't save its schedule: {exc}"
    return Outcome(status, backup=last, checked_at=checked_iso, dropped=tuple(dropped), note=note)


def _failed(root: Path, st: dict, now: float, mono: float, exc: Exception) -> Outcome:
    """Remember a failure for the next occasion, and say it at most once a day."""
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
