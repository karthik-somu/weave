"""on_linux: a systemd user timer. Processes, shell and locks are on_unix.py's. WSL counts as Linux. See system.py."""
from __future__ import annotations

import contextlib
import os
import platform
import shutil
import subprocess
from pathlib import Path

from on_unix import alive, born, end_tree, let_go, lock, lock_file, program, python, shell, start, table, tools, zone  # noqa: F401  (system.py takes them from here)

UNIT = "weave-queue"


def _ctl(*args: str) -> subprocess.CompletedProcess | None:
    exe = shutil.which("systemctl")
    if not exe:
        return None
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")      # not set in every shell that WSL opens
    try:
        return subprocess.run([exe, "--user", *args], capture_output=True, encoding="utf-8", errors="replace", timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _units() -> tuple[Path, Path]:
    d = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
    return d / f"{UNIT}.service", d / f"{UNIT}.timer"


def timer_missing() -> str:
    """Why there can be no timer here, or ''."""
    r = _ctl("show-environment")
    return "" if r and r.returncode == 0 else "there is no systemd for your account here"


def timer_name() -> str:
    return str(_units()[1])


def timer_note() -> str:
    out = "There is no notification on Linux: `loom treadle` shows how the run goes."
    if "microsoft" in platform.release().lower():
        out += " WSL can stop when no terminal of it is open, and weave can't prevent that: keep one open until the run is over."
    return out


def timer_there() -> bool:
    return _units()[1].exists()


def _word(x: str) -> str:
    """One word of a unit file: `%` and `$` mean something there, and so do quotes and backslashes."""
    return '"' + x.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("\n", "\\n") + '"'


def timer_install(argv: list[str], env: dict, log: Path, every: int) -> str:
    """'' when the timer runs, else why not."""
    service, timer = _units()
    service.parent.mkdir(parents=True, exist_ok=True)
    _ctl("stop", timer.name)
    service.write_text("\n".join([
        "[Unit]", "Description=weave's Queue script", "", "[Service]", "Type=oneshot",
        "KillMode=process",                        # a Session it started goes on when the step ends
        "ExecStart=" + " ".join(_word(x).replace("$", "$$") for x in argv),
        *(f"Environment={_word(f'{k}={v}')}" for k, v in env.items()),
        f"StandardOutput=append:{str(log).replace('%', '%%')}", f"StandardError=append:{str(log).replace('%', '%%')}", ""]), encoding="utf-8")
    timer.write_text("\n".join([
        "[Unit]", "Description=weave's Queue script, while an Unattended run goes on", "", "[Timer]", "OnActiveSec=1s",
        f"OnUnitInactiveSec={every}s", "AccuracySec=5s", "", "[Install]", "WantedBy=timers.target", ""]), encoding="utf-8")
    for args in (("daemon-reload",), ("enable", timer.name), ("restart", timer.name)):
        r = _ctl(*args)
        if not r or r.returncode:
            why = (r.stderr or r.stdout).strip()[-200:] if r else "systemctl gave no answer"
            timer_remove()
            return why or f"systemctl exit {r.returncode}"
    return ""


def timer_remove() -> bool:
    """A step may remove its own timer: only the timer is stopped, and the step under way ends by itself."""
    service, timer = _units()
    was = timer.exists()
    if was or service.exists():
        _ctl("disable", "--now", timer.name)
        for p in (timer, service):
            with contextlib.suppress(FileNotFoundError):
                p.unlink()
        _ctl("daemon-reload")
        _ctl("reset-failed", service.name)
    return was


def timer_start() -> None:
    """Start the next step now. systemd ignores this while one runs."""
    _ctl("start", "--no-block", _units()[0].name)


def notify(title: str, text: str) -> None:
    """None on Linux, as before v0.30: `timer_note` says so."""


def power() -> str:
    return ""
