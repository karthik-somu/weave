"""machines: other computers reached through herdr, and where a Ticket runs (v0.21, ADR-0023).

Standard library only; loom imports this. The main machine keeps all weave state and every gate; a worker holds
a bare clone, a worktree and one note file. loom only reads `hc machine ls`: it never adds, logs in to or
updates a Machine. `place` is pure (no hc, no git).

What loom assumes about hc's output sits in one small function each, so a wrong guess is easy to correct:
`parse_lines`, `error_kind`, `parse_exec`, `parse_address`, `session_state`, `git_url`. The shapes come from
`hc schema` (0.1.23); docs/proposals/machines-trial.md lists what only a real second computer can confirm.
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
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

import harness as H

MAIN = "main"
WORKERS = "workers"
SCREEN, LOOK = "computer-use", "you-look"
MAIN_CAP = WORKER_CAP = 2
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
HC_TIMEOUT = 20          # seconds for a question to hc, over the network
EXEC_MAX = 600           # `hc exec --timeout` takes at most this
GIT_TIMEOUT = 600        # a first push sends the whole repo
OUTPUT_MAX = 8_000_000   # `hc exec` keeps the first 8 MB
HOME_DIR = ".weave"      # on a worker, under its home


class MachineError(Exception):
    """A Machine didn't do what loom asked. `lost`: it couldn't be reached, so nothing is known about it."""

    def __init__(self, msg: str, lost: bool = False):
        super().__init__(msg)
        self.lost = lost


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

    @property
    def main(self) -> bool:
        return self.name == MAIN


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
        out[name] = Machine(
            name=name, hc="" if main else str(t.get("hc") or name), labels={str(x) for x in t.get("labels") or []},
            cap=cap if isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0 else (MAIN_CAP if main else WORKER_CAP),
            copy=[str(x) for x in t.get("copy") or []], harnesses=[H.canon(x) for x in t.get("harnesses") or []],
            tables={H.canon(k): v for k, v in (t.get("harness") or {}).items() if isinstance(v, dict)},
            ssh=str(t.get("ssh") or ""))
    return out


def profiles(m: Machine, cfg: dict) -> dict[str, H.Profile]:
    """A worker's Harness profiles: the main machine's, with this Machine's differences on top."""
    base = {H.canon(k): v for k, v in (cfg.get("harness") or {}).items() if isinstance(v, dict)} \
        if isinstance(cfg.get("harness"), dict) else {}
    names = list(dict.fromkeys([*m.harnesses, *m.tables]))
    out = {n: {**(base.get(n) or {"models": H.KNOWN.get(n, {}).get("models", {})}), **m.tables.get(n, {})} for n in names}
    return {n: p for n, p in H.profiles({"harness": out}).items() if H.host_id("herdr", p)} if out else {}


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
                raise MachineError(f"`{what}` ran out of time")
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


def exec_(m: Machine, *argv: str, cwd: str = "", env: dict | None = None, stdin: bytes | None = None,
          timeout: float = 60) -> Ran:
    """A short command on a worker, with its exact output (no terminal)."""
    t = max(1, min(int(timeout), EXEC_MAX))
    cmd = ["exec", "--json", "--on", m.hc, "--timeout", str(t), *(["--cwd", cwd] if cwd else []),
           *[x for k, v in (env or {}).items() for x in ("--env", f"{k}={v}")], *(["-i"] if stdin is not None else []),
           "--", *argv]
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


def home_of(m: Machine) -> str:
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
        ["git", "config", "core.sshCommand"], cwd=repo, capture_output=True, text=True).stdout.strip()
    if not own:
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return env


def git_remote(repo: Path, m: Machine, *args: str) -> None:
    try:
        r = subprocess.run(["git", *args], cwd=repo, env=git_env(repo), stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MachineError(f"git {args[0]} with {m.name} didn't finish", lost=True) from exc
    if r.returncode != 0:
        raise MachineError(f"git {args[0]} with {m.name} failed: {r.stderr.strip()[-300:]}", lost=r.returncode == 128)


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
        return f"no Harness found there yet (`loom frame {m.name}`)"
    if screen:
        why = [w for w in why if not w.endswith(H.NO_SCREEN)]
        if not why:
            return "no Harness there has `computer_use = true`, which only you set"
    return f"no Harness fits ({'; '.join(why)})" if why else "no Harness fits"


def place(ms: dict[str, Machine], rules: dict, role: str, needs: list[str], pin: str, free: Callable[[Machine, bool], str],
          choose: Callable[[Machine, bool], H.Choice], load: Callable[[Machine], int] = lambda m: 0, avoid: str = "",
          last: str = "") -> Place:
    """A pin, then the user's rules, then the defaults (ADR-0023). `free` says why a Machine can't take it now
    ('' when it can); `choose` picks the Harness there. `avoid`: the Implementer's Harness, for its Reviewer."""
    screen = SCREEN in needs and role == "implementer"
    looks = LOOK in needs and role == "implementer"
    workers = [m for m in ms.values() if not m.main]
    main = ms[MAIN]
    where, key = rule_for(rules, role, needs)
    why = f"your rule: {key}"
    if pin:
        where, why = pin, "pinned"
    if where == WORKERS:
        cands = workers
    elif where:
        if where not in ms:
            return Place(None, None, why, [f"{why} names {where}, which has no [machine.{where}] in config.toml"])
        cands = [ms[where]]
    elif screen:
        cands, why = workers + ([main] if SCREEN in main.labels else []), "computer-use"
    elif role == "prover" or looks:
        cands, why = [main], LOOK if looks else "Prover, default"
    else:
        cands, why = workers + [main], "headless, default"
    labels = [n for n in needs if n not in (LOOK, SCREEN) and key != f"needs.{n}"] if role != "reviewer" else []
    labels += [SCREEN] if screen else []   # a pin or a rule never puts GUI work on a screen you didn't label
    order = list(ms.values())
    cands = sorted(cands, key=lambda m: (m.name != last, m.main, load(m), order.index(m)))
    ok, skipped = [], []
    for m in cands:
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
