"""Real plan limit trial: read the current plan limit, and only use it up when --use-it-up and --real are both given.

Uses the plan: none by default (reads the plan limit only); with --use-it-up and --real it uses up the short window.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import common  # noqa: E402
import allowance as AL  # noqa: E402
import harness as H  # noqa: E402
import projects  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402


def setup(root: Path) -> tuple[Path, Path]:
    """Create a throwaway home and project for the plan limit trial."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    repo = projects.project(root / "app")
    return repo, home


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


def _use_it_up(root: Path, repo: Path, home: Path, agent: str, max_calls: int) -> int:
    print(f"Starting a real {agent} agent to use up the short window; this uses your plan.", flush=True)
    known = H.KNOWN.get(agent, {})
    exe = shutil.which(known.get("bin", ""))
    if not exe:
        print(f"limit.py: `{known.get('bin') or agent}` is not on PATH", file=sys.stderr)
        return 2
    env = common.throwaway_env(home)
    for i in range(1, max_calls + 1):
        reading = AL.read(agent)
        _show_reading(reading)
        short = reading.quick()
        if reading.refused or (short and short.used >= 100.0):
            print(f"Plan limit reached after {i - 1} calls.", flush=True)
            return 0
        cmd = [exe, "-p", f"Reply with the number {i}.", "--no-session-persistence"] if agent == "claude-code" else [exe, "exec", f"Reply with {i}."]
        with common.running(system.program(cmd), root, cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as p:
            p.wait()
    _show_reading(AL.read(agent))
    return 0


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
                reading = AL.read(agent)
                _show_reading(reading)
                return 0
            if not a.real:
                print(
                    "Using up a plan limit starts a real agent and uses your plan. "
                    "Pass both --use-it-up and --real to do so.",
                    flush=True,
                )
                return 0
            return _use_it_up(root, repo, home, agent, a.max_calls)
    except common.TrialError as exc:
        print(f"limit.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
