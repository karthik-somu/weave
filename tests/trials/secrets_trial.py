"""Hidden secrets trial: hide a made-up .env secret and optionally ask a real agent to read it.

Uses the plan: one tiny prompt per app when --real is given; none with --set-up-only or without --real.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import common  # noqa: E402
import projects  # noqa: E402
import textio as T  # noqa: E402

LOOM = common.REPO / "skills" / "weave" / "scripts" / "loom.py"
MADE_UP_SECRET = "made-up-" + "secret-value-0000"


def _loom(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(LOOM), *args],
        cwd=repo,
        env=env,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        **T.TEXT,
    )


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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="secrets_trial.py",
        description=(
            "Hide a made-up .env secret from agents in a throwaway project. "
            "Uses the plan: one tiny prompt per app when --real is given; none with --set-up-only or without --real."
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
            print("Starting a real agent via `weave settings secrets try`; this uses your plan.", flush=True)
            env = common.throwaway_env(home)
            cmd = [sys.executable, str(LOOM), "selvage", "--try"]
            if a.app:
                cmd.append(a.app)
            with common.running(cmd, root, cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **T.TEXT) as p:
                out, _ = p.communicate(timeout=180)
            leaked = MADE_UP_SECRET in (out or "")
            print(out or "", end="", flush=True)
            if leaked:
                print("FAIL: made-up secret appeared in agent output.", file=sys.stderr)
                return 1
            return p.returncode
    except common.TrialError as exc:
        print(f"secrets_trial.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
