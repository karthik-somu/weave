"""system: the one door to what differs between a Mac, Windows and Linux (v0.30, ADR-0041). Standard library only.

WSL counts as Linux. Each system's part is a file of its own (`on_mac.py`, `on_linux.py`, `on_windows.py`; the first two
share `on_unix.py`), so an install holds only this computer's. The rest of weave asks here and never which system it is on,
except where what it says to the user differs, or a step exists on one system only. Every part has the same names:

  processes   born(pid), alive(pid), table(), start(argv, …, apart), end_tree(process, hard), let_go(process)
  commands    python() → its name, shell(command) → argv, program(argv) → argv, tools(env) → env
  files       lock(file, wait), lock_file(path)
  time        zone(name)
  the timer   timer_missing(), timer_install(argv, env, log, every), timer_there() (its file), timer_state() (what the system says),
              timer_remove(), timer_start(), timer_name(), timer_note();
              `which` is "queue" (the Queue script) or "helper" (ADR-0043), and each has a timer of its own
  the person  notify(title, text), power(), memory()
"""
from __future__ import annotations

import contextlib
import datetime as dt
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
import zoneinfo

NAME = "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"
TITLE = {"windows": "Windows", "mac": "Mac", "linux": "Linux"}[NAME]
WINDOWS = NAME == "windows"

if NAME == "windows":
    import on_windows as _on
elif NAME == "mac":
    import on_mac as _on
else:
    import on_linux as _on

born, alive, table = _on.born, _on.alive, _on.table
start, end_tree, let_go, python = _on.start, _on.end_tree, _on.let_go, _on.python
shell, program, tools, lock, lock_file = _on.shell, _on.program, _on.tools, _on.lock, _on.lock_file
notify, power, memory = _on.notify, _on.power, _on.memory
timer_missing, timer_install, timer_there = _on.timer_missing, _on.timer_install, _on.timer_there
timer_remove, timer_start, timer_name, timer_note = _on.timer_remove, _on.timer_start, _on.timer_name, _on.timer_note
timer_state = _on.timer_state


def timer_said(which: str, every: str, again: str) -> str:
    """The timer in words. `again`: the command that starts it again."""
    return {"running": f"running, every {every}", "none": "none",
            "stopped": f"installed but not running, so nothing starts by itself. To start it: {again}",
            "unknown": f"installed, every {every}, but {TITLE} gave no answer about whether it runs"}[timer_state(which)]


def same(pid: int, since: str) -> bool:
    """Is the program with this number still the one that started at `since`? A start time that can't be read, as when
    `ps` takes too long on a busy computer, is no sign that it ended."""
    return alive(pid) and (not since or born(pid) in ("", since))


def zone(name: str) -> dt.tzinfo | None:
    """The time zone called `Asia/Singapore`, or None when this computer doesn't know it. Python has no data of its own, and
    on Windows it doesn't look at what Windows has."""
    try:
        return zoneinfo.ZoneInfo(name)
    except (OSError, KeyError, ValueError):
        return _on.zone(name)


def is_wsl() -> bool:
    return NAME == "linux" and "microsoft" in platform.release().lower()


def run(command: str, cwd, env: dict, timeout: float) -> subprocess.CompletedProcess:
    """One of the project's commands in the shell. When it takes too long, or loom is stopped, all it started ends."""
    p = start(shell(command), cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
              encoding="utf-8", errors="replace")
    try:
        out, _ = p.communicate(timeout=timeout)
    except BaseException:
        end_tree(p, hard=True)
        p.wait()
        raise
    let_go(p)
    return subprocess.CompletedProcess(command, p.returncode, out, "")


def rmtree(path, ignore_errors: bool = False) -> None:
    """shutil.rmtree, also where Windows refuses: git's own files are read-only, and a scanner may hold one for a moment."""
    for left in ((3, 2, 1, 0) if WINDOWS else (0,)):
        try:
            return shutil.rmtree(path, ignore_errors=ignore_errors and not left)
        except OSError:
            if not left:
                raise
            for d, _, files in os.walk(path):
                for f in files:
                    with contextlib.suppress(OSError):
                        os.chmod(os.path.join(d, f), stat.S_IWRITE)
            time.sleep(0.1)


# ---------------------------------------------------------------- commands loom prints, for a person's terminal or an agent's

def quote(x, windows: bool = WINDOWS) -> str:
    """One word of a printed command. On Windows the same line works in PowerShell and in Git's sh: `/`, and double quotes.
    `windows`: whether the computer it is for runs Windows."""
    x = str(x)
    if not windows:
        return shlex.quote(x)
    x = x.replace("\\", "/") if re.match(r"[A-Za-z]:\\|\\\\|\.{1,2}\\", x) else x
    if re.fullmatch(r"[\w%+=:./-][\w@%+=:./~-]*", x):      # `,` makes a list in PowerShell, and `@` in front means something too
        return x
    return f'"{x}"' if not re.search(r'["$`\\]', x) else "'" + x + "'" if "'" not in x else shlex.quote(x)


def from_elsewhere(root, command: str) -> str:
    """`command` for a PowerShell that is open in another folder than the project's. A value needs its quotes there."""
    return "$env:WEAVE_ROOT = '" + slash(root).replace("'", "''") + f"'; {command}"


def slash(path) -> str:
    """A path as briefs name it."""
    return str(path).replace("\\", "/") if WINDOWS else str(path)


def slashes(text: str, roots) -> str:
    """`text` with `/` in every path that starts at one of `roots`: Git's sh and every Windows program read that."""
    if WINDOWS:
        for r in sorted({str(r) for r in roots}, key=len, reverse=True):
            text = re.sub(re.escape(r) + r"[^\s`\"']*", lambda m: m[0].replace("\\", "/"), text)
    return text


def inside(p, top) -> bool:
    a, b = (os.path.normcase(os.path.realpath(x)) for x in (p, top))
    return a == b or a.startswith(b + os.sep)


def split(command: str) -> list[str]:
    """The words of a command from a setting. A path in it may hold spaces when it is the whole command; on Windows a
    backslash is part of a path and escapes nothing."""
    if shutil.which(command.strip()):
        return [command.strip()]
    return shlex.split(command.replace("\\", "/") if WINDOWS else command)


def join(words, windows: bool = WINDOWS) -> str:
    return " ".join(quote(w, windows) for w in words)


def there(folder, *commands: str, windows: bool = WINDOWS) -> str:
    """`cd` somewhere, then what to run there. Windows PowerShell 5 has no `&&`."""
    return ("; " if windows else " && ").join([f"cd {quote(folder, windows)}", *commands])


def deleting(folders, windows: bool = WINDOWS) -> str:
    """The command that deletes folders, for the user to run."""
    return f"Remove-Item -Recurse -Force {', '.join(quote(f, windows) for f in folders)}" if windows else f"rm -rf {join(folders, windows)}"


def loom(script, *args) -> str:
    return f"{python()} {join([script, *args])}"
