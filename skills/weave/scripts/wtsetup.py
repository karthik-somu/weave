"""wtsetup: get a new worktree ready with files the repo already has for its harness (ADR-0016).

Two files are read, both from the repo's base branch, so a Ticket branch can't change what loom runs:

    .worktreeinclude   gitignore patterns (Claude Code, Codex): ignored files to copy from the main checkout
    t3.json            (T3 Code): `scripts` entries with "runOnWorktreeCreate": true, run in file order

A worktree counts as ready only once all of it has succeeded. That is recorded in the worktree's own git
folder, which git never lists, so nothing here shows up in `git status`.
"""
from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

INCLUDE, T3 = ".worktreeinclude", "t3.json"
MARKER = "weave-setup.json"
SECRET_GLOBS = (".env*", "*.env", "*.pem", "*.key")  # worth a warning when they are about to be copied


class SetupError(Exception):
    pass


@dataclass(frozen=True)
class Plan:
    include: str                      # .worktreeinclude's text, "" when there is none
    scripts: list[tuple[str, str]]    # (name, command)


def _git(cwd: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, input=stdin)


def _out(cwd: Path, *args: str, stdin: str | None = None, ok: tuple[int, ...] = (0,)) -> str:
    r = _git(cwd, *args, stdin=stdin)
    if r.returncode not in ok:
        raise SetupError(f"git {args[0]} failed in {cwd}: {r.stderr.strip()}")
    return r.stdout


# ---------------------------------------------------------------- what to do

def _committed(repo: Path, base: str, name: str) -> str | None:
    entry = _out(repo, "ls-tree", base, "--", name).split()
    if not entry:
        return None
    if not entry[0].startswith("100"):
        raise SetupError(f"{name} on {base} is not a regular file")
    return _out(repo, "show", f"{base}:{name}")


def load(repo: Path, base: str, say: Callable[[str], None]) -> Plan | None:
    """What the base branch asks for; None when it asks for nothing."""
    present = [n for n in (INCLUDE, T3) if (repo / n).exists()]
    if _git(repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode != 0:
        if present:
            raise SetupError(f"base branch '{base}' doesn't exist, so {' and '.join(present)} can't be read from it")
        return None
    texts = {n: _committed(repo, base, n) for n in (INCLUDE, T3)}
    for n in present:
        if texts[n] is None:
            say(f"note: {n} in {repo} is not committed on {base}; loom uses only the committed one")
    plan = Plan(texts[INCLUDE] or "", _scripts(texts[T3], base) if texts[T3] is not None else [])
    return plan if plan.include.strip() or plan.scripts else None


def _scripts(text: str, base: str) -> list[tuple[str, str]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SetupError(f"{T3} on {base} is not valid JSON: {exc}") from None
    entries = data.get("scripts", []) if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise SetupError(f"{T3} on {base}: expected an object with a list of scripts")
    out = []
    for e in entries:
        if isinstance(e, dict) and e.get("runOnWorktreeCreate") is True:
            cmd = e.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                raise SetupError(f"{T3} on {base}: script '{e.get('name', '?')}' runs on worktree creation but has no command")
            out.append((str(e.get("name") or "setup"), cmd))
    return out


def included(repo: Path, plan: Plan) -> list[str]:
    """Files in the main checkout that .worktreeinclude matches and git ignores. git does the matching."""
    if not plan.include.strip():
        return []
    with tempfile.TemporaryDirectory() as d:
        patterns = Path(d) / "include"
        patterns.write_text(plan.include)
        listed = _out(repo, "ls-files", "-z", "--others", "--ignored", f"--exclude-from={patterns}").split("\0")
    # a trailing slash is another git repo (a child repo, a worktree); weave's own state never travels
    return _ignored(repo, [f for f in listed if f and not f.endswith("/") and not f.startswith(".orchestrator/")])


def _ignored(cwd: Path, files: list[str]) -> list[str]:
    if not files:
        return []
    # 1: none of them is ignored. Tracked files are never reported as ignored.
    out = _out(cwd, "check-ignore", "-z", "--stdin", stdin="\0".join(files) + "\0", ok=(0, 1))
    return [f for f in out.split("\0") if f]


def secret_names(files: list[str]) -> list[str]:
    return sorted(f for f in files if any(fnmatch.fnmatch(f.rsplit("/", 1)[-1], g) for g in SECRET_GLOBS))


# ---------------------------------------------------------------- doing it

def _marker(wt: Path) -> Path:
    r = _git(wt, "rev-parse", "--show-toplevel", "--absolute-git-dir")
    lines = r.stdout.splitlines()
    if r.returncode != 0 or Path(lines[0]).resolve() != wt.resolve():
        raise SetupError(f"{wt} exists but is not a git worktree; move it away")
    return Path(lines[1]) / MARKER


def _record(wt: Path) -> dict:
    try:
        return json.loads(_marker(wt).read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def is_ready(wt: Path) -> bool:
    return _record(wt).get("state") == "ready"


def _status(wt: Path) -> list[str]:
    return _out(wt, "status", "--porcelain", "--untracked-files=normal").splitlines()


def apply(plan: Plan, files: list[str], repo: Path, base: str, wt: Path,
          sh: Callable[[str], tuple[int, str]], say: Callable[[str], None]) -> None:
    """Copy, run, check. Raises SetupError, leaving the worktree not ready, when any of it fails."""
    marker = _marker(wt)
    # a run that was killed part-way left its own starting point; judge "what did setup change" from there
    before = _record(wt).get("before")
    if before is None:
        before = _status(wt)
        marker.write_text(json.dumps({"state": "pending", "before": before}))
    _copy(files, repo, wt, marker.with_suffix(".tmp"), say)
    for name, cmd in plan.scripts:
        say(f"setup: {name}: {cmd}")
        rc, out = sh(cmd)
        if rc != 0:
            why = out.strip() if rc == -1 else f"exit {rc}\n{out}".rstrip()
            raise SetupError(f"`{cmd}` ({T3} script '{name}' on {base}): {why}")
    new = [line for line in _status(wt) if line not in before]
    if new:
        raise SetupError("setup left changes that git would commit with a Ticket:\n  " + "\n  ".join(new[:20])
                         + f"\nAdd generated files to .gitignore, or make the {T3} script leave tracked files alone "
                           "(for example `pnpm install --frozen-lockfile`)")
    marker.write_text(json.dumps({"state": "ready"}))


def _copy(files: list[str], repo: Path, wt: Path, tmp: Path, say: Callable[[str], None]) -> None:
    todo = []
    for f in files:
        if (repo / f).is_symlink() or not (repo / f).is_file():
            say(f"setup: {f} not copied (a symlink or special file)")
        elif not os.path.lexists(wt / f):
            for parent in Path(f).parents:
                if (wt / parent).is_symlink():
                    raise SetupError(f"{f} not copied: {parent} is a symlink in the worktree")
            todo.append(f)
    visible = sorted(set(todo) - set(_ignored(wt, todo)))
    if visible:
        raise SetupError(f"{', '.join(visible)}: ignored in {repo}, but this branch's .gitignore doesn't ignore it, "
                         "so a Ticket could commit it. Bring the branch up to date with its base")
    for f in todo:
        try:
            (wt / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / f, tmp, follow_symlinks=False)
            shutil.move(tmp, wt / f)  # whole or not at all: a later attempt won't overwrite a half copy
        except OSError as exc:
            raise SetupError(f"can't copy {f}: {exc.strerror or exc}. If a sandbox blocks reading it, run this loom "
                             f"command from your own terminal, or take it out of {INCLUDE}") from None
    if todo:
        say(f"setup: copied {', '.join(todo[:8])}{f' and {len(todo) - 8} more' if len(todo) > 8 else ''}")
