"""hubs: each repo keeps its own record, and the Hub points to it (v0.27, ADR-0035).

A Hub whose config says `[workspace] records = "own"` holds only its own Tickets. Each Child repo has its own
`.orchestrator/`, so it works like any single repo, plus what this module adds:

- **settings**: the Hub's config is the default, and the Child repo's own keys win, except the shared limits;
- **Hub tasks** (`.orchestrator/tasks/<slug>.md` in the Hub): one part per repo, each an ordinary Feature there, and which
  part waits for which. Status is read from those repos when asked, and never kept here;
- **seats**: which Session manages a repo or an Area, so a second one can look but not start work;
- **merged()**: whether a Feature's work has reached its repo's base branch, squashed and rebased merges included.

A Hub without that key is an ADR-0011 Hub: one record for every repo. Nothing here applies to it, or to a single repo.
Standard library only. Functions take a `Loom`; this module never imports loom.py.
"""
from __future__ import annotations

import contextlib
import copy
import functools
import json
import os
import platform
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

import workspace
from workspace import HUB, Repo, WorkspaceError


def many(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------- settings: the Hub's, then the repo's own

FROM_HUB = "hub"          # `settings = "hub"` at the top of a Child repo's config: missing keys come from the Hub
NOT_INHERITED = ("workspace", "git", "pipeline", "settings")     # they describe the Hub's own repo


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def _limits(cfg: dict) -> dict[tuple[str, ...], object]:
    """The limits on Sessions that every repo under a Hub shares: they are the Hub's alone."""
    out = {("run", "concurrency"): None}
    for table, key in (("harness", "concurrency"), ("machine", "cap")):
        for name, t in (cfg.get(table) or {}).items() if isinstance(cfg.get(table), dict) else ():
            if isinstance(t, dict):
                out[(table, name, key)] = None
    for path in out:
        at = cfg
        for k in path:
            at = at.get(k) if isinstance(at, dict) else None
        out[path] = at
    return out


def effective(own: dict, hub: dict) -> dict:
    """What a Child repo's settings come to under its Hub."""
    base = {k: v for k, v in hub.items() if k not in NOT_INHERITED}
    if isinstance(base.get("verify"), dict):
        base["verify"] = {k: v for k, v in base["verify"].items() if k != "suite"}
    if isinstance(base.get("areas"), dict):
        base["areas"] = {k: v for k, v in base["areas"].items() if not k.startswith("declined")}
    out = merge(base, own)
    out.pop("leads", None)               # whether there are Leads, and how many, is the Hub's to say (ADR-0036)
    if "leads" in hub:
        out["leads"] = copy.deepcopy(hub["leads"])
    for path, _ in _limits(out).items():
        want = _limits(hub).get(path)
        if want is None and path[0] not in out:
            continue
        at = out
        for k in path[:-1]:
            at = at.setdefault(k, {})
        if want is None:
            at.pop(path[-1], None)
        else:
            at[path[-1]] = want
    return out


def ignored_limits(own: dict) -> list[str]:
    """Shared limits a Child repo's config sets, where they do nothing."""
    return [f"[{'.'.join(p[:-1])}] {p[-1]}" for p, v in _limits(own).items() if v is not None] + (["[leads]"] if "leads" in own else [])


CHILD_CONFIG = """\
# weave / loom configuration for this repo. It is part of a Hub (ADR-0035): a key missing here comes from the Hub's
# config, and one you write here wins. The limits on Sessions ([run] concurrency, a Machine's cap) are the Hub's only.
# Cloned without its Hub, this repo uses these keys and weave's defaults.
settings = "hub"
"""


def child_config(values: dict[str, dict]) -> str:
    out = CHILD_CONFIG
    for section, keys in values.items():
        if keys:
            out += f"\n[{section}]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in keys.items())
    return out


# ---------------------------------------------------------------- who can read a repo

def exposure(r: Repo) -> str:
    """Why a repo's record needs a question before it is committed, or '' when only its owner can read it."""
    url = workspace.origin(r)
    if not url:
        return ""
    m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url)
    if not m:
        return "it has a remote, and loom can't tell who reads it"

    def gh(*args: str):
        try:
            q = subprocess.run(["gh", *args], cwd=r.path, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
            return json.loads(q.stdout) if q.returncode == 0 else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
    d = gh("repo", "view", f"{m[1]}/{m[2]}", "--json", "visibility,isInOrganization")
    if not isinstance(d, dict):
        return "it is on GitHub, and loom couldn't check who reads it"
    if str(d.get("visibility", "")).upper() != "PRIVATE":
        return "it is public" if str(d.get("visibility", "")).upper() == "PUBLIC" else "others in its organization can read it"
    if d.get("isInOrganization"):
        return "it belongs to an organization"
    people = gh("api", f"repos/{m[1]}/{m[2]}/collaborators?per_page=2")
    if not isinstance(people, list):
        return "it is on GitHub, and loom couldn't check who reads it"
    return "it is shared with other people" if len(people) > 1 else ""


def exclude_file(r: Repo) -> Path | None:
    q = workspace._git(r.path, "rev-parse", "--git-common-dir")
    return (r.path / q.stdout.strip()).resolve() / "info" / "exclude" if q.returncode == 0 else None


def _exclude(r: Repo, note: str, lines: list[str], yes: bool) -> None:
    """Lines in the repo's own info/exclude, which is never committed: there, or gone."""
    p = exclude_file(r)
    text = p.read_text() if p and p.exists() else ""
    have = text.splitlines()
    if p and yes and (new := [x for x in lines if x not in have]):
        p.parent.mkdir(parents=True, exist_ok=True)
        workspace.put(p, text + ("" if not text or text.endswith("\n") else "\n") + "\n".join([note, *new]) + "\n")
    elif p and not yes and any(x in have for x in lines):
        workspace.put(p, "".join(x + "\n" for x in have if x not in (*lines, note)))


def keep_out_of_git(r: Repo, yes: bool = True) -> None:
    _exclude(r, "# weave: this repo's record stays out of git (ADR-0035)", ["/.orchestrator/"], yes)


def hide_while_moving(r: Repo, names: list[str], yes: bool = True) -> None:
    """The folders `loom workspace records` works in, so a move that broke off is never committed."""
    _exclude(r, "# weave: this repo's records are being moved (ADR-0035)", [f"/{n}" for n in names], yes)


# ---------------------------------------------------------------- has a Feature's work reached the base branch?

def _bytes(path: Path, *args: str, stdin: bytes | None = None) -> bytes:
    q = subprocess.run(["git", *args], cwd=path, capture_output=True, input=stdin)
    return q.stdout if q.returncode == 0 else b""


def _sha(path: Path, ref: str) -> str:
    return _bytes(path, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").decode().strip()


def _patch_ids(path: Path, diff: bytes) -> set[str]:
    return {x.split()[0] for x in _bytes(path, "patch-id", "--stable", stdin=diff).decode().splitlines() if x.split()}


DIFF = ("--no-ext-diff", "--no-textconv", "--no-color", "--binary", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/")


def landed(path: Path, tip: str, base: str) -> bool:
    """Is the work up to `tip` in `base`? A plain merge, a rebase, a squash, or the same text by another way."""
    if subprocess.run(["git", "merge-base", "--is-ancestor", tip, base], cwd=path, capture_output=True).returncode == 0:
        return True
    fork = _bytes(path, "merge-base", tip, base).decode().split()
    if not fork:
        return False
    names = [x for x in _bytes(path, "diff", "--name-only", "--no-renames", "-z", fork[0], tip).decode(errors="surrogateescape").split("\0") if x]
    if not names:
        return True            # the Feature changed no file
    spec = ["--", *(f":(literal){x}" for x in names)] if len(names) <= 400 else []
    there = _patch_ids(path, _bytes(path, "log", "-p", "--no-merges", "--format=commit %H", *DIFF, f"{fork[0]}..{base}", *spec))
    whole = _patch_ids(path, _bytes(path, "diff", *DIFF, fork[0], tip))
    each = _patch_ids(path, _bytes(path, "log", "-p", "--no-merges", "--format=commit %H", *DIFF, f"{fork[0]}..{tip}"))
    if (whole and whole <= there) or (each and each <= there):
        return True
    return bool(spec) and subprocess.run(["git", "diff", "--quiet", "--no-ext-diff", tip, base, *spec], cwd=path,
                                         capture_output=True).returncode == 0


def merged(path: Path, branch: str, base: str, recorded: str = "") -> tuple[str, str]:
    """("here" | "remote" | "no" | "unknown", why) for a Feature's branch. `recorded`: the last commit loom bound, for a
    branch deleted after its pull request. "remote": in the base branch as last fetched, but not pulled here yet."""
    tip = _sha(path, f"refs/heads/{branch}") or _sha(path, f"refs/remotes/origin/{branch}") or (_sha(path, recorded) if recorded else "")
    if not tip:
        return ("unknown", f"its branch {branch} and commits aren't in this clone") if recorded else ("here", "it changed no files")
    if _sha(path, f"refs/heads/{base}") and landed(path, tip, f"refs/heads/{base}"):
        return "here", ""
    if _sha(path, f"refs/remotes/origin/{base}") and landed(path, tip, f"refs/remotes/origin/{base}"):
        return "remote", f"merged on the remote; `git pull` {base} here to have it"
    return "no", f"{branch} isn't in {base} yet"


# ---------------------------------------------------------------- Hub tasks

SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]*")


@dataclass
class Part:
    repo: str
    feature: str
    after: list[str] = field(default_factory=list)


@dataclass
class Task:
    slug: str
    title: str
    parts: list[Part] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)
    about: str = ""
    closed: str = ""       # the date the user closed it

    def part(self, repo: str) -> Part | None:
        return next((p for p in self.parts if p.repo == repo), None)


def tasks_dir(hub) -> Path:
    return hub.orch / "tasks"


def _section(text: str, name: str) -> str:
    m = re.search(rf"^## {name}\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m[1] if m else ""


def read_task(p: Path) -> Task:
    text = p.read_text()
    t = Task(p.stem, next((x[2:].strip() for x in text.splitlines() if x.startswith("# ")), p.stem))
    if m := re.search(r"^\*\*Status:\*\*\s*closed\s*(\S*)", text, re.M):
        t.closed = m[1] or "yes"
    m = re.search(r"^\*\*Status:\*\*[^\n]*\n(.*?)(?=^## Parts)", text, re.S | re.M)
    t.about = m[1].strip() if m else ""
    for line in _section(text, "Parts").splitlines():
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if line.strip().startswith("|") and len(cells) >= 3 and cells[0] not in ("Repo", "") and not set(cells[0]) <= set("-: "):
            t.parts.append(Part(cells[0], cells[1].rstrip("/").rsplit("/", 1)[-1], [x.strip() for x in cells[2].split(",") if x.strip()]))
    t.checks = re.findall(r"^- `(.+)`\s*$", _section(text, "Checks"), re.M)
    return t


def folder_of(hub, repo: str) -> str:
    r = workspace.named(hub.root, repo)
    return r.prefix if r else ""


def write_task(hub, t: Task) -> Path:
    out = [f"# {t.title}", "", f"**Status:** {'closed ' + t.closed if t.closed else 'open'}", ""]
    if t.about:
        out += [t.about, ""]
    out += ["## Parts", "", "Each part is a Feature in its own repo, and its status is read there (`loom braid " + t.slug + "`).", "",
            "| Repo | Feature | After |", "|---|---|---|"]
    out += [f"| {p.repo} | `{folder_of(hub, p.repo)}.orchestrator/features/{p.feature}` | {', '.join(p.after)} |" for p in t.parts]
    if t.checks:
        out += ["", "## Checks", "", "loom runs these in the Hub before the task can close.", "", *(f"- `{c}`" for c in t.checks)]
    p = tasks_dir(hub) / f"{t.slug}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    workspace.put(p, "\n".join(out) + "\n")
    return p


def tasks(hub) -> list[Task]:
    d = tasks_dir(hub)
    return [read_task(p) for p in sorted(d.glob("*.md"))] if d.is_dir() else []


def circle(tasks_) -> list[str]:
    """Parts that can never start because each waits, in one Hub task or another, for the next: [] when the order works."""
    wait: dict[tuple, set[tuple]] = {}
    for t in tasks_:
        for p in t.parts if not t.closed else []:
            wait.setdefault((p.repo, p.feature), set()).update((a, x.feature) for a in p.after if (x := t.part(a)))
    while free := [k for k, a in wait.items() if not a & set(wait)]:
        for k in free:
            del wait[k]
    return [f"{r}'s {f}" for r, f in sorted(wait)]


def record_named(hub, repo: str):
    return next((r for r in hub.every_record() if r.name == repo), None)


def finished(rec, feature: str) -> tuple[bool, str, dict]:
    """(done, words, counts) of a Feature, read from its own repo's record now. Done: every Ticket is integrated, and the
    Feature is merged into that repo's base branch."""
    tix = rec.tickets(feature)
    n = {"tickets": sum(t.state != "CANCELLED" for t in tix.values()), "integrated": sum(t.state == "INTEGRATED" for t in tix.values())}
    if not n["tickets"]:
        return False, "not planned yet" if not tix else "every Ticket was cancelled", n
    if feature not in rec.approved_features() and rec.gate("plan_approval") and n["integrated"] < n["tickets"]:
        return False, "its plan waits for the user's approval", n
    if n["integrated"] < n["tickets"]:
        busy = sum(t.state in ("IN_PROGRESS", "AWAITING_VERIFICATION", "VERIFIED") for t in tix.values())
        stuck = sum(t.state == "BLOCKED" for t in tix.values())
        late = len(rec.waits_for_yes(tix))
        return False, f"{n['integrated']} of {n['tickets']} Tickets integrated" + (f", {busy} under way" if busy else "") + \
            (f", {stuck} blocked" if stuck else "") + (f", {late} waiting for the user's yes" if late else ""), n
    last, said = "", False
    for e in rec.events()[0]:
        d = e.get("data") or {}
        if e.get("ev") == "transition" and d.get("to") == "INTEGRATED" and str(e.get("ticket", "")).split("/")[0] == feature:
            last, said = d.get("commit") or last, False      # the user's word covers what was integrated when they gave it
        elif e.get("ev") == "merged" and d.get("feature") == feature:
            said = True
    if said:
        return True, "merged (you said so)", n
    how, why = merged(rec.root, rec.feature_branch(feature), rec.base_of(), last)
    if how in ("here", "remote"):
        return True, "merged" + (f" ({why})" if why else ""), n
    return False, f"all Tickets integrated, not merged: {why}", n


def look(hub, t: Task) -> list[dict]:
    """Each part of a Hub task as it is now."""
    out, seen = [], {}
    for p in t.parts:
        rec = record_named(hub, p.repo)
        done, words, n = finished(rec, p.feature) if rec else (False, "this repo or its record isn't here", {"tickets": 0, "integrated": 0})
        seen[p.repo] = done
        out.append({"repo": p.repo, "feature": p.feature, "after": p.after, "done": done, "words": words, **n,
                    "path": f"{folder_of(hub, p.repo)}.orchestrator/features/{p.feature}"})
    for x in out:
        x["waits"] = [] if x["done"] else [a for a in x["after"] if not seen.get(a)]
    return out


def waits(loom, feature: str) -> str:
    """Why a Feature here can't start yet: an open Hub task says an earlier part comes first. '' when it can."""
    hub = loom.top
    for t in tasks(hub) if (loom.hub or loom.split) else []:
        me = t.part(loom.name)
        if t.closed or not me or me.feature != feature:
            continue
        for a in me.after:
            p, rec = t.part(a), record_named(hub, a)
            done, words, _ = finished(rec, p.feature) if p and rec else (False, "this repo or its record isn't here", {})
            if not done:
                fetch = f". If its pull request is merged, run `git fetch` in {rec.root}" if rec and "not merged" in words else ""
                return f"{a}'s part of the Hub task '{t.slug}' comes first: {words}{fetch}"
    return ""


# ---------------------------------------------------------------- the managing Session of a repo or Area

SESSION_VARS = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "GROK_SESSION_ID")
VAR_OF = {"CLAUDE_CODE_SESSION_ID": "claude", "CODEX_THREAD_ID": "codex", "CODEX_SESSION_ID": "codex", "GROK_SESSION_ID": "grok"}
HARNESSES = {"claude", "codex", "grok", "opencode", "agy", "gemini", "hermes", "copilot", "cursor-agent", "kiro-cli", "goose", "pi"}   # their programs
SHELLS = re.compile(r"^-?(?:sh|bash|zsh|dash|fish|ksh|env|timeout|python[\d.]*|Python|loom|pwsh|powershell|cmd)(?:\.exe)?$")


def _ps(pid: int, what: str) -> str:
    try:
        out = subprocess.run(["ps", "-o", f"{what}=", "-p", str(pid)], capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"}).stdout
        return " ".join(out.split()) if what == "lstart" else out.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


class Proc(NamedTuple):
    pid: int
    name: str
    born: str


@functools.cache
def above() -> list[Proc]:
    """The processes this command runs under, nearest first. [] when they can't be read."""
    try:
        text = subprocess.run(["ps", "-axo", "pid=,ppid=,lstart=,comm="], capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    table = {}
    for line in text.splitlines():
        f = line.split(None, 7)             # pid, ppid, five words of start time, the program
        if len(f) == 8 and f[0].isdigit() and f[1].isdigit():
            table[int(f[0])] = (int(f[1]), Proc(int(f[0]), f[7].rsplit("/", 1)[-1], " ".join(f[2:7])))
    out, pid = [], os.getppid()
    while pid > 1 and pid in table and len(out) < 40:
        out.append(table[pid][1])
        pid = table[pid][0]
    return out


def _owner_pid() -> int:
    """The program that runs this loom command: the first process above it that isn't a shell. 0 when it can't be told."""
    return next((p.pid for p in above()[:12] if not SHELLS.match(p.name)), 0)


def _harness_above() -> list[tuple[str, Proc]]:
    claude = os.environ.get("CLAUDE_PID", "")
    return [("claude" if str(p.pid) == claude else p.name, p) for p in above() if str(p.pid) == claude or p.name in HARNESSES]


def harness_pid() -> tuple[int, str] | None:
    """The nearest coding agent this command runs under, as (pid, start time)."""
    return next(((p.pid, p.born) for _, p in _harness_above()), None)


def session_var() -> str | None:
    """The variable that names this Session. One Session can start another from its shell, and the new one inherits the first
    one's variables: those are left out, by looking at which agent is nearest above."""
    have = [v for v in SESSION_VARS if os.environ.get(v)]
    near = [n for n, _ in _harness_above()]
    pid = os.environ.get("CLAUDE_PID", "")
    if have and above() and pid.isdigit() and int(pid) not in [p.pid for p in above()]:
        have = [v for v in have if VAR_OF[v] != "claude"]
    if near:
        have = [v for v in have if VAR_OF[v] == near[0] or VAR_OF[v] not in near]
        have.sort(key=lambda v: VAR_OF[v] != near[0])
    return have[0] if have else None


def me(loom) -> dict | None:
    """This Session: its Harness's id for it, else the program it runs in. None when neither can be told."""
    var = session_var()
    raw = os.environ.get("CLAUDE_PID", "") if var == "CLAUDE_CODE_SESSION_ID" else ""
    pid = int(raw) if raw.isdigit() else 0
    if not var and not (pid := _owner_pid()):
        return None
    return {"id": os.environ[var] if var else f"process {pid}", "harness": "" if loom.harness == "manual" else loom.harness, "pid": pid,
            "born": _ps(pid, "lstart") if pid else "", "host": platform.node()}


def seat_file(loom, area: str = "") -> Path:
    return loom.orch / "claims" / (f"seat-{area}.seat" if area else "seat.seat")


def seat(loom, area: str = "") -> dict | None:
    with contextlib.suppress(OSError, ValueError):
        return json.loads(seat_file(loom, area).read_text())
    return None


def seats(loom) -> list[dict]:
    d = loom.orch / "claims"
    names = sorted(p.stem for p in d.glob("seat*.seat")) if d.is_dir() else []
    return [s for n in names if (s := seat(loom, n.partition("-")[2]))]


def _age(s: dict) -> float:
    return time.time() - datetime.strptime(s["beat"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def stopped(loom, s: dict) -> str:
    """Why a managing Session counts as stopped, or ''."""
    if s.get("pid") and s.get("host") == platform.node() and os.name == "posix":
        born = _ps(s["pid"], "lstart")
        if not born or (s.get("born") and born != s["born"]):
            return "its program has ended"
    if _age(s) > 60 * loom.c("run", "session_timeout", 240):
        return f"nothing from it for {int(_age(s) // 60)} minutes"
    return ""


def same(s: dict, m: dict) -> bool:
    return s["id"] == m["id"] and s.get("host") == m["host"] or \
        bool(s.get("pid") and s["pid"] == m["pid"] and s.get("born") == m["born"] and s.get("host") == m["host"])


def place_of(loom, area: str = "") -> str:
    return (f"Area {area} of " if area else "") + (f"the Hub {loom.root.name}" if loom.split else loom.name or loom.root.name)


def _sit(loom, area: str, m: dict, iso: str) -> None:
    old = seat(loom, area)
    p = seat_file(loom, area)
    p.parent.mkdir(parents=True, exist_ok=True)
    workspace.put(p, json.dumps({**m, "area": area, "agent": loom.agent, "at": old["at"] if old and same(old, m) else iso, "beat": iso}))


def _taken(loom, area: str, s: dict) -> WorkspaceError:
    return WorkspaceError(
        f"another Session manages {place_of(loom, area)} ({s.get('harness') or 'unknown Harness'}, since {s['at'][:16].replace('T', ' ')} UTC, "
        f"last active {int(_age(s) // 60)} min ago). You can look, but not approve a plan or start, check or change work here. If the user "
        f"says that Session is closed: `loom seat {area + ' ' if area else ''}--take`")


def take(loom, area: str = "", force: bool = False, iso: str = "") -> str:
    """Make this Session the one that manages a repo or Area. Returns what to tell the user; refuses while another has it."""
    m = me(loom)
    if m is None:
        return ""          # nothing to tell Sessions apart by, so nobody is kept out
    s, said = seat(loom, area), ""
    if s and not same(s, m):
        why = "you said it is closed" if force else stopped(loom, s)
        if not why:
            raise _taken(loom, area, s)
        said = f"note: this Session now manages {place_of(loom, area)}; the one before has stopped ({why})"
    _sit(loom, area, m, iso)
    return said


def mine(loom) -> list[str]:
    """The Areas this Session has a seat for."""
    m = me(loom) if loom.hub or loom.split else None
    return [s["area"] for s in seats(loom) if s.get("area") and m and same(s, m)]


def guard(loom, areas_: list[str], iso: str, sit: bool = True) -> str:
    """Before work: this Session must be the one managing what it touches. `areas_`: the Areas of the Tickets named, '' for none.
    Without `sit` it only has to be free: approving a plan doesn't make a Session the one that runs it."""
    if not (loom.hub or loom.split):
        return ""
    m = me(loom)
    if m is None:
        return ""
    held = mine(loom)
    if held:
        if other := [a for a in areas_ if a not in held]:
            raise WorkspaceError(f"this Session manages Area {', '.join(held)} only, and that is work of {place_of(loom, other[0])}. "
                                 f"`loom seat {held[0]} --leave` gives the Area up")
        for a in held:
            _sit(loom, a, m, iso)
        return ""
    for a in dict.fromkeys(areas_):
        s = seat(loom, a) if a else None
        if s and not stopped(loom, s):
            raise WorkspaceError(f"another Session manages {place_of(loom, a)} ({s.get('harness') or 'unknown Harness'}). Leave that Ticket to it, "
                                 f"or, if the user says it is closed: `loom seat {a} --take`")
    if not sit:
        if (s := seat(loom)) and not same(s, m) and not stopped(loom, s):
            raise _taken(loom, "", s)
        return ""
    return take(loom, "", False, iso)


def beat(loom, iso: str) -> None:
    """Any loom command from a managing Session shows that it is alive."""
    if (loom.hub or loom.split) and seats(loom) and (m := me(loom)):
        for s in seats(loom):
            if same(s, m):
                _sit(loom, s.get("area", ""), m, iso)
