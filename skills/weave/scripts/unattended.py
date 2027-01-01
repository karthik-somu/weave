"""unattended: the record of an Unattended run (v0.29, ADR-0037, ADR-0038). Standard library only.

What it holds: which Tickets the Queue script may work on, the rules the user approved, which merged work is Provisional,
which Tickets are Parked with a question, and the one list the user comes back to. All of it is read from the events and
Tickets of the record, so a restart loses nothing. The Queue script itself is treadle.py. Functions that change the
record take `api`, the loom module.
"""
from __future__ import annotations

import contextlib
import json
import math
import re

import allowance as AL
import areas
import breaking
import hubs
import system
import textio as T
import workspace

# rule: (default, what it means). The Queue script makes sure of each one.
RULES = {
    "builds": (3, "build Sessions at once, all repos together"),
    "reserve": (0, "percent of every plan limit kept back for your own chats"),
    "margin_hours": (3, "hours before the latest useful start that saved work begins"),
    "min_free_gb": (10, "GB of free disk space below which nothing new starts"),
    "pull_requests": (True, "one pull request per Ticket where the repo is on GitHub"),
    "clean_test_data": (True, "delete the Docker volumes and images its own test stacks made, once a Ticket is merged"),
}
KINDS = ("code", "infra", "data", "doc", "review")
ALWAYS = ("only the Tickets in the Queue, as you approved them; one that changes since then leaves it",
          f"a new Session for each build and each review, on another agent ({AL.PLAIN['agent']}) or model for the review where one can take it",
          "one Change at a time in a repo; within it, a second build only when its files, test stack and outside services provably don't overlap",
          "test suites run one after the other, by the Queue script",
          "nothing beyond the subscriptions, unless you gave the run an amount: then no more than that, and only once they are used up",
          "nothing waiting for your review reaches the base branch",
          "a Ticket marked **Hold:**, and every Ticket behind it, isn't started")
TOLD = ("no effect outside the repo: no deploying, no messages, no spending, no change to live data",
        "a choice that is easy to undo takes a default and is listed; any other question stops the Ticket",
        "a denied permission is reported, not worked around",
        "a change of scope is asked for, not made")
PARKED = re.compile(r"^Parked \((?P<kind>[a-z]+)\): (?P<text>.*?)(?: \(was (?P<was>[A-Z_]+)\))?$", re.S)
ASKS = re.compile(r"^\W*(QUESTION|PERMISSION|SCOPE)\W*:\s*(.+)$", re.M)
KIND = {"QUESTION": "question", "PERMISSION": "permission", "SCOPE": "scope"}
FINAL = ("INTEGRATED", "CANCELLED")
RETURNS = 3          # failed merges in a row before a Ticket is Parked
DEFAULTS = "Defaults chosen for you"


# ---------------------------------------------------------------- the run

def said(snag: str) -> str:
    """A Ticket's `Snag` as a person reads it. The field itself stays as it is: older versions read it."""
    m = PARKED.match(snag)
    return f"waiting for your answer ({m['kind']}): {m['text']}" if m else snag


def state(loom) -> dict | None:
    """The latest Unattended run of this project; `over` says why it ended, '' while it goes on."""
    p = loom.top.orch / "events.jsonl"
    try:
        st = p.stat()
    except OSError:
        return None
    key = (st.st_mtime_ns, st.st_size)
    if getattr(loom.top, "_run", (None,))[0] == key:
        return loom.top._run[1]
    run = None
    for e in loom.top.events()[0] if '"queue-start"' in T.read(p, "replace") else []:
        ev, d = e.get("ev"), e.get("data") or {}
        if ev == "queue-start":
            run = {**d, "rules": {**defaults(), **(d.get("rules") or {})}, "tickets": dict(d.get("tickets") or {}), "at": e["ts"], "over": "", "ended": ""}
        elif not run or run["over"]:
            continue
        elif ev == "queue-rule":
            run["rules"][d["key"]] = d["value"]
        elif ev == "queue-add":
            run["tickets"].update(d.get("tickets") or {})
        elif ev == "queue-end":
            run["over"], run["ended"] = d.get("reason") or "ended", e["ts"]
    loom.top._run = (key, run)
    return run


def active(loom) -> dict | None:
    r = state(loom)
    return r if r and not r["over"] else None


def covers(loom, t) -> bool:
    """This Ticket is in the Queue of a run that goes on, and is what the user said yes to."""
    r = active(loom)
    return bool(r) and r["tickets"].get(loom.mark(t.id)) == t.scope


def defaults() -> dict:
    return {k: v for k, (v, _) in RULES.items()} | {"prefer": {}}


def configured(loom) -> dict:
    """The rules as `[queue]` in config.toml has them now."""
    q = loom.top.cfg.get("queue")
    q = q if isinstance(q, dict) else {}
    out = defaults()
    for k in RULES:
        if k in q:
            out[k] = check(k, q[k])
    if isinstance(q.get("prefer"), dict):
        out["prefer"] = {k: check(f"prefer.{k}", v) for k, v in q["prefer"].items()}
    return out


def check(key: str, value):
    """A rule's value, or ValueError saying what it takes. Text from a command line is read as what the rule holds."""
    if key.startswith("prefer."):
        if key[7:] not in KINDS:
            raise ValueError(f"{key}: the kinds of work are {', '.join(KINDS)}")
        value = [x.strip() for x in value.split(",") if x.strip()] if isinstance(value, str) else value
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise ValueError(f"{key} takes a list of agents, first choice first")
        return value
    if key not in RULES:
        raise ValueError(f"no rule '{key}'; the rules are {', '.join(RULES)}, and prefer.<{'|'.join(KINDS)}>")
    if isinstance(RULES[key][0], bool):
        word = str(value).lower()
        if word not in ("true", "false", "on", "off", "yes", "no"):
            raise ValueError(f"{key} is on or off")
        return word in ("true", "on", "yes")
    try:
        n = float(value)
        if not math.isfinite(n):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError(f"{key} takes a number") from None
    if n < 0 or (key == "reserve" and n > 100) or (key == "builds" and (n < 1 or n != int(n))):
        raise ValueError(f"{key}: {value} makes no sense")
    return int(n) if n == int(n) else n


def shown(v) -> str:
    return ("on" if v else "off") if isinstance(v, bool) else " then ".join(v) or "loom's choice" if isinstance(v, list) else f"{v:g}"


def rule_lines(rules: dict) -> list[str]:
    out = ["Enforced (the Queue script makes sure of it):"]
    out += [f"  {k} = {shown(rules[k])}: {what}" for k, (_, what) in RULES.items()]
    out += [f"  prefer.{k} = {shown(v)}: which subscription takes that work first" for k, v in (rules.get("prefer") or {}).items()]
    out += [f"  {x}" for x in ALWAYS]
    return out + ["Told (in every brief; a Session could still miss it):"] + [f"  {x}" for x in TOLD]


# ---------------------------------------------------------------- what rests on what

def behind(tix: dict, ids: set[str]) -> set[str]:
    """Every Ticket that depends on one of these, at any distance. Works on Tickets and on snapshot dicts."""
    deps = {i: set(t["deps"] if isinstance(t, dict) else t.deps) for i, t in tix.items()}
    out, more = set(), set(ids)
    while more:
        more = {i for i, d in deps.items() if d & more} - out - ids
        out |= more
    return out


def before(tix: dict, tid: str) -> set[str]:
    """Every Ticket this one rests on, at any distance."""
    out, more = set(), {tid}
    while more:
        more = {d for i in more if i in tix for d in (tix[i]["deps"] if isinstance(tix[i], dict) else tix[i].deps)} - out
        out |= more
    return out


def fixing(tix: dict) -> set[str]:
    """Rejected Tickets whose fix isn't in yet: what builds on one waits."""
    return {t["fixes"] for t in tix.values() if t.get("fixes") and t["state"] not in FINAL}


# ---------------------------------------------------------------- Parked Tickets

def park(loom, t, kind: str, text: str) -> None:
    """Set a Ticket aside with what it needs from the user. Call under the lock."""
    text = " ".join(loom.clean(text).split())[:600]
    t.set_field("Snag", f"Parked ({kind}): {text} (was {t.state})")
    loom.move(t, "BLOCKED", f"parked: {kind}")      # news.py reads this word


def returned(loom, t, why: str) -> None:
    """Merging sent it back. What is built next is new work, so it gets its own checks and review; an Orchestrator would see to
    that, here the round does. A Ticket that keeps coming back is Parked."""
    p = loom.round_path(t)
    if p.exists():
        n = len(list(p.parent.glob(f"{p.stem}-returned-*.json"))) + 1
        p.rename(p.with_name(f"{p.stem}-returned-{n}.json"))
    loom.event("returned", t.id, why=why)
    times = 0
    for e in loom.events()[0]:
        if e.get("ticket") == t.id:
            blocked = e.get("ev") == "transition" and (e.get("data") or {}).get("frm") == "BLOCKED"
            times = 0 if blocked else times + (e.get("ev") == "returned")
    if times >= RETURNS:
        park(loom, t, "merge", f"merging it failed {times} times; the last: {why}")


def parked(t) -> tuple[str, str] | None:
    m = PARKED.match(t.get("snag") or "")
    return (m["kind"], m["text"]) if m else None


def asked(text: str) -> tuple[str, str] | None:
    """(kind, what) when a NOT DONE note asks the user something."""
    m = ASKS.search(text)
    return (KIND[m[1]], m[2].strip()) if m else None


def defaults_taken(text: str) -> list[str]:
    m = re.search(r"^##\s*Defaults taken[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
    return [x for l in (m[1] if m else "").splitlines() if (x := re.sub(r"^\s*[-*]\s+", "", l).strip()) and x.lower().rstrip(".") != "none"]


def answer(loom, api, t, text: str) -> None:
    """The user's answer to a Parked Ticket: it goes into its next brief as a Checkpoint, and the Ticket goes on."""
    if t.state != "BLOCKED" or not (p := parked(t)):
        raise api.LoomError(f"{t.id} isn't waiting for your answer to a question")
    if not text.strip():
        raise api.LoomError("the answer is empty")
    was = next(iter(reversed(loom.records("checkpoints", t))), None)
    body = f"## The user's answer\n\nAsked: {p[1]}\n\n{text.strip()}\n"
    if was:
        body += f"\n## The Checkpoint before it\n\n{T.read(was)}"
    api.write_record(loom, "checkpoints", t, "Checkpoint", body)
    prior = PARKED.match(t.get("snag"))["was"] or "PAUSED"
    t.set_field("Snag", None)
    # work that never started has nothing to pause; whoever held a started one is gone
    loom.move(t, "PAUSED" if prior == "IN_PROGRESS" else prior, "the user answered")
    if (r := active(loom)) and loom.mark(t.id) in r["tickets"]:   # also when the answer changed its scope: it is their yes
        queue(loom, [t])


def queue(loom, tickets: list) -> None:
    loom.top.event("queue-add", None, tickets={loom.mark(t.id): t.scope for t in tickets})


# ---------------------------------------------------------------- Provisional work

def settle(loom, api, t, rnd: dict | None = None) -> None:
    """Write down what a Ticket still owes the user, or take the mark away when nothing is left. Call under the lock."""
    owes = api.owed(loom, t, loom.round(t) if rnd is None else rnd)
    if owes != t.get("provisional"):
        t.set_field("Provisional", owes or None)
        loom.event("provisional", t.id, owes=owes)


def accept(loom, api, t, note: str, by: str) -> str:
    rnd = loom.round(t)
    rnd["human"] = {"verdict": "pass", "by": by, "at": api.iso(), "notes": note}
    loom.save_round(t, rnd)
    loom.event("inspect-human", t.id, verdict="pass")
    left = [i for i in re.findall(r"[A-Z][A-Z0-9]*-\d+", t.get("provisional")) if i in {w["id"] for w in api.waiting(loom)}]
    t.set_field("Provisional", f"your answer on {', '.join(left)}" if left else None)
    loom.event("provisional", t.id, owes=t.get("provisional"))
    return f"{t.id}: accepted" + (f"; its Decisions still wait: weave review decisions --accept {' '.join(left)} (or --leave)" if left else "")


def decided(loom, api) -> list[str]:
    """After Decisions were answered: Tickets that owed only those are no longer Provisional."""
    still, out = {w["id"] for w in api.waiting(loom)}, []
    for t in loom.tickets().values():
        owes = t.get("provisional")
        ids = re.findall(r"[A-Z][A-Z0-9]*-\d+", owes)
        if not ids or t.state not in ("VERIFIED", "INTEGRATED"):
            continue
        parts = [p for p in owes.split("; ") if not p.startswith("your answer on ")]
        if left := [i for i in ids if i in still]:
            parts.append(f"your answer on {', '.join(left)}")
        if (new := "; ".join(parts)) != owes:
            t.set_field("Provisional", new or None)
            loom.event("provisional", t.id, owes=new)
            out.append(f"{t.id}: " + (f"still waiting for your review: {new}" if new else "no longer waiting for your review"))
    return AL.explained(out)


DROP = {"state", "attempts", "tests by", "planned with", "provisional", "rejected", "snag", "last try", "source", "fixes", "machine", "hold"}


def fix_text(api, t, num: int, note: str) -> str:
    """A fix Ticket: the rejected one again, with what the user said as its first criterion."""
    short = " ".join(note.split())
    short = short if len(short) <= 160 else short[:157] + "…"
    tag = "doc: " if t.types == ["doc"] else ""
    out, contract, first = [], False, True
    for line in t.text.splitlines():
        m = api.FIELD_RE.match(line)
        key = m["k"].strip().lower() if m else ""
        if api.TITLE_RE.match(line):
            out += [f"# {num:02d}: Fix: {t.title}", "", f"**Fixes:** {t.id}"]
            continue
        if key in DROP:
            continue
        if key == "blocked by":
            line = "**Blocked by:** None (can start immediately)"
        if line.startswith("## "):
            contract = line.strip().lower() == "## test contract"
            out.append(line)
            if contract:
                out += ["", f"- {tag}what the user rejected is fixed: {short}"]
            continue
        if api.CRITERION_RE.match(line):
            if first:
                out.append(f"- [ ] What the user rejected is fixed: {short}")
                first = False
            line = re.sub(r"\[[xX]\]", "[ ]", line, count=1)
        elif contract and re.match(r"\s*[-*]\s+\S", line) and "(existing)" not in line:
            line = line.rstrip() + " (existing)"
        out.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).rstrip()
    return text + f"\n\n## What the user rejected in {t.id}\n\n{note.strip()}\n"


def reject(loom, api, t, note: str) -> object:
    """A merged Provisional Ticket the user rejects is fixed forward: it stays INTEGRATED, and a fix Ticket goes first."""
    nums = [int(x.num) for x in loom.tickets(t.feature).values()]
    n = max(nums) + 1
    p = loom.orch / "features" / t.feature / "issues" / f"{n:02d}-fix-{t.num}.md"
    workspace.put(p, loom.clean(fix_text(api, t, n, note)))
    fix = api.Ticket(p, t.feature)
    fix.set_field("State", "PLANNED")
    fix.set_field("Planned with", f"loom {api.LOOM_VERSION}")
    fix.set_field("Attempts", "0")
    rnd = loom.round(t)
    rnd["human"] = {"verdict": "fail", "by": loom.agent, "at": api.iso(), "notes": note}
    loom.save_round(t, rnd)
    loom.event("inspect-human", t.id, verdict="fail")
    t.set_field("Provisional", None)
    t.set_field("Rejected", f"fixed by {fix.id}")
    loom.event("rejected", t.id, fix=fix.id)
    # the rejection is the user's yes to its fix
    loom.event("approve", None, feature=t.feature, by="the user, by rejecting " + t.id, **({"changes": [t.change]} if t.change != t.feature else {}), **({"tickets": [fix.id], "scope": {fix.id: fix.scope}} if loom.name else {}))
    loom.move(fix, "READY", f"the user rejected {t.id}")
    if active(loom):
        queue(loom, [fix])
    return fix


def recheck(loom, t) -> list[str]:
    """For a fix Ticket: the Verify commands of the merged Tickets that rest on what it fixes."""
    old = t.get("fixes").strip("` ")
    if not old:
        return []
    tix = loom.tickets()
    r = loom.repo_of(t)
    ids = sorted(i for i in behind(tix, {old}) if tix[i].state == "INTEGRATED" and loom.repo_of(tix[i]) == r)
    return list(dict.fromkeys(c for i in ids for c in tix[i].verify))


def undo(loom, api, t, note: str) -> list[str]:
    """The user rejects the whole approach: the Feature branch is built again without this Ticket and what rests on it, by
    replaying the other merges. Everything is tried apart from the branch first, so a failure changes nothing."""
    tix = {i: x for i, x in loom.tickets().items() if x.feature != t.feature or x.change == t.change}     # its Feature's other Changes stay
    repo = loom.repo_of(t)
    gone = {t.id} | behind(tix, {t.id})
    gone |= {i for i, x in tix.items() if x.get("fixes").strip("` ") in gone}
    gone = {i for i in gone if tix[i].state != "CANCELLED"}
    if other := sorted(i for i in gone if tix[i].change != t.change or loom.repo_of(tix[i]) != repo):
        raise api.LoomError(f"{', '.join(other)} rest{'s' if len(other) == 1 else ''} on {t.id} from another Feature or repo; "
                            f"cancel {'it' if len(other) == 1 else 'them'} first (`weave review cancel <ID> --reason …`)")
    if live := [i for i, x in tix.items() if x.change == t.change and x.state == "IN_PROGRESS"]:
        raise api.LoomError(f"a Session works on {', '.join(live)}; wait for it to end, then run this again")
    git, run = api.git, api.run
    fb, base = loom.feature_branch(t.change), loom.base_of(repo)
    old = git(repo.path, "rev-parse", fb)
    iw = loom.integration_worktree(t.change, repo)
    if iw.exists() and git(iw, "status", "--porcelain", check=False):
        raise api.LoomError(f"{iw} has uncommitted changes; nothing was undone")
    start = git(repo.path, "merge-base", base, fb)
    # from the first integrated Ticket's parent: what the branch began with stays as it is
    line = git(repo.path, "log", "--first-parent", "--reverse", "--format=%H %P%x09%s", f"{start}..{fb}").splitlines()
    todo = []
    for x in line:
        head, _, subject = x.partition("\t")
        sha, *parents = head.split()
        m = re.match(r"weave: integrate (\S+)", subject)
        todo.append((sha, parents, subject, bool(m) and m[1] in gone))
    if not any(cut for *_, cut in todo):
        raise api.LoomError(f"no merge of {t.id} on {fb}; nothing was undone")
    tmp = loom.wt_root(repo) / f"{t.change}--undo"
    loom.drop_worktree(tmp, repo)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    first = next(i for i, x in enumerate(todo) if x[3])
    git(repo.path, "worktree", "add", "--detach", str(tmp), todo[first][1][0])
    moved: dict[str, str] = {}
    try:
        for sha, parents, subject, cut in todo[first:]:
            if cut:
                continue
            r = run(["git", "cherry-pick", "--allow-empty", "--keep-redundant-commits", *(["-m", "1"] if len(parents) > 1 else []), sha], tmp, False)
            if r.returncode != 0:
                raise api.LoomError(f"{subject.removeprefix('weave: ')} doesn't fit without {t.id}, so nothing was undone:\n{api.tail(r.stdout + r.stderr, 8)}")
        if areas.has_any(tmp) and (wrote := areas.write(tmp, areas.load(loom.root))):
            api.commit_in(tmp, wrote, f"weave: refresh indexes without {t.id}")
        new = git(tmp, "rev-parse", "HEAD")
        keep = [x for x in tix.values() if x.id not in gone and x.state == "INTEGRATED" and x.change == t.change and loom.repo_of(x) == repo]
        loom.setup_worktree(tmp, repo)
        repo_suite = loom.suite_of(repo)
        turn = loom.suite_turn(repo, t.id, on=bool(repo_suite))
        with turn:
            for cmd in repo_suite or list(dict.fromkeys(c for x in keep for c in x.verify)):
                rc, out, _ = loom.sh(cmd, tmp, repo)
                if rc != 0:
                    raise api.LoomError(f"without {t.id} the suite fails on `{cmd}`, so nothing was undone:\n{out}")
        for x in tix.values():     # an unfinished branch that already holds the removed work would bring it back
            b = loom.ticket_branch(x)
            if x.id in gone or x.state in FINAL or x.change != t.change or not loom.branch_exists(b, repo) or \
                    run(["git", "merge-base", "--is-ancestor", todo[first][0], b], repo.path, False).returncode != 0:
                continue
            if (wt := loom.ticket_worktree(x)).exists() and git(wt, "status", "--porcelain", check=False):
                raise api.LoomError(f"{x.id} has uncommitted work in {wt}; nothing was undone")
            git(tmp, "checkout", "--detach", b)
            r = run(["git", "rebase", "--onto", new, git(repo.path, "merge-base", fb, b)], tmp, False)
            if r.returncode != 0:
                run(["git", "rebase", "--abort"], tmp, False)
                raise api.LoomError(f"{x.id}'s unfinished work doesn't fit without {t.id}, so nothing was undone")
            moved[x.id] = git(tmp, "rev-parse", "HEAD")
    finally:
        loom.stack_down(tmp, repo, t.id)
        loom.drop_worktree(tmp, repo)

    def point(branch: str, wt, to: str) -> None:
        if wt.exists():
            git(wt, "reset", "--hard", to)
        else:
            git(repo.path, "branch", "-f", branch, to)
    backup = f"refs/weave/undone/{t.feature}-{t.num}-{api.stamp()}"
    git(repo.path, "update-ref", backup, old)
    point(fb, iw, new)
    for i, to in moved.items():
        point(loom.ticket_branch(tix[i]), loom.ticket_worktree(tix[i]), to)
    for i in sorted(gone):
        x = tix[i]
        frm = x.state
        x.set_field("Provisional", None)
        x.set_field("Rejected", f"taken out with {t.id}" if i != t.id else "taken out")
        x.set_field("State", "CANCELLED")     # INTEGRATED is final for `move`; this is the one step back, with its own event
        loom.event("transition", i, frm=frm, to="CANCELLED", reason=f"the user rejected {t.id}'s approach")
        with contextlib.suppress(FileNotFoundError):
            loom.claim_path(i).unlink()
    loom.event("undone", t.id, tickets=sorted(gone), was=old, now=new, backup=backup, note=note)
    return [f"{fb} was built again without {', '.join(sorted(gone))}; the suite passes",
            f"the branch as it was: {backup} ({old[:9]})"] + \
        ([f"moved onto the new branch: {', '.join(sorted(moved))}"] if moved else [])


# ---------------------------------------------------------------- the stops, before a run

OUTSIDE = re.compile(r"\b(deploy\w*|releas(?:e|ing)|publish\w*|go(?:es)? live|send(?:s|ing)? (?:an? )?(?:e-?mails?|messages?|sms)|purchase|pay(?:s|ing)? (?:for|the)|production (?:data|database|server)|live data)\b", re.I)
ACCESS = re.compile(r"\b(api keys?|credentials?|oauth|tokens?|secrets?|sign[- ]in to|log ?in to|(?:create|set up|register) an? account)\b", re.I)


def held(t, loom) -> str:
    """Why a Ticket can't be in the Queue at all, or ''."""
    if h := t.get("hold"):
        return h
    far = [m for m in loom.machines.values() if m.helper]        # other computers take part in a run only through a Helper (ADR-0043)
    pc = system.WINDOWS or any(m.windows for m in far)
    if need := [x for x in t.needs if x in ("computer-use", "you-look") or (x == "windows" and not pc)]:
        return f"it needs {', '.join(need)}"
    if (pin := t.get("machine").strip("` ")) and pin not in ("main", *(m.name for m in far)):
        return f"it is pinned to {pin}, which has no Helper, and a run reaches another computer only through one"
    return ""


def stops(loom, api, feature: str) -> list[str]:
    """Where a run of this Feature could need the user, the most blocking first."""
    tix = {i: t for i, t in loom.tickets(feature).items() if t.state not in FINAL}
    st = areas.load(loom.root)
    rows, waits, out_of = [], set(), set()
    for i, t in tix.items():
        n = len(behind(tix, {i}))
        why = []
        if t.risk == "high" and loom.gate("human_review_high_risk"):
            why.append("your review (Risk: high)")
        if who := loom.sign_off(t):
            why.append(f"sign-off by {who}")
        area = next((a for a in st.areas if a.code == api.area_now(loom, t, st)), None) if st else None
        if area and area.kind in ("product", "study"):
            why.append(f"your answer on any Decision it proposes in {area.code}")
        if why:
            waits.add(i)
        if h := held(t, loom):
            out_of.add(i)
            why.append(f"kept out of a run: {h}")
        text = " ".join([t.title, *(c["text"] for c in t.criteria)])
        if (m := OUTSIDE.search(text)) and not t.get("hold"):
            why.append(f"“{m[0]}” may be an effect outside the repo: settle it, or add **Hold:** <why>")
        if m := ACCESS.search(text):
            why.append(f"“{m[0]}”: is what it needs in place?")
        if why:
            rows.append((-n, i, f"{i} {t.title}: {'; '.join(why)} · {n} Ticket{'' if n == 1 else 's'} behind it"))
    out_of |= behind(tix, out_of) & set(tix)
    free = len(tix) - len((waits | behind(tix, waits) | out_of) & set(tix))
    return [r[2] for r in sorted(rows)] + AL.explained(         # not the rows: a Ticket's title is in them
        [f"{free} of {len(tix)} Tickets can finish without you; in an autorun {len(tix) - len(out_of)} can, "
         "with your reviews afterwards",
         "Also ask: does any criterion read two ways, and is paid usage off in each subscription's settings?"])


# ---------------------------------------------------------------- coming back

def returns(loom) -> list[tuple[str, list[str]]]:
    """What waits for the user, by kind: (heading, lines). Empty for a project that never ran unattended."""
    run = state(loom)
    since = run["at"] if run else ""
    review, ask, denied, took, holds, prs, faults = [], [], [], [], [], {}, []
    for rec in loom.every_record():
        tix = rec.tickets()
        name = rec.mark
        faults += [f"{f'{rec.name} ' if rec.name else ''}{x['id']} {x['title']} (found while reviewing {name(x['ticket'])}) → weave review found {x['id']}" for x in breaking.suggestions(rec)]
        for i, t in tix.items():
            if (owes := t.get("provisional")) and t.state in ("VERIFIED", "INTEGRATED"):
                n = len(behind(tix, {i}))
                do = f"weave review accept {i}, or weave review reject {i} --note F" if "review" in owes or "sign-off" in owes else "weave review decisions --accept <id>… or --leave <id>…"
                review.append((-n, i, f"{name(i)} {t.title}: {owes} · {n} Ticket{' rests' if n == 1 else 's rest'} on it · {rec.feature_branch(t.change)} → {do}"))
            if t.state == "BLOCKED" and (p := parked(t)):
                (denied if p[0] == "permission" else ask).append(f"{name(i)} {t.title} ({p[0]}): {p[1]}" + ("" if p[0] == "away" else f" → weave review answer {i} F"))
            if run and not run["over"] and name(i) in run["tickets"] and t.state not in FINAL and run["tickets"][name(i)] != t.scope:
                holds.append(f"{name(i)} {t.title}: it changed since your yes, so the Queue leaves it")
        for e in rec.events()[0] if run else []:
            if e.get("ev") == "defaults-taken" and e["ts"] >= since:
                took += [f"{name(e['ticket'])}: {x}" for x in (e.get("data") or {}).get("items") or []]
            d = e.get("data") or {}
            if e.get("ev") == "pull" and d["base"] == rec.base_of(rec.repo_named(d["repo"]) if rec.ws and not rec.split else None):
                prs[d["url"]] = (rec, d, "")
            elif e.get("ev") == "base-held" and d["url"] in prs:
                prs[d["url"]] = (*prs[d["url"]][:2], d["why"])
            elif e.get("ev") == "base-merged":
                prs.pop(d["url"], None)
    merge = [f"{url}" + (f": {why}" if why else "") for url, (rec, d, why) in prs.items()
             if hubs.merged(rec.repo_named(d["repo"]).path if rec.ws and not rec.split else rec.root, d["branch"], d["base"])[0] not in ("here", "remote")]
    out = [("Waiting for your review (the most blocking first)", [r[2] for r in sorted(review)]), ("Waiting for your answer", ask),
           ("Permissions that were denied", denied), ("Finished Features to merge", merge),
           ("Suggested Tickets (nothing is built until you say yes)", faults), ("Kept out of the Queue", holds), (DEFAULTS, took)]
    return [(h, xs) for h, xs in out if xs]


def waiting(loom) -> int:
    """How many things wait for an answer. A default chosen for the user is only to read."""
    return sum(len(xs) for h, xs in returns(loom) if h != DEFAULTS)


def return_lines(loom) -> list[str]:
    got = returns(loom)
    run = state(loom)
    if not got and not run:
        return []
    out = []
    if run:
        n = done = 0
        for rec in loom.every_record():
            for i, t in rec.tickets().items():
                if rec.mark(i) in run["tickets"]:
                    n, done = n + 1, done + (t.state == "INTEGRATED")
        out.append(f"autorun {'over: ' + run['over'] if run['over'] else 'going on'} · {done} of {n} Tickets merged into their Feature branch")
    for h, xs in got:
        out += [f"{h}:"] + [f"- {x}" for x in xs]
    if not got:
        out.append("Nothing waits for you.")
    return AL.explained(out)


# ---------------------------------------------------------------- what a brief says in a run

def brief_lines(loom, t, reference) -> list[str]:
    return [f"- Unattended run: nobody can answer you. Read {reference / 'unattended.md'}; it wins over your Instructions where they differ."] if covers(loom, t) else []


def picture_paths(t) -> list[str]:
    return [x.strip().strip("`") for x in t.get("pictures").split(",") if x.strip().strip("`")]


def quote(root, script, *args: str) -> str:
    return system.there(root, system.loom(script, *args))


def last_result(log_text: str) -> dict:
    """The final `result` message of a `claude -p --output-format stream-json` log, else {}."""
    for line in reversed(log_text.splitlines()):
        if line.startswith("{") and '"result"' in line:
            with contextlib.suppress(ValueError):
                d = json.loads(line)
                if isinstance(d, dict) and d.get("type") == "result":
                    return d
    return {}
