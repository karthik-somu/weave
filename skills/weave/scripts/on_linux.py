"""on_linux: a systemd user timer. Processes, shell and locks are on_unix.py's. WSL counts as Linux. See system.py."""
from __future__ import annotations

import contextlib
import os
import platform
import shutil
import subprocess
from pathlib import Path

from on_unix import alive, born, end_tree, let_go, lock, lock_file, program, python, shell, start, table, tools, zone  # noqa: F401  (system.py takes them from here)

WHAT = {"queue": "Queue script, while an Unattended run goes on", "helper": "Helper, for your main computer"}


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


def _units(which: str) -> tuple[Path, Path]:
    d = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
    return d / f"weave-{which}.service", d / f"weave-{which}.timer"


def timer_missing() -> str:
    """Why there can be no timer here, or ''."""
    r = _ctl("show-environment")
    return "" if r and r.returncode == 0 else "there is no systemd for your account here"


def timer_name(which: str = "queue") -> str:
    return str(_units(which)[1])


def timer_note() -> str:
    out = "There is no notification on Linux: `loom treadle` shows how the run goes."
    if "microsoft" in platform.release().lower():
        out += " WSL can stop when no terminal of it is open, and weave can't prevent that: keep one open until the run is over."
    return out


def timer_there(which: str = "queue") -> bool:
    return _units(which)[1].exists()


def timer_state(which: str = "queue") -> str:
    """"running", "stopped" (its file is there, but systemd has no next start for it), "none", or "unknown" when systemd gave no answer."""
    if not timer_there(which):
        return "none"
    if not shutil.which("systemctl"):
        return "stopped"
    if not (r := _ctl("show", _units(which)[1].name, "--property=ActiveState,SubState")):
        return "unknown"
    said = dict(x.split("=", 1) for x in r.stdout.split() if "=" in x)
    return "running" if said.get("ActiveState") == "active" and said.get("SubState") != "elapsed" else "stopped"


def _word(x: str) -> str:
    """One word of a unit file: `%` and `$` mean something there, and so do quotes and backslashes."""
    return '"' + x.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("\n", "\\n") + '"'


def timer_install(argv: list[str], env: dict, log: Path, every: int, which: str = "queue") -> str:
    """'' when the timer runs, else why not."""
    service, timer = _units(which)
    service.parent.mkdir(parents=True, exist_ok=True)
    _ctl("stop", timer.name)
    service.write_text("\n".join([
        "[Unit]", f"Description=weave's {WHAT[which]}", "", "[Service]", "Type=oneshot",
        "KillMode=process",                        # a Session it started goes on when the step ends
        "ExecStart=" + " ".join(_word(x).replace("$", "$$") for x in argv),
        *(f"Environment={_word(f'{k}={v}')}" for k, v in env.items()),
        f"StandardOutput=append:{str(log).replace('%', '%%')}", f"StandardError=append:{str(log).replace('%', '%%')}", ""]), encoding="utf-8")
    timer.write_text("\n".join([
        "[Unit]", f"Description=weave's {WHAT[which]}", "", "[Timer]", "OnActiveSec=1s",
        f"OnUnitInactiveSec={every}s", "AccuracySec=5s", "", "[Install]", "WantedBy=timers.target", ""]), encoding="utf-8")
    for args in (("daemon-reload",), ("enable", timer.name), ("restart", timer.name)):
        r = _ctl(*args)
        if not r or r.returncode:
            why = (r.stderr or r.stdout).strip()[-200:] if r else "systemctl gave no answer"
            timer_remove(which)
            return why or f"systemctl exit {r.returncode}"
    return ""


def timer_remove(which: str = "queue") -> bool:
    """A step may remove its own timer: only the timer is stopped, and the step under way ends by itself."""
    service, timer = _units(which)
    was = timer.exists()
    if was or service.exists():
        _ctl("disable", "--now", timer.name)
        for p in (timer, service):
            with contextlib.suppress(FileNotFoundError):
                p.unlink()
        _ctl("daemon-reload")
        _ctl("reset-failed", service.name)
    return was


def timer_start(which: str = "queue") -> None:
    """Start the next step now. systemd ignores this while one runs."""
    _ctl("start", "--no-block", _units(which)[0].name)


def notify(title: str, text: str) -> None:
    """None on Linux, as before v0.30: `timer_note` says so."""


def power() -> str:
    return ""


def memory() -> int:
    """Physical memory in bytes, or 0 when it can't be read."""
    with contextlib.suppress(OSError, ValueError):
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MemTotal:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return int(parts[1]) * 1024
    with contextlib.suppress(OSError, ValueError, AttributeError):
        pages, size = os.sysconf("SC_PHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and size > 0:
            return pages * size
    return 0
