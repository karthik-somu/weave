"""leads: Orchestrators for larger work in one repo or Area under a Hub (v0.27, ADR-0036).

The Hub's managing Session is the Coordinator. It can start a **Lead**: a Session of its own that plans and runs the Tickets
of one place, a Child repo (`infra`) or an Area (`infra/PRC`, `hub/PRC`).

- **The record** is `.orchestrator/leads/<place>.md` in the Hub, committed: what the Lead is for and how far it is. With the
  place's own Tickets that is all a new Session needs to go on. What the last one held is in `lead-note.md` there.
- **Who runs now** is in the Hub's `claims/<place>.lead`, gitignored. It holds one of the Hub's slots until that Session
  has stopped. A Lead takes its place's seat (hubs.py), so nobody else works there.
- **What a Lead may not do** is checked here on every command, by the Session itself and not by its environment: approve a
  plan, work outside its place, change the Hub, or take another seat.

Only for a Hub whose repos keep their own records. Functions take a `Loom`; this module never imports loom.py.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import areas
import copies
import guard as G
import harness as H
import hubs
import system
import textio as T
import workspace
from workspace import HUB, WorkspaceError

MAX = 2                   # [leads] max: how many at once across the Hub
SEVERAL = 3               # fewer Tickets than this never need a Lead
START = 40_000            # tokens a Lead spends in each Session before it works: skill files, map, specs (an estimate)
PER_TICKET = 15_000       # to plan, dispatch, check and integrate one Ticket, without the worker's own tokens (an estimate)
WINDOW = 200_000          # when a Harness's window isn't known
JOIN = 15 * 60            # seconds a started Session has to begin before its slot is free again
OPENING = 3 * 60          # seconds in which a Host that doesn't know a started Session yet says nothing about it
NOTE_MAX = 60             # lines
ASKED, OPEN, STARTED, DONE, CLOSED = "asked", "open", "started", "done", "closed"
VISIBLE = ("t3", "orca", "herdr")                 # Hosts where the user can open the Session and talk to it
FIRST_WORDS = {"claude-code": [], "codex": [], "gemini": ["-i"]}   # how an interactive CLI takes its first message
CHECKPOINT = "weave is paused: start no new Tickets. Write what you hold with `weave lead {place} --note -`, then stop."


# ---------------------------------------------------------------- places and records

@dataclass
class Lead:
    repo: str
    area: str = ""
    status: str = ASKED
    tickets: int = 0
    since: str = ""
    about: str = ""

    @property
    def place(self) -> str:
        return f"{self.repo}/{self.area}" if self.area else self.repo

    @property
    def key(self) -> str:
        return f"{self.repo}.{self.area}" if self.area else self.repo

    @property
    def where(self) -> str:
        return f"Area {self.area} of {'the group of repos' if self.repo == HUB else self.repo}" if self.area else self.repo


def settings(hub) -> tuple[bool, int]:
    """(on, how many at once), from the Hub's config only."""
    t = hub.top.own_cfg.get("leads") or {}
    n = t.get("max", MAX)
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise WorkspaceError(f"[leads] max in the group's config.toml must be a whole number, not {n!r}")
    return t.get("enabled", True) is not False and n > 0, n


def rec_of(hub, repo: str):
    return hubs.record_named(hub, repo)


def gone(hub, x: Lead) -> str:
    """Why a Lead's place no longer exists, or ''. Its record stays, so it can still be shown and closed."""
    rec = rec_of(hub, x.repo)
    if not rec:
        return f"{x.repo} or its record isn't in this group of repos now"
    st = areas.load(rec.root) if x.area else None
    return f"there is no Area {x.area} in {x.repo} now" if x.area and x.area not in {a.code for a in (st.areas if st else [])} else ""


def place(hub, text: str, recorded: bool = False) -> Lead:
    """The place `text` names. `recorded`: one with a record will do, also when the repo or Area is gone."""
    if recorded and (x := next((x for x in every(hub) if x.place == text), None)):
        return x
    repo, _, area = text.partition("/")
    rec = rec_of(hub, repo)
    if not rec:
        raise WorkspaceError(f"no repo '{repo}' with a record in this group of repos: {', '.join(r.name for r in hub.every_record()[1:])}, "
                             f"or an Area as REPO/CODE")
    if repo == HUB and not area:
        raise WorkspaceError("the Coordinator runs the group of repos itself; a Lead is for one repo, or an Area as hub/CODE")
    if area:
        st = areas.load(rec.root)
        if area not in {a.code for a in (st.areas if st else []) if not a.repo and not a.is_root}:
            raise WorkspaceError(f"no Area {area} in {repo}")
    return Lead(repo, area)


def folder(hub) -> Path:
    return hub.top.orch / "leads"


def path_of(hub, x: Lead) -> Path:
    return folder(hub) / f"{x.key}.md"


def read(p: Path) -> Lead:
    text = T.read(p)
    repo, _, area = p.stem.partition(".")
    f = lambda k: (m[1].strip() if (m := re.search(rf"^\*\*{k}:\*\*[ \t]*(.*)$", text, re.M)) else "")  # noqa: E731
    head, _, about = text.partition("\n## What it is for\n")
    n = f("Tickets expected")
    return Lead(repo, area, f("Status") or ASKED, int(n) if n.isdigit() else 0, f("Since"), about.strip())


def write(hub, x: Lead) -> None:
    folder(hub).mkdir(parents=True, exist_ok=True)
    workspace.put(path_of(hub, x), f"# Lead of {x.place}\n\n**Status:** {x.status}\n\n**Tickets expected:** {x.tickets}\n\n"
                                   f"**Since:** {x.since}\n\n## What it is for\n\n{x.about.strip()}\n")


def every(hub) -> list[Lead]:
    d = folder(hub)
    return [read(p) for p in sorted(d.glob("*.md"))] if d.is_dir() else []


def known(hub, x: Lead) -> Lead | None:
    p = path_of(hub, x)
    return read(p) if p.exists() else None


def note_file(rec, area: str = "") -> Path:
    """What the last Session of this place's Lead held, in the place's own record."""
    return rec.orch / (f"lead-note-{area}.md" if area else "lead-note.md")


# ---------------------------------------------------------------- who runs now

def live_file(hub, x: Lead) -> Path:
    return hub.top.orch / "claims" / f"{x.key}.lead"


def live(hub, x: Lead) -> dict:
    with contextlib.suppress(OSError, ValueError):
        return T.load_json(live_file(hub, x))
    return {}


def stopped(hub, x: Lead, d: dict, ask: bool = False) -> str:
    """Why a Lead's Session counts as stopped, or ''. `ask`: also look in its Host."""
    if (m := d.get("me")):
        rec = rec_of(hub, x.repo)
        s = hubs.seat(rec, x.area) if rec else None
        if not s or not hubs.same(s, m):
            return "it no longer manages its place"
        if why := hubs.stopped(hub.top, s):
            return why
    elif time.time() - d.get("at", 0) > JOIN:
        return "it never began"
    opening = not d.get("me") and time.time() - d.get("at", 0) < OPENING     # its Host may not know it yet
    if ask and not opening and d.get("ref") and H.session_state(d.get("route", ""), d["ref"], d.get("via", ""))[0] == "ended":
        return "its Session has ended"
    return ""


def running(hub, ask: bool = False) -> list[tuple[Lead, dict]]:
    """The Leads that hold a slot."""
    d = hub.top.orch / "claims"
    out = []
    for p in sorted(d.glob("*.lead")) if d.is_dir() else []:
        repo, _, area = p.stem.partition(".")
        x = Lead(repo, area)
        if (got := live(hub, x)) and not stopped(hub, x, got, ask):
            out.append((known(hub, x) or x, got))
    return out


def holds(hub, x: Lead) -> bool:
    """This Session is the live Lead of its place: it has the slot and the seat, and hasn't timed out."""
    d, m = live(hub, x), hubs.me(hub)
    return bool(m and d.get("me") and hubs.same(d["me"], m) and not stopped(hub, x, d))


def back(hub, x: Lead) -> str:
    """What a Session that was the Lead can do to go on."""
    k = known(hub, x)
    if k and k.status in (OPEN, STARTED):
        return f"To go on: `weave lead {x.place} --join`, which checks the group's limit, switch and pause again"
    return f"The Coordinator starts a Lead there (`weave lead {x.place} --start` in the group of repos, after planning any new work)"


def governed(rec) -> bool:
    """A Lead was started in this record and the Coordinator hasn't closed it: every plan here needs the user's approval,
    whatever `autonomy` and `[gates]` say."""
    hub = rec.top
    return bool(rec.name) and any(x.repo == rec.name and x.status not in (ASKED, CLOSED) for x in every(hub))


# ---------------------------------------------------------------- is this process a Lead?

def _marks(hub) -> list[Path]:
    """Two places, so neither another WEAVE_ROOT nor another cache folder hides that a Session is a Lead."""
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return [Path(base) / "weave" / "leads", *([hub.top.orch / "claims" / "was-lead"] if hub else [])]


def mark(hub, x: Lead, m: dict) -> None:
    """A Session that began as a Lead stays one: also after its work is done, it approves no plan."""
    text = json.dumps({**m, "near": hubs.harness_pid(), "root": str(rec_of(hub, x.repo).root), "hub": str(hub.top.root),
                       "repo": x.repo, "area": x.area, "ts": time.time()})
    name = hashlib.sha256(f"{m['host']} {m['id']} {m.get('born')}".encode()).hexdigest()[:20] + ".json"
    for d in _marks(hub):
        with contextlib.suppress(OSError):
            d.mkdir(parents=True, exist_ok=True)
            workspace.put(d / name, text)
            for old in d.glob("*.json"):
                if time.time() - old.stat().st_mtime > 60 * 86400:
                    old.unlink(missing_ok=True)


def this_is(hub) -> dict | None:
    """The Lead this process belongs to. By its Session id, and by the program above it, so a changed or removed
    variable doesn't hide it."""
    files = [p for d in _marks(hub) if d.is_dir() for p in sorted(d.glob("*.json"))]
    if not files:
        return None
    m, above = hubs.me(hub), {(p.pid, p.born) for p in hubs.above()}
    for f in files:
        with contextlib.suppress(OSError, ValueError, KeyError):
            d = T.load_json(f)
            if d["host"] != hubs.platform.node():
                continue
            if m and m["id"] == d["id"] or d.get("pid") and (d["pid"], d.get("born")) in above or \
                    d.get("near") and not hubs.session_var() and tuple(d["near"]) in above:
                return d
    return None


# ---------------------------------------------------------------- what a Lead may do

LOOK = {"pattern", "tapestry", "unravel", "ply", "skein", "watch"}
DRAFT_WRITES = ("approve", "new", "progress", "routing", "cite", "node", "declined")
DRAFT_LOOKS = ("outline", "labels", "cited", "nodes")
CREEL_WRITES = ("add", "tickets", "keep", "done", "drop", "in_git", "merged")
NEVER = {"warp": "changes a repo's setup", "workspace": "changes the group's repos", "spool": "moves the whole group of repos", "adopt": "changes the group's repos",
         "treadle": "starts or changes an autorun of the whole group of repos"}


def looks(a) -> bool:
    """The command only reads (or adds a fact to SHARED.md, which any Lead may)."""
    if a.cmd == "draft":
        return not any(getattr(a, k) for k in DRAFT_WRITES) and (any(getattr(a, k) for k in DRAFT_LOOKS) or a.areas is not None or a.offers is not None)
    return a.cmd in LOOK or a.cmd == "shuttle" and a.frontier or a.cmd == "weft" and not a.file and a.accept is None and a.leave is None \
        or a.cmd == "motif" and not any(getattr(a, k) for k in ("components", "now", "idea", "join", "apart", "pull", "merged", "reject", "keep")) \
        or a.cmd == "host" and not a.allow or a.cmd == "pipeline" and not a.decide or a.cmd == "creel" and not any(getattr(a, k) for k in CREEL_WRITES) or a.cmd == "selvage" and not (a.write or a.on or a.off or a.approve or a.try_ is not None)


def _repo_wide(a) -> str:
    """What a command changes for the whole repo, or ''. Not for the Lead of one Area."""
    if a.cmd in ("draft", "mend"):
        return "the repo's Areas, map and indexes"
    if a.cmd == "bind" and a.remove_volumes:
        return "Compose volumes of any Ticket"
    return {"migrate": "where the repo's Decisions are kept", "pipeline": "the repo's settings", "frame": "the repo's settings",
            "selvage": "the repo's settings"}.get(a.cmd, "")


def _named(loom, a) -> dict:
    """The Tickets a command names, by id or by Feature."""
    ids = [x for x in [getattr(a, "id", None), *(getattr(a, "ids", None) or [])] if x]
    f = getattr(a, "feature", None)
    tix = loom.tickets() if ids or f else {}
    return {i: t for i, t in tix.items() if i in ids or (f and f in (t.feature, t.change))}


def guard(loom, a, area_of) -> None:
    """Stops what a Lead may not do, before any command runs. `area_of(loom, ticket)`: the Area of its files now."""
    if a.cmd in ("help", "welcome", "compare", "fibre"):
        return
    d = this_is(loom.top)
    if not d:
        return
    x = Lead(d["repo"], d["area"])
    who = f"this Session is the Lead of {x.where}"
    here = Path(d["root"]) == loom.root
    if a.cmd == "lead":
        if not a.place or (here and a.place == x.place and (a.done or a.leave or a.note or a.join)):
            return
        raise WorkspaceError(f"{who}; only the Coordinator starts and closes Leads")
    if a.cmd in ("braid", "seat"):
        if any(v for k, v in vars(a).items() if k not in ("cmd", "task")):
            raise WorkspaceError(f"{who}; {'group tasks are' if a.cmd == 'braid' else 'who manages a place is'} for the Coordinator to change")
        return
    if looks(a):
        return
    if not here:
        raise WorkspaceError(f"{who}, and works only there: {d['root']}. {loom.root.name} is not its work; tell the user or the Coordinator")
    if a.cmd in NEVER or (a.cmd == "host" and getattr(a, "allow", False)):
        raise WorkspaceError(f"{who}; `weave {copies.name_of(a.cmd)}` {NEVER.get(a.cmd, 'changes how weave starts Sessions')}, which is for the Coordinator")
    if a.cmd == "thread" and a.approve:
        raise WorkspaceError(f"{who}, and a Lead never approves its own plan. Show the user the plan and give them this command for a terminal "
                             f"of their own, or let them approve it with the Coordinator: "
                             + system.there(loom.root, system.loom(loom.script, "review", "plan", a.feature, "--approve")))
    if a.cmd != "tie" and not holds(loom.top, x):
        raise WorkspaceError(f"this Session was the Lead of {x.where} and no longer is, so it can look but not work there. {back(loom.top, x)}")
    if a.cmd in ("shuttle", "pick") and not settings(loom.top)[0]:
        raise WorkspaceError(f"{who}, and Leads are turned off now ([leads] in the group's config). Finish what runs, then `weave lead {x.place} --leave`")
    if not x.area:
        return
    if a.cmd == "tie" or (a.cmd == "rethread" and a.resume):
        raise WorkspaceError(f"{who}; a pause covers all of {loom.root.name}, so the user or the Coordinator starts and ends it")
    if what := _repo_wide(a):
        raise WorkspaceError(f"{who}, and `weave {copies.name_of(a.cmd)}` changes {what}. Tell the user or the Coordinator what you suggest")
    if a.cmd in ("collect", "wait") and not a.ids:
        raise WorkspaceError(f"{who}; name its Tickets: weave {copies.name_of(a.cmd)} <ID>…")
    if other := [i for i, t in _named(loom, a).items() if area_of(loom, t) != x.area]:
        raise WorkspaceError(f"{who}, and {', '.join(other)} changes files outside it. Tell the Coordinator, or change the Ticket's Owns")


def approver(loom, person) -> str:
    """Who says yes to a plan in a place with a Lead: the user, through the Coordinator or at a terminal of their own.
    `person()`: asks at the terminal, and is True on a yes; it is None when no person sits there."""
    hub, m = loom.top, hubs.me(loom.top)
    if hubs.session_var() or hubs.harness_pid():
        s = hubs.seat(hub)
        if m and s and hubs.same(s, m):
            return "the user, to the Coordinator"
        raise WorkspaceError(f"{loom.name} has a Lead, so its plans are approved with the Coordinator (the Session that manages the group of repos, {hub.root}) "
                             "or by the user in a terminal of their own. A new Coordinator first runs `weave recover` in the group of repos")
    if (said := person()) is None:
        raise WorkspaceError(f"{loom.name} has a Lead, so its plans are approved with the Coordinator or by the user in a terminal of their own")
    if not said:
        raise WorkspaceError("not approved")
    return "the user, in a terminal"


# ---------------------------------------------------------------- does the work need one, and what does it cost?

def cost(hub, tickets: int) -> dict:
    p = hub.profiles.get(hub.harness)
    window = (p.context if p else None) or WINDOW
    room = max(window * 2 // 3 - START, PER_TICKET)      # a Session stops at about two-thirds of its window
    n = max(1, math.ceil(tickets * PER_TICKET / room))
    return {"sessions": n, "tokens": n * START + tickets * PER_TICKET, "extra": n * START, "window": window,
            "needed": tickets >= SEVERAL and n > 1}


def offer(hub, x: Lead) -> list[str]:
    c = cost(hub, x.tickets)
    k = lambda n: f"{n // 1000}k"  # noqa: E731
    on, most = settings(hub)
    out = [f"Lead for {x.place}: {hubs.many(x.tickets, 'Ticket')} expected",
           f"  estimate: about {k(c['tokens'])} tokens over {hubs.many(c['sessions'], 'Session')} to plan, dispatch, check and integrate, "
           f"about {k(c['extra'])} of them only because a Lead does it. Workers cost the same either way"]
    if c["needed"]:
        out.append(f"  why: that is more than one Session of the {k(c['window'])} window holds, and the user can talk to it directly")
    else:
        out.append(f"  not needed: {'so few Tickets go' if x.tickets < SEVERAL else 'it fits in one Session, so it can go'} straight to workers from the Coordinator")
    if not on:
        return out + ["  Leads are turned off in the group's config ([leads]), so the Coordinator does this work itself"]
    return out + [f"  at most {most} Leads at once; `[leads] enabled = false` in the group's config turns them off",
                  "Put this in the plan you show the user. " + ("On their yes" if c["needed"] else "Only if they want one anyway")
                  + f": weave lead {x.place} --start" + ("" if c["needed"] else " --anyway")]


# ---------------------------------------------------------------- starting

def may_run(hub, x: Lead, ask: bool = True) -> None:
    """The Hub's switch and limit. Called with the Hub's dispatch lock held, so two starts can't both take the last slot."""
    on, most = settings(hub)
    if not on:
        raise WorkspaceError("Leads are turned off in the group's config ([leads]); the Coordinator does this work itself")
    others = [y for y, _ in running(hub, ask) if y.key != x.key]
    if clash := [y.place for y in others if y.repo == x.repo and (not x.area or not y.area)]:
        raise WorkspaceError(f"{', '.join(clash)} has a Lead already, and {x.place} overlaps it")
    if len(others) >= most:
        raise WorkspaceError(f"{hubs.many(len(others), 'Lead')} of at most {most} at work: {', '.join(y.place for y in others)}. "
                             "Wait for one to finish ([leads] max in the group's config sets the limit)")


def brief(hub, x: Lead, reference: Path, script: Path) -> str:
    rec = rec_of(hub, x.repo)
    parts = [f"- Hub task {t.slug} ({t.title}): this repo's part is the Feature `{p.feature}`"
             + (f", after {', '.join(p.after)}" if p.after else "") for t in hubs.tasks(hub.top) if not t.closed and (p := t.part(x.repo))]
    note = note_file(rec, x.area)
    return "\n".join([
        f"You are the Lead of {x.where}, under the Hub {hub.root.name}. You have no other context: everything you need is in these files.", "",
        f"- Instructions: {reference / 'lead.md'}  (read first, follow exactly)",
        f"- Work only in: {rec.root}",
        f"- `loom` means: {system.loom(script)}",
        f"- Your first command, in that folder: loom lead {x.place} --join",
        f"- What the last Lead here left: {note if note.exists() else 'nothing, you are the first'}",
        *([f"- Your Area: {x.area}. Every Ticket's Owns stays inside its folder"] if x.area else []), *parts, "",
        "What you are here for:", "", x.about.strip()]) + "\n"


def command(hub, x: Lead, p: H.Profile | None, bf: Path) -> list[str]:
    """What the user runs to open the Lead themself."""
    root = rec_of(hub, x.repo).root
    say = f"Read {bf} and follow it."
    if not p or not (exe := H.KNOWN.get(p.name, {}).get("bin")):
        return [f"open your coding agent in {root}, then send it: {say}"]
    argv = H.agent_argv(p, exe, H.flag_model(p.model("deep") or ""))
    if p.name in FIRST_WORDS:
        return [system.there(root, system.join([*argv, *FIRST_WORDS[p.name], say]))]
    return [system.there(root, system.join(argv)), f"then send it: {say}"]


def launch(hub, x: Lead, p: H.Profile, host: str, bf: Path) -> dict:
    """A Session of its own in a running Host, where the user can open it."""
    root = rec_of(hub, x.repo).root
    model, text = H.flag_model(p.model("deep") or ""), T.read(bf)
    title = f"{hub.root.name} — {x.place} — Lead"
    if why := G.may_cost(p.name, p.bin, [root]):
        raise H.HarnessError(f"{p.name} isn't started: {why}")
    if host == "t3":
        return H.launch_t3(p, model, root, text, title)
    if host == "orca":
        return H.launch_orca(p, model, root, text, hub.cfg, bf, title, environ={})   # not a worker of the Coordinator's terminal
    return H.launch_herdr(p, model, root, bf, f"{hub.root.name}-{x.key}-lead-{int(time.time()) % 100000}", bf.with_suffix(".log"),
                          drop=[*G.left_out(p.name), *hubs.SESSION_VARS, "CLAUDE_PID", "WEAVE_ROOT", "WEAVE_ROLE", "WEAVE_AGENT", "WEAVE_SESSION"])


def pick_host(hub, p: H.Profile) -> tuple[str | None, list[str]]:
    env = dict(os.environ)
    order = [h for h in H.host_order(hub.cfg, env) if h in VISIBLE]
    return H.pick_host(hub.cfg, p, {**env, "WEAVE_HOSTS": ",".join(order)})


# ---------------------------------------------------------------- what the Hub shows

def facts(hub) -> dict:
    """The tree: the Coordinator, its Leads, and the Tickets under way below each. Read now, never kept."""
    now = {x.key: (x, d) for x, d in running(hub)}
    rows, seen = [], {}
    for x in every(hub):
        if x.status == CLOSED:
            continue
        d = now.get(x.key, (x, {}))[1]
        old = live(hub, x)
        rows.append({"place": x.place, "gone": gone(hub, x), "status": x.status, "running": bool(d), "joined": bool(d.get("me")), "since": x.since, "tickets": x.tickets,
                     "harness": d.get("harness", ""), "model": d.get("model", ""), "route": d.get("route", ""),
                     "stopped": stopped(hub, x, old) if old and not d else "", "workers": []})
        if x.status in (STARTED, DONE):      # before that, the Coordinator runs what is there
            seen[(x.repo, x.area)] = rows[-1]
    direct = []
    for r in hub.top.every_record():
        for t in r.tickets().values():
            c = r.claim(t.id) or {}
            if t.state in ("IN_PROGRESS", "AWAITING_VERIFICATION") or r.claim_live(c):
                w = {"id": r.mark(t.id), "title": t.title, "state": t.state, "role": c.get("role", ""), "harness": c.get("harness", ""), "model": c.get("model", "")}
                (((seen.get((r.name, t.area)) if t.area else None) or seen.get((r.name, "")) or {}).get("workers", direct)).append(w)
    on, most = settings(hub)
    return {"on": on, "max": most, "leads": rows, "workers": direct}


def words(x: dict) -> str:
    """How one Lead is, in a few words."""
    if x["running"]:
        return ("at work" if x["joined"] else "starting") + (f" in {H.HOSTS[x['route']]['title']}" if x["route"] in H.HOSTS else "")
    if x["gone"]:
        return f"{x['gone']}; `weave lead {x['place']} --close` ends it"
    return {ASKED: "in a plan, waits for the user's yes", OPEN: "waits for the user to open it", DONE: "says its work is done"}.get(
        x["status"], "stopped" + (f": {x['stopped']}" if x["stopped"] else "") + f"; `weave lead {x['place']} --start` starts it again")


def lines(f: dict) -> list[str]:
    if not f["leads"]:
        return []
    out = [f"Leads ({sum(x['running'] for x in f['leads'])} of at most {f['max']} at work):" if f["on"] else "Leads (turned off in the group's config):"]
    for x in f["leads"]:
        out.append(f"  {x['place']:<14} {words(x)}" + (f" · {hubs.many(len(x['workers']), 'Ticket')} under way: {', '.join(w['id'] for w in x['workers'])}" if x["workers"] else ""))
    return out
