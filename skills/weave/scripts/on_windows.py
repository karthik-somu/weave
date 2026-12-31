"""on_windows: processes through the Windows API, Git's `sh`, Task Scheduler and a toast. See system.py.

A process Windows starts has no group to signal, and its children don't end with it. So what weave may have to end is put in
a job object before its first instruction runs: everything it starts is in there too, and ends with the job.
`python on_windows.py task FILE` is what the timer runs: Task Scheduler can't write a log or set the environment, and a
console program it started would open a window every 10 minutes.
"""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as W
import datetime as dt
import functools
import hashlib
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

NO_WINDOW, NEW_GROUP, BREAKAWAY, SUSPENDED = 0x08000000, 0x200, 0x01000000, 0x4
WHAT = {"queue": "Queue script, while an Unattended run goes on", "helper": "Helper, for your main computer"}

_k = ctypes.WinDLL("kernel32", use_last_error=True)
_nt = ctypes.WinDLL("ntdll")


def _fn(lib, name: str, result, *args):
    f = getattr(lib, name)
    f.restype, f.argtypes = result, args
    return f


_open = _fn(_k, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
_close = _fn(_k, "CloseHandle", W.BOOL, W.HANDLE)
_wait = _fn(_k, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
_times = _fn(_k, "GetProcessTimes", W.BOOL, W.HANDLE, *[ctypes.POINTER(W.FILETIME)] * 4)
_snapshot = _fn(_k, "CreateToolhelp32Snapshot", W.HANDLE, W.DWORD, W.DWORD)
_job = _fn(_k, "CreateJobObjectW", W.HANDLE, W.LPVOID, W.LPCWSTR)
_job_set = _fn(_k, "SetInformationJobObject", W.BOOL, W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD)
_job_add = _fn(_k, "AssignProcessToJobObject", W.BOOL, W.HANDLE, W.HANDLE)
_job_end = _fn(_k, "TerminateJobObject", W.BOOL, W.HANDLE, W.UINT)
_resume = _fn(_nt, "NtResumeProcess", ctypes.c_long, W.HANDLE)


class _Entry(ctypes.Structure):
    _fields_ = [("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD), ("heap", ctypes.c_size_t), ("module", W.DWORD), ("threads", W.DWORD),
                ("parent", W.DWORD), ("priority", W.LONG), ("flags", W.DWORD), ("exe", W.WCHAR * 260)]


class _Limits(ctypes.Structure):       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", W.DWORD), ("min", ctypes.c_size_t), ("max", ctypes.c_size_t), ("count", W.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", W.DWORD), ("scheduling", W.DWORD), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


class _Memory(ctypes.Structure):       # MEMORYSTATUSEX
    _fields_ = [("length", W.DWORD), ("load", W.DWORD), ("phys", ctypes.c_uint64), ("avail_phys", ctypes.c_uint64),
                ("page", ctypes.c_uint64), ("avail_page", ctypes.c_uint64), ("virt", ctypes.c_uint64),
                ("avail_virt", ctypes.c_uint64), ("avail_ext", ctypes.c_uint64)]


_first = _fn(_k, "Process32FirstW", W.BOOL, W.HANDLE, ctypes.POINTER(_Entry))
_next = _fn(_k, "Process32NextW", W.BOOL, W.HANDLE, ctypes.POINTER(_Entry))
_mem = _fn(_k, "GlobalMemoryStatusEx", W.BOOL, ctypes.POINTER(_Memory))
_LOOK = 0x1000 | 0x00100000            # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE: neither can change a process


# ---------------------------------------------------------------- processes

def _started(pid: int) -> int:
    """When a process that still runs was started, in 100 ns; 0 when it is gone or can't be read."""
    h = _open(_LOOK, False, pid)
    if not h:
        return 0
    try:
        t = [W.FILETIME() for _ in range(4)]
        if _wait(h, 0) != 0x102 or not _times(h, *map(ctypes.byref, t)):      # 0x102: it hasn't ended
            return 0
        return t[0].dwHighDateTime << 32 | t[0].dwLowDateTime
    finally:
        _close(h)


def born(pid: int) -> str:
    """When a process started, to tell it from a later one with the same number. '' when it is gone or can't be read."""
    return str(_started(pid) or "")


def alive(pid: int) -> bool:
    """Only looks. (`os.kill(pid, 0)` is Ctrl+C here.)"""
    h = _open(_LOOK, False, pid)
    if not h:
        return ctypes.get_last_error() == 5        # refused, so it is there
    try:
        return _wait(h, 0) == 0x102
    finally:
        _close(h)


def table() -> dict[int, tuple[int, str, str]]:
    """Every process: pid → (its parent, its program's name without `.exe`, when it started)."""
    snap, rows = _snapshot(2, 0), {}
    if snap in (None, W.HANDLE(-1).value):
        return {}
    try:
        e = _Entry(size=ctypes.sizeof(_Entry))
        more = _first(snap, ctypes.byref(e))
        while more:
            rows[e.pid] = (e.parent, e.exe, _started(e.pid))
            more = _next(snap, ctypes.byref(e))
    finally:
        _close(snap)
    out = {}
    for pid, (parent, exe, at) in rows.items():
        above = rows.get(parent, (0, "", 0))[2]
        # a parent's number is used again once it has ended: whoever started later isn't the parent
        out[pid] = (0 if above and at and above > at else parent, re.sub(r"\.exe$", "", exe, flags=re.I), str(at or ""))
    return out


def program(argv: list[str]) -> list[str]:
    """What a `.cmd` file from npm starts: Node and a script, or an .exe. Run through the .cmd, cmd would cut an argument off at its
    first line end and read `%` and `&` in it. Any other .cmd takes only arguments that cmd leaves alone."""
    exe = shutil.which(argv[0]) or argv[0]
    if not exe.lower().endswith((".cmd", ".bat")):
        return argv
    text = Path(exe).read_text(encoding="utf-8", errors="replace")
    if m := re.findall(r'''"%(?:~dp0|dp0%)\\?([^"%]+\.(?:[cm]?js|exe))"''', text, re.I):
        target = Path(exe).parent / m[-1]
        if target.suffix.lower() == ".exe":
            return [str(target), *argv[1:]]
        node = Path(exe).parent / "node.exe"
        if node.is_file() or shutil.which("node"):
            return [str(node) if node.is_file() else shutil.which("node"), str(target), *argv[1:]]
    if any(re.search(r'[\r\n%&|<>^"!]', a) for a in argv[1:]):
        raise OSError(f"{exe} is a cmd script that weave can't give this text to. Install {argv[0]} as a program (.exe) or through npm")
    return [exe, *argv[1:]]


def start(argv: list[str], apart: bool = False, **kw) -> subprocess.Popen:
    """A process in a job of its own, so `end_tree` reaches all it starts; the job also ends if this process dies.
    `apart`: no job, and it outlives this process and the job that one is in."""
    argv, flags = program(argv), NO_WINDOW | NEW_GROUP
    if apart:
        try:
            return subprocess.Popen(argv, creationflags=flags | BREAKAWAY, **kw)
        except PermissionError:         # the job this runs in lets nothing out
            return subprocess.Popen(argv, creationflags=flags, **kw)
    job = _job(None, None)
    limits = _Limits(flags=0x2000)      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = job and _job_set(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    try:
        p = subprocess.Popen(argv, creationflags=flags | SUSPENDED, **kw)
    except BaseException:
        if job:
            _close(job)
        raise
    h = W.HANDLE(int(p._handle))
    p.weave_job = job if ok and _job_add(job, h) else None
    if _resume(h) < 0:
        p.kill()
        raise OSError(f"Windows didn't let {argv[0]} start")
    return p


def end_tree(p: subprocess.Popen, hard: bool = False) -> None:
    """End a process from `start` and everything it started. Windows has no gentler way that reaches them all."""
    if job := getattr(p, "weave_job", None):
        _job_end(job, 1)
        _close(job)
        p.weave_job = None
    elif p.poll() is None:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)


def let_go(p: subprocess.Popen) -> None:
    """What a finished command from `start` left running in the background goes on, as on a Mac."""
    if job := getattr(p, "weave_job", None):
        limits = _Limits(flags=0)
        _job_set(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        _close(job)
        p.weave_job = None


# ---------------------------------------------------------------- the shell: Git for Windows' sh (ADR-0041)

_SH: list[str] = []


def _sh() -> str:
    if not _SH:
        roots = [Path(g).parents[i] for g in [shutil.which("git")] if g for i in (1, 2) if len(Path(g).parents) > i]
        roots += [Path(os.environ[v]) / x for v, x in (("ProgramFiles", "Git"), ("LOCALAPPDATA", "Programs/Git")) if os.environ.get(v)]
        # bin/sh.exe, not usr/bin/sh.exe: it also puts Git's Unix tools on PATH
        found = next((r / "bin" / "sh.exe" for r in roots if (r / "bin" / "sh.exe").is_file()), None)
        if not found:
            raise FileNotFoundError(2, "weave needs Git for Windows, whose sh runs the project's commands (https://gitforwindows.org)", "sh.exe")
        _SH.append(str(found))
    return _SH[0]


def shell(command: str) -> list[str]:
    # with a space in it the word is quoted on the command line, and Git's sh then expands no `*` in it before the command runs
    return [_sh(), "-c", command + " "]


@functools.cache
def _answers(exe: str) -> bool:
    """Windows comes with a `python3.exe` and a `python.exe` in WindowsApps that only point to the Store. The Python install
    manager puts real ones in the same folder, so there only trying it tells."""
    if "windowsapps" not in exe.lower():
        return True
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        return subprocess.run([exe, "-c", "pass"], capture_output=True, stdin=subprocess.DEVNULL, timeout=20, creationflags=NO_WINDOW).returncode == 0
    return False


def python() -> str:
    """The name Python goes by here. python.org's installer makes no `python3`."""
    return next((x for x in ("python3", "python", "py") if (exe := shutil.which(x)) and _answers(exe)), "python")


def tools(env: dict) -> dict:
    """`python3` in a project's command, or in a Ticket written on a Mac, means this Python where Windows has none by that name."""
    path = next((k for k in env if k.upper() == "PATH"), "PATH")
    exe = shutil.which("python3", path=env.get(path) or "")
    if exe and _answers(exe):
        return env
    d = Path.home() / ".weave" / "bin"
    text = f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n'
    with contextlib.suppress(OSError):
        if not (d / "python3").is_file() or (d / "python3").read_bytes() != text.encode():
            d.mkdir(parents=True, exist_ok=True)
            (d / "python3").write_bytes(text.encode())
        return {**env, path: f"{d}{os.pathsep}{env.get(path) or ''}"}      # before the Store's stand-in
    return env


def lock_file(path: Path) -> Path:
    """Where the lock called `path` is: outside its folder, since Windows moves no folder with an open file in it."""
    d = Path.home() / ".weave" / "locks"
    d.mkdir(parents=True, exist_ok=True)
    return d / hashlib.sha256(os.path.normcase(os.path.realpath(path)).encode("utf-8", "replace")).hexdigest()[:32]


def lock(fh, wait: bool = True) -> bool:
    """Hold an open file until it is closed. False when another process has it and `wait` is off."""
    while True:
        try:
            fh.seek(0)                  # the byte locked is the one at this position
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            if not wait:
                return False
            time.sleep(0.05)


# ---------------------------------------------------------------- time zones, which Python has no data for here

class _Zone(dt.tzinfo):
    """A time zone by its usual name (`Asia/Singapore`), summer time included, from the ICU library that is part of Windows."""

    def __init__(self, name: str) -> None:
        self.name, self.icu = name, ctypes.WinDLL("icu")       # Windows 10 from version 1903 on
        self.icu.ucal_open.restype = ctypes.c_void_p
        known = ctypes.c_int8()
        self.icu.ucal_getCanonicalTimeZoneID(ctypes.c_wchar_p(name), -1, ctypes.create_unicode_buffer(128), 128, ctypes.byref(known),
                                             ctypes.byref(bad := ctypes.c_int()))
        if bad.value > 0 or not known.value:       # below 0 is a warning
            raise ValueError(f"no time zone {name}")

    def _offset(self, put, *args) -> dt.timedelta:
        bad = ctypes.c_int()
        cal = ctypes.c_void_p(self.icu.ucal_open(ctypes.c_wchar_p(self.name), -1, None, 1, ctypes.byref(bad)))
        try:
            put(cal, *args, ctypes.byref(bad))
            ms = sum(self.icu.ucal_get(cal, field, ctypes.byref(bad)) for field in (15, 16))      # the zone's offset, and summer time
        finally:
            self.icu.ucal_close(cal)
        if bad.value > 0:
            raise ValueError(f"Windows can't tell the time in {self.name} (ICU error {bad.value})")
        return dt.timedelta(milliseconds=ms)

    def utcoffset(self, at):
        return self._offset(self.icu.ucal_setDateTime, at.year, at.month - 1, at.day, at.hour, at.minute, at.second)

    def fromutc(self, at):
        since = at.replace(tzinfo=dt.timezone.utc).timestamp() * 1000
        return at + self._offset(self.icu.ucal_setMillis, ctypes.c_double(since))

    def dst(self, at):
        return None

    def tzname(self, at):
        return self.name


def zone(name: str) -> dt.tzinfo | None:
    try:
        return _Zone(name)
    except (OSError, AttributeError, ValueError):
        return None


# ---------------------------------------------------------------- the timer: Task Scheduler

def _schtasks(*args: str) -> subprocess.CompletedProcess | None:
    exe = shutil.which("schtasks")
    if not exe:
        return None
    try:
        return subprocess.run([exe, *args], capture_output=True, encoding="oem", errors="replace", timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _job_file(which: str) -> Path:
    return Path.home() / ".weave" / f"{which}-timer.json"


def timer_missing() -> str:
    """Why there can be no timer here, or ''."""
    return "" if shutil.which("schtasks") else "Task Scheduler's schtasks isn't here"


def timer_name(which: str = "queue") -> str:
    return f"the task 'weave-{which}' in Task Scheduler"


def timer_note() -> str:
    return "The timer runs while you are signed in to Windows; a locked screen is fine."


def timer_there(which: str = "queue") -> bool:
    return _job_file(which).exists()


def timer_state(which: str = "queue") -> str:
    """"running", "stopped" (its file is there, but the task is gone or disabled), "none", or "unknown" when Task Scheduler gave no answer."""
    if not timer_there(which):
        return "none"
    if not shutil.which("schtasks"):
        return "stopped"
    if not (r := _schtasks("/Query", "/TN", f"weave-{which}", "/XML")):       # its other formats are in the language of Windows
        return "unknown"
    return "stopped" if r.returncode or re.search(r"<Enabled>\s*false\s*</Enabled>", r.stdout, re.I) else "running"


XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>weave's {what}</Description></RegistrationInfo>
  <Triggers><TimeTrigger><Repetition><Interval>PT{minutes}M</Interval></Repetition><StartBoundary>{start}</StartBoundary></TimeTrigger></Triggers>
  <Principals><Principal id="me"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority></Settings>
  <Actions Context="me"><Exec><Command>{program}</Command><Arguments>{args}</Arguments></Exec></Actions>
</Task>
"""


def _me() -> str:
    """The signed-in user for Task Scheduler: their security ID, since over ssh %USERDOMAIN% names no domain it knows (2026-12-28)."""
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        r = subprocess.run([str(Path(os.environ.get("SystemRoot", "C:/Windows"), "System32", "whoami.exe")), "/user"], capture_output=True, timeout=20)
        if m := re.search(rb"S-1-[\d-]+", r.stdout):
            return m[0].decode()
    return f"{os.environ.get('USERDOMAIN', '.')}\\{os.environ.get('USERNAME', '')}"


def timer_install(argv: list[str], env: dict, log: Path, every: int, which: str = "queue") -> str:
    """'' when the timer runs, else why not. No password: it runs as the user who is signed in."""
    f = _job_file(which)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"argv": argv, "env": env, "log": str(log)}, indent=1), encoding="utf-8", newline="\n")
    quiet = Path(sys.executable).with_name("pythonw.exe")
    user = _me()
    text = XML.format(what=WHAT[which], minutes=every // 60, start=time.strftime("%Y-%m-%dT%H:%M:%S"), user=escape(user), program=escape(str(quiet if quiet.exists() else sys.executable)),
                      args=escape(subprocess.list2cmdline([str(Path(__file__).resolve()), "task", str(f)])))
    fd, xml = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(text.encode("utf-16"))
        r = _schtasks("/Create", "/TN", f"weave-{which}", "/XML", xml, "/F")
    finally:
        os.unlink(xml)
    if not r or r.returncode:
        f.unlink(missing_ok=True)
        return ((r.stderr or r.stdout).strip()[-200:] or f"schtasks exit {r.returncode}") if r else "schtasks gave no answer"
    timer_start(which)
    return ""


def timer_remove(which: str = "queue") -> bool:
    """A step may remove its own timer: Windows lets the step under way finish."""
    was = _job_file(which).exists()
    if was:
        r = _schtasks("/Delete", "/TN", f"weave-{which}", "/F")
        if (not r or r.returncode) and (not (q := _schtasks("/Query", "/TN", f"weave-{which}")) or not q.returncode):
            return False            # it is still there, so `timer_there` goes on saying so and the next step tries again
        _job_file(which).unlink(missing_ok=True)
    return was


def timer_start(which: str = "queue") -> None:
    """Start the next step now. Task Scheduler ignores this while one runs."""
    _schtasks("/Run", "/TN", f"weave-{which}")


def _task(file: str) -> int:
    d = json.loads(Path(file).read_text(encoding="utf-8"))
    with open(d["log"], "ab") as log:
        # its own console, which has no window, so nothing it starts opens one; out of the task's job, which would end its Sessions
        return start(d["argv"], apart=True, env={**os.environ, **d["env"]}, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT).wait()


# ---------------------------------------------------------------- the person

TOAST = r"""
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:WEAVE_TITLE)); [void]$t.Item(1).AppendChild($x.CreateTextNode($env:WEAVE_TEXT))
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def notify(title: str, text: str) -> None:
    if exe := shutil.which("powershell"):
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", TOAST], capture_output=True, timeout=30, creationflags=NO_WINDOW,
                           stdin=subprocess.DEVNULL, env={**os.environ, "WEAVE_TITLE": title, "WEAVE_TEXT": text})


def power() -> str:
    s = (ctypes.c_ubyte * 12)()        # SYSTEM_POWER_STATUS: its first byte is 0 on battery, 1 plugged in
    return "It is on battery now: plug it in." if _k.GetSystemPowerStatus(s) and s[0] == 0 else ""


def memory() -> int:
    """Physical memory in bytes, or 0 when it can't be read."""
    try:
        m = _Memory(length=ctypes.sizeof(_Memory))
        return int(m.phys) if _mem(ctypes.byref(m)) and m.phys > 0 else 0
    except OSError:
        return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["task"]:
        sys.exit(_task(sys.argv[2]))
