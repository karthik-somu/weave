"""errand: run a test that needs a project's secrets outside the agent's reach (v0.33, ADR-0016). Standard library only.

An agent's sandbox keeps it, and so any loom it starts, from the secret files. So loom leaves a request, and a small program
that the computer's own timer starts, outside every sandbox, runs it in a private copy and answers with the redacted result:

  ~/.weave/errands/ask/<key>.json    a request: which project, which commit, which command. An agent may write here
  ~/.weave/errands/done/<key>.json   exit code, redacted output, names of what was redacted. An agent may only read here
  ~/.weave/errands/work/             the private copies, with the secrets in them; removed after each step. No agent may read here

A request is never believed: it only picks among what the user approved for that project on this computer. What an approved
test does with the secrets while it runs isn't limited: it runs with the user's own rights.

  python3 errand.py run <checkout> <command>    for a script or over ssh: prints {"rc", "out", "redacted"} and nothing else
  python3 errand.py step                        what the timer starts
  python3 errand.py copy <folder>               in a Test copy, which no agent works in: reads {"commands": [[folder, command], …], "timeout"}
                                                and prints [{"rc", "out", "redacted"}, …]. The Live copy asks for it over ssh (`loom spool --run`)
"""
from __future__ import annotations

import base64
import contextlib
import fnmatch
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import blocks as BL
import guard as G
import hidden as HI
import hubs
import limits
import redact
import runtime
import system
import textio as T
import wtsetup

TIMER = "secrets"
EVERY = 60               # seconds between two starts of the program
STAY = 55                # and how long it waits for the next request once there was one
QUIET = 200              # seconds without a sign of life after which callers stop waiting
LONGEST = 3600
KEY = re.compile(r"[0-9a-f]{32}")
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
ENV_NAMES = re.compile(r"WEAVE_PORT_\d{1,5}")
ENV_VALUES = re.compile(r"\d{1,5}")
FAILED = 126             # the exit code when the command never ran


class ErrandError(HI.HiddenError):
    pass


@dataclass
class Result:
    rc: int                                             # -1: timed out
    out: str                                            # redacted
    names: list[str] = field(default_factory=list)      # what was redacted: names or kinds, never values


def ask_dir() -> Path:
    return BL.errands() / "ask"


def done_dir() -> Path:
    return BL.errands() / "done"


def work_dir() -> Path:
    return BL.errands() / "work"


def plain_env(*more: tuple[str, str]) -> dict[str, str]:
    """Variables that switch off the programs git starts by itself, in nested repos too."""
    n, out = int(os.environ.get("GIT_CONFIG_COUNT") or 0), {}
    pairs = (("core.hooksPath", os.devnull), ("core.fsmonitor", "false"), *more)
    for i, (k, v) in enumerate(pairs, n):
        out |= {f"GIT_CONFIG_KEY_{i}": k, f"GIT_CONFIG_VALUE_{i}": v}
    return {**out, "GIT_CONFIG_COUNT": str(n + len(pairs))}


def _filters(checkout: Path) -> list[tuple[str, str]]:
    """The programs a repo's own settings would run on its files, each switched off. The user's own, such as git-lfs, stay."""
    r = subprocess.run(["git", "config", "--show-scope", "--name-only", "--get-regexp", r"^filter\..*\.(clean|smudge|process|required)$"], cwd=checkout, capture_output=True, **T.TEXT)
    keys = dict.fromkeys(line.split("\t", 1)[1] for line in r.stdout.splitlines() if line.startswith(("local\t", "worktree\t")))
    return [(k, "false" if k.endswith(".required") else "") for k in keys]


def sound(checkout: Path | str, nested: bool = True) -> None:
    """Refuse a checkout in which git would follow settings that an agent may have written: it can write everywhere in its
    worktree, so also the `.git` file there, or a repo inside it. Only for projects whose switch is on."""
    here = Path(os.path.realpath(checkout))
    d = HI.on(here)
    top = next((p for p in (here, *here.parents) if os.path.lexists(p / ".git")), None)
    if not d or not top:
        return
    mains = [Path(r["path"]) for r in d["repos"].values()]
    if top not in mains:
        if not any(system.inside(top, r["trees"]) for r in d["repos"].values()) and (top / ".git").is_dir():
            return                       # a repo of its own that isn't in the project's list
        own = None
        with contextlib.suppress(OSError):
            own = Path(os.path.realpath(top / T.read(top / ".git").removeprefix("gitdir:").strip()))
        # git's own folder for this worktree, straight inside the project's repo, which must lead back to that repo
        main = next((m for m in mains if own and own.parent == Path(os.path.realpath(m / ".git" / "worktrees"))), None)
        common = None
        with contextlib.suppress(OSError):
            common = own and os.path.realpath(own / T.read(own / "commondir").strip())
        if not main or common != os.path.realpath(main / ".git"):
            raise ErrandError(f"the git file or folder of {top} was changed and no longer leads to this project's repo, so weave runs no git there. Remove that worktree if nothing in it is needed")
    if nested:
        r = subprocess.run(["git", "ls-files", "-s", "-z"], cwd=top, capture_output=True, **T.TEXT, env={**os.environ, **plain_env()})
        for x in r.stdout.split("\0"):
            if x.startswith("160000 ") and os.path.lexists(top / (f := x.split("\t", 1)[1]) / ".git"):
                raise ErrandError(f"{top} holds a git repo of its own in {f}, whose settings git would follow, so weave doesn't go on there while the project's secrets are hidden")


def git_env(cmd: list[str], cwd: Path | str) -> dict[str, str] | None:
    """For loom's own git: nothing to change, or the variables it runs with in a project whose switch is on, after a look at the checkout."""
    if cmd[0] != "git" or not HI.on(cwd):
        return None
    sound(cwd, nested=cmd[1:2] in (["status"], ["add"], ["commit"], ["diff"], ["merge"]))
    with _plain_git():
        more = _filters(Path(cwd))
    return {**os.environ, **plain_env(*more)}


@contextlib.contextmanager
def _plain_git():
    """git runs no program that a repo names: an agent may have written its hooks and settings. For every git started meanwhile."""
    more = plain_env()
    was = {k: os.environ.get(k) for k in more}
    os.environ.update(more)
    try:
        yield
    finally:
        for k, v in was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _git(cwd: Path | str, *args: str, env: dict | None = None) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, **T.TEXT,
                       env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise ErrandError(f"git {args[0]} failed in {cwd}: {r.stderr.strip()[-300:]}")
    return r.stdout.strip()


# ---------------------------------------------------------------- the side of the caller, who may sit in a sandbox

def covers(d: dict | None, cmd: str) -> bool:
    """Is this exactly a command that the user approved for a project whose switch is on?"""
    return bool(d and d.get("on") and cmd in d.get("commands", []))


def refused(d: dict, cmd: str) -> str:
    """Why loom doesn't run a command of the project here, or ''. With no agent around loom, nothing keeps the command from the
    secrets, and an agent may have written what it runs. Under an agent it can read what that agent can, and no more."""
    if cmd in [*d.get("commands", []), *d.get("setup", [])] or hubs.session_var() or hubs.harness_pid() or not outside(d):
        return ""
    return (f"`{redact.Redactor({}).clean(cmd)}` wasn't run: this project's secrets are hidden, and outside an agent it could read them. "
            "To approve it, in your own terminal: weave settings secrets tests")


def outside(d: dict) -> bool:
    """Can this program itself read the project's secrets? Then no agent's sandbox is around it."""
    try:
        for f in d["files"]:
            if (p := Path(d["root"]) / f).exists():
                with open(p, "rb"):
                    pass
        work_dir().mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=work_dir()):
            return True
    except OSError:
        return False


def snapshot(checkout: Path, d: dict) -> str:
    """A commit of the checkout as it is now, with what isn't committed yet, and without the hidden files. No branch moves."""
    index = Path(_git(checkout, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    names = hidden_in(d, repo_of(d, checkout))
    secret = [f":(top,literal){f}" for f in names]
    # git won't be told to leave out a file that it ignores already
    seen = _git(checkout, "ls-files", "-z", "--full-name", "--cached", "--others", "--exclude-standard", "--", *secret).split("\0") if secret else []
    # and in Claude Code's sandbox on Linux, devices stand where some files may not be made; git can't add those (tried 2026-12-31)
    top = Path(_git(checkout, "rev-parse", "--show-toplevel"))
    seen += [f for f in _git(checkout, "ls-files", "-z", "--full-name", "--others", "--exclude-standard", ":(top)").split("\0")
             if f and not (top / f).is_symlink() and not (top / f).is_file()]
    away = [f":(top,exclude,literal){f}" for f in dict.fromkeys(seen) if f]
    with tempfile.TemporaryDirectory() as tmp:
        mine = Path(tmp) / "index"
        if index.exists():                      # git then looks only at files that changed
            mine.write_bytes(index.read_bytes())
        env = {"GIT_INDEX_FILE": str(mine), **plain_env(*_filters(checkout))}
        _git(checkout, "add", "-A", "--", ":(top)", *away, env=env)
        if names:                               # also one that somebody staged
            _git(top, "update-index", "--force-remove", "--", *names, env=env)
        tree = _git(checkout, "write-tree", env=env)
    who = {f"GIT_{x}_{y}": z for x in ("AUTHOR", "COMMITTER") for y, z in (("NAME", "weave"), ("EMAIL", "weave@localhost"))}
    return _git(checkout, "commit-tree", tree, "-p", "HEAD", "-m", "weave: a test run", env=who)


def repo_of(d: dict, checkout: Path) -> str:
    """The project's name for the repo that a checkout belongs to."""
    main = HI.main_of(checkout)
    for name, r in d["repos"].items():
        if os.path.realpath(r["path"]) == str(main):
            return name
    raise ErrandError(f"{checkout} belongs to no git repo on this project's list. A repo that was added since goes on it with: weave settings secrets on")


def hidden_in(d: dict, repo: str) -> list[str]:
    """The approved files that lie in one repo, relative to it."""
    tops = sorted((Path(r["path"]) for r in d["repos"].values()), key=lambda p: -len(str(p)))
    out = []
    for f in d["files"]:
        p = Path(d["root"]) / f
        if next((t for t in tops if p.is_relative_to(t)), None) == Path(d["repos"][repo]["path"]):
            out.append(Path(os.path.relpath(p, d["repos"][repo]["path"])).as_posix())
    return out


def run(checkout: Path | str, cmd: str, env: dict | None = None, timeout: float = 900) -> Result:
    """Run one approved command on this checkout as it is now, with the project's secrets. The value is in nothing that comes back.

    Works from the user's terminal, from the timers and over ssh, and from inside an agent's sandbox, where it waits for the
    program outside. Refuses, with ErrandError, what the user didn't approve for this project on this computer."""
    checkout = Path(os.path.realpath(checkout))
    d = HI.on(checkout)
    if not d:
        raise ErrandError(f"{checkout} is in no project whose secrets weave hides here (`weave settings secrets`)")
    if not covers(d, cmd):
        raise ErrandError(f"`{redact.Redactor({}).clean(cmd)}` isn't approved to run with this project's secrets. The user can approve it in their own "
                          "terminal: weave settings secrets tests")
    sound(checkout)
    with _plain_git():
        top = Path(os.path.realpath(_git(checkout, "rev-parse", "--show-toplevel")))
        sha = snapshot(checkout, d)
    q = {"root": d["root"], "repo": repo_of(d, checkout), "sha": sha, "cwd": Path(os.path.relpath(checkout, top)).as_posix(), "cmd": cmd,
         "env": {k: v for k, v in (env or {}).items() if ENV_NAMES.fullmatch(k)}, "timeout": timeout}
    if outside(d):
        return perform(q)
    return _wait(q)


def beat() -> float:
    """When the program outside last showed that it runs."""
    with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
        return float(T.load_json(done_dir() / "beat.json").get("at", 0))
    return 0


def _wait(q: dict) -> Result:
    key, start = secrets.token_hex(16), time.time()
    done = done_dir() / f"{key}.json"
    try:
        ask_dir().mkdir(parents=True, exist_ok=True)
        G.put(ask_dir() / f"{key}.json", json.dumps(q))
    except OSError as exc:
        raise ErrandError(f"can't leave a request in {ask_dir()} ({exc.strerror}): the agent's sandbox doesn't let loom write there") from None
    while not done.exists():
        if time.time() - max(start, beat()) > QUIET:
            with contextlib.suppress(OSError):
                (ask_dir() / f"{key}.json").unlink()
            raise ErrandError("the program that runs tests with secrets isn't running on this computer → weave settings secrets, in your own terminal")
        time.sleep(0.3)
    a = T.load_json(done)
    return Result(a["rc"], a["out"], a["names"])


def brief_lines(wt: Path | str) -> list[str]:
    """What an agent is told in a project whose secrets are hidden from it."""
    if not (d := HI.on(wt)):
        return []
    out = ["- Secrets: this project's secret files are kept from you on purpose, so don't look for a way around that. Add files to git by name: `git add -A` can fail in a sandbox. Never ask for a command to run outside the sandbox: it is refused, and can end your Session."]
    if d.get("commands"):
        ask = f"{system.quote(system.python())} {system.quote(Path(__file__).resolve())} run {system.quote(wt)}"
        out.append(f"  A test that needs them fails in your shell. The user approved the commands below for exactly that, so run them as they are here, with nothing added. weave then runs the test "
                   f"outside your sandbox, on your files as they are, and prints the result with the secrets taken out (it can take a minute to begin): {'; '.join(f'`{ask} {system.quote(c)}`' for c in d['commands'])}")
    return out


# ---------------------------------------------------------------- the side that can read the secrets

def perform(q: dict) -> Result:
    """Do one request in a private copy. Everything in it is checked against what the user approved, and nothing in an answer
    comes from a secret file unredacted, also when it goes wrong."""
    d = next((p for p in HI.projects() if p["root"] == q.get("root")), None)
    try:
        repo, cmd, sha, cwd = q.get("repo"), q.get("cmd"), q.get("sha"), q.get("cwd") or "."
        if not covers(d, cmd):
            raise ErrandError("that command isn't approved for this project on this computer")
        if repo not in d["repos"] or not isinstance(sha, str) or not SHA.fullmatch(sha):
            raise ErrandError("the request names no repo or commit of this project")
        env = q.get("env") or {}
        if not isinstance(env, dict) or not all(ENV_NAMES.fullmatch(k) and isinstance(v, str) and ENV_VALUES.fullmatch(v) for k, v in env.items()):
            raise ErrandError("the request sets a variable that it may not")
        timeout = min(float(q.get("timeout") or 900), LONGEST)
        with _held():
            return _in_copy(d, repo, sha, str(cwd), cmd, env, timeout)
    except (ErrandError, wtsetup.SetupError, G.GuardError, OSError, ValueError, TypeError) as exc:
        text = f"weave couldn't run this test with the project's secrets: {exc}"
        return Result(FAILED, *(_redactor(d, {}).scan(text) if d else (text, [])))


@contextlib.contextmanager
def _held():
    """One at a time on this computer: the copies share a folder, and tests may share a port."""
    work_dir().mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(BL.errands(), 0o700)
    with open(work_dir() / "lock", "a+b") as fh:
        system.lock(fh)
        yield


def _in_copy(d: dict, repo: str, sha: str, cwd: str, cmd: str, env: dict, timeout: float) -> Result:
    r = d["repos"][repo]
    top = work_dir() / hashlib.sha256(os.path.normcase(r["path"]).encode()).hexdigest()[:12]
    bare, wt = top / "git", top / "tree"
    system.rmtree(top, ignore_errors=True)           # one that a crash left
    top.mkdir(parents=True)
    try:
        with _plain_git():
            # its own git folder, which only borrows the objects: no hook, setting or branch of the agent's repo is used here
            _git(top, "init", "-q", "--bare", f"--object-format={_git(r['path'], 'rev-parse', '--show-object-format')}", str(bare))
            objects = Path(_git(r["path"], "rev-parse", "--path-format=absolute", "--git-path", "objects"))
            T.write(bare / "objects" / "info" / "alternates", objects.as_posix() + "\n")
            _git(bare, "worktree", "add", "-q", "--detach", str(wt), sha)
            here = Path(os.path.realpath(wt / cwd))
            if not system.inside(here, os.path.realpath(wt)) or not here.is_dir():
                raise ErrandError("the request names a folder outside the checkout")
            _bring(d, repo, Path(r["path"]), wt)
        stack = f"weave-errand-{top.name}"          # never a name from the request: its containers are stopped below
        own = login_vars(d.get("vars", []))
        red = _redactor(d, own)
        lets = r.get("env")          # the project's own `run.env`, as it was when the user approved
        full = {**system.tools({k: v for k, v in os.environ.items() if k != G.NOBODY and (lets is None or any(fnmatch.fnmatchcase(k, p) for p in lets))}), **own, **env, "COMPOSE_PROJECT_NAME": stack}
        for s in d.get("setup", []):
            rc, out = _sh(s, wt, full, timeout)
            if rc:
                out, names = red.scan(out)
                return Result(FAILED, f"setup failed in the private copy: `{red.clean(s)}` (exit {rc})\n{out}", names)
        rc, out = _sh(cmd, here, full, timeout)
        if rc == -1:
            return Result(-1, f"timed out after {timeout:g}s")
        out = out.replace(str(here), ".")        # the copy is gone when someone reads this
        return Result(rc, *red.scan(out))
    finally:
        if wt.is_dir() and runtime.docker() and runtime.facts(wt):
            runtime.down(f"weave-errand-{top.name}", wt)
        system.rmtree(top, ignore_errors=True)


def _sh(cmd: str, cwd: Path, env: dict, timeout: float) -> tuple[int, str]:
    try:
        r = system.run(cmd, cwd, env, timeout)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return -1, ""


def _bring(d: dict, repo: str, main: Path, wt: Path) -> None:
    """Copy the approved files, and what .worktreeinclude lists, from the main checkout into the private copy. The commit came
    from an agent, so nothing is written through a link in it, or over a file of its own."""
    secret = hidden_in(d, repo)
    plan = wtsetup.load(main, d["repos"][repo].get("base", "main"), lambda _: None)
    more = [f for f in wtsetup.included(main, plan) if f not in secret] if plan else []
    for f in [*secret, *more]:
        src, to = main / f, wt / f
        if not src.is_file():
            continue
        if os.path.lexists(to):
            if f in more:
                continue
            raise ErrandError(f"the checkout has a {f} of its own where the project's secret file goes")
        if any((wt / p).is_symlink() for p in Path(f).parents):
            raise ErrandError(f"{f} would go through a link in the checkout")
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(src.read_bytes())
        with contextlib.suppress(OSError):
            os.chmod(to, 0o600 if f in secret else src.stat().st_mode & 0o777)


def login_vars(names: list[str]) -> dict[str, str]:
    """The approved variables, as a new terminal of the user would have them. Those already here are taken as they are."""
    out = {k: os.environ[k] for k in names if os.environ.get(k)}
    if (rest := [k for k in names if k not in out]) and not system.WINDOWS:
        say = f"import json,os;print('\\0'+json.dumps({{k:os.environ.get(k) for k in {rest!r}}})+'\\0')"
        with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError, IndexError):
            r = subprocess.run([os.environ.get("SHELL") or "/bin/sh", "-l", "-i", "-c", f"{system.quote(sys.executable)} -c {system.quote(say)}"],
                               capture_output=True, **T.TEXT, timeout=20, stdin=subprocess.DEVNULL, start_new_session=True)
            out |= {k: v for k, v in json.loads(r.stdout.split("\0")[1]).items() if v}
    return out


def _scalars(text: str) -> list[tuple[str, str]]:
    """What stands after a name in a YAML, TOML, JSON or .netrc file, and the password at the end of a .pgpass line."""
    out = [(k, v.strip().strip("\"'")) for k, v in re.findall(r"""([\w.-]+)["']?[ \t]*[:=][ \t]*("[^"\n]*"|'[^'\n]*'|[^\s,;{}\[\]]+)""", text)]
    out += re.findall(r"\b(password|account|login)[ \t]+(\S+)", text)
    return out + [("password", line.rsplit(":", 1)[1].strip()) for line in text.splitlines() if line.count(":") == 4]


def _redactor(d: dict, own: dict[str, str]) -> redact.Redactor:
    """Knows every value in the approved files, also as base64 and hex would carry it."""
    pairs = [*own.items(), *((k, v) for k, v in os.environ.items() if redact.secret_name(k) and k not in ("PWD", "OLDPWD"))]
    pairs += redact.env_values(Path(d["root"]))
    for f in d["files"]:
        with contextlib.suppress(OSError):
            text = T.read(Path(d["root"]) / f, "replace")[:redact.MAX_FILE]
            pairs += redact.parse_env(text).items()
            pairs += [(f, line.strip()) for line in text.splitlines() if len(line.strip()) >= 12 and "=" not in line.strip().rstrip("=")]
            pairs += [(f, m) for m in re.findall(r"[\"']([^\"'\n]{8,})[\"']", text)]
            if not (Path(f).name.startswith(".env") or f.endswith(".env")):       # whatever such a value is called, it is a secret
                pairs += [(f"{k}_SECRET", v) for k, v in _scalars(text)]
    for k, v in list(pairs):
        if len(v) >= 8:
            raw = v.encode()
            pairs += [(k, raw.hex()), *((k, base64.b64encode(b"\0" * n + raw).decode()[(n * 8 + 5) // 6:].rstrip("=")[:-1]) for n in range(3))]
    return redact.Redactor(pairs)


def in_copy(folder: Path, cmds: list[list[str]], timeout: float) -> list[Result]:
    """Run commands in a Test copy itself. What may run there was settled in the Live copy; here no value gets out unredacted."""
    folder = Path(os.path.realpath(folder))
    if json.loads(T.read(folder / ".orchestrator" / "copy.json")).get("kind") != "test":
        raise ErrandError(f"{folder} is no Test copy")
    s, out = HI.suggest(folder), []
    red = _redactor({"root": str(folder), "files": [*s.files, *s.tracked]}, {k: os.environ[k] for k in HI.secret_vars()})
    env = system.tools({k: v for k, v in os.environ.items() if k != G.NOBODY})
    with limits.suite_turn(what=folder.name, say=lambda _: None):
        for at, cmd in cmds:
            here = Path(os.path.realpath(folder / at))
            rc, text = _sh(cmd, here, env, min(timeout, LONGEST)) if here.is_dir() else (FAILED, f"there is no folder {at} in this copy")
            out.append(Result(rc, *red.scan(text if rc != -1 else f"timed out after {timeout:g}s")))
    return out


# ---------------------------------------------------------------- the program that the timer starts

def step(stay: float = STAY) -> None:
    """Answer what is asked, and stay a while for the next one: a check of a Ticket often has several."""
    for p in (ask_dir(), done_dir(), work_dir()):
        p.mkdir(parents=True, exist_ok=True)
    with open(BL.errands() / "work" / "step.lock", "a+b") as fh:
        if not system.lock(fh, wait=False):
            return
        if not any(p.get("on") for p in HI.projects()):
            system.timer_remove(TIMER)
            return
        over = threading.Event()
        beats = threading.Thread(target=_beats, args=(over,), daemon=True)
        beats.start()
        try:
            end = 0.0
            while True:
                for p in sorted(ask_dir().iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0):
                    if _answer(p):
                        end = time.time() + stay
                if time.time() >= end:
                    break
                time.sleep(0.3)
                HI.forget()                  # the user may have switched it off, or approved another command
            for p in done_dir().iterdir():
                if p.name != "beat.json" and time.time() - p.stat().st_mtime > 3600:
                    p.unlink(missing_ok=True)
        finally:
            over.set()
            beats.join(5)                    # or the program ends in the middle of a write, and leaves half a file


def _beats(over: threading.Event) -> None:
    while True:
        with contextlib.suppress(OSError):
            G.put(done_dir() / "beat.json", json.dumps({"at": time.time()}))
        if over.wait(20):
            return


def _answer(p: Path) -> bool:
    if not (p.suffix == ".json" and KEY.fullmatch(p.stem)) or p.is_symlink() or not p.is_file():
        return False
    try:
        q = json.loads(p.read_bytes()[:100_000])
    except (OSError, ValueError):
        q = None
    with contextlib.suppress(OSError):
        p.unlink()
    a = perform(q) if isinstance(q, dict) else Result(FAILED, "the request can't be read")
    G.put(done_dir() / f"{p.stem}.json", json.dumps({"rc": a.rc, "out": a.out[-200_000:], "names": a.names}))
    return True


def install() -> str:
    """'' when the timer runs, else why not."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "SHELL") if os.environ.get(k)}
    return system.timer_missing() or system.timer_install([sys.executable, str(Path(__file__).resolve()), "step"], env, BL.errands() / "errands.log", EVERY, TIMER)


def main(argv: list[str]) -> int:
    T.std()
    if argv == ["step"]:
        step()
        return 0
    if len(argv) == 3 and argv[0] == "run":
        try:
            r = run(argv[1], argv[2])
        except HI.HiddenError as exc:
            r = Result(FAILED, str(exc))
        print(json.dumps({"rc": r.rc, "out": r.out, "redacted": r.names}))
        return 0 if r.rc == 0 else 1
    if len(argv) == 2 and argv[0] == "copy":
        q = json.loads(sys.stdin.buffer.read())
        try:
            got = in_copy(Path(argv[1]), q["commands"], q["timeout"])
        except (HI.HiddenError, OSError, ValueError) as exc:
            got = [Result(FAILED, str(exc))] * len(q["commands"])
        print(json.dumps([{"rc": r.rc, "out": r.out[-100_000:], "redacted": r.names} for r in got]))
        return 0
    print("usage: errand.py run <checkout> <command> | copy <folder> | step", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
