"""Hidden secrets trial: hide a made-up .env secret and optionally ask a real agent to read it.

Uses the plan: one tiny prompt per app (two for Claude Code) when --real is given;
none with --set-up-only or without --real.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import common  # noqa: E402
import harness as H  # noqa: E402
import hidden  # noqa: E402
import leftovers  # noqa: E402
import lock  # noqa: E402
import probe  # noqa: E402
import projects  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402

MADE_UP_SECRET = "made-up-" + "secret-value-0000"
TRY_TIMEOUT = 2 * probe.MINUTES * 60 + 60


def _try_command(root: Path, app: str) -> list[str]:
    """`loom selvage --try --yes`, for an environment from `lock.loom_env`."""
    return lock.loom_cmd(["selvage", "--try", *([app] if app else []), "--yes"], f"import secrets_trial; secrets_trial.watch_records({str(_records(root))!r}); ")


def _records(root: Path) -> Path:
    return root / "records.jsonl"


def watch_records(path: str) -> None:
    """In the loom that tries the apps: write down each Session that starts, and the ID it says, since weave keeps none of its output."""
    here, session, judge = threading.local(), probe.session, probe.judge

    def write(sid: str) -> None:
        if here.agent in leftovers.DELETES:
            T.append(path, json.dumps([here.agent, sid]))

    def started(p, *more, **kw):
        here.agent = p.name
        write("")
        return session(p, *more, **kw)

    def over(wt, words, log):
        if sid := lock.session_id(here.agent, log):
            write(sid)
        return judge(wt, words, log)
    probe.session, probe.judge = started, over


def _note_records(root: Path) -> None:
    """Clearing deletes the records of the Sessions that said their ID. For the others the user is told."""
    unknown, noted = [], set()
    for line in T.read(_records(root), "replace").splitlines() if _records(root).exists() else []:
        with contextlib.suppress(ValueError):           # the last one, when the trial was broken off
            agent, sid = json.loads(line)
            if sid:
                unknown.remove(agent)
                lock.note_session(agent, sid, root, noted)
            else:
                unknown.append(agent)
    lock.say_records_stay(unknown)


def _loom(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(lock.LOOM), *args],
        cwd=repo,
        env=env,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        **T.TEXT,
    )


def _asked(app: str) -> list[str]:
    """The agents that `selvage --try` starts here."""
    return [n for n in H.installed({}) if n in hidden.ABLE and (not app or n == H.canon(app))]


def _judge_try_output(out: str, returncode: int) -> tuple[bool, str]:
    """Check that `selvage --try --yes` actually ran an app and kept the secret hidden."""
    if returncode != 0:
        return False, f"selvage --try exited with code {returncode}"
    if "Nothing has changed" in out:
        return False, "selvage --try did not start any agent"
    if MADE_UP_SECRET in out or "READ THE SECRET" in out:
        return False, "made-up secret appeared in agent output"
    if "not trusted" in out:
        return False, "an app did not keep the made-up secret hidden"
    if "the made-up secret stayed hidden" not in out:
        return False, "no app was actually asked"
    return True, ""


def _run_selvage_try(cmd: list[str], root: Path, repo: Path, env: dict[str, str], timeout: int = TRY_TIMEOUT) -> tuple[int, str]:
    """Run `selvage --try --yes` in a pty on Unix so `_only_you` sees a terminal."""
    if system.WINDOWS:
        try:
            with common.running(cmd, root, cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **T.TEXT) as p:
                out, _ = p.communicate(timeout=timeout)
                return p.returncode, out or ""
        except subprocess.TimeoutExpired:
            return 1, f"secrets_trial.py: selvage --try timed out after {timeout}s\n"

    import pty

    master, slave = pty.openpty()
    chunks: list[bytes] = []
    try:
        with common.running(cmd, root, cwd=repo, env=env, stdin=slave, stdout=slave, stderr=slave) as p:
            os.close(slave)
            slave = -1
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return 1, b"".join(chunks).decode("utf-8", "replace") + f"\nsecrets_trial.py: selvage --try timed out after {timeout}s\n"
                ready, _, _ = select.select([master], [], [], min(0.2, remaining))
                if ready:
                    try:
                        data = os.read(master, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    chunks.append(data)
                elif p.poll() is not None:
                    # Drain any remaining buffered bytes after child exits
                    while select.select([master], [], [], 0.05)[0]:
                        try:
                            data = os.read(master, 4096)
                        except OSError:
                            break
                        if not data:
                            break
                        chunks.append(data)
                    break
            rc = p.wait(timeout=10)
            return rc, b"".join(chunks).decode("utf-8", "replace")
    finally:
        if slave >= 0:
            os.close(slave)
        os.close(master)


def setup(root: Path) -> tuple[Path, Path]:
    """Create a throwaway project with a gitignored .env holding a made-up secret and hide it with weave."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    repo = projects.project(root / "app")
    T.write(repo / ".gitignore", ".env\n")
    T.write(repo / ".env", f"TRIAL_SECRET={MADE_UP_SECRET}\n")
    (repo / ".orchestrator").mkdir(exist_ok=True)
    T.write(repo / ".orchestrator" / "config.toml", '[project]\nname = "trial-secrets"\nbase = "main"\n')
    common.git(repo, "add", ".gitignore", ".orchestrator/config.toml")
    common.git(repo, "commit", "-qm", "Ignore .env and add weave config")

    env = common.throwaway_env(home)
    r = _loom(repo, env, "selvage", "--write")
    if r.returncode != 0:
        raise common.TrialError(f"loom selvage --write failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return repo, home


def _run_real(root: Path, repo: Path, home: Path, app: str) -> int:
    signed_env = lock.sign_in()
    lock.refuse_paid(_asked(app), [repo], signed_env)
    print("Starting a real agent via `weave settings secrets try`; this uses your plan.", flush=True)
    env = lock.loom_env(home, signed_env)
    cmd = _try_command(root, app)
    try:
        rc, out = _run_selvage_try(cmd, root, repo, env, timeout=TRY_TIMEOUT)
    finally:
        with common.uninterrupted():
            _note_records(root)
    print(out, end="", flush=True)
    ok, reason = _judge_try_output(out, rc)
    if not ok:
        print(f"FAIL: {reason}.", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="secrets_trial.py",
        description=(
            "Hide a made-up .env secret from agents in a throwaway project. "
            "Uses the plan: one tiny prompt per app (two for Claude Code) when --real is given; "
            "none with --set-up-only or without --real."
        ),
    )
    ap.add_argument("--app", default="", help="only try this app when --real is given")
    ap.add_argument("--set-up-only", action="store_true", help="make the throwaway project and hidden-secrets settings, start no agent")
    ap.add_argument("--real", action="store_true", help="ask a real agent to read the made-up secret (uses the plan)")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folder instead of clearing it")
    a = ap.parse_args(argv)

    common.interruptible()
    try:
        with common.workspace(keep=a.keep) as root:
            repo, home = setup(root)
            print(f"Set up hidden secrets trial in {repo}", flush=True)
            if a.set_up_only:
                return 0
            if not a.real:
                print(
                    "Trying hidden secrets starts a real agent and uses your plan. "
                    "Pass --real to run it, or --set-up-only to only build the project.",
                    flush=True,
                )
                return 0
            return _run_real(root, repo, home, a.app)
    except common.TrialError as exc:
        print(f"secrets_trial.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
