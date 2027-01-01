#!/usr/bin/env python3
"""install: put weave on this computer, update it and take it away again (v0.30, ADR-0042). Standard library only.

    python install.py [--clone] [--only SKILL] [SKILLS-FOLDER...]      what install.sh and install.ps1 run

A release for one system unpacks to a folder with `skills/` in it. Its one copy goes to `~/.weave/app`, and each Harness's
skills folder gets a link to every skill there (a junction on Windows, which needs no special right). Two small programs,
`weave` and `loom`, go in ~/.local/bin and start the copy's loom.py (v0.34). `--clone` links to
the checkout this file is in and copies nothing: for working on weave itself. It asks nothing, installs nothing else and
never looks for a newer version by itself. `loom update` and `loom uninstall` are at the end."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

try:
    import system
except ModuleNotFoundError as exc:
    sys.exit(f"install: this release is for another system than this one ({exc.name}.py isn't in it)")
import textio as T

REPO = "karthik-somu/weave"
SKILLS = ("weave", "weave-run", "weave-autorun", "weave-pause", "weave-move", "unravel", "weave-map", "weave-settings", "weave-help")
GONE = ("weave-status",)       # replaced by /unravel and /weave-run in v0.5.0
RECORD = "install.json"        # in the copy: its version, and where its links are
PARTS = {"mac": ("on_unix.py", "on_mac.py"), "linux": ("on_unix.py", "on_linux.py"), "windows": ("on_windows.py",)}
# What weave keeps in ~/.weave beside the copy. Anything else there is another computer's work (ADR-0023) and stays.
STATE = ("allowances.json", "backup", "backup-staging", "base-merge.json", "bin", "busy", "computer-id", "copies.json", "errands", "fastest.json", "full-runs", "learn", "leftovers", "limits.json", "locks",
         "helper", "helper-timer.json", "mail", "outposts", "paired.json", "phone", "queue-timer.json", "queue.json", "queue.lock",
         "queue.log", "secrets", "secrets-timer.json", "welcome.html", "welcomed")
TIMERS = ("queue", "helper", "secrets")
PROGRAMS = ("weave", "loom")   # typed in a terminal, each starts loom.py (v0.34)
MARK = "weave's installer made this; it starts: "      # how a program of weave's is told from anyone else's
CALLS = """First command, in the agent you use (open a repo there first):
  Claude Code    /weave <objective>     (reads ~/.claude/skills)
  Codex          $weave <objective>     (type $ to mention a skill; reads ~/.agents/skills)
  OpenCode       @weave <objective>     (mention the skill by name; reads ~/.agents/skills)
  Hermes         /weave <objective>     (reads ~/.hermes/skills)
  Antigravity    /weave <objective>     (reads ~/.gemini/config/skills and ~/.agents/skills)
  Cursor         /weave <objective>     (reads ~/.agents/skills and ~/.claude/skills)
  Grok Build     /weave <objective>     (reads ~/.agents/skills)
  Pi             /skill:weave <objective>  (reads ~/.agents/skills)
The first /weave or /unravel on this computer opens the welcome page in your browser; /weave-help opens it again."""


class InstallError(Exception):
    pass


def base() -> Path:
    return Path.home() / ".weave"


def app() -> Path:
    return base() / "app"


def here() -> Path:
    """The folder that holds `skills/` with this file in it: a release that was unpacked, a clone, or the copy."""
    return Path(__file__).resolve().parents[3]


def version(top: Path) -> str:
    m = re.search(r'^LOOM_VERSION = "([^"]+)"', T.read(top / "skills" / "weave" / "scripts" / "loom.py"), re.M)
    return m[1] if m else "?"


def newer(a: str, b: str) -> bool:
    def key(v: str) -> list[int]:
        return [int(x) for x in re.findall(r"\d+", v)]
    return key(a) > key(b)


def record() -> dict:
    with contextlib.suppress(OSError, ValueError):
        d = T.load_json(app() / RECORD)
        if isinstance(d, dict) and isinstance(d.get("links"), dict):
            return d
    return {}


def size(top: Path) -> str:
    return f"{sum(p.stat().st_size for p in top.rglob('*') if p.is_file()) / 1e6:.1f} MB"


# ---------------------------------------------------------------- links

def target(p: Path) -> Path | None:
    """Where a link or a junction leads, there or not; None for anything else."""
    try:
        t = os.readlink(p)
    except (OSError, ValueError):
        return None
    t = t.removeprefix("\\\\?\\")
    return Path(os.path.normpath(p.parent / t))


def unlink(p: Path) -> None:
    os.rmdir(p) if system.WINDOWS and not os.path.islink(p) else os.unlink(p)


def link(p: Path, to: Path) -> None:
    if system.WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(to), str(p))
    else:
        p.symlink_to(to)


def default_dests() -> list[Path]:
    home = Path.home()
    return [home / ".claude/skills", home / ".agents/skills"] + [d for d in (home / ".hermes/skills", home / ".gemini/config/skills") if d.is_dir()]


def is_weave(t: Path) -> bool:
    """Does a skill's link lead to weave, in a clone or the copy, or nowhere any more? Any other link is the user's own."""
    return not t.exists() or (t.parent / "weave" / "scripts" / "loom.py").is_file()


def place_links(top: Path, links: dict[str, list[str]], again: bool = False) -> list[str]:
    """`again`: an update, which brings back no folder and takes over no link that leads to a clone by now."""
    said = []
    for dest, skills in links.items():
        d = Path(dest)
        if again and not d.is_dir():
            said.append(f"skipped {d}: the folder is gone")
            continue
        d.mkdir(parents=True, exist_ok=True)
        done = []
        for s in skills:
            p, to = d / s, top / "skills" / s
            if target(p) is None and os.path.lexists(p):
                said.append(f"skipped {p}: it exists and is not a link")
                continue
            if (t := target(p)) != to:
                if t is not None and (not is_weave(t) or again and t.exists() and not system.inside(t, app())):
                    said.append(f"skipped {p}: it links to {t}")
                    continue
                if t is not None:
                    unlink(p)
                link(p, to)
            done.append(s)
        said.append(f"{d}: " + (", ".join(done) or "nothing"))
        for s in GONE:
            t = target(d / s)
            if t and t.name == s and t.parent.name == "skills" and not t.exists():
                unlink(d / s)
                said.append(f"removed {d / s}: /unravel and /weave-run replaced it")
    return said


def take_links(links, keep: dict[str, list[str]] = {}) -> list[Path]:
    """Remove the links into the copy that `keep` doesn't name. Any other link or folder stays."""
    out = []
    for d in {Path(x) for x in links}:
        for p in sorted(d.iterdir()) if d.is_dir() else []:
            t = target(p)
            if t and system.inside(t, app()) and p.name not in keep.get(str(d), []):
                unlink(p)
                out.append(p)
    return out


# ---------------------------------------------------------------- the programs `weave` and `loom`

def bin_dir() -> Path:
    return Path.home() / ".local" / "bin"


def program_files(name: str) -> list[Path]:
    """On Windows, one for PowerShell and cmd and one for Git's sh, which agents use."""
    return [bin_dir() / f"{name}.cmd", bin_dir() / name] if system.WINDOWS else [bin_dir() / name]


def program_bytes(p: Path, to: Path) -> bytes:
    """A few lines that start `to` with the words given, and end with its exit code."""
    if p.suffix != ".cmd":
        return f"#!/bin/sh\n# {MARK}{system.slash(to)}\nexec {system.python()} {shlex.quote(system.slash(to))} \"$@\"\n".encode("utf-8", "surrogateescape")
    at = str(to)
    with contextlib.suppress(ValueError):      # from the program's own folder, so that a user name with other letters isn't in it
        at = "%~dp0" + os.path.relpath(to, p.parent).replace("%", "%%")
    # `weave update --remove` deletes this file while cmd runs it, and cmd reads a file line by line. So the last line leaves the
    # file first (a goto to no label, as npm's starters do) and then starts loom, whose exit code is then cmd's.
    lines = ["@echo off", f"rem {MARK}{to}", f'goto #_undefined_# 2>NUL || title %COMSPEC% & {system.python()} "{at}" %*', ""]
    return "\r\n".join(lines).encode("oem", "replace")      # cmd reads its files in this code page


def leads(p: Path) -> Path | None:
    """The loom.py that a program of weave's starts; None for anything that weave didn't make, or that can't be read."""
    try:
        if p.is_symlink() or not p.is_file():
            return None
        with p.open("rb") as f:
            head = f.read(2000)
    except OSError:
        return None
    said = head.decode("oem" if p.suffix == ".cmd" and system.WINDOWS else "utf-8", "surrogateescape").partition(MARK)[2]
    return Path(said.splitlines()[0]) if said.strip() else None


def ours(p: str | Path) -> bool:
    """Is what `p` leads to a program of weave's? The user's own link to one is, though weave never changes such a link."""
    return leads(Path(os.path.realpath(p))) is not None


def others(name: str) -> list[Path]:
    """Every program on PATH that goes by `name` and isn't weave's."""
    ends = [*os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";"), ".ps1", ""] if system.WINDOWS else [""]
    found = (Path(d) / f"{name}{e}" for d in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(d) for e in ends)
    # os.path.isfile, because before Python 3.14 Path.is_file raises on a folder that may not be entered
    return [p for p in found if os.path.isfile(p) and os.access(p, os.X_OK) and not ours(p)]


def programs_into_copy() -> list[Path]:
    """Weave's own programs that start the copy, or nothing any more. One that starts a clone stays, as a link to it does."""
    return [p for name in PROGRAMS for p in program_files(name) if (to := leads(p)) and (system.inside(to, app()) or not to.exists())]


def place_programs(top: Path, again: bool = False) -> list[str]:
    """`again`: an update, which takes over no program that starts a clone by now."""
    to, said, made, failed, why = top / "skills" / "weave" / "scripts" / "loom.py", [], [], [], ""
    for name in PROGRAMS:
        try:
            files = program_files(name)
            theirs = [p for p in files if os.path.lexists(p) and leads(p) is None]
            elsewhere = [p for p in others(name) if p not in theirs]
            if name == "weave" and (theirs or elsewhere):
                for p in files:
                    if leads(p):
                        p.unlink()
                said.append(f"Another program called weave is at {[*elsewhere, *theirs][0]}. It stays as it is, and weave sets up only `loom`")
                continue
            if theirs:
                said.append(f"{theirs[0]} stays: weave didn't make it, so there is no `{name}` command")
                continue
            if again and (clone := next((t for p in files if (t := leads(p)) and t.exists() and not system.inside(t, app())), None)):
                said.append(f"skipped {files[0]}: it starts {clone}")
                continue
            for p in files:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(program_bytes(p, to))
                p.chmod(0o755)
            made.append(name)
            if elsewhere:
                said.append(f"Another program called {name} is at {elsewhere[0]}. The folder that comes first on PATH wins")
        except OSError as exc:      # the copy is in place by now, so this is no reason to report a failed install
            failed.append(name)
            why = exc.strerror or str(exc)
    if failed:
        said.append(f"weave is in place, but the command{'s' if failed[1:] else ''} {' and '.join(failed)} couldn't be made in {bin_dir()}: {why}")
    if made:
        said.insert(0, f"{bin_dir()}: the command{'s' if made[1:] else ''} {' and '.join(made)}")
    return said


# ---------------------------------------------------------------- PATH

def same_folder(a: str, b: Path) -> bool:
    try:
        return os.path.normcase(os.path.realpath(os.path.expandvars(a))) == os.path.normcase(os.path.realpath(b))
    except OSError:         # Windows lets nobody through some links on PATH: such a folder is not this one
        return False


def on_path(path: str) -> bool:
    return any(os.path.isabs(os.path.expandvars(d)) and same_folder(d, bin_dir()) for d in path.split(os.pathsep))


def path_line() -> tuple[Path | None, str]:
    """The file that the user's shell reads and the line to add to it. Windows keeps PATH in no file: there it is None and the
    line is for PowerShell."""
    if system.WINDOWS:
        return None, "[Environment]::SetEnvironmentVariable('Path', [Environment]::GetEnvironmentVariable('Path', 'User') + \";$HOME\\.local\\bin\", 'User')"
    home, shell = Path.home(), Path(os.environ.get("SHELL", "")).name
    line = 'export PATH="$HOME/.local/bin:$PATH"'
    if shell == "zsh":
        return Path(os.environ.get("ZDOTDIR") or home) / ".zshrc", line
    if shell == "fish":
        return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "fish" / "config.fish", 'fish_add_path "$HOME/.local/bin"'
    if shell == "bash" and system.NAME == "linux":
        return home / ".bashrc", line
    if shell == "bash":        # a new .bash_profile would stop bash from reading the .profile that is there
        return next((home / f for f in (".bash_profile", ".bash_login", ".profile") if (home / f).exists()), home / ".bash_profile"), line
    return home / ".profile", line


def users_path(add: Path | None = None) -> str:
    """Windows only: the user's own PATH, with `add` put at its end."""
    import ctypes
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | (winreg.KEY_SET_VALUE if add else 0)) as k:
        try:
            old, kind = winreg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            old, kind = "", winreg.REG_EXPAND_SZ
        if add:
            winreg.SetValueEx(k, "Path", 0, kind, ";".join([*filter(None, old.split(";")), str(add)]))
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 5000, None)     # tell what runs already
    return old


def offer_path() -> None:
    """When the programs' folder isn't on PATH: the line to add, and where. It is added only on a person's yes at a terminal."""
    if on_path(os.environ.get("PATH", "")):
        return
    file, line = path_line()
    if system.WINDOWS:
        there = on_path(users_path())
    else:
        there = file.is_file() and line in T.read(file, errors="replace").splitlines()
    where = file or "your user's PATH"
    if there:
        return print(f"\n{bin_dir()} is in {where} already: open a new terminal, and `weave` and `loom` are found")
    how = f"add this line to {file}" if file else "run this line in PowerShell, which adds it to your user's PATH"
    print(f"\n{bin_dir()} isn't on your PATH, so a terminal doesn't find the commands there yet. To fix that, {how}:\n  {line}")
    import creel
    import names
    if not creel.is_person() or not names.clear_yes("Add it now?"):
        return
    if file:
        file.parent.mkdir(parents=True, exist_ok=True)
        T.append(file, line)
    else:
        users_path(bin_dir())
    print(f"Added to {where}. Open a new terminal to use it")


# ---------------------------------------------------------------- this computer

def busy() -> str:
    """The project whose Unattended run is going on: weave doesn't change under it."""
    import loom as L
    root = L.treadle.claimed().get("root") or ""
    if not root or not (Path(root) / ".orchestrator" / "config.toml").exists():
        return ""
    try:
        return root if L.U.active(L.Loom(root=Path(root))) else ""
    except Exception:             # it can't be read, so it can't be said to be over
        return root


def refuse_if_busy(what: str) -> None:
    if root := busy():
        raise InstallError(f"an autorun goes on in {root}, so weave isn't {what} now. Wait until it is done, or end it there with `weave autorun stop`")
    import helper
    if what_for := helper.at_work():
        raise InstallError(f"this computer's Helper has {what_for} for your main computer, so weave isn't {what} now. Wait until it is done, or turn it off with `weave computers this off`")


def missing() -> list[str]:
    """What weave needs and doesn't find, each with how to get it."""
    try:
        system.shell("true")          # on Windows, Git's own sh
    except FileNotFoundError:
        found = False
    else:
        found = bool(shutil.which("git"))
    if found:
        return []
    return ["Git is missing. " + {
        "windows": "Get Git for Windows (https://git-scm.com/download/win) and open a new terminal afterwards. If it is installed already, its folder isn't on your PATH",
        "mac": "Get it with: xcode-select --install",
        "linux": "Get it with your system's package manager, on Ubuntu or Debian: sudo apt install git"}[system.NAME]]


def loom_line(*args: str) -> str:
    return system.join([system.python(), str(app() / "skills" / "weave" / "scripts" / "loom.py"), *args])


def swap(new: Path) -> None:
    """Put the finished copy in place. At any moment, a whole one is there or beside it."""
    old = base() / "app.old"
    if os.path.lexists(old):
        system.rmtree(old)
    try:
        if app().exists():
            os.rename(app(), old)
        try:
            os.rename(new, app())
        except OSError:
            if old.exists():
                os.rename(old, app())
            raise
    except OSError as exc:
        raise InstallError(f"{app()} can't be replaced now: {exc}. Close what has it open (a terminal in that folder, a running loom) and "
                           "run this again. The version that was there still works") from exc
    if old.exists():
        with contextlib.suppress(OSError):
            system.rmtree(old)


def install(source: Path, only: list[str], dests: list[Path], again: bool = False) -> list[str]:
    """Copy `source` to ~/.weave/app and link to it. `again`: an update, so the links stay where they are."""
    refuse_if_busy("replaced")
    if wrong := [s for s in only if not (source / "skills" / s).is_dir()]:
        raise InstallError(f"no skill '{wrong[0]}'; there are {', '.join(SKILLS)}")
    was, there = record(), [s for s in SKILLS if (source / "skills" / s).is_dir()]
    links: dict[str, list[str]] = dict(was.get("links", {}))
    all_in = set(was.get("all", []))
    if not again:
        for d in map(str, dests or default_dests()):
            if only and d not in all_in:
                links[d] = sorted({*links.get(d, []), *only})
            elif not only:
                all_in.add(d)
    links |= {d: there for d in all_in}
    new = base() / "app.new"
    if os.path.lexists(new):
        system.rmtree(new)
    base().mkdir(parents=True, exist_ok=True)
    others = {x for name, parts in PARTS.items() for x in parts} - set(PARTS[system.NAME])
    shutil.copytree(source / "skills", new / "skills", ignore=lambda d, names: [n for n in names if n == "__pycache__" or n in others])
    if (source / "LICENSE").is_file():
        shutil.copy(source / "LICENSE", new / "LICENSE")
    clones = sorted({str(t.parents[1]) for d, names in links.items() for s in names if not again and (t := target(Path(d) / s)) and is_weave(t) and not system.inside(t, app())})
    T.write(new / RECORD, json.dumps({"version": version(source), "system": system.NAME, "all": sorted(all_in), "links": links}, indent=1) + "\n")
    swap(new)
    said = place_links(app(), links, again)
    said += [f"removed {p}" for p in take_links(links, links)]
    said += place_programs(app(), again)
    before = f" (was {was['version']})" if was.get("version") not in (None, version(app())) else ""
    said.insert(0, f"weave {version(app())}{before} for {'Linux (WSL)' if system.is_wsl() else system.TITLE}, {size(app())}, in {app()}")
    said += [f"The skills no longer link to {c}. Delete that folder yourself if you don't work on weave there" for c in clones]
    return said


# ---------------------------------------------------------------- loom update, loom uninstall

def asset() -> str:
    return f"weave-{system.NAME}.zip"


def download(to: Path) -> Path:
    """The newest release for this system, with the user's own GitHub sign-in, or without one."""
    out, why = to / asset(), ""
    if gh := shutil.which("gh"):
        r = subprocess.run([gh, "release", "download", "--repo", REPO, "--pattern", asset(), "--dir", str(to)], capture_output=True, **T.TEXT,
                           stdin=subprocess.DEVNULL, timeout=600)
        if r.returncode == 0 and out.is_file():
            return out
        why = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
        why = f"gh says: {why[0]}"
    try:
        with urllib.request.urlopen(f"https://github.com/{REPO}/releases/latest/download/{asset()}", timeout=60) as r:
            out.write_bytes(r.read())
        return out
    except (OSError, urllib.error.URLError) as exc:
        raise InstallError("the newest release can't be downloaded: " + (why or f"{exc}. Look at your internet connection, then try again")) from exc


def unpack(file: Path, to: Path) -> Path:
    try:
        with zipfile.ZipFile(file) as z:
            z.extractall(to)
    except (OSError, zipfile.BadZipFile) as exc:
        raise InstallError(f"{file} isn't a weave release: {exc}") from exc
    if not (to / "skills/weave/scripts/install.py").is_file():
        raise InstallError(f"{file} isn't a weave release: it has no skills/weave/scripts/install.py")
    return to


def update(file: str) -> None:
    """`loom update`: only when the user runs it. The new version puts itself in place."""
    if not record():
        at = here()
        raise InstallError(f"this weave runs from a clone, {at}: `git pull` there updates it. To move to an installed copy, run the install command in weave's README")
    refuse_if_busy("updated")
    if not system.inside(here(), app()):
        raise InstallError(f"this weave runs from a clone, {here()}: `git pull` there updates it. There is an installed copy too; to update that one: {loom_line('update')}")
    with tempfile.TemporaryDirectory(prefix="weave-") as d:
        top = unpack(Path(file).expanduser() if file else download(Path(d)), Path(d) / "new")
        now, new = record()["version"], version(top)
        if not file and not newer(new, now):
            return print(f"weave {now} is the newest release" + (f" ({new} is the newest one published)" if new != now else ""))
        r = subprocess.run([sys.executable, "-B", str(top / "skills/weave/scripts/install.py"), "--again"], cwd=Path.home())
        if r.returncode:
            raise InstallError("the update didn't go through; the reason is above")


def backups_stay() -> str:
    """What `uninstall` says about the backups this computer made, which it never touches. '' when it made none."""
    try:
        places = T.load_json(base() / "backup" / "places.json")
    except T.BAD_FILE:
        return ""
    return f"Backups of your projects stay where they are, in {', '.join(map(str, places))}." if isinstance(places, list) and places else ""


def uninstall(go: bool) -> None:
    """`loom uninstall`: what it would remove, or with --go remove it."""
    was = record()
    if not was:
        raise InstallError(f"there is no installed copy of weave here: this one runs from a clone, {here()}. Delete the links in your skills folders, "
                           f"`weave` and `loom` in {bin_dir()}, then the clone")
    dests = [*was["links"], *map(str, default_dests())]
    links = sorted({str(p) for x in dests if Path(x).is_dir() for p in Path(x).iterdir() if (t := target(p)) and system.inside(t, app())})
    programs = programs_into_copy()
    state = [base() / x for x in STATE if os.path.lexists(base() / x)]
    rest = sorted(p.name for p in base().iterdir() if p.name not in {*STATE, "app", "app.new", "app.old"})
    stays = f"{base()} stays, with work other computers sent here: {', '.join(rest)}" if rest else ""
    import blocks
    import hidden
    import phone
    held = [d for d in hidden.projects() if d.get("put")]
    backups = backups_stay()
    if not go:
        print("\n".join(["this removes weave from this computer:", f"  {app()} (weave {was['version']})", *(f"  {x}" for x in [*links, *programs]),
                         *(f"  {p}" + (", with the token of your Telegram bot" if p.name == "phone" else "") for p in state), *(f"  the timer {system.timer_name(w)}" for w in TIMERS if system.timer_there(w)),
                         *(f"  weave's settings in {d['root']}, so agents can read its secrets again" for d in held),
                         "Your projects keep their .orchestrator/ folders.", *filter(None, [backups, stays]),
                         f"To do it, run it yourself: {loom_line('update', '--remove', '--go')}"]))
        return
    refuse_if_busy("removed")
    for which in TIMERS:
        if system.timer_there(which):
            system.timer_remove(which)
            if system.timer_there(which):
                raise InstallError(f"the timer {system.timer_name(which)} can't be removed, so nothing was")
    for d in held:
        blocks.take(d)
    os.chdir(Path.home())          # no folder that anything is in can be removed on Windows
    kept = [x for x in [phone.leave()] if x]
    take_links(dests)
    for p in programs:            # by now the timers are gone, so one that stays doesn't stop the rest
        try:
            p.unlink()
        except OSError as exc:
            kept.append(f"{p} couldn't be removed ({exc.strerror or exc}). Delete it yourself")
    for p in [base() / "app.new", base() / "app.old", app(), *state]:
        if p.is_dir():
            system.rmtree(p)
        elif os.path.lexists(p):
            p.unlink()
    if not rest:
        base().rmdir()
    print("weave is removed from this computer. Your projects keep their .orchestrator/ folders." + "".join(f"\n{x}" for x in [*kept, *filter(None, [backups, stays])]))


def main(argv: list[str] | None = None) -> int:
    T.std()
    ap = argparse.ArgumentParser(prog="install", description="Install weave for this computer.")
    ap.add_argument("dests", nargs="*", metavar="SKILLS-FOLDER", help="only these folders (default: every agent's that is here)")
    ap.add_argument("--only", action="append", default=[], metavar="SKILL", help="only this skill, such as unravel")
    ap.add_argument("--clone", action="store_true", help="link to this checkout instead of copying it")
    ap.add_argument("--again", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    dests = [Path(os.path.abspath(os.path.expanduser(d))) for d in a.dests]
    try:
        if a.clone:
            if wrong := [s for s in a.only if not (here() / "skills" / s).is_dir()]:
                raise InstallError(f"no skill '{wrong[0]}' in {here() / 'skills'}")
            said = [f"weave {version(here())} for {system.TITLE}, linked to {here()}",
                    *place_links(here(), {str(d): a.only or list(SKILLS) for d in dests or default_dests()}), *place_programs(here())]
        else:
            said = install(here(), a.only, dests, a.again)
    except (InstallError, *T.BAD_FILE) as exc:
        print(f"install: {T.explain(exc) if isinstance(exc, T.BAD_FILE) else exc}", file=sys.stderr)
        return 1
    print("\n".join(said))
    try:
        if any(leads(p) for name in PROGRAMS for p in program_files(name)):      # without one, PATH gains nothing
            offer_path()
    except T.BAD_FILE as exc:
        print(f"install: PATH wasn't changed: {T.explain(exc)}", file=sys.stderr)
    if not a.again:
        print(f"\n{CALLS}")
        if not a.clone:
            name = next((n for n in PROGRAMS if (at := shutil.which(n)) and ours(at)), "")
            update_, remove = (f"{name} update", f"{name} update --remove") if name else (loom_line("update"), loom_line("update", "--remove"))
            print(f"\nTo update:  {update_}\nTo remove:  {remove}")
    for x in missing():               # last, where it is seen
        print(f"\n{x}. weave is in place, but needs Git to work, and doesn't install it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
