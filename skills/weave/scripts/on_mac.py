"""on_mac: launchd, Notification Center and the battery. Processes, shell and locks are on_unix.py's. See system.py."""
from __future__ import annotations

import contextlib
import ctypes
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from on_unix import alive, born, end_tree, let_go, lock, lock_file, program, python, shell, start, table, tools, zone  # noqa: F401  (system.py takes them from here)

SETTLE = 1                  # seconds between a step letting go of its lock and launchd seeing it end


def _launchctl() -> str | None:
    return shutil.which("launchctl")


def _label(which: str) -> str:
    return f"com.weave.{which}"


def _plist(which: str) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{_label(which)}.plist"


def timer_missing() -> str:
    """Why there can be no timer here, or ''."""
    return "" if _launchctl() else "there is no launchd here"


def timer_name(which: str = "queue") -> str:
    return str(_plist(which))


def timer_note() -> str:
    return ""


def timer_there(which: str = "queue") -> bool:
    return _plist(which).exists()


def timer_state(which: str = "queue") -> str:
    """"running", "stopped" (its file is there, but launchd doesn't have it), "none", or "unknown" when launchd gave no answer."""
    if not timer_there(which):
        return "none"
    if not (exe := _launchctl()):
        return "stopped"
    try:
        r = subprocess.run([exe, "print", f"gui/{os.getuid()}/{_label(which)}"], capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return "stopped" if r.returncode else "running"


def timer_install(argv: list[str], env: dict, log: Path, every: int, which: str = "queue") -> str:
    """'' when the timer runs, else why not."""
    exe, p = _launchctl(), _plist(which)
    p.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([exe, "bootout", f"gui/{os.getuid()}/{_label(which)}"], capture_output=True)
    p.write_bytes(plistlib.dumps({
        "Label": _label(which), "ProgramArguments": argv, "StartInterval": every, "RunAtLoad": True,
        "WorkingDirectory": str(Path.home()),      # not the project: it may be renamed, and then nothing would start
        "AbandonProcessGroup": True,               # a Session it started goes on when the step ends
        "EnvironmentVariables": env, "StandardOutPath": str(log), "StandardErrorPath": str(log)}))
    for wait in (0, 1, 3):         # launchd may still be letting go of the one before
        time.sleep(wait)
        r = subprocess.run([exe, "bootstrap", f"gui/{os.getuid()}", str(p)], capture_output=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            return ""
    p.unlink(missing_ok=True)
    return (r.stderr or r.stdout).strip()[-200:] or f"launchctl exit {r.returncode}"


def timer_remove(which: str = "queue") -> bool:
    """The last thing a step does, since launchd ends the job it removes."""
    p = _plist(which)
    was = p.exists()
    p.unlink(missing_ok=True)
    if was and (exe := _launchctl()):
        sys.stdout.flush()
        subprocess.run([exe, "bootout", f"gui/{os.getuid()}/{_label(which)}"], capture_output=True)
    return was


def timer_start(which: str = "queue") -> None:
    """Start the next step now. launchd ignores this while one runs."""
    if exe := _launchctl():
        time.sleep(SETTLE)
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run([exe, "kickstart", f"gui/{os.getuid()}/{_label(which)}"], capture_output=True, timeout=20)


def notify(title: str, text: str) -> None:
    if exe := shutil.which("osascript"):
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run([exe, "-e", "on run argv", "-e", "display notification (item 1 of argv) with title (item 2 of argv)", "-e", "end run",
                            text, title], capture_output=True, timeout=20)


def power() -> str:
    if exe := shutil.which("pmset"):
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            if "Battery Power" in subprocess.run([exe, "-g", "batt"], capture_output=True, encoding="utf-8", errors="replace", timeout=10).stdout:
                return "It is on battery now: plug it in."
    return ""


def memory() -> int:
    """Physical memory in bytes, or 0 when it can't be read."""
    try:
        libc = ctypes.CDLL(None)
        val = ctypes.c_uint64()
        size = ctypes.c_size_t(ctypes.sizeof(val))
        if libc.sysctlbyname(b"hw.memsize", ctypes.byref(val), ctypes.byref(size), None, 0) == 0 and val.value > 0:
            return int(val.value)
    except (OSError, AttributeError):
        pass
    for exe in (shutil.which("sysctl"), "/usr/sbin/sysctl"):
        if exe:
            with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
                r = subprocess.run([exe, "-n", "hw.memsize"], capture_output=True, encoding="utf-8", errors="replace", timeout=5)
                if r.returncode == 0 and r.stdout.strip().isdigit():
                    return int(r.stdout.strip())
    return 0
