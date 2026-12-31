"""backup_when: when a backup is due, and keeping the newest seven (v0.34). Standard library only.

  place_of(loom, place)          where backups go, or None when no place is chosen
  due(loom, occasion, ...)       whether a backup is due now ("end", "pause", or "work")
  run(loom, occasion, ...)       make a backup when due, renew the check date when unchanged, keep the newest seven
  checked_at(backup_or_folder)   UTC timestamp of when a backup was made or last checked
  state(loom)                    local per-project backup schedule state under ~/.weave/backup/

All backups are made with `backup.make` and removed only with `backup.drop`.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import backup
import textio as T

END = "end"
PAUSE = "pause"
WORK = "work"
OCCASIONS = (END, PAUSE, WORK)

HOUR = 3600
DAY = 86400
KEEP = 7
CHECKED = "checked.txt"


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


def _is_due(st: dict, occasion: str, now: float) -> bool:
    if occasion in (END, PAUSE):
        return True
    last_ok = st.get("last_ok_at")
    if last_ok is None:
        return True
    return (now - float(last_ok)) >= HOUR


def due(loom, occasion: str, *, place: Path | str | None = None, now: float | None = None, mono: float | None = None) -> bool:
    """Whether a backup is due now for `occasion`."""
    _check_occasion(occasion)
    if place_of(loom, place) is None:
        return False
    now = time.time() if now is None else float(now)
    return _is_due(_load_state(Path(loom.root)), occasion, now)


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
    root = Path(loom.root)
    st = _load_state(root)
    if not _is_due(st, occasion, now):
        return Outcome("skipped", checked_at=st.get("checked_at", ""))
    make_fn = backup.make if make is None else make
    made = make_fn(loom, target)
    checked_iso = _iso(now)
    st.update({
        "last_id": made.id,
        "last_ok_at": now,
        "checked_at": checked_iso,
    })
    _save_state(root, st)
    return Outcome("made", backup=made, checked_at=checked_iso)
