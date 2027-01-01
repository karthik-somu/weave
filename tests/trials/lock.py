"""Spending lock trial: throwaway agent settings, a made-up key, and checking the init record. The other scripts take from here
what keeps a real agent from costing money.

Uses the plan: one tiny prompt when --real is given; none with --set-up-only or without --real.
"""
from __future__ import annotations

import argparse
import contextlib
import json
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
import guard as G  # noqa: E402
import projects  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402

MADE_UP_KEY = "sk-made-up-" + "trial-lock-0000"


@contextlib.contextmanager
def with_home(home: Path, *, claude_dir: Path | None = None):
    """Temporarily point HOME, USERPROFILE (and optionally CLAUDE_CONFIG_DIR) at a throwaway folder."""
    keys = ("HOME", "USERPROFILE") + (("CLAUDE_CONFIG_DIR",) if claude_dir is not None else ())
    prev = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["HOME"] = str(home)
        os.environ["USERPROFILE"] = str(home)
        if claude_dir is not None:
            os.environ["CLAUDE_CONFIG_DIR"] = str(claude_dir)
        yield
    finally:
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---------------------------------------------------------------- before a real agent starts in the user's own sign-in

def _strict(load):
    """guard.py takes settings that it can't read for empty ones. Here they end the script."""
    def read(p: Path) -> dict:
        try:
            d = load(p)
        except (FileNotFoundError, NotADirectoryError):
            return {}
        except (OSError, ValueError) as exc:
            raise common.TrialError(f"{p} can't be read ({type(exc).__name__})") from None
        if not isinstance(d, dict) or not isinstance(d.get("env", {}), dict):
            raise common.TrialError(f"{p} can't be read: it isn't laid out as settings are")
        return d
    return read


def refuse_paid(agents: list[str], folders: list[Path], env: dict[str, str], *, own_threads: bool = False) -> None:
    """Ends the script when one of these agents might cost money in `env`, by the user's real settings, which are only read.
    To be called in the user's own home, before the first agent. A yes to paid use counts for other work, not for a trial.
    `own_threads`: an app starts Claude Code itself, without weave's settings for one Session, so the lock has to be on."""
    for agent in dict.fromkeys(agents):
        if agent not in G.CHECKED:
            raise common.TrialError(f"not started: weave can't tell whether {agent} might cost money")
        try:
            with mock.patch.object(G, "_json", _strict(T.load_json)), mock.patch.object(G, "_toml", _strict(T.load_toml)):
                why = G.why_not(agent, folders, env) or "; ".join(G.found(agent, folders, env))
                if not why and own_threads and agent == "claude-code" and G.lock_state() != "on":
                    why = "this app needs weave's spending lock in your Claude Code settings (`weave settings spending on`)"
        except (common.TrialError, G.GuardError) as exc:
            why = str(exc)
        except Exception as exc:        # whatever it is, nothing is known then
            why = f"its settings can't be read ({type(exc).__name__})"
        if why:
            raise common.TrialError(f"not started, {agent}: {why}")


# ---------------------------------------------------------------- the trial of the lock itself

def setup(root: Path) -> tuple[Path, Path, Path]:
    """Create a throwaway project, home, and Claude settings folder with weave's spending lock on."""
    home = root / "home"
    claude_dir = home / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    repo = projects.project(root / "app")
    settings = claude_dir / "settings.json"
    T.write(settings, json.dumps({"permissions": {"defaultMode": "bypassPermissions"}}, indent=2) + "\n")

    with with_home(home, claude_dir=claude_dir):
        G.lock(True)
    return repo, home, settings


def _parse_init(output: str) -> tuple[str, str]:
    """Extract (permissionMode, apiKeySource) from Claude Code's stream-json init record."""
    for line in output.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "system" and d.get("subtype") == "init":
            return str(d.get("permissionMode", "")), str(d.get("apiKeySource", ""))
    return "", ""


def _run_real(root: Path, repo: Path, home: Path, *, timeout: int = 120) -> int:
    print("Starting a real claude agent with a made-up key to check the spending lock; this uses a tiny bit of your plan.", flush=True)
    exe = shutil.which("claude")
    if not exe:
        print("lock.py: `claude` is not on PATH", file=sys.stderr)
        return 2
    env = AL.clean_env(common.throwaway_env(home))
    env["ANTHROPIC_API_KEY"] = MADE_UP_KEY
    cmd = [
        exe,
        "-p",
        "Reply with ok.",
        "--permission-mode",
        "bypassPermissions",
        "--output-format",
        "stream-json",
        "--verbose",
        "--no-session-persistence",
    ]
    try:
        with common.running(system.program(cmd), root, cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **T.TEXT) as p:
            out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"lock.py: claude timed out after {timeout}s", file=sys.stderr)
        return 1
    mode, source = _parse_init(out or "")
    print(f"Init record: permissionMode={mode or '(missing)'}, apiKeySource={source or '(missing)'}", flush=True)
    if not mode or not source:
        tail = (out or "").strip()[-400:]
        if tail:
            print(f"claude output:\n{tail}", file=sys.stderr)
        print("Spending lock check failed: missing init record.", flush=True)
        return 1
    ok = mode != "bypassPermissions" and source != "ANTHROPIC_API_KEY"
    print("Spending lock held." if ok else "Spending lock did NOT hold.", flush=True)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="lock.py",
        description=(
            "Try weave's spending lock in a throwaway settings folder with a made-up key. "
            "Uses the plan: one tiny prompt when --real is given; none with --set-up-only or without --real."
        ),
    )
    ap.add_argument("--set-up-only", action="store_true", help="make the throwaway settings and apply the lock, start no agent")
    ap.add_argument("--real", action="store_true", help="start a real agent to check its init record (uses the plan)")
    ap.add_argument("--timeout", type=int, default=120, help="seconds to wait for claude before failing (default: 120)")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folder instead of clearing it")
    a = ap.parse_args(argv)

    common.interruptible()
    try:
        with common.workspace(keep=a.keep) as root:
            repo, home, settings = setup(root)
            print(f"Set up spending lock trial in {repo} (settings: {settings})", flush=True)
            if a.set_up_only:
                return 0
            if not a.real:
                print(
                    "This script starts a real agent and uses your plan. "
                    "Pass --real to run it, or --set-up-only to only verify the lock settings.",
                    flush=True,
                )
                return 0
            return _run_real(root, repo, home, timeout=a.timeout)
    except (common.TrialError, G.GuardError) as exc:
        print(f"lock.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
