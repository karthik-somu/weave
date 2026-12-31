"""Run the tests of the current commit on a computer: python3 tests/trials/computers.py NAME [TEST...]

NAME is `this` for this computer, or one from ~/.weave/trials.toml. TEST is part of a test's name; without one all tests run.

The commit goes there as a tar on stdin, behind a small program that unpacks it in a new folder, gives the tests a throwaway home
and temporary folder, and clears all of it. When stdin closes before the end, as after Ctrl+C or a lost connection, it stops the
tests and clears."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

import common
import system

# The line that reaches the computer, through ssh, cmd or PowerShell, and wsl: it holds no quote, `$` or `%`
BOOT = "import sys;i=sys.stdin.buffer;exec(i.read(int(i.readline())))"

# Sent first: it takes weave's scripts from the commit itself, and `common` and this file from here
START = '''
import importlib.abc, importlib.util, io, json, os, sys, tarfile
job = json.loads(i.readline())
tar = tarfile.open(fileobj=io.BytesIO(i.read(job["size"])))
sources = dict(job["sources"])
for m in tar:
    if m.isfile() and m.name.startswith("skills/weave/scripts/") and m.name.endswith(".py"):
        sources.setdefault(m.name.rpartition("/")[2][:-3], tar.extractfile(m).read().decode("utf-8"))
class Sent(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        return importlib.util.spec_from_loader(name, self) if name in sources else None
    def exec_module(self, module):
        module.__file__ = os.path.abspath(os.path.join("sent", "tests", "trials", module.__name__ + ".py"))
        exec(compile(sources[module.__name__], module.__name__ + ".py", "exec"), module.__dict__)
sys.meta_path.insert(0, Sent())
import computers
computers.there(job, tar)
'''


def there(job: dict, tar: tarfile.TarFile) -> None:
    """On the computer that runs the tests. It ends the process."""
    common.interruptible()
    gone, at_work, code = threading.Event(), [], 0

    def watch() -> None:
        with contextlib.suppress(OSError):
            while os.read(0, 1024):
                pass
        gone.set()
        for p in at_work:
            system.end_tree(p, hard=True)

    try:
        with common.workspace(job["folder"]) as root:
            src, tmp, home = root / "s", root / "t", root / "h"
            for d in (src, tmp, home):
                d.mkdir()
            tar.extractall(src, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
            env = {**common.throwaway_env(home), "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp)}
            for args in (["init", "-q"], ["add", "-A", "-f"], ["commit", "-qm", "trial"]):
                common.git(src, *args, env=env)
            threading.Thread(target=watch, daemon=True).start()
            for name in job["tests"] or [""]:
                if gone.is_set():
                    break
                argv = [sys.executable, "tests/parallel.py", *(["-k", name] if name else [])]
                sys.stdout.flush()
                with common.running(argv, root, cwd=src, env=env, stdin=subprocess.DEVNULL) as p:
                    at_work[:] = [p]
                    if gone.is_set():
                        break
                    p.wait()
                code = code or (p.returncode if p.returncode >= 0 else 128 - p.returncode)
    except common.TrialError as exc:
        print(exc)
        code = 2
    except KeyboardInterrupt:
        code = 130
    sys.stdout.flush()
    os._exit(130 if gone.is_set() else code)            # not waiting for the thread that reads stdin


def command(computer: dict | None) -> list[str]:
    """What starts the program that waits for the commit. `computer`: from the private file; None for this one."""
    if computer is None:
        return [sys.executable, "-c", BOOT]
    windows = computer["system"] == "windows"
    python = computer.get("python") or ("python" if windows else "python3")
    if wsl := computer.get("wsl"):
        line = f"wsl.exe -d {wsl} --exec bash -lc \"{python} -c '{BOOT}'\""
    else:
        line = f'{system.quote(python, windows)} -c "{BOOT}"'
    return ["ssh", "-o", "BatchMode=yes", computer["ssh"], line]


def payload(repo: Path, tests: list[str], folder: str) -> bytes:
    tar = subprocess.run(["git", "-c", "core.autocrlf=false", "archive", "--format=tar", "HEAD"], cwd=repo, check=True, capture_output=True,
                         env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}).stdout
    here = Path(__file__).resolve().parent
    job = {"size": len(tar), "tests": tests, "folder": folder,
           "sources": {n: (here / f"{n}.py").read_text(encoding="utf-8") for n in ("common", "computers")}}
    start = START.encode("ascii")
    return str(len(start)).encode() + b"\n" + start + json.dumps(job).encode("ascii") + b"\n" + tar


def report(lines: list[str], code: int) -> list[str]:
    """What is worth reading: the failures, or the sum when all passed."""
    if code == 0:
        return [x for x in lines if x.startswith(("Ran ", "OK", "still there: "))]
    at = next((n for n, x in enumerate(lines) if x.startswith("=" * 70)), None)
    return lines[-40:] if at is None else lines[at:]


def run(argv: list[str], data: bytes) -> tuple[int, list[str]]:
    """Send the commit and collect what comes back. stdin stays open to the end: closing it is how the other side is stopped."""
    p = system.start(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)      # Ctrl+C reaches only this script
    out: list[bytes] = []
    try:
        try:
            p.stdin.write(data)
            p.stdin.flush()
        except OSError:
            pass                        # it ended already; what it said is below
        out += iter(p.stdout.readline, b"")
        code = p.wait()
    except KeyboardInterrupt:
        with common.uninterrupted():
            try:
                p.stdin.close()
                p.stdin = None
                p.communicate(timeout=120)          # the other side clears
            except (OSError, subprocess.TimeoutExpired):
                pass
        raise
    finally:
        system.end_tree(p, hard=True)
        p.wait()
    return code, b"".join(out).decode("utf-8", "replace").splitlines()


def main(argv: list[str] | None = None, repo: Path = common.REPO) -> int:
    ap = argparse.ArgumentParser(prog="computers.py", description=__doc__.splitlines()[0])
    ap.add_argument("computer", help="`this`, or a name from the private file")
    ap.add_argument("tests", nargs="*", help="only tests whose name contains one of these")
    a = ap.parse_args(argv)
    common.interruptible()
    began = time.monotonic()
    try:
        where = None if a.computer == "this" else common.computer(a.computer)
        commit = common.git(repo, "rev-parse", "--short", "HEAD")
        data = payload(repo, a.tests, (where or {}).get("folder", ""))
        print(f"Running {', '.join(a.tests) or 'all tests'} of commit {commit} on {a.computer} …", flush=True)
        code, lines = run(command(where), data)
    except common.TrialError as exc:
        print(f"computers.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(f"Stopped after {time.monotonic() - began:.0f}s.")
        return 130
    print("\n".join(report(lines, code)))
    print(f"Exit code {code} after {time.monotonic() - began:.0f}s on {a.computer} (commit {commit})")
    return code


if __name__ == "__main__":
    sys.exit(main())
