"""runtime: one Docker Compose project per worktree (v0.20, ADR-0025). Standard library only; loom imports this.

Git worktrees separate files, not running services. loom gives every worktree it makes its own Compose project
name, keeps Tickets whose stacks would clash from running together, and never removes a volume on its own.
Everything here is read for free from compose files, or asked of `docker` read-only, except `down` (which
never passes -v) and `remove_volumes` (run only after the user said yes to that one removal).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import nodes
import textio as T
import workspace

DOCKER_TIMEOUT = 5          # seconds for a read-only docker question
DOWN_TIMEOUT = 120          # seconds for `docker compose down`
SUFFIXES = (("--can-fail", "-canfail"), ("--break", "-break"), ("--integration", "-integration"))


def project_name(repo: str, worktree: str) -> str:
    """`<repo>-<feature>-<NN>` for a Ticket's worktree, `…-canfail` for its can-fail check, `<repo>-<feature>-integration`
    for the Feature's integration worktree. Lower-cased; anything but a-z 0-9 _ - becomes -, as Compose requires."""
    for old, new in SUFFIXES:
        if worktree.endswith(old):
            worktree = worktree[: -len(old)] + new
    name = re.sub(r"[^a-z0-9_-]+", "-", f"{repo}-{worktree}".lower()).strip("-_")
    return name if name[:1].isalnum() else f"w{name}"


def docker() -> str | None:
    return shutil.which("docker")


def _docker(*args: str, cwd: Path | None = None, timeout: float = DOCKER_TIMEOUT) -> subprocess.CompletedProcess | None:
    exe = docker()
    if not exe:
        return None
    try:
        return subprocess.run([exe, *args], cwd=cwd, capture_output=True, **T.TEXT, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def running() -> dict[str, str] | None:
    """Compose projects Docker knows, with their status (`running(2)`, `exited(1)`); None when it can't say."""
    r = _docker("compose", "ls", "--all", "--format", "json")
    if r is None or r.returncode != 0:
        return None
    try:
        rows = json.loads(r.stdout or "[]")
    except ValueError:
        return None
    return {str(x.get("Name", "")): str(x.get("Status", "")) for x in rows if isinstance(x, dict) and x.get("Name")}


def volumes(name: str) -> list[str]:
    r = _docker("volume", "ls", "--filter", f"label=com.docker.compose.project={name}", "--format", "{{.Name}}")
    return sorted(x.strip() for x in r.stdout.splitlines() if x.strip()) if r and r.returncode == 0 else []


def down(name: str, cwd: Path) -> str:
    """`docker compose -p <name> down`, never with -v: containers stop, volumes and their data stay. '' when done."""
    r = _docker("compose", "-p", name, "down", cwd=cwd if cwd.exists() else None, timeout=DOWN_TIMEOUT)
    if r is None:
        return "docker didn't answer"
    return "" if r.returncode == 0 else ((r.stderr or r.stdout).strip().splitlines() or [f"exit {r.returncode}"])[-1][:200]


def remove_volumes(name: str) -> tuple[list[str], str]:
    """Remove one Compose project's volumes (the user said yes to this removal). (removed, problem)."""
    vs = volumes(name)
    if not vs:
        return [], ""
    r = _docker("volume", "rm", *vs, timeout=DOWN_TIMEOUT)
    if r is None or r.returncode != 0:
        return [], ((r.stderr or r.stdout).strip() if r else "docker didn't answer")[-200:]
    return vs, ""


# ---------------------------------------------------------------- which stack a Ticket uses, and clashes

def files_of(checkout: Path) -> list[str]:
    """Compose files in a checkout (tracked or new, not ignored), repo-relative."""
    try:
        import errand        # it needs this module first
        r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=checkout, env=errand.git_env(["git", "ls-files"], checkout),
                           capture_output=True, **T.TEXT, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [f for f in r.stdout.split("\0") if f and nodes.COMPOSE_RE.match(PurePosixPath(f).name)]


def facts(checkout: Path) -> dict[str, dict]:
    return nodes.compose_facts(checkout, files_of(checkout))


def _holds(folder: str, path: str) -> bool:
    if not folder:
        return True
    path = path.rstrip("/")
    if not re.search(r"[*?\[]", path):   # a file or folder: whole path segments only (src/a holds no src/ab)
        return path == folder or path.startswith(folder + "/") or folder.startswith(path + "/")
    lit = re.split(r"[*?\[]", path, maxsplit=1)[0]   # a glob reaches every folder under its literal start
    return not lit or lit == folder or lit.startswith(folder + "/") or (folder + "/").startswith(lit)


def stack(cf: dict[str, dict], owns: list[str]) -> list[str]:
    """The compose files a Ticket's stack is made of: those whose folder holds one of its Owns (a compose file at
    the repo's top holds everything). Owns are repo-relative."""
    return sorted(f for f, d in cf.items() if any(_holds(d["dir"], o) for o in owns))


PORT_STEP = 100      # each worktree's slot moves an opted-in port by this much
MAX_PORT = 65535


def ports_of(cf: dict[str, dict], files: list[str]) -> set[int]:
    """Fixed host ports: these clash between Tickets. Ports written as ${WEAVE_PORT_<P>:-<P>} don't."""
    return {p for f in files for p in cf[f]["ports"]}


def opted_of(cf: dict[str, dict], files: list[str] | None = None) -> set[int]:
    return {p for f in (cf if files is None else files) for p in cf[f].get("opted", [])}


def port_env(opted: set[int], n: int) -> tuple[dict[str, str], list[int]]:
    """WEAVE_PORT_<P>=<P + 100 × slot> for each opted-in port, and the ports that would pass 65535 (not set, so
    the compose file's own default applies and the port rule holds that Ticket back instead)."""
    env, over = {}, []
    for p in sorted(opted):
        if p + PORT_STEP * n > MAX_PORT:
            over.append(p)
        else:
            env[f"WEAVE_PORT_{p}"] = str(p + PORT_STEP * n)
    return env, over


def warnings_of(cf: dict[str, dict], files: list[str]) -> list[str]:
    return [w for f in files for w in cf[f]["warnings"]]


def clash(a: dict, b: dict) -> str:
    """Why two Tickets' stacks can't run together ('' when they can). Each is {repo, files, ports, warned}:
    host ports are one machine's, so they clash across repos; a stack with a warning runs one at a time."""
    # a port that would pass 65535 keeps its own number, which a Ticket in slot 0 also uses
    common = (a["ports"] & b["ports"]) | (set(a.get("over", ())) & b.get("opted", set())) \
        | (set(b.get("over", ())) & a.get("opted", set()))
    if common:
        return f"both publish host port {', '.join(map(str, sorted(common)[:3]))}"
    if a["repo"] == b["repo"] and set(a["files"]) & set(b["files"]) and (a["warned"] or b["warned"]):
        return "their stack has something Compose can't separate"
    return ""


# ---------------------------------------------------------------- port slots (gitignored record)

def _slots(data: dict, machine: str) -> dict:
    """Ports belong to one computer, so each Machine has its own slots (v0.21); "" is this one."""
    return (data.setdefault("machines", {}).setdefault(machine, {}) if machine else data).setdefault("slots", {})


def slot(path: Path, name: str, keep: bool = True, machine: str = "") -> int:
    """A stable slot per Compose project (0 for the first worktree, so its ports are the compose file's own; then
    1, 2, …), kept in runtime.json until freed. keep=False only says which slot it would get."""
    data = _load(path)
    slots = _slots(data, machine)
    if name not in slots:
        used = set(slots.values())
        n = next(i for i in range(0, 10_000) if i not in used)
        if not keep:
            return n
        slots[name] = n
        workspace.put(path, json.dumps(data, indent=1, sort_keys=True) + "\n")
    return int(slots[name])


def free_slot(path: Path, name: str, machine: str = "") -> None:
    data = _load(path)
    if _slots(data, machine).pop(name, None) is not None:
        workspace.put(path, json.dumps(data, indent=1, sort_keys=True) + "\n")


def _load(path: Path) -> dict:
    try:
        d = T.load_json(path)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}
