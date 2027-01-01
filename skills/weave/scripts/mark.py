"""mark: a hidden sign in the project's own repo of which copy is live (v0.33, ADR-0047). Standard library only.

`refs/weave/live/<family>` is one commit without files or a parent; the family is a random id that all copies of one project share, so
that a teammate's copies of the same repo have a mark of their own. Its message is a random copy id and a number, nothing of the project or of
its computers. It shows in no branch list and starts no Actions. Without it, two copies learn of each other only when they connect.
A private repo gets it by itself; for any other place weave asks the user once. The Live copy keeps in copy.json which mark it left:

  mark   {<repo folder>: {"now": commit, "was": the one before, "before": the marks it knew of when GitHub couldn't be reached}}        mark_ok   what the user answered

A Test copy keeps the marks of its Live copy in live.marks. Which mark is older is never read from its date: that is the clock of the computer that made it.
"""
from __future__ import annotations

import copies as C
import mail
import pulls
import spool
import spool_far as F
import workspace
from spool import SpoolError, ask, say

REFS = "refs/weave/live/"
SIGN = {f"GIT_{who}_{k}": v for who in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "weave"), ("EMAIL", "weave@localhost"))}


def git(repo, *args: str) -> str | None:
    """git with what it needs to never stop and ask. None when it failed, such as with no network."""
    r = pulls.call(["git", *(mail.GH_LOGIN if pulls.github(repo) else ()), *args], repo.path, False)
    return r.stdout if r.returncode == 0 else None


def ref(c: dict) -> str:
    return REFS + c["family"]


def there(repo, c: dict) -> str | None:
    """The mark in the repo now, '' for none, None when it can't be asked."""
    out = git(repo, "ls-remote", workspace.origin(repo), ref(c))
    return None if out is None else out.split()[0] if out.split() else ""


def marked(loom) -> list:
    return [r for r in loom.repos() if workspace.origin(r)]


def called(loom, r) -> str:
    return loom.root.name if r.is_hub else r.name


def may(loom, c: dict, quiet: bool = False) -> bool:
    """Does the user want marks? A private repo needs no question. For the others one answer counts, if GitHub could be asked at all."""
    open_, asked = [], True
    for r in marked(loom):
        try:
            private = bool(slug := pulls.github(r)) and mail.visibility(slug) == "private"
        except mail.MailError:
            private = asked = False
        if not private:
            open_.append(called(loom, r))
    if not open_:
        return True
    if "mark_ok" in c:
        return c["mark_ok"]
    if quiet or not spool.terminal():
        return False
    yes = ask(f"Leave a hidden mark in {', '.join(open_)}, whose repo isn't known to be private? It says only which copy is live, by a random id and a number, "
                       "so that a copy that was away finds out")
    if asked:
        c["mark_ok"] = yes
    return yes


def marks_of(c: dict) -> dict:
    """{repo folder: commit}: the marks of a Live copy, for its Test copies to know."""
    return {k: m["now"] for k, m in (c.get("mark") or {}).items()}


def make(loom, new: dict, old: dict, quiet: bool = False) -> None:
    """Prepare the marks of a copy that is becoming live, in `new`. `leave` puts them there. `quiet`: a Move reaches both copies, so it needs no
    question; it only replaces a mark that is allowed already."""
    new["family"] = old["family"]
    if "mark_ok" in old:
        new["mark_ok"] = old["mark_ok"]
    if not marked(loom) or not may(loom, new, quiet):
        return
    new["mark"] = {}
    for r in marked(loom):
        was = there(r, new)
        before = None
        if was is None:
            say(f"  {called(loom, r)}'s repo can't be reached now, so it gets no mark of the new Live copy yet; weave tries again before the next push")
            own, heard = (old.get("mark") or {}).get(r.prefix) or {}, ((old.get("live") or {}).get("marks") or {}).get(r.prefix, "")
            before = [x for x in (own.get("now"), own.get("was"), *own.get("before", []), heard) if x]
            was = before[0] if before else ""
        n = 0
        if was and git(r, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", workspace.origin(r), was) is not None:
            n = int(((git(r, "show", "-s", "--format=%B", was) or "").split() or ["0"])[-1])
        tree = F.git(r.path, "mktree", stdin="").strip()
        new["mark"][r.prefix] = {"now": F.git(r.path, "commit-tree", tree, "-m", f"weave: live {new['id']} {n + 1}", env=SIGN).strip(), "was": was,
                                 **({} if before is None else {"before": before})}


def leave(loom, c: dict) -> None:
    """Put the marks into the repos, each only in place of the one it follows, so of two copies at once one wins."""
    for r in marked(loom):
        if m := (c.get("mark") or {}).get(r.prefix):
            git(r, "push", "--quiet", "--no-verify", f"--force-with-lease={ref(c)}:{m['was']}", workspace.origin(r), f"{m['now']}:{ref(c)}")


def other_is_live(loom) -> bool:
    """Has another copy become live since this one did? False too when nobody can say."""
    c = C.state(loom)
    if c.get("kind") != C.LIVE or not c.get("family"):
        return False
    for r in marked(loom):
        m, now = (c.get("mark") or {}).get(r.prefix) or {}, there(r, c)
        if not now or now == m.get("now"):
            if m and now == "" and (m["was"] == "" or "before" in m):          # none ever got there
                m["was"] = ""
                leave(loom, c)
            continue
        if now in m.pop("before", []):         # the mark of the copy that this one took over from
            m["was"] = now
            F.save(F.copy_file(str(loom.root)), c)
        if m and now == m["was"]:           # its own mark never got there
            leave(loom, c)
            if there(r, c) == m["now"]:
                continue
        return True
    return False


def check(loom) -> None:
    """Before a push or a merge. A copy that was replaced while it was out of reach becomes a Test copy here."""
    top = loom.top
    if not other_is_live(top):
        return
    c = C.state(top)
    held = C.secrets_here(top)
    known = F.load(str(top.orch / "copies.json")).get("copies", [])
    F.set_copy(str(top.root), [str(r.path) for r in top.repos()], {**{k: v for k, v in c.items() if k != "mark"}, "kind": C.TEST, "secrets": bool(held),
               "refreshed": c.get("at", ""), "live": {"name": "another computer", "to": "", "folder": "?"}, "others": known})
    raise SpoolError("another copy of this project has become the Live copy while this computer didn't hear of it, so this one is a Test copy now and nothing was "
                     "pushed. Nothing here is lost: in the Live copy, `weave copies bring " + c.get("name", "first") + "` brings in what was only done here. "
                     "If that is the copy you lost, run `weave copies live --lost` here once more, now that the repo can be reached")
