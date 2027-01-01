"""Small autorun trial with real agents in an app (T3 Code, Orca, herdr or none).

Uses the plan: yes when --real is given (one tiny build and one review Session per Ticket);
none with --set-up-only or without --real.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import common  # noqa: E402
import allowance as AL  # noqa: E402
import guard as G  # noqa: E402
import harness as H  # noqa: E402
import leftovers  # noqa: E402
import lock  # noqa: E402
import projects  # noqa: E402
import system  # noqa: E402
import textio as T  # noqa: E402

LOOM = common.REPO / "skills" / "weave" / "scripts" / "loom.py"
LOOPBACK = "127." + "0.0.1"
_SESSION_UUID_RE = re.compile(
    r"(?:conversation[_ -]?id|conversationId|session[_ -]?id|sessionId|thread[_ -]?id|threadId|conversation)\W+"
    r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})",
    re.I,
)
_OPENCODE_ID_RE = re.compile(r"\b(ses_\w+)\b")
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
        f"[gates]\n"
        f"breaking_review = false\n\n"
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


def _free_port() -> int:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((LOOPBACK, 0))
            return int(s.getsockname()[1])
    except OSError:
        return 0


def _app_server_cmd(app: str, data_dir: Path, repo: Path, port: int) -> list[str] | None:
    """Command to start an isolated app server on loopback with its own data folder, if supported."""
    if app == "t3":
        exe = H.host_bin("t3")
        if not exe:
            return None
        return [
            exe,
            "serve",
            "--mode",
            "desktop",
            "--host",
            LOOPBACK,
            "--port",
            str(port),
            "--base-dir",
            str(data_dir),
            "--no-browser",
            str(repo),
        ]
    return None


def _t3_log_tail(log_path: Path) -> str:
    log = T.read(log_path, "replace").strip()[-400:] if log_path.exists() else ""
    return f":\n{log}" if log else ""


def _t3_exited_early(proc: subprocess.Popen, log_path: Path) -> str:
    return f"t3 serve exited early (code {proc.returncode}){_t3_log_tail(log_path)}"


def _wait_for_t3(
    proc: subprocess.Popen,
    exe: str,
    env: dict[str, str],
    log_path: Path,
    port: int = 0,
    timeout: float = 15.0,
) -> str:
    """Wait until the isolated T3 Code server answers, or return an error message with its log."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return _t3_exited_early(proc, log_path)
        if port > 0:
            try:
                with socket.create_connection((LOOPBACK, port), timeout=0.2):
                    pass
            except OSError:
                time.sleep(0.05)
                continue
        try:
            r = subprocess.run(
                [exe, "thread", "list", "--json"],
                env=env,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=5,
                **T.TEXT,
            )
            if proc.poll() is not None:
                return _t3_exited_early(proc, log_path)
            if r.returncode == 0:
                return ""
            if "No running T3 Code server" not in (r.stdout + r.stderr):
                if port > 0:
                    return ""
                time.sleep(0.1)
                if proc.poll() is None:
                    return ""
                return _t3_exited_early(proc, log_path)
        except (OSError, subprocess.TimeoutExpired):
            pass
        time.sleep(0.2)
    return f"t3 serve did not become ready within {timeout:.0f}s{_t3_log_tail(log_path)}"


def _lock_in_home(home: Path) -> None:
    """Turn weave's spending lock on inside the throwaway home so T3 Code accepts auto threads."""
    claude_dir = home / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    with lock.with_home(home, claude_dir=claude_dir):
        G.lock(True)


def _signed_agent_env(signed_env: dict[str, str]) -> dict[str, str]:
    """Sign-in home variables from `signed_env` for real agent processes launched inside a throwaway weave home."""
    real_home = Path(signed_env.get("HOME") or str(Path.home()))
    out = {
        "HOME": str(real_home),
        "USERPROFILE": signed_env.get("USERPROFILE") or str(real_home),
        "APPDATA": signed_env.get("APPDATA") or str(real_home / "AppData" / "Roaming"),
        "LOCALAPPDATA": signed_env.get("LOCALAPPDATA") or str(real_home / "AppData" / "Local"),
        "XDG_CONFIG_HOME": signed_env.get("XDG_CONFIG_HOME") or str(real_home / ".config"),
        "CLAUDE_CONFIG_DIR": signed_env.get("CLAUDE_CONFIG_DIR") or str(real_home / ".claude"),
        "CODEX_HOME": signed_env.get("CODEX_HOME") or str(real_home / ".codex"),
    }
    for key in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        if key in signed_env:
            out[key] = signed_env[key]
    return out


def _loom_with_signed_agents_cmd(
    root: Path,
    signed_env: dict[str, str],
    agent_env: dict[str, str],
    args: list[str],
    *,
    no_timer: bool = False,
) -> list[str]:
    """Run loom with weave state in the throwaway home while giving real agent calls the user's sign-in."""
    env_file = root / "signed-env.json"
    if not env_file.exists():
        T.write(env_file, json.dumps({"signed": signed_env, "agent": agent_env}))
    timer_patch = "system.timer_missing = lambda: 'trial drives steps itself'; " if no_timer else ""
    code = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        "import allowance, harness, loom, system; "
        "data = json.loads(open(sys.argv[2], encoding='utf-8').read()); "
        "signed, agent = data['signed'], data['agent']; "
        "orig_clean = allowance.clean_env; "
        "allowance.clean_env = lambda environ=None, keys=False: orig_clean(signed if environ is None else environ, keys=keys); "
        "orig_launch = harness.launch_headless; "
        "harness.launch_headless = lambda p, model, wt, bf, log, env, minutes, common='', terminal='', budget=0, pay=False: "
        "orig_launch(p, model, wt, bf, log, {**agent, **(env or {})}, minutes, common, terminal, budget, pay); "
        f"{timer_patch}"
        "sys.exit(loom.main(sys.argv[3:]))"
    )
    return [sys.executable, "-c", code, str(LOOM.parent), str(env_file), *args]


def _start_run_no_timer(
    root: Path,
    repo: Path,
    env: dict[str, str],
    signed_env: dict[str, str],
    agent_env: dict[str, str],
) -> subprocess.CompletedProcess:
    """Start the autorun in `repo` without ever installing a computer-wide system timer."""
    cmd = _loom_with_signed_agents_cmd(
        root, signed_env, agent_env, ["treadle", "--start", "now", "trial", "--yes"], no_timer=True
    )
    return subprocess.run(
        cmd,
        cwd=repo,
        env=env,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        **T.TEXT,
    )


def _note_sessions(repo: Path, root: Path, noted: set[tuple[str, str]]) -> None:
    """Note any non-Claude Session records written by this trial so leftovers.clear() removes them."""
    sessions_dir = repo / ".orchestrator" / "features" / "trial" / "sessions"
    if not sessions_dir.is_dir():
        return
    for path in sorted(sessions_dir.glob("*.json")):
        try:
            data = T.load_json(path)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        harness = H.canon(str(data.get("harness") or ""))
        if harness not in leftovers.DELETES:
            continue
        pattern = _OPENCODE_ID_RE if harness == "opencode" else _SESSION_UUID_RE
        candidates = [str(data.get("shown") or "")]
        log_path = path.with_suffix(".log")
        if log_path.is_file():
            candidates.append(T.read(log_path, "replace"))
        for text in candidates:
            for match in pattern.finditer(text):
                sid = match.group(1)
                key = (harness, sid)
                if key not in noted:
                    leftovers.note("session", f"{harness} {sid}", common.why(root))
                    noted.add(key)


def _run_active(repo: Path) -> bool:
    """Whether the trial autorun is still active according to events.jsonl."""
    events = repo / ".orchestrator" / "events.jsonl"
    if not events.is_file():
        return False
    active = False
    for line in T.read(events, "replace").splitlines():
        try:
            ev = json.loads(line).get("ev")
        except ValueError:
            continue
        if ev == "queue-start":
            active = True
        elif ev == "queue-end":
            active = False
    return active


def _claim_idle(home: Path) -> bool:
    """Whether the Queue script reported nothing left to do without the user."""
    claim = home / ".weave" / "queue.json"
    if not claim.is_file():
        return False
    try:
        return bool(T.load_json(claim).get("idle"))
    except (OSError, ValueError, AttributeError):
        return False


def _end_sessions(repo: Path) -> None:
    """Terminate any detached background Session processes still running for this trial repo."""
    orch = repo / ".orchestrator"
    if not orch.is_dir():
        return
    pids: list[int] = []
    for pf in orch.rglob("*.pid"):
        try:
            d = T.load_json(pf)
            pid = int(d.get("pid") or 0)
            born = str(d.get("born") or "")
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if pid > 0 and (system.same(pid, born) if born else system.alive(pid)):
            pids.append(pid)
    for pid in pids:
        if system.WINDOWS:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(pid, signal.SIGTERM)
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.kill(pid, signal.SIGTERM)
    if pids:
        end = time.monotonic() + 2.0
        while time.monotonic() < end and any(system.alive(pid) for pid in pids):
            time.sleep(0.05)
        for pid in pids:
            if system.alive(pid) and not system.WINDOWS:
                with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                    os.killpg(pid, signal.SIGKILL)
                with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                    os.kill(pid, signal.SIGKILL)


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


def _run_real(
    root: Path,
    repo: Path,
    home: Path,
    *,
    app: str,
    builder: str,
    reviewer: str,
    timeout: float = 600.0,
    poll: float = 1.0,
) -> int:
    if app in ("orca", "herdr"):
        print(
            f"autorun.py: refusing --app {app} with --real: {app} cannot be started in an isolated "
            "throwaway server without touching your live app. Use --app t3 or --app none, or --set-up-only.",
            file=sys.stderr,
        )
        return 2

    signed_env = AL.clean_env()
    lock.refuse_paid([H.canon(builder), H.canon(reviewer)], [repo], signed_env, own_threads=app == "t3")
    print(
        f"Starting real agents ({H.canon(builder)} building, {H.canon(reviewer)} reviewing) "
        f"in app={app}; this uses your plan.",
        flush=True,
    )
    agent_env = _signed_agent_env(signed_env)
    env = common.throwaway_env(home)
    env["WEAVE_HOSTS"] = "" if app == "none" else app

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
        start = _start_run_no_timer(root, repo, env, signed_env, agent_env)
        if start.returncode != 0:
            print(start.stderr or start.stdout, file=sys.stderr)
            return start.returncode
        step_cmd = _loom_with_signed_agents_cmd(root, signed_env, agent_env, ["treadle", "--step", "--root", str(repo)])
        noted_sessions: set[tuple[str, str]] = set()
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                _note_sessions(repo, root, noted_sessions)
                with common.running(step_cmd, root, cwd=repo, env=env) as proc:
                    proc.wait()
                _note_sessions(repo, root, noted_sessions)
                if not _run_active(repo) or _claim_idle(home):
                    break
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(poll, remaining))
        finally:
            with common.uninterrupted():
                _end_sessions(repo)
                _note_sessions(repo, root, noted_sessions)
        results = _ticket_results(repo)
        passed = [tid for tid, ok in results if ok]
        failed = [tid for tid, ok in results if not ok]
        print(f"Passed ({len(passed)}/{len(results)}): {', '.join(passed) if passed else 'none'}")
        if failed:
            print(f"Not passed: {', '.join(failed)}")
        return 0 if not failed else 1

    if app == "t3":
        exe = H.host_bin("t3")
        if not exe:
            print("autorun.py: `t3` is not on PATH", file=sys.stderr)
            return 2
        data_dir = home / ".t3"
        (data_dir / "userdata").mkdir(parents=True, exist_ok=True)
        T.write(data_dir / "userdata" / "settings.json", json.dumps({"defaultRuntimeMode": "auto"}, indent=2) + "\n")
        _lock_in_home(home)
        env["T3CODE_HOME"] = str(data_dir)
        env["T3CODE_THREAD_ID"] = "trial-t3"
        t3_env = {**signed_env, "T3CODE_HOME": str(data_dir)}
        port = _free_port()
        cmd = _app_server_cmd("t3", data_dir, repo, port)
        assert cmd is not None
        log_path = root / "t3-server.log"
        with open(log_path, "wb") as log_fh:
            with common.running(cmd, root, cwd=repo, env=t3_env, stdout=log_fh, stderr=subprocess.STDOUT) as server:
                err = _wait_for_t3(server, exe, t3_env, log_path, port=port)
                if err:
                    print(f"autorun.py: {err}", file=sys.stderr)
                    return 2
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
    ap.add_argument("--timeout", type=float, default=600.0, help="seconds to wait for the autorun to finish (default: 600)")
    ap.add_argument("--poll", type=float, default=1.0, help="seconds between treadle steps (default: 1.0)")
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
            return _run_real(root, repo, home, app=a.app, builder=a.builder, reviewer=a.reviewer, timeout=a.timeout, poll=a.poll)
    except common.TrialError as exc:
        print(f"autorun.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
