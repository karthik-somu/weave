"""limits: how many Sessions this computer runs at once, and one full test suite at a time (v0.33). Standard library only.

Every computer has its own Session limit, suggested from its processors and memory, which the user can change. Full test
runs take turns across every project on this computer.

  ~/.weave/limits.json        {"sessions": N}, when the user chose their own limit
  ~/.weave/busy/<id>.json     how many Sessions one project, or this computer's Helper, has here now
  ~/.weave/locks/suite.lock   held while any project's full test suite runs on this computer
  ~/.weave/locks/suite.json   what holds that lock now, so another run can say what it waits for
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

import spool_far as F
import system
import textio as T

HELPER = "helper"
_local = threading.local()


class LimitsError(Exception):
    pass


def path() -> Path:
    return Path.home() / ".weave" / "limits.json"


def lock_dir() -> Path:
    return Path.home() / ".weave" / "locks"


def power() -> tuple[int, int | None]:
    """(processors, memory in GB) on this computer; memory is None when it can't be read."""
    cpus = max(1, os.cpu_count() or 1)
    total = F.memory()
    gb = max(1, round(total / (1024 ** 3))) if total and total > 0 else None
    return cpus, gb


def suggested(cpus: int | None = None, gb: int | None = None) -> int:
    if cpus is None:
        cpus, gb = power()
    return F.sessions_for(cpus, gb)


def _load() -> dict:
    p = path()
    if not p.exists():
        return {}
    with contextlib.suppress(OSError, ValueError):
        d = T.load_json(p)
        if isinstance(d, dict):
            return d
    return {}


def _save(d: dict) -> None:
    p = path()
    if not d:
        p.unlink(missing_ok=True)
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(d, indent=1) + "\n")
        os.replace(tmp, p)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def configured() -> int | None:
    """The user's own Session limit from ~/.weave/limits.json, or None when using the suggested one."""
    n = _load().get("sessions")
    return n if isinstance(n, int) and not isinstance(n, bool) and n >= 1 else None


def sessions() -> int:
    """The user's own limit from ~/.weave/limits.json, else the suggested one."""
    own = configured()
    return own if own is not None else suggested()


def set_sessions(value: int | None) -> int:
    """Set this computer's Session limit, or clear it with None to use the suggested one."""
    d = _load()
    if value is None:
        d.pop("sessions", None)
        _save(d)
        return suggested()
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise LimitsError(f"sessions must be a whole number (1 or more), not {value!r}")
    d["sessions"] = value
    _save(d)
    return value


def _who(who: str) -> str:
    return who if who == HELPER else os.path.normcase(os.path.realpath(who))          # Windows takes one folder in several spellings


def _busy(who: str) -> Path:
    who = _who(who)
    return Path.home() / ".weave" / "busy" / f"{hashlib.sha256(who.encode()).hexdigest()[:16]}.json"


def note(who: str, n: int, minutes: float) -> None:
    """What this project (its folder) or the Helper has running here, so that others on this computer count it. It lapses by itself:
    a project nobody opens again must not hold a place for ever."""
    p = _busy(who)
    with contextlib.suppress(OSError):          # a count that can't be kept never stops the work
        if not n:
            p.unlink(missing_ok=True)
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        T.write(p, json.dumps({"root": who, "sessions": n, "until": time.time() + 60 * minutes}) + "\n")


def elsewhere(who: str) -> int:
    """Sessions on this computer that aren't this project's."""
    n = 0
    for f in (Path.home() / ".weave" / "busy").glob("*.json"):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            d = T.load_json(f)
            if _who(d["root"]) != _who(who) and d["until"] > time.time() and (d["root"] == HELPER or Path(d["root"]).is_dir()):
                n += int(d["sessions"])
    return n


def full(who: str, here: int) -> str:
    """Why no more can start here, or ''. `here` is this project's own number."""
    cap, others = sessions(), elsewhere(who)
    if here + others < cap:
        return ""
    return (f"this computer's limit ({cap} Session{'' if cap == 1 else 's'} at once"
            + (f", {others} of them in other projects" if others else "") + "; `weave settings limits`)")


def _holder_path() -> Path:
    return lock_dir() / "suite.json"


def _read_holder() -> str:
    with contextlib.suppress(OSError, ValueError):
        d = T.load_json(_holder_path())
        if isinstance(d, dict) and isinstance(d.get("what"), str):
            return d["what"].strip()
    return ""


def _write_holder(what: str) -> None:
    d = lock_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".suite.{os.getpid()}.{threading.get_ident()}.json"
    try:
        tmp.write_text(json.dumps({"pid": os.getpid(), "what": what, "at": time.time()}) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, _holder_path())
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _clear_holder() -> None:
    with contextlib.suppress(OSError):
        _holder_path().unlink()


def _say(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def took(kind: str, seconds: float, ok: bool, computer: str = "") -> None:
    """Note a time for `learn.py`. Whatever is wrong with its file, the work goes on."""
    with contextlib.suppress(Exception):
        import learn            # it uses modules that use this one
        learn.took(kind, seconds, ok, computer)


def ran(cmd: str, seconds: float, ok: bool, of: int) -> None:
    """One of a project's `of` full test commands ran here. Within a `suite_turn`, which notes the time of them all."""
    if (t := getattr(_local, "turn", None)) is not None:
        t["cmds"].add(cmd)
        t["seconds"] += seconds
        t["ok"] = t["ok"] and ok
        t["of"] = of


def _note_turn(t: dict) -> None:
    """Once for each turn. Only some of the commands, all passed: that was no full run, and a failed one says nothing of the time."""
    if t["cmds"] and (len(t["cmds"]) >= t["of"] or not t["ok"]):
        took("full", t["seconds"], t["ok"])


@contextlib.contextmanager
def suite_turn(wait: bool = True, what: str = "", say: Callable[[str], None] | None = None):
    """Hold this computer's full-test lock so two full test runs never overlap.
    Survives a crashed holder through OS file locking; says once when it waits, and for what. Afterwards it notes how long they took."""
    if getattr(_local, "depth", 0) > 0:
        _local.depth += 1
        try:
            yield True
        finally:
            _local.depth -= 1
        return
    d = lock_dir()
    d.mkdir(parents=True, exist_ok=True)
    fh = open(d / "suite.lock", "a+", encoding="utf-8")
    turn = {"cmds": set(), "seconds": 0.0, "ok": True, "of": 0}
    try:
        held = system.lock(fh, wait=False)
        if not held:
            if not wait:
                yield False
                return
            who = _read_holder()
            (say or _say)(f"waiting for another full test run to finish{f' ({who})' if who else ''}")
            held = system.lock(fh, wait=True)
        _write_holder(what)
        _local.depth, _local.turn = 1, turn
        try:
            yield True
        except BaseException:
            turn["ok"] = False
            raise
        finally:
            _local.depth, _local.turn = 0, None
            _clear_holder()
    finally:
        fh.close()
        _note_turn(turn)


def describe() -> list[str]:
    cpus, gb = power()
    sug = suggested(cpus, gb)
    own = configured()
    mem = f"{gb} GB memory" if gb is not None else "memory unknown"
    where = (f"your setting in {path()}; suggested: {sug}" if own is not None
             else "suggested from this computer's processors and memory" if gb is not None
             else "suggested from this computer's processors")
    return [
        f"This computer: {cpus} processor{'' if cpus == 1 else 's'} · {mem}",
        f"Sessions at once: {own if own is not None else sug} ({where})",
    ]


def command(a) -> None:
    if a.sessions is not None:
        raw = a.sessions.strip()
        if raw.lower() == "auto":
            set_sessions(None)
        elif re.fullmatch(r"\d+", raw) and int(raw) >= 1:
            set_sessions(int(raw))
        else:
            raise LimitsError(f"`weave settings limits sessions` takes a whole number (1 or more) or auto, not {a.sessions!r}")
    for line in describe():
        print(line)
