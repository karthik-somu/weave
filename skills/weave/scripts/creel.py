"""creel: the Task list, everything still to do in a project, each with an owner: you, agent or both (v0.32).

- **Read where they are, never copied:** Tickets, plans and reviews that wait for the user, Decisions, questions of Parked
  Tickets, finished Features to merge, suggested Tickets. `rows` works them out each time, so the list can't disagree with them.
- **Other tasks** are one small file each, `.orchestrator/todo/T3-1a2b3c.md`, out of git unless `[tasks] in_git = true` in this
  repo's own config. A file per task with a name of its own lets two copies of a project be joined without losing one.
- **Closing:** only the user closes what is theirs, in a terminal of their own. An agent's part is done when its Tickets are
  merged, which is worked out from them too.
- **A task turned into Tickets** names them, and the part that stays the user's. The Tickets behind that part don't start before
  the user says it is done.

A Hub's list may name its repos' Tickets as `infra:pay/01`. Standard library only. Functions take a `Loom`; `api` is the loom module.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import allowance as AL
import areas
import breaking
import changes as CH
import hubs
import pulls
import spool
import system
import textio as T
import unattended as U
import workspace

FOLDER = "todo"
OWNERS = ("you", "both", "agent")
WHO = {"you": "you", "both": "you and an agent", "agent": "an agent"}
ID = re.compile(r"[Tt][1-9]\d*")
FILE = re.compile(r"(T(\d+))-[0-9a-f]+\.md")
LINE = re.compile(r"^\*\*([A-Z][a-z ]+):\*\*[ \t]*(.*)$")
FIELDS = {"owner": "Owner", "by": "Added by", "added": "Added", "tickets": "Tickets", "approved": "Approved", "part": "Your part",
          "behind": "Behind it", "part_done": "Your part done", "kept": "Left as it was", "closed": "Closed"}
LISTS = ("tickets", "approved", "behind")


@dataclass
class Task:
    path: Path
    title: str = ""
    owner: str = "you"
    by: str = "you"                # who added it: you or agent
    added: str = ""
    tickets: list[str] = field(default_factory=list)      # what it was turned into
    approved: list[str] = field(default_factory=list)     # those of them that the user said yes to since
    part: str = ""                 # what only the user can do
    behind: list[str] = field(default_factory=list)       # the Tickets that wait for that part
    part_done: str = ""            # when the user said that their part is done
    kept: str = ""                 # why /weave tasks left it as it was
    closed: str = ""               # when, and how

    @property
    def id(self) -> str:
        return FILE.fullmatch(self.path.name)[1]

    @property
    def order(self) -> tuple:
        return int(self.id[1:]), self.added, self.path.name


# ---------------------------------------------------------------- the files

def one_line(text: str) -> str:
    return " ".join(text.split())


def folder(rec) -> Path:
    return rec.orch / FOLDER


def read(p: Path) -> Task:
    t, names = Task(p), {v: k for k, v in FIELDS.items()}
    for line in T.read(p, "replace").splitlines():
        if line.startswith("# ") and not t.title:
            t.title = line[2:].strip()
        elif (m := LINE.match(line)) and m[1] in names:
            k = names[m[1]]
            setattr(t, k, [x.strip() for x in m[2].split(",") if x.strip()] if k in LISTS else m[2].strip())
    t.owner = t.owner if t.owner in OWNERS else "you"        # a file someone edited by hand: the careful reading
    return t


def write(t: Task) -> None:
    out = [f"# {t.title}", ""]
    for k, name in FIELDS.items():
        if v := getattr(t, k):
            out += [f"**{name}:** {', '.join(v) if k in LISTS else v}", ""]
    t.path.parent.mkdir(parents=True, exist_ok=True)
    workspace.put(t.path, "\n".join(out).rstrip() + "\n")


def tasks(rec) -> list[Task]:
    """Every added task of this record, closed ones too."""
    d = folder(rec)
    return sorted((read(p) for p in d.iterdir() if FILE.fullmatch(p.name)), key=lambda t: t.order) if d.is_dir() else []


def free_path(rec, have: list[Task]) -> Path:
    return folder(rec) / f"T{max([int(t.id[1:]) for t in have], default=0) + 1}-{os.urandom(3).hex()}.md"


def in_git(rec) -> bool:
    """The user's choice for this one repo. A Hub's never counts for a repo in it, which may be public."""
    t = rec.own_cfg.get("tasks")
    return isinstance(t, dict) and t.get("in_git") is True


def ignored(rec, lines: list[str]) -> list[str]:
    """The record's .gitignore lines, with the list in them unless the user wants it in git."""
    mine = f"{FOLDER}/"
    return [x for x in lines if x != mine] if in_git(rec) else lines if mine in lines else [*lines, mine]


def changing(rec):
    """One change to a list at a time. Taken inside a record's own lock or without it; no other lock is taken inside it."""
    return rec.lock("todo.lock")


# ---------------------------------------------------------------- what a task comes to, from its Tickets as they are now

def ticket_of(rec, tid: str, memo: dict):
    r, i = rec.whose(tid)
    if r.root not in memo:
        memo[r.root] = r.tickets()
    return memo[r.root].get(i)


def merged_for_good(rec, x, memo: dict) -> bool:
    """Merged, reviewed where the user has to, and with the fix merged too when the user rejected it."""
    if x.state != "INTEGRATED" or x.get("provisional"):
        return False
    m = re.search(r"fixed by (\S+)", x.get("rejected"))
    fix = ticket_of(rec, m[1], memo) if m else None
    return not fix or fix.id == x.id or fix.state == "CANCELLED" or merged_for_good(rec, fix, memo)


@dataclass
class Now:
    live: dict                      # its Tickets that weren't cancelled
    you: bool                       # something is left for the user
    agent: bool                     # something is left for an agent
    part: str                       # what is left for the user, when only a part is

    @property
    def over(self) -> bool:
        return not self.you and not self.agent


def now_of(rec, t: Task, memo: dict) -> Now:
    live = {i: x for i in t.tickets if (x := ticket_of(rec, i, memo)) and x.state != "CANCELLED"}
    mine = t.owner != "agent"
    if not live:         # never turned into Tickets, or all of them were cancelled: it is what it was
        return Now({}, t.owner == "you" or mine and not t.part_done, t.owner != "you", "")
    # without a yes to its plan, what was the user's own stays theirs to close
    asks = bool(t.part) or mine and not set(live) <= set(t.approved)
    return Now(live, asks and not t.part_done, any(not merged_for_good(rec.whose(i)[0], x, memo) for i, x in live.items()), t.part)


def lists_over(rec) -> list:
    """The records whose lists can name this one's Tickets."""
    return [rec, *([rec.hub] if rec.hub else [])]


def waits(rec) -> dict[str, str]:
    """{Ticket of this record: why it can't start}: the user's part comes first, or the plan it was made in isn't approved."""
    out, ok = {}, None
    for r in lists_over(rec):
        memo = {}
        for t in tasks(r):
            if t.closed or not t.tickets:
                continue
            n = now_of(r, t, memo)
            for i in n.live:
                at, tid = r.whose(i)
                if at.root != rec.root:
                    continue
                if n.you and i in t.behind:
                    out[tid] = f"{r.mark(t.id)} comes first, which only the user can do: {t.part}"
                elif rec.gate("plan_approval"):
                    ok = rec.approved_features() if ok is None else ok
                    if n.live[i].change not in ok:
                        out.setdefault(tid, f"it comes from {r.mark(t.id)}, and the user hasn't approved its plan yet")
    return out


def settle(rec) -> None:
    """Write down what is over, and give one of two tasks with the same number (two copies joined) the next free one."""
    for r in lists_over(rec):
        def todo() -> tuple[list[Task], list[Task]]:
            have, memo, seen = tasks(r), {}, set()
            twice = [t for t in have if t.id in seen or seen.add(t.id)]
            return twice, [t for t in have if not t.closed and t.tickets and now_of(r, t, memo).over]
        if not any(todo()):
            continue
        with changing(r):
            twice, over = todo()
            for t in over:
                t.closed = f"{hubs.datetime.now(hubs.timezone.utc):%Y-%m-%d}, its Tickets are merged"
                write(t)
            for t in twice:
                t.path.rename(free_path(r, tasks(r)))


def approved(rec, ids) -> list[str]:
    """The user said yes to these Tickets: tasks that were turned into them are an agent's from here on, except the user's part."""
    out = []
    for r in lists_over(rec):
        if not folder(r).is_dir():
            continue
        with changing(r):
            for t in tasks(r):
                new = [i for i in t.tickets if i not in t.approved and (at := r.whose(i))[0].root == rec.root and at[1] in ids]
                if new and not t.closed:
                    t.approved += new
                    write(t)
                    out.append(f"{r.mark(t.id)} {t.title}: " + (f"your part is left: {t.part}" if t.part and not t.part_done else "closes when its Tickets are merged"))
    return out


# ---------------------------------------------------------------- finished Features that aren't in the base branch yet

def tickets_of(rec) -> dict:
    """The project's Tickets by id. The one place this module reads them for the list."""
    return rec.tickets()


def by_feature(tix: dict) -> dict[str, list]:
    """What is merged as a whole: a Change, with its branch and pull request (ADR-0045). A Feature's first has its name."""
    return CH.groups(tix)


def refs(path: Path) -> dict[str, str]:
    q = workspace._git(path, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes/origin")
    return dict(x.split(" ", 1) for x in q.stdout.splitlines() if " " in x)


def unmerged(rec, tix: dict) -> list[dict]:
    """Every finished Feature whose work isn't in its base branch, once per repo it changed. Whether a squashed branch landed
    takes git a while to tell, so the answer is kept until one of the branches moves."""
    done = {f: ts for f, ts in by_feature(tix).items() if all(t.state in U.FINAL for t in ts)
            and any(t.state == "INTEGRATED" for t in ts) and not any(t.get("provisional") for t in ts)}
    if not done:
        return []
    last, said, at = {}, set(), {}
    for f, ts in done.items():
        for r in rec.feature_repos([t for t in ts if t.state == "INTEGRATED"]):
            at[f, r.name] = r
    for e in rec.events()[0]:
        d = e.get("data") or {}
        if e.get("ev") == "transition" and d.get("to") == "INTEGRATED" and (t := tix.get(e.get("ticket"))):
            last[t.change, t.repo if rec.ws and not rec.split else ""] = d.get("commit") or ""
            said.discard(t.change)          # the user's word covers what was integrated when they gave it
        elif e.get("ev") in ("merged", "change-merged", "change-rejected"):      # one that was rejected isn't waited for either
            said.add(d.get("change") or d.get("feature"))
    p = rec.orch / "merged.json"
    try:
        kept = T.load_json(p)
    except (OSError, ValueError):
        kept = {}
    seen, tips, out = {}, {}, []
    for (f, name), r in at.items():
        if f in said:
            continue
        branch, base = rec.feature_branch(f), rec.base_of(r)
        tips[name] = have = tips.get(name) or refs(r.path)
        commit = last.get((f, name if rec.ws and not rec.split else ""), "")
        work = [commit, *(have.get(f"refs/{x}/{branch}", "") for x in ("heads", "remotes/origin"))]
        into = [base, *(have.get(f"refs/{x}/{base}", "") for x in ("heads", "remotes/origin"))]
        old = kept.get(f"{name}:{f}") or {}
        there = old.get("there") if old.get("work") == work and (old.get("there") in ("here", "remote") or old.get("into") == into) else \
            hubs.merged(r.path, branch, base, commit)[0]
        seen[f"{name}:{f}"] = {"work": work, "into": into, "there": there}
        if there == "no":
            out.append({"feature": f, "repo": "" if r.is_hub else name, "branch": branch, "base": base, "url": pulls.known(rec, r, branch).get("url", "")})
    if seen != kept:
        workspace.put(p, json.dumps(seen))
    return out


# ---------------------------------------------------------------- the list

def row(owner: str, kind: str, id_: str, text: str, now: str = "", do: str = "", by: str = "") -> dict:
    return {"owner": owner, "kind": kind, "id": id_, "text": text, "now": now, "do": do, **({"by": by} if by else {})}


def ticket_rows(rec, api, tix: dict, held: dict[str, str]) -> list[dict]:
    out = []
    ok, late = rec.approved_features(), rec.waits_for_yes(tix)
    for f, ts in by_feature(tix).items() if rec.gate("plan_approval") else ():
        left = [t for t in ts if t.state not in U.FINAL]
        new = [t.id for t in left if t.id in late] if f in ok else []
        if left and (f not in ok or new):
            what = f"Approve {', '.join(new)}, added or changed since your last yes to '{f}'" if new else f"Approve the plan of '{f}' ({hubs.many(len(left), 'Ticket')})"
            out.append(row("you", "plan", f, what, "waits for your yes", f"weave review plan {CH.feature_of(f)} --approve"))
    for t in tix.values():
        owes = t.get("provisional")
        if owes and t.state in ("VERIFIED", "INTEGRATED") and ("review" in owes or "sign-off" in owes):
            out.append(row("you", "review", t.id, f"Review {t.id}: {t.title}", f"waiting for your review; owes {owes}", f"weave review accept {t.id} (or reject)"))
        if t.state in U.FINAL:
            continue
        now = t.state.lower().replace("_", " ")
        if t.state == "BLOCKED":
            asks = U.parked(t)
            now = f"waiting for your answer: {asks[1]}" if asks else f"blocked: {t.get('snag') or 'see events'}"
            if asks and asks[0] != "away":
                out.append(row("you", "question", t.id, f"Answer {t.id} ({asks[0]}): {asks[1]}", "the Ticket waits for it", f"weave review answer {t.id} F"))
            elif not asks:
                out.append(row("you", "question", t.id, f"Say how to go on with {t.id}: {t.title}", now, f"weave block {t.id} --clear"))
        elif t.state == "AWAITING_VERIFICATION" and (why := api.decide(rec, t, rec.round(t))).startswith(("needs human review", "needs sign-off")):
            out.append(row("you", "review", t.id, f"Review {t.id}: {t.title}", why.split(" →")[0], f"weave review accept {t.id} (or reject)"))
        elif t.id in held:
            now = f"waits: {held[t.id]}"
        out.append(row("both" if "you-look" in t.needs else "agent", "ticket", t.id, t.title, now))
    return out


def task_rows(rec) -> list[dict]:
    out, memo = [], {}
    for t in tasks(rec):
        n = now_of(rec, t, memo)
        if t.closed or n.over or n.live and not n.you:      # with nothing left for the user, its Tickets stand for it
            continue
        do, ids = f"weave tasks done {t.id}", ", ".join(n.live)
        if n.part:
            first = [i for i in t.behind if i in n.live]
            out.append(row("you", "task", t.id, n.part, f"your part of “{t.title}”" + (f"; {', '.join(first)} wait{'s' if len(first) == 1 else ''} for it" if first else ""), do, t.by))
        elif n.live:
            out.append(row(t.owner if n.agent else "you", "task", t.id, t.title, f"planned as {ids}" if n.agent else f"{ids} merged; yours to close", do, t.by))
        elif not n.you:
            out.append(row("agent", "task", t.id, t.title, ("your part is done; " if t.owner == "both" else "") + "needs a Ticket", "/weave tasks", t.by))
        else:
            out.append(row(t.owner, "task", t.id, t.title, f"left as it was: {t.kept}" if t.kept else "", do, t.by))
    return out


def rows(rec, api, tix: dict | None = None) -> list[dict]:
    """Everything still to do in one record: the user's first, then what is shared, then the agents'."""
    tix = tickets_of(rec) if tix is None else tix
    out = task_rows(rec) + ticket_rows(rec, api, tix, waits(rec))
    for d in api.waiting(rec) if areas.has_any(rec.root) else ():
        out.append(row("you", "decision", d["id"], f"Decide {d['id']}: {d['title']}", "to be retired" if d["retire"] else "proposed", f"weave review decisions --accept {d['id']} (or --leave)"))
    for m in unmerged(rec, tix):
        where = f" in {m['repo']}" if m["repo"] else ""
        out.append(row("you", "merge", m["feature"], f"Merge '{m['feature']}' into {m['base']}{where}", m["url"] or f"finished on {m['branch']}",
                       "merge its pull request" if m["url"] else "open its pull request, then merge it"))
    for s in breaking.suggestions(rec):
        out.append(row("you", "suggestion", s["id"], f"Decide on a suggested Ticket: {s['title']}", f"found while reviewing {s['ticket']}", f"weave review found {s['id']}"))
    return sorted(out, key=lambda r: OWNERS.index(r["owner"]))


def facts(rec, api, tix: dict | None = None) -> list[dict]:
    """For the snapshot. The list only shows things, so it never stops a command."""
    try:
        return rows(rec, api, tix)
    except Exception as exc:
        print(f"warning: the Task list wasn't read: {exc}", file=api.sys.stderr)
        return []


def lists(hub, api) -> list[dict]:
    """In a Hub, each repo's list, read from its own record now."""
    return [{"name": r.name, "tasks": facts(r, api)} for r in hub.every_record()[1:]]


def counts(rs: list[dict]) -> str:
    n = {o: sum(r["owner"] == o for r in rs) for o in OWNERS}
    return f"{n['you']} for you, {n['both']} shared, {n['agent']} for agents"


def line(r: dict) -> str:
    more = [r["now"], "added by an agent" if r.get("by") == "agent" else "", f"→ {r['do']}" if r["do"] else ""]
    return f"{r['id']}  {r['text']}" + "".join(f" · {x}" for x in more if x)


def lines(rs: list[dict]) -> list[str]:
    out = []
    for o in OWNERS:
        got = [r for r in rs if r["owner"] == o]
        out += [{"you": "You:", "both": "You and an agent:", "agent": "Agents:"}[o], *(f"  {line(r)}" for r in got)] if got else []
    return out


# ---------------------------------------------------------------- turning tasks into Tickets

def to_plan(rec) -> tuple[list[Task], list[Task]]:
    """The user's and the shared tasks that aren't Tickets: (not gone through yet, left as they were)."""
    memo: dict = {}
    got = [t for t in tasks(rec) if not t.closed and t.owner != "agent" and (n := now_of(rec, t, memo)) and not n.live]
    return [t for t in got if not t.kept], [t for t in got if t.kept]


def offer(loom) -> list[str]:
    """Before a run is queued: tasks that might become work an agent can do meanwhile."""
    got = [f"{r.mark(t.id)} {t.title}" for r in loom.every_record() for t in to_plan(r)[0]]
    return [f"offer: {hubs.many(len(got), 'task')} on the Task list could become Tickets first, with /weave tasks:", *(f"  {x}" for x in got)] if got else []


def held_lines(loom, only=None) -> list[str]:
    """Tickets that wait for the user's part of a task, for whoever starts a run. `only`: marked ids."""
    return [f"{r.mark(i)} waits: {why}" for r in loom.every_record() for i, why in sorted(waits(r).items())
            if (only is None or r.mark(i) in only) and r.ticket(i).state not in U.FINAL]


def before_a_run(loom, tickets) -> None:
    """Said with what a run would do: the Tickets of it that wait for the user, and the offer."""
    for x in held_lines(loom, tickets) + offer(loom):
        print(x)


# ---------------------------------------------------------------- the command

def is_person() -> bool:
    """A person types this at a terminal of their own, with no coding agent between them and loom."""
    return spool.terminal() and not hubs.session_var() and not hubs.harness_pid()


def for_you(loom, api, *args: str) -> None:
    if not is_person():
        raise api.LoomError("only the user does this, in a terminal of their own, and nothing was changed. Give them this command: "
                            + system.there(loom.root, system.loom(loom.script, "tasks", *args)))


def find(loom, api, tid: str) -> Task:
    t = next((t for t in tasks(loom) if t.id == tid.upper()), None)
    if not t:
        raise api.LoomError(f"no task {tid} here; `weave tasks` lists them")
    if t.closed:
        raise api.LoomError(f"{t.id} is closed ({t.closed})")
    return t


def named(loom, api, ids: list[str]) -> list[str]:
    """Ticket ids as this list keeps them: `pay/01` here, `infra:pay/01` for a Hub's repo."""
    out = []
    for x in (y for i in ids for y in i.split(",") if y):
        rec, tid = loom.whose(x)
        if rec.root != loom.root and not loom.split:
            raise api.LoomError(f"{x} is in another repo; a task that spans repos goes on the list of the group of repos")
        t = rec.ticket(tid)
        if t.state in U.FINAL:
            raise api.LoomError(f"{x} is {t.state} already, so nothing would be left to do for it")
        out.append(t.id if rec.root == loom.root else rec.mark(t.id))
    return list(dict.fromkeys(out))


def change(loom, api, a) -> str:
    """One change to one task. The file is read and written under the lock."""
    t = find(loom, api, a.id)
    n = now_of(loom, t, {})
    today = api.iso()[:10]
    if a.drop:
        t.closed = f"{today}, you dropped it"
        write(t)
        return f"{t.id} is off the list" + (f". Its Tickets stay: {', '.join(n.live)} (`weave review cancel` cancels one)" if n.live else "")
    if a.done:
        if not n.you:
            raise api.LoomError(f"nothing in {t.id} is left for you. It closes when its Ticket is merged; `weave tasks drop` takes it off the list")
        if t.owner == "you" and not n.live:
            t.closed = f"{today}, you closed it"
        else:
            t.part_done = today
        write(t)
        left = now_of(loom, t, {})
        return f"{t.id} is closed" if t.closed or left.over else f"{t.id}: your part is done. " + (
            f"{', '.join(left.live)} can go on" if left.live else "The agent's part still needs a Ticket (/weave tasks)")
    if a.keep is not None:
        if n.live:
            raise api.LoomError(f"{t.id} has Tickets already: {', '.join(n.live)}")
        if not (why := one_line(loom.clean(a.keep))):
            raise api.LoomError("say why it stays as it is: weave tasks keep TASK \"WHY\"")
        t.kept = why
        write(t)
        return f"{t.id} stays as it was: {why}"
    ids, part = named(loom, api, a.tickets), one_line(loom.clean(a.yours or ""))
    if a.behind is not None and not part:
        raise api.LoomError("--behind goes with --yours, the part that only the user can do")
    behind = ids if a.behind is None else named(loom, api, a.behind)
    if other := [i for i in behind if i not in ids]:
        raise api.LoomError(f"--behind names {', '.join(other)}, which --tickets doesn't")
    if t.part and not t.part_done and (t.approved or not loom.gate("plan_approval")) and (part != t.part or not set(t.behind) <= set(behind)):
        for_you(loom, api, t.id, "--tickets", *ids, *(["--yours", part, "--behind", *behind] if part else []))    # the user said yes to that part
    if part and part != t.part:
        t.part_done = ""                     # something new for the user
    if not set(t.approved) & set(n.live) <= set(ids):
        t.approved = []                      # less than what the user said yes to
    t.tickets, t.part, t.behind, t.kept = ids, part, behind if part else [], ""
    t.approved = [i for i in t.approved if i in ids]
    write(t)
    out = [f"{t.id} → {', '.join(ids)}" + (f"\n  the user's part: {part}" + (f" ({', '.join(t.behind)} wait{'s' if len(t.behind) == 1 else ''} for it)" if t.behind else "") if part else "")]
    fs = sorted({i.rpartition("/")[0] for i in ids if i not in t.approved})
    return "\n".join(out + [f"  show the user the plan of '{f}'; their yes to it covers this" for f in fs])


def add(loom, api, a) -> str:
    text = one_line(loom.clean(a.add))
    if not text:
        raise api.LoomError("say what is to be done: weave tasks add \"TEXT\"")
    by = "you" if a.asked or is_person() else "agent"
    loom.ensure_gitignore()                  # before the first file is there
    have = tasks(loom)
    t = Task(free_path(loom, have), text, a.owner or "you", by, api.iso())
    write(t)
    return f"{t.id} added for {WHO[t.owner]}" + (", marked as added by an agent" if by == "agent" else "") + f": {text}"


def set_in_git(loom, api, on: bool) -> str:
    p = loom.orch / "config.toml"
    with loom.lock():
        workspace.put(p, api.toml_set(T.read(p), "tasks", "in_git", f"in_git = {str(on).lower()}  {api.LOOM_MARK} your choice"))
        loom.forget_config()
        if in_git(loom) != on:
            raise api.LoomError(f"{p} has a line of your own for [tasks] in_git; change it there")
        loom.ensure_gitignore()
        tracked = workspace._git(loom.root, "ls-files", "--", f".orchestrator/{FOLDER}").stdout.strip()
    if on:
        return "the tasks you and agents add are no longer kept out of git: whoever can read this repo reads them once you commit .orchestrator/" \
            + (". This repo's whole record is kept out of git, so that comes first" if loom.private else "")
    return "added tasks stay out of git" + (f". Git still has some from before: `git rm -r --cached .orchestrator/{FOLDER}` takes them out of the next commit, not out of the history" if tracked else "")


def command(loom, a, api) -> None:
    """`weave tasks`: the Task list, and the changes to the tasks that were added to it."""
    loom.require_role("orchestrator")
    loom.require_warped()
    does = [k for k in ("add", "done", "drop", "keep", "tickets", "plan", "merged", "in_git") if getattr(a, k) not in (None, False)]
    if len(does) > 1:
        raise api.LoomError("one at a time: " + ", ".join(f"--{k.replace('_', '-')}" for k in does))
    what = does[0] if does else ""
    if what in ("done", "drop", "keep", "tickets") and not a.id:
        raise api.LoomError("name the task: weave tasks " + {"tickets": "T1 --tickets ID...", "keep": "keep T1 WHY"}.get(what, f"{what} T1"))
    if (a.owner or a.asked) and what != "add" or (a.yours is not None or a.behind is not None) and what != "tickets":
        raise api.LoomError("--for and --asked go with `weave tasks add`; --yours and --behind go with --tickets")
    if what in ("done", "drop"):
        for_you(loom, api, what, a.id)
    if what == "in_git":
        for_you(loom, api, "in-git", a.in_git)
        print(set_in_git(loom, api, a.in_git == "on"))
    elif what == "merged":
        for_you(loom, api, "merged", a.merged)
        if a.merged not in {m["feature"] for m in unmerged(loom, tickets_of(loom))}:
            raise api.LoomError(f"'{a.merged}' isn't waiting to be merged here")
        with loom.lock():
            loom.event("merged", None, feature=a.merged, said="the user")
        print(f"'{a.merged}' is merged, on your word")
    elif what == "add":
        with changing(loom):
            print(add(loom, api, a))
    elif what == "plan":
        return print("\n".join(plan_lines(loom)))
    elif what:
        with changing(loom):
            print(change(loom, api, a))
    else:
        return show(loom, api, a)
    with loom.lock():
        loom.rebuild(promote=False)


def plan_lines(loom) -> list[str]:
    new, kept = to_plan(loom)
    out = [f"{hubs.many(len(new), 'task')} to go through:", *(f"  {t.id} ({WHO[t.owner]}) {t.title}" for t in new)] if new else \
        ["every task of the user's, and every shared one, has been gone through"]
    if kept:
        out += ["left as they were, before:", *(f"  {t.id} ({WHO[t.owner]}) {t.title} · {t.kept}" for t in kept)]
    memo: dict = {}
    if own := [t for t in tasks(loom) if t.owner == "agent" and not t.closed and not now_of(loom, t, memo).live]:
        out += ["an agent's, and without a Ticket nothing starts on them:", *(f"  {t.id} {t.title}" for t in own)]
    return [loom.clean(x) for x in out]


def show(loom, api, a) -> None:
    mine = rows(loom, api)
    kids = lists(loom, api)
    if a.id:
        mine, kids = [r for r in mine if r["id"].lower() == a.id.lower()], []
        if not mine:
            t = find(loom, api, a.id)
            mine = [row("agent", "task", t.id, t.title, f"goes on as {', '.join(t.tickets)}", by=t.by)]
    if a.json:
        return print(json.dumps(loom.clean_obj({"tasks": mine, **({"repos": kids} if kids else {})}), indent=2))
    out = [f"Task list of {loom.root.name}: {counts(mine)}", *(lines(mine) or ["  nothing to do"])]
    for k in kids:
        out += ["", f"{k['name']}: {counts(k['tasks'])}", *(lines(k["tasks"]) or ["  nothing to do"])]
    out = AL.explained(out)
    if any(r["kind"] == "task" and r["owner"] != "agent" for r in mine):
        out += ["", "Only you close a task of yours, in a terminal of your own: " + system.there(loom.root, system.loom(loom.script, "tasks", "done", "T1"))]
    print("\n".join(loom.clean(x) for x in out))


# ---------------------------------------------------------------- records that change place

def rehome(todo: Path, home: dict[str, str]) -> None:
    """An older Hub's Tickets move into its repos' records (ADR-0035): its list names them there."""
    to = lambda i: f"{home[i]}:{i}" if home.get(i, workspace.HUB) != workspace.HUB else i  # noqa: E731
    for p in sorted(todo.glob("T*.md")) if todo.is_dir() else []:
        if FILE.fullmatch(p.name):
            t = read(p)
            t.tickets, t.approved, t.behind = ([to(i) for i in x] for x in (t.tickets, t.approved, t.behind))
            write(t)


def adopt(src: Path, loom) -> str:
    """A repo's own list joins the older Hub's that takes its record in. `settle` sees to numbers used twice."""
    got = [p for p in (src / FOLDER).iterdir() if FILE.fullmatch(p.name)] if (src / FOLDER).is_dir() else []
    loom.ensure_gitignore()
    for p in got:
        folder(loom).mkdir(exist_ok=True)
        T.write(folder(loom) / p.name, T.read(p))
    return f"Task list: {hubs.many(len(got), 'task')} added" if got else ""
