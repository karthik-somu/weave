"""pulls: the pull requests of an Unattended run, and the switch for merging into the base branch (v0.29, ADR-0040).

Standard library only; GitHub is reached through the user's own `git` and `gh`, with their rights and never `--admin`. One
pull request per Ticket goes into its Feature branch; `loom bind` merges that branch here, and pushing it marks the pull
request merged. The last one goes from the Feature branch into the base branch. The Queue script calls this module, and
nothing else does. `api` is the loom module.
"""
from __future__ import annotations

import calendar
import contextlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import hubs
import spool
import textio as T
import workspace

GITHUB = re.compile(r"^(?:https://(?:[^@/]+@)?|ssh://git@|git@)github\.com[:/](?P<name>[^/]+/[^/]+?)(?:\.git)?/?$")
SECONDS = 300
GRACE = 600                 # seconds after a push before "no checks" is taken to mean that the repo has none
MARK = "Opened by weave's Queue script."


class PullError(Exception):
    pass


def call(cmd: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GIT_TERMINAL_PROMPT": "0", "NO_COLOR": "1"}
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, **T.TEXT, timeout=SECONDS, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PullError(f"`{' '.join(cmd[:3])}` didn't finish: {exc}") from None
    if check and r.returncode != 0:
        raise PullError(f"`{' '.join(cmd[:3])}` failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return r


def gh_json(cwd: Path, *args: str):
    try:
        return json.loads(call(["gh", *args], cwd).stdout or "null")
    except ValueError:
        raise PullError(f"`gh {' '.join(args[:2])}` answered something loom can't read") from None


def github(repo) -> str:
    """owner/name when this repo's origin is on GitHub, else ''."""
    m = GITHUB.match(workspace.origin(repo))
    return m["name"] if m else ""


def sha(path: Path, ref: str) -> str:
    return call(["git", "rev-parse", "--verify", "--quiet", ref], path, False).stdout.strip()


# ---------------------------------------------------------------- the switch for the base branch

def switch_file() -> Path:
    return Path.home() / ".weave" / "base-merge.json"


def switched() -> dict:
    with contextlib.suppress(OSError, ValueError):
        d = T.load_json(switch_file())
        return d if isinstance(d, dict) else {}
    return {}


def allowed(repo) -> bool:
    """The user switched merging on for this repo, and it still has the origin it had then."""
    d = switched().get(str(repo.path.resolve()))
    return bool(d) and d.get("origin") == workspace.origin(repo)


def switch(loom, api, on: bool) -> None:
    """Only the user, in their own terminal. A yes that came through a Session doesn't count (ADR-0040)."""
    if on:
        spool.need_terminal("weave settings merging on")
        if hubs.session_var():
            raise api.LoomError("`weave settings merging on` is for you to run in your own terminal, not for an agent. Nothing was done")
    d = switched()
    for r in loom.repos() if loom.ws and not loom.split else [workspace.hub(loom.root)]:
        base, key = loom.base_of(r), str(r.path.resolve())
        name = r.path.name
        if not on:
            print(f"{name}: merging into {base} is off" if d.pop(key, None) else f"{name}: it was off already")
            continue
        if not github(r):
            print(f"{name}: its origin isn't on GitHub, so its last merge stays yours")
            continue
        if spool.ask(f"Let loom merge finished and reviewed Features into {base} of {github(r)} without asking you?"):
            d[key] = {"origin": workspace.origin(r), "at": api.iso()}
            print(f"{name}: on. The Queue script merges into {base} when every check passes with the newest {base} merged in, the review passed "
                  "and nothing waits for you. It never deploys, but a merge may start a deployment you set up on GitHub yourself")
        else:
            print(f"{name}: nothing changed")
    switch_file().parent.mkdir(parents=True, exist_ok=True)
    workspace.put(switch_file(), json.dumps(d, indent=1))


# ---------------------------------------------------------------- pull requests

def known(loom, repo, branch: str) -> dict:
    """What the record says of a branch's pull request: {url, head}."""
    out = {}
    for e in loom.events()[0]:
        d = e.get("data") or {}
        if e.get("ev") == "pull" and d.get("repo") == repo.name and d.get("branch") == branch:
            out = d
    return out


def still_live(loom) -> None:
    """Only the Live copy pushes and merges, and another one may have become live meanwhile (ADR-0047)."""
    import copies
    import mark             # it uses this module
    if copies.test_copy(loom.top):
        raise PullError("this is a Test copy, and only the Live copy pushes and merges into the base branch")
    try:
        mark.check(loom)
    except mark.SpoolError as exc:
        raise PullError(str(exc)) from None


def push(loom, repo, branch: str) -> str:
    """Push one of loom's own branches. Work someone else pushed there since is never overwritten."""
    still_live(loom)
    here = sha(repo.path, f"refs/heads/{branch}")
    if not here:
        raise PullError(f"{branch} isn't in {repo.path.name}")
    there = next((x.split()[0] for x in call(["git", "ls-remote", "origin", f"refs/heads/{branch}"], repo.path).stdout.splitlines()), "")
    if there == here:
        return here
    ours = {(e.get("data") or {}).get("head") for e in loom.events()[0] if e.get("ev") == "pushed"}
    if there and there not in ours and call(["git", "merge-base", "--is-ancestor", there, here], repo.path, False).returncode != 0:
        raise PullError(f"{branch} on GitHub has commits that loom didn't push, so it wasn't updated")
    call(["git", "push", f"--force-with-lease=refs/heads/{branch}:{there}", "origin", f"{here}:refs/heads/{branch}"], repo.path)
    loom.event("pushed", None, repo=repo.name, branch=branch, head=here)
    return here


def open_one(loom, repo, branch: str, base: str, title: str, body: str, **data) -> tuple[str, bool]:
    """(url, whether it is new). One pull request per branch, found again when the record lost it."""
    if url := known(loom, repo, branch).get("url"):
        return url, False
    found = gh_json(repo.path, "pr", "list", "--repo", github(repo), "--head", branch, "--state", "open", "--json", "url,baseRefName")
    url, new = next((x["url"] for x in found or [] if x["baseRefName"] == base), ""), False
    if not url:
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8", newline="\n") as f:
            f.write(loom.clean(body))
        try:
            out = call(["gh", "pr", "create", "--repo", github(repo), "--head", branch, "--base", base, "--title", loom.clean(title), "--body-file", f.name], repo.path)
        finally:
            os.unlink(f.name)
        url, new = (re.findall(r"https://\S+/pull/\d+", out.stdout) or [""])[-1], True
        if not url:
            raise PullError("`gh pr create` didn't say where the pull request is")
    loom.event("pull", None, repo=repo.name, branch=branch, base=base, url=url, **data)
    return url, new


def tickets_of(loom, feature: str, repo) -> list:
    return [t for t in loom.in_change(feature).values() if t.state != "CANCELLED" and loom.repo_of(t).name == repo.name]


def ticket_body(loom, t) -> str:
    if loom.private:           # its record is kept out of git, so its text stays out of GitHub too
        return f"{MARK} This repo's weave record is private, so its Ticket isn't quoted here.\n"
    boxes = "\n".join(f"- [ ] {c['text']}" for c in t.criteria) or "- none written"
    proof = "\n".join([*(f"- `{c}`" for c in t.verify), *(f"- {c['text']}" for c in t.contract)]) or "- none written"
    return f"## What it must do\n\n{boxes}\n\n## How it passes\n\n{proof}\n\n{MARK} loom merges it into its Feature branch once its review passes.\n"


def wanted(loom, t, repo) -> bool:
    """Does this Ticket get a pull request of its own? A single Ticket has only the last one."""
    return bool(github(repo)) and len(tickets_of(loom, t.change, repo)) > 1


def ticket(loom, api, t) -> str:
    """After a Ticket's checks pass: push it, and open its pull request into the Feature branch."""
    repo = loom.repo_of(t)
    if not wanted(loom, t, repo):
        return ""
    push(loom, repo, loom.feature_branch(t.change))
    push(loom, repo, loom.ticket_branch(t))
    url, new = open_one(loom, repo, loom.ticket_branch(t), loom.feature_branch(t.change), f"{t.id}: {t.title}", ticket_body(loom, t), of=t.id)
    return f"{loom.mark(t.id)}: pull request {url}" if new else ""


def pushed(loom, api, t) -> None:
    """After `bind`: the Feature branch on GitHub follows, which marks the Ticket's pull request merged."""
    repo = loom.repo_of(t)
    if github(repo) and known(loom, repo, loom.ticket_branch(t)):
        push(loom, repo, loom.feature_branch(t.change))


def feature_body(loom, slug: str, tix: list) -> str:
    if loom.private:
        return f"{MARK}\n"
    rows = []
    for t in tix:
        rows += [f"### {t.id} {t.title}", "", *(f"- [x] {c['text']}" for c in t.criteria), "", "Passed: " + (", ".join(f"`{c}`" for c in t.verify) or "its evidence"), ""]
    return "\n".join([f"## Tickets of `{slug}`", "", *rows, f"{MARK} Every Ticket passed its checks and an independent review."])


def fetch(loom) -> None:
    """The base branch as GitHub has it now, for a Hub task whose next part waits for a merge."""
    for r in loom.repos() if loom.ws and not loom.split else [workspace.hub(loom.root)]:
        if workspace.origin(r):
            with contextlib.suppress(PullError):
                call(["git", "fetch", "--quiet", "origin", loom.base_of(r)], r.path)


def feature(loom, api, f: dict, on: bool) -> tuple[list[str], str, bool]:
    """A finished Feature: open its last pull request, and merge it where the user switched that on.
    Returns (what to say, what a later step waits for, whether anything changed)."""
    said, waits, did = [], "", False
    import changes as CH
    import far_tests as FT              # it uses this module
    tix = [t for i in f["tickets"] if (t := loom.ticket(i)).state == "INTEGRATED"]
    for repo in loom.feature_repos(tix):
        branch, base = loom.feature_branch(f["slug"]), loom.base_of(repo)
        if not on or not github(repo) or not sha(repo.path, f"refs/heads/{branch}") or hubs.merged(repo.path, branch, base)[0] in ("here", "remote"):
            continue
        mine = [t for t in tix if loom.repo_of(t).name == repo.name]
        push(loom, repo, branch)
        title = mine[0].title if len(mine) == 1 else (hubs_title(loom, f["slug"]) or f["title"])
        ran = FT.for_pull(loom, f["slug"], repo)
        url, new = open_one(loom, repo, branch, base, title, CH.first_text(loom, f["slug"], repo) + (f"{ran}\n\n" if ran else "") + feature_body(loom, f["slug"], mine), of=f["slug"])
        if new:
            did = True
            said.append(f"'{loom.mark(f['slug'])}' is complete: pull request {url}")
            said += FT.said(loom, f["slug"])
        if allowed(repo) and (under := CH.first(loom, f["slug"], repo)):
            line = f"{url} isn't merged: {under[0][1]} comes first"
            said.append(line)
            if line != held(loom, url):
                loom.event("base-held", None, url=url, why=line)
        elif allowed(repo):
            line, wait, merged = into_base(loom, api, f["slug"], repo, branch, base, url, mine)
            said += [line] if line else []
            if line and not merged and line != held(loom, url):
                loom.event("base-held", None, url=url, why=line)       # for the list on return
            waits, did = waits or wait, did or merged
    return said, waits, did


def held(loom, url: str) -> str:
    return next((e["data"]["why"] for e in reversed(loom.events()[0]) if e.get("ev") == "base-held" and e["data"]["url"] == url), "")


def just_pushed(loom, repo, branch: str) -> bool:
    at = next((e["ts"] for e in reversed(loom.events()[0]) if e.get("ev") == "pushed" and e["data"]["repo"] == repo.name and e["data"]["branch"] == branch), "")
    return bool(at) and time.time() - calendar.timegm(time.strptime(at, "%Y-%m-%dT%H:%M:%SZ")) < GRACE


def hubs_title(loom, slug: str) -> str:
    import changes as CH
    p = CH.spec(loom, slug)
    return next((x[2:].strip() for x in (T.read(p).splitlines() if p.exists() else []) if x.startswith("# ")), "")


def not_reviewed(loom, tix: list) -> list[str]:
    return [t.id for t in tix if ((loom.round(t).get("review") or {}).get("verdict")) != "pass" or t.get("provisional")]


def into_base(loom, api, slug: str, repo, branch: str, base: str, url: str, tix: list) -> tuple[str, str, bool]:
    """Merge the last pull request when all of ADR-0040's conditions hold. (what to say, what a later step waits for, done)."""
    import far_tests as FT
    if left := not_reviewed(loom, tix):
        return f"{url} isn't merged: no passed review is on record for {', '.join(left)}, or it waits for you", "", False
    call(["git", "fetch", "--quiet", "origin", base], repo.path)
    top = f"refs/remotes/origin/{base}"
    iw = loom.integration_worktree(slug, repo)
    loom.ensure_worktree(iw, branch, repo=repo)
    head = sha(iw, "HEAD")
    if api.git(iw, "status", "--porcelain", check=False):
        return f"{url} isn't merged: {iw} has uncommitted changes", "", False
    if call(["git", "merge-base", "--is-ancestor", top, head], iw, False).returncode != 0 or tested(loom, repo, branch) != head:
        r = call(["git", "merge", "--no-ff", "--no-commit", top], iw, False)
        if r.returncode != 0:
            call(["git", "merge", "--abort"], iw, False)
            return f"{url} isn't merged: it conflicts with {base}", "", False
        repo_suite = loom.suite_of(repo)
        suite = repo_suite or list(dict.fromkeys(c for t in tix for c in t.verify))
        run = None
        if repo_suite:
            run, failed = FT.suite(loom, repo, iw, repo_suite, slug, sorted({n for t in tix for n in t.needs}))
            bad = failed[0] if failed else ""
        else:
            bad = next((c for c in suite if loom.sh(c, iw, repo)[0] != 0), "")
        loom.stack_down(iw, repo, slug)
        if bad:
            call(["git", "merge", "--abort"], iw, False)
            return f"{url} isn't merged: with the newest {base}, `{bad}` fails", "", False
        if sha(iw, "MERGE_HEAD"):
            call(["git", "commit", "--no-verify", "-m", f"weave: {base} into {branch}"], iw)
        head = sha(iw, "HEAD")
        FT.keep(loom, repo, head, run)
        loom.event("base-tested", None, repo=repo.name, branch=branch, head=head, suite=suite)
        push(loom, repo, branch)
    pr = gh_json(repo.path, "pr", "view", url, "--json", "state,headRefOid,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup")
    if pr["state"] != "OPEN":
        return (f"{url} was closed without merging" if pr["state"] == "CLOSED" else ""), "", False
    if pr["headRefOid"] != head or pr["mergeable"] == "UNKNOWN":
        return "", "GitHub", False              # it hasn't caught up with the push yet
    runs = [str(c.get("conclusion") or c.get("state") or c.get("status") or "").upper() for c in pr.get("statusCheckRollup") or []]
    if bad := [x for x in runs if x in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE")]:
        return f"{url} isn't merged: {len(bad)} of its checks on GitHub failed", "", False
    if any(x not in ("SUCCESS", "NEUTRAL", "SKIPPED") for x in runs) or not runs and just_pushed(loom, repo, branch):
        return "", "the checks on GitHub", False
    if pr.get("reviewDecision") in ("REVIEW_REQUIRED", "CHANGES_REQUESTED") or pr["mergeStateStatus"] in ("BLOCKED", "DIRTY", "DRAFT") or pr["mergeable"] != "MERGEABLE":
        return f"{url} isn't merged: the repo's own rules on GitHub want something from a person first", "", False
    still_live(loom)
    can = gh_json(repo.path, "repo", "view", github(repo), "--json", "mergeCommitAllowed,squashMergeAllowed")
    how = "--merge" if can.get("mergeCommitAllowed") else "--squash" if can.get("squashMergeAllowed") else "--rebase"
    call(["gh", "pr", "merge", url, how, "--match-head-commit", head], repo.path)
    loom.event("base-merged", None, repo=repo.name, branch=branch, base=base, url=url, head=head)
    call(["git", "fetch", "--quiet", "origin", base], repo.path, False)
    return f"merged {url} into {base}", "", True


def tested(loom, repo, branch: str) -> str:
    """The commit of a Feature branch whose suites passed with the base branch merged in."""
    out = ""
    for e in loom.events()[0]:
        d = e.get("data") or {}
        if e.get("ev") == "base-tested" and d.get("repo") == repo.name and d.get("branch") == branch:
            out = d["head"]
    return out
