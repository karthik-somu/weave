"""learn: what past work shows (v0.34, sections 3 and 4). It reads weave's own records of the projects on this computer
and keeps the numbers in `~/.weave/learn`. Standard library only, and nothing is ever sent anywhere.

  tickets.json   one row for each finished Ticket, under a hash of it: numbers and names of agents and models, no text of the project's
  times.json     how long each kind of work took, by computer
  projects.json  the project folders seen in weave's records, so their numbers stay fresh. Paths are here and nowhere else

A row: agent, model (both None when two worked on it, or it isn't known), kind (the Ticket's Type), size, right (the first
time), seconds (at work), cost (dollars weave saw spent on it, else None), estimate (None: weave records none for a
Ticket), feature (`feature_key`), at (when it last changed).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

import machines
import system
import textio as T
import workspace

KINDS = ("check", "full", "build", "setup")     # a Ticket's checks, the full tests, a build, setting up a worktree
KEPT = 200                                      # times kept of each kind and computer
TYPES = ("code", "infra", "data", "doc")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,59}(/[A-Za-z0-9][A-Za-z0-9._:-]{0,59})?")      # an agent's or model's name, never a path
SESSION = re.compile(r"features[/\\](?P<feature>[^/\\]+)[/\\]sessions[/\\](?P<num>\d+)-")


def _home() -> Path:
    return Path.home() / ".weave"


def _hash(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8", "replace")).hexdigest()[:16]


def _load(path: Path):
    try:
        return T.load_json(path)
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def _kept(name: str):
    """One of the files here, read, changed and written while no other process does the same."""
    d = _home() / "learn"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / f"{name}.lock", "a+", encoding="utf-8") as fh:
        system.lock(fh)
        got = _load(d / f"{name}.json")
        got = got if isinstance(got, dict) else {}
        before = json.dumps(got, sort_keys=True)
        yield got
        if (after := json.dumps(got, sort_keys=True)) != before:
            workspace.put(d / f"{name}.json", after + "\n")


# ---------------------------------------------------------------- times

def took(kind: str, seconds: float, ok: bool, computer: str = "") -> None:
    """Note how long a kind of work (`KINDS`) took on this computer, or on the Machine `computer` names. A failed or stopped
    one is noted and not used for the time. A note that can't be written never stops the work."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
    with contextlib.suppress(OSError):
        with _kept("times") as times:
            seen = times.setdefault(computer or machines.MAIN, {}).setdefault(kind, [])
            seen.append([round(float(seconds), 1), bool(ok)])
            del seen[:-KEPT]
        _remember(_roots())


def times() -> dict[str, dict[str, list[float]]]:
    """{computer: {kind: [seconds, the oldest first]}} of the work that went through. This computer is `machines.MAIN`."""
    got = _load(_home() / "learn" / "times.json")
    out = {}
    for computer, kinds in (got if isinstance(got, dict) else {}).items():
        if good := {k: [s for s, ok in v if ok] for k, v in kinds.items() if any(ok for _, ok in v)}:
            out[computer] = good
    return out


# ---------------------------------------------------------------- which projects

def _main_folder(start: Path) -> Path | None:
    """The project `start` is in: its main checkout, also from a worktree."""
    for d in (start, *start.parents):
        with contextlib.suppress(OSError, ValueError, IndexError):
            if (d / ".git").is_file():
                git = (d / T.read(d / ".git").removeprefix("gitdir:").strip()).resolve()
                if git.parent.name == "worktrees" and (git.parents[2] / ".orchestrator").is_dir():
                    return git.parents[2]
        if (d / ".orchestrator").is_dir():
            return d
    return None


def _roots(root: Path | str | None = None) -> set[Path]:
    """The project folders weave's records name now: the Unattended run's, the ones with Sessions, those with hidden secrets."""
    said = []
    for f in (_home() / "queue.json", *(_home() / "busy").glob("*.json"), *(_home() / "secrets").glob("*.json")):
        d = _load(f)
        if isinstance(d, dict) and isinstance(d.get("root"), str):
            said.append(Path(d["root"]))
    here = [Path(root)] if root else []
    with contextlib.suppress(OSError):
        here.append(Path.cwd())
    said += [m for x in here if (m := _main_folder(x))]
    return {p for p in said if p.is_absolute() and (p / ".orchestrator").is_dir()}


def _remember(found: set[Path]) -> list[Path]:
    """Add to the folders seen before; a folder that moved or is gone leaves the list, and its numbers stay."""
    with _kept("projects") as kept:
        every = {*found, *(Path(p) for p in kept.get("roots", []))}
        kept["roots"] = sorted(str(p) for p in every if (p / ".orchestrator").is_dir())
        return [Path(p) for p in kept["roots"]]


def _records(root: Path) -> list[Path]:
    """This folder's record, and in a Hub each Child repo's own. A Test copy adds nothing: what was done there was a trial."""
    out = [root]
    try:
        if workspace.own_records(root):
            out += [r.path for r in workspace.children(root)]
    except Exception:               # a Hub's config that can't be read: its own record still counts
        pass
    return [r for r in out if (_load(r / ".orchestrator" / "copy.json") or {}).get("kind") != "test"]


# ---------------------------------------------------------------- reading a record

def _events(root: Path) -> list[dict]:
    """The events that can be read. A half-written line, or one in another shape, is left out."""
    try:
        text = T.read(root / ".orchestrator" / "events.jsonl", "replace")
    except OSError:
        return []
    out = []
    for line in text.split("\n"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("ts"), str) and isinstance(e.get("ev"), str) \
                and isinstance(e.get("data", {}), dict) and isinstance(e.get("ticket"), str | None):
            out.append(e)
    return out


def _seconds(start: str, end: str) -> float:
    try:
        return max(0.0, (dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)).total_seconds())
    except (ValueError, TypeError):
        return 0.0


def _name(x) -> str:
    return x if isinstance(x, str) and NAME.fullmatch(x) else ""


class _Ticket:
    """What the log says of one Ticket, from its first event until its number is given up."""

    def __init__(self):
        self.born = self.at = self.state = self.since = ""
        self.built: dict[str, tuple[str, str]] = {}      # dispatch: (agent, model)
        self.picked: set[tuple[str, str]] = set()
        self.unlaunched: set[str] = set()
        self.collected: set[str] = set()
        self.seconds = 0.0
        self.worked = self.reworked = False

    def read(self, root: Path, e: dict) -> None:
        ev, d = e["ev"], e.get("data") or {}
        self.at = e["ts"]
        if ev in ("shuttle", "dispatch") and d.get("role") == "implementer":
            self.built[str(d.get("agent_id") or len(self.built))] = (_name(d.get("harness")), _name(d.get("model")))
        elif ev == "pick":
            self.picked.add((_name(e.get("harness")), _name(e.get("model"))))
        elif ev == "launch" and d.get("ok") is False:
            self.unlaunched.add(str(d.get("agent_id")))
        elif ev == "collect":
            self.collected.add(str(d.get("agent_id")))
        elif ev == "inspect-human" and d.get("verdict") == "fail":
            self.reworked = True
        elif ev == "transition":
            self.born = self.born or e["ts"]
            frm, to = d.get("frm"), d.get("to")
            if self.state == "IN_PROGRESS" and self.since and to != "READY":     # to READY: the tests were written, nothing built yet
                self.seconds += _seconds(self.since, e["ts"])
                self.worked = True
            self.state, self.since = to, e["ts"]
            # only from a check or a merge: an answer or a cleared snag only goes back to where the Ticket was
            if to == "REWORK" and frm in ("AWAITING_VERIFICATION", "VERIFIED") and _against_the_model(root, d):
                self.reworked = True

    def who(self) -> tuple[str | None, str | None]:
        """(agent, model) that built it, or (None, None) when two did, or weave doesn't know."""
        used = {who for agent, who in self.built.items() if agent not in self.unlaunched or agent in self.collected}
        used = used or self.picked
        if len(used) != 1:
            return None, None
        agent, model = next(iter(used))
        return (agent, model) if agent and model else (None, None)


def _against_the_model(root: Path, d: dict) -> bool:
    """Rework the Ticket's own work caused. A conflict with what was merged meanwhile isn't; tests that fail once merged are."""
    reason = d.get("reason")
    if reason == "didn't fit in the joined copy":
        return False
    if reason != "integration failed":
        return True
    try:
        return "\nAfter merging into " in T.read(root / str(d.get("notes")), "replace")
    except OSError:
        return False


def _ticket_files(root: Path, feature: str, filed: dict[str, str], seen: dict) -> dict[str, Path]:
    """{number: file} of a Feature's Tickets, the filed ones too."""
    if feature not in seen:
        got = {}
        for tid, rel in filed.items():
            if tid.startswith(f"{feature}/"):
                got[tid.split("/", 1)[1]] = root / rel
        with contextlib.suppress(OSError):
            for p in (root / ".orchestrator" / "features" / feature / "issues").iterdir():
                if m := re.match(r"(\d+)-.*\.md$", p.name):
                    got[m[1]] = p
        seen[feature] = got
    return seen[feature]


def _fields(path: Path | None) -> dict[str, str]:
    try:
        text = T.read(path, "replace") if path else ""
    except OSError:
        return {}
    return {k.lower(): v.strip() for k, v in re.findall(r"^\*\*(Type|Size|Attempts):\*\*(.*)$", text, re.M)}


def _key_of_project(events: list[dict]) -> str:
    return events[0]["ts"] if events else ""


def feature_key(root: Path | str, slug: str) -> str:
    """What `rows()` calls the Feature `slug` of the project at `root`."""
    return _hash(_key_of_project(_events(Path(root))), slug)


def _money(records: list[tuple[Path, list[dict]]]) -> dict[tuple[str, str, str], float]:
    """Dollars weave saw spent, by (record's folder name, Feature, number): each Session's file names its Ticket."""
    out: dict[tuple[str, str, str], float] = {}
    for _, events in records:
        for e in events:
            d = e.get("data") or {}
            ref = d.get("session")
            if e["ev"] != "spent" or not isinstance(ref, str) or not isinstance(d.get("usd"), int | float) or not (m := SESSION.search(ref)):
                continue
            folder = re.split(r"[/\\]", ref[:m.start()].rstrip("/\\"))     # …/<folder>/.orchestrator/
            key = (folder[-2] if len(records) > 1 and len(folder) > 1 else "", m["feature"], m["num"])
            out[key] = round(out.get(key, 0.0) + d["usd"], 4)
    return out


def _read(root: Path, events: list[dict], money: dict, folder: str) -> tuple[dict[str, dict], dict[str, str]]:
    """(rows by their key, {key: when it last changed} of Tickets that aren't finished) of one record."""
    live: dict[str, _Ticket] = {}
    segments: list[tuple[str, _Ticket]] = []
    filed: dict[str, str] = {}
    for e in events:
        d = e.get("data") or {}
        try:
            if e["ev"] == "filed":
                filed.update({k: v for k, v in d["tickets"].items() if isinstance(v, str)})
            elif e["ev"] == "tickets-gone":          # their numbers may be used again, for something else
                segments += [(i, live.pop(i)) for i in d["tickets"] if i in live]
            elif e["ticket"]:
                live.setdefault(e["ticket"], _Ticket()).read(root, e)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue                                 # an event in an older weave's shape
    project, seen, out, unfinished = _key_of_project(events), {}, {}, {}
    for tid, t in [*segments, *live.items()]:
        if not t.born or "/" not in tid:
            continue
        key = _hash(tid, t.born)
        if t.state != "INTEGRATED":
            unfinished[key] = t.at
            continue
        feature, num = tid.rsplit("/", 1)
        feature = feature.rsplit("/", 1)[-1]
        f = _fields(_ticket_files(root, feature, filed, seen).get(num))
        types = [x for x in TYPES if x in re.split(r"[^a-z]+", f.get("type", "code").lower())]
        agent, model = t.who()
        out[key] = {
            "agent": agent, "model": model, "kind": "+".join(types) or None if f else None,
            "size": f["size"] if f.get("size") in ("XS", "S", "M") else None,
            "right": not t.reworked and f.get("attempts", "0") in ("", "0"),
            "seconds": round(t.seconds) if t.worked else None, "cost": money.get((folder, feature, num)), "estimate": None,
            "feature": _hash(project, feature), "at": t.at}
    return out, unfinished


def rows(root: Path | str | None = None) -> list[dict]:
    """The finished Tickets of every project weave's records have named, the oldest first. `root`: the project asking.
    Each is counted once, however often its project was moved or copied, and stays when the project is gone."""
    with contextlib.suppress(OSError):
        with _kept("tickets") as tickets:
            for found in _remember(_roots(root)):
                records = [(r, _events(r)) for r in _records(found)]
                money = _money(records)
                for record, events in records:
                    got, unfinished = _read(record, events, money, record.name if len(records) > 1 else "")
                    for key, row in got.items():
                        old = tickets.get(key)
                        if not old or row["at"] >= old.get("at", ""):     # of two copies, the one that went further
                            tickets[key] = {**row, **{k: old[k] for k in ("kind", "size", "cost") if old and row[k] is None}}
                    for key, at in unfinished.items():       # cancelled or taken back after it was counted
                        if key in tickets and at > tickets[key].get("at", ""):
                            del tickets[key]
    got = _load(_home() / "learn" / "tickets.json")
    return sorted((got if isinstance(got, dict) else {}).values(), key=lambda r: r["at"])
