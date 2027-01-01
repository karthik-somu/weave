"""Small autorun trial with real agents in an app (T3 Code, Orca, herdr or none).

Uses the plan: yes when --real is given (one tiny build and one review Session per Ticket);
none with --set-up-only or without --real.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import common  # noqa: E402
import harness as H  # noqa: E402
import projects  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402

LOOM = common.REPO / "skills" / "weave" / "scripts" / "loom.py"
LOOPBACK = "127." + "0.0.1"
APP_ALIASES = {
    "t3": "t3",
    "t3 code": "t3",
    "t3-code": "t3",
    "orca": "orca",
    "herdr": "herdr",
    "none": "none",
}


def normalize_app(raw: str) -> str:
    key = (raw or "none").strip().lower()
    if key not in APP_ALIASES:
        raise argparse.ArgumentTypeError(f"app must be one of: t3, orca, herdr, none (got {raw!r})")
    return APP_ALIASES[key]


def _profile_toml(name: str, role: str) -> str:
    known = H.KNOWN.get(name, {})
    models = known.get("models") or {"deep": "default", "standard": "default", "fast": "default"}
    model_items = ", ".join(f'{k} = "{v}"' for k, v in models.items())
    return (
        f"[harness.{name}]\n"
        f'roles = ["{role}"]\n'
        f"models = {{ {model_items} }}\n"
        f"context = 200000\n"
    )


def _ticket_md(index: int, builder: str) -> str:
    nn = f"{index:02d}"
    return (
        f"# {nn}: Tiny item {index}\n\n"
        f"**What to build:** Add `item_{index}()` in `src/item_{index}.py` returning `{index}`, "
        f"and one unittest in `tests/test_item_{index}.py`.\n\n"
        "**Blocked by:** none\n\n"
        "**Status:** ready-for-agent\n\n"
        "**Attempts:** 0\n\n"
        "**State:** READY\n\n"
        "**Type:** code\n\n"
        f"**Owns:** src/item_{index}.py, tests/test_item_{index}.py\n\n"
        "**Size:** XS\n\n"
        "**Risk:** low\n\n"
        "**Tier:** fast\n\n"
        f"**Harness:** {builder}\n\n"
        "**Verify:**\n"
        f"- `python3 -m unittest tests/test_item_{index}.py`\n\n"
        f"- [ ] `item_{index}()` returns `{index}`\n\n"
        "## Test contract\n\n"
        f"- `tests/test_item_{index}.py::test_item_{index}`: returns `{index}`\n"
    )


def setup(root: Path, *, app: str, builder: str, reviewer: str, tickets: int) -> tuple[Path, Path]:
    """Create the throwaway project, config.toml, plan and tiny Tickets inside `root`."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    repo = projects.project(root / "app")
    orch = repo / ".orchestrator"
    feat = orch / "features" / "trial"
    issues = feat / "issues"
    issues.mkdir(parents=True, exist_ok=True)

    b_name = H.canon(builder)
    r_name = H.canon(reviewer)
    hosts_val = "[]" if app == "none" else f'["{app}"]'
    if b_name == r_name:
        profiles_block = (
            f"[harness.{b_name}]\n"
            f'roles = ["implementer", "reviewer"]\n'
            f'models = {{ deep = "default", standard = "default", fast = "default" }}\n'
            f"context = 200000\n"
        )
    else:
        profiles_block = _profile_toml(b_name, "implementer") + "\n" + _profile_toml(r_name, "reviewer")

    config_text = (
        f"[project]\n"
        f'name = "trial-autorun"\n'
        f'base = "main"\n'
        f'suite = ["python3 -m unittest discover -s tests"]\n\n'
        f"[run]\n"
        f'home = "{b_name}"\n'
        f"hosts = {hosts_val}\n\n"
        f"{profiles_block}"
    )
    T.write(orch / "config.toml", config_text)
    T.write(
        feat / "spec.md",
        "# Trial feature\n\nTiny Tickets with one function and one unittest each.\n",
    )
    for i in range(1, tickets + 1):
        T.write(issues / f"{i:02d}-tiny-item-{i}.md", _ticket_md(i, b_name))

    (repo / "src").mkdir(exist_ok=True)
    (repo / "tests").mkdir(exist_ok=True)
    T.write(repo / "src" / "__init__.py", "")
    T.write(repo / "tests" / "__init__.py", "")
    common.git(repo, "add", "-A")
    common.git(repo, "commit", "-qm", "Add trial plan")
    return repo, home


def _app_server_cmd(app: str, data_dir: Path) -> list[str] | None:
    """Command to start an isolated app server on loopback with its own data folder, if supported."""
    if app == "t3":
        exe = H.host_bin("t3")
        return [exe, "server", "--host", LOOPBACK, "--port", "0", "--data-dir", str(data_dir)] if exe else None
    if app == "herdr":
        exe = H.host_bin("herdr")
        return [exe, "server", "start", "--host", LOOPBACK, "--data-dir", str(data_dir)] if exe else None
    return None


def _ticket_results(repo: Path) -> list[tuple[str, bool]]:
    """Read which trial Tickets passed (INTEGRATED or DONE)."""
    issues_dir = repo / ".orchestrator" / "features" / "trial" / "issues"
    out: list[tuple[str, bool]] = []
    for path in sorted(issues_dir.glob("*.md")):
        text = T.read(path)
        tid = f"trial/{path.name[:2]}"
        passed = "**State:** INTEGRATED" in text or "**State:** DONE" in text
        out.append((tid, passed))
    return out


def _run_real(root: Path, repo: Path, home: Path, *, app: str, builder: str, reviewer: str) -> int:
    print(
        f"Starting real agents ({H.canon(builder)} building, {H.canon(reviewer)} reviewing) "
        f"in app={app}; this uses your plan.",
        flush=True,
    )
    env = common.throwaway_env(home)
    env["WEAVE_HOSTS"] = "" if app == "none" else app
    server_cm = None
    if app != "none":
        data_dir = root / f"{app}-data"
        data_dir.mkdir(exist_ok=True)
        cmd = _app_server_cmd(app, data_dir)
        if cmd:
            server_cm = common.running(cmd, root, cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def run_steps() -> int:
        approve = subprocess.run(
            [sys.executable, str(LOOM), "thread", "trial", "--approve"],
            cwd=repo,
            env=env,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            **T.TEXT,
        )
        if approve.returncode != 0:
            print(approve.stderr or approve.stdout, file=sys.stderr)
            return approve.returncode
        start = subprocess.run(
            [sys.executable, str(LOOM), "treadle", "--start", "now", "trial", "--yes"],
            cwd=repo,
            env=env,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            **T.TEXT,
        )
        if start.returncode != 0:
            print(start.stderr or start.stdout, file=sys.stderr)
            return start.returncode
        with common.running(
            [sys.executable, str(LOOM), "treadle", "--step", "--root", str(repo)],
            root,
            cwd=repo,
            env=env,
        ) as proc:
            proc.wait()
        results = _ticket_results(repo)
        passed = [tid for tid, ok in results if ok]
        failed = [tid for tid, ok in results if not ok]
        print(f"Passed ({len(passed)}/{len(results)}): {', '.join(passed) if passed else 'none'}")
        if failed:
            print(f"Not passed: {', '.join(failed)}")
        return 0 if not failed else 1

    if server_cm is not None:
        with server_cm:
            return run_steps()
    return run_steps()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="autorun.py",
        description=(
            "Run a small autorun with real agents in an app (T3 Code, Orca, herdr or none). "
            "Uses the plan: yes with --real (one tiny build and review Session per Ticket); "
            "none with --set-up-only or without --real."
        ),
    )
    ap.add_argument("--app", type=normalize_app, default="none", help="app to run in: t3, orca, herdr or none")
    ap.add_argument("--builder", default="claude-code", help="building agent (default: claude-code)")
    ap.add_argument("--reviewer", default="antigravity", help="reviewing agent (default: antigravity)")
    ap.add_argument("--tickets", type=int, default=2, help="number of tiny Tickets (default: 2)")
    ap.add_argument("--set-up-only", action="store_true", help="make the project, config and Tickets, and start no agent")
    ap.add_argument("--real", action="store_true", help="start real agents (uses the plan)")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folder instead of clearing it")
    a = ap.parse_args(argv)
    if a.tickets < 1:
        ap.error("--tickets must be at least 1")

    common.interruptible()
    try:
        with common.workspace(keep=a.keep) as root:
            repo, home = setup(root, app=a.app, builder=a.builder, reviewer=a.reviewer, tickets=a.tickets)
            print(f"Set up autorun trial in {repo} (app={a.app}, builder={H.canon(a.builder)}, reviewer={H.canon(a.reviewer)}, tickets={a.tickets})", flush=True)
            if a.set_up_only:
                return 0
            if not a.real:
                print(
                    "This script starts real agents and uses your plan. "
                    "Pass --real to start it, or --set-up-only to only build the project.",
                    flush=True,
                )
                return 0
            return _run_real(root, repo, home, app=a.app, builder=a.builder, reviewer=a.reviewer)
    except common.TrialError as exc:
        print(f"autorun.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
