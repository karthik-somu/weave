"""What makes the tests quick without testing less: compiled files kept for one run, and starting repos copied from a
template instead of made again for every test. Nothing here is shared between two running tests except to read."""
from __future__ import annotations

import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "weave" / "scripts"))
import system  # noqa: E402

RUN_LOOM = Path(__file__).resolve().parent / "run_loom.py"
_tmp: Path | None = None


def scratch() -> Path:
    """A folder for this process, removed when it ends."""
    global _tmp
    if _tmp is None:
        _tmp = Path(tempfile.mkdtemp(prefix="weave-tests-"))
        atexit.register(system.rmtree, _tmp, True)     # git's files are read-only, which Windows doesn't remove as they are
    return _tmp


def keep_compiled() -> None:
    """Every python3 a test starts reuses compiled files, kept outside the repo (tests/parallel.py shares one folder)."""
    os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
    os.environ.setdefault("PYTHONPYCACHEPREFIX", str(scratch() / "pycache"))


def no_background_git() -> None:
    """git tidies a repo in a detached process after a commit or fetch, so files in it could change while a test looks."""
    n = int(os.environ.get("GIT_CONFIG_COUNT", 0))
    for i, (k, v) in enumerate((("maintenance.auto", "false"), ("gc.auto", "0")), n):
        os.environ.update({f"GIT_CONFIG_KEY_{i}": k, f"GIT_CONFIG_VALUE_{i}": v})
    os.environ["GIT_CONFIG_COUNT"] = str(n + 2)


def no_agent_above() -> None:
    """The tests give the same result whoever runs them. A test that needs what a coding agent or T3 Code sets, sets it."""
    for k in [k for k in os.environ if k.startswith(("CLAUDECODE", "CLAUDE_CODE_", "T3CODE_"))]:
        del os.environ[k]


def t3_in_auto() -> None:
    """T3 Code's own settings, as weave asks for them. Never the ones of whoever runs the tests."""
    f = scratch() / "t3" / "userdata" / "settings.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text('{"defaultRuntimeMode": "auto"}')
    os.environ["T3CODE_HOME"] = str(f.parent.parent)


no_agent_above()
t3_in_auto()


def own_home() -> None:
    """An empty home folder for this process. A test that forgets to give one never touches that of whoever runs the tests."""
    d = scratch() / "home"
    d.mkdir(exist_ok=True)
    os.environ.update(home(d))
TRIED = "## Findings\n\nnone\n\n## Tried to break it\n\n- sent it twice \u2192 one record\n"      # a breaking review that found nothing


def sh(cmd: str, cwd: Path) -> str:
    """A line of shell in a test: `sh` on every system, as loom runs a project's commands."""
    r = subprocess.run(system.shell(cmd), cwd=cwd, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise AssertionError(f"{cmd!r} failed in {cwd} ({r.returncode}):\n{r.stdout}{r.stderr}")
    return r.stdout


SYSTEM_DIRS = [str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32")] if system.WINDOWS else ["/usr/bin", "/bin"]


def path_of(*dirs) -> str:
    return os.pathsep.join(map(str, dirs))


def bin_of(env: dict) -> Path:
    """The folder of a test's own programs: the first in its PATH."""
    return Path(env["PATH"].split(os.pathsep)[0])


def home(d: Path | str) -> dict:
    """The environment that makes `d` the home folder."""
    return {"HOME": str(d), **({"USERPROFILE": str(d)} if system.WINDOWS else {})}


def roomy(d: Path | str) -> None:
    """Room for six Sessions in this home folder, so that the tests start the same number on every computer, a small one too."""
    p = Path(d) / ".weave" / "limits.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"sessions": 6}', encoding="utf-8")


own_home()
roomy(os.environ["HOME"])


def link(p: Path, target: Path | str) -> None:
    """A symbolic link. Windows lets only some accounts make one, and a test that needs it is skipped for the others."""
    try:
        p.symlink_to(target)
    except OSError as exc:
        if getattr(exc, "winerror", 0) != 1314:
            raise
        raise unittest.SkipTest("this Windows account may not make symbolic links") from None


def slash(x) -> str:
    """A path as briefs and Git's sh name it."""
    return str(x).replace("\\", "/")


def shell_path(*dirs) -> str:
    """PATH as a line of shell names it: `/c/…` in Git's sh, where `:` parts the folders too."""
    return ":".join(re.sub(r"^([A-Za-z]):", lambda m: "/" + m[1].lower(), slash(d)) for d in dirs)


def told_by_sh(d: Path) -> str:
    """A folder as `pwd` and `$HOME` give it in `sh`. In Git's the folder for temporary files, where the tests are, can be `/tmp`."""
    return sh(f"cygpath -u {system.quote(d)}", Path(d).anchor).strip() if system.WINDOWS else str(d)


def in_sh(d: Path) -> str:
    """A pattern for a folder as any program of Git's sh may tell it: which one they call `/tmp` is settled by the first that runs."""
    names = {told_by_sh(d), shell_path(d) if system.WINDOWS else str(d)}
    if system.WINDOWS:                  # a test's own folder for temporary files is two below the one of the whole run
        here = Path(tempfile.gettempdir()).resolve()
        names |= {"/tmp/" + slash(Path(d).resolve().relative_to(t)) for t in (here, *here.parents[:2]) if Path(d).resolve().is_relative_to(t)}
    return "(?:" + "|".join(map(re.escape, sorted(names))) + ")"


def fake_bin(d: Path, name: str, body: str = "exit 0") -> Path:
    """A stand-in for a program: a few lines of shell. On Windows a small .exe runs them, since a real program is one too."""
    for n in [name] + (["orca-ide"] if name == "orca" else []):   # on Linux loom runs only `orca-ide`
        p = d / n
        # Git's sh makes a Windows path of an argument such as `/usage` for the Windows program it starts
        p.write_text(f"#!/bin/sh\n{'export MSYS_NO_PATHCONV=1' if system.WINDOWS else ''}\n{body}\n", encoding="utf-8", newline="\n")
        p.chmod(0o755)
        if system.WINDOWS:
            launcher(d / f"{n}.exe", [system.shell("")[0], str(p)])
    return d / (f"{name}.EXE" if system.WINDOWS else name)


def folder_link(p: Path, target: Path) -> None:
    """A link to a folder: on Windows a junction, which any account may make."""
    if system.WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(target), str(p))
    else:
        p.symlink_to(target)


def git_ssh(d: Path) -> dict:
    """The environment in which git takes the stand-in `ssh` in `d`: Git for Windows brings one, and looks there first."""
    return {"GIT_SSH_COMMAND": system.quote(d / "ssh.exe") + " -o BatchMode=yes"} if system.WINDOWS else {}


def launcher(exe: Path, argv: list[str]) -> None:
    """An .exe for Windows that starts `argv`, with its own arguments behind: pip brings the program, as for any script."""
    from importlib.util import find_spec
    stub = Path(find_spec("pip").origin).parent / "_vendor" / "distlib" / "t64.exe"
    part = exe.with_suffix(".zip")
    with zipfile.ZipFile(part, "w") as z:
        z.writestr("__main__.py", f"import subprocess, sys\nsys.exit(subprocess.run({argv!r} + sys.argv[1:]).returncode)\n")
    exe.write_bytes(stub.read_bytes() + f'#!"{sys.executable}" -S -E\n'.encode() + part.read_bytes())
    part.unlink()


def isolated_path(base: Path) -> dict:
    """PATH with only git, python3 and the system tools, so no installed Harness, Host or docker leaks into a test."""
    b = base / "bin"
    b.mkdir(exist_ok=True)
    if system.WINDOWS:      # python3 comes from system.tools(), as for a user whose Windows has none by that name
        # Git's `cmd`, as its installer puts it on PATH. The git.exe that Git Bash finds needs the rest of Git on PATH to start its `sh`
        return {"PATH": path_of(b, Path(system.shell("")[0]).parents[1] / "cmd", *SYSTEM_DIRS)}
    for name, target in (("git", shutil.which("git")), ("python3", sys.executable)):
        if target and not (b / name).exists():
            (b / name).symlink_to(target)
    if not any(Path(d, "docker").exists() for d in SYSTEM_DIRS):
        return {"PATH": path_of(b, *SYSTEM_DIRS)}
    tools = scratch() / "system-bin"   # CI runners have a real docker in /usr/bin: the same tools, without it
    if not tools.exists():   # about 1,500 links, so once per process; tests only read it
        tools.mkdir()
        for d in SYSTEM_DIRS:
            for f in Path(d).iterdir():
                if f.name != "docker" and not (tools / f.name).is_symlink():
                    (tools / f.name).symlink_to(f)
    return {"PATH": path_of(b, tools)}


def copy_of(dest: Path, make: Callable[[Path], None], kind: str = "") -> None:
    """`make` builds a folder once per process; `dest` becomes a copy of it, modification times included. The template
    has the same name as `dest`, since `loom warp` writes that name into its config; `kind` tells two such templates apart."""
    home = scratch() / f"made-{dest.name}{kind}"
    if not home.exists():
        part = scratch() / f"part-{dest.name}{kind}"
        if part.exists():
            system.rmtree(part)
        (part / dest.name).mkdir(parents=True)
        make(part / dest.name)
        part.rename(home)
    shutil.copytree(home / dest.name, dest, symlinks=True)


def one_record(hub: Path, **repos: str) -> None:
    """Make a warped repo a Hub as weave made them before v0.27 (ADR-0011): one record for every repo. Run `warp` after."""
    cfg = hub / ".orchestrator" / "config.toml"
    line = "repos = { " + ", ".join(f'"{n}" = "{f}"' for n, f in repos.items()) + " }"
    cfg.write_text(cfg.read_text().rstrip() + "\n\n# this repo is a hub: child repos (name = folder inside it) keep no weave files (ADR-0011)\n"
                   "[workspace]\n" + line + "\n")


def utf8_files() -> None:
    """On Windows a test's own read_text and write_text mean UTF-8 with `\\n` too. loom's modules always say what they mean
    (test_system.py), and a loom that a test starts isn't touched by this."""
    def read_text(self, encoding=None, errors=None, **kw):
        with open(self, encoding=encoding or "utf-8", errors=errors, **kw) as fh:
            return fh.read()

    def write_text(self, data, encoding=None, errors=None, newline=None):
        with open(self, "w", encoding=encoding or "utf-8", errors=errors, newline="\n" if newline is None else newline) as fh:
            return fh.write(data)
    Path.read_text, Path.write_text = read_text, write_text


def patient_cleanup() -> None:
    """Windows removes no file that a program has open, and a Session's helper ends a moment after the Session does."""
    def cleanup(self):
        self._finalizer.detach()
        end = time.time() + 30
        while os.path.exists(self.name):
            try:
                system.rmtree(self.name)
            except OSError:
                if time.time() > end:
                    raise
                time.sleep(0.2)
    tempfile.TemporaryDirectory.cleanup = cleanup


keep_compiled()
no_background_git()
if system.WINDOWS:
    utf8_files()
    patient_cleanup()
