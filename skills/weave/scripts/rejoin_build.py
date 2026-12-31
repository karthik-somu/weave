"""rejoin_build: put the Incoming copy's work into a copy of the Kept one (v0.28, ADR-0032). Standard library only.

It works on a new folder that began as a copy of the Kept copy. Finished Tickets are replayed one commit at a time,
in the order they were finished, then the record's files, branches and worktrees follow. Nothing here touches the Kept
copy, the Incoming copy or a remote.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

import areas
import changes
import hubs
import limits
import rejoin_diff as D
import spool_far as F
import system
import textio as T
import workspace
from rejoin_diff import INCOMING, KEPT, Names, many

IN = "refs/weave/in/"
QUIET = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.safecrlf=false", "-c", "commit.gpgsign=false")
DONE = {"INTEGRATED", "CANCELLED"}
CHECK = "rejoin-check"             # the worktree the suite runs in: a name of its own, so a Compose project of its own (ADR-0025)


class Conflict(Exception):
    """A commit that doesn't fit; its text names files only."""


def copy_file(src: str | Path, dest: str | Path) -> None:
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    if os.path.islink(dest) or os.path.isfile(dest):
        F.drop(dest)
    if os.path.islink(src):
        F.make_link(F.link_target(src), dest)
    else:
        shutil.copy2(src, dest)


def free_way(top: str | Path, path: str | Path) -> bool:
    """Every folder between `top` and `path` is a real one, or not there yet: nothing is written through a link."""
    p = str(top)
    for x in F.under(path, top).split("/")[:-1]:
        p = os.path.join(p, x)
        if os.path.islink(p) or (os.path.lexists(p) and not os.path.isdir(p)):
            return False
    return True


def copy_tree(top: str, dest: str, project: bool) -> None:
    """A folder as a Move would send it: everything but caches that can be made again and weave's files of one copy."""
    w = F.walk(top, project)
    if w["unreadable"]:
        raise F.Far(f"can't read {len(w['unreadable'])} of the files here, such as {w['unreadable'][0]}")
    os.makedirs(dest, exist_ok=True)
    dirs = []
    for rel, v in w["files"].items():
        a, b = os.path.join(top, rel), os.path.join(dest, rel)
        if v[0] == "d":
            os.makedirs(b, exist_ok=True)
            dirs.append((b, v[1], v[3]))
        elif v[0] == "l":
            F.make_link(v[4], b)
        else:
            shutil.copy2(a, b)
    for b, mode, t in reversed(dirs):
        os.utime(b, ns=(t, t))
        os.chmod(b, mode | 0o700)


def join_all(tops: list[str], repos: list[dict]) -> None:
    """Point every worktree and its repo at each other, before any other git command runs in a copied or renamed folder."""
    for r in repos:
        for w in r["worktrees"]:
            repo, wt = F.at(tops, r["at"]), F.at(tops, w["at"])
            if os.path.isfile(os.path.join(wt, ".git")) and os.path.isdir(os.path.join(repo, ".git", "worktrees", w["name"])):
                F.join(repo, wt, w["name"])


class Build:
    def __init__(self, diff: D.Diff, loom, tops: list[str], api, say, ask):
        self.d, self.loom, self.tops, self.api, self.say, self.ask = diff, loom, tops, api, say, ask
        self.k, self.t, self.mid = diff.k, diff.t, diff.mid
        self.saved = f"weave-saved/{self.mid}/"
        self.recs = {p: r for r in loom.every_record() for p in ["" if r is loom else r.root.relative_to(loom.root).as_posix() + "/"]}
        self.misfits: dict[tuple[str, str, str], str] = {}     # (side, record, Ticket) -> why
        self.left: dict[str, tuple[str, str]] = {}     # the user's own commits that didn't fit: commit -> (repo, words)
        self.commits: dict[str, dict] = {}             # commit there -> {"was", "now", "ticket"}
        self.heads: dict[tuple[str, str], str] = {}    # (repo, branch) -> its new commit
        self.notes: list[str] = []
        self.failed_before: dict[str, set[str]] = {}
        self.checked: dict[tuple[str, str], dict[str, str]] = {}
        self.pushed_choice: dict[tuple[str, str], str] = {}
        self.shared = [k for k in diff.t.repos if k in diff.k.repos]
        self.landed: dict[tuple[str, str], list[str]] = {}     # (repo, branch) -> the commits replayed on it, as they were
        self.undone: dict[tuple[str, str], set[str]] = {}      # and those taken back on it
        self.ready: set[str] = set()       # repos whose test worktree is set up

    # -- git in the new folder
    def path(self, key: str) -> str:
        return F.at(self.tops, key)

    def g(self, key: str, *args: str, **kw) -> str:
        return (F.git(self.path(key), *args, check=False, **kw) or "").strip()

    def must(self, cwd: str, *args: str, **kw) -> str:
        return F.git(cwd, *QUIET, *args, **kw).strip()

    def is_in(self, key: str, a: str, b: str) -> bool:
        return bool(a and b) and F.git(self.path(key), "merge-base", "--is-ancestor", a, b, check=False) is not None

    def refs(self, side: D.Copy, key: str) -> dict[str, str]:
        return side.repos[key]["refs"]

    def head(self, side: D.Copy, key: str, b: str) -> str:
        return self.refs(side, key).get(f"refs/heads/{b}", "")

    def bring(self) -> None:
        """The Incoming copy's commits, stashes and uncommitted edits, as refs no branch list shows yet."""
        import spool
        for key, r in self.t.repos.items():
            src = str(self.t.path(key))
            if key not in self.k.repos:
                if os.path.lexists(self.path(key)) and os.listdir(self.path(key)):
                    self.notes.append(f"{key[2:]} is a repo only there, and something else has its name here; it stays in the other copy")
                    continue
                copy_tree(src, self.path(key), False)
                for w in r["worktrees"]:
                    wt = self.path(w["at"])
                    if os.path.lexists(wt):
                        self.notes.append(f"{key[2:]}'s worktree {w['at'].partition('/')[2]} stays in the other copy, with {many(w['dirty'], 'uncommitted file')}: something else has its name here")
                        continue
                    copy_tree(F.at(self.t.tops, w["at"]), wt, False)
                    F.join(self.path(key), wt, w["name"])
                for name in r["outside"]:
                    self.notes.append(f"{key[2:]}'s worktree {name} is outside the project's folders, so it stays in the other copy, with any uncommitted edits. Its commits are here")
                self.notes.append(f"{key[2:]} is a repo only the other copy had. Its folder and worktrees are here now; `weave settings repos add {Path(key).name}={key[2:]}` adds it to this group of repos (one folder over several git repos that belong together)")
                continue
            for i, s in enumerate(x for x in r["stashes"] if x not in self.d.rec["repos"].get(key, {"stashes": []})["stashes"]):
                F.git(src, "update-ref", f"{IN}stash/{i + 1}", s)
            for c in (r["main"], *r["worktrees"]):
                if c["head"] and not c["ref"]:
                    F.git(src, "update-ref", f"{IN}detached/{c['head'][:12]}", c["head"])
            for w in r["worktrees"]:
                if w["head"] and w["dirty"] and self.travels(w["at"]):
                    self.staged(src, F.at(self.t.tops, w["at"]), f"{IN}staged/{w['name']}")
            for c in ({"at": key, **r["main"]}, *r["worktrees"]):
                if c["head"] and c["dirty"] and not self.travels(c["at"]):
                    name = "main-checkout" if c["at"] == key else re.sub(r"[^A-Za-z0-9_-]+", "-", os.path.basename(c["at"]))
                    ref = f"{IN}edits/{name}"
                    left = spool.snapshot(F.at(self.t.tops, c["at"]), ref, self.mid, [c["head"]], [])
                    if not self.fresh_edits(key, c, ref):
                        F.git(src, "update-ref", "-d", ref)
                    elif left:
                        self.notes.append(f"not in the saved edits, since they may hold secrets or are very large: {', '.join(left[:8])}")
            self.must(self.path(key), "fetch", "-q", "--no-tags", "--no-write-fetch-head", src, f"+refs/heads/*:{IN}heads/*", f"+refs/tags/*:{IN}tags/*",
                      f"+refs/remotes/*:{IN}remotes/*", f"+{IN}*:{IN}*")
            lfs = Path(src, ".git", "lfs", "objects")           # large files git keeps beside its own objects, so a fetch leaves them out
            for f in lfs.rglob("*") if lfs.is_dir() else []:
                dest = Path(self.path(key), ".git", "lfs", "objects", f.relative_to(lfs))
                if f.is_file() and not dest.exists():
                    copy_file(f, dest)

    @staticmethod
    def staged(repo: str, wt: str, ref: str) -> None:
        """What is staged in a worktree and in no commit yet: only its index names it, so a fetch alone would leave it out."""
        tree = F.git(wt, "write-tree", check=False)
        if tree is None:        # a merge with conflicts has no tree, only files
            shas = {x.split()[1] for x in F.git(wt, "ls-files", "-s", "-z").split("\0") if x and not x.startswith("160000")}
            tree = F.git(repo, "mktree", "-z", stdin=F.encode("".join(f"100644 blob {s}\t{s}\0" for s in shas)))
        who = {f"GIT_{x}_{y}": z for x in ("AUTHOR", "COMMITTER") for y, z in (("NAME", "weave"), ("EMAIL", "weave@localhost"))}
        F.git(repo, "update-ref", ref, F.git(repo, "commit-tree", tree.strip(), "-m", "weave: staged", env=who).strip())

    def travels(self, at: str) -> bool:
        """A Ticket's worktree that comes across as it is, so its edits need no saved branch."""
        for (p, tid) in self.d.take:
            if self.d.chosen(p, tid) in ("new", INCOMING) and (x := self.d.ticket_facts(self.t, p, tid))["wt"] and x["wt"]["at"] == at:
                return True
        return False

    def fresh_edits(self, key: str, c: dict, ref: str) -> bool:
        """Are the edits in a checkout there more than what both copies already had at the split? Leaves weave's record out."""
        src = str(self.t.path(key))
        commit = F.git(src, "rev-parse", ref).strip()
        bare = lambda x: self.shape(src, x, None, None, "") if x else ""  # noqa: E731
        tree = bare(commit)
        if tree == bare(c["head"]):
            return False
        r = self.d.rec["repos"].get(key)
        snap = r and r["snapshots"].get(c["at"])
        if snap and r["heads"].get(c["at"]) == c["head"] and tree == bare(self.d.git(key, "rev-parse", "--verify", "-q", snap)):
            return False
        who = self.who(src, commit)
        head_tree = F.git(src, "rev-parse", f"{c['head']}^{{tree}}").strip()
        whole = self.with_record_of(src, tree, head_tree)
        new = F.git(src, "commit-tree", whole, "-p", c["head"], "-m", f"weave: uncommitted edits of the other copy ({self.mid})", env=who).strip()
        F.git(src, "update-ref", ref, new)
        return True

    def with_record_of(self, repo: str, tree: str, like: str) -> str:
        """`tree` with the .orchestrator folder of another tree."""
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
            F.git(repo, "read-tree", tree, env=env)
            rows = F.git(repo, "ls-tree", "-r", "-z", like, "--", ".orchestrator/")
            if rows:
                lines = "".join(f"{m} {s}\t{p}\0" for x in rows.split("\0") if x for (m, _, s), p in [(x.split("\t", 1)[0].split(), x.split("\t", 1)[1])])
                F.git(repo, "update-index", "-z", "--index-info", stdin=F.encode(lines), env=env)
            return F.git(repo, "write-tree", env=env).strip()

    def fetch(self) -> list[str]:
        """What GitHub has, in the new folder only. Returns the repos it couldn't reach."""
        bad = []
        for key in self.shared:
            url = self.g(key, "config", "--get", "remote.origin.url")
            if not url:
                continue
            if url.startswith(("./", "../")):       # it is written for the folder this copy will be in
                url = os.path.normpath(os.path.join(str(self.k.path(key)), url))
            else:
                url = "origin"
            if F.git(self.path(key), "fetch", "-q", "--no-tags", "--no-write-fetch-head", url, "+refs/heads/*:refs/remotes/origin/*", check=False) is None:
                bad.append("the project" if key == "0/." else key[2:])
        return bad

    # -- commits
    @staticmethod
    def who(repo: str, sha: str) -> dict[str, str]:
        an, ae, ad, cn, ce, cd = F.git(repo, "show", "-s", "--date=raw", "--format=%an%x00%ae%x00%ad%x00%cn%x00%ce%x00%cd", sha).strip("\n").split("\0")
        return {"GIT_AUTHOR_NAME": an or "weave", "GIT_AUTHOR_EMAIL": ae or "weave@localhost", "GIT_AUTHOR_DATE": ad,
                "GIT_COMMITTER_NAME": cn or "weave", "GIT_COMMITTER_EMAIL": ce or "weave@localhost", "GIT_COMMITTER_DATE": cd}

    def shape(self, repo: str, commit: str, names: Names | None, old: str | None, onto: str) -> str:
        """A commit's tree without weave's record and without files loom rebuilds, and with the new numbers in what was written since the split."""
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GIT_INDEX_FILE": os.path.join(tmp, "index"), "GIT_LITERAL_PATHSPECS": "1"}
            run = lambda *a, **kw: F.git(repo, *a, env=env, **kw)  # noqa: E731
            run("read-tree", commit)
            run("rm", "-r", "-f", "-q", "--cached", "--ignore-unmatch", "--", ".orchestrator")
            show = lambda ref, f: F.git(repo, "show", f"{ref}:{f}", check=False)  # noqa: E731
            files = [f for f in run("ls-files", "-z").split("\0") if f]
            made = [f for f in files if f.rsplit("/", 1)[-1] in ("INDEX.md", "CHANGELOG.md")]
            for f in made if onto else []:
                if show(onto, f) is not None and areas.is_generated(show(commit, f) or ""):     # a new Area's index stays: it names the Area
                    run("rm", "-f", "-q", "--cached", "--", f)
            if names:
                feed = []
                diff = (F.git(repo, "diff-tree", "-r", "-z", "--name-only", "--diff-filter=AM", old, commit) if old else "\0".join(files)).split("\0")
                rows = {x.split("\t", 1)[1]: x.split()[0] for x in run("ls-files", "-s", "-z").split("\0") if x}
                for f in diff:
                    if f not in rows or rows[f] == "120000" or f in made:
                        continue
                    text = show(commit, f)
                    if text is None or "\0" in text:
                        continue
                    new, to = names.text(text, (show(old, f) if old else "") or ""), self.new_path(f, names)
                    if to != f and (m := areas.ADR_FILE.match(to.rsplit("/", 1)[-1])):     # `# 5. Title`, with no id in it
                        was = int(areas.ADR_FILE.match(f.rsplit("/", 1)[-1])[1])
                        new = re.sub(rf"^(#\s+)0*{was}(\s*[:.–—-])", rf"\g<1>{int(m[1])}\2", new, count=1, flags=re.M)
                    if new != text or to != f:
                        sha = F.git(repo, "hash-object", "-w", "--stdin", stdin=F.encode(new)).strip()
                        feed += [f"0 {'0' * len(sha)}\t{f}", f"{rows[f]} {sha}\t{to}"]
                if feed:
                    run("update-index", "-z", "--index-info", stdin=F.encode("\0".join(feed) + "\0"))
            return run("write-tree").strip()

    def new_path(self, f: str, names: Names) -> str:
        """A renumbered ADR's file, or a renumbered Ticket's copy in its Area."""
        folder, _, name = f.rpartition("/")
        if name in names.adr:
            name = names.adr[name]
        elif folder.rsplit("/", 1)[-1] == "tickets" and (m := re.match(r"(.+)-(\d+)(-.*\.md)$", name)):
            for tid in {*names.tickets, *(f"{a}/{m[2]}" for a in names.features)}:
                a, n = tid.split("/")
                if name.startswith(f"{a}-{n}-"):
                    name = names.ticket(tid).replace("/", "-") + name[len(f"{a}-{n}"):]
                    break
        return areas._join(folder, name)

    def first_parents(self, key: str, tip: str, *without: str) -> list[str]:
        return self.g(key, "rev-list", "--first-parent", "--reverse", tip, *[f"^{x}" for x in without if x], "--").split()

    # -- what each branch needs
    def names_of(self, key: str) -> Names | None:
        nm = self.d.names.get(self.d.record_of_repo(key))
        return nm if nm else None

    def new_branch(self, key: str, b: str) -> str:
        """A branch's name in the result, when its Feature or Ticket got a new number."""
        if b in self.t_branches(key):
            p, tid = self.t_branches(key)[b]
            return "weave/" + self.d.names[p].ticket(tid).replace("/", "-")
        nm = self.names_of(key)
        f = b.removeprefix("weave/")
        f, dot, n = f.partition(".")           # weave/auth.2 is a later Change of auth (ADR-0045)
        return f"weave/{nm.features[f]}{dot}{n}" if nm and b.startswith("weave/") and f in nm.features else b

    def t_branches(self, key: str) -> dict[str, tuple[str, str]]:
        self._tb = getattr(self, "_tb", {})
        if key not in self._tb:
            self._tb[key] = self.d._ticket_branches(self.t, key)
        return self._tb[key]

    def ticket_of(self, side: D.Copy, key: str) -> dict[str, tuple[str, str]]:
        self._to = getattr(self, "_to", {})
        at = (side is self.t, key)
        if at not in self._to:
            ps = [self.d.record_of_repo(key)] if self.k.loom.split else [""]
            self._to[at] = {c: (p, i) for p in ps if p in side.records for c, i in self.d.merges(side, key, p)}
        return self._to[at]

    def pushed(self, side: D.Copy, key: str, b: str, tip: str) -> str:
        """The furthest commit of a branch that GitHub has, as far as either copy or this fetch knows."""
        best = ""
        for x in (self.g(key, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{b}"), self.refs(side, key).get(f"refs/remotes/origin/{b}", "")):
            m = x and tip and self.g(key, "merge-base", tip, x)
            if m and (not best or self.is_in(key, best, m)):
                best = m
        return best

    def wanted(self, key: str, c: str) -> bool:
        x = self.ticket_of(self.t, key).get(c)
        return not x or self.d.chosen(*x) in ("new", INCOMING)

    def questions(self) -> list[D.Item]:
        """Both copies pushed a version of one branch, and neither has the other's: the user says which one GitHub's readers keep."""
        out = []
        for key in self.shared:
            for ref, t in sorted(self.refs(self.t, key).items()):
                b = ref.removeprefix("refs/heads/")
                o = self.head(self.k, key, b)
                if not ref.startswith("refs/heads/") or not o or o == t or b in self.t_branches(key) or self.new_branch(key, b) != b:
                    continue
                a, c, m = self.pushed(self.k, key, b, o), self.pushed(self.t, key, b, t), self.g(key, "merge-base", o, t)
                if m and a and c and not self.is_in(key, a, c) and not self.is_in(key, c, a):
                    n = lambda x: many(int(self.g(key, "rev-list", "--count", f"{m}..{x}") or 0), "pushed commit")  # noqa: E731
                    it = D.Item(f"branch:{key}:{b}", f"Branch {b}" + (f" in {key[2:]}" if key != "0/." else "") + ", pushed in two versions", n(a), n(c), D.fp(a, c), KEPT)
                    self.pushed_choice[key, b] = it
                    out.append(it)
        return out

    def recipe(self, key: str, b: str) -> dict | None:
        """How a branch of the result is made: where it starts, and which commits are replayed on it. None: nothing arrives."""
        t, to = self.head(self.t, key, b), self.new_branch(key, b)
        o, base = self.head(self.k, key, to), self.d.base_ref(key, b) if to == b else ""
        whose, mine = self.ticket_of(self.t, key), self.ticket_of(self.k, key)
        split = self.d.base_ref(key, to)
        out = [c for c in self.first_parents(key, o, split) if self.given_up(key, c) and not self.is_in(key, c, t)] if o else []
        if not t or t == o or (t == base) or (o and self.is_in(key, t, o)):
            if not out:
                return None
            r = {"key": key, "b": to, "to": to, "tip": o, "old": o, "start": o, "picks": [], "ff": False}
            before, up = self.g(key, "rev-parse", f"{out[0]}^1"), self.pushed(self.k, key, to, o)
            if up and not self.is_in(key, up, before):
                r["picks"] = [("undo", c) for c in reversed(out)]
            else:
                r["start"] = before
                r["picks"] = [("k", c) for c in self.first_parents(key, o, before) if c not in out]
            return r
        names = self.names_of(key)
        r = {"key": key, "b": b, "to": to, "tip": t, "old": o, "start": o, "picks": [], "ff": False}
        if not o:
            trunk = self.head(self.k, key, self.base_branch(key))
            r["start"] = base or self.g(key, "merge-base", t, trunk) or t
        meet = self.g(key, "merge-base", o, t) if o else r["start"]
        if not meet:
            self.notes.append(f"{b} there shares no history with {b} here; it stays on {self.saved}{b}")
            return None
        there, ours, undo = "" if (it := self.pushed_choice.get((key, b))) and it.answer == KEPT else self.pushed(self.t, key, b, t), [], []
        gone = [c for c in self.first_parents(key, o, meet) if self.given_up(key, c)] if o else []
        if there and o and not self.is_in(key, there, o):       # GitHub has commits this copy lacks: they are taken exactly as they are
            r["start"] = there
            ours = [] if self.is_in(key, o, there) else [c for c in self.first_parents(key, o, there) if c not in gone]
            undo += [c for c in gone if self.is_in(key, c, there)]
        elif gone:                      # the user chose the other side's version of a Ticket finished here
            before = self.g(key, "rev-parse", f"{gone[0]}^1")
            up = self.pushed(self.k, key, to, o)
            if up and not self.is_in(key, up, before):
                undo += gone            # GitHub has it, so it is taken back with a commit of its own
            else:
                r["start"] = before
                ours = [c for c in self.first_parents(key, o, before) if c not in gone]
        lost = set()
        if it and o:                    # of the pushed version that wasn't chosen only finished Tickets go on; the rest stays on a saved branch
            side, tip, tix = (self.t, t, whose) if it.answer == KEPT else (self.k, o, mine)
            lost = {c for c in self.first_parents(key, self.pushed(side, key, b, tip), meet) if c not in tix}
            ours = [c for c in ours if c not in lost]
        undo += [c for c in self.first_parents(key, r["start"], meet) if c in whose and not self.wanted(key, c) and (not o or not self.is_in(key, c, o))]
        coming = self.first_parents(key, t, r["start"])
        theirs = [c for c in coming if self.wanted(key, c) and c not in lost]
        plain = not names and not any(k[0] == "decision" and k[1] == key for k in self.d._item)
        r["ff"] = bool(plain and not ours and not undo and theirs == coming and self.is_in(key, r["start"], t)
                       and not any(self.lacks(whose.get(c)) for c in theirs))
        when = lambda c: int(self.g(key, "show", "-s", "--format=%ct", c) or 0)  # noqa: E731
        a, z = [("k", c) for c in ours], [("t", c) for c in theirs]
        both = []
        while a or z:                   # the order they were finished in; each side keeps its own order
            both.append((a if not z or (a and when(a[0][1]) <= when(z[0][1])) else z).pop(0))
        r["picks"] = [("undo", c) for c in reversed(undo)] + both
        return r

    def given_up(self, key: str, c: str) -> bool:
        """A Ticket finished in this copy whose version from here isn't in the result: the user chose the other, or it builds on one that isn't there."""
        x = self.ticket_of(self.k, key).get(c)
        return bool(x) and ((x in self.d.take and self.d.chosen(*x) == INCOMING) or ("k", *x) in self.misfits)

    def lacks_here(self, p: str, tid: str) -> str:
        """The same for a Ticket finished in this copy: a dependency whose version here isn't in the result."""
        kt = self.k.records[p].tickets()
        for dep in kt[tid].deps if tid in kt else []:
            if ("k", p, dep) in self.misfits:
                return dep
            if dep in kt and self.d.chosen(p, dep) == INCOMING:
                got = self.t.records[p].tickets().get(dep)
                if ("t", p, dep) in self.misfits or not got or got.state not in DONE:
                    return dep
        return ""

    def base_branch(self, key: str) -> str:
        lm, repo = self.loom_of(key)
        return lm.base_of(repo) if lm else "main"

    def loom_of(self, key: str):
        """(the record, the repo) a repo's suite and settings come from; (None, None) for one weave doesn't know."""
        if self.loom.split:
            lm = self.recs.get(self.d.record_of_repo(key))
            return (lm, workspace.hub(lm.root)) if lm else (None, None)
        r = next((r for r in self.loom.repos() if f"0/{r.prefix.rstrip('/') or '.'}" == key), None)
        return (self.loom, r) if r else (None, None)

    def lacks(self, x: tuple[str, str] | None) -> str:
        """A Ticket that a finished incoming one depends on, and that isn't finished in the result."""
        if not x:
            return ""
        p, tid = x
        tt, kt = self.t.records[p].tickets(), self.k.records[p].tickets()
        for dep in tt[tid].deps if tid in tt else []:
            mine = self.d.chosen(p, dep) in (KEPT, "same")
            got = (kt if mine else tt).get(dep)
            if ("k" if mine else "t", p, dep) in self.misfits or (got and got.state not in DONE):
                return dep
        return ""

    # -- replaying
    def check_dir(self, key: str, at: str) -> str:
        """The worktree commits are replayed and tested in, at a commit."""
        lm, repo = self.loom_of(key)
        wt = (lm.wt_root(repo) if lm else Path(self.path(key) + ".weave-rejoin")) / CHECK
        if not wt.exists():
            wt.parent.mkdir(parents=True, exist_ok=True)
            self.must(self.path(key), "worktree", "add", "-q", "--detach", str(wt), at)
        else:
            self.must(str(wt), "reset", "-q", "--hard")
            F.git(wt, "clean", "-fdq", check=False)
            self.must(str(wt), "checkout", "-q", "--detach", at)
        return str(wt)

    def clean(self, wt: str) -> None:
        self.must(wt, "reset", "-q", "--hard")
        self.must(wt, "clean", "-ffdq")

    def drop_check(self) -> None:
        for key in self.shared:
            lm, repo = self.loom_of(key)
            wt = (lm.wt_root(repo) if lm else Path(self.path(key) + ".weave-rejoin")) / CHECK
            if wt.exists():
                if lm:
                    lm.stack_down(wt, repo)
                F.git(self.path(key), "worktree", "remove", "--force", str(wt), check=False)
                system.rmtree(wt, ignore_errors=True)
                F.git(self.path(key), "worktree", "prune", check=False)

    def pick(self, key: str, wt: str, how: str, c: str) -> str:
        """Replay one commit. Returns the new HEAD, which is the old one when nothing was left to add."""
        repo = self.path(key)
        self.clean(wt)              # what the suite wrote there would stand in the commit's way
        head = F.git(wt, "rev-parse", "HEAD").strip()
        names = self.names_of(key) if how == "t" else None
        old = self.d.split_tree(key)
        a = self.shape(repo, f"{c}^1", names, old or None, head) if self.g(key, "rev-parse", "--verify", "-q", f"{c}^1") else F.git(repo, "mktree", stdin=b"").strip()
        b = self.shape(repo, c, names, old or None, head)
        if how == "undo":
            a, b = b, a
        who = self.who(repo, c)
        parent = F.git(repo, "commit-tree", a, "-m", "weave: before", env=who).strip()
        commit = F.git(repo, "commit-tree", b, "-p", parent, "-m", "weave: replay", env=who).strip()
        unmerged = lambda: [x for x in F.git(wt, "diff", "--name-only", "--diff-filter=U", "-z").split("\0") if x]  # noqa: E731
        if F.git(wt, *QUIET, "cherry-pick", "-n", commit, check=False) is None and not unmerged():
            raise F.Far(f"git couldn't replay commit {c[:9]} of {key[2:] if key != '0/.' else 'the project'}, and it isn't a conflict")
        self.settle(key, wt, how, parent, commit, head)
        if bad := unmerged():
            self.must(wt, "reset", "-q", "--hard")
            raise Conflict(f"it conflicts in {', '.join(bad[:8])}" + (f" and {len(bad) - 8} more" if len(bad) > 8 else ""))
        if areas.has_any(Path(wt)):
            lm, _ = self.loom_of(key)
            if wrote := areas.write(Path(wt), areas.load(lm.top.root) if lm else None):
                self.must(wt, "add", "--", *wrote)
        tree = F.git(wt, "write-tree").strip()
        if tree == F.git(wt, "rev-parse", "HEAD^{tree}").strip():
            return head
        msg = F.git(repo, "show", "-s", "--format=%B", c).strip()
        if how == "undo":
            why = "It doesn't fit into the copy a Rejoin made" if self.misfit_key(key, "k", c) in self.misfits else "The other version of this Ticket was chosen in a Rejoin"
            msg = f"weave: take back {msg.splitlines()[0]}\n\n{why}."
        new = F.git(wt, "commit-tree", tree, "-p", head, "-F", "-", stdin=F.encode(msg + "\n"), env=who).strip()
        self.must(wt, "reset", "-q", "--hard", new)
        return new

    def settle(self, key: str, wt: str, how: str, before: str, after: str, head: str) -> None:
        """Conflicts loom can answer: Decisions entry by entry, and filed copies of Tickets by what the user chose."""
        repo = self.path(key)
        text = lambda ref, f: F.git(repo, "show", f"{ref}:{f}", check=False)  # noqa: E731
        for f in [x for x in F.git(repo, "diff-tree", "-r", "-z", "--name-only", before, after).split("\0") if x]:
            name = f.rsplit("/", 1)[-1]
            new = None
            if name == "DECISIONS.md" and text(after, f) is not None and text(head, f) is not None:
                new = self.merge_entries(key, text(before, f) or "", text(head, f), text(after, f), how)
            elif areas.ADR_FILE.match(name) and text(head, f) is not None and text(before, f) is not None:
                k = next((k for k, x in self.d.entries.get(key, ({}, {}, {}))[2].items() if x["file"] == f), None)
                if k and (pick := self.d.decision(key, k)):
                    new = text(head if (pick == KEPT) == (how != "k") else after, f)
            elif "/tickets/" in f"/{f}" and text(head, f) is not None:
                new = self.filed_text(key, f, text(head, f), text(after, f))
            if new is not None and free_way(wt, os.path.join(wt, f)) and not os.path.islink(os.path.join(wt, f)):
                Path(wt, f).parent.mkdir(parents=True, exist_ok=True)
                Path(wt, f).write_bytes(F.encode(new))
                self.must(wt, "add", "-f", "--", f)

    def filed_text(self, key: str, f: str, here: str, there: str | None) -> str | None:
        st = re.search(r"/?tickets/(.+)-(\d+)-[^/]+\.md$", f)
        for p in self.d.names:
            for tid in (i for q, i in self.d.take if q == p) if st else []:
                if self.d.names[p].ticket(tid).replace("/", "-") == f"{st[1]}-{st[2]}" and self.d.key_of(self.t, p, self.t.records[p].ticket(tid)) == key:
                    return there if self.d.chosen(p, tid) in ("new", INCOMING) and there is not None else here
        return None

    def merge_entries(self, key: str, old: str, here: str, there: str, how: str) -> str:
        """Three DECISIONS.md joined entry by entry. An entry both sides changed is the one the user chose."""
        (_, a), (head, b), (new_head, c) = D.blocks(old), D.blocks(here), D.blocks(there)
        was, mine, theirs = dict(a), dict(b), dict(c)
        order, last = [k for k, _ in b], None
        for k, text in c:
            if k not in mine:
                if k not in was:
                    mine[k] = text
                    n = order.index(last) + 1 if last in order else len(order)
                    while n < len(order) and order[n] not in theirs:       # this copy's new ones come first
                        n += 1
                    order.insert(n, k)
            elif text.strip() != mine[k].strip() and text != was.get(k):
                pick = self.d.decision(key, k)
                if pick:
                    mine[k] = text if (pick == INCOMING) == (how != "k") else mine[k]
                else:
                    mine[k] = text
            last = k
        for k in was:                   # taken out there, and unchanged here
            if k not in theirs and mine.get(k) == was[k]:
                order.remove(k)
        out = (new_head if D.blocks(old)[0] == head else head)
        for k in order:
            out = out.rstrip("\n") + ("\n\n" if out.strip() else "") + mine[k].strip("\n") + "\n"
        return out

    # -- the suite
    def commands(self, key: str, r: dict) -> list[str]:
        """The repo's suite; without one, the Verify commands of the Tickets that arrive, as `loom bind` does."""
        lm, repo = self.loom_of(key)
        return lm.suite_of(repo) if lm else []

    def own_checks(self, key: str, c: str) -> list[str]:
        x = self.ticket_of(self.t, key).get(c)
        t = self.t.records[x[0]].tickets().get(x[1]) if x else None
        return [] if not t or "windows" in t.needs else t.verify

    def run(self, key: str, at: str, cmds: list[str]) -> dict[str, str]:
        """{command that fails: the end of its output} at one commit."""
        out = {}
        if not cmds:
            return out
        lm, repo = self.loom_of(key)
        wt = self.check_dir(key, at)
        if lm and key not in self.ready:
            lm.setup_worktree(Path(wt), repo)
            self.ready.add(key)
        suite = set(lm.suite_of(repo) or []) if lm else set()
        todo = [cmd for cmd in cmds if (at, cmd) not in self.checked]
        turn = limits.suite_turn(what=lm.repo_label(repo)) if lm and any(c in suite for c in todo) else contextlib.nullcontext()
        with turn:
            for cmd in cmds:
                if (at, cmd) not in self.checked:
                    rc, text = lm.sh(cmd, Path(wt), repo)[:2]
                    self.checked[at, cmd] = "" if rc == 0 else text or f"exit {rc}"
                if self.checked[at, cmd]:
                    out[cmd] = self.checked[at, cmd]
        return out

    def make(self, r: dict) -> str:
        """One branch of the result: its commit."""
        key, suite = r["key"], self.commands(r["key"], r)
        self.landed[key, r["to"]], self.undone[key, r["to"]] = [], set()
        name = r["to"] + (f" in {key[2:]}" if key != "0/." else "")
        known = set(self.run(key, r["old"] or r["start"], suite))
        if r["start"] != (r["old"] or r["start"]):
            late = set(self.run(key, r["start"], suite)) - known
            if late and r["picks"] is not None and self.pushed(self.t, key, r["b"], r["tip"]) == r["start"]:
                self.notes.append(f"{name}: with the work already on GitHub, the suite fails on {', '.join(f'`{x}`' for x in sorted(late))}")
            known |= late
        if known:
            self.notes.append(f"{name}: the suite fails before anything is added, on {', '.join(f'`{x}`' for x in sorted(known))}; that isn't counted against incoming work")
        if r["ff"] and not self.any_misfit(key, r["picks"]):
            own = [x for _, c in r["picks"] for x in self.own_checks(key, c)] if not suite else []
            if not set(self.run(key, r["tip"], suite or list(dict.fromkeys(own)))) - known:
                return r["tip"]
        head = self.replay(key, r, [], known)
        own = [x for how, c in r["picks"] if how == "t" and c in self.commits and not suite for x in self.own_checks(key, c)]
        if not set(self.run(key, head, suite or list(dict.fromkeys(own)))) - known:
            return head
        self.say(f"  {name}: a check fails with everything together; testing one Ticket at a time …")
        return self.replay(key, r, suite, known, one_by_one=True)

    def any_misfit(self, key: str, picks: list) -> bool:
        return any(self.misfit_key(key, how, c) in self.misfits or c in self.left for how, c in picks)

    def misfit_key(self, key: str, how: str, c: str) -> tuple | None:
        x = self.ticket_of(self.k if how == "k" else self.t, key).get(c)
        return ("k" if how == "k" else "t", *x) if x else None

    def replay(self, key: str, r: dict, suite: list[str], known: set[str], one_by_one: bool = False) -> str:
        head, wt = r["start"], self.check_dir(key, r["start"])
        self.landed[key, r["to"]], self.undone[key, r["to"]] = [], set()
        for how, c in r["picks"]:
            m = self.misfit_key(key, how, c)
            self.commits.pop(c, None)
            if how != "undo" and (m in self.misfits or c in self.left):
                continue
            why = ""
            if how != "undo" and m and (dep := self.lacks(m[1:]) if how == "t" else self.lacks_here(*m[1:])):
                why = f"it builds on {dep}, which isn't finished in the joined copy"
            else:
                try:
                    new = self.pick(key, wt, how, c)
                    if one_by_one and how != "undo" and new != head:
                        fails = self.run(key, new, suite or (self.own_checks(key, c) if how == "t" else []))
                        if bad := [x for x in fails if x not in known]:
                            why = f"with it, this fails: `{bad[0]}`\n\n```\n{fails[bad[0]]}\n```"
                except Conflict as exc:
                    if how == "undo":
                        raise F.Far(f"a Ticket GitHub already has can't be taken back on {r['to']}: {exc}. Choose this copy's version of it, or revert it yourself first") from None
                    why = str(exc)
            if why:
                self.must(wt, "reset", "-q", "--hard", head)
                self.clean(wt)
                if m:
                    self.misfits[m] = why
                else:
                    self.left[c] = key, f"{c[:9]} “{self.g(key, 'show', '-s', '--format=%s', c)}” on {r['to']}: {why.splitlines()[0]}"
                continue
            head = new
            (self.undone[key, r["to"]].add if how == "undo" else self.landed[key, r["to"]].append)(c)
            if how != "undo":
                self.commits[c] = {"was": c, "now": head, "ticket": self.d.names[m[1]].ticket(m[2]) if m and how == "t" else m[2] if m else None, "key": key}
        return head

    def branches(self) -> None:
        """Every branch, again until no misfit in one repo takes back work in another."""
        while True:
            n = len(self.misfits)
            for key in self.shared:
                mine = {r: "" for r in self.refs(self.k, key) if r not in self.refs(self.t, key) and r[11:] not in self.d._ticket_branches(self.k, key)}
                for ref in sorted({**self.refs(self.t, key), **mine}):
                    b = ref.removeprefix("refs/heads/")
                    if not ref.startswith("refs/heads/") or b in self.t_branches(key) or b.startswith("weave-saved/"):
                        continue
                    if r := self.recipe(key, b):
                        self.say(f"  {r['to']}{f' in {key[2:]}' if key != '0/.' else ''}: " + ("taking it as it is" if r["ff"] else f"replaying {many(len(r['picks']), 'commit')}") + " …")
                        self.heads[key, r["to"]] = self.make(r)
            self.missing()
            if len(self.misfits) == n:
                break
        self.drop_check()
        self.not_chosen()

    def begun_on(self, how: str, side: D.Copy, p: str, key: str, c: str) -> list[str]:
        """One side's unfinished Tickets in the result whose branch holds a commit."""
        out = []
        for b, (q, i) in sorted(self.d._ticket_branches(side, key).items()):
            took = self.d.chosen(q, i) if (q, i) in self.d.take else "same"
            if q == p and side.records[p].tickets()[i].state not in DONE and (took in ("new", INCOMING)) == (how == "t") and self.is_in(key, c, self.head(side, key, b)):
                out.append(i)
        return out

    def where(self, key: str, c: str) -> str:
        """A branch of the result that holds a commit, a saved one first."""
        on = self.g(key, "for-each-ref", "--format=%(refname:short)", "--contains", c, "refs/heads/").splitlines()
        return next((b for b in on if b.startswith(self.saved)), on[0] if on else "")

    def merged_in(self, side: D.Copy, p: str, tid: str) -> tuple[str, str]:
        """(repo, commit) where a side's finished Ticket was merged on one of its own branches."""
        key = self.d.key_of(side, p, side.records[p].ticket(tid))
        if key not in self.shared:
            return key, ""
        self._in = getattr(self, "_in", {})
        if (at := (side is self.t, key)) not in self._in:
            mine = self.d._ticket_branches(side, key)
            tips = [s for r, s in self.refs(side, key).items() if r.startswith("refs/heads/") and not r.startswith("refs/heads/weave-saved/") and r[11:] not in mine]
            self._in[at] = self.since_split(key, *tips)
        return key, next((c for c, x in self.ticket_of(side, key).items() if x == (p, tid) and c in self._in[at]), "")

    def since_split(self, key: str, *tips: str) -> set[str]:
        old = [s for r, s in self.d.rec["repos"].get(key, {"refs": {}})["refs"].items() if r.startswith("refs/heads/")]
        return set(self.g(key, "rev-list", *dict.fromkeys(tips), *[f"^{s}" for s in dict.fromkeys(old)], "--").split()) if tips else set()

    def holds(self, key: str) -> dict[str, set[str]]:
        """{branch of the result: the commits since the split whose changes it has}, as they were in the copy they come from."""
        tips = {r[11:]: s for r, s in self.refs(self.k, key).items() if r.startswith("refs/heads/") and not r.startswith("refs/heads/weave-saved/")}
        tips.update({b: s for (k, b), s in self.heads.items() if k == key})
        out = {}
        for b, tip in tips.items():
            out[b] = self.since_split(key, tip)
            for c in self.landed.get((key, b), []):         # a replayed merge brings what was merged with it
                out[b] |= {c, *self.g(key, "rev-list", c, f"^{c}^1", "--").split()}
            out[b] -= self.undone.get((key, b), set())
        return out

    def finished(self):
        """(side, record, Ticket, is it the version in the result) for every Ticket either copy finished since the split."""
        for how, side in (("k", self.k), ("t", self.t)):
            for p in self.d.names:
                for tid, t in side.records[p].tickets().items():
                    if t.state == "INTEGRATED" and (how == "k" or self.d.chosen(p, tid) != "same"):
                        theirs = self.d.chosen(p, tid) if (p, tid) in self.d.take else "same"
                        yield how, side, p, tid, theirs in ("new", INCOMING) if how == "t" else theirs != INCOMING

    def missing(self) -> None:
        """No Ticket stays finished without its change in the result, or without what it builds on."""
        have: dict[str, set[str]] = {}
        for how, side, p, tid, used in self.finished():
            if not used or (how, p, tid) in self.misfits:
                continue
            if how == "k" and (dep := self.lacks_here(p, tid)):
                self.misfits[how, p, tid] = f"it builds on {dep}, whose version from this copy isn't in the joined one"
                continue
            key, c = self.merged_in(side, p, tid)
            if c and key not in have:
                have[key] = set().union(*self.holds(key).values())
            if c and c not in have[key]:
                self.misfits[how, p, tid] = "its commit isn't on any branch of the joined copy"

    def not_chosen(self) -> None:
        """Say where a version of a Ticket that isn't the one in the result still is: a branch it was merged into with other work."""
        have: dict[str, dict[str, set[str]]] = {}
        for how, side, p, tid, used in self.finished():
            if used and (how, p, tid) not in self.misfits:
                continue
            key, c = self.merged_in(side, p, tid)
            if not c:
                continue
            named = (f"{p.rstrip('/')}: " if p else "") + (self.d.names[p].ticket(tid) if how == "t" else tid)
            if late := [self.d.names[p].ticket(i) if how == "t" else i for i in self.begun_on(how, side, p, key, c)]:
                self.notes.append(f"{', '.join(late)}: begun after {'the other' if how == 't' else 'this'} copy's version of {named} was finished, which isn't the one in the plan now. "
                                  f"The unfinished work still holds it and would bring it back: take it out there first")
            have.setdefault(key, self.holds(key))
            if on := sorted(b for b, cs in have[key].items() if c in cs and b not in self.d._ticket_branches(side, key)):
                self.notes.append(f"check {', '.join(on)}{'' if key == '0/.' else ' in ' + key[2:]}: it has the version of {named} finished in {'the other' if how == 't' else 'this'} copy, "
                                  f"which isn't the one in the plan now. It was merged there with other work, so loom left it")

    # -- putting the new commits in place
    def place(self) -> None:
        for (key, b), new in self.heads.items():
            old = self.head(self.k, key, b)
            r = self.k.repos[key]
            spots = [c for c in ({"at": key, **r["main"]}, *r["worktrees"]) if c["ref"] == f"refs/heads/{b}"]
            if new == old:
                continue
            if old and not self.is_in(key, old, new):          # something of this copy's was left out, or replayed as new commits
                self.must(self.path(key), "update-ref", f"refs/heads/{self.saved}kept/{b}", old)
            for c in spots:
                self.advance(self.path(c["at"]), old, new, c)
            if not spots:
                self.must(self.path(key), "update-ref", f"refs/heads/{b}", new)
                self.outside(key, b)

    def outside(self, key: str, b: str) -> None:
        for p in [x for x in self.g(key, "worktree", "list", "--porcelain").split("\n\n") if f"branch refs/heads/{b}" in x.splitlines()]:
            self.notes.append(f"your worktree {os.path.basename(p.splitlines()[0][9:])}, outside the project, has {b} checked out, and that branch moved on. Look at `git status` there")

    def advance(self, wt: str, old: str, new: str, c: dict) -> None:
        """Move a checked-out branch on and keep this copy's uncommitted edits."""
        rows = [x for x in F.git(wt, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all").split("\0") if x]
        clash = []
        with tempfile.TemporaryDirectory(dir=os.path.dirname(self.tops[0])) as tmp:
            for n, row in enumerate(rows):
                f = row[3:]
                if not f.endswith("/") and os.path.lexists(os.path.join(wt, f)):
                    copy_file(os.path.join(wt, f), os.path.join(tmp, str(n)))
            self.must(wt, "reset", "-q", "--hard", new)
            for n, row in enumerate(rows):
                f, mine = row[3:], os.path.join(tmp, str(n))
                if f.endswith("/"):
                    continue
                here = os.path.join(wt, f)
                was, now = (F.git(wt, "rev-parse", "--verify", "-q", f"{x}:{f}", check=False) for x in (old, new))
                if not os.path.lexists(mine):                   # deleted here, without a commit
                    if was == now and os.path.lexists(here):
                        os.unlink(here)
                    elif was != now:
                        clash.append(f)
                    continue
                if was != now and now and not f.startswith(".orchestrator/") and not os.path.islink(mine):
                    base, theirs = mine + ".base", mine + ".new"
                    for ref, to in ((old, base), (new, theirs)):
                        Path(to).write_bytes(F.encode(F.git(wt, "show", f"{ref}:{f}", check=False) or ""))
                    if F.git(wt, "merge-file", "-q", mine, base, theirs, check=False) is None:
                        copy_file(os.path.join(self.k_side(wt), f), mine)         # as it was, before merge-file marked it
                        clash.append(f)
                if not free_way(wt, here) or (os.path.isdir(here) and not os.path.islink(here)):
                    raise F.Far(f"your uncommitted {f} has no place in the joined copy: the other copy made a link, a file or a folder of that name. Commit it, or move it away, first")
                copy_file(mine, here)
        if clash := [f for f in clash if not f.startswith(".orchestrator/")]:
            self.notes.append(f"your uncommitted edits stay as they were in {', '.join(clash[:8])}, where incoming commits changed the same lines. `git diff` shows what they take back")

    def k_side(self, wt: str) -> str:
        """The Kept copy's folder for one in the result."""
        for a, b in zip(self.tops, self.k.tops):
            if wt == a or wt.startswith(a + os.sep):
                return b + wt[len(a):]
        return wt

    # -- Tickets, with their records, branches and worktrees
    def tickets(self) -> None:
        for (p, tid) in sorted(self.d.take):
            if self.d.chosen(p, tid) in ("new", INCOMING):
                self.ticket(p, tid)

    def ticket(self, p: str, tid: str) -> None:
        d, lm, nm = self.d, self.recs[p], self.d.names[p]
        to, there = nm.ticket(tid), d.ticket_facts(self.t, p, tid)
        key, orch = there["key"], self.t.records[p].orch
        here = d.ticket_facts(self.k, p, tid) if d.chosen(p, tid) == INCOMING else {}
        if here:
            self.set_aside(p, here)
            for f in [f for f in d.k.files if self.is_of(p, f, tid)]:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(self.path(f))
        own = f"0/{p}.orchestrator/"
        for f in sorted(f for f in d.t.files if self.is_of(p, f, tid)):
            rel = f[len(own):]
            if D.TICKET_SESSION.fullmatch(rel) and there["t"].state in DONE:
                continue
            dest = lm.orch / d.new_rel(p, rel)
            copy_file(orch / rel, dest)
            if D.TICKET_FILE.fullmatch(rel):
                workspace.put(dest, nm.ticket_text(there["t"].text, d.base_ids[p].get(tid, ""), tid))
            elif nm and dest.suffix == ".md" and not dest.is_symlink():
                dest.write_bytes(F.encode(nm.text(D.read(orch / rel), "")))
        t = there["t"]
        if orch not in t.path.parents:                  # filed in its Area (ADR-0029): there once its commit is
            f, n = to.split("/")
            if not (lm.root / self.new_path(t.path.relative_to(self.t.records[p].root).as_posix(), nm)).exists():
                slug = t.path.name.removeprefix(tid.replace("/", "-") + "-")
                dest = lm.orch / "features" / f / "issues" / f"{n}-{slug}"
                dest.parent.mkdir(parents=True, exist_ok=True)
                workspace.put(dest, nm.ticket_text(t.text, "", tid))
        if key not in self.shared:
            return
        b = "weave/" + to.replace("/", "-")
        if there["sha"]:
            self.must(self.path(key), "update-ref", f"refs/heads/{b}", there["sha"])
        if there["wt"] and there["sha"]:
            t2 = lm.ticket(to)
            self.worktree(key, lm.ticket_worktree(t2), b, F.at(self.t.tops, there["wt"]["at"]), there["wt"]["name"])

    def is_of(self, p: str, f: str, tid: str) -> bool:
        own = f"0/{p}.orchestrator/"
        if not f.startswith(own):
            return False
        m = next((m for rx in (D.TICKET_FILE, D.TICKET_REC, D.TICKET_SESSION) if (m := rx.fullmatch(f[len(own):]))), None)
        return bool(m) and f"{m.groupdict().get('f') or m.groupdict().get('g')}/{int(m['n']):02d}" == tid

    def set_aside(self, p: str, x: dict) -> None:
        """This copy's side of a Ticket the user gave up: its commits and edits on a saved branch."""
        import spool
        key, b = x["key"], x["branch"]
        if x["wt"]:
            wt = self.path(x["wt"]["at"])
            if x["wt"]["dirty"]:
                ref = f"refs/heads/{self.saved}kept-edits/{b}"
                left = spool.snapshot(wt, ref, self.mid, [x["wt"]["head"]], [])
                self.notes.append(f"this copy's uncommitted edits for {x['t'].id} are on {ref[11:]}" + (f" (not {', '.join(left[:5])})" if left else ""))
            F.git(self.path(key), "worktree", "remove", "--force", wt, check=False)
            system.rmtree(wt, ignore_errors=True)
            F.git(self.path(key), "worktree", "prune", check=False)
        if x["sha"] and self.d.take[p, x["t"].id] == "ask":
            self.must(self.path(key), "update-ref", f"refs/heads/{self.saved}kept/{b}", x["sha"])

    def worktree(self, key: str, wt: Path, b: str, src: str, name: str) -> None:
        """An unfinished Ticket's worktree exactly as it is there: its files, and what is staged."""
        repo = self.path(key)
        if wt.exists():
            F.git(repo, "worktree", "remove", "--force", str(wt), check=False)
            system.rmtree(wt, ignore_errors=True)
        wt.parent.mkdir(parents=True, exist_ok=True)
        self.must(repo, "worktree", "add", "-q", "--no-checkout", "-f", str(wt), b)
        dot = T.read(wt / ".git")
        (wt / ".git").unlink()                  # hidden on Windows, which lets nobody write over it
        copy_tree(src, str(wt), False)          # its .git file comes along, and still names the repo it came from
        T.write(wt / ".git", dot)
        old, new = Path(self.t.path(key), ".git", "worktrees", name), Path(F.git(wt, "rev-parse", "--absolute-git-dir").strip())
        for f in ("index", "MERGE_HEAD", "MERGE_MODE", "MERGE_MSG", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
            if (old / f).exists():
                shutil.copy2(old / f, new / f)
        F.new_sizes(str(wt))

    # -- files of the record and the project
    def files(self) -> None:
        d = self.d
        for p, lm in self.recs.items():
            if p not in d.names:
                continue
            src = self.t.records[p].orch
            for rel in d.files_to_copy(p):
                dest = lm.orch / d.new_rel(p, rel)
                copy_file(src / rel, dest)
                if dest.suffix == ".md" and not dest.is_symlink():
                    dest.write_bytes(F.encode(d.incoming_text(p, rel)))
            for rel in d.gone[p]:
                (lm.orch / rel).unlink(missing_ok=True)
        for key, sub in d.loose_files():
            nm = self.names_of(key) or Names()
            rel = f"{key[2:]}/{sub}" if key != "0/." else sub
            old = d.plan_at_split(rel) or ""
            text = nm.text(D.read(self.t.path(key) / sub), old)
            dest = Path(self.path(key), self.new_path(sub, nm))
            if dest.is_symlink():
                self.notes.append(f"{rel} is a link here, so the other copy's version stays there")
                continue
            if not self.fits(dest, rel):
                continue
            have = D.read(dest)
            if sub.endswith("DECISIONS.md") and have:
                text = self.merge_entries(key, old, have, text, "t")
            elif have and areas.ADR_FILE.match(dest.name) and have != old:
                k = next((k for k, x in d.entries[key][2].items() if x["file"] == sub), None)
                text = have if k and d.decision(key, k) == KEPT else text
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(F.encode(text))
        for f in d.settings:
            if self.fits(self.path(f), f[2:]):
                copy_file(F.at(self.t.tops, f), self.path(f))

    def fits(self, dest: str | Path, name: str) -> bool:
        if free_way(self.tops[0], dest) and (os.path.islink(dest) or not os.path.isdir(dest)):
            return True
        self.notes.append(f"{name} stays in the other copy: its folder here is a link, or something else has its name")
        return False

    def settings(self, answers: dict[str, dict[str, str]]) -> None:
        """Values the user chose from the other copy's settings files. They go from file to file and nowhere else."""
        for f, picks in answers.items():
            mine, theirs = Path(self.path(f)), D.read(self.t.path(f))
            if INCOMING not in picks.values() or not self.fits(mine, f[2:]):
                continue
            if picks.get("") != INCOMING and mine.is_symlink():
                self.notes.append(f"{f[2:]} is a link here, so loom didn't write the settings you chose into it. Copy them yourself")
                continue
            if picks.get("") == INCOMING:
                copy_file(self.t.path(f), mine)
                continue
            text = D.read(mine)
            for name, pick in picks.items():
                if not name or pick != INCOMING:
                    continue
                rx = lambda s, n=name: [m for m in D.redact.ENV_LINE.finditer(s) if m["k"] == n]  # noqa: E731
                old, new = rx(text), rx(theirs)
                line = new[-1][0].rstrip("\r\n") if new else ""
                if old:
                    text = text[:old[-1].start()] + line + text[old[-1].end():]
                elif line:
                    text = text + ("" if text.endswith("\n") or not text else "\n") + line.lstrip("\n") + "\n"
            if not mine.exists():           # deleted here: owner-only from the first byte
                mine.parent.mkdir(parents=True, exist_ok=True)
                mine.unlink(missing_ok=True)
                os.close(os.open(mine, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            mine.write_bytes(F.encode(text))

    # -- saved branches
    def save_rest(self) -> list[str]:
        """Whatever of the Incoming copy's commits the result doesn't reach goes on saved branches. Returns their names."""
        out = []
        for key in self.shared:
            repo, at = self.path(key), "" if key == "0/." else f" in {key[2:]}"
            old = set(self.d.rec["repos"].get(key, {"refs": {}})["refs"].values()) | set(self.refs(self.k, key).values())
            for ref, sha in sorted(F.refs_of(repo).items()):
                if not ref.startswith(IN) or ref.startswith(f"{IN}remotes/"):
                    continue
                kind, _, name = ref[len(IN):].partition("/")
                if kind == "staged":
                    continue
                if kind == "tags":
                    if (have := self.g(key, "rev-parse", "--verify", "-q", f"refs/tags/{name}")) and have != sha:
                        self.notes.append(f"tag {name}{at} differs there; this copy's stays")
                    elif not have:
                        self.must(repo, "update-ref", f"refs/tags/{name}", sha)
                    continue
                if kind in ("heads", "detached") and (sha in old or self.g(key, "for-each-ref", "--count=1", "--contains", sha, "refs/heads/")):
                    continue
                if name.startswith("weave-saved/"):
                    self.must(repo, "update-ref", f"refs/heads/{name}", sha)
                    continue
                b = self.saved + (name if kind == "heads" else f"{kind}/{name}")
                self.must(repo, "update-ref", f"refs/heads/{b}", sha)
                out.append(b + at)
            out += [r[11:] + at for r in sorted(F.refs_of(repo)) if r.startswith(f"refs/heads/{self.saved}kept/")]
        return out

    def drop_refs(self) -> None:
        for key in self.shared:
            for ref in F.refs_of(self.path(key)):
                if ref.startswith(IN):
                    self.must(self.path(key), "update-ref", "-d", ref)

    # -- the logs and what follows from them
    def join_logs(self) -> None:
        """Each record's two logs in time order from where they parted. Nothing is dropped, and each side keeps its order."""
        for p, lm in self.recs.items():
            if p not in self.d.names:
                continue
            n, nm = self.d.parted(p), self.d.names[p]
            mine, theirs = self.d.log(self.k, p), self.d.log(self.t, p)
            a, b = mine[n:], [self.renamed(x, nm) for x in theirs[n:]]
            stamp = lambda x: (re.search(r'"ts": "([^"]*)"', x) or ["", ""])[1]  # noqa: E731
            out = mine[:n]
            while a or b:
                out.append((a if not b or (a and stamp(a[0]) <= stamp(b[0])) else b).pop(0))
            late = self.recs[p].orch / "events.jsonl"         # what building it added, such as a warning already given
            extra = [x for x in D.read(late).splitlines() if x.strip()][len(mine):]
            workspace.put(late, "".join(x + "\n" for x in out + extra))

    @staticmethod
    def renamed(line: str, nm: Names) -> str:
        if not nm:
            return line
        try:
            e = json.loads(line)
        except ValueError:
            return line
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("ticket"):
            e["ticket"] = nm.ticket(e["ticket"])
        if d.get("feature") in nm.features:
            d["feature"] = nm.features[d["feature"]]
        if isinstance(d.get("tickets"), dict):
            d["tickets"] = {nm.ticket(i): v for i, v in d["tickets"].items()}
        elif isinstance(d.get("tickets"), list):
            d["tickets"] = [nm.ticket(i) if isinstance(i, str) else i for i in d["tickets"]]
        if isinstance(d.get("features"), list):
            d["features"] = [nm.features.get(f, f) for f in d["features"]]
        of = lambda k: changes.key(nm.features.get(changes.feature_of(k), changes.feature_of(k)), changes.number(k))  # noqa: E731  a Change (ADR-0045)
        d.update({x: of(d[x]) for x in ("change", "under") if isinstance(d.get(x), str)})
        d.update({x: [of(k) for k in d[x]] for x in ("changes", "joined") if isinstance(d.get(x), list)})
        if isinstance(d.get("rests_on"), dict):
            d["rests_on"] = {of(k): v for k, v in d["rests_on"].items()}
        if e.get("ev") in ("approve", "scope-noted") and isinstance(d.get("scope"), dict):
            d["scope"] = {nm.ticket(i): v for i, v in d["scope"].items()}
        return json.dumps(e, sort_keys=True)

    def plan_of(self, lm, feature: str, nm: Names | None = None, name: str = "", base: dict | None = None) -> str:
        """A Feature's plan as one text: its spec and its Tickets, without how far they are."""
        spec = D.read(changes.spec(lm, feature))
        rows = {}
        for i, t in lm.in_change(feature).items():
            text = nm.ticket_text(t.text, (base or {}).get(i, ""), i) if nm else t.text
            rows[(nm.ticket(i) if nm else i).split("/")[1]] = D.signature(text)
        return json.dumps([nm.text(spec, "") if nm else spec, sorted(rows.items())])

    def approvals(self) -> dict[str, list[str]]:
        """Per record, the approved Features whose plan isn't one the user approved: a mix of both sides' plans."""
        out = {}
        for p, lm in self.recs.items():
            if p not in self.d.names:
                continue
            nm, k, t = self.d.names[p], self.k.records[p], self.t.records[p]
            ka, ta = k.approved_features(), t.approved_features()
            back = {v: a for a, v in nm.features.items()}
            bad = []
            for f in sorted(lm.approved_features()):
                now, there = self.plan_of(lm, f), changes.key(back.get(changes.feature_of(f), changes.feature_of(f)), changes.number(f))
                ok = (f in ka and self.plan_of(k, f) == now) or (there in ta and self.plan_of(t, there, nm, base=self.d.base_ids[p]) == now)
                if not ok and lm.in_change(f):
                    bad.append(f)
            out[p] = bad
        return out

    def yeses(self, p: str) -> dict:
        """The user's yes for each unfinished Ticket (ADR-0036), as it was in the copy the Ticket comes from. The other copy's
        yes counts only for the same text. A finished one that goes back to REWORK had its yes. `scope` is the text each yes was
        for, under the new numbers: a part changed since then keeps its old mark, so it still counts as changed. A yes that
        recorded no scope stays without one."""
        nm, sides = self.d.names[p], {KEPT: self.k.records[p], INCOMING: self.t.records[p]}
        tix, late = {x: r.tickets() for x, r in sides.items()}, {x: r.waits_for_yes() for x, r in sides.items()}
        yes, held = {x: {} for x in sides}, {}        # Ticket -> what the yes was for, and what of that no longer matches
        for x, r in sides.items():
            open_, done = r._yeses(), r._yeses(finished=True)
            held[x] = set(late[x]) | open_[1]
            for i, t in tix[x].items():
                said, _, older, marks = done if t.state == "INTEGRATED" else open_
                if i in said or t.state == "INTEGRATED" or (t.feature in older and (0,) < t.planned_with < (0, 27, 1)):
                    mark = marks.get(i) or {}
                    yes[x][i] = mark, {k for k, v in t.scope.items() if mark and v != mark.get(k)}
        out = {"covered": [], "waiting": [], "scope": {}}
        for x, other in ((KEPT, INCOMING), (INCOMING, KEPT)):
            for i, t in sorted(tix[x].items()):
                pick = self.d.chosen(p, i) if x == INCOMING or i in tix[INCOMING] else KEPT
                clash = pick == "new" and i in tix[KEPT]            # two Tickets that share only a number
                if pick not in ("new", INCOMING) if x == INCOMING else pick == INCOMING:
                    continue            # the other side's version is the one in the result
                name, back = nm.ticket(i) if x == INCOMING else i, ("t" if x == INCOMING else "k", p, i) in self.misfits
                if t.state in DONE and not back:
                    continue
                twin = None if clash else tix[other].get(i)
                same = twin and D.signature(twin.text) == D.signature(t.text)
                have = [y for y in ((x, other) if same else (x,)) if i in yes[y]]
                fits = sorted((y for y in have if not yes[y][i][1]), key=lambda y: not yes[y][i][0])       # one with a mark first
                if have:
                    y = (fits or have)[0]
                    mark, changed = yes[y][i]
                    out["covered"].append(name)
                    if mark:
                        out["scope"][name] = {k: mark.get(k, "") if k in changed else v for k, v in self.recs[p].ticket(name).scope.items()}
                if any(i in held[y] for y in (fits[:1] or ((x, other) if same else (x,)))):
                    out["waiting"].append(name)
        return out

    def record(self) -> dict[str, list[str]]:
        """The `rejoin` event, the misfits, and the plans that need the user's yes again."""
        again = self.approvals()
        for p, lm in self.recs.items():
            if p not in self.d.names:
                continue
            nm, d = self.d.names[p], self.d
            keys = {k for k in self.shared if self.d.record_of_repo(k) == p}
            numbers = {**nm.features, **nm.tickets, **{f"{c}-{n:02d}": f"{c}-{m:02d}" for (c, n), m in nm.decisions.items()}, **({} if p else d.tasks)}
            with lm.lock():
                lm.event("rejoin", None, id=self.mid, numbers=numbers, unapproved=again[p], **self.yeses(p),
                         commits=[{x: y for x, y in c.items() if x != "key" and y} for c in self.commits.values() if c["key"] in keys],
                         kept=sorted(i for q, i in d.take if q == p and d.chosen(q, i) == KEPT), incoming=sorted(nm.ticket(i) for q, i in d.take if q == p and d.chosen(q, i) == INCOMING))
                for (side, q, tid), why in sorted(self.misfits.items()):
                    if q == p:
                        self.send_back(lm, side, tid, why)
                for f in again[p]:
                    for t in lm.tickets(f).values():
                        if t.state == "READY":
                            lm.move(t, "PLANNED", "the joined plan waits for approval")
        return again

    def send_back(self, lm, side: str, tid: str, why: str) -> None:
        p = next(p for p, r in self.recs.items() if r is lm)
        copy = self.t if side == "t" else self.k
        t = lm.ticket(self.d.names[p].ticket(tid) if side == "t" else tid)
        key = self.d.key_of(copy, p, copy.records[p].ticket(tid))
        merged = next((c for c, x in self.ticket_of(copy, key).items() if x == (p, tid)), "")
        b = lm.ticket_branch(t)
        work = merged and self.g(key, "rev-parse", "--verify", "-q", f"{merged}^2")
        if work and not self.g(key, "rev-parse", "--verify", "-q", f"refs/heads/{b}"):
            self.must(self.path(key), "update-ref", f"refs/heads/{b}", work)
        self.api.send_back(lm, t, f"This Ticket was finished in {'the other copy' if side == 't' else 'this copy'} of the project, and doesn't fit into the joined one: {why}\n\n"
                                  f"Its work is on `{b}`. Bring it up to date with `{lm.feature_branch(t.change)}`, then re-run Verify.")

    def finish_records(self) -> None:
        """File Features that both sides finished together, and rebuild what is generated."""
        for p, lm in self.recs.items():
            if p not in self.d.names:
                continue
            with lm.lock():
                for f in changes.groups(lm.tickets()):
                    ts = list(lm.in_change(f).values())
                    if not ts or not all(t.state in DONE for t in ts) or lm.filed(f) or not areas.has_any(lm.root) or self.was_done(p, f):
                        continue
                    for repo in lm.feature_repos(ts):
                        if lm.branch_exists(lm.feature_branch(f), repo):
                            lm.ensure_worktree(lm.integration_worktree(f, repo), lm.feature_branch(f), repo=repo)
                    for line in self.api.file_tickets(lm, f):
                        self.say(f"  {line}")
                if areas.has_any(lm.root):
                    areas.write(lm.root, lm.wide_areas())
                lm.rebuild(promote=True)
        if self.loom.split and (ring := hubs.circle(hubs.tasks(self.loom))):
            self.notes.append(f"Tasks of the group of repos (one folder over several git repos that belong together) now wait for each other in a circle: {', '.join(ring)}. Change the order with `weave across-repos <task> --after REPO=REPO`")

    def was_done(self, p: str, f: str) -> bool:
        """One side alone had finished this Feature, so its Tickets were filed there, or never will be."""
        back = {b: a for a, b in self.d.names[p].features.items()}
        return any(ts and all(t.state in DONE for t in ts.values()) for ts in (self.k.records[p].in_change(f), self.t.records[p].in_change(changes.key(back.get(changes.feature_of(f), changes.feature_of(f)), changes.number(f)))))

    def all(self) -> list[str]:
        """Everything after the questions. Returns the saved branches."""
        self.branches()
        self.place()
        self.tickets()
        self.files()
        self.join_logs()
        saved = self.save_rest()
        workspace.forget()
        return saved
