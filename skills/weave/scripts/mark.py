"""mark: a hidden sign in the project's own repo of which copy is live (v0.33, ADR-0047). Standard library only.

`refs/weave/live` is one commit without files or a parent. Its message is a random copy id and a number, nothing of the project or of
its computers. It shows in no branch list and starts no Actions. Without it, two copies learn of each other only when they connect.
A private repo gets it by itself; for any other place weave asks the user once. The Live copy keeps in copy.json which mark it left:

  mark   {<repo folder>: {"now": commit, "was": the one before}}        mark_ok   what the user answered
"""
from __future__ import annotations

import copies as C
import mail
import pulls
import spool_far as F
import workspace
from spool import SpoolError, ask, say, terminal

REF = "refs/weave/live"
SIGN = {f"GIT_{who}_{k}": v for who in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "weave"), ("EMAIL", "weave@localhost"))}


def git(repo, *args: str) -> str | None:
    """git with what it needs to never stop and ask. None when it failed, such as with no network."""
    r = pulls.call(["git", *(mail.GH_LOGIN if pulls.github(repo) else ()), *args], repo.path, False)
    return r.stdout if r.returncode == 0 else None


def there(repo) -> str | None:
    """The mark in the repo now, '' for none, None when it can't be asked."""
    out = git(repo, "ls-remote", workspace.origin(repo), REF)
    return None if out is None else out.split()[0] if out.split() else ""


def marked(loom) -> list:
    return [r for r in loom.repos() if workspace.origin(r)]


def called(loom, r) -> str:
    return loom.root.name if r.is_hub else r.name


def may(loom, c: dict) -> bool:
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
    if not terminal():
        return False
    yes = ask(f"Leave a hidden mark in {', '.join(open_)}, whose repo isn't known to be private? It says only which copy is live, by a random id and a number, "
                       "so that a copy that was away finds out")
    if asked:
        c["mark_ok"] = yes
    return yes


def make(loom, new: dict, old: dict) -> None:
    """Prepare the marks of a copy that is becoming live, in `new`. `leave` puts them there."""
    if "mark_ok" in old:
        new["mark_ok"] = old["mark_ok"]
    if not marked(loom) or not may(loom, new):
        return
    new["mark"] = {}
    for r in marked(loom):
        was = there(r)
        if was is None:
            say(f"  {called(loom, r)}'s repo can't be reached now, so it gets no mark of the new Live copy yet; weave tries again before the next push")
            was = ((old.get("mark") or {}).get(r.prefix) or {}).get("now", "")
        n = 0
        if was and git(r, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", workspace.origin(r), was) is not None:
            n = int(((git(r, "show", "-s", "--format=%B", was) or "").split() or ["0"])[-1])
        tree = F.git(r.path, "mktree", stdin="").strip()
        new["mark"][r.prefix] = {"now": F.git(r.path, "commit-tree", tree, "-m", f"weave: live {new['id']} {n + 1}", env=SIGN).strip(), "was": was}


def leave(loom, c: dict) -> None:
    """Put the marks into the repos, each only in place of the one it follows, so of two copies at once one wins."""
    for r in marked(loom):
        if m := (c.get("mark") or {}).get(r.prefix):
            git(r, "push", "--quiet", "--no-verify", f"--force-with-lease={REF}:{m['was']}", workspace.origin(r), f"{m['now']}:{REF}")


def other_is_live(loom) -> bool:
    """Has another copy become live since this one did? False too when nobody can say."""
    c = C.state(loom)
    if c.get("kind") != C.LIVE:
        return False
    for r in marked(loom):
        m, now = (c.get("mark") or {}).get(r.prefix) or {}, there(r)
        if not now or now == m.get("now"):
            if m and now == "" and m["was"] == "":
                leave(loom, c)
            continue
        if m and now == m["was"]:           # its own mark never got there
            leave(loom, c)
            if there(r) == m["now"]:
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
                     "pushed. Nothing here is lost: in the Live copy, `loom spool --bring " + c.get("name", "main") + "` brings in what was only done here")
