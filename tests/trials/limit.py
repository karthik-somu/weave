"""Real plan limit trial: read the current plan limit, and only use it up when --use-it-up and --real are both given.

Uses the plan: none by default (reads the plan limit only); with --use-it-up and --real it uses up the short window.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import common  # noqa: E402
import allowance as AL  # noqa: E402
import harness as H  # noqa: E402
import lock  # noqa: E402
import projects  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402


def setup(root: Path) -> tuple[Path, Path]:
    """Create a throwaway home and project for the plan limit trial."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    repo = projects.project(root / "app")
    return repo, home


def _read(agent: str) -> AL.Reading:
    """The plan limit, read in the environment that the agent gets, so it is that account's."""
    with mock.patch.dict(os.environ, lock.sign_in(), clear=True):
        return AL.read(agent)


def _show_reading(reading: AL.Reading) -> None:
    if reading.error:
        print(f"{reading.harness}: could not read plan limit ({reading.error})", flush=True)
        return
    if reading.charges:
        print(f"{reading.harness}: warning: {reading.charges}", flush=True)
    for w in reading.windows:
        print(f"{reading.harness}: {w.name}: {w.used:.1f}% used", flush=True)
    if reading.refused:
        print(f"{reading.harness}: limit reached", flush=True)


def _agent_cmd(agent: str, exe: str, index: int) -> list[str] | None:
    """Single-prompt CLI command for each supported agent."""
    if agent == "claude-code":
        return [exe, "-p", f"Reply with the number {index}.", "--no-session-persistence"]
    if agent == "codex":
        return [exe, "exec", "--ephemeral", f"Reply with {index}."]
    if agent == "antigravity":
        return [exe, "-p", f"Reply with {index}."]
    return None


def _limit_reached(reading: AL.Reading) -> bool:
    short = reading.quick()
    return bool(reading.refused or (short and short.used >= 100.0))


def _use_it_up(root: Path, repo: Path, agent: str, max_calls: int) -> int:
    if agent not in AL.CAN_READ or _agent_cmd(agent, "x", 1) is None:
        print(f"limit.py: {agent} has no supported plan-limit or single-prompt command", file=sys.stderr)
        return 2
    known = H.KNOWN.get(agent, {})
    exe = shutil.which(known.get("bin", ""))
    if not exe:
        print(f"limit.py: `{known.get('bin') or agent}` is not on PATH", file=sys.stderr)
        return 2
    env = lock.sign_in()
    lock.refuse_paid([agent], [repo], env)
    print(f"Starting a real {agent} agent to use up the short window; this uses your plan.", flush=True)
    reading = _read(agent)
    _show_reading(reading)
    if reading.error or reading.charges:
        print(f"limit.py: refusing to run {agent}: {reading.error or reading.charges}", file=sys.stderr)
        return 2
    if _limit_reached(reading):
        print("Plan limit reached after 0 calls.", flush=True)
        return 0
    noted: set[tuple[str, str]] = set()
    unknown = 0         # calls that kept a record and said no ID
    try:
        for i in range(1, max_calls + 1):
            cmd = _agent_cmd(agent, exe, i)
            assert cmd is not None
            unknown += agent == "antigravity"       # the others keep no record of these calls
            try:
                with common.running(system.program(cmd), root, cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **T.TEXT) as p:
                    out, _ = p.communicate(timeout=120)
                    rc = p.returncode
            except subprocess.TimeoutExpired:
                print(f"limit.py: {agent} call {i} timed out", file=sys.stderr)
                return 1
            if agent == "antigravity" and (sid := lock.session_id(agent, out or "")):
                lock.note_session(agent, sid, root, noted)
                unknown -= 1
            reading = _read(agent)
            _show_reading(reading)
            if _limit_reached(reading):
                print(f"Plan limit reached after {i} calls.", flush=True)
                return 0
            if rc != 0:
                tail = (out or "").strip()[-400:]
                print(f"limit.py: {agent} call {i} failed (exit {rc})" + (f":\n{tail}" if tail else ""), file=sys.stderr)
                return 1
            if reading.error or reading.charges:
                print(f"limit.py: stopped after {i} calls: {reading.error or reading.charges}", file=sys.stderr)
                return 1
        print(f"Plan limit was not reached after {max_calls} calls.", file=sys.stderr)
        return 1
    finally:
        if unknown:
            lock.say_records_stay([agent])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="limit.py",
        description=(
            "Check a real plan limit in a throwaway project. "
            "Uses the plan: none by default (reads the plan limit only); "
            "never uses up a limit unless --use-it-up and --real are both given."
        ),
    )
    ap.add_argument("--agent", default="claude-code", help="agent to check (default: claude-code)")
    ap.add_argument("--set-up-only", action="store_true", help="make the throwaway project and start no agent")
    ap.add_argument("--use-it-up", action="store_true", help="actually use up the short window (also requires --real)")
    ap.add_argument("--real", action="store_true", help="allow starting a real agent (required with --use-it-up)")
    ap.add_argument("--max-calls", type=int, default=20, help="safety cap on calls when --use-it-up is given")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folder instead of clearing it")
    a = ap.parse_args(argv)

    agent = H.canon(a.agent)
    common.interruptible()
    try:
        with common.workspace(keep=a.keep) as root:
            repo, home = setup(root)
            print(f"Set up plan limit trial in {repo} (agent={agent})", flush=True)
            if a.set_up_only:
                return 0
            if not a.use_it_up:
                reading = _read(agent)
                _show_reading(reading)
                return 0
            if not a.real:
                print(
                    "Using up a plan limit starts a real agent and uses your plan. "
                    "Pass both --use-it-up and --real to do so.",
                    flush=True,
                )
                return 0
            return _use_it_up(root, repo, agent, a.max_calls)
    except common.TrialError as exc:
        print(f"limit.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
