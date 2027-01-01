"""lend: one Change is built in a Test copy, and comes back (v0.33, ADR-0047). Standard library only.

The Live copy lends a Change to a Test copy without secrets. That copy may plan, approve and build this Change and nothing else, also
while the Live copy's computer is off. The Live copy leaves it alone, and keeps the files free that it may touch. Only the Live copy
reaches out: at a look it fetches what is done and stores it, and on the user's word it joins and tests it. So nothing here waits for the other.

  copies.json, the copy's row    loan {id, change, feature, mark, record, at, areas, since, got: {at, done, all, states, wants, also}}
                                 past [{id, change, heads}]: loans that are over, to know late work by
  copy.json, in the Test copy    loan: the same without `got`
  refs/weave/lent/<id>/…         the branches as last received
  .orchestrator/moves/loan-<id>/ the Feature's files and history as last received
"""
from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import re
import time
import uuid
from pathlib import Path

import changes as CH
import copies as C
import draft
import shown
import spool as S
import spool_far as F
import switch as W
import system
import textio as T
import unattended as U
from spool import SpoolError, names, say

REFS = "refs/weave/lent/"
ON_YES = "Nothing has started. On the user's yes:"          # before the second run that a start names
LOOK = 600                      # seconds between two looks that nobody asked for
NOT_BEGUN = ("", "PLANNED", "READY", "INTEGRATED", "CANCELLED")
# what a Test copy may run for the Change it was lent
WORK = {"lend", "thread", "motif", "shuttle", "collect", "pick", "knot", "splice", "inspect", "darn", "bind", "snag", "cut", "ply", "creel", "weft", "rethread",
        "tie", "skein", "watch", "treadle", "host", "wait", "checklist", "draft", "unravel", "limits"}
WORDS = {"cmd", "reason", "note", "title", "root", "to", "areas", "take", "back", "widen", "answer", "app", "copy"}          # arguments that name no Change


# ---------------------------------------------------------------- who has what

def held(loom) -> dict | None:
    """The loan of this Test copy."""
    return (C.test_copy(loom.top) or {}).get("loan")


def away(rec) -> dict[str, dict]:
    """In the Live copy: the Changes of this record that are lent, each with its copy's row."""
    top = rec.top
    if C.test_copy(top):
        return {}
    return {n["change"]: c for c in W.listed(top) if (n := c.get("loan")) and n["record"] == rec.name}


def inside(own: str, areas: list[str]) -> bool:
    own = draft.strip_dot_slash(own.strip())
    return any(own == a or fnmatch.fnmatchcase(own, a) for a in (draft.strip_dot_slash(x.strip()) for x in areas))


def outside(owns: list[str], areas: list[str]) -> list[str]:
    return [o for o in owns if not inside(o, areas)]


class Rules:
    """For changes.Turn: which Changes this copy may build."""

    def __init__(self, rec):
        self.api = CH._api(rec)
        n = held(rec)
        self.loan, self.other = n, bool(n) and n["record"] != rec.name
        self.lent = away(rec)

    def theirs(self, k: str) -> bool:
        """Another copy's, so it takes no turn here."""
        return k in self.lent or bool(self.loan) and (self.other or k != self.loan["change"])

    def why_not(self, k: str, owns: list[str]) -> str:
        if k in self.lent:
            return f"it is lent to {self.lent[k]['name']}"
        for c in self.lent.values():
            if self.api.owns_overlap(owns, c["loan"]["areas"]):
                return f"it touches files that are lent to {c['name']} with '{c['loan']['change']}'"
        if self.theirs(k):
            return "it wasn't lent to this copy"
        return ""

    def missing(self, owns: list[str]) -> str:
        """Why one Ticket of the lent Change waits, while the others go on."""
        if self.loan and (more := outside(owns, self.loan["areas"])):
            return f"{names(more)} wasn't lent to this copy. The Live copy adds it when the two next meet, if it is free there"
        return ""


def refuse(loom, a) -> None:
    """Before a command that works on a Change: is it this copy's?"""
    n, lent = held(loom), away(loom)
    if not n and not lent or a.cmd in ("lend", "spool") or C.only_shows(a):
        return
    if a.cmd == "treadle" and a.start and a.copy:               # the run is another copy's, and weave there checks the names
        return
    if n and a.cmd == "creel":
        raise SpoolError("the Task list is changed in the Live copy only, or the two would drift apart")
    if n and a.cmd not in WORK:
        raise SpoolError(f"this Test copy only builds '{n['mark']}', which was lent to it; `weave {C.name_of(a.cmd)}` works only in the Live copy")
    features = {CH.feature_of(k): c for k, c in lent.items()}
    for key, v in vars(a).items():
        for x in v if isinstance(v, list) else [v]:
            m = re.fullmatch(r"(?:([\w.-]+):)?([a-z0-9][a-z0-9-]*)(?:\.\d+|/\d+)?", x) if isinstance(x, str) and key not in WORDS else None
            if not m:
                continue
            if not m[1] and m[2] in features:
                raise SpoolError(f"'{m[2]}' is lent to {features[m[2]]['name']}, and this copy leaves it alone. `weave copies lend` shows how far it is; "
                                 f"`weave copies lend --back {features[m[2]]['name']}` brings it back")
            if n and (m[2] != n["feature"] or (m[1] or loom.name) != n["record"]) and (m[2] in loom.features() or a.cmd == "thread"):
                raise SpoolError(f"'{m[2]}' wasn't lent to this copy. Only '{n['mark']}' was")


# ---------------------------------------------------------------- lending

def taken(rec, but: str, owns_of_all: bool = True) -> dict[str, list[str]]:
    """{Change: files} that others here want: the open Changes, and what is lent."""
    lent = away(rec)
    out = {k: c["loan"]["areas"] for k, c in lent.items() if k != but}
    for k, ts in CH.groups(rec.tickets()).items():
        if k != but and k not in lent and (left := [o for t in ts if t.state not in CH.FINAL for o in t.owns]):
            out[k] = left
    return out


def clash(rec, k: str, areas: list[str]) -> list[str]:
    api = CH._api(rec)
    return [x for x, owns in taken(rec, k).items() if api.owns_overlap(areas, owns)]


def next_change(rec, feature: str) -> str:
    g = CH.groups(rec.tickets(feature))
    if left := [k for k, ts in g.items() if not CH.over(ts)]:
        raise SpoolError(f"'{left[0]}' has open Tickets. Lend that one: weave copies lend {left[0]} --to COPY")
    return CH.key(feature, max(map(CH.number, g), default=0) + 1)


def planned(rec, k: str) -> list[str]:
    """The files of a planned Change. Refuses one that is under way or waits for work that stays here."""
    tix = rec.tickets()
    ts = CH.groups(tix).get(k, [])
    if not ts or CH.over(ts):
        raise SpoolError(f"there is no open Change '{k}' here. For one that isn't planned yet: weave copies lend --idea NAME --areas COMPONENT,… --to COPY")
    if busy := [t.id for t in ts if t.state not in NOT_BEGUN or rec.claim_live(rec.claim(t.id))]:
        raise SpoolError(f"{names(busy)}: a Session works on it, or its work isn't merged yet. Finish or cancel that first")
    if waits := sorted({d for t in ts for d in t.deps if d in tix and tix[d].change != k and tix[d].state not in CH.FINAL}):
        raise SpoolError(f"'{k}' waits for {names(waits)}, which stays here. Build that first")
    if other := [x for x, xs in CH.groups(rec.tickets(CH.feature_of(k))).items() if x != k and not CH.over(xs)]:
        raise SpoolError(f"'{other[0]}' is open too, and builds on the same Feature. Finish or cancel it first")
    return list(dict.fromkeys(o for t in ts if t.state != "CANCELLED" for o in t.owns))


def areas_of(rec, text: str) -> list[str]:
    """Component names, or paths, separated by commas."""
    comps = {c["name"].lower(): c["paths"] for c in (draft.parse(T.read(rec.map_path))["components"] if rec.map_path.exists() else [])}
    out = []
    for x in filter(None, (x.strip() for x in text.split(","))):
        if x.lower() in comps:
            out += [draft.strip_dot_slash(p.strip()) for p in comps[x.lower()]]
        elif "/" in x or "." in x or "*" in x:
            out.append(draft.strip_dot_slash(x))
        else:
            raise SpoolError(f"the Weave map has no Component called {x}. It has: {names(sorted(comps), 30) or 'none yet'}")
    return list(dict.fromkeys(out))


def give(rec, a, api) -> None:
    top = rec.top
    e = W.entry(top, a.to)
    if e.get("loan"):
        raise SpoolError(f"{e['name']} has '{e['loan']['mark']}' already, and a Test copy is lent one Change at a time")
    if e.get("lost"):
        raise SpoolError(f"{e['name']} was the Live copy and hasn't been seen since. First: weave copies bring {e['name']}")
    if e.get("secrets") or e.get("history"):
        raise SpoolError(f"{e['name']} holds secrets, and a Change is lent only to a copy without. Make another: weave copies test --to COMPUTER:FOLDER --name NAME --go")
    if a.idea:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", a.idea):
            raise SpoolError("give the idea a short name of small letters, digits and -, as a Feature has")
        if not a.areas:
            raise SpoolError("name the Components it will touch, so that they are kept free here: --areas \"A, B\"")
        k, areas = next_change(rec, a.idea), areas_of(rec, a.areas)
    else:
        k = a.change
        if k in rec.features() and (left := [x for x, ts in CH.groups(rec.tickets(k)).items() if not CH.over(ts)]):
            k = left[0]
        areas = list(dict.fromkeys(planned(rec, k) + (areas_of(rec, a.areas) if a.areas else [])))
    if k in away(rec):
        raise SpoolError(f"'{k}' is lent to {away(rec)[k]['name']} already")
    if xs := clash(rec, k, areas):
        raise SpoolError(f"'{k}' and {names(xs)} want the same files, so they can't be built at the same time. Finish one first")
    loan = {"id": uuid.uuid4().hex[:12], "change": k, "feature": CH.feature_of(k), "mark": rec.mark(k), "record": rec.name, "areas": areas, "since": W.now(),
            "at": "" if rec is top else F.under(str(rec.root), str(top.root))}
    say(f"bringing {e['name']} up to date …")
    a.refresh, a.secrets, a.to = e["name"], False, ""
    W.refresh(top, a, api)
    e = W.entry(top, e["name"])
    run = U.active(top)
    ended = json.dumps({"ts": api.iso(), "ev": "queue-end", "ticket": None, "data": {"reason": "that run goes on in the Live copy"}}, sort_keys=True) if run else ""
    with contextlib.closing(W.reach(e)) as ssh:
        ssh.find()
        ssh.call("loan", folder=e["folder"], wts=e["wts"], copy=e["id"], was="", loan=loan, event=ended)
    W.keep(top, {**e, "loan": loan})
    with rec.lock():
        rec.event("lent", None, change=k, copy=e["name"], areas=areas, loan=loan["id"])
        rec.rebuild(promote=False)
    say(f"done: '{loan['mark']}' is lent to {e['name']}. In {e['folder']} there, open a Session and type "
        + (f"/weave to plan {a.idea}" if a.idea else "/weave-run") + ". This copy leaves it alone, and keeps these files free: " + names(areas, 12))


# ---------------------------------------------------------------- starting its run from here (v0.34)

def start_there(loom, a, version: str) -> None:
    """`weave autorun now --copy COPY`: weave there says what a run of the lent Change would do, and starts it with `--yes`. Its
    Sessions show in the app the user works in here, which is theirs to connect."""
    top = loom.top
    if C.test_copy(top):
        raise SpoolError("this is a Test copy, and only the Live copy starts a run in another one. For a run here, leave `--copy` out")
    e = W.entry(top, a.copy)
    if not (loan := e.get("loan")):
        raise SpoolError(f"nothing is lent to {e['name']}, so no run can start there. First: weave copies lend CHANGE --to {e['name']}")
    if bad := next((x for x in a.features if x.startswith("-")), ""):           # what follows `--`; there it could pass for the user's yes
        raise SpoolError(f"'{bad}' is no Feature or Change. An option goes before the names, without `--` in front")
    app = a.app or shown.started_from(loom.harness)
    if app not in (*shown.APPS, shown.BACKGROUND):
        raise SpoolError(f"weave doesn't know in which app you want to see the Sessions of {e['name']}. Name it: --in {', '.join(shown.APPS)}. "
                         f"Or, to see them in none: --in {shown.BACKGROUND}")
    # `=` keeps a value a value, whatever it starts with
    options = ["--in", app, *([f"--until={a.until}"] if a.until else []), *([f"--only={a.only}"] if a.only else []),
               *([f"--spend={a.spend:g}"] if a.spend is not None else []), *(f"--on={w}" for w in a.on)]
    with S.only_one(top), contextlib.closing(W.reach(e)) as ssh:
        ssh.find()
        got = ssh.call("autorun", folder=e["folder"], wts=e["wts"], copy=e["id"], loan=loan["id"], version=version, weave=W.same_weave(ssh, e, version, "loom.py"),
                       options=["--start", a.start, *options], features=a.features, yes=a.yes)
        if got["code"]:
            raise SpoolError(f"no run has started in {e['name']}. weave there says: {got['err'].strip().removeprefix('loom: ') or 'nothing'}")
        if a.yes:
            W.keep(top, {**e, "loan": {**loan, "app": app}})
    told, offered, _ = got["out"].partition(ON_YES)
    say(f"In {e['name']}, which builds '{loan['mark']}':\n" + "\n".join(f"  {x}" if x else "" for x in told.rstrip().splitlines()))
    if app != shown.BACKGROUND:
        say("\n" + ("That copy is on this computer, so the app here shows its Sessions." if e["to"] == S.HERE else
                    shown.connected(app, [e["name"], e["to"], got["name"]])))
    if not a.yes:
        say(f"\n{ON_YES} weave autorun {a.start} --copy {e['name']} {' '.join(map(system.quote, [*options, *a.features]))} --yes" if offered else
            f"\nNothing has started. What is named above is done in that copy first, in {e['folder']} on {W.place(e)}")


# ---------------------------------------------------------------- looking how far it is

def box(top, loan: dict) -> Path:
    return top.orch / "moves" / f"loan-{loan['id']}"


def fetch(top, ssh, e: dict) -> dict | None:
    """Take what the copy has done for the Change it holds, and store it. Returns the parcel, or None when it holds none."""
    tops = F.the_tops(str(top.root), e["wts"])
    tips = {F.slash(k): list({s for r, s in F.refs_of(F.at(tops, k)).items()}) for k in repos_of(top, e)}
    p = ssh.call("parcel", folder=e["folder"], wts=e["wts"], copy=e["id"], have=tips)
    if not p["loan"]:
        return None
    loan = p["loan"]
    new = box(top, loan).with_suffix(".new")
    system.rmtree(new, ignore_errors=True)
    new.mkdir(mode=0o700, parents=True)
    pre = f"0/{loan['at'] + '/' if loan['at'] else ''}.orchestrator/"
    packs = {name: key for key, name in p["pack"]}

    def sink(name, size, read):
        if name not in packs and not name.startswith(f"{pre}features/{loan['feature']}/") or ".." in name.split("/"):
            raise SpoolError(f"{e['name']} sent a file that wasn't asked for")
        out = new / (name.rpartition("/")[2] if name in packs else name[len(pre):])
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "wb") as fh:
            while size:
                if not (b := read(min(size, 1 << 20))):
                    raise EOFError
                fh.write(b)
                size -= len(b)
    if gone := ssh.pull([*packs, *p["files"]], sink, folder=e["folder"], wts=e["wts"]):
        raise SpoolError(f"{S.far_label(gone[0])} went away while it was read. Run this again")
    for key, heads in p["heads"].items():
        repo = F.at(tops, key)
        if f := next((n for n, k in packs.items() if k == key), ""):
            pack = str(new / f.rpartition("/")[2])
            sent = [x.split()[1] for x in F.git(repo, "bundle", "list-heads", pack).splitlines()]            # not a branch without a commit of its own
            F.git(repo, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", pack, *(f"+{r}:{ref(loan, r)}" for r in heads if r in sent))
        for r, s in heads.items():
            F.git(repo, "update-ref", ref(loan, r), s)
    T.write(new / "events.jsonl", "".join(x + "\n" for x in p["events"]))
    T.write(new / "parcel.json", json.dumps({k: p[k] for k in ("loan", "heads", "also")}))
    system.rmtree(box(top, loan), ignore_errors=True)
    os.replace(new, box(top, loan))
    return p


def repos_of(top, e: dict) -> list[str]:
    here = S.Here(top)
    here.look()
    return list(here.repos)


def ref(loan: dict, name: str) -> str:
    return f"{REFS}{loan['id']}/{name.removeprefix('refs/heads/')}"


def tickets_in(rec, loan: dict, folder: Path) -> list:
    """The Tickets of the lent Change, as last received."""
    api, d = CH._api(rec), folder / "features" / loan["feature"] / "issues"
    ts = [api.Ticket(p, loan["feature"]) for p in sorted(d.glob("*.md")) if api.FILE_RE.match(p.name)] if d.exists() else []
    return [t for t in ts if t.change == loan["change"]]


def record(top, loan: dict):
    return next((r for r in top.every_record() if r.name == loan["record"]), None) or top


def look(top, ssh, e: dict) -> dict:
    """See how far a copy is. Gives it a file it asks for when that is free here. Late work goes to a branch of its own."""
    ssh.find()
    W.tell(top, ssh, e)
    p = fetch(top, ssh, e)
    mine = e.get("loan")
    if p and (not mine or p["loan"]["id"] != mine["id"]):
        late(top, ssh, e, p)
        p = None
    if not mine:
        return e
    if not p:
        say(f"{e['name']} doesn't have the loan of '{mine['mark']}' any more. What was received last is stored here: weave copies lend --take {e['name']}")
        return e
    rec = record(top, mine)
    ts = [t for t in tickets_in(rec, mine, box(top, mine)) if t.state != "CANCELLED"]
    want = list(dict.fromkeys(o for t in ts for o in outside(t.owns, p["loan"]["areas"])))
    api, others = CH._api(rec), taken(rec, mine["change"])
    fine = [o for o in want if not any(api.owns_overlap([o], owns) for owns in others.values())]
    areas = [*p["loan"]["areas"], *fine]
    if fine:
        ssh.call("loan", folder=e["folder"], wts=e["wts"], copy=e["id"], was=mine["id"], loan={**p["loan"], "areas": areas})
        say(f"{e['name']} may now also touch {names(fine)}: free here, and '{mine['mark']}' needs it")
    got = {"at": W.now(), "looked": time.time(), "done": sum(t.state == "INTEGRATED" for t in ts), "all": len(ts), "states": {t.id: t.state for t in ts},
           "wants": [o for o in want if o not in fine], "also": p["also"]}
    e["loan"] = {**mine, "areas": areas, "got": got}
    W.keep(top, e)
    return e


def late(top, ssh, e: dict, p: dict) -> None:
    """Work on a Change that was taken back: every commit is kept, on branches of its own, and the loan there ends."""
    loan, tops, kept = p["loan"], F.the_tops(str(top.root), e["wts"]), []
    was = next((x["heads"] for x in e.get("past", []) if x["id"] == loan["id"]), {})
    for key, heads in p["heads"].items():
        for r, s in heads.items():
            if was.get(key, {}).get(r) != s:
                name = f"weave-saved/{e['name']}-{loan['id'][:6]}/{r.removeprefix('refs/heads/')}"
                F.git(F.at(tops, key), "update-ref", f"refs/heads/{name}", s)
                kept.append(name)
    ssh.call("loan", folder=e["folder"], wts=e["wts"], copy=e["id"], was=loan["id"], loan=None)
    forget(top, e, loan)
    if kept:
        say(f"{e['name']} went on with '{loan['mark']}' after it was taken back. That work is kept, and joined to nothing: {names(kept)}")


def forget(top, e: dict, loan: dict) -> None:
    tops = F.the_tops(str(top.root), e["wts"])
    for k in repos_of(top, e):
        for r in F.refs_of(F.at(tops, k)):
            if r.startswith(f"{REFS}{loan['id']}/"):
                F.git(F.at(tops, k), "update-ref", "-d", r)
    system.rmtree(box(top, loan), ignore_errors=True)


def look_at_all(top, quiet: bool = False) -> None:
    """Every copy with a loan, and those that may hold one that was taken back."""
    for e in W.listed(top):
        if not (e.get("loan") or e.get("past")) or not e["to"]:
            continue
        if quiet and not e.get("loan"):
            continue
        if quiet and 0 <= time.time() - ((e.get("loan") or {}).get("got") or {}).get("looked", 0) < LOOK:       # ahead: another computer's clock
            continue
        try:
            with contextlib.closing(S.connect(e["to"], batch=quiet or not S.terminal())) as ssh:
                look(top, ssh, e)
        except (SpoolError, F.Far, OSError, EOFError) as exc:
            if quiet and e.get("loan"):
                W.keep(top, {**e, "loan": {**e["loan"], "got": {"at": "", "done": 0, "all": 0, "states": {}, "wants": [], "also": [], **(e["loan"].get("got") or {}), "looked": time.time()}}})
            elif not quiet:
                say(f"{e['name']} wasn't reached: {str(exc).splitlines()[0]}")


def look_in(top) -> None:
    """The same by itself, now and then: at a step of the Queue script and at a pause. What is found is only stored."""
    if away_any(top):
        with contextlib.suppress(SpoolError), S.only_one(top), W.headless():
            look_at_all(top, quiet=True)


def away_any(top) -> bool:
    return not C.test_copy(top) and any(c.get("loan") for c in W.listed(top))


def lines(top) -> list[str]:
    """One line for each loan, as of the last contact."""
    if n := held(top):
        return [f"lent to this copy: '{n['mark']}', and nothing else. It may touch {names(n['areas'], 12)}"]
    out = []
    for c in W.listed(top):
        if n := c.get("loan"):
            g = n.get("got") or {}
            out.append(f"'{n['mark']}' is lent to {c['name']} since {n['since']}: " + (f"{g['done']} of {g['all']} Tickets are merged there, as of {g['at']}" if g.get("at") else "nothing heard yet")
                       + (f". Finished: weave copies lend --back {c['name']}" if g.get("all") and all(s in CH.FINAL for s in g["states"].values()) else "")
                       + (f". It waits for {names(g['wants'])}, which isn't free here. The user decides: weave copies lend --widen {c['name']} --areas …" if g.get("wants") else ""))
    return out


# ---------------------------------------------------------------- bringing it back

def adopt(top, e: dict, tips: dict[str, str]) -> list[str]:
    """What was received becomes this copy's own. `tips`: the Change's branch per repo. Returns the Tickets that weren't finished."""
    loan, src = e["loan"], box(top, e["loan"])
    rec, tops = record(top, loan), F.the_tops(str(top.root), e["wts"])
    api, name = CH._api(rec), f"refs/heads/weave/{loan['change']}"
    if not (src / "parcel.json").exists():
        return [t.id for t in CH.groups(rec.tickets()).get(loan["change"], [])]
    d, came = rec.orch / "features" / loan["feature"], src / "features" / loan["feature"]
    with rec.lock():
        for key, tip in tips.items():
            now = F.refs_of(F.at(tops, key)).get(name)
            if now and F.git(F.at(tops, key), "merge-base", "--is-ancestor", now, tip, check=False) is None:
                raise SpoolError(f"weave/{loan['change']} has commits here that {e['name']} doesn't have. Nothing was changed")
        for key, tip in tips.items():
            F.git(F.at(tops, key), "update-ref", name, tip)
        if came.exists():
            for p in [p for p in d.rglob("*") if p.is_file() and p.relative_to(d).parts[0] != "sessions" and not (came / p.relative_to(d)).exists()] if d.exists() else []:
                p.unlink()
            for p in (p for p in came.rglob("*") if p.is_file()):
                to = d / p.relative_to(came)
                to.parent.mkdir(parents=True, exist_ok=True)
                T.write(to, T.read(p))
        have = set(T.read(rec.orch / "events.jsonl").splitlines())          # a run of this that broke off may have brought some already
        for line in T.read(src / "events.jsonl").splitlines():
            if (ev := about(line, loan)) and (new := json.dumps({**ev, "copy": e["name"]}, sort_keys=True)) not in have:
                T.append(rec.orch / "events.jsonl", new)
        left = []
        for t in CH.groups(rec.tickets(loan["feature"])).get(loan["change"], []):
            if t.state in CH.FINAL:
                continue
            left.append(t.id)
            if t.state not in NOT_BEGUN:         # its Session stays in the other copy, so it is built again here
                was = t.state
                t.set_field("State", "READY")
                rec.event("transition", t.id, frm=was, to="READY", reason=f"taken back from {e['name']}")
    return left


def about(line: str, loan: dict) -> dict | None:
    """An event of the lent Change, or None."""
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    d = ev.get("data") if isinstance(ev, dict) and isinstance(ev.get("data"), dict) else {}
    if not isinstance(ev, dict) or str(ev.get("ev", "")).startswith("queue-") or ev.get("ev") in ("pushed", "pull", "change-merged", "merged"):
        return None         # only the Live copy pushes and merges
    named = [d.get(k) for k in ("change", "feature")] + list(d.get("changes") or [])
    own = CH.feature_of(str(ev.get("ticket") or "").split("/")[0]) == loan["feature"] or any(isinstance(x, str) and CH.feature_of(x) == loan["feature"] for x in named) \
        or d.get("branch") == f"weave/{loan['change']}"
    return ev if own else None


def tried(top, e: dict) -> dict[str, str]:
    """The Change with this copy's base branch in it, tested together with the other Changes that wait for their merge. {repo: commit}.
    Nothing of this copy changes. Raises when something doesn't fit or a test fails."""
    loan, rec, out = e["loan"], record(top, e["loan"]), {}
    api, tops = CH._api(rec), F.the_tops(str(top.root), e["wts"])
    heads = json.loads(T.read(box(top, loan) / "parcel.json"))["heads"]
    waiting = [x["change"] for c in W.listed(top) for x in c.get("past", []) if x.get("back") and x["record"] == loan["record"]]
    lg = CH.Log(rec, rec.tickets())
    for repo in rec.repos():
        key = next((k for k in heads if os.path.realpath(F.at(tops, k)) == os.path.realpath(repo.path)), None)
        tip = heads.get(key, {}).get(f"refs/heads/weave/{loan['change']}") if key else None
        if not tip:
            continue
        changed = api.git(repo.path, "diff", "--name-only", f"{CH.newest_base(rec, repo)}...{tip}").splitlines()
        for k, owns in taken(rec, loan["change"]).items():
            if both := [x for x in changed if api.matches_any(x, owns)]:
                raise SpoolError(f"'{loan['mark']}' changed {names(both)}, which '{k}' works on here. Finish '{k}' first, then bring this back")
        tmp, wt = f"weave-try/{loan['id']}", rec.wt_root(repo) / f"lent-{loan['id']}"
        rec.drop_worktree(wt, repo)
        api.git(repo.path, "branch", "-f", tmp, tip)

        def merge(what: str, name: str) -> None:
            r = api.run(["git", "merge", "--no-ff", "--no-verify", "-m", f"weave: {name} into weave/{loan['change']}", what], wt, False)
            if r.returncode:
                files = api.git(wt, "diff", "--name-only", "--diff-filter=U", check=False).splitlines()
                raise SpoolError(f"'{loan['mark']}' doesn't fit with {name} as it is here: both changed {names(files) or 'the same lines'}. Nothing here was changed; it is still lent to {e['name']}")
        try:
            rec.ensure_worktree(wt, tmp, repo=repo)
            base = CH.newest_base(rec, repo)
            merge(base, rec.base_of(repo))
            out[key] = api.git(wt, "rev-parse", "HEAD")
            for k in waiting:
                if k not in lg.merged and k not in lg.rejected and api.git(repo.path, "rev-parse", "--verify", "-q", f"refs/heads/weave/{k}", check=False):
                    merge(f"weave/{k}", f"weave/{k}")
            suite = rec.suite_of(repo)
            with rec.suite_turn(repo, loan['change'], on=bool(suite)):
                failed = next(((cmd, said) for cmd in suite for rc, said, _ in [rec.sh(cmd, wt, repo)] if rc), None)
            if failed:
                cmd, said = failed
                raise SpoolError(f"with the work here joined in, `{cmd}` fails for '{loan['mark']}'. Nothing here was changed; it is still lent to {e['name']}:\n{said}")
            if not suite:
                say(f"  {loan['mark']}: this project names no full test run ([verify] suite), so nothing was tested")
        finally:
            with contextlib.suppress(Exception):
                rec.stack_down(wt, repo, loan["change"])
            rec.drop_worktree(wt, repo)
            api.git(repo.path, "branch", "-D", tmp, check=False)
    return out


def over(top, e: dict, ssh, back: bool) -> None:
    """The loan ends here, and there when that computer can be reached."""
    loan = e["loan"]
    f = box(top, loan) / "parcel.json"
    heads = json.loads(T.read(f))["heads"] if f.exists() else {}
    also = (loan.get("got") or {}).get("also") or []
    e = {**e, "loan": None, "past": [*e.get("past", []), {"id": loan["id"], "change": loan["change"], "record": loan["record"], "heads": heads, "back": back}][-20:]}
    if ssh:
        e["brought"] = "" if also or not back else F.hashlib.sha256(json.dumps(W.work_there(ssh, e), sort_keys=True).encode()).hexdigest()
        ssh.call("loan", folder=e["folder"], wts=e["wts"], copy=e["id"], was=loan["id"], loan=None)
    W.keep(top, e)
    rec = record(top, loan)
    with rec.lock():
        rec.event("lent-back" if back else "lent-taken", None, change=loan["change"], copy=e["name"], loan=loan["id"])
        rec.rebuild(promote=False)
    forget(top, e, loan)
    if also:
        say(f"  not brought along, since it is outside the Change: {names(also)}. `weave copies bring {e['name']}` joins the whole copy")


def back(top, a) -> None:
    """Bring finished Changes back, one after the other, the first that was finished first. One that fails waits, and the others go on."""
    rows = [W.entry(top, n) for n in a.back] if a.back else [c for c in W.listed(top) if c.get("loan")]
    if not rows or any(not c.get("loan") for c in rows):
        raise SpoolError("nothing is lent" if not rows else f"nothing is lent to {names(c['name'] for c in rows if not c.get('loan'))}")
    ready, bad = [], []
    for e in rows:
        try:
            with contextlib.closing(W.reach(e)) as ssh:
                e = look(top, ssh, e)
            left = [i for i, s in e["loan"]["got"]["states"].items() if s not in CH.FINAL]
            if left or not e["loan"]["got"]["all"]:
                raise SpoolError(f"'{e['loan']['mark']}' isn't finished in {e['name']}" + (f": {names(left)}" if left else "") + f". To go on with it here: weave copies lend --take {e['name']}")
            ended = [json.loads(x).get("ts", "") for x in T.read(box(top, e["loan"]) / "events.jsonl").splitlines() if '"INTEGRATED"' in x]
            ready.append((max(ended, default=""), e["name"]))
        except (SpoolError, F.Far, OSError) as exc:
            bad.append(str(exc))
    for _, name in sorted(ready):
        e = W.entry(top, name)
        loan = e["loan"]
        say(f"joining '{loan['mark']}' from {name} and testing it …")
        try:
            tips = loan.get("tips") or {}
            if not tips or not all(F.refs_of(F.at(F.the_tops(str(top.root), e["wts"]), k)).get(f"refs/heads/weave/{loan['change']}") == t for k, t in tips.items()):
                tips = tried(top, e)
                e["loan"] = loan = {**loan, "tips": tips}
                W.keep(top, e)              # when this breaks off after the branch moved, the next run goes on from here
            adopt(top, e, tips)
            with contextlib.closing(W.reach(e)) as ssh:
                try:
                    ssh.find()
                except SpoolError:
                    ssh = None
                over(top, e, ssh, back=True)
        except (SpoolError, F.Far, OSError, CH._api(top).LoomError) as exc:
            bad.append(str(exc))
            continue
        say(f"done: '{loan['mark']}' is back, with its reviews. Its branch is weave/{loan['change']}; merge it as usual. Nothing was pushed")
    if bad:
        raise SpoolError("\n  - ".join(["not brought back:", *bad]))


def take(top, a) -> None:
    """End a loan early. This copy goes on from the last work it received."""
    e = W.entry(top, a.take)
    if not e.get("loan"):
        raise SpoolError(f"nothing is lent to {e['name']}")
    loan, ssh = e["loan"], None
    if not a.away:
        ssh = W.reach(e)
        try:
            e = look(top, ssh, e)
        except (SpoolError, F.Far, OSError) as exc:
            say(f"{e['name']} can't be reached ({str(exc).splitlines()[0]}), so this copy goes on from what it received last")
            ssh.close()
            ssh = None
    f = box(top, loan) / "parcel.json"
    heads = json.loads(T.read(f))["heads"] if f.exists() else {}
    name = f"refs/heads/weave/{loan['change']}"
    left = adopt(top, e, {k: h[name] for k, h in heads.items() if name in h})
    tops = F.the_tops(str(top.root), e["wts"])
    kept = []
    for key, hs in heads.items():             # work that wasn't merged into the Change yet
        for r, s in hs.items():
            if r != name and F.git(F.at(tops, key), "merge-base", "--is-ancestor", s, hs.get(name, "HEAD"), check=False) is None:
                kept.append(f"weave-saved/{e['name']}-{loan['id'][:6]}/{r.removeprefix('refs/heads/')}")
                F.git(F.at(tops, key), "update-ref", f"refs/heads/{kept[-1]}", s)
    over(top, e, ssh, back=False)
    if ssh:
        ssh.close()
    say(f"done: '{loan['mark']}' is this copy's again" + (f". Still to be built: {names(left)}" if left else "")
        + (f". Unfinished work is kept on {names(kept)}" if kept else "") + ("" if ssh else f". What {e['name']} did since then is kept on its own branch when the two meet again"))


def widen(loom, a) -> None:
    n = held(loom)
    if not a.areas:
        raise SpoolError("name the files or Components: --areas \"A, src/b.py\"")
    if n:
        W.for_the_user("this copy takes files that the Live copy may be working on")
        c = C.state(loom.top)
        n["areas"] = list(dict.fromkeys(n["areas"] + areas_of(loom, a.areas)))
        F.set_copy(str(loom.top.root), [], {**c, "loan": n})
        return say(f"'{n['mark']}' may now also touch {a.areas}. If the Live copy changed it too, the two are compared when the work comes back")
    top = loom.top
    e = W.entry(top, a.widen)
    if not e.get("loan"):
        raise SpoolError(f"nothing is lent to {e['name']}")
    rec = record(top, e["loan"])
    more = areas_of(rec, a.areas)
    if xs := clash(rec, e["loan"]["change"], more):
        raise SpoolError(f"{names(xs)} wants the same files here. Finish or cancel that first")
    loan = {**e["loan"], "areas": list(dict.fromkeys(e["loan"]["areas"] + more))}
    with contextlib.closing(W.reach(e)) as ssh:
        ssh.find()
        ssh.call("loan", folder=e["folder"], wts=e["wts"], copy=e["id"], was=loan["id"], loan={k: v for k, v in loan.items() if k != "got"})
    W.keep(top, {**e, "loan": loan})
    say(f"done: {e['name']} may now also touch {names(more)}")


def command(loom, a, api) -> None:
    loom.require_role("orchestrator")
    top = loom.top
    if a.to and not held(top) and (which := a.take or a.widen or (a.back or [""])[0]):         # how a copy is reached from here, after a switch to another computer
        target, folder = S.split_target(a.to)
        e = W.entry(top, which)
        W.keep(top, {**e, "to": target, "folder": folder or e["folder"]})
    if a.widen is not None:
        return widen(loom, a)
    if a.suggest:
        if C.test_copy(top):
            raise SpoolError("this is a Test copy; the Live copy lends")
        import share_out
        return share_out.command(top, a, api)
    if a.yes:
        raise SpoolError("`--yes` goes with `--suggest`")
    if held(top):
        return say("\n".join(lines(top)))
    if C.test_copy(top):
        raise SpoolError("this is a Test copy; the Live copy lends")
    with S.only_one(top):
        if a.back is not None:
            return back(top, a)
        if a.take:
            return take(top, a)
        if a.change or a.idea:
            if not a.to:
                raise SpoolError("name the Test copy: --to COPY")
            rec = loom
            for k in ("change", "idea"):            # `web:auth`, as `loom pattern` names a Change of one repo in a Hub
                name, colon, rest = (getattr(a, k) or "").partition(":")
                if colon:
                    rec = next((r for r in top.every_record() if r.name == name), None)
                    if not rec:
                        raise SpoolError(f"there is no repo called {name} here")
                    setattr(a, k, rest)
            return give(rec, a, api)
        look_at_all(top)
    say("\n".join(lines(top)) or "nothing is lent. `weave copies lend CHANGE --to COPY` lets a Test copy build one Change")
