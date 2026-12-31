"""copies: one Live copy of a project, and its Test copies (v0.33, ADR-0047). Standard library only.

The Live copy holds the newest work and alone approves, queues, merges and pushes. `.orchestrator/copy.json` says which kind this one
is and COPY.md says it to every Session; git ignores both and no Move carries them. A project without copy.json was never copied,
so it is the Live copy. What the far side has to know too (the note, the push block) is in spool_far.py.

  copy.json     {kind, id, family, name, at, live: {name, folder}, refreshed, secrets}     `family`: an id all copies of one project share
"""
from __future__ import annotations

import os
import platform
import uuid
from pathlib import Path

import names
import spool_far as F
import workspace
import wtsetup

LIVE, TEST = "live", "test"
# what runs in a Test copy: what shows things, and what copies are managed with. Anything not named here refuses, later commands too
SHOWS = {"help", "welcome", "pattern", "tapestry", "selvage", "fibre", "compare", "spool"}
SHOWS_UNRAVEL = {"glance", "impact"}


def state(loom) -> dict:
    """copy.json, or {} for a project that was never copied."""
    return F.load(F.copy_file(str(loom.root)))


def test_copy(loom) -> dict | None:
    c = state(loom)
    return c if c.get("kind") == TEST else None


def unsure(loom) -> bool:
    """Before v0.33 the user could unlock the old copy of a Move, and then both accepted work. Neither is known to be the Live copy."""
    m = F.load(str(loom.orch / "move.json"))
    return m.get("role") == "old" and not m.get("locked") and not state(loom)


def checkouts(loom) -> list[Path]:
    out = []
    for r in loom.repos():
        out += [r.path, *(w for w in workspace.worktrees(r.path) if w.is_dir() and w != r.path)]
    return list(dict.fromkeys(out))


def secrets_here(loom) -> list[str]:
    """Files in this copy whose names say they hold secrets, whether git tracks them or not. Names only."""
    out = ["secret files from outside the project (.orchestrator/carried)"] if F.load(str(loom.orch / "carried.json")).get("files") else []
    for c in checkouts(loom):
        got = [x for how in (("--cached",), ("--others", "--exclude-standard"), ("--others", "--ignored", "--exclude-standard"))
               for x in (F.git(c, "ls-files", "-z", *how, check=False) or "").split("\0") if x]
        out += [F.slash(os.path.relpath(c / x, loom.root)) for x in wtsetup.secret_names(got)]
    return sorted(set(out))


def adopt_old(loom) -> str:
    """The Locked copy of a Move from before v0.33 becomes a Test copy. What to tell the user, or ''."""
    m = F.load(str(loom.orch / "move.json"))
    if m.get("role") != "old" or not m.get("locked") or state(loom) or not loom.warped:
        return ""
    held = secrets_here(loom)
    loom.ensure_gitignore()
    F.set_copy(str(loom.root), [str(r.path) for r in loom.repos()], {
        "kind": TEST, "id": new_id(), "name": platform.node(), "at": m.get("at", ""), "refreshed": m.get("at", ""), "base": m.get("id", ""),
        "live": {"name": m.get("to", ""), "to": m.get("to", ""), "folder": m.get("folder", "")}, "secrets": bool(held)})
    return (f"this copy was locked by a Move on {m.get('at')}. It is a Test copy now, and the Live copy is on {m.get('to')}"
            + (". It holds secrets, so no agent works here" if held else ""))


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def where(c: dict) -> str:
    live = c.get("live") or {}
    return f"{live.get('name') or 'another computer'} ({live.get('folder', '?')})"


def only_shows(a) -> bool:
    """A command that changes nothing in the record."""
    if a.cmd == "creel":
        return not any(getattr(a, k, None) not in (None, False) for k in ("add", "done", "drop", "keep", "tickets", "merged", "in_git"))
    return a.cmd in SHOWS or (a.cmd == "unravel" and a.action in SHOWS_UNRAVEL)


def name_of(cmd: str) -> str:
    """The words a person reads for a command that loom knows by its old name."""
    return names.new_name([cmd]) or {"workspace": "settings repos"}.get(cmd, cmd)


def why_not(loom, a) -> str:
    """Why this command doesn't run in this copy, or ''."""
    if only_shows(a):
        return ""
    if unsure(loom):
        return ("this project has two copies that both accepted work, and weave doesn't know which one is the Live copy. The user says it "
                "once, in their own terminal: weave copies live")
    c = test_copy(loom)
    if not c or a.cmd == "limits":
        return ""
    if c.get("loan"):
        return ""               # lend.py says what it may do
    return (f"this is a Test copy, and `weave {name_of(a.cmd)}` works only in the Live copy, on {where(c)}. To go on here instead, the user "
            "makes this the Live copy, in their own terminal: weave copies live")
