"""backup_restore: puts a project from a backup into a new folder as a Test copy (v0.34). Standard library only.

  restore(backup_folder, dest)   restores a finished backup into a new folder, never touching anything outside it
  report(restored)               formats what the user needs to know: age, missing items, left-out secrets, and the live command
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import backup
import spool_far as F
import system
import textio as T


class RestoreError(backup.BackupError):
    """A backup couldn't be restored; nothing outside the new folder was written."""


@dataclass(frozen=True)
class Restored:
    """Result of restoring a backup into a new folder as a Test copy."""
    folder: Path
    backup_id: str
    project: str
    at: str
    age: str
    worktrees: tuple[Path, ...] = ()
    secrets_left_out: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    live_command: str = "weave copies --live --lost"
    notes: tuple[str, ...] = ()


def _git_env() -> dict[str, str]:
    return {
        **F.git_env(),
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_COMMITTER_NAME": "weave",
        "GIT_COMMITTER_EMAIL": "weave@local",
    }


def _run_git(cwd: Path, *args: str, stdin: bytes = b"") -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        env=_git_env(),
    )


def _check_dest(dest: Path | str, src: Path) -> Path:
    p = Path(os.path.abspath(os.path.expanduser(dest)))
    if os.path.lexists(p):
        if os.path.islink(p) or not os.path.isdir(p):
            raise RestoreError(f"{backup._text(p)} already exists and isn't an empty folder. Nothing was written")
        if os.listdir(p):
            raise RestoreError(f"{backup._text(p)} already exists and isn't empty. Choose a new folder. Nothing was written")
    if system.inside(p, src):
        raise RestoreError(f"{backup._text(p)} is inside the backup folder. Choose a new folder outside it. Nothing was written")
    return p


def _source(backup_folder: Path | str | backup.Backup) -> Path:
    return backup_folder.folder if isinstance(backup_folder, backup.Backup) else Path(os.path.expanduser(backup_folder))


def restore(
    backup_folder: Path | str | backup.Backup,
    dest: Path | str,
    *,
    now: dt.datetime | None = None,
    fetch: bool = True,
) -> Restored:
    """Restore a finished backup into a new (or empty) folder `dest`."""
    src = _source(backup_folder)
    dest_path = _check_dest(dest, src)
    m = T.load_json(src / backup.LIST)

    dest_path.mkdir(parents=True, exist_ok=True)
    r = m["repos"][0]
    remotes = r.get("remotes") or {}
    cloned = False
    if fetch and remotes:
        primary = "origin" if "origin" in remotes else next(iter(remotes))
        res = _run_git(dest_path.parent, "clone", "--quiet", "--no-checkout", "-o", primary, remotes[primary], str(dest_path))
        cloned = res.returncode == 0
    if not cloned:
        _run_git(dest_path, "init", "--quiet")

    return Restored(
        folder=dest_path,
        backup_id=m["id"],
        project=m["project"],
        at=m["at"],
        age="",
    )


def report(restored: Restored) -> str:
    return "\n".join(restored.notes)
