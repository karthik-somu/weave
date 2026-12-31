"""changes: the rounds of work on a Feature that lasts (v0.32, ADR-0045). Standard library only.

A Feature has Changes, and each Change has its own Tickets, branch and pull request. A Ticket says `**Change:** 2`; without
the line it is in Change 1, so a project from before v0.32 reads as it did. A Change is named by its key: `auth` is the first
one of the Feature auth, on the branch weave/auth, and `auth.2` the second, on weave/auth.2.

Here: which Change may be built in a repo now, which branch one starts from, and what happens to it when an earlier one is
merged, fixed or rejected. The page of a Feature is motif.py's. Everything is read from the Tickets, git and the events.
"""
from __future__ import annotations

import contextlib
import re
import sys
from collections import defaultdict
from pathlib import Path

import hubs
import limits
import pulls
import unattended as U
import workspace

FINAL = U.FINAL
UPKEEP = "upkeep"                      # the standing Feature for work that belongs to no other
STARTED = ("IN_PROGRESS", "PAUSED", "AWAITING_VERIFICATION", "REWORK", "VERIFIED", "INTEGRATED")
KEY = re.compile(r"([a-z0-9][a-z0-9-]*)(?:\.(\d+))?")


def _api(loom):
    return sys.modules[type(loom).__module__]


# ---------------------------------------------------------------- names

def key(feature: str, n: int) -> str:
    return feature if n <= 1 else f"{feature}.{n}"


def feature_of(k: str) -> str:
    return k.partition(".")[0]


def number(k: str) -> int:
    return int(k.partition(".")[2] or 1)


def of(t) -> str:
    """The Change of a Ticket, or of its row in a snapshot."""
    return (t.get("change") or t["feature"]) if isinstance(t, dict) else t.change


def _get(t, name: str):
    return t[name] if isinstance(t, dict) else getattr(t, name)


def groups(tix: dict) -> dict[str, list]:
    """Every Change with its Tickets, in the order of Feature and number."""
    out = defaultdict(list)
    for t in tix.values():
        out[of(t)].append(t)
    return {k: out[k] for k in sorted(out, key=lambda k: (feature_of(k), number(k)))}


def over(ts: list) -> bool:
    return bool(ts) and all(_get(t, "state") in FINAL for t in ts)


def built(ts: list) -> bool:
    """Every Ticket is merged into the Change's branch, or was cancelled, and there is work on it."""
    return over(ts) and any(_get(t, "state") == "INTEGRATED" for t in ts)


def each(feats: list[dict]) -> list[dict]:
    """The Changes of every Feature in a snapshot, each as a Feature with one Change looks."""
    return [c for f in feats for c in f.get("changes") or [f]]


def whole(slug: str, rows: list[dict]) -> dict:
    """A Feature's row in the snapshot. With one Change it is that Change's, as before v0.32."""
    if len(rows) == 1:
        return rows[0]
    now = next((r for r in rows if not r["done"]), rows[-1])
    out = {**now, "slug": slug, "title": rows[0]["title"], "approved": all(r["approved"] for r in rows),
           "tickets": [i for r in rows for i in r["tickets"]], "counts": {s: sum(r["counts"][s] for r in rows) for s in rows[0]["counts"]},
           "done": all(r["done"] for r in rows), "repos": list(dict.fromkeys(x for r in rows for x in r["repos"])), "changes": rows}
    for k in ("added", "provisional"):
        out.pop(k, None)
        if xs := [i for r in rows for i in r.get(k, [])]:
            out[k] = xs
    return out


def spec(loom, k: str) -> Path:
    """Where a Change's spec is, when it has one. A small Change has none."""
    return loom.orch / "features" / feature_of(k) / ("spec.md" if number(k) == 1 else f"change-{number(k)}.md")


def to_read(loom, k: str) -> Path:
    """What a worker reads about the Feature: the Change's own spec, else the Feature's page, else its first spec."""
    page = loom.orch / "features" / feature_of(k) / "feature.md"
    return next((p for p in (spec(loom, k), page) if p.exists()), spec(loom, feature_of(k)))


def title(loom, k: str, ts: list) -> str:
    import textio as T
    p = spec(loom, k)
    if p.exists() and (m := re.search(r"^#\s+(.+)$", T.read(p), re.M)):
        return m[1].strip()
    if number(k) == 1:
        return k
    return _get(ts[0], "title") if len(ts) == 1 else f"{feature_of(k)}, Change {number(k)}"


# ---------------------------------------------------------------- planning: which Change a new Ticket is in

def place(loom, tix: dict) -> list[str]:
    """Give each new Ticket of a Feature its Change: the one that is still open, else the next. Returns what is wrong."""
    old = [t for t in tix.values() if t.get("state")]
    new = [t for t in tix.values() if not t.get("state")]
    by = defaultdict(list)
    for t in old:
        by[t.change_no].append(t)
    last = max(by, default=0)
    after = last + 1 if not last or over(by[last]) else last
    out = []
    for t in new:
        if not t.get("change"):
            if after > 1:
                t.set_field("Change", str(after))
        elif not re.fullmatch(r"[1-9]\d*", t.get("change").strip("` ")):
            out.append(f"{t.id}: Change is a number, not '{t.get('change')}'")
        elif over(by[t.change_no]):
            out.append(f"{t.id}: Change {t.change_no} is finished, so new work is Change {after} (leave the Change line out)")
    used = {t.change_no for t in tix.values()}
    if gaps := [n for n in range(1, max(used)) if n not in used]:
        out.append(f"{next(iter(tix.values())).feature}: no Ticket is in Change {gaps[0]}; Changes are numbered without gaps")
    return out


def twice(loom, feature: str) -> list[str]:
    """Ticket numbers that are used twice. An id names one Ticket for as long as the Feature lasts."""
    api, seen, out = _api(loom), {}, []
    d = loom.orch / "features" / feature / "issues"
    files = [(p, int(m["num"])) for p in (sorted(d.iterdir()) if d.exists() else []) if (m := api.FILE_RE.match(p.name))]
    ended = {e["ticket"] for e in loom.events()[0] if e.get("ev") == "transition" and e.get("ticket") and (e.get("data") or {}).get("to") in FINAL}
    free = next_number(loom, feature)
    for p, n in files:
        i = f"{feature}/{n:02d}"
        if n in seen:
            out.append(f"{i}: two files have this number, {seen[n]} and {p.name}; the next free one is {free:02d}")
        elif i in ended and not api.Ticket(p, feature).get("state"):
            out.append(f"{i}: this number was used before; the next free one is {free:02d}")
        seen[n] = p.name
    return out


def next_number(loom, feature: str) -> int:
    """The next Ticket number of a Feature: numbers go on, also after a Ticket's file is gone."""
    d = loom.orch / "features" / feature / "issues"
    nums = [int(m[1]) for p in (d.iterdir() if d.exists() else []) if (m := re.match(r"(\d+)-.*\.md$", p.name))]
    nums += [int(i.split("/")[1]) for i in loom.filed(feature)]
    nums += [int(m[1]) for e in loom.events()[0] if (m := re.fullmatch(re.escape(feature) + r"/(\d+)", str(e.get("ticket") or "")))]
    return max(nums, default=0) + 1


def circles(loom, feature: str, tix: dict) -> list[str]:
    """Changes that wait for each other can't each be built as a whole."""
    g = groups(tix)
    needs = {k: {of(tix[d]) for t in ts for d in t.deps if d in tix} - {k} for k, ts in g.items()}
    return [f"'{k}' and '{x}' each wait for a Ticket of the other, so their work alternates. Better: move Tickets so that one can be finished first"
            for k in g if feature_of(k) == feature for x in sorted(needs[k]) if k in needs[x] and not over(g[k])]


# ---------------------------------------------------------------- what the events say

class Log:
    """What happened to each Change. An event about a Ticket counts for the Change that the Ticket is in."""

    def __init__(self, loom, tix: dict):
        self.began: dict[str, int] = {}           # Change → when its first Ticket started
        self.ids: set[str] = set()                # Tickets that ever started
        self.ended: dict[str, int] = {}           # Change → when its latest Ticket was merged into it
        self.commit: dict[str, str] = {}
        self.yes: dict[str, int] = {}
        self.pulls: dict[tuple[str, str], str] = {}          # (repo, branch) → its pull request into the base branch
        self.merged: dict[str, str] = {}
        self.rejected: dict[str, str] = {}
        self.stopped: dict[str, str] = {}
        self.rests: dict[tuple[str, str], dict[str, str]] = {}      # (Change, repo) → what its branch started from: Change → commit
        self.based: set[tuple[str, str, str]] = set()                # (Change, repo, the one below) that has the base branch in it
        at = {i: of(t) for i, t in tix.items()}
        base = {(r.name): loom.base_of(r) for r in repos(loom)}
        for n, e in enumerate(loom.events()[0]):
            ev, d, k = e.get("ev"), e.get("data") or {}, at.get(e.get("ticket"))
            if ev == "transition" and k and d.get("to") == "IN_PROGRESS":
                self.ids.add(e["ticket"])
                self.began.setdefault(k, n)
            elif ev == "transition" and k and d.get("to") == "INTEGRATED":
                self.ended[k], self.commit[k] = n, d.get("commit") or self.commit.get(k, "")
                self.merged.pop(k, None)          # more work on it, which isn't merged
            elif ev == "approve":
                for x in d.get("changes") or [d.get("feature")]:
                    self.yes.setdefault(x, n)
            elif ev == "pull" and d.get("base") == base.get(d.get("repo")):
                self.pulls[d["repo"], d["branch"]] = d["url"]
            elif ev in ("change-merged", "merged") and (x := d.get("change") or d.get("feature")):
                self.merged[x] = d.get("url") or ""
                self.rejected.pop(x, None)
            elif ev == "change-rejected":
                self.rejected[d["change"]] = d["why"]
            elif ev == "change-stopped":
                self.stopped.update({x: d["why"] for x in d["changes"]})
            elif ev == "change-kept":
                self.stopped.pop(d["change"], None)
            elif ev == "branch" and d.get("rests_on"):
                self.rests[d["change"], d.get("repo") or repos(loom)[0].name] = d["rests_on"]
            elif ev == "change-on-base":
                self.based.add((d["change"], d["repo"], d["under"]))

    def below(self, k: str) -> list[str]:
        """Every Change that this one's branch holds the work of, the first to be merged first."""
        out: list[str] = []
        for x in dict.fromkeys(p for (c, _), ps in self.rests.items() if c == k for p in ps):
            out += [y for y in (*self.below(x), x) if y not in out]
        return out

    def above(self, k: str) -> list[str]:
        return sorted({c for c, _ in self.rests if k in self.below(c)})


def repos(loom) -> list:
    return loom.repos() if loom.ws and not loom.split else [workspace.hub(loom.root)]


# ---------------------------------------------------------------- one Change at a time in a repo

def running(loom) -> dict | None:
    """The Unattended run that goes on. Every look at a plan asks this, so a half-written line in the events may not stop it."""
    try:
        return U.active(loom)
    except UnicodeDecodeError:
        return None


def queue_order(loom) -> list[str]:
    """The Changes of the run that goes on, in the order of its Queue. Added ones go to the end, or next when they are urgent."""
    if not running(loom):
        return []
    out: list[str] = []
    at = {loom.mark(i): of(t) for i, t in loom.tickets().items()}
    for e in loom.top.events()[0]:
        d = e.get("data") or {}
        if e.get("ev") in ("queue-start", "queue-add"):
            ks = list(dict.fromkeys(at[i] for i in d.get("tickets") or {} if i in at))
            out = ks if e["ev"] == "queue-start" else ks + [k for k in out if k not in ks] if d.get("next") else out + [k for k in ks if k not in out]
    return out


class Turn:
    """Which Change may be built in each repo now: the one that was begun, until every Ticket of it is done. `want`: the
    Change the user asked for, which goes first when none was begun."""

    def __init__(self, loom, tix: dict, want: str = ""):
        import lend                 # it uses this module
        self.tix, self.groups = tix, groups(tix)
        self.lend = lend.Rules(loom)
        self.log = lg = Log(loom, tix)
        late = _run(loom.queue)["late"].get(loom.name, set()) if loom.queue else set()     # built, but the run couldn't open its pull request yet
        self.late = {k for k in late if k in self.groups}
        self.open = [k for k, ts in self.groups.items() if (not over(ts) or k in self.late) and not self.lend.theirs(k)]
        self.begun = sorted((k for k in self.open if k not in lg.stopped and any(t["state"] in STARTED or t["id"] in lg.ids for t in self.groups[k])), key=lambda k: lg.began.get(k, -1))
        self.now: dict[str, str] = {}
        run = running(loom)
        order = queue_order(loom)

        def rank(k: str) -> tuple:
            left = [t for t in self.groups[k] if t["state"] not in FINAL]
            return (k != want, bool(self.needs(k)), bool(run) and any(loom.mark(t["id"]) not in run["tickets"] for t in left),
                    order.index(k) if k in order else len(order), lg.yes.get(k, len(lg.yes) + 10 ** 9), feature_of(k), number(k))
        self.order = {k: n for n, k in enumerate(sorted(self.open, key=rank))}

    def needs(self, k: str) -> list[str]:
        """Other Changes with a Ticket that one of this Change's waits for."""
        return list(dict.fromkeys(of(self.tix[d]) for t in self.groups[k] if t["state"] not in FINAL for d in t["deps"]
                                  if d in self.tix and self.tix[d]["state"] not in FINAL and of(self.tix[d]) != k))

    def rank(self, t: dict) -> int:
        return self.order.get(of(t), 0)

    def current(self, repo: str) -> str:
        """The Change that has this repo, or ''."""
        if repo in self.now:
            return self.now[repo]
        k = next((k for k in self.begun if any((t.get("repo") or "") == repo for t in self.groups[k])), "")
        seen = {k}
        # one from before v0.32 can wait for a Ticket of another: then that one is built first
        while k and k not in self.late and (more := [x for x in self.needs(k) if x not in seen and not self.lend.theirs(x)]) and not any(
                t["state"] not in FINAL and all(self.tix.get(d, {}).get("state") == "INTEGRATED" for d in t["deps"]) for t in self.groups[k]):
            k = more[0]
            seen.add(k)
        self.now[repo] = k
        return k

    def why_not(self, t: dict) -> str:
        """Why this Ticket's Change can't be built in its repo now, or ''."""
        k, repo = of(t), t.get("repo") or ""
        if why := self.lend.why_not(k, t["owns"]):
            return why
        if k in self.log.stopped:
            return f"it rests on {self.log.stopped[k]}"
        busy = next((of(x) for x in self.tix.values() if (x["state"] == "IN_PROGRESS" or x["claim_live"]) and of(x) != k and not self.lend.theirs(of(x)) and (x.get("repo") or "") == repo), "")
        first = busy or self.current(repo)
        if not first or first == k:
            return ""
        return f"one Change at a time in a repo, and {'the pull request of ' if first in self.late else ''}'{first}' {'is not open yet' if first in self.late else 'comes first'}"

    def take(self, t: dict) -> None:
        self.now[t.get("repo") or ""] = of(t)


# ---------------------------------------------------------------- git

def _ok(cwd: Path, *args: str) -> bool:
    return workspace.subprocess.run(["git", *args], cwd=cwd, capture_output=True).returncode == 0


def _in(cwd: Path, a: str, b: str) -> bool:
    return _ok(cwd, "merge-base", "--is-ancestor", a, b)


def newest_base(loom, repo) -> str:
    """The base branch, as fetched from origin when that is further."""
    base = loom.base_of(repo)
    far = f"refs/remotes/origin/{base}"
    if not _ok(repo.path, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}"):
        return far if pulls.sha(repo.path, far) else base
    return far if pulls.sha(repo.path, far) and _in(repo.path, f"refs/heads/{base}", far) else base


def base_with(loom, repo, tips: list[str], fetch: bool = False) -> str:
    """The base branch, here or as fetched from origin, that holds the work of all these commits, or ''. Someone's word that a
    Change is merged isn't enough: a base branch without that work would take it out again."""
    base = loom.base_of(repo)
    refs = [newest_base(loom, repo), f"refs/remotes/origin/{base}", f"refs/heads/{base}"]
    have = lambda: next((r for r in dict.fromkeys(refs) if pulls.sha(repo.path, r) and all(hubs.landed(repo.path, x, r) for x in tips)), "")  # noqa: E731
    if (got := have()) or not fetch or not workspace.origin(repo):
        return got
    with contextlib.suppress(pulls.PullError):
        pulls.call(["git", "fetch", "--quiet", "origin", base], repo.path)
    return have()


def touches(loom, a: list, b: list) -> bool:
    """Do two Changes have a Feature, a file or a dependency in common?"""
    api, ids = _api(loom), {t.id for t in b}
    a, b = ([t for t in ts if t.state != "CANCELLED"] for ts in (a, b))
    joined = root_of(loom)
    return bool(a and b) and (joined(a[0].feature) == joined(b[0].feature) or any(set(t.deps) & ids for t in a)
                              or any(api.owns_overlap(x.owns, y.owns) for x in a for y in b))


def root_of(loom):
    """Feature → the Feature it was joined to, or itself."""
    import motif
    to = motif.joined(loom)
    return lambda f: to.get(f, f)


def start(loom, k: str, repo) -> tuple[str, dict[str, str]]:
    """(the branch or commit a Change starts from, the unmerged Changes it then rests on: Change → commit)."""
    tix = loom.tickets()
    g, lg = groups(tix), Log(loom, tix)
    here = lambda ts: [t for t in ts if loom.repo_of(t).name == repo.name]  # noqa: E731
    base, mine, tips, in_base = loom.base_of(repo), here(g.get(k, [])), {}, {}
    for x, ts in sorted(g.items(), key=lambda kv: lg.ended.get(kv[0], -1)):
        if x == k or not built(ts) or x in lg.rejected or not touches(loom, mine, here(ts)):
            continue
        tip = pulls.sha(repo.path, f"refs/heads/{loom.feature_branch(x)}")
        if not tip:
            base = newest_base(loom, repo)
        elif x in lg.merged or (how := hubs.merged(repo.path, loom.feature_branch(x), loom.base_of(repo))[0]) == "remote":
            in_base[x] = tip
        elif how == "no":
            tips[x] = tip
    if in_base and (at := base_with(loom, repo, list(in_base.values()), fetch=True)):
        base = at
    else:                      # said to be merged, but no base branch here has it
        tips |= in_base
    tips = {x: s for x, s in tips.items() if not any(y != x and s != s2 and _in(repo.path, s, s2) for y, s2 in tips.items())}
    return (next(iter(tips.values())) if tips else base), tips


def begin(loom, k: str, repo) -> None:
    """Make a Change's branch. Several Changes below it are all merged in first."""
    api, fb = _api(loom), loom.feature_branch(k)
    at, tips = start(loom, k, repo)
    api.git(repo.path, "branch", "--no-track", fb, at)
    try:
        for x, tip in list(tips.items())[1:]:
            _merge(loom, k, repo, tip, f"{loom.feature_branch(x)}", test=False)
    except api.LoomError as exc:
        loom.drop_worktree(loom.integration_worktree(k, repo), repo)
        api.git(repo.path, "branch", "-D", fb, check=False)
        raise api.LoomError(f"'{k}' touches {' and '.join(f'{x!r}' for x in tips)}, which aren't merged and don't fit together: {exc}") from None
    loom.event("branch", None, branch=fb, **({"repo": repo.name} if loom.ws else {}), **({"change": k, "rests_on": tips} if tips else {}))
    if tips:
        print(f"{fb} starts from {' and '.join(loom.feature_branch(x) for x in tips)}, not merged yet. "
              f"If it was, say so: loom motif {next(iter(tips))} --merged", file=sys.stderr)


def _merge(loom, k: str, repo, ref: str, what: str, test: bool) -> None:
    api, fb = _api(loom), loom.feature_branch(k)
    iw = loom.integration_worktree(k, repo)
    loom.ensure_worktree(iw, fb, repo=repo)
    if api.git(iw, "status", "--porcelain", check=False):
        raise api.LoomError(f"{iw} has uncommitted changes")
    r = api.run(["git", "merge", "--no-ff", "--no-commit", ref], iw, False)
    if r.returncode != 0:
        api.run(["git", "merge", "--abort"], iw, False)
        raise api.LoomError(f"{what} conflicts with {fb}. Merge it by hand in {iw} and commit:\n{api.tail(r.stdout + r.stderr, 8)}")
    if test:
        repo_suite = loom.suite_of(repo)
        suite = repo_suite or list(dict.fromkeys(c for t in loom.in_change(k).values() if t.state == "INTEGRATED" and loom.repo_of(t).name == repo.name for c in t.verify))
        turn = limits.suite_turn(what=f"{loom.repo_label(repo)} {k}", say=loom.queue.say if loom.queue else None) if repo_suite else contextlib.nullcontext()
        failed = None
        with turn:
            for cmd in suite:
                rc, out, _ = loom.sh(cmd, iw, repo)
                if rc != 0:
                    failed = (cmd, out)
                    break
        if failed:
            cmd, out = failed
            api.run(["git", "merge", "--abort"], iw, False)
            loom.stack_down(iw, repo, k)
            raise api.LoomError(f"with {what} merged into {fb}, `{cmd}` fails:\n{out}")
        loom.stack_down(iw, repo, k)
    if pulls.sha(iw, "MERGE_HEAD"):
        api.git(iw, "commit", "--no-verify", "-m", f"weave: {what} into {fb}")


def catch_up(loom, k: str, repo) -> list[str]:
    """Bring into a Change what happened below it since it started: a fix to the earlier Change, or the merge of that one's
    pull request as a squash or rebase, after which git would no longer see that both hold the same work."""
    api, tix = _api(loom), loom.tickets()
    lg, fb, out = Log(loom, tix), loom.feature_branch(k), []
    if k in lg.stopped:
        return []
    test = over(groups(tix).get(k, []))
    for x, was in lg.rests.get((k, repo.name), {}).items():
        if x in lg.rejected or (k, repo.name, x) in lg.based:
            continue
        name = loom.feature_branch(x)
        tip = pulls.sha(repo.path, f"refs/heads/{name}") or was
        if not _in(repo.path, tip, f"refs/heads/{fb}"):
            _merge(loom, k, repo, tip, name, test)
            out.append(f"{fb} has the latest of {name} now")
        if x not in lg.merged:
            continue
        if not (ref := base_with(loom, repo, [tip], fetch=True)):
            out.append(f"{fb} still rests on {name}: that is said to be merged, but {loom.base_of(repo)} doesn't have its work here. Pull {loom.base_of(repo)} first")
            continue
        if not _in(repo.path, tip, ref):
            # the base branch as it is, with the earlier Change's own commits as a second parent: git then compares from there
            tree = api.git(repo.path, "rev-parse", f"{ref}^{{tree}}")
            both = api.git(repo.path, "commit-tree", tree, "-p", tip, "-p", ref, "-m", f"weave: {name} is in {loom.base_of(repo)}")
            _merge(loom, k, repo, both, loom.base_of(repo), test)
            out.append(f"{fb} rests on {loom.base_of(repo)} now, since {name} was merged there")
        loom.event("change-on-base", None, change=k, repo=repo.name, under=x)
    return out


# ---------------------------------------------------------------- merged, rejected

def on_github(loom, k: str, repo) -> tuple[str, str]:
    """("OPEN" | "MERGED" | "CLOSED" | "", url) of a Change's pull request into the base branch, as GitHub has it now."""
    fb = loom.feature_branch(k)
    rows = pulls.gh_json(repo.path, "pr", "list", "--repo", pulls.github(repo), "--head", fb, "--state", "all", "--json", "url,state,baseRefName,headRefOid")
    tip = pulls.sha(repo.path, f"refs/heads/{fb}")
    rows = [x for x in rows or [] if x.get("baseRefName") == loom.base_of(repo)]
    for want in ("OPEN", "MERGED", "CLOSED"):
        for x in rows:
            head = x.get("headRefOid") or ""
            # an older one of the same branch says nothing about commits that came later
            if x.get("state") == want and (want == "OPEN" or not tip or not head or not pulls.sha(repo.path, head + "^{commit}") or _in(repo.path, tip, head)):
                return want, x["url"]
    return "", ""


def said_in_git(loom, k: str, repo) -> str:
    """The pull request a merge commit names, for a repo on GitHub."""
    name = pulls.github(repo)
    log = _api(loom).git(repo.path, "log", "--merges", "-500", "--format=%s", newest_base(loom, repo), check=False) if name else ""
    m = re.search(rf"^Merge pull request #(\d+) from [^/\s]+/{re.escape(loom.feature_branch(k))}$", log, re.M)
    return f"https://github.com/{name}/pull/{m[1]}" if m else ""


def settle(loom, near: set[str] | None = None, ask: bool = True) -> list[str]:
    """Look which built Changes were merged or rejected since the last look, record it, and bring their Features' pages up to
    date. `near`: only these Changes and the ones they touch. `ask`: also ask GitHub. Call under the lock."""
    import motif
    tix = loom.tickets()
    g, lg, out = groups(tix), Log(loom, tix), []
    for k, ts in g.items():
        if not built(ts) or k in lg.merged or k in lg.rejected or any(t.get("provisional") for t in ts):
            continue
        if near is not None and k not in near and not any(touches(loom, g[x], ts) for x in near if x in g):
            continue
        ts = [t for t in ts if t.state == "INTEGRATED"]
        url, hows, closed = "", [], ""
        for r in loom.feature_repos(ts):
            fb = loom.feature_branch(k)
            known = lg.pulls.get((r.name, fb), "")
            how = hubs.merged(r.path, fb, loom.base_of(r), lg.commit.get(k, ""))[0]
            if ask and pulls.github(r) and (how not in ("here", "remote") or not known):
                try:
                    st, at = on_github(loom, k, r)
                except pulls.PullError:
                    ask = False              # no gh, no network or no rights: git alone says it then
                else:
                    known = known or at
                    if st == "MERGED" and how not in ("here", "remote"):
                        how = "remote"
                        with contextlib.suppress(pulls.PullError):
                            pulls.call(["git", "fetch", "--quiet", "origin", loom.base_of(r)], r.path)
                    closed = at if st == "CLOSED" and how not in ("here", "remote") else closed
            url = url or known or (said_in_git(loom, k, r) if how in ("here", "remote") else "")
            hows.append(how)
        if closed:
            out += reject(loom, k, f"its pull request {closed} was closed without merging")
        elif hows and all(h in ("here", "remote") for h in hows):
            loom.event("change-merged", None, change=k, url=url)
            motif.merged(loom, k)
            out.append(f"'{k}' is merged{f' ({url})' if url else ''}: the page of {feature_of(k)} is up to date")
    return out


def stop_above(loom, k: str, why: str) -> list[str]:
    """What rests on a Change stops, and the user is asked."""
    ks = Log(loom, loom.tickets()).above(k)
    if ks:
        loom.event("change-stopped", None, changes=ks, why=why)
    return ks


def reject(loom, k: str, why: str) -> list[str]:
    loom.event("change-rejected", None, change=k, why=why)
    ks = stop_above(loom, k, f"'{k}', which was rejected: {why}")
    return [f"'{k}' was rejected: {why}"] + ([f"  stopped, since they rest on it: {', '.join(ks)}"] if ks else [])


def questions(loom, tix: dict | None = None) -> list[str]:
    """What stopped Changes ask the user."""
    tix = tix if tix is not None else loom.tickets()
    g = groups(tix)
    return [f"'{k}' has stopped: it rests on {why}. Go on with that work in it → loom motif {k} --keep; or cancel its Tickets (loom cut <ID> --reason …) and plan it again"
            for k, why in Log(loom, tix).stopped.items() if any(_get(t, "state") != "CANCELLED" for t in g.get(k, []))]


def first(loom, k: str, repo) -> list[tuple[str, str]]:
    """(Change, its pull request or branch) that must be merged before this one, in order."""
    lg = Log(loom, loom.tickets())
    return [(x, lg.pulls.get((repo.name, loom.feature_branch(x))) or loom.feature_branch(x)) for x in lg.below(k) if x not in lg.merged and x not in lg.rejected]


def first_text(loom, k: str, repo) -> str:
    """For a pull request's text: which ones to merge before it."""
    if not (xs := first(loom, k, repo)):
        return ""
    return (f"**Merge first:** {', then '.join(at for _, at in xs)}. This one builds on {'it' if len(xs) == 1 else 'them'}, so until then it also shows "
            f"{'its' if len(xs) == 1 else 'their'} changes. If GitHub shows a conflict after that merge, weave settles it at its next step (`/weave-run`).\n\n")


# ---------------------------------------------------------------- one start of the Queue script (`turn` is treadle's)

def _run(turn) -> dict:
    """What this start of the script knows about Changes: built ones without their pull request, the records it looked at, what it said."""
    try:
        return turn.changes
    except AttributeError:
        out = {"late": {}, "looked": set(), "said": set()}
        with contextlib.suppress(AttributeError):          # a test's stand-in takes none
            turn.changes = out
        return out


def going(rec, queued: dict) -> dict:
    """The queued Tickets whose Change hasn't stopped."""
    stopped = Log(rec, rec.tickets()).stopped
    return {i: t for i, t in queued.items() if t.change not in stopped}


def late(turn, rec) -> set[str]:
    """This record's built Changes whose pull request isn't open yet. The next one waits for them."""
    return _run(turn)["late"].setdefault(rec.name, set())


def look(turn, rec, names: set[str]) -> None:
    """Once in a start: which Changes were merged or rejected on GitHub since the last one, and what stopped ones ask."""
    if not names:
        return
    if rec.name not in _run(turn)["looked"]:
        _run(turn)["looked"].add(rec.name)
        lg = Log(rec, rec.tickets())
        if lg.pulls:
            pulls.fetch(rec)
        with rec.lock():
            for x in settle(rec, names | {x for k in names for x in lg.below(k)}, ask=turn.rules["pull_requests"]):
                turn.say(x)
    turn.needs += [q for q in questions(rec) if q not in turn.needs]


def look_again(turn, rec) -> None:
    """A pull request was opened or merged, so the next look isn't the same."""
    _run(turn)["looked"].discard(rec.name)


def finished(rec, names: set[str]) -> list[dict]:
    """The finished Changes among these, as the snapshot has them."""
    if not names:
        return []
    s, lg = rec.snapshot(), Log(rec, rec.tickets())
    return [f for f in each(s["features"]) if f["slug"] in names and f["done"] and f["slug"] not in lg.stopped and f["slug"] not in lg.rejected]


def freshen(rec, k: str) -> list[str]:
    import motif
    with rec.lock():
        return motif.freshen(rec, k)


def say_held(turn, rec, t) -> None:
    """Say once why a Change waits."""
    k = rec.mark(t.change)
    if (why := rec.held.get(t.change) or rec.held.get(t.id)) and k not in _run(turn)["said"]:
        _run(turn)["said"].add(k)
        turn.say(f"{k} waits: {why}")


# ---------------------------------------------------------------- approved Tickets join a run that goes on

def add(loom, api, a) -> None:
    """`loom treadle --add <feature or Ticket>…`: they join the Queue, only on the user's yes."""
    loom = loom.top
    run = U.active(loom)
    if not run:
        raise api.LoomError("no Unattended run goes on here, so there is nothing to join; `loom treadle --start now` starts one")
    if not a.features:
        raise api.LoomError("name what joins: loom treadle --add <feature or Ticket>…")
    join, out, named = {}, [], set()
    for rec in loom.every_record():
        tix, ok, late = rec.tickets(), rec.approved_features(), rec.waits_for_yes()
        mine = {i: t for i, t in tix.items() for x in a.features if x in (i, t.feature, t.change, rec.mark(i), rec.mark(t.feature), rec.mark(t.change))
                and (named.add(x) or True) and t.state not in FINAL and run["tickets"].get(rec.mark(i)) != t.scope}
        no = {i: why for i, t in mine.items() if (why := "its plan isn't approved" if t.change not in ok or i in late else U.held(t, rec))}
        kept = {i for i in tix if tix[i].state not in FINAL and i not in mine and run["tickets"].get(rec.mark(i)) != tix[i].scope}
        no |= {i: "it builds on one that isn't in the Queue" for i in U.behind(tix, set(no) | kept) if i in mine and i not in no}
        out += [f"{rec.mark(i)}: {why}" for i, why in no.items()]
        join |= {rec.mark(i): t.scope for i, t in mine.items() if i not in no}
    if bad := [x for x in a.features if x not in named]:
        raise api.LoomError(f"no Feature or Ticket '{bad[0]}'")
    if not join:
        raise api.LoomError("nothing can join the Queue" + (":\n  " + "\n  ".join(out) if out else ": it is all in it, or done"))
    print(f"{len(join)} Ticket{'s' if len(join) != 1 else ''} to join the run: {', '.join(join)}")
    for x in out:
        print(f"  kept out: {x}")
    print(("Next, once the Change that is being built is finished" if a.next else "At the end of the Queue") + ". The run's rules, end time and limits stay as they are.")
    if not a.yes:
        return print(f"\nNothing has changed. On the user's yes: loom treadle --add {' '.join(a.features)}{' --next' if a.next else ''} --yes")
    with loom.lock():
        if not U.active(loom):
            raise api.LoomError("the run ended meanwhile; `loom treadle --start now` starts another")
        loom.event("queue-add", None, tickets=join, **({"next": True} if a.next else {}))
        loom.rebuild(promote=False)
    print("They are in the Queue.")
