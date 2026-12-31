"""What the trial scripts share: the private list of computers, folders that are cleared again, and throwaway homes."""
from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "weave" / "scripts"))
import leftovers  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402

# Made up. The real names, addresses and folders are only in the private file
EXAMPLE = """\
[computers.made-up-linux]
ssh = "made-up-linux"        # a name from your ssh settings, or what you give ssh
system = "linux"             # linux or windows

[computers.made-up-windows]
ssh = "made-up-windows"
system = "windows"
folder = "D:/made-up/trials" # optional: where temporary folders are made there
python = "python"            # optional

[computers.made-up-wsl]
ssh = "made-up-windows"      # WSL, when only Windows answers
system = "linux"
wsl = "Ubuntu"
"""


class TrialError(Exception):
    pass


def private_file() -> Path:
    return Path.home() / ".weave" / "trials.toml"


def computer(name: str) -> dict:
    """What the private file says of one computer."""
    f = private_file()
    how = f"Put each computer in {f}, such as:\n\n{EXAMPLE}"
    try:
        known = T.load_toml(f).get("computers", {}) if f.exists() else {}
    except T.BAD_FILE as exc:
        raise TrialError(T.explain(exc)) from None
    if name not in known:
        raise TrialError(f"there is no computer called {name!r} ({'it is not in' if f.exists() else 'there is no file'} {f}). {how}")
    c = known[name]
    if not isinstance(c, dict) or not isinstance(c.get("ssh"), str) or c["ssh"].startswith("-") or c.get("system") not in ("linux", "windows"):
        raise TrialError(f"[computers.{name}] in {f} needs `ssh` and `system`. {how}")
    if not re.fullmatch(r"[\w.-]*", c.get("wsl", "")) or re.search(r"[\"'$`%]", c.get("python", "")):
        raise TrialError(f"[computers.{name}] in {f}: `wsl` is a distribution's name and `python` a program, both without quotes. {how}")
    return c


# ---------------------------------------------------------------- stopping

def _signals(names, handler) -> dict:
    """Set `handler` for these signals where the system has them, and give what was set before."""
    was = {}
    for name in names:
        with contextlib.suppress(ValueError, OSError):      # not the main thread
            if n := getattr(signal, name, None):
                was[n] = signal.signal(n, handler)
    return was


def _stop(*_):
    raise KeyboardInterrupt


def interruptible() -> None:
    """A closed terminal and a plain `kill` end a script the way Ctrl+C does, so it still clears."""
    _signals(("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"), _stop)


@contextlib.contextmanager
def uninterrupted():
    """A second Ctrl+C doesn't break off the clearing."""
    was = _signals(("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"), signal.SIG_IGN)
    try:
        yield
    finally:
        for n, handler in was.items():
            signal.signal(n, handler or signal.SIG_DFL)


# ---------------------------------------------------------------- what a script makes

def why(root: Path) -> str:
    """What the things of one workspace are listed for."""
    return f"trial {root.name}"


@contextlib.contextmanager
def workspace(base: str = "", keep: bool = False):
    """A new folder, noted with leftovers.py, for all that a script makes. It is cleared at the end, however the script ends.
    `keep`: it stays, and `weave settings leftovers` shows it."""
    root = Path(base or tempfile.gettempdir()) / f"wt-{uuid.uuid4().hex[:8]}"       # short: some paths in it must stay short
    root = leftovers.folder(root, f"trial {root.name}")
    try:
        yield root
    finally:
        with uninterrupted():
            if keep:
                print(f"Kept: {root}")
            else:
                clear(root)


def clear(root: Path) -> None:
    """All in a workspace is the trial's own, also work in its repos that isn't committed, so it goes first. The folder itself,
    and what agents' apps keep of the Sessions in it, leftovers.py removes."""
    if not root.is_symlink() and (root / leftovers.MARKER).is_file():
        for x in root.iterdir():
            if x.name == leftovers.MARKER:
                continue
            if x.is_dir() and not x.is_symlink():
                system.rmtree(x, ignore_errors=True)
            else:
                x.unlink(missing_ok=True)
    for what, reason in leftovers.clear(why(root))[1]:
        print(f"still there: {what}: {reason}", flush=True)


@contextlib.contextmanager
def running(argv: list[str], root: Path, **kw):
    """A program of a workspace: noted, and ended with all it started when the block is left."""
    p = system.start(argv, **kw)
    try:
        leftovers.note("process", p.pid, why(root))
        yield p
    finally:
        with uninterrupted():
            system.end_tree(p, hard=True)
            p.wait()


def throwaway_env(home: Path) -> dict:
    """The environment of a program that sees `home` as the home folder, and nothing of the real one's settings."""
    drop = ("WEAVE_", "CLAUDE", "CODEX_", "T3CODE_", "ORCA_", "GIT_", "XDG_", "GH_", "GITHUB_")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
               XDG_CONFIG_HOME=str(home / ".config"), CLAUDE_CONFIG_DIR=str(home / ".claude"), CODEX_HOME=str(home / ".codex"),
               T3CODE_HOME=str(home / ".t3"))
    return env


def git(cwd: Path, *args: str, env: dict | None = None) -> str:
    """git with a made-up author, and without the settings of the user's or the computer's, such as their hooks."""
    env = {**(os.environ if env is None else env), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    r = subprocess.run(["git", "-c", "user.name=trial", "-c", "user.email=trial", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
                       cwd=cwd, env=env, capture_output=True, stdin=subprocess.DEVNULL, **T.TEXT)
    if r.returncode:
        raise TrialError(f"git {args[0]} failed in {cwd}: {' '.join(r.stderr.split())[-300:]}")
    return r.stdout.strip()
