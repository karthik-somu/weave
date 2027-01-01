"""Copies and lending trial: make a local Test copy, lend a Change, build a commit there, and bring it back.

Uses the plan: none (runs only git and weave commands, no agent).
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


def _loom(repo: Path, env: dict[str, str], *args: str) -> str:
    r = subprocess.run(
        [sys.executable, str(LOOM), *args],
        cwd=repo,
        env=env,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        **T.TEXT,
    )
    if r.returncode != 0:
        raise common.TrialError(f"loom {' '.join(args)} failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def setup(root: Path) -> tuple[Path, Path, Path]:
    """Create a throwaway home, a bare remote, and a Live copy with two small Features."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    bare = root / "remote.git"
    bare.mkdir(parents=True, exist_ok=True)
    common.git(bare, "init", "-q", "--bare", "-b", "main")

    live = projects.project(root / "live")
    common.git(live, "remote", "add", "origin", str(bare))
    common.git(live, "push", "-q", "-u", "origin", "main")

    env = common.throwaway_env(home)
    (live / ".orchestrator").mkdir(exist_ok=True)
    T.write(live / ".orchestrator" / "config.toml", '[project]\nname = "trial-copies"\nbase = "main"\n')
    for feat in ("alpha", "beta"):
        issues = live / ".orchestrator" / "features" / feat / "issues"
        issues.mkdir(parents=True, exist_ok=True)
        T.write(issues.parent / "spec.md", f"# Feature {feat}\n\nMade up for copies trial.\n")
        T.write(
            issues / "01-work.md",
            f"# 01: {feat} work\n\n**What to build:** Add `src/{feat}.py`.\n\n**Blocked by:** none\n\n"
            f"**Status:** ready-for-agent\n\n**State:** READY\n\n**Type:** code\n\n"
            f"**Owns:** src/{feat}.py\n\n**Size:** XS\n\n**Risk:** low\n\n**Tier:** fast\n\n"
            f"**Verify:**\n- `python3 -c \"import pathlib; assert pathlib.Path('src/{feat}.py').exists()\"`\n\n"
            f"- [ ] `src/{feat}.py` exists\n\n"
            f"## Test contract\n\n"
            f"- `src/{feat}.py`: file exists\n",
        )
    common.git(live, "add", "-A")
    common.git(live, "commit", "-qm", "Add alpha and beta features")
    common.git(live, "push", "-q", "origin", "main")
    return live, home, root / "test-copy"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="copies_trial.py",
        description=(
            "Try weave copies and lending on a throwaway Live copy and local Test copy. "
            "Uses the plan: none (runs no agent)."
        ),
    )
    ap.add_argument("--set-up-only", action="store_true", help="make the throwaway Live copy and Features, then stop")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folder instead of clearing it")
    a = ap.parse_args(argv)

    common.interruptible()
    try:
        with common.workspace(keep=a.keep) as root:
            live, home, copy_dir = setup(root)
            print(f"Set up copies trial in {live}", flush=True)
            if a.set_up_only:
                return 0
            env = common.throwaway_env(home)
            _loom(live, env, "thread", "alpha", "--approve")
            _loom(live, env, "spool", "--to", f"here:{copy_dir}", "--test", "--name", copy_dir.name, "--go")
            _loom(live, env, "lend", "alpha", "--to", copy_dir.name)

            # Build a commit for alpha in the Test copy and mark its Ticket INTEGRATED
            common.git(copy_dir, "checkout", "-q", "-b", "weave/alpha")
            (copy_dir / "src").mkdir(exist_ok=True)
            T.write(copy_dir / "src" / "alpha.py", 'def alpha() -> str:\n    return "from-test-copy"\n')
            ticket = copy_dir / ".orchestrator" / "features" / "alpha" / "issues" / "01-work.md"
            T.write(ticket, T.read(ticket).replace("**State:** READY", "**State:** INTEGRATED"))
            common.git(copy_dir, "add", "src/alpha.py", ".orchestrator/features/alpha/issues/01-work.md")
            common.git(copy_dir, "commit", "-qm", "alpha/01: implement alpha")

            # Bring the Change back to the Live copy and verify it arrived
            _loom(live, env, "lend", "--back", copy_dir.name)
            got_code = common.git(live, "show", "weave/alpha:src/alpha.py")
            if "from-test-copy" not in got_code:
                raise common.TrialError("Live copy does not contain the commit from the Test copy")
            live_ticket = T.read(live / ".orchestrator" / "features" / "alpha" / "issues" / "01-work.md")
            if "**State:** INTEGRATED" not in live_ticket:
                raise common.TrialError("Live copy did not record alpha/01 as INTEGRATED")
            print(f"Brought back alpha from {copy_dir.name}; Live copy has weave/alpha with src/alpha.py.", flush=True)
            return 0
    except common.TrialError as exc:
        print(f"copies_trial.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
