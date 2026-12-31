"""rejoin: join two copies of a project that both changed since a Move (v0.28, ADR-0032). Standard library only.

The copy it runs in is the Kept copy. It reads the other one, the Incoming copy, over ssh and makes a mirror of it here;
the only thing it ever writes there is the lock at the very end. The result is built and tested in a folder beside the
Kept copy and swapped in with renames, so until then the Kept copy stays as it is. Nothing is pushed.

  <project>.rejoin-<id>/          this Rejoin's folder: owner-only, gone when it is done
    state.json answers.json       how far it got, and what the user chose; a second run goes on from them
    there/                        the mirror
    new/                          the result while it is built
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import spool_far as F


def work_of(root: str) -> list[str]:
    """This project's Rejoin folders."""
    up, base = os.path.split(root)
    return sorted(os.path.join(up, n) for n in (os.listdir(up) if os.path.isdir(up) else []) if n.startswith(base + ".rejoin-"))


# ---------------------------------------------------------------- renames that can be taken back. No other module is needed here

def join_links(tops: list[str], links: list) -> None:
    """Worktrees and repos point at each other by full path, so this comes before any other git command."""
    for repo, wt, name in links:
        a, b = F.at(tops, repo), F.at(tops, wt)
        if os.path.isfile(os.path.join(b, ".git")) and os.path.isdir(os.path.join(a, ".git", "worktrees", name)):
            F.join(a, b, name)


def outside(journal: str) -> None:
    """Windows renames no folder that this process is in. The journal's own folder is beside the project."""
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(journal))))


def rename_all(journal: str, j: dict) -> None:
    """`j["steps"]`: [from, to] in order. Written down before the first one, so a break can be put right."""
    F.save(journal, j)
    outside(journal)
    for a, b in j["steps"]:
        if os.path.lexists(a) and not os.path.lexists(b):
            os.makedirs(os.path.dirname(b), exist_ok=True)
            os.rename(a, b)
    for tops, links in j["links"]:
        join_links(tops, links)


def take_back(journal: str) -> None:
    """Undo `rename_all`, from whatever point it reached."""
    j = F.load(journal)
    outside(journal)
    for a, b in reversed(j.get("steps", [])):
        # no folder to put it back in: the step before it never ran, so neither did this one
        if os.path.lexists(b) and not os.path.lexists(a) and os.path.isdir(os.path.dirname(a)):
            os.rename(b, a)
    for tops, links in j.get("links_before", []):
        join_links(tops, links)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(journal)


def started(j: dict) -> bool:
    """The first rename goes to a name nobody else has, so that name says whether it happened."""
    return bool(j.get("steps")) and os.path.lexists(j["steps"][0][1])


def finished(j: dict) -> bool:
    return started(j) and not any(os.path.lexists(a) and not os.path.lexists(b) for a, b in j["steps"])


if __name__ == "__main__":      # python3 rejoin.py <project>.rejoin-<id>: only when a break left no project folder to run loom in
    if len(sys.argv) != 2 or not os.path.isfile(os.path.join(sys.argv[1], "journal.json")):
        sys.exit("nothing to put back: give the folder that ends in .rejoin-…, and only when the project folder is missing")
    take_back(os.path.join(sys.argv[1], "journal.json"))
    sys.exit("put back: the project is as it was before that command")

import copies  # noqa: E402
import harness as H  # noqa: E402
import leads  # noqa: E402
import rejoin_build as B  # noqa: E402
import rejoin_diff as D  # noqa: E402
import spool as S  # noqa: E402
import system
import textio as T
import workspace  # noqa: E402
from rejoin_diff import INCOMING, KEPT  # noqa: E402
from spool import SpoolError, ask, many, names, say, today  # noqa: E402


def refuse_if_half(loom, a) -> None:
    """Until a swap or an undo that broke off is put right, the folder in place may be moved away again: no work starts in it."""
    if a.cmd == "spool":
        if a.undo_rejoin or (a.rejoin and a.go):
            return
    elif copies.only_shows(a):
        return
    for w in work_of(str(loom.root.resolve())):
        st = F.load(os.path.join(w, "state.json"))
        if st.get("stage") in ("swapping", "undoing") and started(F.load(os.path.join(w, "journal.json"))):
            undo_ = st["stage"] == "undoing"
            raise SpoolError(f"{'going back from a Rejoin' if undo_ else 'a Rejoin'} broke off while folders were being swapped. Don't work here yet. "
                             "The user runs this in their own terminal: " +
                             S.outside_cmd(loom, "spool", *(["--undo-rejoin"] if undo_ else ["--to", st["to"], "--rejoin", "--go"])))


def aside_name(top: str) -> str:
    base = F.free_name(top).replace(".before-", ".rejoined-")
    n, x = 2, base
    while os.path.lexists(x):
        x, n = f"{base}-{n}", n + 1
    return x


def keep_later_work(st: dict) -> None:
    """A joined copy that was in place for a while and was taken back may hold work. It is set aside, never built over."""
    new = st.get("new") or []
    if not new or not st.get("mark") or not os.path.isdir(new[0]) or not (since := F.changed_since(st["mark"], new)):
        return
    aside = [aside_name(t) for t in st["tops"]]
    for a, b in zip(new, aside):
        if os.path.isdir(a):
            os.rename(a, b)
    join_links(aside, st["links"])
    say(f"work was done in the joined copy after the last run broke off ({names(since)}). That copy is kept in {names(x for x in aside if os.path.isdir(x))}; "
        "it holds secrets. What you want from it has to be brought over by hand")


# ---------------------------------------------------------------- can these two be joined?

def shared(here_splits: dict, there: dict) -> str:
    """The Move both copies came from: the newest Split record both hold, or ''."""
    return next((m for m in here_splits if m in (there.get("splits") or {})), "")


def split_records(loom) -> dict[str, dict]:
    d = loom.orch / "moves"
    got = {p.stem: F.load(str(p)) for p in d.glob("*.json") if p.name != "pending.json"} if d.is_dir() else {}
    return dict(sorted(((k, v) for k, v in got.items() if v.get("id")), key=lambda x: x[1].get("at", ""), reverse=True))


def offer(loom, here, d: dict) -> tuple[str, list[str], list[str]] | None:
    """(the Move, what changed here, what changed there) when both copies of one Move changed."""
    recs = split_records(loom)
    mid = shared(recs, d.get("there") or {})
    if not mid:
        return None
    mine, theirs = F.changed_since(recs[mid], here.tops), d["there"]["splits"][mid]
    return (mid, mine, theirs) if mine and theirs else None


def why_not(loom, here, d: dict, target: str) -> str:
    if d.get("there") is None:
        return f"there is no copy in {d['folder']} on {target}. Name its folder: `--to {target}:FOLDER`"
    recs = split_records(loom)
    mid = shared(recs, d["there"])
    if not mid:
        return ("these two copies hold no Split record of one Move, so loom can't tell what each side did. A Rejoin can be done once per Move. "
                "Set one copy aside, or update it in place, with a normal Move")
    side = "this copy" if not F.changed_since(recs[mid], here.tops) else f"the copy on {target}"
    return f"{side} hasn't changed since the two parted, so there is nothing to join: do a normal Move from the copy that changed"


def stops_here(loom, here, api) -> list[str]:
    """What must be settled in this copy first. Nothing in it is changed, so loom doesn't settle it itself."""
    out = list(here.stops())
    if not loom.paused():
        out.append("weave isn't paused here: type /weave-pause here first")
    if loom.split:
        out += [f"the Lead of {x.place} is still at work here: close its Session" for x, _ in leads.running(loom, ask=True)]
    for rec in loom.every_record():
        out += [f"a Session may still be running here: {api.session_text(x)}. Wait for it, or close it and run `loom rethread`" for x in api.open_sessions(rec)]
    if S.carried_waiting(loom):
        out.append(f"secret files from the last Move wait to be put back: {S.loom_cmd(loom, 'spool', '--unpack')}")
    return out


def stops_there(sv: dict, target: str) -> list[str]:
    out = [] if sv["paused"] else [f"weave isn't paused on {target}: type /weave-pause there first. loom only reads that copy, so it doesn't pause it"]
    if sv["busy"]:
        out.append(f"on {target}, Sessions may still be running: {names(sv['busy'])}. Close them there and run `loom rethread`")
    return out


def look(loom, here, ssh, folder: str, api, copy: dict | None = None) -> tuple[dict, str]:
    """The other computer's facts and the shared Move. Raises when they can't be joined."""
    ssh.find()
    d = ssh.call("probe", folder=folder, wts=here.specs, docker=False)
    if d["weave"] and api.version not in d["weave"] or not d["weave"]:
        raise SpoolError(f"{ssh.target} has weave {names(sorted(d['weave'])) or 'not installed'} and this computer has {api.version}; make them the same first")
    if not d["git"]:
        raise SpoolError(f"install git on {ssh.target} first")
    if copy:
        if not F.record_of(str(loom.root), copy["base"]):
            raise SpoolError(f"weave holds no record of where this copy and {copy['name']} parted, so it can't tell what each side did. Take what you need from there by hand")
        return d, copy["base"]
    got = offer(loom, here, d)
    if not got:
        raise SpoolError(why_not(loom, here, d, ssh.target))
    return d, got[0]


# ---------------------------------------------------------------- the mirror

def depth(specs: list[str]) -> str:
    """Folders between ours and the project's, so a worktree folder such as `../../wt/x` still lands inside ours."""
    up = max([len([x for x in s.split("/") if x == ".."]) for s in specs] or [0])
    return "/".join(["d"] * max(up - 1, 0))


def tops_in(work: str, name: str, sub: str, specs: list[str]) -> list[str]:
    return F.the_tops(os.path.normpath(os.path.join(work, sub, depth(specs), name)), specs)


def tidy(tops: list[str], kinds: dict[str, str]) -> None:
    """Take out of an earlier run's mirror what is gone there now, or is another kind of thing: a link where a folder belongs
    would lead the files that follow out of the mirror."""
    for i, top in enumerate(tops):
        for base, ds, fs in os.walk(top):
            for n in [*ds, *fs]:
                p = os.path.join(base, n)
                kind = "l" if os.path.islink(p) else "d" if n in ds else "f"
                now = kinds.get(f"{i}/{F.under(p, top)}")
                if now == kind or (now, kind, system.WINDOWS) == ("l", "f", True):
                    continue
                if kind == "d":
                    system.rmtree(p)
                    ds.remove(n)
                else:
                    F.drop(p)


def plain_way(tops: list[str], key: str) -> str:
    """Where a file of the mirror goes. Never through a link, also where this disk takes two names for one that differ there."""
    dest = F.at(tops, key)
    if not B.free_way(tops[int(key.partition("/")[0])], dest):
        raise SpoolError(f"{S.far_label(key)} can't be kept here: its folder is also the name of a link or a file")
    return dest


def mirror(ssh, here, sv: dict, tops: list[str], folder: str, mine: dict, secrets: bool) -> None:
    """The Incoming copy's files here. What this copy has already isn't sent; what an earlier run brought is kept."""
    want, dirs = [], []
    same = {}
    for p, v in mine.items():
        if v[0] == "f":
            same.setdefault(v[5], p)
    tidy(tops, {p: v[0] for p, v in sv["files"].items()})
    for p, v in sv["files"].items():
        dest = plain_way(tops, p)
        if v[0] == "d":
            os.makedirs(dest, exist_ok=True)
            dirs.append((dest, v[3]))
        elif v[0] == "l":
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.lexists(dest):
                F.drop(dest)
            F.make_link(v[4], dest)
        elif not secrets and not F.in_git(p) and S.secretish(p.partition("/")[2]):
            continue
        elif os.path.isfile(dest) and not os.path.islink(dest) and os.path.getsize(dest) == v[2] and F.digest(dest, raw=True) == v[5]:
            continue
        elif v[5] in same and os.path.isfile(src := F.at(here.tops, same[v[5]])) and F.digest(src) == v[5]:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.lexists(dest):
                F.drop(dest)
            Path(dest).write_bytes(F.content(src))
            os.chmod(dest, v[1] | 0o600)
        else:
            want.append(p)
    total, t0, done = sum(sv["files"][p][2] for p in want), [0.0], [0]
    say(f"reading {many(len(want), 'file')} from there, {S.size(total)} …")

    def sink(p, n, read):
        if p not in sv["files"]:
            raise SpoolError("a file nobody asked for arrived")
        dest = plain_way(tops, p)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            F.drop(dest)
        with os.fdopen(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
            while n:
                b = read(min(F.CHUNK, n))
                if not b:
                    raise EOFError
                fh.write(b)
                n -= len(b)
                done[0] += len(b)
                S.progress(done[0], total, t0)
        v = sv["files"][p]
        if F.digest(dest, raw=True) != v[5]:
            F.drop(dest)
            raise SpoolError(f"{S.far_label(p)} changed while it was read. Close what writes it there, then run this again")
        os.utime(dest, ns=(v[3], v[3]))
        os.chmod(dest, v[1] | 0o600)
    if want:
        import time
        t0[0] = time.time()
        if gone := ssh.pull(want, sink, folder=folder, wts=here.specs):
            raise SpoolError(f"{S.far_label(gone[0])} went away while it was read. Run this again")
    B.join_all(tops, sv["repos"])
    for r in sv["repos"]:
        F.at_home(F.at(tops, r["at"]), {"system": sv["system"], "autocrlf": r.get("autocrlf", "")})
        for key in (r["at"], *(w["at"] for w in r["worktrees"])):
            if os.path.lexists(os.path.join(F.at(tops, key), ".git")):
                F.new_sizes(F.at(tops, key))


def lend(tops: list[str], repos: list[dict], here, mid: str = "") -> None:
    """The mirror's repos may read this copy's commits too. Nothing is written in this copy for that."""
    for r in repos:
        store = os.path.join(F.at(here.tops, r["at"]), ".git", "objects")
        if os.path.isdir(store):
            info = os.path.join(F.at(tops, r["at"]), ".git", "objects", "info")
            os.makedirs(info, exist_ok=True)
            T.write(Path(info, "alternates"), store + "\n")
            for ref, sha in F.refs_of(F.at(here.tops, r["at"])).items() if mid else ():       # the snapshots of a split may be in one copy only
                if ref.startswith(f"{F.SPLIT_REFS}{mid}/"):
                    F.git(F.at(tops, r["at"]), "update-ref", ref, sha)


def compare(loom, here, mine: dict, sv: dict, tops: list[str], mid: str, api, secrets: bool) -> D.Diff:
    workspace.forget()
    there = type(loom)(root=tops[0])
    if loom.split != there.split:
        old = "the copy on the other computer" if loom.split else "this copy"
        raise SpoolError(f"one copy keeps a record per repo and the other keeps one for the whole Hub. Run `loom workspace records --apply` in {old} "
                         "first, so both keep them the same way")
    kept = D.Copy(here.tops, mine["files"], mine["repos"], loom)
    incoming = D.Copy(tops, sv["files"], sv["repos"], there, S.plan_files(there))
    return D.Diff(F.record_of(str(loom.root), mid), kept, incoming, api.derived, secrets)


# ---------------------------------------------------------------- the plan, which an agent may run

def plan(loom, a, api) -> None:
    target, folder = S.split_target(a.to)
    folder = S.default_folder(loom, folder)
    here = S.Here(loom)
    here.look()
    with contextlib.closing(S.connect(target, batch=True)) as ssh, tempfile.TemporaryDirectory(prefix="weave-rejoin-") as tmp:
        d, mid = look(loom, here, ssh, folder, api)
        sv = ssh.call("survey", folder=folder, wts=here.specs)
        stops = stops_here(loom, here, api) + stops_there(sv, target)
        tops = tops_in(os.path.realpath(tmp), os.path.basename(d["folder"]), "there", here.specs)
        mine = F.survey(here.tops)
        mirror(ssh, here, sv, tops, folder, mine["files"], secrets=False)
        lend(tops, sv["repos"], here)
        diff = compare(loom, here, mine, sv, tops, mid, api, secrets=False)
        say(f"Plan for a Rejoin: the work in the copy on {target} joins this one (nothing has changed on either computer):")
        clean = cleaner(diff)
        for x in overview(diff):
            say(f"  {clean(x)}")
        for f in diff.env:
            say(f"  asks in the terminal, by setting name: {S.far_label(f)}")
    if stops:
        say("before it can run:")
        for x in stops:
            say(f"  - {x}")
    say("This copy stays as it is until the joined one is built and tested; then it is kept beside it under a dated name. Nothing is pushed.")
    say("the user runs this in their own terminal, once everything above is settled:")
    say(f"  {S.outside_cmd(loom, 'spool', '--to', a.to, '--rejoin', '--go')}")


def cleaner(diff: D.Diff):
    """Takes out the secrets either copy knows: each has its own `.env`."""
    return lambda text: diff.t.loom.clean(diff.k.loom.clean(text))


def overview(diff: D.Diff) -> list[str]:
    out = []
    for p in sorted(diff.names):
        tt, at = diff.t.records[p].tickets(), f"{p.rstrip('/')}: " if p else ""
        by: dict[str, list[str]] = {}
        for (q, tid), x in sorted(diff.take.items()):
            if q == p and x in ("new", INCOMING):
                by.setdefault("finished" if tt[tid].state == "INTEGRATED" else "not finished", []).append(tid)
        out += [f"{at}comes across, {k}: {names(v)}" for k, v in sorted(by.items())]
        if fs := diff.copy[p]:
            out.append(f"{at}plan files only changed there: {names(diff.new_rel(p, f) for f in fs)}")
        if fs := diff.gone[p]:
            out.append(f"{at}deleted there, unchanged here: {names(fs)}")
    for key, r in sorted(diff.t.repos.items()):
        own = [] if key not in diff.k.repos else sorted(
            b for ref, sha in r["refs"].items() if ref.startswith("refs/heads/") and (b := ref[11:]) and sha != diff.base_ref(key, b)
            and sha != diff.k.repos[key]["refs"].get(ref) and b not in diff._ticket_branches(diff.t, key))
        if own:
            out.append(f"branches with commits there{'' if key == '0/.' else ' in ' + key[2:]}: {names(own)}")
        if r["outside"]:
            out.append(f"stays there: your worktrees outside the project, {names(r['outside'])} (their commits come across)")
    if diff.settings:
        out.append(f"settings files only changed there: {names(map(S.far_label, diff.settings))}")
    for it in diff.items:
        out.append(f"you choose: {it.what} · here: {it.kept} · there: {it.incoming}" + (f" · suggested: {'this copy' if it.suggest == KEPT else 'the other copy'}" if it.suggest else ""))
    if n := diff.numbers():
        out += ["new numbers for what arrives, since both copies gave them out:", *(f"  {x}" for x in n)]
    out += [f"changed on both sides, and not committed when they parted: {S.far_label(f)}; this copy's stays, the other goes on a saved branch" for f, *_ in diff.edited_twice()]
    out += diff.notes
    if diff.only_there:
        out.append(f"stays there: {many(len(diff.only_there), 'ignored file')}, different there or only there: {names(map(S.far_label, diff.only_there))}")
    return out


# ---------------------------------------------------------------- the questions

def choose(question: str, keys: dict[str, str], default: str = "") -> str:
    while True:
        try:
            a = input(f"{question} [{'/'.join(k.upper() if v == default else k for k, v in keys.items())}] ").strip().lower()
        except EOFError:
            raise SpoolError("no answer, so nothing was changed. What you answered so far is kept") from None
        if not a and default:
            return default
        if a[:1] in keys:
            return keys[a[:1]]


class NotYet(SpoolError):
    """Something must be settled first, on either computer."""


class Answers:
    """What the user chose, saved at once. An answer counts while both versions are what they were."""

    def __init__(self, path: str, clean):
        self.path, self.clean, self.d = path, clean, F.load(path)

    def get(self, it: D.Item) -> str:
        got = self.d.get(it.key) or {}
        if got.get("fp") == it.fp:
            return got["a"]
        say(f"\n{it.what}: both copies changed it")
        say(f"  this copy:  {it.kept}")
        say(f"  there:      {it.incoming}")
        if getattr(it, "ends", False):
            say("  one side finished it and the other cancelled it, so loom suggests nothing")
        while True:
            a = choose(f"  (k) keep this copy's, (i) take the other{', (d) show the differences' if it.texts else ''}",
                       {"k": KEPT, "i": INCOMING, **({"d": "d"} if it.texts else {})}, it.suggest)
            if a != "d":
                break
            for title, old, x, y in it.texts():
                for line in D.show(title, old, x, y):
                    say("    " + self.clean(line))
        self.put(it.key, it.fp, a)
        return a

    def put(self, key: str, print_: str, a) -> None:
        self.d[key] = {"fp": print_, "a": a}
        F.save(self.path, self.d)

    def env(self, f: str, diff: D.Diff) -> dict[str, str]:
        """One settings file, by name only. No value is shown or saved."""
        key, print_ = f"env:{f}", D.fp(*map(str, (diff.k.files.get(f), diff.t.files.get(f))))
        got = self.d.get(key) or {}
        if got.get("fp") == print_:
            return got["a"]
        rows, out = diff.env[f], {}
        say(f"\n{S.far_label(f)}: both copies changed it" + ("; only names are shown" if rows else "; it may hold secrets, so its text isn't shown"))
        for name, where in (rows or {"": ""}).items():
            label = {"": "different", "only here": "only in this copy", "only there": "only in the other copy"}[where]
            out[name] = choose(f"  {name or 'the whole file'} ({label}): (k) keep this copy's, (i) take the other", {"k": KEPT, "i": INCOMING}, INCOMING if where == "only there" else KEPT)
        self.put(key, print_, out)
        return out


def ask_all(diff: D.Diff, ans: Answers) -> dict[str, dict[str, str]]:
    for it in diff.items:
        it.answer = ans.get(it)
    env = {f: ans.env(f, diff) for f in sorted(diff.env)}
    for f, old, a, b in diff.edited_twice():
        print_ = D.fp(a, b)
        if (ans.d.get(f"seen:{f}") or {}).get("fp") != print_:
            say(f"\n{S.far_label(f)} wasn't committed when the copies parted, and both changed it since. This copy's stays, and the other goes on a saved branch.")
            if old is None:
                say("  (its original wasn't kept, so these are the two versions)")
            for line in D.show(S.far_label(f), old, a, b, 40):
                say("    " + ans.clean(line))
            ans.put(f"seen:{f}", print_, "shown")
    if rows := diff.numbers():
        if (ans.d.get("numbers") or {}).get("fp") != D.fp(*rows):
            say("\nBoth copies gave these numbers to different things. This copy's stay, and what arrives gets new ones:")
            for x in rows:
                say(f"  {x}")
            if not ask("Go on with these numbers?", True):
                raise SpoolError("nothing was changed. Rename one side yourself, or run this again")
            ans.put("numbers", D.fp(*rows), "yes")
    return env


# ---------------------------------------------------------------- the run

def go(loom, a, api, copy: dict | None = None) -> None:
    """`copy`: one of this Live copy's Test copies (ADR-0047), which stays one; without it, the other copy of a Move."""
    target, folder = S.split_target(a.to)
    folder = S.default_folder(loom, folder)
    root = str(loom.root.resolve())
    for w in work_of(root):
        state, journal = os.path.join(w, "state.json"), os.path.join(w, "journal.json")
        st, j = F.load(state), F.load(journal)
        if st.get("stage") == "undoing":
            if started(j):
                let_go(loom, [root], "spool", "--undo-rejoin")
                rename_all(journal, j)
                say("the undo that broke off is finished now")
            system.rmtree(w, ignore_errors=True)
        elif st.get("stage") == "swapping" and finished(j):     # only the last note is missing, and work may have been done here since
            for tops, links in j["links"]:
                join_links(tops, links)
            st["stage"] = "swapped"
            F.save(state, st)
        elif st.get("stage") == "swapping":
            take_back(journal)
            keep_later_work(st)
            F.save(state, {**st, "stage": "building", "mark": None})
        if st.get("stage") == "swapped" and st.get("to") != a.to:
            raise SpoolError(f"the Rejoin with {st['to']} isn't finished: run this first: {S.outside_cmd(loom, 'spool', '--to', st['to'], '--rejoin', '--go')}")
        workspace.forget()
        loom = type(loom)(root=root)            # another copy may be in place now
        if st.get("stage") == "swapped":
            say("the joined copy is in place already; finishing")
            with contextlib.closing(S.connect(target, batch=False, log=Path(w, "log.txt"))) as ssh:
                return finish(loom, ssh, w, st)
    if not split_records(loom):
        raise SpoolError("this copy holds no Split record of a Move, so there is nothing to compare with. A Rejoin can be done once per Move")
    here = S.Here(loom)
    here.look()
    if stops := stops_here(loom, here, api):
        raise SpoolError("not yet:\n" + "\n".join(f"  - {x}" for x in stops))
    with contextlib.closing(S.connect(target, batch=False)) as ssh:
        say(f"connecting to {target} (ssh may ask you to sign in) …")
        d, mid = look(loom, here, ssh, folder, api, copy)
        work = f"{root}.rejoin-{mid}"
        need = here.total()[1] * 2
        if (free := shutil.disk_usage(os.path.dirname(root)).free) < need * 1.1:
            raise SpoolError(f"a Rejoin builds beside this copy and needs about {S.size(need)}; {S.size(free)} is free")
        os.makedirs(work, mode=0o700, exist_ok=True)
        os.chmod(work, 0o700)
        ssh.log = Path(work, "log.txt")
        try:
            join(loom, here, ssh, d, mid, work, a.to, folder, api, copy)
        except (SpoolError, F.Far, *api.error, KeyboardInterrupt, OSError) as exc:
            stage = F.load(os.path.join(work, "state.json")).get("stage")
            if isinstance(exc, NotYet) and not os.path.isdir(os.path.join(work, "there")):
                system.rmtree(work, ignore_errors=True)
                raise
            why = "you stopped it" if isinstance(exc, KeyboardInterrupt) else exc.strerror + (f": {exc.filename}" if exc.filename else "") if isinstance(exc, OSError) and exc.strerror else str(exc)
            raise SpoolError(f"the Rejoin stopped: {why}\n" + (
                f"  - the joined copy is in place, but the copy on {target} isn't a Test copy yet. Run the same command again to finish\n" if stage == "swapped" else
                "  - this copy is as it was, and nothing was changed on the other computer\n"
                "  - running the same command again carries on, and asks only about what changed meanwhile\n"
                f"  - {work} holds what was read, secrets included. If you give up, delete it: {system.deleting([work])}\n")
                + f"  - what ssh said is in {ssh.log} (only you can read it)") from None


def plain(survey: dict) -> dict:
    """What must stay the same while a Rejoin runs."""
    return {k: [v[0], v[2], v[3], v[4]] for k, v in survey["files"].items() if v[0] != "d" and not (F.in_git(k) and k.endswith("/index"))}


def work_in(survey: dict) -> dict:
    """The work in a copy, without what loom and git write again when they are only asked."""
    rec = lambda k: k.partition("/.orchestrator/")[2]  # noqa: E731
    return {"worktrees": [w["at"] for r in survey["repos"] for w in r["worktrees"]],
            "files": {k: v for k, v in plain(survey).items() if not F.in_git(k) and (
                      not rec(k) or rec(k) == "events.jsonl" or (rec(k).startswith(("features/", "tasks/", "todo/")) and not D.TICKET_SESSION.fullmatch(rec(k))))},
            "repos": {r["at"]: [{x: y for x, y in r["refs"].items() if x.startswith(("refs/heads/", "refs/tags/"))}, r["stashes"]] for r in survey["repos"]}}


def later_work(was: dict, now: dict) -> list[str]:
    """What was done in the Incoming copy after it was read, in words."""
    a, b = was["files"], now["files"]
    wts, seen = {*was["worktrees"], *now["worktrees"]}, {}
    out, files = [], []
    for k in sorted({k for k in {*a, *b} if a.get(k) != b.get(k)}):
        if wt := next((w for w in wts if k.startswith(w + "/")), ""):       # a checkout: its files follow its branch, so only how many
            seen[wt] = seen.get(wt, 0) + 1
            continue
        rec = k.partition("/.orchestrator/")
        if m := D.TICKET_FILE.fullmatch(rec[2]):
            out.append(f"Ticket {rec[0][2:] + ': ' if len(rec[0]) > 1 else ''}{m['f']}/{int(m['n']):02d}")
        elif not rec[2]:
            files.append(S.far_label(k))
        elif rec[2] != "events.jsonl" and not D.TICKET_REC.fullmatch(rec[2]):
            files.append(k.partition("/")[2])
    out += [f"branches{'' if k == '0/.' else ' in ' + k[2:]}" for k in sorted({*was["repos"], *now["repos"]}) if was["repos"].get(k) != now["repos"].get(k)]
    if files:
        out.append(names(files))
    out += [f"{many(n, 'file')} in the worktree {os.path.basename(w)}" for w, n in sorted(seen.items())]
    return list(dict.fromkeys(out)) or (["weave's history"] if a != b else [])


def join(loom, here, ssh, d: dict, mid: str, work: str, to: str, folder: str, api, copy: dict | None = None) -> None:
    state = os.path.join(work, "state.json")
    F.save(state, {"id": mid, "to": to, "stage": "reading", "at": today()})
    say("listing both copies …")
    sv = ssh.call("survey", folder=folder, wts=here.specs)
    if stops := stops_there({**sv, "paused": sv["paused"] or bool(copy)}, ssh.target):
        raise NotYet("not yet:\n" + "\n".join(f"  - {x}" for x in stops))
    mine = F.survey(here.tops)
    there = tops_in(work, os.path.basename(d["folder"]), "there", here.specs)
    mirror(ssh, here, sv, there, folder, mine["files"], secrets=True)
    lend(there, sv["repos"], here, mid)
    diff = compare(loom, here, mine, sv, there, mid, api, secrets=True)
    clean = cleaner(diff)
    for x in overview(diff):
        say(f"  {clean(x)}")
    ans = Answers(os.path.join(work, "answers.json"), clean)
    env = ask_all(diff, ans)

    say("\nbuilding the joined copy beside this one …")
    F.save(state, {"id": mid, "to": to, "stage": "building", "at": today()})
    b, tops, saved, again = assemble(loom, here, mine, diff, env, ans, work, api)
    new = b.loom
    if not copy:                        # the records of this copy's Test copies stay: each says where the two parted
        for m in [mid, *split_records(new)]:
            F.drop_snapshots([b.path(k) for k in b.shared], m)
        system.rmtree(new.orch / "moves", ignore_errors=True)

    # both copies must still be what was read; then only renames are left
    if plain(F.survey(here.tops, False)) != plain(mine):
        raise SpoolError("this copy changed while the joined one was built. Close what writes in it")
    if plain(ssh.call("survey", folder=folder, wts=here.specs, hashes=False)) != plain(sv):
        raise SpoolError(f"the copy on {ssh.target} changed while the joined one was built. Close what writes in it there")
    F.save(os.path.join(work, "read.json"), work_in(sv))
    st = {"id": mid, "to": to, "stage": "swapping", "at": today(), "folder": folder, "wts": here.specs, "there": sv["tops"], "back": here.tops[0],
          "closing": report(b, diff, saved, again, here), "copy": bool(copy)}
    let_go(loom, here.tops, "spool", "--to", to, "--rejoin", "--go")
    swap(work, here, tops, mine["repos"], F.survey(tops, False)["repos"], st)
    finish(type(loom)(root=here.tops[0]), ssh, work, st)


def assemble(loom, here, mine: dict, diff: D.Diff, env: dict, ans: Answers, work: str, api) -> tuple[B.Build, list[str], list[str], dict]:
    """The joined copy, built and tested in a folder of its own: (its Build, its folders, saved branches, plans to approve again)."""
    name = os.path.basename(here.tops[0])
    tops = tops_in(work, name, "new", here.specs)
    system.rmtree(os.path.join(work, "new"), ignore_errors=True)
    for i, (x, y) in enumerate(zip(here.tops, tops)):
        if os.path.isdir(x):
            B.copy_tree(x, y, i == 0)
    B.join_all(tops, mine["repos"])
    for rec in loom.every_record():         # made for this copy, so a Move leaves it behind, but it is this copy that goes on
        for n in ("claude-settings.json", "copy.json", "copies.json", "COPY.md"):
            if (f := rec.orch / n).exists():
                B.copy_file(f, Path(tops[0], os.path.relpath(f, here.tops[0])))
    workspace.forget()
    new = type(loom)(root=tops[0])
    for rec in new.every_record():
        (rec.orch / "claims").mkdir(exist_ok=True)
    b = B.Build(diff, new, tops, api, say, ans.get)
    b.bring()
    if bad := b.fetch():
        if not ask(f"loom couldn't fetch from the remote of {names(bad)}, so it knows only what the two copies last saw of it. Go on?"):
            raise SpoolError("nothing was changed. Connect to the network, or sign in to git, then run this again")
    for it in b.questions():
        it.answer = ans.get(it)
    saved = b.all()
    new = b.loom = type(loom)(root=tops[0])
    b.recs = {p: r for r in new.every_record() for p in ["" if r is new else r.root.relative_to(new.root).as_posix() + "/"]}
    b.settings(env)
    again = b.record()
    b.finish_records()
    b.drop_refs()
    for key in b.t.repos:
        if os.path.isdir(os.path.join(b.path(key), ".git")) and F.git(b.path(key), "fsck", "--connectivity-only", "--no-dangling", check=False) is None:
            raise SpoolError(f"git fsck found something missing in {'the joined copy' if key == '0/.' else key[2:]}, so it wasn't put in place")
    for r in F.survey(tops, False)["repos"]:         # or git on Windows calls joined text files changed that aren't
        for key in (r["at"], *(w["at"] for w in r["worktrees"])):
            F.new_sizes(F.at(tops, key))
    return b, tops, saved, again


def report(b: B.Build, diff: D.Diff, saved: list[str], again: dict[str, list[str]], here) -> list[str]:
    """What to tell the user at the end. Written down first, so a second run can still say it."""
    out = []
    at = lambda p: f"{p.rstrip('/')}: " if p else ""  # noqa: E731
    came = [f"{at(p)}{diff.names[p].ticket(i)}" for p, i in sorted(diff.take) if diff.chosen(p, i) in ("new", INCOMING)]
    if came:
        out.append(f"Tickets that came across: {names(came, 20)}")
    for (side, p, tid), why in sorted(b.misfits.items()):
        out.append(f"back to REWORK: {at(p)}{diff.names[p].ticket(tid) if side == 't' else tid}: {why.splitlines()[0]}")
    out += [f"your own commit that didn't fit: {x}. It is on {b.where(key, c)}" for c, (key, x) in b.left.items()]
    out += [f"approve this plan again, it now mixes both copies' work: {at(p)}{f}" for p, fs in sorted(again.items()) for f in fs]
    out += [f"saved branch: {x}" for x in saved]
    out += [x for x in dict.fromkeys(b.notes + diff.notes)]
    if diff.only_there:
        out.append(f"only in the other copy, and not brought: {names(map(S.far_label, diff.only_there), 40)}")
    clean = cleaner(diff)
    return [clean(b.loom.clean(x)) for x in out]


def let_go(loom, tops: list[str], *args: str) -> None:
    """Windows renames no folder that a program or a terminal has open, so look before the first one is renamed."""
    if not system.WINDOWS:
        return
    os.chdir(os.path.dirname(tops[0]))
    for t in filter(os.path.isdir, tops):
        try:
            os.rename(t, t + ".moving")
            os.rename(t + ".moving", t)
        except OSError:
            raise SpoolError(f"a program or a terminal has {t} open. Close what works in it, your agent's app too, then run this in a PowerShell "
                             f"opened elsewhere: {S.outside_cmd(loom, *args)}") from None


def swap(work: str, here, tops: list[str], old_repos: list[dict], new_repos: list[dict], st: dict) -> None:
    """The Kept copy's folders to a dated name, and the joined ones into their places."""
    links = lambda rs: [[r["at"], w["at"], w["name"]] for r in rs for w in r["worktrees"]]  # noqa: E731
    before = [F.free_name(t) for t in here.tops]
    steps = [[a, b] for a, b in zip(here.tops, before) if os.path.isdir(a)] + [[a, b] for a, b in zip(tops, here.tops) if os.path.isdir(a)]
    for key in here.skipped:                # installed dependencies stay with the project
        i, _, rel = key.partition("/")
        steps.append([os.path.join(before[int(i)], rel), os.path.join(here.tops[int(i)], rel)])
    st.update(before=before, tops=here.tops, new=tops, mark=mark(tops), links=links(new_repos), old_links=links(old_repos))
    state, journal = os.path.join(work, "state.json"), os.path.join(work, "journal.json")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(journal)                  # an older one would put the wrong things back
    F.save(state, st)
    say(f"putting it in place. If this breaks off and {here.tops[0]} is missing, run: "
        f"{put_back_cmd(work)}")
    j = {"steps": steps, "links": [[here.tops, st["links"]], [before, st["old_links"]]], "links_before": [[here.tops, st["old_links"]], [tops, st["links"]]]}
    try:
        rename_all(journal, j)
        for r in new_repos:
            if F.git(F.at(here.tops, r["at"]), "status", "--porcelain", check=False) is None:
                raise SpoolError("git can't read the joined copy in its new place")
        st["stage"] = "swapped"
        F.save(state, st)
    except BaseException:
        take_back(journal)
        F.save(state, dict(st, stage="building"))
        raise


def put_back_cmd(work: str) -> str:
    me = os.path.abspath(__file__)
    return system.loom(me, work) if system.WINDOWS else system.join([sys.executable, me, work])


def mark(tops: list[str]) -> dict:
    """How the result looks just before it is put in place, so that work done in it later is noticed."""
    sv = F.survey(tops)
    keys = [r["at"][2:] + "/" for r in sv["repos"] if r["at"].startswith("0/") and r["at"] != "0/." and os.path.isdir(os.path.join(F.at(tops, r["at"]), ".orchestrator"))]
    return {"repos": {r["at"]: {"refs": r["refs"]} for r in sv["repos"]}, "events": F.event_count(tops[0]), "records": {k: F.event_count(os.path.join(tops[0], k)) for k in keys},
            "files": {k: [v[2], v[5] if v[0] == "f" else "link:" + v[4]] for k, v in sv["files"].items() if v[0] != "d" and not F.in_git(k)}}


def finish(loom, ssh, work: str, st: dict) -> None:
    """The joined copy is in place: remember how to undo it, lock the other one, tidy up. Safe to run twice."""
    orch = loom.orch
    if not F.load(str(orch / "rejoin.json")).get("id") == st["id"]:
        F.save(str(orch / "rejoin.json"), {k: st[k] for k in ("id", "at", "tops", "before", "links", "old_links", "mark")})
        if not st.get("copy"):
            F.save(str(orch / "move.json"), {"id": st["id"], "role": "new", "at": st["at"], "checked": True, "from": ssh.target})
    if st.get("copy"):
        system.rmtree(work, ignore_errors=True)
        say(f"\ndone: the work from {ssh.target} is joined into {loom.root}. weave is paused here. Nothing was pushed")
        for x in st["closing"]:
            say(f"  {x}")
        say(f"  this copy as it was is in {names(b for b in st['before'] if os.path.isdir(b))}. It holds secrets; delete it once the joined copy works")
        return say(f"To go back to how this copy was: {S.outside_cmd(loom, 'spool', '--undo-rejoin')}")
    ssh.find()
    sv = ssh.call("survey", folder=st["folder"], wts=st["wts"], hashes=False)
    if sv["busy"]:
        raise SpoolError(f"the joined copy is in place, but on {ssh.target} Sessions may still be running: {names(sv['busy'])}. Close them there, run `loom rethread`, "
                         "then run this command again")
    later = later_work(F.load(os.path.join(work, "read.json")), json.loads(json.dumps(work_in(sv))))
    ssh.call("lock", id=st["id"], folder=st["folder"], wts=st["wts"], at=today(), to=F.platform.node() or "the other computer", back=st["back"], repos=[r["at"] for r in sv["repos"]],
             copy={"kind": copies.TEST, "id": copies.new_id(), "name": ssh.target, "at": today(), "refreshed": today(), "secrets": True,
                   "live": {"name": F.platform.node(), "to": "", "folder": st["back"]}})
    workspace.forget()
    with contextlib.suppress(Exception):    # it shows paths, so it is drawn again where the project lives; the result doesn't depend on it
        for rec in loom.every_record():
            rec.rebuild(promote=False)
    system.rmtree(work, ignore_errors=True)
    t = ssh.target
    say(f"\ndone: the work from {t} is joined into {loom.root}. weave is paused here. Nothing was pushed")
    for x in st["closing"]:
        say(f"  {x}")
    say("\nNext:")
    say("  1. Open this project in your coding app and type /weave-run")
    say("  2. Check that the app starts. Databases weren't joined: this copy's are in use")
    before = [b for b in st["before"] if os.path.isdir(b)]
    say(f"  3. This copy as it was is in {names(before)}. It holds secrets. Once the joined copy works: {system.deleting(before)}")
    if later:
        say(f"  4. Don't delete the copy on {t}: it changed after it was read, and that work isn't in the joined copy: {names(map(loom.clean, later), 20)}. That copy is a Test copy now, and it stays as it is")
    else:
        say(f"  4. The copy on {t} is a Test copy now. First look there for what is named above as only there. Then delete it on {t}: "
            f"{system.deleting(st['there'], windows=ssh.windows)}")
    say(f"To go back to how this copy was: {S.outside_cmd(loom, 'spool', '--undo-rejoin')}")


# ---------------------------------------------------------------- undo

def undo(loom, api) -> None:
    S.need_terminal("loom spool --undo-rejoin")
    root = str(loom.root.resolve())
    for w in work_of(root):
        stage, j = F.load(os.path.join(w, "state.json")).get("stage"), F.load(os.path.join(w, "journal.json"))
        if stage == "undoing" and finished(j):
            for tops, links in j["links"]:
                join_links(tops, links)
            system.rmtree(w, ignore_errors=True)
            say("the undo that broke off is finished now: this copy is as it was before the Rejoin")
            return
        if stage == "undoing":
            take_back(os.path.join(w, "journal.json"))
            system.rmtree(w, ignore_errors=True)
            workspace.forget()
            loom = type(loom)(root=root)
        elif stage == "swapped" or (stage == "swapping" and started(j)):
            raise SpoolError("this Rejoin isn't finished yet: run its command again first, then undo it")
    r = F.load(str(loom.orch / "rejoin.json"))
    if not r.get("id"):
        raise SpoolError("there is no Rejoin to undo in this copy")
    tops, before = r["tops"], r["before"]
    if tops[0] != root:
        raise SpoolError(f"this project has moved since its Rejoin, from {tops[0]}. Put it back there first")
    if not os.path.isdir(before[0]):
        raise SpoolError(f"{before[0]} is gone, so there is nothing to go back to")
    rows = [x for rec in loom.every_record() for x in api.open_sessions(rec)]
    if rows:
        raise SpoolError("a Session is still running. Wait for it, or close it:\n" + "\n".join(f"  {api.session_text(x)}" for x in rows))
    since = F.changed_since(r["mark"], tops)
    if since:
        say(f"warning: work has been done since the Rejoin: {names(since)}")
        say("Undo sets that work aside with the joined copy. It isn't deleted, but weave can't bring it back into the old one.")
    if not ask("Go back to how this copy was before the Rejoin?", default=not since):
        say("nothing was changed")
        return
    aside = [aside_name(t) for t in tops]
    now = [[y["at"], w["at"], w["name"]] for y in F.survey(tops, False)["repos"] for w in y["worktrees"]]
    here = S.Here(loom)
    here.look()
    steps = [[a, b] for a, b in zip(tops, aside) if os.path.isdir(a)] + [[a, b] for a, b in zip(before, tops) if os.path.isdir(a)]
    for key in here.skipped:
        i, _, rel = key.partition("/")
        if int(i) < len(tops) and os.path.isdir(os.path.dirname(os.path.join(before[int(i)], rel))) and not os.path.lexists(os.path.join(before[int(i)], rel)):
            steps.append([os.path.join(aside[int(i)], rel), os.path.join(tops[int(i)], rel)])
    let_go(loom, tops, "spool", "--undo-rejoin")
    work = f"{root}.rejoin-{r['id']}"
    os.makedirs(work, mode=0o700, exist_ok=True)
    journal = os.path.join(work, "journal.json")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(journal)
    F.save(os.path.join(work, "state.json"), {"stage": "undoing"})
    say(f"putting it back. If this breaks off and {tops[0]} is missing, run: {put_back_cmd(work)}")
    try:
        rename_all(journal, {"steps": steps, "links": [[tops, r["old_links"]], [aside, now]], "links_before": [[tops, now], [before, r["old_links"]]]})
    except BaseException:
        take_back(journal)
        system.rmtree(work, ignore_errors=True)
        raise
    system.rmtree(work, ignore_errors=True)
    say(f"this copy is as it was before the Rejoin. The joined one is in {names(x for x in aside if os.path.isdir(x))}; it holds secrets, so delete it when you're sure")
    say("The other computer's copy is still a Test copy. As long as both keep their Split record, a Rejoin can be done again")
