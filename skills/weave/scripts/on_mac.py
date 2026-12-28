"""on_mac: launchd, Notification Center and the battery. Processes, shell and locks are on_unix.py's. See system.py."""
from __future__ import annotations

import contextlib
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from on_unix import alive, born, end_tree, let_go, lock, lock_file, program, python, shell, start, table, tools, zone  # noqa: F401  (system.py takes them from here)

LABEL = "com.weave.queue"
SETTLE = 1                  # seconds between a step letting go of its lock and launchd seeing it end


def _launchctl() -> str | None:
    return shutil.which("launchctl")


def _plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def timer_missing() -> str:
    """Why there can be no timer here, or ''."""
    return "" if _launchctl() else "there is no launchd here"


def timer_name() -> str:
    return str(_plist())


def timer_note() -> str:
    return ""


def timer_there() -> bool:
    return _plist().exists()


def timer_install(argv: list[str], env: dict, log: Path, every: int) -> str:
    """'' when the timer runs, else why not."""
    exe, p = _launchctl(), _plist()
    p.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([exe, "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    p.write_bytes(plistlib.dumps({
        "Label": LABEL, "ProgramArguments": argv, "StartInterval": every, "RunAtLoad": True,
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


def timer_remove() -> bool:
    """The last thing a step does, since launchd ends the job it removes."""
    p = _plist()
    was = p.exists()
    p.unlink(missing_ok=True)
    if was and (exe := _launchctl()):
        sys.stdout.flush()
        subprocess.run([exe, "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    return was


def timer_start() -> None:
    """Start the next step now. launchd ignores this while one runs."""
    if exe := _launchctl():
        time.sleep(SETTLE)
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run([exe, "kickstart", f"gui/{os.getuid()}/{LABEL}"], capture_output=True, timeout=20)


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
