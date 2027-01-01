"""spool: move work in progress to another app or computer (v0.25, ADR-0031). Standard library only; loom imports this.

The agent runs the plan and saves the Move note. The user runs `--go` and `--unpack` in their own
terminal. Everything printed is a file name, a count, a size or fixed text: what ssh, git and docker say goes to a
private log. What happens on the other computer is in spool_far.py, which is sent over the same SSH connection.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import errno
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import external
import areas
import base64
import copies
import harness as H
import io
import leads
import redact
import runtime
import spool_far as F
import system
import textio as T
import workspace
import wtsetup
from spool_far import Far

NOTE_LINES = 40
NOTE_HEADS = ("Open questions", "Choices not recorded yet", "Next step")
BIG = 100 * 1024 * 1024           # a new file larger than this stays out of the Split snapshot
MAX_ALSO = 2000                   # files one `--also` may bring
HERE = "here"                     # `--to here:FOLDER`: a copy on this computer
ROUNDS = 3                        # one copy, then two more for what changed meanwhile
FAR_SOURCE = Path(F.__file__)
BOOT = ('import sys;b=sys.stdin.buffer;n=int(b.readline());'
        'exec(compile(b.read(n),"spool_far","exec"),{"__name__":"__main__"})')
# a Mac's own python3 is 3.9, and `ssh host command` doesn't read the profile that puts a newer one first
FIND = r'''uname -s
try() {
q=$(command -v "$1" 2>/dev/null) || return 1
[ "$q" = /usr/bin/python3 ] && [ "$(uname -s)" = Darwin ] && return 1
"$q" -c "import sys;sys.exit(sys.version_info<(3,11))" >/dev/null 2>&1 </dev/null && echo "$q"
}
for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 "$HOME/.local/bin/python3" python3 python3.15 python3.14 python3.13 python3.12 python3.11 "$HOME/.pyenv/shims/python3" "$HOME/.local/share/mise/shims/python3"; do
try "$p" && exit 0
done
try "$("$SHELL" -lc "command -v python3" 2>/dev/null </dev/null | tail -1)"'''
# the same for Windows, in the PowerShell every Windows has. The Store's stand-in for Python answers nothing, so it is passed over
FIND_WINDOWS = r'''$ErrorActionPreference = "SilentlyContinue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
"Windows"
$all = @(Get-Command python3, python, py -All -CommandType Application | ForEach-Object { $_.Source })
$all += @(Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "$env:LOCALAPPDATA\Python\*\python.exe", "$env:ProgramFiles\Python3*\python.exe" | ForEach-Object { $_.FullName })
foreach ($p in $all) {
  $o = & $p -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')" 2>$null
  if ($LASTEXITCODE -eq 0 -and $o) {
    if ("$o".Contains(" ")) { $o = (New-Object -ComObject Scripting.FileSystemObject).GetFile("$o").ShortPath }
    if ("$o".Contains(" ") -and -not "$p".Contains(" ")) { $o = $p }
    if ("$o".Contains(" ")) { continue }
    "$o"
    break
  }
}'''
TITLES = {"Darwin": "a Mac", "Linux": "Linux", "Windows": "Windows"}


class SpoolError(Exception):
    pass


def say(text: str = "") -> None:
    print(text, flush=True)


def size(n: float) -> str:
    for u in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or u == "GB":
            return f"{n:.0f} {u}" if u in ("bytes", "KB") else f"{n:.1f} {u}"
        n /= 1000
    return ""


def many(n: int, one: str, more: str = "") -> str:
    return f"{n} {one if n == 1 else more or one + 's'}"


def names(xs, each: int = 8) -> str:
    xs = list(xs)
    return ", ".join(xs[:each]) + (f" and {len(xs) - each} more" if len(xs) > each else "")


def today() -> str:
    return dt.date.today().isoformat()


def terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def person() -> bool:
    """A terminal, and no Session's: some Harnesses give their agents one too."""
    import hubs
    return terminal() and not hubs.session_var()


def need_terminal(what: str) -> None:
    if not person():
        raise SpoolError(f"`{what}` is for you to run in your own terminal, not for an agent. Nothing was done")


def ask(question: str, default: bool = False) -> bool:
    try:
        a = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    except EOFError:
        raise SpoolError("no answer, so nothing more was done") from None
    return default if not a else a in ("y", "yes")


def far_label(rel_key: str) -> str:
    """`0/src/a` as the user knows it."""
    i, _, rel = rel_key.partition("/")
    return rel if i == "0" else f"(worktrees) {rel}"


# ---------------------------------------------------------------- which kind of copy this is, read by every command

def move_file(loom) -> Path:
    return loom.orch / "move.json"


def loom_cmd(loom, *args: str) -> str:
    """A command the user can paste into any terminal."""
    if system.WINDOWS:
        return system.there(loom.root, system.loom(loom.script, *args))
    return system.there(loom.root, system.join([sys.executable, loom.script, *args]))


def outside_cmd(loom, *args: str) -> str:
    """The same for a command that renames the project folder: Windows does that only while no terminal has the folder open."""
    if not system.WINDOWS:
        return loom_cmd(loom, *args)
    return system.from_elsewhere(loom.root, system.loom(loom.script, *args))


def refuse_in_test_copy(loom, a) -> None:
    if said := copies.adopt_old(loom):
        print(f"loom: {said}", file=sys.stderr)
    if why := copies.why_not(loom, a):
        raise SpoolError(why)


def carried_dir(loom) -> Path:
    return loom.orch / "carried"


def carried_list(loom) -> Path:
    """Names, destinations and answers. Beside the folder, not in it: `loom selvage` stops agents, and so loom, reading that."""
    return loom.orch / "carried.json"


def carried_waiting(loom) -> list[dict]:
    return [e for e in F.load(str(carried_list(loom))).get("files", []) if not e.get("answer")]


def refuse_if_carried(loom) -> None:
    if (w := carried_waiting(loom)):
        raise SpoolError(f"{many(len(w), 'secret file')} came along with this project and must be put back, or declined, before "
                         f"a Session starts. The user runs this in their own terminal: {loom_cmd(loom, 'copies', 'unpack')}")


# ---------------------------------------------------------------- the Move note

def note_path(loom) -> Path:
    return loom.orch / "move-note.md"


def save_note(loom, a) -> None:
    text = sys.stdin.read() if a.note == "-" else T.read(Path(a.note))
    text = loom.clean(text.strip())
    if not text:
        raise SpoolError("the Move note is empty; leave it out instead")
    if (n := len(text.splitlines())) > NOTE_LINES:
        raise SpoolError(f"the Move note has {n} lines; at most {NOTE_LINES}. Put what belongs in a Ticket, a spec or a "
                         "Decision there, and name it")
    if missing := [h for h in NOTE_HEADS if not re.search(rf"^#+\s*{re.escape(h)}\s*$", text, re.M | re.I)]:
        raise SpoolError(f"the Move note needs a heading for: {', '.join(missing)} (write \"none\" under one with nothing)")
    p = note_path(loom)
    if p.exists() and not a.replace:
        say(T.read(p).rstrip())
        raise SpoolError("a Move note nobody has read yet is waiting (above). Carry over what still holds, then save with "
                         "`--note - --replace`")
    loom.ensure_gitignore()
    T.write(p, text + "\n")
    os.chmod(p, 0o600)
    say(f"saved the Move note ({many(len(text.splitlines()), 'line')}). The next /weave-run reads it once; git ignores it")


def read_note(loom) -> list[str]:
    """For `rethread --resume`: the note, once. It stays as move-note.read.md in case that Session dies."""
    p = note_path(loom)
    if not p.exists():
        return []
    text = T.read(p).rstrip()
    p.replace(p.with_name("move-note.read.md"))
    return ["Move note (written before this project changed app or computer; read once):",
            *[f"  {x}" for x in text.splitlines()], "end of the Move note"]


# ---------------------------------------------------------------- SSH

def split_target(to: str) -> tuple[str, str]:
    target, _, folder = to.partition(":")
    if not target or target.startswith("-") or re.search(r"[\s;&|<>$`'\"\\]", target):
        raise SpoolError("`--to` takes what ssh accepts, such as `mini` or `me@mini`, then `:FOLDER` if you want another folder")
    return target, folder


@contextlib.contextmanager
def _it_may_hang_up():
    """The program that is written to may have ended: Windows calls that an invalid argument, every other system a broken pipe."""
    try:
        yield
    except BrokenPipeError:
        pass
    except OSError as exc:
        if not (system.WINDOWS and exc.errno == errno.EINVAL):
            raise


class Ssh:
    """One computer over the user's own ssh. In `--go` every call shares one connection, so they sign in once. The ssh of Windows
    can't share one, so from there each call signs in by itself: a key saves typing the password every time."""

    def __init__(self, target: str, batch: bool, log: Path | None = None):
        self.target, self.log, self.python, self.dir, self.system = target, log, "", "", ""
        self.opts = ["-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=8"]
        if batch:
            self.opts += ["-o", "BatchMode=yes"]
        if system.WINDOWS:
            return
        self.dir = tempfile.mkdtemp(prefix="wsp.", dir="/tmp")     # short: a socket's path has a length limit
        self.opts += ["-o", "ControlMaster=auto", "-o", f"ControlPath={self.dir}/%C", "-o", "ControlPersist=120"]

    def close(self) -> None:
        if not self.dir:
            return
        with contextlib.suppress(OSError):
            subprocess.run(["ssh", *self.opts, "-O", "exit", self.target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        system.rmtree(self.dir, ignore_errors=True)

    def _note(self, what: str, rc: int, err: str) -> None:
        if self.log and err.strip():
            fd = os.open(self.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", errors="replace") as fh:
                fh.write(f"--- {what}: exit {rc}\n{err}\n")

    def _why(self, err: str) -> str:
        """ssh's message as one of a few fixed sentences."""
        for words, text in (
                (("permission denied", "no more authentication"), f"ssh couldn't sign in to {self.target}"),
                (("host key verification failed", "identification has changed"), f"ssh doesn't trust {self.target}'s host key yet. Connect "
                 f"once yourself with `ssh {self.target}` and check it"),
                (("could not resolve",), f"ssh can't find a computer called {self.target}"),
                (("timed out", "no route", "unreachable", "is down"), f"{self.target} didn't answer. Is it on, awake and on the same network?"),
                (("refused",), f"{self.target} refused the connection. On a Mac, turn on System Settings → General → Sharing → "
             "Remote Login. On Windows, add the optional feature OpenSSH Server and start it. On Linux, install and start sshd"),
        ):
            if any(w in err.lower() for w in words):
                return text
        return f"the connection to {self.target} was lost"

    def argv(self, command: str) -> list[str]:
        """What runs here to run `command` there."""
        return ["ssh", *self.opts, self.target, command]

    def _run(self, what: str, command: str, feed=None) -> tuple[int, str]:
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errs:
            try:
                p = subprocess.Popen(self.argv(command), stdin=subprocess.PIPE if feed else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=errs)
            except FileNotFoundError:
                raise SpoolError("ssh isn't installed on this computer") from None
            try:
                if feed:
                    with _it_may_hang_up():
                        feed(p.stdin)
                    with _it_may_hang_up():
                        p.stdin.close()
                out = p.stdout.read().decode("utf-8", "replace")
            except BaseException:
                p.kill()
                raise
            finally:
                p.stdout.close()
                p.wait()
            errs.seek(0)
            err = errs.read()
        self._note(what, p.returncode, err)
        if p.returncode == 255:
            raise SpoolError(self._why(err))
        return p.returncode, out

    def find(self) -> str:
        """Which system it runs, and a Python new enough for loom."""
        if self.python:
            return self.system
        _, out = self._run("look", "sh -c " + shlex.quote(FIND))
        lines = [x.strip() for x in out.splitlines() if x.strip()]
        self.system = next((x for x in lines if x in ("Darwin", "Linux")), "")
        if not self.system:
            script = base64.b64encode(FIND_WINDOWS.encode("utf-16-le")).decode()
            _, out = self._run("look", f"powershell -NoProfile -NonInteractive -EncodedCommand {script}")
            lines = [x.strip() for x in out.splitlines() if x.strip()]
            self.system = "Windows" if "Windows" in lines else ""
        if not self.system:
            raise SpoolError(f"{self.target} isn't a Mac, a Windows PC or a Linux computer, or it runs no commands over ssh")
        self.python = next((x for x in lines if x.startswith("/") or re.match(r"[A-Za-z]:\\", x)), "")
        if not self.python:
            raise SpoolError(f"{self.target} has no Python 3.11 or later (loom looked beyond the system's own, too). Install it there first")
        return self.system

    @property
    def windows(self) -> bool:
        return self.system == "Windows"

    def far(self, op: str) -> str:
        """The command that runs one operation there. Windows gets one that cmd and PowerShell both read the same way: whichever
        its sshd starts, there is no quote, `$` or `%` in it to read differently."""
        if self.windows:
            return f"{self.python} -c \"exec(bytes.fromhex('{BOOT.encode().hex()}'))\" {op}"
        return f"{shlex.quote(self.python)} -c {shlex.quote(BOOT)} {op}"

    def call(self, op: str, feed=None, **req) -> dict:
        code = FAR_SOURCE.read_bytes()

        def send(w):
            w.write(b"%d\n" % len(code) + code + json.dumps({"op": op, **req}).encode() + b"\n")
            if feed:
                feed(w)
            w.flush()
        rc, out = self._run(op, self.far(op), send)
        line = next((x for x in out.splitlines() if x.startswith(F.MARK)), None)
        if line is None:
            raise SpoolError(f"{self.target} stopped during `{op}` (exit {rc})")
        d = json.loads(line[len(F.MARK):])
        if "far" in d:
            raise SpoolError(f"on {self.target}: {d['far']}")
        return d["ok"]

    def pull(self, wanted: list[str], sink, **req) -> list[str]:
        """Files from there: `sink(name, size, read)` for each. Returns the names that are gone."""
        code, end, out = FAR_SOURCE.read_bytes(), None, []

        def feed(w):
            with contextlib.suppress(BrokenPipeError):
                w.write(b"%d\n" % len(code) + code + json.dumps({"op": "give", **req}).encode() + b"\n")
                for p in wanted:
                    w.write(json.dumps({"p": p}).encode() + b"\n")
                w.write(b'{"end": true}\n')
                w.close()
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errs:
            p = subprocess.Popen(self.argv(self.far("give")), stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=errs)
            try:
                feed(p.stdin)
                started = False
                while line := p.stdout.readline():
                    text = line.decode("utf-8", "replace").strip()
                    if text.startswith(F.MARK):
                        end = json.loads(text[len(F.MARK):])
                    elif text == F.GIVE:
                        started = True
                    elif started and text:
                        e = json.loads(line)
                        if e.get("end"):
                            started = False
                        else:
                            sink(e["p"], e["s"], p.stdout.read)
            except (BaseException) as exc:
                p.kill()
                if not isinstance(exc, (EOFError, ValueError)):
                    raise
            finally:
                p.stdout.close()
                with contextlib.suppress(OSError):
                    p.stdin.close()
                p.wait()
            errs.seek(0)
            err = errs.read()
        self._note("give", p.returncode, err)
        if p.returncode == 255 or end is None:
            raise SpoolError(self._why(err) if p.returncode == 255 else f"{self.target} stopped during `give` (exit {p.returncode})")
        if "far" in end:
            raise SpoolError(f"on {self.target}: {end['far']}")
        return end["ok"]["gone"]


class SameComputer(Ssh):
    """Another folder of this computer, worked the same way with no ssh in between."""

    def __init__(self, target: str, batch: bool, log: Path | None = None):
        self.target, self.log, self.dir = HERE, log, ""
        self.system, self.python = F.platform.system(), sys.executable

    def far(self, op: str) -> str:
        return op

    def argv(self, command: str) -> list[str]:
        return [sys.executable, "-c", BOOT, command]


def connect(target: str, batch: bool, log: Path | None = None) -> Ssh:
    return (SameComputer if target == HERE else Ssh)(target, batch, log)


# ---------------------------------------------------------------- what is here

class Here:
    """This copy: its folders, files, repos and worktrees."""

    def __init__(self, loom):
        self.loom, self.root = loom, loom.root.resolve()
        self.tops, self.specs = [str(self.root)], []
        for r in loom.repos():
            raw = loom.c("git", "worktree_dir", None) if r.is_hub else r.settings.get("worktree_dir")
            if raw and (Path(raw).is_absolute() or raw.startswith("/")):
                raise SpoolError(f"`worktree_dir` is an absolute path, which won't exist on another computer. Make it relative "
                                 f"in .orchestrator/config.toml ({r.name if not r.is_hub else '[git]'})")
            wt = loom.wt_root(r)
            if wt == self.root or wt in self.root.parents:
                raise SpoolError("`worktree_dir` is a folder that holds the project itself, so other projects would be copied too. "
                                 "Give the worktrees a folder of their own")
            if self.root in wt.parents or str(wt) in self.tops:
                continue
            default = r.is_hub and wt == (self.root / f"../{self.root.name}.weave").resolve()
            self.tops.append(str(wt))
            self.specs.append("../{name}.weave" if default else F.under(wt, self.root))
        self._hash: dict[str, tuple] = {}
        self.leave: set[str] = set()                            # files that stay behind, for a Test copy (switch.py)
        self.stay = None                                        # what says so, asked again for every listing
        self.system, self.far = F.platform.system(), ""         # `far`: the system of the computer it goes to, once known

    def look(self) -> None:
        self.walks = [F.walk(t, i == 0) if os.path.isdir(t) else None for i, t in enumerate(self.tops)]
        self.skipped = [f"{i}/{r}" for i, w in enumerate(self.walks) if w for r in w["skipped"]]
        self.special = [f"{i}/{r}" for i, w in enumerate(self.walks) if w for r in w["special"]]
        self.unreadable = [f"{i}/{r}" for i, w in enumerate(self.walks) if w for r in w["unreadable"]]
        self.repos, self.outside, claimed = {}, [], set()
        for i, w in enumerate(self.walks):
            for rel in (w or {}).get("repos", []):
                key = f"{i}/{rel}"
                raw = F.git(F.at(self.tops, key), "worktree", "list", "--porcelain", "-z", check=False)
                if raw is None:
                    continue          # an empty or broken `.git`: it travels as files
                self.repos[key] = []
                for p in [x[9:] for x in raw.split("\0") if x.startswith("worktree ")][1:]:
                    k = self.key(p)
                    if k:
                        self.repos[key].append(k)
                        claimed.add(k)
                    elif os.path.isdir(p):
                        n = (F.git(p, "status", "--porcelain", check=False) or "").count("\n")
                        self.outside.append((p, n))
        self.strays = [f"{i}/{r}" for i, w in enumerate(self.walks) for r in (w or {}).get("linked", [])
                       if f"{i}/{r}" not in claimed and not self._submodule(f"{i}/{r}")]

    def key(self, path: str) -> str | None:
        p = os.path.realpath(path)
        for i, t in enumerate(self.tops):
            with contextlib.suppress(ValueError):           # on Windows, another drive
                rel = F.under(p, os.path.realpath(t))
                if os.path.isdir(p) and rel.split("/")[0] != "..":
                    return f"{i}/{rel}"
        return None

    def submodules(self) -> list[str]:
        return [k for i, w in enumerate(self.walks) for r in (w or {}).get("linked", []) if self._submodule(k := f"{i}/{r}")]

    def _submodule(self, key: str) -> bool:
        with contextlib.suppress(OSError):
            text = T.read(Path(F.at(self.tops, key), ".git"), "replace")
            return "/modules/" in text or not os.path.isabs(text.partition(":")[2].strip())
        return False

    def total(self) -> tuple[int, int]:
        fs = [v for w in self.walks if w for v in w["files"].values() if v[0] == "f"]
        return len(fs), sum(v[2] for v in fs)

    def out_links(self) -> list[str]:
        out = []
        for i, w in enumerate(self.walks):
            for rel, v in (w or {"files": {}})["files"].items():
                if v[0] == "l" and not F.in_git(rel):
                    to = os.path.realpath(os.path.join(self.tops[i], rel))
                    if not any(to == t or to.startswith(t + os.sep) for t in map(os.path.realpath, self.tops)):
                        out.append(f"{i}/{rel}")
        return out

    @property
    def other(self) -> bool:
        """It goes to another kind of system, so what is built for this one stays behind."""
        return bool(self.far) and self.far != self.system

    def loose_links(self) -> list[str]:
        """Links git doesn't track. A tracked one becomes the small file git makes of it on Windows; these can't be made there."""
        if self.far != "Windows":
            return []
        out = []
        for i, w in enumerate(self.walks):
            links = [r for r, v in (w or {"files": {}})["files"].items() if v[0] == "l"]
            tracked = set()
            for c in [*w["repos"], *w["linked"]] if links else []:
                rows = (F.git(F.at(self.tops, f"{i}/{c}"), "ls-files", "-s", "-z", check=False) or "").split("\0")
                tracked |= {("" if c == "." else c + "/") + x.partition("\t")[2] for x in rows if x.startswith("120000 ")}
            out += [f"{i}/{r}" for r in links if r not in tracked]
        return out

    def stops_for(self, d: dict) -> list[str]:
        """Names and paths the other system can't hold."""
        out, rels = [], [f"{i}/{r}" for i, w in enumerate(self.walks) for r in (w or {"files": {}})["files"]]
        if self.system == "Linux" and self.far in ("Darwin", "Windows"):
            low: dict[str, str] = {}
            if clash := [far_label(r) for r in rels if low.setdefault(r.lower(), r) != r]:
                out.append(f"{'a Mac' if self.far == 'Darwin' else 'Windows'} can't hold two names that differ only in upper and lower case: {names(clash)}")
        if self.far == "Windows" and self.other:
            if bad := [far_label(r) for r in rels if any(BAD_NAME.search(x) for x in r.split("/"))]:
                out.append(f"Windows can't hold these names; rename them first: {names(bad)}")
            room = 259 - len(".incoming-123456789012/0") if not d["long"] else 32000
            if long := [far_label(r) for r in rels if len(d["folder"]) + len(r) > room]:
                out.append(f"Windows holds paths of up to 259 characters, and these would be longer: {names(long, 4)}. Name a shorter folder with `--to COMPUTER:FOLDER`, "
                           "or turn on long paths there (LongPathsEnabled)")
        return out

    def stops(self) -> list[str]:
        """What must be put right before a Move."""
        out = []
        if not (self.root / ".git").is_dir():
            out.append("this folder is itself a git worktree or submodule; run it from the main checkout")
        for key, wts in self.repos.items():
            path = F.at(self.tops, key)
            what = "the project" if key == "0/." else far_label(key)
            for k in [key, *wts]:
                gd = (F.git(F.at(self.tops, k), "rev-parse", "--absolute-git-dir", check=False) or "").strip()
                for f, why in (("index.lock", "a git command is running, or left index.lock behind"), ("MERGE_HEAD", "an unfinished merge"),
                               ("rebase-merge", "an unfinished rebase"), ("rebase-apply", "an unfinished rebase"),
                               ("CHERRY_PICK_HEAD", "an unfinished cherry-pick"), ("REVERT_HEAD", "an unfinished revert")):
                    if gd and os.path.lexists(os.path.join(gd, f)):
                        out.append(f"{'the project' if k == '0/.' else far_label(k)}: {why}")
            alt = os.path.join(path, ".git", "objects", "info", "alternates")
            if os.path.exists(alt) and os.path.getsize(alt):
                out.append(f"{what} borrows git objects from another folder; run `git repack -a -d`, then delete .git/objects/info/alternates")
        if closed := self.closed():
            out.append(f"loom can't read {names(map(far_label, closed))}")
        return out

    def closed(self) -> list[str]:
        """What should go along and can't be read."""
        return [k for k in self.unreadable if k not in self.leave]

    def uses_lfs(self) -> bool:
        for key in self.repos:
            if (F.git(F.at(self.tops, key), "grep", "-lI", "filter=lfs", "--", "*.gitattributes", ".gitattributes", check=False) or "").strip():
                return True
        return False

    def mirrors(self) -> list[str]:
        return [k for k in self.repos if (F.git(F.at(self.tops, k), "config", "--get-regexp", r"^remote\..*\.mirror$", check=False) or "").strip()]

    def hash_of(self, path: str, v: list) -> str:
        """SHA-256, read again only when the file's size, time or identity changed."""
        st = os.lstat(path)
        sig = (st.st_size, st.st_mtime_ns, st.st_ino, st.st_ctime_ns)
        if (old := self._hash.get(path)) and old[0] == sig:
            return old[1]
        self._hash[path] = (sig, h := F.digest(path))
        return h

    def listing(self) -> dict[str, dict]:
        """Every file that travels: {"<folder number>/<path>": {p, k, m, s, t, l, h}}."""
        self.look()
        if self.stay:
            self.leave = self.stay()
        if closed := self.closed():
            raise SpoolError(f"loom can't read {names(map(far_label, closed))}")
        again = set()             # Ticket worktrees whose dependencies stay behind run their setup again (ADR-0016)
        for wts in self.repos.values():
            for k in wts:
                if self.other or any(s.startswith(k + "/") for s in self.skipped):
                    gd = (F.git(F.at(self.tops, k), "rev-parse", "--absolute-git-dir", check=False) or "").strip()
                    if gd and (g := self.key(gd)):
                        again.add(f"{g}/{F.SETUP_MARKER}")
        out, again = {}, again | set(self.loose_links())
        for i, w in enumerate(self.walks):
            if not w:
                continue
            st = os.stat(self.tops[i])
            out[str(i)] = {"p": str(i), "k": "d", "m": 0o755 if system.WINDOWS else st.st_mode & 0o777, "s": 0, "t": st.st_mtime_ns, "l": "", "h": ""}
            for rel, v in w["files"].items():
                p = f"{i}/{rel}"
                if p in again or p in self.leave:
                    continue
                try:
                    h = self.hash_of(os.path.join(self.tops[i], rel), v) if v[0] == "f" else ""
                    s = F.size_of(os.path.join(self.tops[i], rel)) if v[0] == "f" else 0
                except OSError:
                    continue      # gone since it was listed; the next round settles it
                out[p] = {"p": p, "k": v[0], "m": v[1], "s": s, "t": v[3], "l": v[4], "h": h}
        return out

    def facts(self) -> list[dict]:
        def at(k: str) -> dict:
            pre = k[:-1] if k.endswith("/.") else k + "/"
            return F.checkout_facts(F.at(self.tops, k), {x[len(pre):] for x in self.leave if x.startswith(pre)})
        out = []
        for key, wts in self.repos.items():
            path = F.at(self.tops, key)
            out.append({"at": key, "autocrlf": (F.git(path, "config", "core.autocrlf", check=False) or "").strip(), "refs": F.refs_of(path), "stashes": F.stashes(path), "main": at(key),
                        "worktrees": [{"at": k, "name": os.path.basename(F.git(F.at(self.tops, k), "rev-parse", "--absolute-git-dir").strip()), **at(k)} for k in wts]})
        return out


BAD_NAME = re.compile(r'[<>:"|?*\\\x00-\x1f]|[. ]$|^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)', re.I)      # what Windows refuses in a name


# ---------------------------------------------------------------- outside files (option C)

HOME_RE = r"(~|\$HOME|\$\{HOME\})/\.[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*"
NOT_SECRETS = {".bashrc", ".zshrc", ".profile", ".bash_profile", ".zprofile", ".cache", ".local", ".config", ".weave", ".claude", ".agents",
               ".codex", ".hermes", ".gemini", ".cursor", ".npm", ".nvm", ".cargo", ".rustup", ".pyenv", ".vscode", ".Trash", ".DS_Store", ".docker"}
TOOLS = (  # a sign in tracked files that a tool is used, and where its settings live
    ("AWS", r'provider "aws"|AWS_PROFILE|boto3|@aws-sdk|aws-sdk', "~/.aws"),
    ("Google Cloud", r'provider "google"|google-cloud|@google-cloud|GOOGLE_APPLICATION_CREDENTIALS', "~/.config/gcloud"),
    ("Azure", r'provider "azurerm"|@azure/|azure-identity', "~/.azure"),
    ("Kubernetes", r"\bkubectl\b|\bhelm (install|upgrade)\b|KUBECONFIG", "~/.kube/config"),
)


def short(path: Path | str) -> str:
    for h in (os.path.expanduser("~"), os.path.realpath(os.path.expanduser("~"))):
        if str(path).startswith(h + os.sep):
            return "~" + F.slash(str(path)[len(h):])
    return F.slash(str(path))


def outside_signs(loom) -> tuple[list[tuple[str, str]], list[str]]:
    """([(path under home, why)], [paths elsewhere]) the project seems to use. No outside file is opened."""
    found, elsewhere = {}, []
    roots = [r.path for r in loom.repos()]
    for root in roots:
        for f in runtime.files_of(root):
            with contextlib.suppress(OSError):
                for n, line in enumerate(T.read(root / f, "replace").splitlines(), 1):
                    if not (m := re.match(r"\s*(?:-\s*|env_file:\s*|source:\s*|file:\s*)[\"']?((?:~|\$HOME|\$\{HOME\}|\.\.|/)[^:\"'\s]*)", line)):
                        continue
                    p = re.sub(r"^(\$HOME|\$\{HOME\}|~)", lambda _: os.path.expanduser("~"), m[1])
                    p = os.path.realpath(os.path.join(root / Path(f).parent, p))
                    if p == str(loom.root) or p.startswith(str(loom.root) + os.sep) or p.endswith("docker.sock"):
                        continue
                    if short(p).startswith("~/") and os.path.exists(p):
                        found.setdefault(short(p), f"{f}:{n} mounts or reads it")
                    elif not short(p).startswith("~/"):
                        elsewhere.append(p)
        for line in (F.git(root, "grep", "-nIoE", HOME_RE, "--", ".", ":!*.md", ":!.orchestrator", check=False) or "").splitlines():
            f, n, p = line.split(":", 2)
            p = re.sub(r"^(\$HOME|\$\{HOME\})", "~", p).rstrip("./")
            if p.split("/")[1] not in NOT_SECRETS and os.path.exists(os.path.expanduser(p)):
                found.setdefault(p, f"{f}:{n} names it")
        for tool, rx, p in TOOLS:
            if os.path.exists(os.path.expanduser(p)) and \
                    (F.git(root, "grep", "-lIE", rx, "--", ".", ":!*.md", ":!.orchestrator", check=False) or "").strip():
                found.setdefault(p, f"the project uses {tool}")
    keep = {p: w for p, w in found.items() if not any(p.startswith(q + "/") for q in found)}
    return sorted(keep.items()), sorted(set(elsewhere))


def gather(loom, also: list[str]) -> tuple[list[dict], list[str]]:
    """The files behind `--also`: [{path (as ~/…), src, mode, size}], and what can't be taken."""
    home, out, left = os.path.realpath(os.path.expanduser("~")), {}, []
    for raw in also:
        top = os.path.abspath(os.path.expanduser(raw))
        real = os.path.realpath(top)
        if not os.path.lexists(top):
            raise SpoolError(f"{raw} doesn't exist")
        if real == str(loom.root) or real.startswith(str(loom.root) + os.sep) or str(loom.root).startswith(real + os.sep):
            raise SpoolError(f"{raw} is part of the project folder, or holds it")
        if not real.startswith(home + os.sep):
            raise SpoolError(f"{raw} isn't under your home folder; copy it yourself")
        got = [real] if os.path.isfile(real) else [os.path.join(b, f) for b, _, fs in os.walk(real) for f in fs]
        if len(got) > MAX_ALSO:
            raise SpoolError(f"{raw} holds {len(got)} files; name the ones the project needs (at most {MAX_ALSO})")
        for p in got:
            name = "~/" + F.under(p, home)
            if os.path.islink(p) or not os.path.isfile(p) or not os.access(p, os.R_OK):
                left.append(name)
                continue
            st = os.stat(p)
            out[name] = {"path": name, "src": p, "mode": 0o600 if system.WINDOWS else st.st_mode & 0o777, "size": st.st_size, "t": st.st_mtime_ns}
    return [out[k] for k in sorted(out)], left


# ---------------------------------------------------------------- Docker volumes (option B)

def volumes_here(loom) -> dict:
    """The named volumes of the project's Compose stacks, and what can't travel. Only names are read from compose."""
    out = {"take": [], "external": [], "unnamed": 0, "other": [], "running": {}, "projects": []}
    if not (docker := shutil.which("docker")):
        return out
    seen, projects = set(), set()
    for r in loom.repos():
        spots = [(r.path, None)] + [(w, loom.project_of(w, r)) for w in workspace.worktrees(r.path) if w.is_dir() and loom.worktree_of(w, r)]
        for path, project in spots:
            for f in runtime.files_of(path):
                env = dict(os.environ, **({"COMPOSE_PROJECT_NAME": project} if project and loom.isolate else {}))
                try:
                    q = subprocess.run([docker, "compose", "-f", str(path / f), "--profile", "*", "config", "--format", "json"], cwd=path / Path(f).parent,
                                       env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
                    d = json.loads(q.stdout) if q.returncode == 0 else {}
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    d = {}
                if d.get("name"):
                    projects.add(d["name"])
                for v in (d.get("volumes") or {}).values():
                    n = (v or {}).get("name", "")
                    if not n or n in seen:
                        continue
                    seen.add(n)
                    info = F.volume(n)
                    if info is None:
                        continue          # declared, never made
                    if v.get("external"):
                        out["external"].append(n)
                    elif info["driver"] != "local" or info["options"]:
                        out["other"].append(n)
                    else:
                        out["take"].append({"name": n, "labels": info["labels"], "project": d["name"]})
    for v in out["take"]:
        if c := F.users(v["name"]):
            out["running"][v["name"]] = c
    for p in projects:
        r = F.docker("volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={p}")
        out["unnamed"] += sum(1 for x in F.decode(r.stdout).split() if re.fullmatch(r"[0-9a-f]{64}", x))
    out["projects"] = sorted(projects)
    return out


def stop_lines(vols: dict) -> list[str]:
    ps = sorted({v["project"] for v in vols["take"] if v["name"] in vols["running"]})
    return [f"docker compose -p {p} stop" for p in ps]


# ---------------------------------------------------------------- Sessions

def left_on_workers(loom, api) -> list[str]:
    """Paused Tickets whose Session left files on another Machine (v0.21): a Move can't see those."""
    out = []
    for rec, t in ((rec, t) for rec in loom.every_record() for t in rec.tickets().values()):
        if t.state in {"PAUSED", "REWORK", "BLOCKED"}:
            for role in ("implementer", "test-author"):
                s = api.session_of(rec, t, role)
                if s.get("kept"):
                    out.append(f"{rec.mark(t.id)}: {s['kept']} still on {s.get('machine') or 'its Machine'}")
    return out


def settle_sessions(loom, api) -> None:
    """Every record's Sessions: a Move takes the whole Hub (ADR-0035)."""
    if loom.split and (now := leads.running(loom, ask=True)):
        raise SpoolError(f"the Lead of {', '.join(x.place for x, _ in now)} is still at work, so nothing was copied. Ask it to stop "
                         "(`weave lead <place> --leave`), or close its Session, then run this again")
    for rec in loom.every_record():
        settle_record(rec, api)


def settle_record(loom, api) -> None:
    """Collect the Sessions that ended; ask about those loom can't check; stop for any that runs."""
    rows = api.open_sessions(loom)
    if rows:
        api.collect(loom, [x["id"] for x in rows], ended={x["id"] for x in rows if x["state"] == "ended"})
        rows = api.open_sessions(loom)
    closed = []
    for x in rows:
        if x["state"] == "unknown" and ask(f"loom can't check {api.session_text(x)}. Is it closed?"):
            api.session_closed(loom, x)
            closed.append(x["id"])
    if closed:
        api.collect(loom, closed, ended=set(closed))
    if rows := [x for x in api.open_sessions(loom) if x["state"] != "ended"]:
        raise SpoolError("a Session is still running, so nothing was copied. Wait for it, or close it, then run this again:\n"
                         + "\n".join(f"  {api.session_text(x)}" for x in rows))


# ---------------------------------------------------------------- the Split record and snapshot

def plan_files(loom) -> list[str]:
    """Every plan file weave reads, relative to the project folder."""
    root, out = loom.root, set()
    for rec in loom.every_record()[1:]:      # each Child repo's own record (ADR-0035), by its path in the project
        out |= {(rec.root / f).relative_to(root).as_posix() for f in plan_files(rec)}
    for g in ("weave-map.md", "PROGRESS.md", "features/*/spec.md", "features/*/change-*.md", "features/*/feature.md", "features/*/issues/*.md", "lead-note*.md", *(["tasks/*.md", "leads/*.md"] if loom.split else [])):
        out |= {p.relative_to(root).as_posix() for p in loom.orch.glob(g)}
    for p in external.tracker_plans(root):
        out |= {t["path"] for t in p["tickets"]} | {f"{p['path']}/map.md"}
    for p in loom.filed().values():
        out.add(p.relative_to(root).as_posix())
    if st := areas.load(root):
        out |= {e.file for a in st.areas for e in a.entries} | {a.index for a in st.areas}
    return sorted(f for f in out if (root / f).is_file() and not (root / f).is_symlink())


def secretish(rel: str) -> bool:
    return bool(wtsetup.secret_names([rel]))


def ignored(repo: Path | str, rels: list[str]) -> set[str]:
    if not rels:
        return set()
    out = F.git(repo, "check-ignore", "-z", "--stdin", stdin=F.encode("\0".join(rels) + "\0"), check=False) or ""
    return {x for x in out.split("\0") if x}


def snapshot(checkout: str, ref: str, mid: str, parents: list[str], force: list[str]) -> list[str]:
    """One checkout as a commit no branch shows, made with an index of its own. Returns what it leaves out."""
    index = (F.git(checkout, "rev-parse", "--path-format=absolute", "--git-path", "index") or "").strip()
    quiet = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.safecrlf=false")
    with tempfile.TemporaryDirectory() as d:
        env = {"GIT_INDEX_FILE": os.path.join(d, "index"), "GIT_LITERAL_PATHSPECS": "1"}
        if os.path.exists(index):
            shutil.copyfile(index, env["GIT_INDEX_FILE"])
        z = lambda *a: [x for x in F.git(checkout, *a).split("\0") if x]  # noqa: E731
        secret = sorted({f for f in z("ls-files", "-z") if secretish(f)})
        new, left = [], list(secret)
        for f in z("ls-files", "-z", "--others", "--exclude-standard"):
            if f.endswith("/"):
                continue              # another repo in here has its own snapshot
            p = os.path.join(checkout, f)
            if secretish(f) or (os.path.isfile(p) and not os.path.islink(p) and os.path.getsize(p) > BIG):
                left.append(f)
            else:
                new.append(f)
        feed = lambda xs: F.encode("\0".join(xs) + "\0")  # noqa: E731
        if secret:                    # out of the index first, so their text never becomes a git object
            F.git(checkout, *quiet, "update-index", "-z", "--force-remove", "--stdin", stdin=feed(secret), env=env)
        F.git(checkout, *quiet, "add", "-u", env=env)
        if new:
            F.git(checkout, *quiet, "add", "--pathspec-from-file=-", "--pathspec-file-nul", stdin=feed(new), env=env)
        if force:
            F.git(checkout, *quiet, "add", "-f", "--pathspec-from-file=-", "--pathspec-file-nul", stdin=feed(force), env=env)
        tree = F.git(checkout, *quiet, "write-tree", env=env).strip()
    who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "weave"), ("EMAIL", "weave@localhost"))}
    commit = F.git(checkout, "commit-tree", tree, *[x for p in parents for x in ("-p", p)], "-m", f"weave: the project when it moved ({mid})", env=who).strip()
    F.git(checkout, "update-ref", ref, commit)
    return left


def make_split(loom, here: Here, mid: str, ends: list[str], extras: list[dict], no_snap: set[str]) -> list[str]:
    """Write this Move's snapshots and record. Returns notes for the user."""
    plans = plan_files(loom)
    rec = {"v": 1, "id": mid, "at": today(), "ends": ends, "repos": {}, "plans": {}, "events": F.event_count(str(loom.root)),
           "files": {}, "outside": {}, "left_out": []}
    kids = {rec.root.relative_to(loom.root).as_posix() + "/": rec for rec in loom.every_record()[1:]}
    if loom.split:                      # how many events each Child repo's own record holds
        rec["records"] = {p: F.event_count(str(r.root)) for p, r in kids.items()}
    said, hidden = [], set()
    for r in loom.repos():
        mine = [f for f in plans if workspace.repo_for(loom.root, f).name == r.name]
        cut = len(r.prefix)
        hidden |= {r.prefix + f for f in ignored(r.path, [f[cut:] for f in mine]) if not F.weaves(r.prefix + f, kids)}
    for key, wts in here.repos.items():
        path = F.at(here.tops, key)
        F.drop_snapshots([path], mid)
        refs = F.refs_of(path)
        rec["repos"][key] = {"refs": refs, "stashes": F.stashes(path), "heads": {}, "snapshots": {}}
        heads = [F.checkout_facts(F.at(here.tops, k)) for k in (key, *wts)]
        rec["repos"][key]["heads"] = {k: h["head"] for k, h in zip((key, *wts), heads)}
        if key in no_snap:
            said.append(f"{far_label(key) if key != '0/.' else 'the project'}: no private snapshot, as you chose (it has a mirror remote)")
            continue
        tips = [v for k, v in refs.items() if k.startswith("refs/heads/")] + rec["repos"][key]["stashes"] + [h["head"] for h in heads]
        parents = list(dict.fromkeys(x for x in tips if x))
        used = set()
        for k in (key, *wts):
            name = base = "main" if k == key else re.sub(r"[^A-Za-z0-9_-]+", "-", k.rsplit("/", 1)[-1]).strip("-") or "worktree"
            n = 2
            while name in used:
                name, n = f"{base}-{n}", n + 1
            used.add(name)
            ref = f"{F.SPLIT_REFS}{mid}/{name}"
            pre = "" if k == "0/." else k.partition("/")[2] + "/"
            force = [f[len(pre):] for f in plans if f.startswith(pre) and F.weaves(f[len(pre):])] if k == "0/." or pre in kids else []
            try:
                left = snapshot(F.at(here.tops, k), ref, mid, parents, force)
            except Far as exc:
                said.append(f"{far_label(k) if k != '0/.' else 'the project'}: no private snapshot of its uncommitted edits ({exc})")
                continue
            rec["repos"][key]["snapshots"][k] = ref
            rec["left_out"] += [f"{k}/{f}".replace("/./", "/") for f in left]
        rec["repos"][key]["refs"] = {a: b for a, b in F.refs_of(path).items() if not a.startswith(F.SPLIT_REFS)}
    for f in plans:
        if f not in hidden and not secretish(f):
            rec["plans"][f] = T.read(loom.root / f, "surrogateescape")
    for p, e in here.listing().items():
        rel = p.partition("/")[2]
        if e["k"] == "d" or not rel or F.in_git(rel) or p.startswith("0/.orchestrator/moves/"):
            continue
        rec["files"][p] = [e["s"], e["h"] if e["k"] == "f" else "link:" + e["l"]]
    for x in extras:
        rec["outside"][x["path"]] = [x["size"], F.digest(x["src"])]
    rec["links_left"] = [*here.loose_links(), *sorted(here.leave)]
    if here.leave:
        rec["tracked"] = True          # what git ignores was left behind, so it doesn't count as a change in either copy
    d = loom.orch / "moves"
    d.mkdir(mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    F.save(str(d / f"{mid}.json"), rec)
    return said


def forget(loom, here: Here, mid: str) -> None:
    """Drop the record and snapshots of a Move that never put anything in place."""
    F.drop_snapshots([F.at(here.tops, k) for k in here.repos], mid)
    (loom.orch / "moves" / f"{mid}.json").unlink(missing_ok=True)


# ---------------------------------------------------------------- the plan

def far_plan(loom, here: Here, ssh: Ssh, folder: str, vols: dict | None, api) -> tuple[dict, list[str], list[str]]:
    """(facts, stops, lines) about the other computer."""
    here.far = ssh.find()
    if here.other:
        vols = None
    d = ssh.call("probe", folder=folder, wts=here.specs, docker=vols is not None)
    lines, stops = [], here.stops_for(d)
    if not d["git"]:
        how = {"Darwin": "`xcode-select --install`", "Windows": "https://git-scm.com"}.get(here.far, "with its package manager")
        stops.append(f"install git on {ssh.target} first ({how})")
    ver = api.version
    if ssh.target == HERE:
        pass                       # the weave that runs this is the one that runs there
    elif not d["weave"]:
        stops.append(f"install weave {ver} on {ssh.target} first, as weave's README says")
    elif ver not in d["weave"]:
        stops.append(f"{ssh.target} has weave {', '.join(sorted(d['weave']))} and this computer has {ver}; make them the same")
    need = here.total()[1]
    if d["free"] < need * 1.1:
        stops.append(f"{ssh.target} has {size(d['free'])} free, and the project needs {size(need)}")
    if not d["writable"]:
        stops.append(f"the folder that would hold {d['folder']} can't be written over SSH. macOS often blocks Documents, Desktop and "
                     f"Downloads: name another folder with `--to {ssh.target}:~/Projects/{here.root.name}`")
    if d.get("git") and not d.get("identity"):
        lines.append(f"git on {ssh.target} has no user.email yet; set it there before committing")
    if d.get("git") and not d.get("lfs") and here.uses_lfs():
        stops.append(f"this project uses Git LFS; install git-lfs on {ssh.target} first")
    if vols is not None and vols["take"]:
        if not d["docker"]:
            stops.append(f"Docker isn't running on {ssh.target}, so the volumes can't be copied there")
        elif (mine := F.docker_ok()) and mine != d["docker"]:
            lines.append(f"warning: {ssh.target} has another processor type ({d['docker']}, here {mine}). A database's files may not open there")
        if os.path.basename(d["folder"]) != here.root.name:
            stops.append("Docker volumes are named after the project folder, so with `--volumes` it must keep its name")
        if d["docker"]:
            info = ssh.call("volinfo", names=[v["name"] for v in vols["take"]])
            for n, held in info["there"].items():
                lines.append(f"volume {n} exists on {ssh.target}; it is copied to a dated name first")
                if held:
                    stops.append(f"volume {n} on {ssh.target} is held by {names(held)}; remove those containers there first (their volumes stay)")
    if d["there"] is not None:
        more, other = there_lines(here, d, ssh.target)
        lines += more
        stops += other
    mine = F.load(str(loom.orch / "moves" / "pending.json"))
    lines += [f"left from an earlier Move on {ssh.target}: {n} (it holds secrets; delete it when you're sure)" for n in d["leftovers"]
              if not (mine.get("stage") == "copying" and n.endswith(f".incoming-{mine['id']}"))]
    return d, stops, lines


def left_behind(here: Here, vols: dict | None) -> list[str]:
    """What stays here because the other computer runs another system, in words."""
    if not here.other:
        return []
    out = []
    if here.skipped:
        out.append(f"installed packages, which the project's setup steps bring back: {names(map(far_label, here.skipped))}")
    if held := [v["name"] for v in (vols or {}).get("take", [])]:
        out.append(f"Docker volumes: {names(held)}. Their data may not open on another system; export it with the database's own tool if you need it")
    if links := here.loose_links():
        out.append(f"links Windows can't hold: {names(map(far_label, links))}")
    return out


def there_lines(here: Here, d: dict, target: str) -> tuple[list[str], list[str]]:
    """What the copy already there has that this one lacks."""
    t, lines = d["there"], [f"{d['folder']} already exists on {target}"]
    mine = (F.git(here.root, "rev-list", "--max-parents=0", "--all", check=False) or "").split()
    if not t["repo"] or (mine and t["roots"] and not set(mine) & set(t["roots"])):
        return lines, [f"{d['folder']} on {target} is another project, or no project at all. Name another folder: `--to {target}:FOLDER`"]
    if t["move"].get("role") == "old":
        lines.append("  it is the old copy of an earlier Move, " + ("unchanged since" if t["unchanged"] else "and it has changed since"))
    for key, refs in t["refs"].items():
        if key in here.repos:
            path = F.at(here.tops, key)
            lost = [r.removeprefix("refs/heads/") for r, sha in refs.items()
                    if not r.startswith("refs/remotes/") and F.git(path, "cat-file", "-e", sha, check=False) is None]
        else:
            lost = [r.removeprefix("refs/heads/") for r in refs if r.startswith("refs/heads/")]
        if lost:
            lines.append(f"  commits only there, on: {names(sorted(lost))}" + ("" if key == "0/." else f" (in {far_label(key)})"))
    for key, n in t["dirty"].items():
        lines.append(f"  {many(n, 'uncommitted file')} there" + ("" if key == "0/." else f" in {far_label(key)}"))
    have = {f"{i}/{r}" for i, w in enumerate(here.walks) if w for r in w["files"]}
    only = sorted(f for f in t["files"] if f not in have and not f.startswith("0/.orchestrator/"))
    if only:
        lines.append(f"  {many(len(only), 'file')} only there: {names(map(far_label, only))}")
    if len(lines) == 1:
        lines.append("  it has nothing this copy lacks")
    return lines, []


def suggest(d: dict) -> str:
    t = d.get("there")
    return "" if t is None else "in-place" if t["move"].get("role") == "old" and t["unchanged"] else "set-aside"


def default_folder(loom, folder: str) -> str:
    if folder:
        return folder
    s = short(loom.root)
    if not s.startswith("~/"):
        raise SpoolError("this project isn't under your home folder, so say where it goes: `--to COMPUTER:FOLDER`")
    return s


def here_lines(loom, here: Here, api) -> list[str]:
    n, total = here.total()
    wts = sum(len(x) for x in here.repos.values())
    dirty = sum(F.checkout_facts(F.at(here.tops, k))["dirty"] for key, ks in here.repos.items() for k in (key, *ks))
    stash = sum(len(F.stashes(F.at(here.tops, k))) for k in here.repos)
    out = [f"copies: {many(n, 'file')}, {size(total)}: {many(len(here.repos), 'repo')}, {many(wts, 'worktree')}, "
           f"{many(dirty, 'uncommitted file')}, {many(stash, 'stash', 'stashes')}, and ignored files such as .env"]
    if here.skipped:
        rows = [(F.tree_size(F.at(here.tops, k)), far_label(k)) for k in here.skipped]
        out.append(f"skips, to be installed again there: {names(f'{k} ({size(s)})' for s, k in sorted(rows, reverse=True))}")
    for p, k in here.outside:
        out.append(f"not copied: your worktree {short(p)}, outside the project" + (f" ({many(k, 'uncommitted file')})" if k else "") + "; its commits do travel")
    for k in here.strays:
        out.append(f"warning: {far_label(k)} is a worktree of a repo that isn't here; its files travel, its history doesn't")
    if links := here.out_links():
        out.append(f"links that point outside the project, copied as they are: {names(map(far_label, links))}")
    if here.special:
        out.append(f"not copied (sockets and the like): {names(map(far_label, here.special))}")
    if m := here.mirrors():
        out.append(f"note: {names('the project' if k == '0/.' else far_label(k) for k in m)} has a mirror remote, and `git push --mirror` would "
                   "send the private snapshot a Move makes. `--go` asks before making it")
    out += [f"left on another computer: {x}. This Move can't bring it; finish that Ticket first if you need it" for x in left_on_workers(loom, api)]
    return out


def plan_same(loom, api) -> None:
    """`loom spool` alone: another app on this computer."""
    if w := carried_waiting(loom):
        say(f"{many(len(w), 'secret file')} from the old computer: {names(e['path'] for e in w)}. The user puts them back in their own terminal:")
        say(f"  {loom_cmd(loom, 'copies', 'unpack')}")
    say("Moving to another app on this computer: nothing is copied, paused or locked.")
    rows = api.all_sessions(loom)
    stuck = [x for x in rows if x["route"] in ("native", "sequential", "acp", "manual", "")]
    if stuck:
        say("running Sessions the new app can't control:")
        for x in stuck:
            say(f"  {api.session_text(x)}" + (" · ends when this app closes" if x["route"] in ("native", "sequential") else ""))
    if other := [x for x in rows if x not in stuck]:
        say("running Sessions that carry on in their own app:")
        for x in other:
            say(f"  {api.session_text(x)}")
    if not rows:
        say("running Sessions: none")
    say(f"then: open {loom.root} in the other app and type /weave-run there (Codex: $weave-run, OpenCode: @weave-run)")


def plan_far(loom, a, api) -> None:
    target, folder = split_target(a.to)
    folder = default_folder(loom, folder)
    here = Here(loom)
    here.look()
    stops, lines = here.stops(), here_lines(loom, here, api)
    if chosen := switch.mine().get("default"):
        say(f"the user's default on this computer: {'a Test copy (`--test`), and the work stays here' if chosen == 'test' else 'a Move, and the work goes on there'}")
    say(f"Plan for moving {loom.root.name} to {target} (nothing has changed on either computer):")
    for x in lines:
        say(f"  {x}")
    rows = api.all_sessions(loom)
    for x in rows:
        if x["state"] == "ended":
            continue
        can = H.can_send(x["route"], x["ref"], x["via"])
        say(f"  running: {api.session_text(x)}" + ("" if can else "  (can't be messaged: wait for it, or close it)"))
    signs, elsewhere = outside_signs(loom)
    asked = {short(os.path.abspath(os.path.expanduser(p))) for p in a.also}
    vols = volumes_here(loom)
    if vols["external"]:
        say(f"  Docker volumes shared with other projects, never copied: {names(vols['external'])}")
    if vols["other"]:
        say(f"  Docker volumes kept on another drive or server, never copied: {names(vols['other'])}")
    if vols["unnamed"]:
        say(f"  warning: {many(vols['unnamed'], 'unnamed Docker volume')} of this project can't be copied. If a database keeps its data in one, "
            "give it a name in the compose file first")
    extras, left = gather(loom, a.also) if a.also else ([], [])
    if extras:
        say(f"  files from outside the project (included): {many(len(extras), 'file')}, {size(sum(x['size'] for x in extras))}: {names(x['path'] for x in extras)}")
    if left:
        say(f"  not taken (links or unreadable): {names(left)}")
    for p, why in signs:
        if p not in asked:
            say(f"  outside file the project may use: {p} ({why}) · add `--also {p}` to bring it"
                + ("; a new key on the new computer is better" if p.startswith("~/.ssh") else ""))
    if elsewhere:
        say(f"  outside your home folder, copy by hand if needed: {names(elsewhere)}")
    d = None
    with contextlib.closing(Ssh(target, batch=True)) as ssh:
        try:
            d, more, far = far_plan(loom, here, ssh, folder, vols if a.volumes else None, api)
            say(f"on {target}: {d['folder']}, {size(d['free'])} free, {TITLES[here.far]}")
            for x in far:
                say(f"  {x}")
            stops += more
        except SpoolError as exc:
            if "couldn't sign in" not in str(exc):
                raise
            say(f"on {target}: not checked. {exc} without a password, and an agent can't type one. The command below checks it all again after you sign in")
    for x in left_behind(here, vols):
        say(f"  left out, since {target} runs another system: {x}")
    if vols["take"] and not here.other:
        have = names(v["name"] for v in vols["take"])
        say(f"  Docker volumes: {have}" + (" (included)" if a.volumes else " · not included; add `--volumes` to bring them"))
        for x in stop_lines(vols):
            say(f"    stop this stack before the Move: {x}")
    if stops:
        say("before this Move can run:")
        for x in stops:
            say(f"  - {x}")
    how = a.how or (suggest(d) if d else "")
    if d and d.get("there") is not None and not a.how:
        say(f"choose: `--set-aside` renames the copy there with today's date; `--in-place` updates it and keeps a dated copy of what it "
            f"replaces. Suggested here: `--{how}`")
        if got := rejoin.offer(loom, here, d):
            say(f"both copies changed since the Move they came from (here: {names(got[1])}; there: {names(got[2])}). Both choices above leave one side's work out. "
                f"To join them instead, look at the plan first: {loom_cmd(loom, 'copies', 'join', '--to', a.to)}")
    args = ["copies", "join" if how == "rejoin" else "move", "--to", a.to, *(["--volumes"] if a.volumes and not here.other else []), *[x for p in a.also for x in ("--also", p)], *([f"--{how}"] if how and how != "rejoin" else []), "--go"]
    say("the user runs this in their own terminal, once everything above is settled:")
    say(f"  {loom_cmd(loom, *args)}")


# ---------------------------------------------------------------- the copy

def progress(done: int, total: int, t0: list) -> None:
    if time.time() - t0[0] > 3:
        t0[0] = time.time()
        say(f"  sent {size(done)} of {size(total)}")


def send(ssh: Ssh, here: Here, staging: str, want: dict, sent: dict, dirs: set, extra: dict[str, str]) -> None:
    """Bring the staging folder from `sent` to `want`."""
    gone = [k for k in (set(sent) | dirs) - set(want)]
    todo = [e for k, e in sorted(want.items(), key=lambda x: x[0].split("/"))
            if (k not in dirs if e["k"] == "d" else e["k"] == "l" or sent.get(k) != [e["s"], e["h"], e["m"]])]
    total, t0 = sum(e["s"] for e in todo), [time.time()]

    def feed(w):
        done = 0
        for k in sorted(gone, key=lambda k: -k.count("/")):
            w.write(json.dumps({"p": k, "k": "x"}).encode() + b"\n")
        for e in todo:
            w.write(json.dumps({x: e[x] for x in "pkmstl"}).encode() + b"\n")
            if e["k"] != "f":
                continue
            left = e["s"]
            with contextlib.suppress(OSError):
                with (open(extra[e["p"]], "rb") if e["p"] in extra else F.reader(F.at(here.tops, e["p"]))) as fh:
                    while left and (b := fh.read(min(F.CHUNK, left))):
                        w.write(b)
                        left -= len(b)
                        done += len(b)
                        progress(done, total, t0)
            while left:              # it shrank or went away: keep the count right; the check will say it differs
                w.write(b"\0" * min(F.CHUNK, left))
                left -= min(F.CHUNK, left)
        w.write(b'{"end": true}\n')
    ssh.call("recv", feed, staging=staging)


def check(ssh: Ssh, staging: str, want: dict, seal: bool) -> list[str]:
    def feed(w):
        for e in want.values():
            w.write(json.dumps(e).encode() + b"\n")
        w.write(b'{"end": true}\n')
    return ssh.call("check", feed, staging=staging, seal=seal)["bad"]


def as_sent(man: dict) -> dict:
    return {k: [e["s"], e["h"], e["m"]] for k, e in man.items() if e["k"] == "f"}


def differ(a: dict, b: dict) -> list[str]:
    same = lambda x, y: x and y and all(x[k] == y[k] for k in "kmslh")  # noqa: E731
    return sorted(k for k in set(a) | set(b) if not same(a.get(k), b.get(k)))


def with_extras(man: dict, extras: list[dict], mid: str, tmp: str) -> tuple[dict, dict[str, str]]:
    """The listing plus Carried secrets, which go straight into the new copy: this computer never holds a second one.
    `tmp`: a folder of the caller's for the list of their names, there until all is sent."""
    if not extras:
        return man, {}
    man, where = dict(man), {}
    base, now = "0/.orchestrator/carried", time.time_ns()
    rows = []
    for i, x in enumerate(extras):
        p = f"{base}/files/{i}"
        man[p] = {"p": p, "k": "f", "m": 0o600, "s": x["size"], "t": x["t"], "l": "", "h": F.digest(x["src"], raw=True)}
        where[p] = x["src"]
        rows.append({"n": i, "path": x["path"], "mode": x["mode"], "answer": None})
    for p in (base, f"{base}/files"):
        man[p] = {"p": p, "k": "d", "m": 0o700, "s": 0, "t": now, "l": "", "h": ""}
    listed = os.path.join(tmp, "carried.json")       # names only
    with open(listed, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"id": mid, "files": rows}, fh)
    p = f"{base}.json"
    man[p] = {"p": p, "k": "f", "m": 0o600, "s": os.path.getsize(listed), "t": now, "l": "", "h": F.digest(listed)}
    where[p] = listed
    return man, where


@contextlib.contextmanager
def only_one(loom):
    """Two `--go` at once would write into the same folder there. The lock goes with the process."""
    held = open(system.lock_file(loom.orch), "ab") if system.WINDOWS else os.open(loom.orch, os.O_RDONLY)      # Windows opens no folder
    try:
        if not system.lock(held, wait=False):
            raise SpoolError("another `weave copies move --go` is running for this project")
        yield
    finally:
        held.close() if system.WINDOWS else os.close(held)


def go(loom, a, api) -> None:
    target, folder = split_target(a.to)
    folder = default_folder(loom, folder)
    loom.ensure_gitignore()
    moves = loom.orch / "moves"
    moves.mkdir(mode=0o700, exist_ok=True)
    os.chmod(moves, 0o700)
    log, pending = moves / "log.txt", moves / "pending.json"
    here = Here(loom)
    here.look()
    if stops := here.stops():
        raise SpoolError("not yet:\n" + "\n".join(f"  - {x}" for x in stops))
    old = F.load(str(pending))
    with contextlib.closing(Ssh(target, batch=False, log=log)) as ssh:
        say(f"connecting to {target} (ssh may ask you to sign in) …")
        here.far = ssh.find()
        vols = volumes_here(loom) if a.volumes or here.other else None
        behind = left_behind(here, vols)
        if here.other:
            vols = None
        if old.get("id") and old.get("stage") == "placed" and old.get("to") == a.to and finish_only(loom, here, ssh, folder, old, pending):
            return
        if old.get("stage") == "copying" and old.get("to") == a.to:     # it may have broken off in the middle of a swap
            take_back(ssh, old["folder"], old["id"], old.get("volumes", []))
        d, stops, lines = far_plan(loom, here, ssh, folder, vols, api)
        for x in lines + [f"left out, since {target} runs another system: {x}" for x in behind]:
            say(f"  {x}")
        if vols:
            stops += [f"stop this stack first: {x}" for x in stop_lines(vols)]
        if stops:
            raise SpoolError("nothing was copied. First:\n" + "\n".join(f"  - {x}" for x in stops))
        same = old.get("id") and old.get("stage") == "copying" and old.get("to") == a.to and old.get("folder") == d["folder"]
        if old.get("id") and not same and old.get("stage") == "copying":
            forget(loom, here, old["id"])
        mid = old["id"] if same else uuid.uuid4().hex[:12]
        how = a.how
        if d["there"] is not None and not how:
            pick = suggest(d)
            how = pick if ask(f"Use the suggested way, `--{pick}` ({'rename the copy there' if pick == 'set-aside' else 'update it, keeping a dated copy of what is replaced'})?", True) \
                else ("in-place" if pick == "set-aside" else "set-aside")
            say(f"  using --{how}")
        extras, left = gather(loom, a.also) if a.also else ([], [])
        if left:
            say(f"  not taken (links or unreadable): {names(left)}")
        no_snap = {k for k in here.mirrors()
                   if not ask(f"{'The project' if k == '0/.' else far_label(k)} has a mirror remote, which would send the private snapshot on the next "
                              "`git push --mirror`. Make the snapshot anyway?")}
        settle_sessions(loom, api)
        if not loom.paused():
            api.pause(loom, "moving to another computer")
            say("paused weave here: no new Session starts")
        try:
            input("Close any editor, dev server or agent chat that uses this folder. loom can't see them. Then press Enter: ")
        except EOFError:
            raise SpoolError("no answer, so nothing was copied") from None
        F.save(str(pending), {"id": mid, "to": a.to, "folder": d["folder"], "stage": "copying", "at": today(),
                              "volumes": [v["name"] for v in (vols or {}).get("take", [])]})
        staging = F.staging_of(d["folder"], mid)
        try:
            carry(loom, here, ssh, d, mid, how or "", extras, no_snap, vols, a.to, pending, api, behind)
        except (SpoolError, Far, KeyboardInterrupt, OSError) as exc:
            stage = F.load(str(pending)).get("stage")
            why = "you stopped it" if isinstance(exc, KeyboardInterrupt) else (f"{exc.strerror}" if isinstance(exc, OSError) else str(exc))
            raise SpoolError(
                f"the Move stopped: {why}\n"
                "  - this is still the Live copy, and you can go on using it. weave is paused here; /weave-run ends that\n"
                + ("  - the new copy may already be in place. Run the same command again to finish\n" if stage == "placed" else
                   "  - running the same command again carries on from here\n" + (
                   "" if "don't delete" in why else
                   f"  - {target} may hold part of the project, secrets included, in {staging}. If you give up on this Move, delete it: "
                   f"{deleting_there(ssh, [staging])}\n"
                   + (f"  - and delete any Docker volume there whose name ends in -incoming-{mid}\n" if vols and vols["take"] else "")))
                + f"  - what ssh, git and docker said is in {log} (only you can read it)") from None


def take_back(ssh: Ssh, folder: str, mid: str, volumes: list[str]) -> None:
    staging = F.staging_of(folder, mid)
    if volumes:
        ssh.call("volundo", names=volumes, id=mid, staging=staging)
    ssh.call("undo", staging=staging)


def deleting_there(ssh: Ssh, folders: list[str]) -> str:
    """The command that deletes folders on the other computer, over ssh."""
    return f"ssh {ssh.target} {system.quote(('powershell -Command ' if ssh.windows else '') + system.deleting(folders, windows=ssh.windows).replace(chr(34), chr(39)))}"


def finish_only(loom, here: Here, ssh: Ssh, folder: str, old: dict, pending: Path) -> bool:
    """An earlier run was cut off after the new copy was in place: lock this one if nothing has changed here."""
    here.far = ssh.find()
    st = ssh.call("state", id=old["id"], folder=folder, wts=here.specs)
    done = st["id"] == old["id"] and st["checked"]
    if not done and not st["swapped"]:
        return False
    if diff := F.changed_since(F.record_of(str(loom.root), old["id"]), here.tops):
        say(f"the last Move put a copy on {ssh.target}, but this copy has changed since ({', '.join(diff)}). Starting a new Move")
        return False
    if not done or st["swapped"]:         # checked, but cut off before the new copy was told so
        ssh.call("finish", **old["finish"])
    lock(loom, here, old["id"], old["to"], old["folder"], old.get("volumes", []), old["ends"])
    pending.unlink(missing_ok=True)
    say(f"the copy on {ssh.target} was already checked, so this one is a Test copy now")
    closing(loom, here, ssh, old["folder"], old.get("before", []), old.get("carried", 0), old.get("weave", ""), old.get("python", "python3"), old.get("behind", []))
    return True


def send_volume(ssh: Ssh, name: str, mid: str) -> None:
    """One volume into a spare name there, compared entry by entry."""
    res: dict = {}

    class Framed:
        def __init__(self, w):
            self.w = w

        def write(self, b):
            self.w.write(b"%d\n" % len(b) + b)

    def feed(w):
        res.update(F.volume_out(name, Framed(w)))
        w.write(b"0\n")
    there = ssh.call("volrecv", feed, name=name, id=mid)
    if not res or there != res:
        raise SpoolError(f"Docker volume {name} arrived different")
    if F.users(name):
        raise SpoolError(f"a container started using Docker volume {name} during the copy; stop it and run this again")


def carry(loom, here: Here, ssh: Ssh, d: dict, mid: str, how: str, extras: list[dict], no_snap: set[str], vols: dict | None, to: str,
          pending: Path, api, behind: list[str]) -> None:
    """A Move: the whole project goes there, and that copy becomes the Live one."""
    folder, weave = d["folder"], d["weave"][api.version]
    names_ = [v["name"] for v in (vols or {}).get("take", [])]
    if F.load(str(pending)).get("stage") != "copying":
        raise SpoolError("another Move is under way here")

    def placed(before: list[str], finish: dict) -> None:
        F.save(str(pending), {"id": mid, "to": to, "folder": folder, "stage": "placed", "at": today(), "ends": finish["ends"], "before": before, "finish": finish,
                              "volumes": names_, "carried": len(extras), "weave": weave, "python": ssh.python, "behind": behind})
    copy = {"kind": copies.LIVE, "id": copies.new_id(), "name": switch.free(loom, switch.slug(ssh.target)), "at": today()}
    old = switch.own(loom)
    known = [*switch.live.moved(switch.listed(loom), ssh.target, ""), switch.as_test(loom, here, old, mid)]
    switch.mark.make(loom, copy, old, quiet=True)
    with tempfile.TemporaryDirectory(prefix="weave-move-") as tmp:
        got = deliver(loom, here, ssh, d, mid, how, copy, extras, no_snap, vols, placed, known=known, tmp=tmp)
    # only now is this the old copy
    lock(loom, here, mid, to, folder, names_, got["ends"], copy)
    ssh.call("unblock", folder=folder, blocked=F.op_blocked({"folder": str(loom.root)}, None)["blocked"])
    switch.mark.leave(loom, copy)
    pending.unlink(missing_ok=True)
    say(f"done: {loom.root.name} is on {ssh.target}, checked, and it is the Live copy now. This one is a Test copy")
    if got["kept"]:
        say(f"  kept there: {many(got['kept'], 'folder')} of installed dependencies")
    for name, keep in got["volumes"].items():
        say(f"  Docker volume {name} was there already; what it held is now in {keep}")
    closing(loom, here, ssh, folder, got["before"], len(extras), weave, ssh.python, behind)


def deliver(loom, here: Here, ssh: Ssh, d: dict, mid: str, how: str, copy: dict, extras: list[dict] = (), no_snap: set[str] = frozenset(),
            vols: dict | None = None, placed_=lambda before, finish: None, whole: bool | None = None, ends: list[str] | None = None, known: list | None = None, tidy: str = "", tmp: str = "") -> dict:
    """Put this project's files there, checked one by one, and say in that copy what it is (`copy`). Until the last step nothing there
    is replaced, and a break leaves both copies as they were. For a Test copy the work here goes on, so later changes are no fault.
    `whole`: it takes everything, to become the Live copy. `ends`: the Split record is written already, for these two folders.
    `known`: the Test copies the new copy knows of. `tidy`: the Split record of what is replaced, which goes if it had no work of its own.
    `tmp`: a folder for what `extras` needs on the way; without extras none is used."""
    copy.setdefault("family", switch.own(loom)["family"])
    folder, tops, live = d["folder"], d["tops"], copy["kind"] == copies.LIVE if whole is None else whole
    staging = F.staging_of(folder, mid)
    split = ends is None
    ends = ends or [f"{F.computer_id()}:{F.slash(str(loom.root))}", f"{ssh.call('id')['id']}:{F.slash(folder)}"]
    # 1. the files, then whatever changed while they were on their way
    say("listing this copy …")
    man = here.listing()
    got = ssh.call("have", staging=staging, tops=tops)
    if got["files"]:
        say(f"  {many(len(got['files']), 'file')} from the last try are already there")
    sent = {k: [*v, man.get(k, {}).get("m")] for k, v in got["files"].items()}
    dirs = set(got["dirs"])
    full, where = with_extras(man, extras, mid, tmp)
    say(f"copying {many(sum(1 for e in full.values() if e['k'] == 'f'), 'file')}, {size(sum(e['s'] for e in full.values()))} …")
    send(ssh, here, staging, full, sent, dirs, where)
    for _ in range(ROUNDS - 1):
        now = here.listing()
        if not (diff := differ(man, now)):
            break
        say(f"  {many(len(diff), 'file')} changed meanwhile; sending {'it' if len(diff) == 1 else 'them'} again")
        prev, man = full, now
        full = {**man, **{k: v for k, v in prev.items() if k in where or k.startswith("0/.orchestrator/carried")}}
        send(ssh, here, staging, full, as_sent(prev), {k for k, e in prev.items() if e["k"] == "d"}, where)
    else:
        if diff := differ(man, here.listing()):
            raise SpoolError(f"these files keep changing: {names(map(far_label, diff))}. Close what writes them")
    # 2. the last things written before the two copies part
    with loom.lock():
        if live and split and not any(e.get("ev") == "move" and (e.get("data") or {}).get("id") == mid for e in loom.events()[0]):
            loom.event("move", None, id=mid)
    for x in make_split(loom, here, mid, ends, extras, no_snap) if split else []:
        say(f"  {x}")
    now = here.listing()
    ours = lambda k: F.in_git(k) or k.startswith("0/.orchestrator/moves") or k == "0/.orchestrator/events.jsonl"  # noqa: E731
    if diff := [k for k in differ(man, now) if not ours(k) and now.get(k, {}).get("k") != "d"]:
        raise SpoolError(f"these files changed at the last moment: {names(map(far_label, diff))}")
    prev = full
    full = {**now, **{k: v for k, v in prev.items() if k in where or k.startswith("0/.orchestrator/carried")}}
    send(ssh, here, staging, full, as_sent(prev), {k for k, e in prev.items() if e["k"] == "d"}, where)
    facts = here.facts()
    # 3. every file, read back there
    say("checking every file there …")
    if bad := check(ssh, staging, full, seal=False):
        send(ssh, here, staging, full, {**{k: v for k, v in as_sent(full).items() if k not in bad}, **{k: [] for k in bad if k not in full}},
             {k for k, e in full.items() if e["k"] == "d" and k not in bad}, where)
    if bad := check(ssh, staging, full, seal=True):
        raise SpoolError(f"{many(len(bad), 'file')} arrived different: {names(map(far_label, bad))}")
    # 4. Docker volumes, under spare names
    names_ = [v["name"] for v in (vols or {}).get("take", [])]
    take = [{"name": v["name"], "labels": v["labels"]} for v in (vols or {}).get("take", [])]
    try:
        for v in take:
            say(f"copying Docker volume {v['name']} …")
            send_volume(ssh, v["name"], mid)
    except BaseException:
        with contextlib.suppress(SpoolError):          # what arrived so far goes; nothing there was changed
            ssh.call("volundo", names=names_, id=mid, staging=staging)
        raise
    # 5. into place, repaired and checked; anything wrong puts everything back
    if live and (diff := [k for k in differ(now, here.listing()) if now.get(k, {}).get("k") != "d"]):
        raise SpoolError(f"these files changed at the last moment: {names(map(far_label, diff))}")
    say("putting it in place …")
    volumes_done = {}
    try:
        placed = ssh.call("place", staging=staging, tops=tops, mode=how, keep_ignored=not live)
        if bad := ssh.call("gitcheck", tops=tops, repos=facts, source=here.system)["bad"]:
            raise SpoolError("the new copy isn't right, so it was taken out again:\n" + "\n".join(f"    {x}" for x in bad))
        if take:
            volumes_done = ssh.call("volplace", volumes=take, id=mid, staging=staging)["before"]
    except BaseException as exc:
        try:
            take_back(ssh, folder, mid, names_)
        except (SpoolError, KeyboardInterrupt):
            raise SpoolError(f"{exc}\n    loom couldn't put {folder} there back as it was. Run the same command again: it does that first. "
                             f"Until then, don't delete {staging}") from None
        raise
    finish = {"staging": staging, "tops": tops, "id": mid, "mode": how, "date": today(), "repos": list(here.repos), "ends": ends, "from": F.platform.node(),
              "wts": here.specs, "copy": copy, "copies": known, "tidy": tidy, **({} if live else {"secret": wtsetup.SECRET_GLOBS, "shared": redact.NOT_REAL})}
    placed_(placed["before"], finish)
    fin = ssh.call("finish", **finish)
    return {"ends": ends, "before": fin["before"], "kept": placed["kept"], "volumes": volumes_done}


def lock(loom, here: Here, mid: str, to: str, folder: str, volumes: list[str], ends: list[str], new: dict | None = None) -> None:
    F.drop_records(str(loom.root), here.tops, list(here.repos), mid, ends)
    F.save(str(move_file(loom)), {"id": mid, "role": "old", "locked": True, "at": today(), "to": split_target(to)[0], "folder": folder,
                                  "wts": here.specs, "volumes": volumes})      # an older weave sees a Locked copy, and accepts no work here
    F.set_copy(str(loom.root), [F.at(here.tops, k) for k in here.repos], {
        "kind": copies.TEST, "id": switch.own(loom)["id"], "name": switch.own(loom)["name"], "at": today(), "refreshed": today(),
        "live": {"name": split_target(to)[0], "to": split_target(to)[0], "folder": folder, "id": (new or {}).get("id", ""), "called": (new or {}).get("name", ""),
                 "marks": switch.mark.marks_of(new or {})},
        "secrets": True, "base": mid, "others": switch.listed(loom)})
    with contextlib.suppress(Exception):       # STATUS.md and the dashboard say it moved; the lock doesn't depend on them
        loom.rebuild(promote=False)


def hide_there(name: str) -> str:
    return f"secret files went along, and hiding them from agents is set on each computer: in {name}, `weave settings secrets` shows whether it is on. Until it is, no autorun (weave works through approved work with nobody there) starts there"


def closing(loom, here: Here, ssh: Ssh, folder: str, before: list[str], carried: int, weave: str, python: str, behind: list[str]) -> None:
    t = ssh.target
    there = lambda *args: system.there(folder, system.join([python, weave, *args], ssh.windows), windows=ssh.windows)  # noqa: E731
    ready = not here.other
    if here.other:
        say(f"setting the project up on {t}, by its own steps …")
        try:
            got = ssh.call("setup", folder=folder, weave=weave)
            ready = got["code"] == 0
            rows = got["rows"] or ["it failed before the first step"]
        except SpoolError as exc:
            rows = [f"not done: {exc}"]
        for x in rows:
            say(f"  {x}")
        for x in behind:
            say(f"  left out: {x}")
    say(f"\nNext, on {t}:")
    n = 1
    if carried:
        say(f"  {n}. In a terminal there, put your {many(carried, 'secret file')} back:")
        say(f"     {there('copies', 'unpack')}")
        n += 1
    if not ready:
        say(f"  {n}. Finish the setup, whose output is in {folder}/.orchestrator/moves/set-up.txt there. This runs its steps again:")
        say(f"     {there('copies', 'set-up')}")
        n += 1
    if here.skipped and not here.other:
        say(f"  {n}. Install what was skipped: {names(map(far_label, here.skipped))}")
        n += 1
    if switch.split_files(loom, here)[1]:
        say(f"  {n}. {hide_there(folder)}")
        n += 1
    say(f"  {n}. Sign in to the apps this project uses (gh, cloud tools, your coding app)")
    say(f"  {n + 1}. Open {folder} in your coding app and type /weave-run")
    if loom.cfg.get("machine"):
        say("  [machine.*] in .orchestrator/config.toml names computers this one reaches; check it there")
    for b in before:
        say(f"  The copy that was there is now {b}. It holds secrets; delete it when you're sure")
    say("\nThis folder is a Test copy now: weave takes no work here, and git's push is blocked. An editor isn't stopped, so go on working there.")
    say(f"Once the new copy works, `{loom_cmd(loom, 'copies', 'move')}` shows how to delete this one.")


# ---------------------------------------------------------------- in a Test copy

def show_test_copy(loom, c: dict) -> None:
    """What this Test copy is, and how it goes or becomes the Live copy."""
    live = c.get("live") or {}
    say(f"This is a Test copy, last refreshed on {c.get('refreshed', '?')}. The Live copy is on {copies.where(c)}, and work goes on there.")
    if c.get("secrets", True):
        say("It holds secrets, or may, so no agent works in it.")
    say(f"To make this the Live copy: {outside_cmd(loom, 'copies', 'live')}")
    say("To delete it, once nothing here is missing in the Live copy. You run these yourself:")
    say("  1. Here: " + system.deleting([t for t in Here(loom).tops if os.path.isdir(t)]))
    if vols := F.load(str(move_file(loom))).get("volumes"):
        say("  2. Here: docker volume rm " + system.join(vols))
    if name := os.path.basename(live.get("folder", "")):
        say(f"On {live.get('name')}, a folder named {name}.before-… or {name}.incoming-… beside the project holds secrets too")


# ---------------------------------------------------------------- the project's setup steps, after a Move to another system

def set_up(loom, api) -> None:
    """Run what the project itself names for a new checkout (t3.json, ADR-0016), in every repo and Ticket worktree. Prints names and
    exit codes; what the steps say goes to a file only the user can read, since it may hold anything."""
    rows, log, bad = [], [], 0
    for r in loom.repos():
        name = "the project" if r.is_hub else r.name
        if not loom.rset(r, "worktree", "setup", True):
            rows.append(f"{name}: setup is switched off in its config")
            continue
        try:
            plan = wtsetup.load(r.path, loom.base_of(r), log.append)
        except wtsetup.SetupError as exc:
            log.append(str(exc))
            rows.append(f"{name}: its setup can't be read")
            bad += 1
            continue
        if not plan or not plan.scripts:
            rows.append(f"{name}: it names no setup steps (t3.json), so install its packages yourself")
        for step, cmd in plan.scripts if plan else []:
            code, out = loom.sh(cmd, r.path, r, setup=True)[:2]
            log.append(f"--- {name}: {step}: {cmd}: exit {code}\n{out}")
            rows.append(f"{name}: {step}: " + ("done" if code == 0 else "it took too long" if code == -1 else f"failed (exit {code})"))
            bad += code != 0
        for w in workspace.worktrees(r.path):
            if plan and w.is_dir() and loom.worktree_of(w, r):
                try:
                    with contextlib.redirect_stderr(io.StringIO()) as said:
                        loom.setup_worktree(w, r)
                    rows.append(f"worktree {w.name}: done")
                except api.error as exc:
                    said.write(str(exc))
                    rows.append(f"worktree {w.name}: failed")
                    bad += 1
                log.append(said.getvalue())
    d = loom.orch / "moves"
    d.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(d / "set-up.txt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as fh:
        fh.write(loom.clean("\n".join(log)) + "\n")
    for x in rows:
        say(f"setup: {x}")
    if bad:
        raise SpoolError(f"{many(bad, 'setup step')} failed. What they said is in {d / 'set-up.txt'}")


# ---------------------------------------------------------------- Carried secrets

def unpack(loom) -> None:
    need_terminal("weave copies unpack")
    d = carried_dir(loom)
    lst = F.load(str(carried_list(loom)))
    if not lst.get("files"):
        say("nothing is waiting to be put back")
        return
    home, every = Path.home(), False
    declined = []

    def answer(e, what):
        e["answer"] = what
        F.save(str(carried_list(loom)), lst)
    for e in lst["files"]:
        src, dest = d / "files" / str(int(e["n"])), home / e["path"].removeprefix("~/")
        if ".." in Path(e["path"]).parts or not e["path"].startswith("~/"):
            raise SpoolError("a destination outside your home folder was refused")
        if e.get("answer") == "declined" and src.exists():
            declined.append((e, src))
            continue
        if e.get("answer") or not src.exists():
            if not e.get("answer"):
                answer(e, "missing")
                say(f"{e['path']}: not here any more")
            continue
        there = os.path.lexists(dest)
        if there and not dest.is_symlink() and dest.is_file() and F.digest(str(dest)) == F.digest(str(src)):
            answer(e, "same")
            src.unlink()
            say(f"{e['path']}: already there, the same")
            continue
        if there and dest.is_dir() and not dest.is_symlink():
            say(f"{e['path']}: a folder is in the way; left out")
            answer(e, "declined")
            declined.append((e, src))
            continue
        if there:
            yes = ask(f"{e['path']}: a different one is there. Replace it? (the old one stays beside it with today's date)")
        elif every:
            yes = True
        else:
            a = input(f"{e['path']}: new. Put it back? [Y/n/a = yes to all new ones] ").strip().lower()
            every = a == "a"
            yes = a in ("", "y", "yes", "a")
        if not yes:
            answer(e, "declined")
            declined.append((e, src))
            continue
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.weave-tmp")
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out, open(src, "rb") as fh:
            shutil.copyfileobj(fh, out)
        os.chmod(tmp, e["mode"])
        if there:
            keep, n = dest.with_name(f"{dest.name}.before-{today()}"), 2
            while os.path.lexists(keep):
                keep, n = dest.with_name(f"{dest.name}.before-{today()}-{n}"), n + 1
            os.rename(dest, keep)
            say(f"  the old one is now {short(keep)}")
        os.rename(tmp, dest)
        answer(e, "put back")
        src.unlink()
        say(f"{e['path']}: put back")
    if declined and not ask(f"Delete the {many(len(declined), 'copy', 'copies')} you left out ({names(e['path'] for e, _ in declined)})?", True):
        say(f"kept in {d}. Agents may be able to read them there; run this again to delete them")
        return
    system.rmtree(d, ignore_errors=True)
    carried_list(loom).unlink(missing_ok=True)
    say("done: the copies in the project folder are deleted, and Sessions can start")


# ---------------------------------------------------------------- the command

def run(loom, a, api) -> None:
    loom.require_role("orchestrator")
    loom.require_warped()
    a.how = "set-aside" if a.set_aside else "in-place" if a.in_place else ""
    try:
        return act(loom, a, api)
    except KeyboardInterrupt:
        raise SpoolError("you stopped it") from None


def act(loom, a, api) -> None:
    if switch.act(loom, a, api):
        return
    if a.unpack:
        return unpack(loom)
    if a.undo_rejoin:
        with only_one(loom):
            return rejoin.undo(loom, api)
    if a.rejoin:
        if not a.to:
            raise SpoolError("`--rejoin` needs `--to COMPUTER[:FOLDER]`: the computer that holds the other copy")
        if a.how or a.volumes or a.also:
            raise SpoolError("a Rejoin takes no other choices: `weave copies join --to COMPUTER`. Databases and outside files stay as they are")
        if not a.go:
            return rejoin.plan(loom, a, api)
        need_terminal("weave copies join --go")
        with only_one(loom):
            return rejoin.go(loom, a, api)
    if a.set_up:
        return set_up(loom, api)
    if c := copies.test_copy(loom):
        if a.go or a.note:
            raise SpoolError(f"this is a Test copy: the newer work is on {copies.where(c)}, so moving from here would replace it with older work. "
                             f"Run the Move there, or make this the Live copy first: {outside_cmd(loom, 'copies', 'live')}")
        return show_test_copy(loom, c)
    if a.note:
        return save_note(loom, a)
    if carried_waiting(loom) and a.to:
        refuse_if_carried(loom)
    if a.go and not a.to:
        raise SpoolError("`--go` needs `--to COMPUTER[:FOLDER]`")
    if not a.to:
        return plan_same(loom, api)
    if not a.go:
        return plan_far(loom, a, api)
    need_terminal("weave copies move --go")
    with only_one(loom):
        go(loom, a, api)


import rejoin  # noqa: E402  (sibling module, last because it uses this one: joining two copies that both changed, ADR-0032)
import switch  # noqa: E402  (sibling module, for the same reason: Test copies and which copy is Live, ADR-0047)
