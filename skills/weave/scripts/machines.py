"""machines: other computers, and where a Ticket runs (v0.21, ADR-0023). One is reached through herdr, as here, or worked by
its Helper (v0.31, ADR-0043), which `outpost.py` talks to: such a Machine has `helper` set, and nothing below calls it.

Standard library only; loom imports this. The main machine keeps all weave state and every gate; a worker holds
a bare clone, a worktree and one note file. loom only reads `hc machine ls`: it never adds, logs in to or
updates a Machine. `place` is pure (no hc, no git).

What loom assumes about hc's output sits in one small function each, so a wrong guess is easy to correct:
`parse_lines`, `error_kind`, `parse_exec`, `parse_address`, `session_state`, `git_url`. The shapes come from
`hc schema` (0.1.23); docs/proposals/machines-trial.md lists what only a real second computer can confirm.

A Windows worker (v0.26, ADR-0033) differs in three places, all here: `argv_there` runs every program through Git for
Windows' `sh.exe`, paths are written `C:/…`, and `send_commits` / `take_commits` carry git bundles through hc.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import tarfile
import tempfile
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Callable

import harness as H
import system
import textio as T

MAIN = "main"
WORKERS = "workers"
SCREEN, LOOK, WINDOWS = "computer-use", "you-look", "windows"
MAIN_CAP = WORKER_CAP = 2
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
HC_TIMEOUT = 20          # seconds for a question to hc, over the network
EXEC_MAX = 600           # `hc exec --timeout` takes at most this
GIT_TIMEOUT = 600        # a first push sends the whole repo
OUTPUT_MAX = 8_000_000   # `hc exec` keeps the first 8 MB
PART = 3_000_000         # bytes per `hc exec` when commits go through herdr: a size tried on a real PC, both ways
HOME_DIR = ".weave"      # on a worker, under its home
GIT_SH = "C:/Program Files/Git/bin/sh.exe"   # where Git for Windows puts it by default
GET_GIT = "https://git-scm.com/download/win"


class MachineError(Exception):
    """A Machine didn't do what loom asked. `lost`: it couldn't be reached, so nothing is known about it.
    `late`: the command was reached and ran out of time."""

    def __init__(self, msg: str, lost: bool = False, late: bool = False):
        super().__init__(msg)
        self.lost, self.late = lost, late


@dataclass
class Machine:
    name: str
    hc: str = ""                # its name in `hc machine ls`; "" for the main machine
    labels: set[str] = field(default_factory=set)
    cap: int = WORKER_CAP
    copy: list[str] = field(default_factory=list)
    harnesses: list[str] = field(default_factory=list)
    tables: dict[str, dict] = field(default_factory=dict)   # [machine.<m>.harness.<h>]: only what differs
    ssh: str = ""               # yours, only if `hc machine ls` doesn't give the SSH target
    os: str = ""                # "windows", written by `loom frame`; "" for a Mac or Linux
    sh: str = ""                # on Windows: Git's sh.exe
    helper: bool = False        # weave runs there too and does the work itself (ADR-0043)
    post: object = None         # the main computer's side of that: an outpost.Outpost, set by `Loom.machines`
    cap_set: bool = False       # True when config.toml explicitly set `cap` for this Machine

    @property
    def main(self) -> bool:
        return self.name == MAIN

    @property
    def windows(self) -> bool:
        return self.os == WINDOWS


def load(cfg: dict) -> dict[str, Machine]:
    """The Machines in config.toml, main first; {} with no [machine.*] table, and then nothing here runs."""
    tables = cfg.get("machine")
    if not isinstance(tables, dict) or not any(isinstance(t, dict) for t in tables.values()):
        return {}
    out = {MAIN: Machine(MAIN, cap=MAIN_CAP)}
    for name, t in tables.items():
        if not isinstance(t, dict):
            continue
        main = name == MAIN
        cap = t.get("cap")
        has_cap = isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0
        is_helper = not main and t.get("helper") is True
        out[name] = Machine(
            name=name, hc="" if main else str(t.get("hc") or name), labels={str(x) for x in t.get("labels") or []},
            cap=cap if has_cap else (MAIN_CAP if main else 1 if is_helper else WORKER_CAP),
            copy=[str(x) for x in t.get("copy") or []], harnesses=[H.canon(x) for x in t.get("harnesses") or []],
            tables={H.canon(k): v for k, v in (t.get("harness") or {}).items() if isinstance(v, dict)},
            ssh=str(t.get("ssh") or ""), helper=is_helper, os="" if main else str(t.get("os") or "").strip().lower(), sh=str(t.get("sh") or ""),
            cap_set=has_cap)
        if out[name].windows:
            out[name].labels.add(WINDOWS)
    return out


def profiles(m: Machine, cfg: dict) -> dict[str, H.Profile]:
    """A worker's Harness profiles: the main machine's, with this Machine's differences on top."""
    base = {H.canon(k): v for k, v in H.tables(cfg).items() if isinstance(v, dict)}
    names = list(dict.fromkeys([*m.harnesses, *m.tables]))
    out = {n: {**(base.get(n) or {"models": H.KNOWN.get(n, {}).get("models", {})}), **m.tables.get(n, {})} for n in names}
    return {n: p for n, p in H.profiles({"harness": out}).items() if m.helper or H.host_id("herdr", p)} if out else {}


# ---------------------------------------------------------------- asking hc

@dataclass
class Line:
    state: str        # connected | connecting | needs_login | unreachable, in hc's own words
    ssh: str = ""     # what `ssh` takes; "" when hc reaches it with --via
    via: bool = False
    why: str = ""


def parse_lines(text: str) -> dict[str, Line]:
    """`hc machine ls --json` → name: Line. From hc's schema (MachineView): `name`, `state`, `target` (an SSH target,
    or with `via: true` a command), `why`."""
    try:
        rows = json.loads(text).get("machines") or []
    except (ValueError, AttributeError):
        return {}
    out = {}
    for x in rows:
        if isinstance(x, dict) and x.get("name"):
            via = bool(x.get("via"))
            out[str(x["name"])] = Line(str(x.get("state") or "unknown"), "" if via else str(x.get("target") or ""),
                                       via, str(x.get("why") or ""))
    return out


def error_kind(out: str) -> str:
    """hc's own error (`{"error": {"kind": …}}`, on stderr) → its kind, else ''."""
    for line in (out or "").splitlines():
        try:
            return str(json.loads(line)["error"]["kind"])
        except (ValueError, KeyError, TypeError):
            continue
    return ""


def error_text(out: str) -> str:
    for line in (out or "").splitlines():
        try:
            return str(json.loads(line)["error"]["message"])[:200]
        except (ValueError, KeyError, TypeError):
            continue
    return (out or "").strip()[-200:]


def hc(*args: str, stdin: bytes | None = None, timeout: float = HC_TIMEOUT) -> subprocess.CompletedProcess:
    exe = H.host_bin("herdr")
    if not exe:
        raise MachineError("herdr's `hc` is not installed here", lost=True)
    try:
        return subprocess.run([exe, *args], input=stdin, stdin=subprocess.DEVNULL if stdin is None else None,
                              capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MachineError(f"hc {args[0]} didn't answer", lost=True) from exc


def lines() -> dict[str, Line] | None:
    """Every Machine hc knows, with its line now; None when herdr isn't running (loom never starts it)."""
    if not H.host_running("herdr"):
        return None
    try:
        r = hc("machine", "ls", "--json")
    except MachineError:
        return None
    return parse_lines(r.stdout.decode(errors="replace")) if r.returncode == 0 else None


def offline(m: Machine, ls: dict[str, Line] | None) -> str:
    """Why this Machine can't be reached now, in one sentence; '' when it is connected."""
    if m.main:
        return ""
    return m.post.down() if m.helper else line_down(m, ls)


def line_down(m: Machine, ls: dict[str, Line] | None) -> str:
    """`offline` for herdr's line alone."""
    if ls is None:
        return f"{m.name} can't be reached: herdr isn't running on this machine"
    ln = ls.get(m.hc)
    if not ln:
        return f"{m.name} isn't in `hc machine ls` (you add it: `hc machine add <ssh target> --name {m.hc}`)"
    if ln.state == "connected":
        return ""
    if ln.state == "needs_login":
        return f"{m.name} needs a login (`hc machine login {m.hc}`)"
    return f"{m.name} is {ln.state}" + (f" ({ln.why[:120]})" if ln.why else "")


def ssh_target(m: Machine, ls: dict[str, Line] | None) -> str:
    """The SSH target git uses: yours in config.toml, else hc's. '' when there is none (a --via Machine)."""
    t = m.ssh or ((ls or {}).get(m.hc) or Line("")).ssh
    return t if re.fullmatch(r"[A-Za-z0-9_][^\s/'\"]*", t) else ""


@dataclass
class Ran:
    code: int
    out: bytes
    err: str

    @property
    def text(self) -> str:
        return self.out.decode(errors="replace")


def parse_exec(r: subprocess.CompletedProcess, what: str) -> Ran:
    """`hc exec --json` → the program's exit code and exact output (base64 in ExecResult); hc's own failure raises."""
    try:
        d = json.loads(r.stdout)
        if "stdout" in d:
            if d.get("timed_out"):
                raise MachineError(f"`{what}` ran out of time", late=True)
            if d.get("truncated"):
                raise MachineError(f"`{what}` wrote more than hc keeps")
            code = d.get("code")
            return Ran(-1 if code is None else int(code), base64.b64decode(d["stdout"]),
                       base64.b64decode(d.get("stderr") or "").decode(errors="replace"))
    except (ValueError, TypeError, binascii.Error):
        pass
    said = r.stderr.decode(errors="replace") + "\n" + r.stdout.decode(errors="replace")
    raise MachineError(f"hc couldn't run `{what}`: {error_text(said) or f'exit {r.returncode}'}",
                       lost=error_kind(said) not in {"spawn_failed", "invalid_params", "needs_update"})


def argv_there(m: Machine, argv: tuple[str, ...]) -> list[str]:
    """The command hc starts. On Windows it goes through Git's sh.exe, which has git and the Unix tools on its PATH.
    That program re-reads its command line and drops quotes, so the real command travels as base64."""
    if not m.windows:
        return list(argv)
    return [m.sh or GIT_SH, "-c", 'eval "$(printf %s "$0" | base64 -d)"', base64.b64encode(shlex.join(argv).encode()).decode()]


def exec_(m: Machine, *argv: str, cwd: str = "", env: dict | None = None, stdin: bytes | None = None,
          timeout: float = 60) -> Ran:
    """A short command on a worker, with its exact output (no terminal)."""
    t = max(1, min(int(timeout), EXEC_MAX))
    cmd = ["exec", "--json", "--on", m.hc, "--timeout", str(t), *(["--cwd", cwd] if cwd else []),
           *[x for k, v in (env or {}).items() for x in ("--env", f"{k}={v}")], *(["-i"] if stdin is not None else []),
           "--", *argv_there(m, argv)]
    return parse_exec(hc(*cmd, stdin=stdin, timeout=t + HC_TIMEOUT), shlex.join(argv)[:120])


def must(m: Machine, *argv: str, **kw) -> str:
    r = exec_(m, *argv, **kw)
    if r.code != 0:
        raise MachineError(f"`{shlex.join(argv)[:120]}` failed on {m.name} ({r.code}): {(r.err or r.text).strip()[-400:]}")
    return r.text.rstrip()   # only the end: `git status --porcelain` lines start with a space


def read_text(m: Machine, path: str) -> str | None:
    """A text file on a worker, or None when it isn't there."""
    r = hc("file", "read", "--json", "--on", m.hc, path)
    if r.returncode == 0:
        try:
            return str(json.loads(r.stdout)["text"])
        except (ValueError, KeyError, TypeError) as exc:
            raise MachineError("`hc file read` answered something loom can't read") from exc
    said = r.stderr.decode(errors="replace") + "\n" + r.stdout.decode(errors="replace")
    kind = error_kind(said)
    if kind == "not_found":
        return None
    raise MachineError(f"can't read {path} on {m.name}: {error_text(said)}", lost=kind not in {"not_text", "io"})


def read_bytes(m: Machine, path: str) -> bytes:
    """Any file: `hc file read` takes only text, so images come through `hc exec cat`, as hc's own hint says."""
    r = exec_(m, "cat", path)
    if r.code != 0:
        raise MachineError(f"can't read {path} on {m.name}: {r.err.strip()[-160:]}")
    return r.out


def write_file(m: Machine, path: str, data: bytes) -> None:
    r = hc("file", "write", "--json", "--on", m.hc, path, stdin=data, timeout=60)
    if r.returncode != 0:
        raise MachineError(f"can't write {path} on {m.name}: {error_text(r.stderr.decode(errors='replace'))}")


def unpack(m: Machine, folder: str, files: dict[str, bytes]) -> None:
    """Put several files under `folder` in one call."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o600
            tar.addfile(info, io.BytesIO(data))
    if buf.tell() > OUTPUT_MAX:
        raise MachineError("the brief's files are over 8 MB")
    must(m, "sh", "-c", 'mkdir -p "$1" && tar -xf - -C "$1"', "sh", folder, stdin=buf.getvalue())


def parse_address(out: str, m: Machine) -> str:
    """`hc run --on m --json` → `m/t7`, the address every later call uses (a bare `t7` gets the Machine's name)."""
    a = H.json_find(out, "address")
    if not a:
        raise MachineError(f"`hc run` on {m.name} gave no terminal address")
    return a if "/" in a else f"{m.hc}/{a}"


def launch(m: Machine, argv: list[str], wt: str, name: str, brief: Path, log: Path) -> str:
    """Start the agent in a terminal on the worker, then let a detached helper wait for it and send the brief.
    Returns the terminal's address. The terminal outlives the connection."""
    if m.windows and argv[0] == "env":   # not on a PC's PATH; Git for Windows has it
        argv = [re.sub(r"/(usr/)?bin/sh\.exe$", "", m.sh or GIT_SH) + "/usr/bin/env.exe", *argv[1:]]
    r = hc("run", "--bg", "--json", "--on", m.hc, "--name", name, "--cwd", wt, "--outlive-parent", *argv, timeout=60)
    if r.returncode != 0:
        raise MachineError(f"`hc run` on {m.name} failed: {error_text(r.stderr.decode(errors='replace'))}")
    ref = parse_address(r.stdout.decode(errors="replace"), m)
    H.send_when_ready(ref, brief, log)
    return ref


def session_state(m: Machine, ref: str, ls: dict[str, Line] | None) -> tuple[str, str]:
    """As harness.session_state, plus `unreachable`: the worker can't be asked, so its Session may still be running.
    Only a Machine that is connected and says `not_found` counts as having ended it."""
    if (why := offline(m, ls)):
        return "unreachable", why
    if not ref:
        return "unknown", ""
    try:
        r = hc("get", ref, "--json")
    except MachineError as exc:
        return "unreachable", str(exc)
    if r.returncode != 0:
        said = r.stderr.decode(errors="replace") + "\n" + r.stdout.decode(errors="replace")
        if error_kind(said) == "not_found":
            return "ended", f"{m.name} no longer has its terminal"
        return "unreachable", f"{m.name} didn't answer ({error_text(said)})"
    try:
        d = json.loads(r.stdout)
        if d.get("exit_code") is None and d.get("state") not in ("live", "finished"):
            return "unreachable", f"{m.name} gave no state for its terminal"
        st, detail = H.herdr_state(d)
    except (ValueError, AttributeError, TypeError):
        return "unknown", ""
    if st == "stopped" and H.herdr_word(d) == "blocked":
        detail = f"waiting at its prompt on {m.name}: `hc attach {ref}`"
    return st, detail


def close(ref: str) -> str:
    """End a terminal loom started on a worker. '' when it is gone, else why not."""
    try:
        hc("kill", ref, "--json")
        r = hc("rm", ref, "--json")
    except MachineError as exc:
        return str(exc)
    said = r.stderr.decode(errors="replace")
    return "" if r.returncode == 0 or error_kind(said) == "not_found" else error_text(said) or f"exit {r.returncode}"


# ---------------------------------------------------------------- git: a bare clone per repo, over hc's SSH

def clone_name(repo: Path) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", repo.name).strip("-.") or "repo"
    return f"{safe}-{hashlib.sha1(str(repo.resolve()).encode()).hexdigest()[:8]}"


def clone_rel(repo: Path) -> str:
    return f"{HOME_DIR}/clones/{clone_name(repo)}"


def worktree_rel(repo: Path, name: str) -> str:
    return f"{HOME_DIR}/worktrees/{clone_name(repo)}/{name}"


def recognise(m: Machine) -> tuple[str, str]:
    """(os, sh) for a Machine, asked of it: ("", "") for a Mac or Linux, ("windows", sh.exe) for a PC with Git for
    Windows. Raises, saying what to install, for a PC without it. Changes nothing there."""
    plain = replace(m, os="")
    found = []
    try:
        if not re.match(r"MINGW|MSYS|CYGWIN", must(plain, "sh", "-c", "uname -s")):
            return "", ""
        no_sh = None
    except MachineError as exc:
        if exc.lost:
            raise
        no_sh = exc
    try:   # hc couldn't start `sh`: a PC, unless it can't start this either
        found = exec_(plain, "where.exe", "git").text.replace("\\", "/").split("\n")
    except MachineError as exc:
        if exc.lost or no_sh:
            raise (exc if exc.lost else no_sh) from None
    tries = [m.sh] + [f"{x[1]}/bin/sh.exe" for f in found if (x := re.match(r"(.+)/(?:cmd|bin|(?:mingw64|ucrt64|clangarm64)/bin)/git\.exe\s*$", f, re.I))]
    tries.append(GIT_SH)
    try:   # Git installed for one user only
        local = exec_(plain, "cmd.exe", "/c", "echo %LOCALAPPDATA%").text.strip().replace("\\", "/")
        tries += [f"{local}/Programs/Git/bin/sh.exe"] if re.match(r"[A-Za-z]:/", local) else []
    except MachineError as exc:
        if exc.lost:
            raise
    for sh in dict.fromkeys(x for x in tries if x):
        try:
            if exec_(replace(m, os=WINDOWS, sh=sh), "sh", "-c", "command -v git base64 cygpath sha256sum tar >/dev/null").code == 0:
                return WINDOWS, sh
        except MachineError as exc:
            if exc.lost:
                raise
    raise MachineError(f"{m.name} runs Windows and has no Git for Windows, which weave needs there for git and its Unix tools. "
                       f"Install it there yourself ({GET_GIT}), then run `weave computers {m.name}` again")


def home_of(m: Machine) -> str:
    if m.windows:   # `$HOME` is /c/Users/… there, which hc and Windows programs don't accept
        h = must(m, "sh", "-c", 'cygpath -m "$HOME"').strip()
        if not re.fullmatch(r"[A-Za-z]:/[^/].*", h):
            raise MachineError(f"{m.name} gave no usable home folder")
        return h.rstrip("/")
    h = must(m, "sh", "-c", 'printf %s "$HOME"')
    if not h.startswith("/") or h == "/":
        raise MachineError(f"{m.name} gave no usable home folder")
    return h.rstrip("/")


def git_url(target: str, rel: str) -> str:
    """The clone as git reaches it: `ssh://<target>/~/<path under its home>`. `user@host:2222` works as it is."""
    return f"ssh://{target}/~/{rel}"


def git_env(repo: Path) -> dict[str, str]:
    """git must never stop to ask for a password; your own SSH command, if you set one, is kept."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    own = env.get("GIT_SSH_COMMAND") or env.get("GIT_SSH") or subprocess.run(
        ["git", "config", "core.sshCommand"], cwd=repo, capture_output=True, **T.TEXT).stdout.strip()
    if not own:
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return env


def git_remote(repo: Path, m: Machine, *args: str) -> None:
    try:
        r = subprocess.run(["git", *args], cwd=repo, env=git_env(repo), stdin=subprocess.DEVNULL, capture_output=True,
                           **T.TEXT, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MachineError(f"git {args[0]} with {m.name} didn't finish", lost=True) from exc
    if r.returncode != 0:
        raise MachineError(f"git {args[0]} with {m.name} failed: {r.stderr.strip()[-300:]}", lost=r.returncode == 128)


# ---------------------------------------------------------------- git without SSH: bundles through hc (Windows, ADR-0033)

def git_here(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, **T.TEXT)


def refs_there(m: Machine, clone: str) -> dict[str, str]:
    out = must(m, "git", "for-each-ref", "--format=%(objectname) %(refname)", cwd=clone)
    return {ref: sha for sha, _, ref in (x.partition(" ") for x in out.splitlines())}


def has_here(repo: Path, sha: str) -> bool:
    """Is this commit here, with everything it needs?"""
    return git_here(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0 and \
        git_here(repo, "rev-list", "--objects", "--quiet", sha, "--not", "--all").returncode == 0


def shared(repo: Path, there: dict[str, str]) -> list[str]:
    """Commits both sides have, as `^<sha>` for git, so they aren't sent. Branches first and at most 100: a Windows
    command line is short, and leaving one out only sends more."""
    order = sorted(there, key=lambda ref: not ref.startswith("refs/heads/"))
    return [f"^{x}" for x in list(dict.fromkeys(there[ref] for ref in order))[:100] if has_here(repo, x)]


def put(m: Machine, path: str, data: bytes) -> None:
    """Write any file on a worker, in parts, and check that it arrived unchanged."""
    for i in range(0, max(len(data), 1), PART):
        must(m, "sh", "-c", f'cat {">>" if i else ">"} "$1"', "sh", path, stdin=data[i:i + PART], timeout=EXEC_MAX)
    if must(m, "sh", "-c", 'sha256sum < "$1"', "sh", path).split()[:1] != [hashlib.sha256(data).hexdigest()]:
        raise MachineError(f"what loom sent to {m.name} arrived changed; run the same command again")


def get(m: Machine, path: str) -> bytes:
    """Read any file on a worker, in parts, and check that it arrived unchanged."""
    size, want = must(m, "sh", "-c", 'wc -c < "$1" && sha256sum < "$1"', "sh", path).split()[:2]
    data = b""
    while len(data) < int(size):
        r = exec_(m, "sh", "-c", 'tail -c "+$2" "$1" | head -c "$3"', "sh", path, str(len(data) + 1), str(PART), timeout=EXEC_MAX)
        if r.code != 0 or not r.out:
            raise MachineError(f"can't read {path} on {m.name}: {r.err.strip()[-160:]}")
        data += r.out
    if hashlib.sha256(data).hexdigest() != want:
        raise MachineError(f"what {m.name} sent arrived changed; run the same command again")
    return data


def carry_name() -> str:
    return f"weave-carry-{uuid.uuid4().hex[:12]}"


def drop_there(m: Machine, clone: str, name: str) -> None:
    """Remove a carried file. A failure is harmless: the next `send_commits` sweeps files older than a day."""
    try:
        exec_(m, "rm", "-f", name, cwd=clone)
    except MachineError:
        pass


def pack(repo: Path, refs: dict[str, str], known: list[str]) -> tuple[bytes, dict[str, str]]:
    """(a git bundle, ref → its name inside) for each ref whose commit isn't among `known`; (b"", {}) when all are."""
    fresh = {ref: sha for ref, sha in refs.items() if git_here(repo, "rev-list", "-n", "1", sha, *known).stdout.strip()}
    if not fresh:
        return b"", {}
    name = carry_name()
    temp = {ref: f"refs/weave/out/{name}/{i}" for i, ref in enumerate(fresh)}   # a bundle holds refs, not bare commits
    try:
        for ref, sha in fresh.items():
            git_here(repo, "update-ref", temp[ref], sha)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / name
            r = git_here(repo, "bundle", "create", "--quiet", str(f), *temp.values(), *known)
            if r.returncode != 0:
                raise MachineError(f"git couldn't pack the commits: {r.stderr.strip()[-300:]}")
            return f.read_bytes(), temp
    finally:
        for x in temp.values():
            git_here(repo, "update-ref", "-d", x)


def send_commits(repo: Path, m: Machine, clone: str, refs: dict[str, str]) -> None:
    """Make each ref in the worker's clone point at the commit given, sending only what it doesn't have. git packs the
    commits (a bundle), hc carries it, and git there checks that nothing is missing before it moves a ref."""
    must(m, "sh", "-c", "find . -maxdepth 1 -name 'weave-carry-*' -mmin +1440 -exec rm -f {} +", cwd=clone)
    there = refs_there(m, clone)
    known = shared(repo, there)
    refs = {ref: sha for ref, sha in refs.items() if there.get(ref) != sha}
    data, temp = pack(repo, refs, known)
    if temp:
        name = carry_name()
        try:
            put(m, f"{clone}/{name}", data)
            must(m, "git", "fetch", "--quiet", "--no-tags", "--no-auto-maintenance", f"./{name}",
                 *[f"+{x}:{ref}" for ref, x in temp.items()], cwd=clone, timeout=EXEC_MAX)
        finally:
            drop_there(m, clone, name)
    for ref, sha in refs.items():
        if ref not in temp:
            must(m, "git", "update-ref", ref, sha, cwd=clone)
    now = refs_there(m, clone) if refs else {}
    if any(now.get(ref) != sha for ref, sha in refs.items()):
        raise MachineError(f"the commits loom sent to {m.name} didn't all arrive; run the same command again")


def take_commits(repo: Path, m: Machine, clone: str, there: str, here: str) -> None:
    """Point the local ref `here` at the worker's ref `there`, bringing back only commits this repo doesn't have."""
    refs = refs_there(m, clone)
    tip = refs.get(there)
    if not tip:
        raise MachineError(f"{m.name}'s clone has no {there}")
    if has_here(repo, tip):
        r = git_here(repo, "update-ref", here, tip)
    else:
        name = carry_name()
        known = shared(repo, refs)
        try:
            must(m, "git", "bundle", "create", "--quiet", name, there, *known, cwd=clone, timeout=EXEC_MAX)
            data = get(m, f"{clone}/{name}")
        finally:
            drop_there(m, clone, name)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / name
            f.write_bytes(data)
            r = git_here(repo, "fetch", "--quiet", "--no-tags", str(f), f"+{there}:{here}")
    if r.returncode != 0 or git_here(repo, "rev-parse", here).stdout.strip() != tip:
        raise MachineError(f"{m.name}'s commits didn't arrive whole: {r.stderr.strip()[-300:] or 'its branch moved meanwhile'}")


def ssh_ok(target: str) -> bool:
    try:
        return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", f"ssh://{target}", "true"],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=HC_TIMEOUT).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def incoming(branch: str) -> str:
    """Where loom pushes a Ticket's branch in the clone: git refuses a push to a branch a worktree has checked out,
    even in a bare repo, so loom pushes beside it and moves the worktree there."""
    return f"refs/weave/in/{branch}"


# ---------------------------------------------------------------- evidence

SHOT_RE = re.compile(r"\.weave/evidence/([A-Za-z0-9][A-Za-z0-9._-]*\.(?:png|jpe?g|webp|gif))(?![A-Za-z0-9])", re.I)


def shots(note: str) -> list[str]:
    """Screenshot file names a note gives, in order. Plain names only: never a path out of the evidence folder."""
    return list(dict.fromkeys(SHOT_RE.findall(note)))


def safe_rel(path: str) -> bool:
    p = PurePosixPath(path)
    return bool(path.strip()) and not p.is_absolute() and ".." not in p.parts and ".git" not in p.parts


# ---------------------------------------------------------------- where a Ticket runs (no model, no I/O)

@dataclass
class Place:
    machine: Machine | None
    choice: H.Choice | None
    why: str                 # "headless, default" · "you-look" · "pinned" · "your rule"
    skipped: list[str]       # one sentence per Machine passed over, or why the Ticket waits

    def text(self) -> str:
        return f"{self.machine.name} ({self.why})" if self.machine else "waits: " + "; ".join(self.skipped)


def rule_for(rules: dict, role: str, needs: list[str]) -> tuple[str, str]:
    """(where, which key) from [placement]: a `needs.<value>` key first, then the role's."""
    by_need = rules.get("needs") if isinstance(rules.get("needs"), dict) else {}
    if role != "reviewer":   # a Reviewer reads; it needs nothing the Ticket's work needs
        for n in needs:
            if by_need.get(n):
                return str(by_need[n]), f"needs.{n}"
    return (str(rules[role]), role) if isinstance(rules.get(role), str) and rules[role] else ("", "")


def no_harness(m: Machine, why: list[str], screen: bool) -> str:
    """Why no Harness there fits, without the ones that were never in question."""
    if not m.main and not m.harnesses:
        return f"no agent (the AI that does the work, such as Claude Code, Codex or Antigravity) found there yet (`weave computers {m.name}`)"
    if screen:
        why = [w for w in why if not w.endswith(H.NO_SCREEN)]
        if not why:
            return "no agent there has `computer_use = true`, which only you set"
    return f"no agent fits ({'; '.join(why)})" if why else "no agent fits"


def place(ms: dict[str, Machine], rules: dict, role: str, needs: list[str], pin: str, free: Callable[[Machine, bool], str],
          choose: Callable[[Machine, bool], H.Choice], load: Callable[[Machine], int] = lambda m: 0, avoid: str = "",
          last: str = "") -> Place:
    """A pin, then the user's rules, then the defaults (ADR-0023). `free` says why a Machine can't take it now
    ('' when it can); `choose` picks the Harness there. `avoid`: the Implementer's Harness, for its Reviewer."""
    screen = SCREEN in needs and role == "implementer"
    looks = LOOK in needs and role == "implementer"
    # a Helper's review of a Windows Ticket runs on a PC too (ADR-0043); one through herdr stays as ADR-0033 has it
    pc = WINDOWS in needs and (role != "reviewer" or any(m.helper and m.windows for m in ms.values()))
    workers = [m for m in ms.values() if not m.main and (pc or not m.windows)]   # a PC only takes work chosen for it (ADR-0033)
    main = ms[MAIN]
    pcs = [m for m in ms.values() if m.windows or (m.main and system.WINDOWS)]
    ok, skipped = [], []
    where, key = rule_for(rules, role, needs)
    why = f"your rule: {key}"
    if pin:
        where, why = pin, "pinned"
    if where == WORKERS:
        cands = workers
        skipped = [f"{m.name} runs Windows, so it takes a Ticket only by its name, by a rule that names it, or by "
                   f"`**Needs:** {WINDOWS}`" for m in ms.values() if m.windows and m not in workers]
    elif where:
        if where not in ms:
            return Place(None, None, why, [f"{why} names {where}, which has no [machine.{where}] in config.toml"])
        cands = [ms[where]]
    elif screen:
        cands, why = workers + ([main] if SCREEN in main.labels else []), "computer-use"
    elif pc and pcs:   # Provers and `you-look` too: elsewhere it can't run at all
        cands, why = [main] if looks and main in pcs else pcs, "needs windows"
    elif role == "prover" or looks:
        cands, why = [main], LOOK if looks else "Prover, default"
    else:
        cands, why = workers + [main], "headless, default"
    labels = [n for n in needs if n not in (LOOK, SCREEN) and not (n == WINDOWS and main in pcs) and key != f"needs.{n}"] if role != "reviewer" else []
    labels += [SCREEN] if screen else []   # a pin or a rule never puts GUI work on a screen you didn't label
    only = pc and bool(pcs)   # no rule or label makes another Machine run Windows
    order = list(ms.values())
    cands = sorted(cands, key=lambda m: (m.name != last, m.main, load(m), order.index(m)))
    for m in cands:
        if screen and (m.windows or (m.main and system.NAME != "mac")):
            skipped.append(f"{m.name} runs {'Windows' if m.windows else system.TITLE}, where no agent has computer use that weave can start")
            continue
        if screen and m.helper:
            skipped.append(f"{m.name} works through a Helper, which starts no Session that controls a screen")
            continue
        if only and m not in pcs:
            skipped.append(f"{m.name} doesn't run Windows")
            continue
        missing = [x for x in labels if x not in m.labels]
        if missing:
            skipped.append(f"{m.name} isn't labelled {', '.join(missing)}")
            continue
        if (no := free(m, screen)):
            skipped.append(no)
            continue
        ch = choose(m, screen)
        if not ch.profile:
            skipped.append(f"{m.name}: {no_harness(m, ch.why, screen)}")
            continue
        ok.append((m, ch))
    if avoid:   # independence first: a Machine with another Harness than the Implementer's, main included
        ok.sort(key=lambda x: x[1].profile.name == avoid)
    if not ok:
        return Place(None, None, why, skipped or ["no Machine can take it"])
    return Place(ok[0][0], ok[0][1], why, skipped)
