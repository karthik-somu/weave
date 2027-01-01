"""switch: make, refresh and remove Test copies, and choose which copy is the Live one (v0.33, ADR-0047). Standard library only.

Everything goes the way of a Move (spool.py): one checked delivery, over the user's ssh or beside this folder. The Live copy keeps the
list of its Test copies in `.orchestrator/copies.json`; what the user chose for this computer is in `~/.weave/copies.json`.
Printed are file names, counts and fixed text, never what is in a file.

  .orchestrator/copies.json   {copies: [{name, id, to, folder, wts, base, at, refreshed, secrets, history}]}
                              `secrets`: the files the user approved by name; `history`: what git holds that they called safe
  ~/.weave/copies.json        {folders: {computer: parent folder}, auto: [projects refreshed by themselves], default: test|move, main: yes|no}
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
import uuid
from pathlib import Path

import copies as C
import helper
import live
import mark
import shown
import spool as S
import spool_far as F
import wtsetup
from spool import SpoolError, ask, many, names, say, today

RUN_TIME = 3600                 # seconds for one command of `--run`
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")
IN_CONFIG = r"^(remote\..*\.(push)?url|url\..*|http\..*extraheader|http\.extraheader|http\.(.*\.)?proxy|remote\..*\.proxy)$"


# ---------------------------------------------------------------- what is kept

def list_file(loom) -> str:
    return str(loom.orch / "copies.json")


def listed(loom) -> list[dict]:
    return F.load(list_file(loom)).get("copies", [])


def entry(loom, name: str) -> dict:
    if got := next((c for c in listed(loom) if c["name"] == name), None):
        return got
    have = names(c["name"] for c in listed(loom))
    raise SpoolError(f"there is no Test copy called {name}" + (f"; there are {have}" if have else "") + ". `weave copies` lists them")


def keep(loom, e: dict | None, gone: str = "") -> None:
    """Write one Test copy into the list, or take the one called `gone` out."""
    d = F.load(list_file(loom))
    rows = [c for c in d.get("copies", []) if c["name"] != gone]
    if e:
        at = next((i for i, c in enumerate(rows) if c["name"] == e["name"]), len(rows))
        rows[at:at + 1] = [e]
    F.save(list_file(loom), {**d, "copies": rows})


def slug(target: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", target.split("@")[-1].lower()).strip("-")[:30] or "copy"


def free(loom, name: str) -> str:
    """This name, or the next one that no copy has."""
    have, n, x = {c["name"] for c in listed(loom)}, 2, name
    while x in have:
        x, n = f"{name}-{n}", n + 1
    return x


def own(loom) -> dict:
    """What the Live copy says of itself. The first copy ever made of a project gives it a name and an id."""
    if not C.state(loom):
        F.set_copy(str(loom.root), [], {"kind": C.LIVE, "id": C.new_id(), "name": "first", "at": today()})
    return C.state(loom)


def live_here(loom) -> dict:
    """The Live copy as the note of a Test copy names it."""
    c = own(loom)
    return {"name": F.platform.node(), "called": c["name"], "id": c["id"], "to": "", "folder": F.slash(str(loom.root)), "marks": mark.marks_of(c)}


def tell(loom, ssh, e: dict) -> None:
    """A copy that was made before the last switch still names the old Live copy."""
    if e.get("told", own(loom)["id"]) != own(loom)["id"]:
        ssh.call("told", folder=e["folder"], copy=e["id"], live=live_here(loom))
        keep(loom, {**e, "told": own(loom)["id"]})
        e["told"] = own(loom)["id"]


def as_test(loom, here, c: dict, mid: str, to: str = "", folder: str = "") -> dict:
    """This copy as the new Live copy lists it. `to`: how that one reaches it, when it is known."""
    return {"name": free(loom, c["name"]), "id": c["id"], "to": to, "folder": folder or F.slash(str(loom.root)), "wts": here.specs, "base": mid,
            "at": c["at"], "refreshed": now(), "secrets": split_files(loom, here)[1]}


def mine_file() -> Path:
    return Path.home() / ".weave" / "copies.json"


def mine() -> dict:
    return F.load(str(mine_file()))


def set_mine(**new) -> None:
    mine_file().parent.mkdir(parents=True, exist_ok=True)
    F.save(str(mine_file()), {**mine(), **new})


def set_folder(text: str) -> None:
    """`--folder COMPUTER:PARENT`: where Test copies go on that computer."""
    target, parent = S.split_target(text)
    if not parent:
        raise SpoolError("`--folder` takes COMPUTER:FOLDER, the folder that Test copies go into there")
    set_mine(folders={**mine().get("folders", {}), target: parent.rstrip("/\\")})
    say(f"Test copies on {'this computer' if target == S.HERE else target} go into {parent}")


# ---------------------------------------------------------------- what goes over, and what stays

def secret_names(rels) -> list[str]:
    """Names that say a file holds secrets. Example files are made to be shared."""
    return helper.secret_looking(wtsetup.secret_names(list(rels)))


def split_files(loom, here) -> tuple[set[str], list[str]]:
    """(what stays here: all that git ignores but for weave's record, and secret files git doesn't track; which of those are secret files)."""
    kinds = {f"{i}/{r}": v[0] for i, w in enumerate(here.walks) if w for r, v in w["files"].items() if not F.in_git(r)}
    kinds.update({k: "f" for k in here.unreadable if not F.in_git(k)})        # an agent can't read what `loom selvage --on` hides, and that stays here anyway
    kids = [r.root.relative_to(loom.root).as_posix() + "/" for r in loom.every_record()[1:]]
    private = re.compile(r"(^|/)\.orchestrator/(carried(/|\.json$|$)|moves/|move-note)")
    rel = lambda k: k.partition("/")[2]  # noqa: E731
    ours = {k for k in kinds if F.weaves(rel(k), kids)}
    out = F.ignored(here.tops, [k for k in kinds if k not in ours])
    held = secret_names([k for k in kinds if kinds[k] != "d" and k not in ours])
    held = [k for k in held if k in out or not F.tracked(here.tops, k)]
    stays = out | set(held) | {k for k in ours if private.search(rel(k))}
    tops = {f"{k.removesuffix('/.')}/x" for key, wts in here.repos.items() for k in (key, *wts)}          # a Hub's git ignores its Child repos, and they do go
    return stays - above({k for k in kinds if k not in stays} | tops), sorted(held)


def above(keys) -> set[str]:
    """The folders these files are in."""
    return {k[:i] for k in keys for i in range(len(k)) if k[i] == "/"}


def in_history(here) -> list[str]:
    """Secrets that would go over inside a repo: files git tracks or once did, and passwords in a remote's address."""
    out = []
    for key in [*here.repos, *here.submodules()]:
        path = Path(F.at(here.tops, key))
        at = "" if key == "0/." else S.far_label(key) + ": "
        now = [x for k in (key, *here.repos.get(key, [])) for x in (F.git(F.at(here.tops, k), "ls-files", "-z", check=False) or "").split("\0")]
        found = {*secret_names(now), *helper.secrets_in(path, ["--all", "--reflog"], [])}
        out += [f"{at}{n} (in git)" for n in sorted(found)]
        for line in (F.git(path, "config", "--local", "--get-regexp", IN_CONFIG, check=False) or "").splitlines():
            name, _, value = line.partition(" ")
            if "extraheader" in name.lower() or re.search(r"://[^/@\s]*:[^/@\s]+@", name + " " + value) or any(len(x) >= 20 and re.search(r"\d", x) for x in re.findall(r"https?://([^/@\s]+)@", name + " " + value)):
                out.append(f"{at}a password or token in the git setting {re.sub(r'://.*@', '://…@', name)}")
    return out


def for_the_user(why: str) -> None:
    """Stop here when an agent runs this: `why` says what only the user may settle."""
    if not S.person():
        raise SpoolError(f"{why}. Only the user settles that: run the same command yourself, in your own terminal. Nothing was changed")


def choose(loom, here, e: dict, ask_more: bool) -> list[str]:
    """Set what stays behind, and return the secret files that go: those the user approved by name for this copy."""
    held, fine = split_files(loom, here)[1], set(e.get("secrets", []))
    yes = F.load(list_file(loom)).get("approved", {})             # once for each project and computer
    if ask_more:
        fine |= {k for k in yes.get(e["to"], []) if k in held}
    if ask_more and (new := [k for k in held if k not in fine]):
        for_the_user(f"these secret files go only if approved by name: {names(map(S.far_label, new))}")
        said = {k for k in new if ask(f"Copy {S.far_label(k)} to {place(e)}?")}
        fine |= said
        d = F.load(list_file(loom))
        F.save(list_file(loom), {**d, "approved": {**yes, e["to"]: sorted({*yes.get(e["to"], []), *said})}})
    go = [k for k in held if k in fine]
    here.stay = lambda: split_files(loom, here)[0] - set(go) - above(go)      # looked at again for every listing: a new `.env` stays too
    here.leave = here.stay()
    return go


def place(e: dict) -> str:
    return "this computer" if e["to"] == S.HERE else e["to"]


def staying(here, go: list[str]) -> list[str]:
    """What stays behind, for the plan: secret files by name, the rest by how many."""
    left = sorted(k for k in here.leave if "/.orchestrator/" not in k and not os.path.isdir(F.at(here.tops, k)))
    held = [k for k in left if secret_names([k])]
    out = [f"stays behind: {names(map(S.far_label, held))}. A test that needs one: add `--secrets`, and the user approves each file"] if held else []
    if rest := len(left) - len(held):
        out.append(f"stays behind: {many(rest, 'other file')} that git ignores")
    return out


# ---------------------------------------------------------------- make one

def make(loom, a, api) -> None:
    target, folder = S.split_target(a.to)
    name = a.name or ("beside" if target == S.HERE else slug(target))
    if not NAME.fullmatch(name):
        raise SpoolError("a copy's name has small letters, digits and `-` only")
    if any(c["name"] == name for c in listed(loom)):
        raise SpoolError(f"there is already a Test copy called {name}. Bring it up to date with `weave copies refresh {name}`, or give this one a `--name`")
    if not folder:
        parent = mine().get("folders", {}).get(target)
        if not parent:
            raise SpoolError(f"weave doesn't know where Test copies go on {target}. Ask the user for a folder, then: weave copies folder {target}:FOLDER")
        folder = f"{parent}/{loom.root.name}"
    e = {"name": name, "id": C.new_id(), "to": target, "folder": folder, "at": today()}
    here, go = prepared(loom, e, a.secrets)
    with contextlib.closing(S.connect(target, batch=not S.terminal())) as ssh:
        d, stops, lines = S.far_plan(loom, here, ssh, folder, None, api)
        if d["there"] is not None:
            stops, lines = [x for x in stops if "another project" not in x], []
            beside = f", or the folder of its worktrees ({names(w for w in here.specs)}, seen from it)," if here.specs else ""
            stops.append(f"{d['folder']}{beside} is already there, and weave touches no folder it didn't make. Name one in another parent folder: `--to {target}:FOLDER`")
        if not a.go:
            say(f"Plan for a Test copy called {name} on {target}, in {d['folder']} (nothing has changed yet):")
            n = len(here.listing())
            for x in [f"copies: {many(n, 'file')} that git tracks, with uncommitted edits", *(f"copies, as you approved: {S.far_label(k)}" for k in go), *staying(here, go), *lines]:
                say(f"  {x}")
        if stops:
            raise SpoolError("before it can be made:\n" + "\n".join(f"  - {x}" for x in stops))
        if not a.go:
            say("Work here goes on meanwhile. To make it:")
            return say("  " + S.loom_cmd(loom, "spool", "--to", a.to, "--test", *(["--name", a.name] if a.name else []), *(["--secrets"] if a.secrets else []), "--go"))
        put(loom, here, ssh, d, e, "", go)
    say(f"done: the Test copy {name} is on {target}, in {d['folder']}, checked. Work goes on here, in the Live copy")
    for x in staying(here, go):
        say(x)
    say("Keep the Live copy on the computer you mainly use, so that it is never out of reach")
    if here.skipped:
        say(f"Install its packages there before you test ({names(map(S.far_label, here.skipped))} stayed here): `weave copies set-up` in {d['folder']} runs the project's own setup steps")


def prepared(loom, e: dict, ask_more: bool):
    """This copy, looked at, with what stays behind settled. Refuses a copy that would take secrets along unseen."""
    loom.ensure_gitignore()
    (loom.orch / "moves").mkdir(mode=0o700, exist_ok=True)
    here = S.Here(loom)
    here.look()
    here.leave = split_files(loom, here)[0]
    if stops := here.stops():
        raise SpoolError("not yet:\n" + "\n".join(f"  - {x}" for x in stops))
    go = choose(loom, here, e, ask_more)
    if new := [x for x in in_history(here) if x not in e.get("history", [])]:
        for_the_user(f"git itself holds what looks like secrets, and a copy takes it along: {names(new, 20)}")
        say("git takes this along: " + names(new, 20))
        if not ask("Are these safe to copy (test keys, no real ones)?"):
            raise SpoolError("nothing was copied")
        e["history"] = [*e.get("history", []), *new]
    return here, go


def put(loom, here, ssh, d: dict, e: dict, how: str, go: list[str], docker: str | None = None) -> dict:
    """Deliver this copy's work to a Test copy, and write down where the two part."""
    mid = uuid.uuid4().hex[:12]
    own(loom)
    e.update(folder=d["folder"], wts=here.specs, secrets=go)
    state = {"kind": C.TEST, "id": e["id"], "name": e["name"], "docker": e["name"] if docker is None else docker, "at": e["at"], "refreshed": now(), "secrets": bool(go), "base": mid,
             "others": [x for x in listed(loom) if x["id"] != e["id"]],         # for when this copy is lost
             "live": live_here(loom), "beside": e["to"] == S.HERE}
    base, records = here.stay, {f"0/.orchestrator/moves/{mid}.json", "0/.orchestrator/moves"}
    here.stay = lambda: base() - records               # of weave's records of copies, only the one of this copy goes along
    row = {**{k: v for k, v in e.items() if k not in ("brought", "lost", "live")}, "base": mid, "refreshed": state["refreshed"], "system": here.far, "told": own(loom)["id"]}
    try:
        got = S.deliver(loom, here, ssh, d, mid, how, state, tidy=e.get("base", ""))
    except BaseException:
        if arrived(ssh, e, mid):
            keep(loom, row)
        else:
            S.forget(loom, here, mid)
        raise
    F.drop_records(str(loom.root), here.tops, list(here.repos), mid, got["ends"])
    keep(loom, row)
    return got


def arrived(ssh, e: dict, mid: str) -> bool:
    """After a break: did that copy take over what was sent all the same? Only the answer was lost then. Not when it can't be asked:
    a copy that did take it over says so itself, the next time it is looked at."""
    with contextlib.suppress(SpoolError, F.Far, OSError, ValueError, KeyboardInterrupt):
        return ssh.call("state", id=mid, folder=e["folder"], wts=e.get("wts", []))["copy"].get("base") == mid
    return False


def now() -> str:
    return F.time.strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- refresh and remove

def reach(e: dict, to: str = "", **kw) -> S.Ssh:
    """The computer a copy is on. A copy that this one was made from is known by its folder only, until the user says how to reach it."""
    if to:
        target, folder = S.split_target(to)
        e.update(to=target, folder=folder or e["folder"])
    if not e["to"]:
        raise SpoolError(f"weave doesn't know how to reach the computer that {e['name']} is on. Add what ssh accepts and the folder: `--to COMPUTER:{e['folder']}`")
    return S.connect(e["to"], batch=not S.terminal(), **kw)


def state_of(ssh, e: dict) -> dict:
    """What a copy says of itself. When a break hid that it had taken over what was sent last, the two part from there on."""
    look = lambda: ssh.call("state", id=e["base"], folder=e["folder"], wts=e["wts"])  # noqa: E731
    st = look()
    if (base := st["copy"].get("base")) and base != e["base"] and st["copy"].get("id") == e["id"]:
        e["base"] = base
        st = look()
    return st


def looked_at(ssh, e: dict) -> tuple[dict, list[str]]:
    """(the copy's own state, the files changed there since the last refresh). Refuses a folder that isn't that copy."""
    ssh.find()
    look = lambda: state_of(ssh, e)  # noqa: E731
    st = look()
    if e.get("lost") and st["copy"].get("id") == e["id"] and st["copy"]["kind"] == C.LIVE:       # it was out of reach when this copy became live
        ssh.call("turn", folder=e["folder"], wts=e["wts"], ends=[], move={"id": e["base"], "role": "old", "locked": True, "at": today(), "to": F.platform.node(), "folder": e["live"], "wts": e["wts"], "volumes": []},
                 copy={**{k: v for k, v in st["copy"].items() if k != "mark"}, "kind": C.TEST, "refreshed": e["refreshed"], "secrets": True, "live": {"name": F.platform.node(), "to": "", "folder": e["live"]}})
        say(f"{e['name']} is back. It is a Test copy now. To bring in what was only done there: `weave copies bring {e['name']}`")
        st = look()
    if st["copy"].get("id") != e["id"]:
        raise SpoolError(f"{e['folder']} on {e['to']} isn't the Test copy {e['name']} any more, so weave leaves it alone. "
                         f"To take it off the list: weave copies remove {e['name']} --gone")
    if st["changed"] is None:
        return st, ["weave can't tell what was changed there"]
    files = [S.far_label(k) for k in st["files"]]
    return st, files + [x for x in st["changed"] if not re.fullmatch(r"\d+ files?", x)]


def not_lent(e: dict) -> None:
    if n := e.get("loan"):
        raise SpoolError(f"'{n['mark']}' is lent to {e['name']}. Bring it back first (weave copies lend --back {e['name']}), or take it back (weave copies lend --take {e['name']})")


def work_there(ssh, e: dict) -> dict:
    return live.R.work_in(ssh.call("survey", folder=e["folder"], wts=e["wts"]))


def refresh(loom, a, api, brought: dict | None = None) -> None:
    """`brought`: that copy's work as it was just brought in here. While it is the same, replacing it loses nothing."""
    e = entry(loom, a.refresh)
    not_lent(e)
    here, go = prepared(loom, e, a.secrets)
    with contextlib.closing(reach(e, a.to)) as ssh:
        st, changed = looked_at(ssh, e)
        if changed and (work := work_there(ssh, e)) != brought and (not e.get("brought") or e["brought"] != F.hashlib.sha256(json.dumps(work, sort_keys=True).encode()).hexdigest()):
            say(f"changed in {e['name']} since {e['refreshed']}: {names(changed, 12)}")
            for_the_user("a refresh replaces what was changed there")
            if not ask(f"Replace it? What was there is kept beside {e['folder']}, under a dated name."):
                raise SpoolError("nothing was changed there")
        d, stops, lines = S.far_plan(loom, here, ssh, e["folder"], None, api)
        if stops:
            raise SpoolError("nothing was changed. First:\n" + "\n".join(f"  - {x}" for x in stops))
        got = put(loom, here, ssh, d, e, "in-place", go, st["copy"].get("docker", e["name"]))
    for x in staying(here, go):
        say(x)
    say(f"done: {e['name']} is as this copy is now" + ("" if changed else "; nothing was changed there"))
    for b in got["before"]:
        say(f"  what was replaced is in {b}")


def remove(loom, a, api) -> None:
    e = entry(loom, a.remove)
    not_lent(e)
    if a.gone:
        for_the_user("this only forgets the copy")
        forget(loom, e)
        return say(f"{e['name']} is off the list. Nothing was deleted")
    with contextlib.closing(reach(e, a.to)) as ssh:
        _, changed = looked_at(ssh, e)
        tops = F.the_tops(str(loom.root), e["wts"])
        changed += [S.far_label(k) for k, h in ssh.call("own", id=e["base"], folder=e["folder"], wts=e["wts"])["files"].items()
                    if S.far_label(k) not in changed and not (h and os.path.isfile(F.at(tops, k)) and F.digest(F.at(tops, k)) == h)]
        if changed:
            say(f"changed in {e['name']} since {e['refreshed']}, and only there: {names(changed, 12)}")
            for_the_user("that would be lost")
            if not ask(f"Delete {e['folder']} on {e['to']} for good?"):
                raise SpoolError("nothing was deleted")
        got = ssh.call("remove", folder=e["folder"], wts=e["wts"], copy=e["id"])
    forget(loom, e)
    say(f"done: the Test copy {e['name']} is deleted" + (f". Left, since weave didn't make what is in it: {names(got['left'])}" if got["left"] else ""))


def forget(loom, e: dict) -> None:
    F.drop_snapshots([str(r.path) for r in loom.repos()], e.get("base", "-"))
    if e.get("base"):
        (loom.orch / "moves" / f"{e['base']}.json").unlink(missing_ok=True)
    keep(loom, None, gone=e["name"])


def keep_up(loom, api) -> list[str]:
    """At a pause and at the end of a run: how old each Test copy is, and a refresh for the projects where the user wants that by itself."""
    out = []
    if C.test_copy(loom) or not (rows := listed(loom)):
        return out
    auto = any(one_folder(x, loom.root) for x in mine().get("auto", []))
    for c in rows:
        if c.get("loan"):
            continue                # it is ahead with its Change, not behind
        if auto and c["to"]:
            text = io.StringIO()
            try:
                with S.only_one(loom), contextlib.redirect_stdout(text), headless():
                    refresh(loom, argparse.Namespace(refresh=c["name"], secrets=False, to=""), api)
                out.append(f"refreshed the Test copy {c['name']}")
                continue
            except (SpoolError, F.Far, OSError) as exc:
                out.append(f"the Test copy {c['name']} wasn't refreshed: {str(exc).splitlines()[0]}")
        out.append(f"the Test copy {c['name']} is from {c['refreshed']}: `weave copies refresh {c['name']}` brings it up to date")
    return out


@contextlib.contextmanager
def headless():
    """Nobody is asked anything: what needs the user stays undone."""
    was, S.terminal = S.terminal, lambda: False
    try:
        yield
    finally:
        S.terminal = was


def api_of():
    """The same for the Queue script, which loom.py itself started."""
    return next(m for n in ("loom", "__main__") if (m := sys.modules.get(n)) and hasattr(m, "spool_api")).spool_api()


def one_folder(a, b) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def choices(loom, a) -> bool:
    """What the user chose for this computer."""
    if a.auto:
        rest = [x for x in mine().get("auto", []) if not one_folder(x, loom.root)]
        set_mine(auto=[*rest, *([str(loom.root)] if a.auto == "on" else [])])
        say("this project's Test copies are refreshed by themselves at a pause and when a run ends, unless something was changed there" if a.auto == "on" else "weave only offers a refresh")
    if a.default:
        set_mine(default=a.default)
        say(f"/weave-move offers {'a Test copy' if a.default == 'test' else 'a Move'} first")
    if a.main:
        set_mine(main=a.main)
        say("noted: this is the computer you mainly use, so weave recommends the Live copy here" if a.main == "yes" else "noted: this isn't the computer you mainly use")
    return bool(a.auto or a.default or a.main)


def show(loom) -> None:
    rows = listed(loom)
    say("This is the Live copy." if rows else "This project has no Test copies. `weave copies test --to COMPUTER` plans one")
    for c in rows:
        say(f"  {c['name']}: on {place(c)}, in {c['folder']}, refreshed {c['refreshed']}"
            + (f", holds {many(len(c['secrets']), 'secret file')}: no agent works there" if c.get("secrets") else ""))
        if n := c.get("loan"):
            say(f"    builds '{n['mark']}', which is lent to it" + {"": "", shown.BACKGROUND: ". Its run works in the background there, so no app shows it"}.get(
                n.get("app", ""), f". To see its Sessions, look in {shown.TITLES.get(n.get('app'))}"))


# ---------------------------------------------------------------- the command

def same_weave(ssh, e: dict, version: str, script: str) -> str:
    """This computer's own `script` for a copy beside this one, else "": then weave there has to be the same version."""
    if e["to"] == S.HERE:
        return str(Path(__file__).with_name(script))
    if version not in (have := ssh.call("versions")["weave"]):
        raise SpoolError(f"{e['to']} has weave {', '.join(sorted(have)) or '(none)'} and this computer has {version}; make them the same")
    return ""


def run(loom, a, api) -> None:
    """Have tests run in a Test copy. Without secrets there: the project's own. With secrets: only what the user approved, by command."""
    import hidden
    import selvage
    e = entry(loom, a.run)
    top = loom.top
    cmds = [[".", a.command]] if a.command else [[F.slash(os.path.relpath(r.path, top.root)), c] for r in top.repos() for c in top.suite_of(r)]
    if not cmds:
        raise SpoolError("this project has no test command yet ([verify] suite). Name one: --command COMMAND")
    ok = {*(hidden.of(top.root) or {}).get("commands", []), *e.get("tests", [])}
    holds = bool(e.get("secrets") or e.get("history"))
    if not holds:
        ok |= set(selvage.project_tests(top))
    if new := list(dict.fromkeys(c for _, c in cmds if c not in ok)):
        for_the_user(f"these commands would run in {e['name']}" + (", which holds secrets that they could read" if holds else "") + f": {'; '.join(new)}")
        say(f"To run in {e['name']}" + (", which holds secrets. They can read them; what they print comes back redacted" if holds else "") + ":\n" + "\n".join(f"  {c}" for c in new))
        if not ask("Run these there, now and later?"):
            raise SpoolError("nothing was run")
        e = {**e, "tests": sorted({*e.get("tests", []), *new})}
        keep(loom, e)
    with contextlib.closing(reach(e, a.to)) as ssh:
        ssh.find()
        if ssh.call("state", id=e["base"], folder=e["folder"], wts=e["wts"])["copy"].get("id") != e["id"]:
            raise SpoolError(f"{e['folder']} on {e['to']} isn't the Test copy {e['name']} any more")
        own_ = same_weave(ssh, e, api.version, "errand.py")
        say(f"testing in {e['name']}, as it was refreshed on {e['refreshed']} …")
        got = ssh.call("run", id=e["base"], folder=e["folder"], wts=e["wts"], commands=cmds, timeout=RUN_TIME, version=api.version, errand=own_)["results"]
    for (at, c), r in zip(cmds, got):
        say(f"  {'✓' if r['rc'] == 0 else '✗'} {c}" + (f"  ({at})" if at != "." else "") + ("" if r["rc"] == 0 else f"  (exit {r['rc']})"))
        if r["rc"] or a.command or len(cmds) == 1:
            say("\n".join(f"    {x}" for x in r["out"].strip().splitlines()[-60:]))
    if any(r["rc"] for r in got):
        raise SpoolError(f"tests failed in {e['name']}")


def act(loom, a, api) -> bool:
    """The parts of `loom spool` that are about copies. False when it is something else."""
    if a.folder:
        set_folder(a.folder)
    elif choices(loom, a):
        pass
    elif a.check_live:
        mark.check(loom)
        say("no other copy is known to be live")
    elif a.bring:
        for_the_user("what was done in a Test copy comes into this one")
        if C.test_copy(loom):
            raise SpoolError("this is a Test copy; bring work in where the Live copy is")
        with S.only_one(loom):
            live.bring(loom, a, api)
    elif a.live is not None:
        with S.only_one(loom):
            live.act(loom, a, api)
    elif C.test_copy(loom):
        return False
    elif a.copies:
        show(loom)
    elif a.run:
        with S.only_one(loom):
            run(loom, a, api)
    elif a.refresh or a.remove or a.test:
        if a.test and not a.to:
            raise SpoolError("`--test` needs `--to COMPUTER[:FOLDER]`")
        with S.only_one(loom):
            (refresh if a.refresh else remove if a.remove else make)(loom, a, api)
    else:
        return False
    return True
