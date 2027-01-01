"""leftovers: the list of what weave made for a test, and removing it (v0.34, docs/proposals/v0-34.md, section 6).

weave writes a thing down before it makes it, and removes only what is written down, whatever other files are called and however
old they are. When it isn't sure, a thing stays and is named with the reason.

  note(kind, what, why)      write one thing down: "folder" (its path), "process" (its number), "session" ("APP ID", for another app than
                             Claude Code, whose records are found by the folder). `why`: what it is for, such as the name of a test
  folder(path, why)          write a new folder down and make it, with the marker in it that lets weave remove it later.
                             `scrap`: a program made it for a trial of its own, so also work in its repos goes with it
  scrap(path, why)           such a folder for the length of a `with` block
  sweep(start)               clear what a weave that was killed left, listed for `START … NUMBER OF ITS PROCESS`
  clear(why, passed=True)    remove what is listed for `why` → (gone, [(what stayed, the reason)])
  clear_from(mine, since)    the same for what was noted since `since` by a program that ran in a folder `mine` says yes to

The list is `~/.weave/leftovers/list.jsonl`: one line for each thing, and one for each that is dealt with. Lines are only added, under a
lock, so a program that is killed can break off its own last line and nothing else.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import time
import unicodedata
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

import system
import textio as T
import workspace

MARKER = ".weave-made"          # in each folder weave made for a test: the id it has on the list
KINDS = ("folder", "process", "session")
Said = tuple[list[str], list[tuple[str, str]]]       # what went, and what stayed with the reason
FAILED = "its test failed, so it stays until that test passes"


# ---------------------------------------------------------------- the list

def _file() -> Path:
    return Path.home() / ".weave" / "leftovers" / "list.jsonl"


@contextlib.contextmanager
def _held():
    """No other program reads or changes the list meanwhile. Not to be taken twice."""
    _file().parent.mkdir(parents=True, exist_ok=True)
    with open(_file().with_name("list.lock"), "a+", encoding="utf-8") as fh:
        system.lock(fh)
        yield


def _read() -> dict[str, dict]:
    """{id: thing} of what is still listed, the oldest first. A line that broke off is left out: its thing was never made."""
    out: dict[str, dict] = {}
    try:
        lines = T.read(_file(), "replace").split("\n")
    except FileNotFoundError:
        return out
    for line in lines:
        try:
            d = json.loads(line)
            if d.get("gone"):
                out.pop(d["id"], None)
            elif d.get("failed"):
                out[d["id"]]["failed"] = True
            elif d["kind"] in KINDS and isinstance(d["id"], str) and isinstance(d["at"], int | float) and d["what"]:
                out[d["id"]] = d
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def _keep(f: Path) -> None:
    """What was written to a file is on the disk when this returns, so also there after a power cut."""
    with open(f, "r+b") as fh:
        os.fsync(fh.fileno())


def _add(*lines: dict) -> None:
    if lines:
        T.append(_file(), *(json.dumps(x) for x in lines))
        _keep(_file())


def _listed() -> dict[str, dict]:
    with _held():
        return _read()


def _strike(e: dict) -> None:
    with _held():
        _add({"id": e["id"], "gone": True})
        if not _read():
            workspace.put(_file(), "")          # so that the file doesn't grow for good


def _new(kind: str, what, why: str) -> dict:
    here = ""
    with contextlib.suppress(OSError):          # the folder this runs in may be gone
        here = os.path.realpath(os.getcwd())
    return {"id": uuid.uuid4().hex, "kind": kind, "what": what, "why": why, "at": time.time(), "from": here}


def _place(path) -> Path:
    """Where a folder is, with every link before its own name followed. Its own is not: a link there later isn't what weave made."""
    p = Path(os.path.abspath(path))
    if not p.name:
        raise ValueError(f"{path} can't be made for a test")
    return Path(os.path.realpath(p.parent)) / p.name


def note(kind: str, what, why: str) -> None:
    if kind == "folder":
        e = _new(kind, str(_place(what)), why)
    elif kind == "process":
        if (pid := int(what)) < 2:
            raise ValueError(f"{what} is no process of a test")
        e = {**_new(kind, pid, why), "born": system.born(pid)}
    elif kind == "session":
        app, _, ref = str(what).partition(" ")
        if not app or not ref.strip() or app in ("claude", "claude-code"):
            raise ValueError(f"a Session is noted as `APP ID`, and one of Claude Code by its folder, not {what!r}")
        e = _new(kind, str(what), why)
    else:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
    with _held():
        _add(e)


def _part(e: dict) -> Path:
    """The folder's name while weave makes it or removes it. The id is in it, so it is known also when that broke off."""
    return Path(e["what"]).with_name(f".weave-{e['id']}")


def folder(path, why: str, scrap: bool = False) -> Path:
    """It gets its name only once the marker is in it, so no break leaves a folder that weave wouldn't know again."""
    p = _place(path)
    e = {**_new("folder", str(p), why), **({"scrap": True} if scrap else {})}
    with _held():
        if os.path.lexists(p):                  # looked at in here, since another program may be making the same one
            raise FileExistsError(17, "it is there already, so weave didn't make it for a test", str(p))
        # one that was removed by hand since: its line would only stand in the way, but its Sessions' records still have to go
        old = [x for x in _read().values() if x["kind"] == "folder" and x["what"] == str(p) and not os.path.lexists(_part(x))]
        e["at"] = min([e["at"], *(x["at"] for x in old)])
        _add(e, *({"id": x["id"], "gone": True} for x in old))
        try:
            _part(e).mkdir()
            T.write(_part(e) / MARKER, e["id"] + "\n")
            _keep(_part(e) / MARKER)
            os.rename(_part(e), p)
        except OSError:
            shutil.rmtree(_part(e), ignore_errors=True)
            if not os.path.lexists(_part(e)):
                _add({"id": e["id"], "gone": True})
            raise
    return p


@contextlib.contextmanager
def scrap(path, why: str):
    """A folder for a trial that a program runs by itself. It and all in it is gone when the block is left, however it is left;
    when the program is killed, the next clearing takes it."""
    p = folder(path, why, scrap=True)
    try:
        yield p
    finally:
        with contextlib.suppress(OSError):          # it stays listed, and `weave settings leftovers` shows it
            clear(why)


# ---------------------------------------------------------------- a folder

def _link(p) -> bool:
    """A link of any kind, a junction on Windows too."""
    try:
        st = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) == 0xA0000003


def _is_folder(p) -> bool:
    return os.path.isdir(p) and not _link(p)


def _marked(p: Path, e: dict) -> bool:
    f = p / MARKER
    try:
        return _is_folder(p) and not _link(f) and T.read(f).strip() == e["id"]
    except (OSError, ValueError):
        return False


def _half_marked(p: Path, e: dict) -> bool:
    """The making broke off while the marker was written: the first part of the id, or none of it, and nothing else in the folder."""
    f = p / MARKER
    return [x.name for x in p.iterdir()] == [MARKER] and not _link(f) and f.is_file() and e["id"].startswith(T.read(f, "replace").strip())


def _inside(p, top) -> bool:
    """By their names alone: no link is followed."""
    a, b = (os.path.normcase(str(x)) for x in (p, top))
    return a.startswith(b.rstrip(os.sep) + os.sep)


def _raise(exc: OSError) -> None:
    raise exc


def _walk(top):
    """os.walk that goes into no link and stops at a folder it can't read."""
    for d, ds, fs in os.walk(top, onerror=_raise):
        yield d, ds, fs
        ds[:] = [x for x in ds if not _link(os.path.join(d, x))]


def _drop(p: Path) -> None:
    """Remove one thing, whatever it is; of a link only the link."""
    if not _is_folder(p):
        try:
            p.unlink(missing_ok=True)
        except PermissionError:             # Windows: a read-only file
            if not system.WINDOWS or _link(p):
                raise
            os.chmod(p, stat.S_IWRITE)
            p.unlink(missing_ok=True)
        return
    for left in ((3, 2, 1, 0) if system.WINDOWS else (0,)):
        try:
            return shutil.rmtree(p)
        except OSError:
            if not left:
                raise
            # git's own files are read-only there, and a scanner may hold one for a moment. system.rmtree would go through a junction here
            for d, _, fs in _walk(p):
                for f in fs:
                    if not _link(q := os.path.join(d, f)):
                        with contextlib.suppress(OSError):
                            os.chmod(q, stat.S_IWRITE)
            time.sleep(0.1)


def _empty(p: Path) -> None:
    """Remove a folder with weave's marker, the marker last: when this breaks off, the rest can still be told as weave's."""
    for x in list(p.iterdir()):
        if x.name != MARKER:
            _drop(x)
    _drop(p / MARKER)
    p.rmdir()


def _not_ours(p: Path, e: dict) -> str:
    """Why this isn't, or may not be, the folder that weave made. "" when it is."""
    if _link(p):
        return "there is a link in its place now, and weave follows none"
    if os.path.normcase(os.path.realpath(p.parent)) != os.path.normcase(p.parent):
        return "the folder it was in is a link now, and weave follows none"
    if not _marked(p, e):
        return "it doesn't hold the marker weave put in the one it made, so it may be someone else's"
    return ""


def _git(d, *args: str) -> subprocess.CompletedProcess:
    if not shutil.which("git"):
        raise OSError(f"there is a git repo in it ({d}), and git isn't on this computer to look for work")
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")}
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(d), *args], capture_output=True, **T.TEXT,
                          stdin=subprocess.DEVNULL, timeout=120, env={**env, "LC_ALL": "C"})


def _told(d, *args: str) -> str:
    r = _git(d, *args)
    if r.returncode:
        raise OSError(f"git can't read the repo {d}: {' '.join(r.stderr.split())[-200:]}")
    return r.stdout


def _outside(d: Path, top: Path) -> str:
    """A worktree outside `top` of a repo in it. All its commits are in that repo, so the repo stays for as long as the worktree does."""
    for block in _told(d, "worktree", "list", "--porcelain").split("\n\n"):
        lines = block.split("\n")
        tree = lines[0].removeprefix("worktree ")
        if not tree or system.inside(tree, top):
            continue
        if not any(x.split(" ")[0] == "locked" for x in lines):         # a locked one may be on a disk that is away
            try:
                os.lstat(tree)
            except (FileNotFoundError, NotADirectoryError):
                continue
        return f"{d} is the repo of the worktree {tree}, which would lose its history"
    return ""


def _unsaved(d: Path, top: Path, bare: bool) -> str:
    """The work in one git repo that would be lost with it: "" when all is committed and merged."""
    if not bare:
        files = [x[3:] for x in _told(d, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").split("\0") if x]
        if files := [x for x in files if d != top or x != MARKER]:
            return f"{d} has changes that aren't committed ({', '.join(files[:3])}{' and more' if len(files) > 3 else ''})"
        if _told(d, "for-each-ref", "refs/stash"):
            return f"{d} has changes that aren't committed: git stash holds them"
        if _git(d, "symbolic-ref", "-q", "HEAD").returncode and _told(d, "rev-list", "-n1", "HEAD", "--not", "--branches"):
            return f"{d} has commits that are on no branch"
        shared = Path(_told(d, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
        if not any(os.path.samefile(x, top) for x in shared.parents):
            return ""                       # a worktree of a repo that stays, and its branches with it
    if outside := _outside(d, top):
        return outside
    tips = dict(x.split(" ", 1)[::-1] for x in _told(d, "for-each-ref", "--format=%(objectname) %(refname:lstrip=2)", "refs/heads").splitlines())
    main = next((b for b in ("main", "master") if b in tips), None)
    if main:
        apart = [b for b, tip in tips.items() if _told(d, "rev-list", "-n1", tip, "--not", tips[main])]
    else:                                   # which one the others belong in isn't known, so they have to be the same
        apart = list(tips) if len(set(tips.values())) > 1 else []
    return f"{d} has a branch that isn't merged: {', '.join(apart[:3])}{' and more' if len(apart) > 3 else ''}" if apart else ""


def _work(top: Path) -> str:
    """The user's or a build's work in a folder. What can't be read stops the removing, since it may be work."""
    for d, ds, fs in _walk(top):
        at = Path(d)
        parts = at.relative_to(top).parts
        if at.name == "sessions" and (".orchestrator", "features") in zip(parts, parts[1:]) and (ds or fs):
            return f"the record of a build Session is in it ({at})"
        repo, bare = ".git" in ds or ".git" in fs, "HEAD" in fs and {"objects", "refs"} <= {*ds}
        if (repo or bare) and (lost := _unsaved(at, top, not repo)):
            return lost
        if ".git" in ds:
            ds.remove(".git")
    return ""


def _keeps(p: Path, e: dict) -> str:
    """Why a folder of weave's has to stay. "" when nothing in it is needed."""
    if _inside(os.path.realpath(_file()), p):
        return "weave's own list is in it"
    for x in _listed().values():
        if x["kind"] == "folder" and _inside(x["what"], p) and os.path.lexists(x["what"]):
            return f"{x['what']} is in it, which stays"
    return "" if e.get("scrap") else _work(p)


def _failed(exc: Exception) -> str:
    return f"it couldn't be removed: {getattr(exc, 'strerror', None) or exc}"


def _folder(e: dict) -> Said:
    p, part, gone, kept = Path(e["what"]), _part(e), [], []
    if _is_folder(part):                        # an earlier making or removing broke off
        if _marked(part, e) or _half_marked(part, e):
            _empty(part)
        else:
            part.rmdir()                        # only when it is empty
        gone.append(str(p))
    if os.path.lexists(p):
        if reason := _not_ours(p, e) or _keeps(p, e):
            return gone, [(str(p), reason)]
        os.rename(p, part)                      # from here on nobody can put something else in its place
        try:
            if not _marked(part, e):
                raise OSError("it changed while weave looked at it")
            _empty(part)
        except OSError:
            if os.path.lexists(part) and not os.path.lexists(p):
                os.rename(part, p)              # what is left has its own name, for whoever looks for it
            raise
        gone.append(str(p))
    records, unread = _records(e)               # last, since they stay as long as the folder does
    for r in records:
        try:
            _drop(r)
            gone.append(str(r))
        except OSError as exc:
            kept.append((str(r), _failed(exc)))
    return gone, kept + unread


# ---------------------------------------------------------------- a process

def _look(e: dict) -> str:
    """runs | over | unsure, by the number and the start time. One that ended and that its parent hasn't asked about yet is over."""
    pid, now = e["what"], system.born(e["what"])
    if not system.alive(pid):
        return "over"
    if not e["born"] or not now:
        return "unsure"
    return "over" if now != e["born"] or "<defunct>" in system.table().get(pid, (0, "", ""))[1] else "runs"


def _others(e: dict) -> list[int]:
    """What still runs of all that a process which is over had started: the rest of the group it led, or on Windows its children. While a
    group is there the system gives its number to no new process, so when another one has the number, nothing is left."""
    pid, table, group = e["what"], system.table(), getattr(os, "getpgid", None)
    if "<defunct>" not in table.get(pid, (0, "<defunct>", ""))[1]:
        return []
    out = []
    for n, (parent, program, _) in table.items():
        with contextlib.suppress(OSError):              # it ended meanwhile
            if n not in (pid, os.getpid()) and "<defunct>" not in program and (group(n) if group else parent) == pid:
                out.append(n)
    return sorted(out)


def _process(e: dict) -> Said:
    pid, name, left = e["what"], _name(e), []
    if (state := _look(e)) == "over":           # its number may be another one's by now
        left = _others(e)
        return [], [(name, f"it ended, and what it started still runs: process {', '.join(map(str, left))}")] if left else []
    if state == "unsure":
        return [], [(name, "when it started can't be read, so it may be another one with the same number")]
    if pid in (os.getpid(), getattr(os, "getpgrp", int)()):
        return [], [(name, "the command that removes things runs in it")]
    for hard in (False, True):
        if _look(e) == "runs" or left:
            system.end_tree(SimpleNamespace(pid=pid, poll=lambda: None), hard)      # with all it started, where it leads a group
        if _look(e) == "runs":
            with contextlib.suppress(OSError if system.WINDOWS else ProcessLookupError):     # one that is ending refuses there
                os.kill(pid, signal.SIGKILL if hard and not system.WINDOWS else signal.SIGTERM)
        end = time.monotonic() + 5
        while ((state := _look(e)) != "over" or (left := _others(e))) and time.monotonic() < end:
            time.sleep(0.05)
        if state == "over" and not left:
            return [name], []
    return [], [(name, f"what it started doesn't end: process {', '.join(map(str, left))}" if state == "over" else "it doesn't end")]


# ---------------------------------------------------------------- what the agents' apps keep of a Session

# The apps whose own command deletes one Session, and what its ID looks like: Codex takes a name too, which could be another Session's,
# and a word that isn't an ID could be an option. From each command's own help, 2027-01-01; T3 Code has none.
_UUID = r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
DELETES = {"codex": (_UUID, ["codex", "delete", "--force"]), "opencode": (r"ses_\w+", ["opencode", "session", "delete"]),
           "antigravity": (_UUID, ["agy", "conversations", "clean", "--yes"])}


def _session(e: dict) -> Said:
    import harness
    app, _, ref = str(e["what"]).partition(" ")
    shape, command = DELETES.get(harness.canon(app), ("", []))
    if not command:
        return [], [(_name(e), f"weave knows no command of {app} that deletes a Session, so delete it there")]
    if not re.fullmatch(shape, ref):
        return [], [(_name(e), f"{ref} doesn't look like the ID of a Session of {app}, so delete it there")]
    if not shutil.which(command[0]):
        return [], [(_name(e), f"`{command[0]}` isn't on this computer")]
    r = subprocess.run(system.program([*command, ref]), capture_output=True, **T.TEXT, stdin=subprocess.DEVNULL, timeout=60)
    if r.returncode:
        return [], [(_name(e), f"{app} didn't delete it: {' '.join((r.stderr or r.stdout).split())[-200:]}")]
    return [_name(e)], []


def _same_name(path) -> str:
    """A path to compare: a Mac may write an accent in two ways, and Windows large and small letters."""
    return os.path.normcase(unicodedata.normalize("NFC", str(path)))


def _ran(f: Path) -> tuple[str, float]:
    """(the folder a Session of Claude Code started in, when) by its record. The folder is "" when the record doesn't say."""
    for line in T.read(f, "replace").split("\n"):
        with contextlib.suppress(ValueError, AttributeError, TypeError):
            d = json.loads(line)
            if isinstance(cwd := d.get("cwd"), str) and cwd:
                with contextlib.suppress(ValueError, TypeError):
                    return cwd, dt.datetime.fromisoformat(d.get("timestamp")).timestamp()
                return cwd, f.stat().st_mtime
    return "", 0.0


@contextlib.contextmanager
def _reading(p: Path, e: dict, unread: list[tuple[str, str]]):
    """What can't be read isn't known to be the trial's, so it stays and is named. Not when it is gone, or older than the trial."""
    try:
        yield
    except FileNotFoundError:
        pass
    except OSError as exc:
        with contextlib.suppress(OSError):
            if p.lstat().st_mtime < e["at"] - 2:
                return
        unread.append((str(p), f"it can't be read, so weave can't tell whether a Session in {e['what']} made it: {exc.strerror or exc}"))


def _records(e: dict) -> tuple[list[Path], list[tuple[str, str]]]:
    """What Claude Code keeps of the Sessions that ran in a listed folder, or in a folder inside it, since weave made it, and what can't
    be read, with the reason. Several paths share one name there, so the name only says where to look, and the path in each record decides."""
    top = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    start = re.sub(r"[^A-Za-z0-9]", "-", re.match(r"[\x00-\x7f]{0,200}", e["what"])[0])       # it shortens a long name, and has its own way with other letters
    out: list[Path] = []
    unread: list[tuple[str, str]] = []
    with _reading(top, e, unread):
        for d in sorted(top.iterdir()):
            if d.name.lower().startswith(start.lower()) and _is_folder(d):
                with _reading(d, e, unread):
                    out += _records_in(d, e, unread)
    return out, unread


def _records_in(d: Path, e: dict, unread: list[tuple[str, str]]) -> list[Path]:
    """The trial's part of one of Claude Code's folders: `ID.jsonl` for each Session, and for some a folder `ID` beside it."""
    where, things = _same_name(e["what"]), list(d.iterdir())
    ran = {}
    for f in things:
        if f.suffix == ".jsonl" and stat.S_ISREG(f.lstat().st_mode):
            with _reading(f, e, unread):
                ran[f] = _ran(f)
    mine = {f for f, (cwd, at) in ran.items() if (_same_name(cwd) == where or _inside(_same_name(cwd), where)) and at >= e["at"] - 2}
    ids = {f.stem for f in mine}
    mine |= {x for x in things if x.suffix != ".jsonl" and x.name in ids}
    rest = [x for x in things if x not in mine]
    # without another Session's record there, the rest (what Claude Code remembered) is the trial's too, when all of it is newer
    if mine and not any(x.suffix == ".jsonl" for x in rest) and all(_since(x, e["at"] - 2) for x in rest):
        return [d]
    return sorted(mine, key=lambda x: (x.suffix == ".jsonl", x.name))        # the record last: when this breaks off, it still tells whose the rest is


def _since(p: Path, at: float) -> bool:
    """Nothing in it is older. What can't be read may be."""
    try:
        return all(q.lstat().st_mtime >= at for q in (p, *_below(p)))
    except OSError:
        return False


def _below(p: Path) -> list[Path]:
    return [Path(d) / f for d, _, fs in _walk(p) for f in fs] if _is_folder(p) else []


# ---------------------------------------------------------------- removing

REMOVE = {"folder": _folder, "process": _process, "session": _session}


def _name(e: dict) -> str:
    return f"process {e['what']}" if e["kind"] == "process" else str(e["what"])


def _there(e: dict) -> bool:
    if e["kind"] == "process":
        return _look(e) != "over" or bool(_others(e))
    return e["kind"] == "session" or os.path.lexists(e["what"]) or os.path.lexists(_part(e)) or any(_records(e))


def _remove(things: list[dict]) -> Said:
    """Processes before the folders they may write in, and the newest first: a worktree before its repo, an inner folder before the outer."""
    gone, stayed = [], []
    for e in sorted(reversed(things), key=lambda e: ("process", "session", "folder").index(e["kind"])):
        try:
            went, kept = REMOVE[e["kind"]](e)
        except (OSError, subprocess.SubprocessError) as exc:
            if not _there(e):                   # another program that clears the same was faster
                went, kept = [], []
            else:
                went, kept = [], [(_name(e), _failed(exc))]
        gone += went
        stayed += kept
        if not kept:
            _strike(e)
    return gone, stayed


def sweep(start: str) -> None:
    """Clear the trials of a weave that was killed before it could: listed for `start`…, ending with its process number."""
    with contextlib.suppress(OSError):
        for why in {str(e["why"]) for e in _listed().values() if str(e["why"]).startswith(start)}:
            pid = why.rsplit(" ", 1)[-1]
            if pid.isdigit() and int(pid) != os.getpid() and not system.alive(int(pid)):
                clear(why)


def clear_from(mine: Callable[[Path], bool], since: float) -> Said:
    """For the end of a build. What was noted from elsewhere, before `since`, or without saying from where, stays unnamed:
    it isn't known to be this build's."""
    listed = [e for e in _listed().values() if e["at"] >= since and e.get("from") and mine(Path(e["from"]))]
    gone, stayed = _remove([e for e in listed if not e.get("failed")])
    return gone, stayed + [(_name(e), FAILED) for e in listed if e.get("failed") and _there(e)]


def clear(why: str, passed: bool = True) -> Said:
    """`passed=False`: the test failed, so what belongs to it stays until a later clear(why), or until the user removes it."""
    with _held():
        mine = [e for e in _read().values() if e["why"] == why]
        if not passed:
            _add(*({"id": e["id"], "failed": True} for e in mine if not e.get("failed")))
    if passed:
        return _remove(mine)
    return [], [(_name(e), FAILED) for e in mine if _there(e)]


# ---------------------------------------------------------------- by hand: weave settings leftovers

ROWS = [("settings leftovers", "", "what weave made for tests and is still on this computer, with its size; removes it after your yes", 3, False)]


def _bytes(p: Path) -> int:
    """Of all in it; what can't be read counts for nothing, since this only shows."""
    total = 0
    for d, ds, fs in os.walk(p) if _is_folder(p) else [(p.parent, [], [p.name])]:
        ds[:] = [x for x in ds if not _link(os.path.join(d, x))]
        for f in fs:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(d, f)).st_size
    return total


def _line(e: dict) -> str:
    """One thing that is left, as the user sees it."""
    what, more = _name(e), f"for {e['why']}" + (", which failed" if e.get("failed") else "")
    if e["kind"] != "folder":
        return f"  {what} ({more})"
    here = [p for p in (Path(e["what"]), _part(e)) if os.path.lexists(p)]
    records, unread = _records(e)
    n = sum(map(_bytes, [*here, *records, *(Path(p) for p, _ in unread)]))
    if not here:
        what = f"what Claude Code keeps of its Sessions in {what}"
    return f"  {what}: {f'{n / 1e6:.1f} MB' if n >= 100_000 else f'{n / 1000:.1f} kB'} ({more})"


def command(loom, args: list[str]) -> None:
    import creel
    import names
    import spool
    if args[2:]:
        raise names.Problem(f"`weave settings leftovers` takes nothing after it, and got: {' '.join(args[2:])}")
    left = [e for e in _listed().values() if _there(e)]
    if not left:
        return print("Nothing that weave made for a test is left on this computer.")
    print("weave made these for tests, and they are still on this computer:\n" + "\n".join(map(_line, left)))
    print("\nWork that isn't committed or merged and the record of a build Session stay, also when they are listed here.")
    if not creel.is_person():
        return print("Nothing was removed. The user can do that in a terminal of their own: weave settings leftovers")
    if not spool.ask("Remove them?"):
        return print("Nothing was removed.")
    gone, stayed = _remove(left)
    if gone:
        print("\nRemoved:\n" + "\n".join(f"  {x}" for x in gone))
    if stayed:
        print("\nStill there:\n" + "\n".join(f"  {what}: {reason}" for what, reason in stayed))
    if theirs := [e for e in left if e["kind"] == "session" and any(what == _name(e) for what, _ in stayed)]:
        with contextlib.suppress(spool.SpoolError):         # no answer: they stay on the list
            if spool.ask(f"\nDid you delete {'this Session' if len(theirs) == 1 else f'these {len(theirs)} Sessions'} in the app yourself? Then weave takes "
                         f"{'it' if len(theirs) == 1 else 'them'} off its list."):
                for e in theirs:
                    _strike(e)
