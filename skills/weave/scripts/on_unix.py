"""on_unix: what a Mac and Linux share: processes through `ps` and process groups, `sh`, and file locks. See system.py."""
from __future__ import annotations

import contextlib
import fcntl
import os
import signal
import subprocess

_C = {"LC_ALL": "C"}           # the timer and a terminal may differ in language, and so in how `ps` writes a date


def _ps(*args: str) -> str:
    try:
        return subprocess.run(["ps", *args], capture_output=True, encoding="utf-8", errors="replace", timeout=10, env={**os.environ, **_C}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def born(pid: int) -> str:
    """When a process started, to tell it from a later one with the same number. '' when it is gone or can't be read."""
    return " ".join(_ps("-o", "lstart=", "-p", str(pid)).split())


def alive(pid: int) -> bool:
    """Only looks: signal 0 is never delivered."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def table() -> dict[int, tuple[int, str, str]]:
    """Every process: pid → (its parent, its program's name, when it started)."""
    out = {}
    for line in _ps("-axo", "pid=,ppid=,lstart=,comm=").splitlines():
        f = line.split(None, 7)             # pid, ppid, five words of start time, the program
        if len(f) == 8 and f[0].isdigit() and f[1].isdigit():
            out[int(f[0])] = (int(f[1]), f[7].rsplit("/", 1)[-1], " ".join(f[2:7]))
    return out


def python() -> str:
    return "python3"


def let_go(p: subprocess.Popen) -> None:
    """What a finished command from `start` left running in the background goes on by itself here."""


def start(argv: list[str], apart: bool = False, **kw) -> subprocess.Popen:
    """A process that leads a group of its own, so `end_tree` reaches all it starts. `apart`: it also outlives this one."""
    return subprocess.Popen(argv, start_new_session=True, **kw)


def end_tree(p: subprocess.Popen, hard: bool = False) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(p.pid, signal.SIGKILL if hard else signal.SIGTERM)


def shell(command: str) -> list[str]:
    return ["/bin/sh", "-c", command]


def tools(env: dict) -> dict:
    return env


def program(argv: list[str]) -> list[str]:
    return argv


def lock_file(path):
    return path


def lock(fh, wait: bool = True) -> bool:
    """Hold an open file until it is closed. False when another process has it and `wait` is off."""
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        return False
    return True


def zone(name: str) -> None:
    """Python reads this system's own time zones already, so a name it doesn't know isn't one."""
