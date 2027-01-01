"""Run every test, several at once: python3 tests/parallel.py [-j N] [-k NAME] [--part 1/3]

The same tests as `python3 -m unittest discover -s tests`, which still works. Each worker is its own process and runs one
test at a time; every test makes its own folder, so none can see another's files.
`--part 1/3` runs the first of three parts that take about as long as each other: CI gives each part its own computer.

A run also fails when it leaves something behind (v0.34, section 6). Each test has its own folder for temporary files inside
the run's folder, so what is still there at the end is what that run made and didn't remove; a temporary file or folder that
a Python process of the run makes elsewhere is written down as it is made. The same goes for processes,
which carry the run's name, and for the records Claude Code keeps of a folder. What a failed test made is copied to
`weave-failed-tests` in the folder for temporary files, and goes once that test passes. A run that is stopped ends all
it started and removes its folder, also one that is killed: each worker then does that itself (on Windows the workers end
with the runner, so the folder of a killed run stays; so does that of a run killed before its first worker is there).

A process is the run's by its environment, its group or its parents, never by its folder or its command alone: someone
else may have gone there to look. So on a Mac, which hides the environment of the system's own programs, one of those
that left its group and its parents behind isn't found."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import queue
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "skills" / "weave" / "scripts"

# About how many seconds one test takes on CI, for the files where that is well over one. Only the balance of the parts
# depends on it: a file that isn't here is still run.
SECONDS = {"test_rejoin": 9, "test_windows": 3.4, "test_treadle": 3.2, "test_spool": 3, "test_leads": 2.6, "test_hubs": 2.6, "test_machines": 2}

# Test files that still leave something behind: it is named, and doesn't fail the run. v0-34-finish/05 empties this list.
#   test_lenses: writes a stand-in's log beside its test folder. test_spool: a temporary file that spool.py never removes.
LEAVES: set[str] = {"test_lenses", "test_spool"}

SYSTEMS_OWN = {"xcrun_db"}          # what a system's own tools put in the folder for temporary files, whatever starts them
WINDOWS = os.name == "nt"
MARK = ".weave-kept"                # in each folder that holds a failed test's files

# What every Python process of a run loads as it starts: it writes down each temporary file or folder made outside the run's
# folder, as weave's `/tmp/wsp.…` for a socket's short path, so that those too are told by what was made and not by their name.
NOTE = """import os, sys

def _install(run):
    def hook(event, args):
        if event in ("tempfile.mkdtemp", "tempfile.mkstemp"):
            path = os.path.abspath(os.fsdecode(args[0]))
            if not os.path.realpath(path).startswith(os.path.realpath(run) + os.sep):
                line = f"{os.environ.get('PARALLEL_SLOT', '')}\\t{path}\\n".encode("utf-8", "surrogateescape")
                try:
                    fd = os.open(os.path.join(run, "made.txt"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                    try:
                        os.write(fd, line)
                    finally:
                        os.close(fd)
                except OSError:
                    pass                # the run is over and its folder gone
    sys.addaudithook(hook)

_here = os.path.dirname(os.path.abspath(__file__))
_install(os.path.dirname(_here))
sys.path[:] = [p for p in sys.path if os.path.abspath(p) != _here]
_this = sys.modules.pop("sitecustomize")      # then this system's own one, which this file stands in front of
try:
    import sitecustomize
except ImportError:
    sys.modules["sitecustomize"] = _this       # it has none, and Python expects to find the one it is loading
"""


def every(suite) -> list[unittest.TestCase]:
    return [t for x in suite for t in (every(x) if isinstance(x, unittest.TestSuite) else [x])]


def parts(ids: list[str], n: int) -> list[list[str]]:
    """The tests in n parts, each test in exactly one. The same list always gives the same parts, so n computers agree
    without talking. A class stays whole, since its tests share a starting repo that takes long to make."""
    classes: dict[str, list[str]] = {}
    for i in ids:
        classes.setdefault(i.rpartition(".")[0], []).append(i)
    took = {c: len(ts) * SECONDS.get(c.split(".")[0], 1) for c, ts in classes.items()}
    out, total = [[] for _ in range(n)], [0.0] * n
    for c in sorted(classes, key=lambda c: (-took[c], c)):   # the longest first, each to the part with the least so far
        k = total.index(min(total))
        out[k] += classes[c]
        total[k] += took[c]
    return out


def part_arg(text: str) -> tuple[int, int]:
    m, _, n = text.partition("/")
    if not (m.isdecimal() and n.isdecimal() and 1 <= int(m) <= int(n)):
        raise argparse.ArgumentTypeError(f"{text!r} isn't a part such as 1/3")
    return int(m), int(n)


def system_of():
    """weave's own door to what differs between systems. Imported late: compiled files must go to the run's folder."""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import system
    return system


# ---------------------------------------------------------------- what a run has started

def _read_of(argv: list[str]) -> str:
    """What a system's own tool says. It is found also when the PATH of the run doesn't name its folder."""
    tool = shutil.which(argv[0]) or shutil.which(argv[0], path="/bin:/usr/bin:/usr/sbin:/sbin") or argv[0]
    try:
        return subprocess.run([tool, *argv[1:]], capture_output=True, encoding="utf-8", errors="replace", timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _unix_table() -> dict[int, tuple[int, int, str]]:
    """pid → (its parent, its group, its command) of each process that is still running. Linux says so in /proc; a small
    image there has no `ps`."""
    rows = {}
    if os.path.isdir("/proc/self"):
        for d in os.listdir("/proc"):
            if not d.isdigit():
                continue
            with contextlib.suppress(OSError):              # it ended meanwhile
                state, parent, group = Path(f"/proc/{d}/stat").read_text(errors="replace").rpartition(")")[2].split()[:3]
                command = Path(f"/proc/{d}/cmdline").read_bytes().decode("utf-8", "replace")
                if state != "Z":
                    rows[int(d)] = (int(parent), int(group), command.replace("\0", " ").replace("\n", " ").strip())
        return rows
    for line in _read_of(["ps", "-axww", "-o", "pid=,ppid=,pgid=,stat=,command="]).splitlines():
        f = line.split(None, 4)
        if len(f) == 5 and f[0].isdigit() and not f[3].startswith("Z"):
            rows[int(f[0])] = (int(f[1]), int(f[2]), f[4])
    return rows


def _unix_processes(run: str, workers: set[int]) -> dict[int, tuple[str, str]]:
    """pid → (its command, the number of the test's folder or "") of each process that the run `run` started: one in a worker's
    group, one that has the run's name in its environment, and all that these started."""
    rows = _unix_table()
    env: dict[int, str] = {}
    cwd: dict[int, str] = {}                # only tells which test started a process
    if os.path.isdir("/proc/self"):
        for pid in rows:
            with contextlib.suppress(OSError):
                env[pid] = Path(f"/proc/{pid}/environ").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            with contextlib.suppress(OSError):
                cwd[pid] = os.readlink(f"/proc/{pid}/cwd")
    else:                                   # a Mac: `-E` adds the environment, except for the system's own programs
        for line in _read_of(["ps", "-axEww", "-o", "pid=,command="]).splitlines():
            pid, _, rest = line.strip().partition(" ")
            if pid.isdigit() and int(pid) in rows and rest.startswith(command := rows[int(pid)][2]):
                env[int(pid)] = rest[len(command):]
        pid = 0
        for line in _read_of(["lsof", "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fpn"]).splitlines():
            if line[:1] == "p":
                pid = int(line[1:])
            elif line[:1] == "n":
                cwd[pid] = line[1:]
    # not PWD: a shell that only went into the run's folder has that
    marked = re.compile(rf"(?<!\S)(?:PARALLEL_RUN={run}(?!\S)|(?:HOME|TMPDIR|PYTHONPYCACHEPREFIX)=\S*{run}(?!\w))")
    mine = {p for p, (parent, group, _) in rows.items() if group in workers or parent in workers or marked.search(env.get(p, ""))}
    while more := {p for p, (parent, _, _) in rows.items() if parent in mine and p not in mine}:
        mine |= more
    out = {}
    for p in mine - workers - {os.getpid()}:
        command = rows[p][2]
        if f"--worker {run}" in command:        # another worker of this run
            continue
        slot = re.search(rf"PARALLEL_SLOT=(\d+)|{re.escape(run)}/(\d+)\b", f"{command} {env.get(p, '')} {cwd.get(p, '')}")
        out[p] = (command, (slot[1] or slot[2]) if slot else "")
    return out


def _in_job(p: subprocess.Popen) -> set[int]:
    """On Windows: each process in the job of a worker, so the worker and all it started."""
    import ctypes
    from ctypes import wintypes as W

    class Listed(ctypes.Structure):         # JOBOBJECT_BASIC_PROCESS_ID_LIST
        _fields_ = [("assigned", W.DWORD), ("listed", W.DWORD), ("pids", ctypes.c_size_t * 4096)]

    if not (job := getattr(p, "weave_job", None)):
        return set()
    ask = ctypes.WinDLL("kernel32", use_last_error=True).QueryInformationJobObject
    ask.restype, ask.argtypes = W.BOOL, [W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD, W.LPVOID]
    found = Listed()
    if not ask(job, 3, ctypes.byref(found), ctypes.sizeof(found), None) and ctypes.get_last_error() != 234:     # 234: there are more
        raise ctypes.WinError(ctypes.get_last_error())
    return set(found.pids[:found.listed])


def _windows_processes(workers: list[Worker]) -> dict[int, tuple[str, str]]:
    """The same on Windows, which tells no other program's command line or environment: the program's name instead, and the
    test that its worker was at."""
    out = {}
    for w in workers:
        out.update({pid: (name, slot) for pid, (slot, name) in w.note().items() if name.lower() != "conhost"})
    return out


def end_all(run: str, workers: set[int]) -> None:
    """End every process a run on a Mac or Linux started, and again what one of them started meanwhile."""
    for _ in range(5):
        if not (found := _unix_processes(run, workers)):
            return
        for pid in found:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        time.sleep(0.1)


# ---------------------------------------------------------------- a worker

def _link(p: str) -> bool:
    """A link of any kind, a junction on Windows too."""
    st = os.lstat(p)
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) == 0xA0000003


runner_gone = threading.Event()     # in a worker: the run was killed, so what fails now fails for that reason


def kept_of(tests: Path, test_id: str) -> Path:
    """Where the files of this test go when it fails. Short, since Windows limits how long a path may be."""
    key = hashlib.sha256(f"{tests}\n{test_id}".encode()).hexdigest()[:8]
    return Path(os.environ["PARALLEL_KEPT"]) / f"{test_id.rpartition('.')[2][:40]}-{key}"


def drop(kept: Path) -> None:
    if (kept / MARK).is_file():
        system_of().rmtree(kept, ignore_errors=True)


class Keeper:
    """Copies what a test has made into `kept`, before the test removes it. One copy for one run of one test: what is there
    later goes on top of what was there earlier."""

    def __init__(self, slot: str, kept: Path):
        self.slot, self.kept, self.at = slot, kept, ""

    def save(self) -> str:
        """Where the copy is, or "" when the test made nothing."""
        if runner_gone.is_set() or not os.path.isdir(self.slot) or not os.listdir(self.slot):
            return self.at
        if not self.at:
            drop(self.kept)                                 # of an earlier run
        with contextlib.suppress(OSError):                  # shutil.Error too: copy what can be copied
            shutil.copytree(self.slot, self.kept, symlinks=True, dirs_exist_ok=True,
                            ignore=lambda d, names: [n for n in names if os.name == "nt" and _link(os.path.join(d, n))])
        if self.kept.is_dir():
            (self.kept / MARK).write_text("files of a failed test of weave\n", encoding="utf-8")
            self.at = str(self.kept)
        return self.at


class Kept(unittest.TestResult):
    """Saves the test's files the moment it fails: the cleanups that remove them run after that."""

    def __init__(self, keeper: Keeper | None):
        super().__init__()
        self.keeper = keeper

    def _keep(self) -> None:
        if self.keeper:
            self.keeper.save()

    def addError(self, test, err):
        super().addError(test, err)
        self._keep()

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._keep()

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err:
            self._keep()

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._keep()


@contextlib.contextmanager
def before_a_with_block_removes(keeper: Keeper | None):
    """`with tempfile.TemporaryDirectory()` removes its folder before unittest hears of the failure that ends the block."""
    leave = tempfile.TemporaryDirectory.__exit__

    def keeping(folder, kind, value, trace):
        if kind and keeper and not issubclass(kind, unittest.SkipTest):
            keeper.save()
        return leave(folder, kind, value, trace)

    tempfile.TemporaryDirectory.__exit__ = keeping
    try:
        yield
    finally:
        tempfile.TemporaryDirectory.__exit__ = leave


def run_one(test_id: str, tests: Path = HERE, slot: str = "") -> dict:
    """In a worker: run one test and say how it went."""
    if str(tests) not in sys.path:
        sys.path.insert(0, str(tests))
    began = time.time()
    keeper = Keeper(slot, kept_of(tests, test_id)) if slot else None
    r = Kept(keeper)
    with before_a_with_block_removes(keeper):
        unittest.defaultTestLoader.loadTestsFromName(test_id).run(r)
    bad = [("ERROR", str(t), text) for t, text in r.errors] + [("FAIL", str(t), text) for t, text in r.failures]
    bad += [("UNEXPECTED SUCCESS", str(t), "") for t in r.unexpectedSuccesses]
    if keeper and not bad and not r.skipped:
        drop(keeper.kept)
    return {"id": test_id, "ran": r.testsRun, "bad": bad, "skipped": [(str(t), why) for t, why in r.skipped],
            "seconds": time.time() - began, "kept": keeper.at if keeper and bad else ""}


def use_tmp(path: str) -> None:
    os.environ.update(TMPDIR=path, TMP=path, TEMP=path)
    tempfile.tempdir = path


def worker(folder: str, tests: Path) -> int:
    """Take one test at a time from the runner and send back how it went. When the runner is gone without a goodbye, it was
    killed: end all that the run started, remove its folder, and stop."""
    asked: queue.Queue = queue.Queue()
    orders = os.fdopen(os.dup(0), encoding="utf-8")        # not inherited: nothing a test starts holds the runner's pipes
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    with open(os.devnull) as nothing:
        os.dup2(nothing.fileno(), 0)
    os.dup2(2, 1)
    run = os.path.basename(folder)

    def listen() -> None:
        for line in orders:
            asked.put(json.loads(line))
            if "bye" in line:
                return
        runner_gone.set()                                    # before anything that a test waits for is ended
        sys.dont_write_bytecode = True
        with contextlib.suppress(BaseException):
            if os.name != "nt":                              # on Windows the job ends with the runner, and all in it
                end_all(run, {os.getpid()})
            system_of().rmtree(folder, ignore_errors=True)
        os._exit(1)

    threading.Thread(target=listen, daemon=True).start()
    sys.path.insert(0, str(tests))
    if (tests / "quick.py").is_file():
        import quick  # noqa: F401  (its folder for the whole process is made here, not in one test's folder)
    with contextlib.suppress(OSError):                   # no runner: stay until `listen` has removed the folder
        print(json.dumps({"pid": os.getpid()}), file=answers, flush=True)
    base = tempfile.gettempdir()
    while "id" in (order := asked.get()):
        slot = os.path.join(folder, str(order["slot"]))
        os.mkdir(slot)
        os.environ["PARALLEL_SLOT"] = str(order["slot"])
        use_tmp(slot)
        try:
            r = run_one(order["id"], tests, slot)
        except Exception:
            r = {"id": order["id"], "ran": 0, "bad": [("ERROR", order["id"], traceback.format_exc())], "skipped": [], "seconds": 0.0, "kept": ""}
        use_tmp(base)
        with contextlib.suppress(OSError):               # the same
            print(json.dumps(r), file=answers, flush=True)
    return 0


# ---------------------------------------------------------------- the runner

class Stopped(BaseException):
    pass


class Worker:
    def __init__(self, k: int, folder: str, tests: Path, said: queue.Queue):
        base = os.path.join(folder, f"w{k}")
        os.makedirs(base, exist_ok=True)
        path = os.pathsep.join(x for x in (os.path.join(folder, "hook"), os.environ.get("PYTHONPATH")) if x)
        env = {**os.environ, "TMPDIR": base, "TMP": base, "TEMP": base, "PARALLEL_RUN": os.path.basename(folder), "PYTHONPATH": path}
        argv = [sys.executable, str(HERE / "parallel.py"), "--worker", os.path.basename(folder), "--folder", folder, "--tests", str(tests)]
        self.p = system_of().start(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
        self.pids, self.slot, self.test = {self.p.pid}, "", ""
        self.of: dict[int, tuple[str, str, str]] = {}    # on Windows: a process → when it started, the number of the test's folder, its name

        def hear() -> None:
            with contextlib.suppress(OSError, ValueError):
                for line in self.p.stdout:
                    said.put((self, json.loads(line)))
            said.put((self, None))
        threading.Thread(target=hear, daemon=True).start()

    def send(self, message: dict) -> None:
        with contextlib.suppress(OSError, ValueError):        # it died: `hear` says so
            self.p.stdin.write(json.dumps(message) + "\n")
            self.p.stdin.flush()

    def note(self) -> dict[int, tuple[str, str]]:
        """On Windows, after each test and before the next: write down whose each new process is. That is the test of the process
        that started it, or else the test that just ran. Gives what is running now: pid → that, its program's name."""
        system = system_of()
        pids = _in_job(self.p) - self.pids
        new = {pid for pid in pids if pid not in self.of or self.of[pid][0] != system.born(pid)}     # Windows uses a number again
        table = system.table() if new else {}                # not after every test: it asks each process of this computer
        for pid in sorted(new & set(table), key=lambda p: int(table[p][2] or 0)):                   # a parent before its child
            parent, name, born = table[pid]
            self.of[pid] = (born, self.of[parent][1] if parent in self.of else self.slot, name)
        return {pid: self.of[pid][1:] for pid in pids - (new - set(table))}

    def end(self) -> None:
        system_of().end_tree(self.p, hard=True)
        self.p.wait()


class Run:
    def __init__(self, tests: Path, jobs: int):
        self.tests, self.jobs = tests, jobs
        self.name = f"weave-run-{secrets.token_hex(4)}"     # no `_`, as mkdtemp may give: an app record writes that as `-`
        self.folder = os.path.join(os.path.abspath(tempfile.gettempdir()), self.name)
        os.mkdir(self.folder, 0o700)
        os.mkdir(os.path.join(self.folder, "hook"))
        Path(self.folder, "hook", "sitecustomize.py").write_text(NOTE, encoding="utf-8")
        self.workers: list[Worker] = []
        self.started: set[int] = set()
        self.slots: dict[str, str] = {}             # the number of a test's folder → the test
        self.ended = False                          # what the run started has been looked for and ended

    def processes(self) -> dict[int, tuple[str, str]]:
        if WINDOWS:
            return _windows_processes(self.workers)
        return _unix_processes(self.name, set().union(self.started, *(w.pids for w in self.workers)))

    def run(self, ids: list[str], done) -> None:
        said: queue.Queue = queue.Queue()
        todo = list(reversed(ids))

        def new() -> None:
            w = Worker(len(self.started), self.folder, self.tests, said)
            self.workers.append(w)
            self.started.add(w.p.pid)

        def give(w: Worker) -> None:
            if todo:
                w.test, w.slot = todo.pop(), str(len(self.slots))
                self.slots[w.slot] = w.test
                w.send({"id": w.test, "slot": w.slot})
            else:
                w.test = ""

        for _ in range(min(self.jobs, len(ids))):
            new()
        left = len(ids)
        while left:
            try:
                w, message = said.get(timeout=0.2)        # with a timeout, so a signal is heard on Windows too
            except queue.Empty:
                continue
            if message is None:                             # a worker died: a failure of the run, never a test left out
                self.workers.remove(w)
                w.end()
                if w.test:
                    left -= 1
                    at = Keeper(os.path.join(self.folder, w.slot), kept_of(self.tests, w.test)).save()
                    done({"id": w.test, "ran": 0, "bad": [("ERROR", w.test, f"the worker that ran it ended ({w.p.returncode})")],
                          "skipped": [], "seconds": 0.0, "kept": at})
                if todo:
                    new()
            elif "pid" in message:
                w.pids.add(message["pid"])                  # a virtual environment's python starts the real one
                give(w)
            else:
                left -= 1
                if WINDOWS:
                    w.note()
                done(message)
                give(w)

    def left_behind(self) -> list[tuple[str, str]]:
        """(the test or "", what is left) once every test has run. Ends the processes it finds, and the workers."""
        end = time.time() + 5
        while (processes := self.processes()) and time.time() < end:      # a program may take a moment to end
            time.sleep(0.2)
        out = [(self.slots.get(slot, ""), f"process {pid} {command[:200]}") for pid, (command, slot) in sorted(processes.items())]
        for pid in processes:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        for w in self.workers:
            w.send({"bye": 1})
        for w in self.workers:                                  # so that what they remove as they end is gone
            with contextlib.suppress(subprocess.TimeoutExpired):
                w.p.wait(60)
            w.end()
        self.ended = True
        for d in sorted(os.listdir(self.folder)):
            top = os.path.join(self.folder, d)
            if d in ("pycache", "hook") or not os.path.isdir(top):
                continue
            test = self.slots.get(d, "")
            for x in sorted(set(os.listdir(top)) - SYSTEMS_OWN):
                out.append((test, f"{'folder' if os.path.isdir(os.path.join(top, x)) else 'file'} {os.path.join(top, x)}"))
        return out + self.elsewhere()

    def elsewhere(self) -> list[tuple[str, str]]:
        """What a test made outside the run's folder and left there. Names it and removes it."""
        out, made = [], {}
        with contextlib.suppress(FileNotFoundError):
            with open(os.path.join(self.folder, "made.txt"), encoding="utf-8", errors="surrogateescape") as fh:
                for line in fh:
                    slot, _, path = line.rstrip("\n").partition("\t")
                    made[path] = slot
        for path, slot in sorted(made.items()):
            if os.path.isdir(path) and not os.path.islink(path):
                out.append((self.slots.get(slot, ""), f"folder {path}"))
                system_of().rmtree(path, ignore_errors=True)
            elif os.path.lexists(path):
                out.append((self.slots.get(slot, ""), f"file {path}"))
                with contextlib.suppress(OSError):
                    os.unlink(path)
        return out

    def records(self, projects: Path) -> list[tuple[str, str]]:
        """What Claude Code keeps of a Session in one of the run's folders: the folder's name there has the run's in it."""
        mark = re.sub(r"[^A-Za-z0-9]", "-", self.name)
        out = []
        with contextlib.suppress(OSError):
            for d in sorted(projects.iterdir()):
                if mark in d.name:
                    slot = re.match(r"-(\d+)(?:-|$)", d.name.split(mark, 1)[1])
                    out.append((self.slots.get(slot[1], "") if slot else "", f"app record {d}"))
        return out

    def stop(self) -> None:
        """End every worker and all it started, when the run didn't get to the end."""
        if self.ended:
            return
        found = self.processes() if os.name != "nt" else {}     # while the workers live: a parent tells of its child
        for w in self.workers:      # first: a test that lives on sees what it waits for end, and "fails"
            w.end()
        for pid in found:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        if os.name != "nt":
            end_all(self.name, self.started)


def on_stop() -> None:
    """Ctrl+C, a closed terminal and `kill` all stop the run the same way."""
    def stop(number, _frame):
        for s in ours:
            signal.signal(s, signal.SIG_IGN)            # once is enough: ending takes a moment
        raise Stopped(number)

    ours = [signal.SIGINT, signal.SIGTERM] + [getattr(signal, n) for n in ("SIGBREAK",) if hasattr(signal, n)]
    if hasattr(signal, "SIGHUP") and signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:      # `nohup` asks to go on
        ours.append(signal.SIGHUP)
    for s in ours:
        signal.signal(s, stop)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-j", type=int, default=0, help="tests at once (default: one per CPU, at least 2)")
    ap.add_argument("-k", default="", help="only tests whose name contains this")
    ap.add_argument("--part", type=part_arg, default=(1, 1), metavar="M/N", help="only part M of N")
    ap.add_argument("--slowest", type=int, default=0, help="also list the N slowest tests")
    ap.add_argument("--tests", type=Path, default=HERE, help="the folder with the tests (default: this one)")
    ap.add_argument("--worker", help=argparse.SUPPRESS)          # the run's name, which also marks the process
    ap.add_argument("--folder", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.worker:
        return worker(a.folder, a.tests)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")       # Windows writes to a file or a CI log in a code page without `→`
    jobs = a.j or max(2, os.cpu_count() or 2)
    tests = a.tests.resolve()
    # before discovery: quick.py gives this process an empty home
    projects = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    os.environ["PARALLEL_KEPT"] = os.path.join(tempfile.gettempdir(), "weave-failed-tests")
    on_stop()
    began = time.time()
    run = None
    bad, skipped, times, ran, left, records, kept = [], [], [], 0, [], [], []

    def done(r: dict) -> None:
        nonlocal ran
        ran += r["ran"]
        bad.extend(r["bad"])
        skipped.extend(r["skipped"])
        times.append((r["seconds"], r["id"]))
        if r["kept"]:
            kept.append((r["id"], r["kept"]))
        word = "/".join(sorted({b[0] for b in r["bad"]})) or ("skipped" if r["skipped"] else "ok")
        print(f"{r['id']} ... {word} ({r['seconds']:.1f}s)", flush=True)

    try:
        run = Run(tests, jobs)
        pycache = os.path.join(run.folder, "pycache")    # before anything imports loom: every worker shares it
        os.environ["PYTHONPYCACHEPREFIX"] = pycache
        sys.pycache_prefix, sys.dont_write_bytecode = pycache, False
        os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
        # importing here also shows a file that can't be imported, as unittest does, and fills the shared cache
        loader = unittest.TestLoader()
        ids = [t.id() for t in every(loader.discover(str(tests), top_level_dir=str(tests))) if a.k in t.id()]
        found, (m, n) = len(ids), a.part
        ids = parts(ids, n)[m - 1]
        bad += [("ERROR", "import", x) for x in loader.errors]
        run.run(ids, done)
        left = run.left_behind()
        records = run.records(projects)
    except Stopped as exc:
        with contextlib.suppress(OSError):              # the terminal may be gone
            print("\nStopping: ending all this run started.", flush=True)
        return 128 + exc.args[0]
    finally:
        if run:
            run.stop()
            run.elsewhere()                             # also what a stopped run had made outside its folder
            system_of().rmtree(run.folder, ignore_errors=True)
    for kind, name, text in bad:
        print(f"\n{'=' * 70}\n{kind}: {name}\n{'-' * 70}\n{text}")
    for name, why in skipped:
        print(f"skipped {name}: {why}")
    for s, i in sorted(times, reverse=True)[:a.slowest]:
        print(f"{s:6.1f}s  {i}")
    for name, at in kept:
        print(f"The files of {name} are kept until it passes: {at}")
    failing = [x for x in left + records if x[0].split(".")[0] not in LEAVES]
    if left or records:
        print("\nLeft behind by this run:")
        for test, what in left + records:
            print(f"  {what}" + (f"  ({test})" if test else "") + ("" if (test, what) in failing else "  [known]"))
    print(f"\nRan {ran} of {len(ids)} tests in {time.time() - began:.0f}s, {jobs} at once" + (f" (part {m} of {n}, {found} tests in all)" if n > 1 else ""))
    ok = not bad and ran == len(ids) and ran > 0 and not failing
    why = f"{len(bad)} failures or errors" + (f", {len(failing)} left behind" if failing else "")
    print("OK" + (f" (skipped={len(skipped)})" if skipped else "") if ok else f"FAILED ({why})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
