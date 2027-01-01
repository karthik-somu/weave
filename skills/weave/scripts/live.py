"""live: which copy of a project is the Live one, and changing that (v0.33, ADR-0047). Standard library only.

A switch brings everything of the Live copy, and what was done in the Test copy, together in the Test copy's folder; then that one
is the Live copy. The joined copy is built and tested in a folder beside the project (rejoin.py) and delivered like any other copy
(spool.py), so neither real copy changes before every file is checked. One write then decides it: the old Live copy says it is a
Test copy. A break before that leaves it Live; a break after it is finished by the same command. There are never two.

It runs in either copy. Run in the Test copy, it first makes a mirror of the Live one here and goes on from that.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import time
import uuid
from pathlib import Path

import copies as C
import mark
import rejoin as R
import spool as S
import spool_far as F
import switch as W
import system
import treadle
import unattended as U
import workspace
from spool import SpoolError, ask, many, names, say, today

WAIT = 15        # seconds between two looks at the Sessions a run still has


def act(loom, a, api) -> None:
    W.for_the_user("another copy becomes the Live copy")
    root = str(loom.root.resolve())
    work = f"{root}.rejoin-switch"
    os.makedirs(work, mode=0o700, exist_ok=True)
    F.save(os.path.join(work, "state.json"), {"stage": "building"})
    try:
        (which if C.unsure(loom) else lost if a.lost else from_test if C.test_copy(loom) else from_live)(loom, a, api, work)
    except Halfway:
        raise
    except (SpoolError, F.Far, *api.error, OSError, KeyboardInterrupt) as exc:
        for d in ("there", "live", "new"):
            system.rmtree(os.path.join(work, d), ignore_errors=True)
        why = "you stopped it" if isinstance(exc, KeyboardInterrupt) else exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        raise SpoolError(f"the switch stopped: {why}\n  - " + (
            "this copy has let go already, and the other one isn't told yet. Run the same command again to finish; until then no copy is live"
            if (C.test_copy(loom) or {}).get("handed") else "the Live copy is the one it was. The same command starts again, and asks only what changed")) from None
    system.rmtree(work, ignore_errors=True)


class Halfway(SpoolError):
    """Between the two writes of a switch: one copy let go, and the other hasn't heard."""


class Old:
    """The Live copy that lets go: this folder, or one on another computer that `here` is a mirror of."""

    def __init__(self, loom, here, c: dict, ssh=None, folder: str = ""):
        self.loom, self.here, self.c, self.ssh = loom, here, c, ssh
        self.folder = folder or F.slash(str(loom.root))
        self.was = None

    def look(self) -> dict:
        if self.ssh:
            return self.ssh.call("survey", folder=self.folder, wts=self.here.specs, hashes=False)
        return F.survey(self.here.tops, False)

    def same(self) -> bool:
        """Nobody wrote in it since it was read. A new git object alone, such as the mark's, is no work: that also moves a branch or a file."""
        now, was = ({k: v for k, v in R.plain(s).items() if not (F.in_git(k) and "/objects/" in k)} for s in (self.look(), self.was))
        return now == was

    def ends(self) -> str:
        return f"{self.ssh.call('id')['id'] if self.ssh else F.computer_id()}:{self.folder}"

    def blocked(self) -> dict:
        """What `loom selvage --on` put into settings that lie in this folder."""
        return (self.ssh.call("blocked", folder=self.folder) if self.ssh else F.op_blocked({"folder": self.folder}, None))["blocked"]

    def turn(self, **req) -> None:
        q = dict(req, folder=self.folder, wts=self.here.specs, repos=list(self.here.repos))
        self.ssh.call("turn", **q) if self.ssh else F.op_turn(q, None)


def from_live(loom, a, api, work: str) -> None:
    """Run in the Live copy: the named Test copy becomes the Live one."""
    if not a.live:
        raise SpoolError("this is the Live copy. To make another one live, name it: `weave copies live COPY`. " + (
            f"There are {names(c['name'] for c in W.listed(loom))}" if W.listed(loom) else "There are no Test copies yet"))
    e = W.entry(loom, a.live)
    S.refuse_if_carried(loom)
    settle(loom, api)
    loom.ensure_gitignore()
    (loom.orch / "moves").mkdir(mode=0o700, exist_ok=True)
    here = S.Here(loom)
    here.look()
    with contextlib.closing(W.reach(e, a.to, log=Path(work, "log.txt"))) as ssh:
        hand_over(Old(loom, here, W.own(loom)), ssh, e, work, api)


def from_test(loom, a, api, work: str) -> None:
    """Run in a Test copy: it becomes the Live one, with what the Live copy has now. Or a switch that broke off is finished."""
    c = C.state(loom)
    if done := c.get("handed"):
        with contextlib.closing(W.reach(dict(done["e"]), a.to)) as ssh:
            ssh.find()
            ssh.call("turn", **done["turn"])
        F.set_copy(str(loom.root), [], {k: v for k, v in c.items() if k != "handed"})
        return finished(loom, done)
    live = c.get("live") or {}
    e = {"name": live.get("name") or "the Live copy", "to": live.get("to", ""), "folder": live.get("folder", "")}
    with contextlib.closing(W.reach(e, a.to, log=Path(work, "log.txt"))) as ssh:
        ssh.find()
        here = S.Here(loom)
        here.look()
        if stops := here.stops():
            raise SpoolError("not yet:\n" + "\n".join(f"  - {x}" for x in stops))
        state = ssh.call("state", id=c.get("base", ""), folder=e["folder"], wts=here.specs)
        there = state["copy"]
        me = {"name": c["name"], "id": c["id"], "to": S.HERE, "folder": str(loom.root), "wts": here.specs, "base": c.get("base", ""), "at": c["at"]}
        if there.get("handed", {}).get("turn", {}).get("copy", {}).get("id") == c["id"]:      # the last switch broke off between its two writes
            F.op_turn(there["handed"]["turn"], None)
            ssh.call("told", folder=e["folder"], copy=there["id"], live=there["live"])
            mark.leave(loom, C.state(loom))
            return finished(loom, there["handed"])
        if there.get("kind") != C.LIVE:
            raise SpoolError(f"the copy in {e['folder']} on {ssh.target} isn't the Live copy" + (f"; that one is on {C.where(there)}" if there.get("live") else ""))
        if state["carried"]:
            raise SpoolError(f"secret files that came with an earlier Move still wait there to be put back, or declined. On {ssh.target}, in {e['folder']}: weave copies unpack")
        say(f"reading the Live copy on {ssh.target} …")
        sv = ssh.call("survey", folder=e["folder"], wts=here.specs)
        if sv["busy"]:
            raise SpoolError(f"on {ssh.target}, Sessions may still be running: {names(sv['busy'])}. Wait for them there, or close them and run `weave recover`")
        secret = [k for k in sv["files"] if not F.in_git(k) and not k.startswith("0/.orchestrator/") and W.secret_names([k])]
        have = F.survey(here.tops)["files"]
        fine = approve([k for k in secret if have.get(k, [None] * 6)[5] != sv["files"][k][5]], me)
        out = {k for k in secret if k not in fine and have.get(k, [None] * 6)[5] != sv["files"][k][5]}
        tops = R.tops_in(work, os.path.basename(e["folder"]), "live", here.specs)
        got = {**sv, "files": {k: v for k, v in sv["files"].items() if k not in out}}
        R.mirror(ssh, here, got, tops, e["folder"], have, secrets=True)
        workspace.forget()
        mirror = type(loom)(root=tops[0])
        theirs = S.Here(mirror)
        theirs.look()
        F.save(W.list_file(mirror), {"copies": ssh.call("copies", folder=e["folder"])["copies"]})
        old = Old(mirror, theirs, there, ssh, e["folder"])
        old.was = sv
        if U.active(mirror):
            raise SpoolError("an autorun (weave works through approved work with nobody there) goes on in the Live copy. End it there (`weave autorun stop`) once its Tickets under way are finished, or start the switch there: that waits for them")
        me = next((dict(x, to=S.HERE, seen=x["to"], folder=str(loom.root)) for x in W.listed(mirror) if x["id"] == c["id"]), me)
        with contextlib.closing(S.connect(S.HERE, batch=False, log=Path(work, "log.txt"))) as near:
            hand_over(old, near, me, work, api, only_there=sorted(out))


def settle(loom, api) -> None:
    """An Unattended run starts nothing more, and the Tickets under way are waited for: no Session is stopped."""
    run = treadle.stop(loom, "another copy becomes the Live copy")
    while True:
        try:
            return S.settle_sessions(loom, api)
        except SpoolError as exc:
            if not run:
                raise
            say(f"{str(exc).splitlines()[0]}. Waiting for it; Ctrl-C stops the switch, not the Session")
            time.sleep(WAIT)


def approve(held: list[str], e: dict) -> set[str]:
    """The secret files the user lets go over, each by its name. What was approved for that copy before isn't asked again."""
    fine = set(e.get("secrets", []))
    if held := [k for k in held if k not in fine]:
        say("\nThe new Live copy needs the secret files of this project. No value is shown.")
    return fine | {k for k in held if ask(f"  take {S.far_label(k)} along?", True)}


def hand_over(old: Old, ssh, e: dict, work: str, api, only_there: list[str] = ()) -> None:
    """Bring `old` and the Test copy `e` together in the Test copy's folder, then make that one the Live copy."""
    loom, here = old.loom, old.here
    if stops := here.stops():
        raise SpoolError("not yet:\n" + "\n".join(f"  - {x}" for x in stops))
    ssh.find()
    st = W.state_of(ssh, e)
    if st["copy"].get("id") != e["id"]:
        raise SpoolError(f"{e['folder']} isn't the Test copy {e['name']} any more")
    sv = ssh.call("survey", folder=e["folder"], wts=e["wts"])
    if sv["busy"]:
        raise SpoolError(f"in {e['name']}, Sessions may still be running: {names(sv['busy'])}. Close them there and run `weave recover`")
    old.was = old.was or F.survey(here.tops)
    held = W.split_files(loom, here)[1]
    fine = approve([k for k in held if (sv["files"].get(k) or [None] * 6)[5] != old.was["files"][k][5]], e) if not old.ssh else set(held)
    out = {k for k in held if k not in fine and (sv["files"].get(k) or [None] * 6)[5] != old.was["files"][k][5]}
    if new := [x for x in W.in_history(here) if x not in e.get("history", [])]:
        say("git holds what looks like secrets, and it goes along: " + names(new, 20))
        if not ask("Go on?", True):
            raise SpoolError("you said no")
    # 1. where the two part from here on: the old Live copy as it is now
    mid = uuid.uuid4().hex[:12]
    ends = [old.ends(), f"{ssh.call('id')['id']}:{F.slash(e['folder'])}"]
    try:
        S.make_split(loom, here, mid, ends, [], set())
        rec = F.record_of(str(loom.root), mid)
        rec["ignored"] = sorted(F.ignored(here.tops, list(rec["files"])))
        F.save(str(loom.orch / "moves" / f"{mid}.json"), rec)
        if not old.ssh:
            old.was = F.survey(here.tops)
        # 2. what goes over: this copy, or both copies' work joined
        own = [k for k, v in sv["files"].items() if v[0] == "f" and not F.in_git(k) and not k.startswith("0/.orchestrator/") and W.secret_names([k])
               and v[5] != (old.was["files"].get(k) or [None] * 6)[5]]
        goes, going, closing = loom, here, []
        if st["changed"] or st["changed"] is None or own:
            goes, going, closing = joined(loom, here, ssh, e, sv, old.was, work, api)
        going.stay = lambda: set(out)
        # 3. put it in place there, still as a Test copy
        d, stops, _ = S.far_plan(goes, going, ssh, e["folder"], None, api)
        if stops:
            raise SpoolError("first:\n" + "\n".join(f"  - {x}" for x in stops))
        if R.work_in(ssh.call("survey", folder=e["folder"], wts=e["wts"])) != R.work_in(sv):
            raise SpoolError(f"{e['name']} changed while this ran. Close what writes in it")
        if e["to"] == S.HERE:
            R.let_go(loom, F.the_tops(e["folder"], e["wts"]), "copies", "live")
        new = {"kind": C.LIVE, "id": e["id"], "name": e["name"], "at": today(), "docker": st["copy"].get("docker", "")}
        mark.make(goes, new, old.c)            # before the files go, so that the mark is in the new copy's git too
        going.look()
        pending = {**st["copy"], "refreshed": W.now(), "base": mid, "secrets": True}
        got = S.deliver(goes, going, ssh, d, mid, "in-place", pending, whole=True, ends=ends, tidy=e["base"])
        if not old.same():
            raise SpoolError("the Live copy changed while this ran. Close what writes in it")
    except BaseException:
        if not old.ssh and not W.arrived(ssh, e, mid):
            S.forget(loom, here, mid)
        raise
    if {*held, *only_there} - out:
        closing.append(S.hide_there(e["name"]))
    # 4. the write that decides it, and then the new Live copy hears of it
    mirrored = old.ssh is not None
    knew = st["copy"].get("live") or {}                    # how that copy reached this one before, if it ever did
    listed = W.as_test(loom, here, old.c, mid, old.ssh.target if mirrored else knew.get("to", "") if knew.get("folder") == old.folder else "", old.folder)
    if listed["name"] == e["name"]:
        listed["name"] = "first" if e["name"] != "first" else "old"
    known = moved([x for x in W.listed(loom) if x["id"] != e["id"]], e.get("seen", e["to"]), listed["to"])
    turn = {"folder": e["folder"], "wts": e["wts"], "repos": list(going.repos), "ends": ends, "copy": new, "copies": [*known, listed], "blocked": old.blocked(),
            "move": {"id": mid, "role": "new", "at": today(), "checked": True, "from": old.c["name"]}}
    where = {"name": F.platform.node() if mirrored else e["to"], "to": "" if mirrored else e["to"], "folder": e["folder"]}
    done = {"e": {"name": e["name"], "to": "" if mirrored else e["to"], "folder": e["folder"]}, "turn": turn, "missing": missing(loom, here, sorted({*out, *only_there})), "closing": closing,
            "before": got["before"], "tops": [t for t in here.tops if os.path.isdir(t)] if not mirrored else [], "at": old.folder}
    test = {"kind": C.TEST, "id": old.c["id"], "name": listed["name"], "docker": old.c.get("docker", ""), "at": old.c["at"], "refreshed": W.now(), "base": mid, "secrets": bool(held or only_there), "live": {**where, "called": e["name"], "id": e["id"], "marks": mark.marks_of(new)}, "others": known}
    move = {"id": mid, "role": "old", "locked": True, "at": today(), "to": where["name"], "folder": e["folder"], "wts": here.specs, "volumes": []}
    old.turn(copy={**test, "handed": done}, move=move, ends=ends, record=F.record_of(str(loom.root), mid))
    try:
        ssh.call("turn", **turn)
    except (SpoolError, F.Far, OSError, KeyboardInterrupt) as exc:
        raise Halfway(f"the switch stopped: {str(exc) or 'you stopped it'}\n  - the old Live copy has let go already, and {e['name']} isn't told yet. "
                      "Run the same command again to finish; until then no copy is live") from None
    try:
        old.turn(copy=test, move=move, ends=ends)
        mark.leave(goes, new)
        finished(loom, done)
        secrets_left(old, ssh, e, mid, held, out, turn, here, bool(out or only_there))
    except (SpoolError, F.Far, OSError, KeyboardInterrupt) as exc:
        say(f"\n{e['name']} is the Live copy. What comes after that stopped: {str(exc) or 'you stopped it'}. Secret files that weren't removed are still in the old copy")


def secrets_left(old: Old, ssh, e: dict, mid: str, held: list[str], out: set[str], turn: dict, here, more: bool) -> None:
    """Offer to take the secret files out of the copy that isn't live any more."""
    went = {k: old.was["files"][k][5] for k in held if k not in out}
    if went and ask(f"Remove the secret files from the old copy? The new Live copy has them: {names(map(S.far_label, went))}. While they are there, no agent works in it"):
        q = {"folder": old.folder, "wts": here.specs, "copy": old.c["id"], "files": went, "rest": more or bool(W.in_history(here))}
        left = (old.ssh.call("forget", **q) if old.ssh else F.op_forget(q, None))["left"]
        turn["copies"][-1]["secrets"] = left            # so that a refresh doesn't bring them back
        ssh.call("turn", **turn)
        ssh.call("unlist", folder=e["folder"], id=mid, files=[k for k in went if k not in left])
        say("removed" + (f", but for {names(map(S.far_label, left))}: changed since" if left else ""))


def moved(rows: list[dict], new: str, old: str) -> list[dict]:
    """The other copies as the new Live copy reaches them. `new`: how the old Live copy called the computer of the new one; `old`: the other
    way round, "" when nobody knows. Other computers keep their names; one that isn't known there is given with `--to` once."""
    if new == S.HERE:
        return rows
    return [{**x, "to": S.HERE if x["to"] == new else old if x["to"] == S.HERE else x["to"]} for x in rows]


def joined(loom, here, ssh, e: dict, sv: dict, mine: dict, work: str, api):
    """Both copies' work in a new folder: (its loom, its Here, what to tell the user)."""
    say(f"both copies have work of their own, so {e['name']}'s is joined to the Live copy's …")
    if (free := shutil.disk_usage(os.path.dirname(work)).free) < here.total()[1] * 2.2:
        raise SpoolError(f"joining needs about {S.size(here.total()[1] * 2)} here; {S.size(free)} is free")
    if not F.record_of(str(loom.root), e["base"]):
        raise SpoolError(f"weave holds no record of where this copy and {e['name']} parted. Refresh {e['name']} first; what is only there is kept beside it")
    there = R.tops_in(work, os.path.basename(e["folder"]), "there", e["wts"])
    R.mirror(ssh, here, sv, there, e["folder"], mine["files"], secrets=True)
    R.lend(there, sv["repos"], here, e["base"])
    diff = R.compare(loom, here, mine, sv, there, e["base"], api, True)
    clean = R.cleaner(diff)
    only, diff.only_there = diff.only_there, []            # they stay in the dated folder there
    for x in R.overview(diff):
        say(f"  {clean(x)}")
    ans = R.Answers(os.path.join(work, "answers.json"), clean)
    env = R.ask_all(diff, ans)
    say("\nbuilding the joined copy and testing it …")
    b, tops, saved, again = R.assemble(loom, here, mine, diff, env, ans, work, api)
    lines = R.report(b, diff, saved, again, here)
    if only:
        lines.append(f"files git ignores, only in {e['name']} or different there, are in the dated folder named below: {names(map(S.far_label, only), 20)}")
    workspace.forget()
    new = type(loom)(root=tops[0])
    going = S.Here(new)
    going.look()
    return new, going, lines


def missing(loom, here, kept: list[str]) -> list[str]:
    """What this copy has and the new Live copy doesn't, by name."""
    out = [f"{S.far_label(k)} (you kept it here)" for k in kept]
    out += [f"your worktree {S.short(p)}" + (f", with {many(n, 'uncommitted file')}" if n else "") for p, n in here.outside]
    out += [f"{S.far_label(k)} (a socket or device, not a file)" for k in here.special]
    vols = S.volumes_here(loom)
    out += [f"the Docker volume {n}" for n in [*(v["name"] for v in vols["take"]), *vols["external"], *vols["other"]]]
    return out + ([many(vols["unnamed"], "Docker volume") + " without a name"] if vols["unnamed"] else [])


def lost(loom, a, api, work: str) -> None:
    """The Live copy can't be reached, and the user goes on in this Test copy."""
    c = C.test_copy(loom)
    if not c:
        raise SpoolError("this is the Live copy already")
    live = c.get("live") or {}
    e = {"name": live.get("name") or "the Live copy", "to": live.get("to", ""), "folder": live.get("folder", "")}
    if a.to or e["to"]:
        with contextlib.closing(W.reach(e, a.to)) as ssh:
            try:
                ssh.find()
            except SpoolError as exc:
                say(f"the Live copy is out of reach: {exc}")
            else:
                raise SpoolError(f"{ssh.target} can be reached, so nothing has to be left out. Run it without `--lost`: weave copies live --to {e['to']}:{e['folder']}")
    else:
        near = F.load(F.copy_file(e["folder"])) if e["folder"] and os.path.isdir(e["folder"]) else {}
        if near.get("kind") == C.LIVE and near.get("id") == live.get("id"):
            raise SpoolError(f"the Live copy is on this computer, in {e['folder']}, so nothing has to be left out. Run it there: weave copies live {c['name']}")
        say(f"weave can't check that the Live copy is really out of reach, since it doesn't know how to reach {e['name']} from here. If that computer is on, "
            f"stop here and run `weave copies live --to COMPUTER:{e['folder']}`: that brings everything along")
    say(f"This copy was last refreshed on {c.get('refreshed', '?')}. Whatever was done in the Live copy after that is missing here until that computer is back. "
        "weave can then bring it in.")
    if gone := [k for k in c.get("removed", []) if not os.path.exists(F.at(F.the_tops(str(loom.root), S.Here(loom).specs), k))]:
        say(f"missing here: {names(map(S.far_label, gone))}, removed after the switch. Put them back yourself, or have them brought in later")
    if not ask("Make this the Live copy without it?"):
        raise SpoolError("you said no")
    here = S.Here(loom)
    here.look()
    called = live.get("called") or "first"
    row = {"name": called if called != c["name"] else "old", "id": live.get("id", ""), "to": e["to"], "folder": e["folder"], "wts": here.specs, "base": c.get("base", ""), "at": today(),
           "refreshed": c.get("refreshed", "?"), "secrets": W.split_files(loom, here)[1], "lost": True, "live": F.slash(str(loom.root))}
    if again := next((x for x in c.get("others", []) if x.get("lost")), None) if not row["id"] else None:         # said before; its mark undid it
        row = again
    known = [x for x in c.get("others", []) if x is not again]
    new = {"kind": C.LIVE, "id": c["id"], "name": c["name"], "docker": c.get("docker", ""), "at": today()}
    mark.make(loom, new, c)
    F.op_turn({"folder": str(loom.root), "wts": here.specs, "repos": list(here.repos), "ends": [], "copy": new, "copies": [*known, row],
               "move": {"id": c.get("base", ""), "role": "new", "at": today(), "checked": True, "from": e["name"]}}, None)
    mark.leave(loom, new)
    say(f"done: this is the Live copy now. When the other computer is back: `weave copies bring {row['name']}` brings in what was only done there. Until then don't work there")


def which(loom, a, api, work: str) -> None:
    """Before v0.33 both copies of a Move could accept work. The user says once which one is live."""
    m = F.load(str(loom.orch / "move.json"))
    here = S.Here(loom)
    here.look()
    e = {"name": W.slug(m.get("to", "")), "to": m.get("to", ""), "folder": m.get("folder", "")}
    if not ask(f"Is this the copy you go on with? The other one is on {e['to']}, in {e['folder']}"):
        held = C.secrets_here(loom)
        F.set_copy(str(loom.root), [F.at(here.tops, k) for k in here.repos], {"kind": C.TEST, "id": C.new_id(), "name": "first", "at": today(), "refreshed": m.get("at", ""), "base": m.get("id", ""),
                   "live": {"name": e["to"], "to": e["to"], "folder": e["folder"]}, "secrets": bool(held)})
        return say("noted: this is a Test copy now, and work goes on there")
    new, theirs = {"kind": C.LIVE, "id": C.new_id(), "family": C.new_id(), "name": "first", "at": today()}, C.new_id()
    with contextlib.closing(W.reach(e, a.to)) as ssh:
        ssh.find()
        ssh.call("turn", folder=e["folder"], wts=here.specs, ends=[], adopt=True,
                 move={"id": m["id"], "role": "old", "locked": True, "at": today(), "to": F.platform.node(), "folder": F.slash(str(loom.root)), "wts": here.specs, "volumes": []},
                 copy={"kind": C.TEST, "id": theirs, "family": new["family"], "name": e["name"], "at": today(), "refreshed": m.get("at", ""), "base": m["id"], "secrets": True,
                       "live": {"name": F.platform.node(), "id": new["id"], "to": "", "folder": F.slash(str(loom.root))}})
    F.op_turn({"folder": str(loom.root), "wts": here.specs, "repos": list(here.repos), "ends": [], "adopt": True, "copy": new, "move": {**m, "role": "new"},
               "copies": [{**e, "id": theirs, "wts": here.specs, "base": m["id"], "at": today(), "refreshed": m.get("at", "?"), "secrets": []}]}, None)
    say(f"done: this is the Live copy, and the one on {e['to']} is a Test copy. `weave copies bring {e['name']}` brings in what was only done there")


def bring(loom, a, api) -> None:
    """What was done in one Test copy comes into this Live copy, joined and tested; that copy then gets the result."""
    e = W.entry(loom, a.bring)
    W.not_lent(e)
    with contextlib.closing(W.reach(e, a.to)) as ssh:
        W.looked_at(ssh, e)
        was = R.work_in(ssh.call("survey", folder=e["folder"], wts=e["wts"]))
    W.keep(loom, e)
    to, a.to = a.to, a.to or f"{e['to']}:{e['folder']}"
    R.go(loom, a, api, e)
    workspace.forget()
    now = type(loom)(root=str(loom.root))
    say(f"\n{e['name']} gets the joined work too:")
    a.refresh, a.to = e["name"], to
    W.refresh(now, a, api, brought=was)


def finished(loom, done: dict) -> None:
    e, turn = done["e"], done["turn"]
    say(f"\ndone: {turn['copy']['name']} is the Live copy now, in {turn['folder']}. The one in {done['at']} is a Test copy. Nothing was pushed")
    for x in done["closing"]:
        say(f"  {x}")
    for b in done["before"]:
        say(f"  what it replaced there is in {b}. It may hold secrets; delete it when you're sure")
    if done["missing"]:
        say(f"The old copy isn't ready to be deleted. These are only here in it: {names(done['missing'], 20)}")
    else:
        say("Every file was checked, so the old copy is safe to delete" + (f": {system.deleting(done['tops'])}" if done["tops"] else ". `weave copies remove "
            + turn["copies"][-1]["name"] + "` in the new Live copy does that"))
    others = [c["name"] for c in turn["copies"][:-1]]
    if others:
        say(f"Not joined, since only these two were: {names(others)}. `weave copies` in the new Live copy lists them")
    if helpers := [m.name for m in loom.machines.values() if m.helper]:
        say(f"Helpers are paired with one computer. To use {names(helpers)} from the new Live copy: `weave computers NAME --pair` there. If nothing here uses them any more, "
            f"the project's old clone on them can go: ~/.weave/clones/{loom.repo_label(None)}")
    say(("This is the computer you mainly use, and the Live copy isn't on it now. " if W.mine().get("main") == "yes" and done["tops"] else "")
        + "Keep the Live copy on the computer you mainly use, so that it is never out of reach. To go on: open it in your coding app and type /weave-run")
