"""external: read-only views of plans weave didn't create (ADR 0007).

- **Tracker plans**: Matt Pocock's local tracker. Each `<tracker>/<effort>/` holding a wayfinder
  `map.md` or an `issues/` folder is one External plan; each `issues/NN-*.md` is an External Ticket.
- **Hygiene checks** (ADR-0027): where a tracker or a hub doc in `docs/agents/` has drifted, from files and git alone.
- **PROGRESS.md**: `.orchestrator/PROGRESS.md`, a digest of the repo's own progress docs written
  by the mapping sub-agent. loom validates it, stamps it, and checks the stamped sources for drift.

Nothing here writes outside `.orchestrator/`.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import re
import subprocess
from pathlib import Path

FIELD_RE = re.compile(r"^\**(?P<k>[A-Za-z][A-Za-z -]*?)\**:\**\s*(?P<v>.*)$")
ISSUE_RE = re.compile(r"^(?P<num>\d+)-.*\.md$")
BUCKETS = ("open", "in progress", "done", "other")
OPEN = {"open", "ready", "ready-for-agent", "ready-for-human", "todo", "to-do", "new", "planned"}
ACTIVE = {"claimed", "in-progress", "in", "wip", "active", "started", "doing"}
DONE = {"resolved", "done", "closed", "complete", "completed", "fixed", "shipped", "merged", "wontfix", "won't"}


def bucket(status: str) -> str:
    word = re.split(r"[\s(:;,.]+", status.strip().lower(), maxsplit=1)[0] if status.strip() else ""
    if status.strip().lower().startswith("in progress"):
        return "in progress"
    if word in OPEN:
        return "open"
    if word in ACTIVE:
        return "in progress"
    if word in DONE:
        return "done"
    return "other"


def fields(text: str, limit: int = 30) -> dict[str, str]:
    """Header fields in either `Key: v` or `**Key:** v` form, from the top of a file."""
    out: dict[str, str] = {}
    for line in text.splitlines()[:limit]:
        if m := FIELD_RE.match(line.strip()):
            out.setdefault(m["k"].strip().lower(), m["v"].strip().strip("*").strip())
    return out


def heading(text: str) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else ""


def tracker_dirs(root: Path, children: bool = True) -> list[Path]:
    """`.scratch/` plus any top-level folder docs/agents/issue-tracker.md names, never weave's own (and each child's, in a hub)."""
    names = [".scratch"]
    doc = root / "docs" / "agents" / "issue-tracker.md"
    if doc.exists():
        from draft import strip_dot_slash  # sibling module
        names += [strip_dot_slash(c).split("/")[0] for c in re.findall(r"`([^`\s]+/)[^`]*`", doc.read_text())]
    out = []
    for n in dict.fromkeys(names):
        d = root / n
        if n and n not in {".", "..", ".orchestrator", "docs"} and d.is_dir():
            out.append(d)
    import workspace  # sibling module: a hub also reads each child's own trackers (ADR-0011)
    for child in workspace.children(root) if children else []:
        out += [d for d in tracker_dirs(child.path) if d not in out]
    return out


def deps(value: str, plan: str) -> list[str]:
    """Ticket numbers in a `Blocked by:` / `Builds on:` value; dashes and 'none' mean none, parentheses are notes."""
    v = value.strip()
    if not v or v.lower().startswith(("none", "—", "-", "n/a")):
        return []
    v = re.sub(r"\([^)]*\)", "", v)
    return sorted({f"{plan}#{int(n):02d}" for n in re.findall(r"(?<![\w.#§-])(\d{1,3})(?![\w.%])", v)})


def tracker_plans(root: Path, sources: dict[str, str] | None = None, children: bool = True) -> list[dict]:
    """Every External plan in the repo's trackers. `sources` maps an issue path to the weave Ticket that took it over."""
    sources = sources or {}
    plans = []
    for tdir in tracker_dirs(root, children):
        for effort in sorted(p for p in tdir.iterdir() if p.is_dir()):
            idir, mp = effort / "issues", effort / "map.md"
            if not idir.is_dir() and not mp.exists():
                continue
            slug = effort.name
            title, destination = slug, ""
            if mp.exists():
                mt = mp.read_text(errors="ignore")
                title = re.sub(r"^Map\s*[—:-]\s*", "", heading(mt)) or slug
                if m := re.search(r"^##\s+Destination\s*\n+(.+?)(?:\n\s*\n|\n##)", mt, re.S | re.M):
                    destination = " ".join(m.group(1).replace("**", "").split())
            tickets = []
            for p in sorted(idir.iterdir()) if idir.is_dir() else []:
                im = ISSUE_RE.match(p.name)
                if not im:
                    continue
                text = p.read_text(errors="ignore")
                f = fields(text)
                rel = str(p.relative_to(root))
                status = f.get("status", "")
                tickets.append({
                    "id": f"{slug}#{int(im['num']):02d}", "num": f"{int(im['num']):02d}",
                    "title": re.sub(r"^\d+\s*[:.-]\s*", "", heading(text)) or p.stem,
                    "type": f.get("type", ""), "status": status, "bucket": bucket(status),
                    "deps": sorted(set(deps(f.get("blocked by", ""), slug) + deps(f.get("builds on", ""), slug))
                                   - {f"{slug}#{int(im['num']):02d}"}),
                    "path": rel, "taken_over": sources.get(rel),
                })
            counts = {b: sum(1 for t in tickets if t["bucket"] == b) for b in BUCKETS}
            plans.append({"slug": slug, "title": title, "destination": destination,
                          "path": str(effort.relative_to(root)), "tickets": tickets, "counts": counts})
    return plans


# ---------------------------------------------------------------- hygiene checks (v0.22, ADR-0027)

HYGIENE = ("duplicate-number", "map-gap", "unknown-status", "stale-claim", "dead-path")
CLAIM_DAYS = 7
TICK_RE = re.compile(r"`([^`\s]+)`")
LINE_REF_RE = re.compile(r"(?::\d+(?:[-:]\d+)?|#[\w-]*)$")
# folders the docs weave and Matt Pocock's skills write name before anything is in them
LATER = (".scratch", ".orchestrator", "docs/adr", "docs/agents")
MIME = ("application/", "text/", "image/", "audio/", "video/", "font/", "multipart/")


def _git(cwd: Path, *args: str, stdin: str | None = None) -> str:
    """Read-only git; '' when it fails."""
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace", input=stdin)
    return r.stdout if r.returncode == 0 else ""


def _prose(text: str) -> list[str]:
    """The file's lines, with code blocks and HTML comments blanked so line numbers stay right."""
    text = re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    out, fence = [], ""
    for line in text.splitlines():
        m = re.match(r"\s*(```+|~~~+)", line)
        if m and (not fence or m[1].startswith(fence)):
            fence = "" if fence else m[1]
            out.append("")
        else:
            out.append("" if fence else line)
    return out


def hygiene(root: Path, plans: list[dict], cfg: dict | None = None, now: float | None = None) -> list[dict]:
    """Where trackers and hub docs have drifted: file and git facts only. Describes, never fixes, writes nothing.
    Each finding: {check, file, line, what, plan}, `plan` being the External plan's path or None for a hub doc."""
    import workspace  # sibling module
    cfg = cfg or {}
    off = set(cfg.get("off") or [])
    now = dt.datetime.now(dt.timezone.utc).timestamp() if now is None else now
    refs: dict[Path, list[tuple[str, str, int]]] = {}
    out: list[dict] = []
    for xp in plans:
        repo = workspace.repo_for(root, xp["path"] + "/")
        if repo.path not in refs:
            refs[repo.path] = _refs(repo.path)
        found = []
        if "duplicate-number" not in off:
            found += _duplicates(root, repo, xp, refs[repo.path])
        if "map-gap" not in off:
            found += _map_gaps(root, xp)
        if "unknown-status" not in off:
            found += _statuses(root, xp, cfg.get("statuses") or [])
        if "stale-claim" not in off:
            found += _stale_claims(root, repo, xp, refs[repo.path], cfg.get("claim_days", CLAIM_DAYS), now)
        out += [dict(f, plan=xp["path"]) for f in found]
    if "dead-path" not in off:
        out += _dead_paths(root, plans)
    return sorted(out, key=lambda f: (HYGIENE.index(f["check"]), f["file"], f["line"] or 0))


def _finding(check: str, file: str, line: int | None, what: str) -> dict:
    return {"check": check, "file": file, "line": line, "what": what}


def _refs(repo: Path) -> list[tuple[str, str, int]]:
    """(name, commit, commit time) of every local and remote branch, local ones first."""
    out = []
    for line in _git(repo, "for-each-ref", "--format=%(refname)%09%(objectname)%09%(committerdate:unix)%09%(symref)",
                     "refs/heads", "refs/remotes").splitlines():
        name, oid, when, sym = line.split("\t")
        if not sym:
            out.append((re.sub(r"^refs/(heads|remotes)/", "", name), oid, int(when or 0)))
    return out


def _issue_nums(names) -> dict[int, set[str]]:
    out: dict[int, set[str]] = {}
    for n in names:
        if m := ISSUE_RE.match(n):
            out.setdefault(int(m["num"]), set()).add(n)
    return out


def _duplicates(root: Path, repo, xp: dict, refs: list[tuple[str, str, int]]) -> list[dict]:
    """One number, two files: in this folder, or here and on a branch that took the same number. A branch that only
    holds a ticket's older name isn't a clash, so a name this branch's history knows is passed over."""
    folder = f"{xp['path']}/issues"
    here = _issue_nums(Path(t["path"]).name for t in xp["tickets"])
    inrepo = folder[len(repo.prefix):]
    trees: dict[str, str] = {}   # the folder's tree → the first branch that has it, so equal branches cost nothing
    got = _git(repo.path, "cat-file", "--batch-check=%(objectname) %(objecttype)",
               stdin="".join(f"{oid}:{inrepo}\n" for _, oid, _ in refs)).splitlines()
    for (name, oid, _), line in zip(refs, got):
        if line.endswith(" tree"):
            trees.setdefault(line.split()[0], f"{name}\t{oid}")
    also: dict[int, dict[str, str]] = {}   # number → {file name: branch}, only names this folder doesn't have
    for tree, ref in trees.items():
        name, oid = ref.split("\t")
        there = _issue_nums(_git(repo.path, "ls-tree", "-z", "--name-only", tree).split("\0"))
        base = None
        for num, files in there.items():
            for f in files - here.get(num, set()):
                if f in also.get(num, {}):
                    continue
                if _git(repo.path, "log", "-1", "--format=%h", "HEAD", "--", f"{inrepo}/{f}").strip():
                    continue   # this branch once had it: renamed or removed here, not a clash
                if len(files) == 1 and num in here:   # renamed over there? the old name was in both, and is gone there
                    base = base or _git(repo.path, "merge-base", "HEAD", oid).strip()
                    if base and any(_git(repo.path, "cat-file", "-t", f"{base}:{inrepo}/{h}").strip() for h in here[num]):
                        continue
                also.setdefault(num, {})[f] = name
    out = []
    for num in sorted(set(here) | set(also)):
        mine, theirs = sorted(here.get(num, ())), sorted(also.get(num, {}).items())
        names = [(f, "") for f in mine] + [(f, f" on branch {b}") for f, b in theirs]
        if len(names) > 1:
            (first, where), rest = names[0], names[1:]
            out.append(_finding("duplicate-number", f"{folder}/{first}", None,
                                f"number {num:02d}{where} is also " + ", ".join(f"{f}{w}" for f, w in rest)))
    return out


def _map_gaps(root: Path, xp: dict) -> list[dict]:
    """Tickets map.md never names, or lists twice in one section. A wayfinder map indexes closed tickets and leaves
    open ones off on purpose, so an open ticket is a gap only when the map names another one that isn't done."""
    mp = root / xp["path"] / "map.md"
    if not mp.exists() or not xp["tickets"]:
        return []
    stems = {Path(t["path"]).stem: int(t["num"]) for t in xp["tickets"]}
    names = "|".join(re.escape(s) for s in sorted(stems, key=len, reverse=True))
    ref = re.compile(rf"(?<![\w&/#])#0*(?P<hash>\d{{1,4}})\b|(?<![\w-])(?P<stem>{names})(?![\w-])"
                     r"|(?<![\w-])0*(?P<file>\d{1,4})-[\w-]+\.md\b")

    def num(m: re.Match) -> int:
        return stems[m["stem"]] if m["stem"] else int(m["hash"] or m["file"])

    named: set[int] = set()
    section, listed, twice = "", {}, {}
    for i, line in enumerate(_prose(mp.read_text(errors="ignore")), 1):
        if line.startswith("#") and re.match(r"#{1,6}\s", line):
            section = line
        hits = list(ref.finditer(line))
        named |= {num(m) for m in hits}
        item = re.match(r"\s*(?:[-*+]|\d+[.)]|\|)\s*(?:\[[ xX]\]\s*)?[*_`~|\s]*", line)
        if not item or not hits:
            continue
        lead = re.compile(r"\[[^\]]*\]\([^)]*\)").match(line, item.end())   # `[title](issues/07-x.md)`
        first = hits[0] if (lead and hits[0].start() < lead.end()) or hits[0].start() - item.end() <= 1 else None
        if first:
            key = (section, num(first))
            if key in listed:
                twice.setdefault(num(first), (i, listed[key]))
            else:
                listed[key] = i
    rel = f"{xp['path']}/map.md"
    lists_open = any(int(t["num"]) in named for t in xp["tickets"] if t["bucket"] != "done")
    out = [_finding("map-gap", rel, None, f"never names {Path(t['path']).name}" + (" (done)" if t["bucket"] == "done" else ""))
           for t in xp["tickets"] if int(t["num"]) not in named and (t["bucket"] == "done" or lists_open)]
    have = set(stems.values())
    return out + [_finding("map-gap", rel, at, f"lists {n:02d} twice (also line {first})")
                  for n, (at, first) in sorted(twice.items()) if n in have]


def _status_line(root: Path, path: str) -> int | None:
    with contextlib.suppress(OSError):
        for i, line in enumerate((root / path).read_text(errors="ignore").splitlines()[:30], 1):
            if (m := FIELD_RE.match(line.strip())) and m["k"].strip().lower() == "status":
                return i
    return None


def _statuses(root: Path, xp: dict, extra: list) -> list[dict]:
    fine = [str(x).strip().lower() for x in extra if str(x).strip()]
    out = []
    for t in xp["tickets"]:
        s = t["status"].strip()
        if t["bucket"] != "other" or any(re.match(rf"{re.escape(x)}(?!\w)", s.lower()) for x in fine):
            continue
        short = s if len(s) <= 60 else s[:59] + "…"
        out.append(_finding("unknown-status", t["path"], _status_line(root, t["path"]),
                            f"Status \"{short}\" is no state weave knows" if s else "has no Status"))
    return out


def _stale_claims(root: Path, repo, xp: dict, refs: list[tuple[str, str, int]], days, now: float) -> list[dict]:
    """In progress, with no commit to the file (on any branch) or on the ticket's own branch for `days`. A file with
    changes git hasn't recorded, or that git doesn't track, counts from when it was last saved."""
    out = []
    for t in xp["tickets"]:
        if t["bucket"] != "in progress" or t["taken_over"]:   # a weave Ticket has its own Claim
            continue
        p, inrepo = root / t["path"], t["path"][len(repo.prefix):]
        times = [int(x) for x in _git(repo.path, "log", "-1", "--branches", "--remotes", "HEAD", "--format=%ct",
                                      "--", inrepo).split()]
        if not times or _git(repo.path, "status", "--porcelain", "--", inrepo).strip():
            with contextlib.suppress(OSError):
                times.append(int(p.stat().st_mtime))
        with contextlib.suppress(OSError):
            named = fields(p.read_text(errors="ignore")).get("branch", "").strip("` ")
            slug = p.stem.split("-", 1)[1]
            for name, _, when in refs:
                last = name.split("/")[-1]
                if (named and named in (name, name.partition("/")[2])) or last in (p.stem, slug):
                    times.append(when)
        if times and (idle := int((now - max(times)) // 86400)) >= days:
            out.append(_finding("stale-claim", t["path"], _status_line(root, t["path"]),
                                f"{t['status'].split('(')[0].strip() or 'in progress'}, with no commit for {idle} days"))
    return out


def _path_of(tok: str) -> str:
    """The path a backticked word names, or '' when it isn't clearly one."""
    tok = LINE_REF_RE.sub("", tok.rstrip(".,;"))
    if "/" not in tok or not re.fullmatch(r"[\w.@+/-]+", tok) or tok.startswith(("/", "-", "@", *MIME)) or "//" in tok \
            or "..." in tok or re.search(r"(?:^|/)(?:NN|XX|YYYY)\b", tok):
        return ""
    return tok


def _lost_stub(p: Path, homes: list) -> str:
    """Where a Move stub points, when nothing is there. '' for any other file."""
    if p.suffix != ".md" or not p.is_file() or p.stat().st_size > 500:
        return ""
    m = re.fullmatch(r"Moved to `([^`\n]+)`\.\s*", p.read_text(errors="ignore"))
    return m[1] if m and not any((r.path / m[1]).exists() for r in homes) else ""


def _dead_paths(root: Path, plans: list[dict]) -> list[dict]:
    """Backticked paths that aren't there. In a ticket, only a path git once had: a ticket may name files its work
    will add. Paths git ignores (build output, local files) are passed over."""
    import workspace  # sibling module
    rs = workspace.repos(root)
    docs: list[tuple[Path, str | None, bool]] = []
    for xp in plans:
        mp = root / xp["path"] / "map.md"
        docs += [(mp, xp["path"], False)] if mp.exists() else []
        docs += [(root / t["path"], xp["path"], True) for t in xp["tickets"]]
    for r in rs:
        docs += [(p, None, False) for p in sorted((r.path / "docs" / "agents").glob("*.md"))]
    missing: list[tuple[str, int, str, str | None, bool, list]] = []
    stubs: list[dict] = []
    for doc, plan, ticket in docs:
        rel = str(doc.relative_to(root))
        own = workspace.repo_for(root, rel)
        homes = [own] + [r for r in rs if r != own]
        seen: set[str] = set()
        try:
            lines = _prose(doc.read_text(errors="ignore"))
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            for tok in TICK_RE.findall(line):
                path = _path_of(tok)
                if not path or path in seen:
                    continue
                seen.add(path)
                clean = path.rstrip("/")
                while clean.startswith("./"):
                    clean = clean[2:]
                if clean.startswith(LATER) and not re.search(r"\.\w+$", clean):
                    continue
                top = clean.split("/")[0]
                if not (path.endswith("/") or re.search(r"\.[A-Za-z]\w{0,9}$", clean) or top == ".."
                        or any((r.path / top).exists() for r in homes)):
                    continue   # `owner/repo`, `feature/x`, `and/or`
                if "." in top.strip(".") and not top.startswith(".") and not any((r.path / top).exists() for r in homes):
                    continue   # `example.com/page.html`
                at = next((base / clean for base in [r.path for r in homes] + [doc.parent, doc.parent.parent] if (base / clean).exists()), None)
                if at:
                    lost = _lost_stub(at, homes)
                    if lost:   # a Move stub is followed (ADR-0029)
                        stubs.append(dict(_finding("dead-path", rel, i, f"`{path}` moved to `{lost}`, which doesn't exist"), plan=plan))
                    continue
                missing.append((rel, i, clean, plan, ticket, homes))
    if not missing:
        return stubs
    ignored: set[tuple[Path, str]] = set()
    known: dict[Path, set[str]] = {}
    for r in rs:
        asks = {c for *_, c, _, _, homes in missing if r in homes and not c.startswith("..")}
        if asks:
            ignored |= {(r.path, x) for x in _git(r.path, "check-ignore", "--stdin", stdin="\n".join(sorted(asks))).splitlines()}
        olds = sorted({c for *_, c, _, ticket, _ in missing if ticket and not c.startswith("..")})
        if olds:
            log = _git(r.path, "--literal-pathspecs", "log", "--all", "--no-renames", "--format=", "--name-only", "--", *olds)
            known[r.path] = {o for o in olds for f in set(log.splitlines()) if f == o or f.startswith(o + "/")}
    out = stubs
    for rel, line, path, plan, ticket, homes in missing:
        if any((r.path, path) in ignored for r in homes):
            continue
        if ticket and not any(path in known.get(r.path, ()) for r in homes):
            continue
        out.append(dict(_finding("dead-path", rel, line, f"`{path}` " + ("is no longer in the repo" if ticket else "doesn't exist")),
                        plan=plan))
    return out


def hygiene_lines(found: list[dict], each: int = 0) -> list[str]:
    """`hygiene: <check> · <file>[:<line>] · <what>`; with `each`, at most that many per check and then a count."""
    out = []
    for check in HYGIENE:
        fs = [f for f in found if f["check"] == check]
        show = fs[:each] if each and len(fs) > each else fs
        out += [f"hygiene: {check} · {f['file']}{':' + str(f['line']) if f['line'] else ''} · {f['what']}" for f in show]
        if len(show) < len(fs):
            out.append(f"hygiene: {check} · {len(fs) - len(show)} more (all in the dashboard and `loom pattern --json`)")
    return out


# ---------------------------------------------------------------- PROGRESS.md

MILESTONE_STATES = ("done", "in progress", "next", "later", "blocked")
PSTAMP_RE = re.compile(r"<!--\s*weave:progress\b(?P<attrs>[^>]*)-->")
PROGRESS_TEMPLATE = """\
# Progress: {repo}

<!-- weave:progress commit=none sources=none -->

<One paragraph: where the project stands right now, in the words of its own progress docs.>

## Milestones

| Milestone | Status | Source | Note |
|---|---|---|---|
| <name> | done / in progress / next / later / blocked | `<file>:<line>` | <one line> |

## Next

- <the next step the docs name>
"""


def progress_parse(text: str) -> dict:
    from draft import table  # sibling module
    stamp = PSTAMP_RE.search(text)
    attrs = dict(re.findall(r"(\w+)=(\S+)", stamp.group("attrs"))) if stamp else {}
    srcs = [] if attrs.get("sources", "none") == "none" else attrs["sources"].split(",")
    ms = []
    for row in table(text, "Milestones"):
        row += [""] * (4 - len(row))
        if row[0]:
            ms.append({"name": row[0].strip("`* "), "status": row[1].strip("`* ").lower(),
                       "source": row[2].strip("` "), "note": row[3]})
    nxt = []
    if m := re.search(r"^##\s+Next\s*$", text, re.M):
        for line in text[m.end():].splitlines():
            if line.startswith("## "):
                break
            if line.strip().startswith(("- ", "* ")):
                nxt.append(line.strip()[2:].strip())
    commit = attrs.get("commit")
    return {"milestones": ms, "next": nxt, "sources": srcs, "drawn": attrs.get("drawn"),
            "commit": None if commit in (None, "none") else commit}


def progress_validate(p: dict, root: Path) -> tuple[list[str], list[str]]:
    errors = []
    if not p["milestones"]:
        errors.append("no milestones (fill the '## Milestones' table: Milestone | Status | Source | Note)")
    cited = set()
    for m in p["milestones"]:
        if m["status"] not in MILESTONE_STATES:
            errors.append(f"milestone '{m['name']}': status '{m['status']}' must be one of {', '.join(MILESTONE_STATES)}")
        src = m["source"].split(":")[0].strip()
        if not src:
            errors.append(f"milestone '{m['name']}' has no Source (`file:line`)")
        elif not (root / src).is_file():
            errors.append(f"milestone '{m['name']}': source `{src}` is not a file in the repo")
        else:
            cited.add(src)
    return errors, sorted(cited)


def progress_restamp(text: str, **attrs: str) -> str:
    stamp = "<!-- weave:progress " + " ".join(f"{k}={v}" for k, v in attrs.items()) + " -->"
    if PSTAMP_RE.search(text):
        return PSTAMP_RE.sub(stamp, text, count=1)
    lines = text.splitlines()
    at = next((i + 1 for i, l in enumerate(lines) if l.startswith("# ")), 0)
    lines[at:at] = ["", stamp]
    return "\n".join(lines) + "\n"


def progress_drift(root: Path, p: dict) -> dict:
    """Stale when a stamped source changed after the stamped commit (committed or not). Git only, no model."""
    if not p["commit"]:
        return {"stale": True, "reason": "never stamped by `loom draft --progress`", "changed": []}
    import workspace  # sibling module: one commit per repo in a workspace
    if not workspace.commit_ok(root, p["commit"]):
        return {"stale": True, "reason": f"stamped at {p['commit']}, which is no longer in history", "changed": []}
    if not p["sources"]:
        return {"stale": False, "reason": "", "changed": []}
    committed = workspace.changed(root, p["commit"], paths=p["sources"])
    drawn = None
    with contextlib.suppress(ValueError, TypeError):
        drawn = dt.datetime.strptime(p["drawn"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    local = []
    for f in workspace.dirty(root, p["sources"]):
        with contextlib.suppress(OSError):
            if drawn is None or (root / f).stat().st_mtime > drawn + 1:
                local.append(f)
    missing = [s for s in p["sources"] if not (root / s).exists()]
    changed = sorted(set(committed + local + missing))
    return {"stale": bool(changed), "reason": ("changed: " + ", ".join(changed)) if changed else "", "changed": changed}


def progress_candidates(root: Path, files: list[str]) -> list[str]:
    """Markdown files that look like progress or plan docs, for the mapper to consider."""
    pat = re.compile(r"(handoff|handover|session|roadmap|tracker|plan|todo|status|progress|milestone|changelog|"
                     r"design|blueprint|spec|architecture|adr)", re.I)
    import workspace  # sibling module: depth counts from each repo's own top
    rel = {f: workspace.rel(root, f) for f in files} if workspace.is_workspace(root) else {f: f for f in files}
    return [f for f in files if f.lower().endswith(".md") and rel[f].count("/") <= 2 and pat.search(Path(f).name)
            and not rel[f].startswith((".scratch/", ".orchestrator/", ".claude/"))][:60]


# ---------------------------------------------------------------- linking plan items to Components

# How an item's status shows on the Weave map (same priority as weave Tickets; ADR-free, derived every rebuild)
KIND = {"open": "queued", "other": "queued", "in progress": "active", "done": "done",
        "next": "queued", "later": "queued", "blocked": "blocked"}
CODE_RE = re.compile(r"^([A-Z]{1,3}\d+[a-z]?)\b")


def commit_log(root: Path, limit: int = 2000) -> list[tuple[str, list[str]]]:
    """(subject, changed files) for recent commits, one git call per repo (each child's, prefixed, in a workspace)."""
    import workspace  # sibling module
    log = []
    for cwd, prefix in workspace.git_roots(root):
        out = subprocess.run(["git", "log", f"-n{limit}", "--name-only", "--format=%x1e%s"],
                             cwd=cwd, capture_output=True, text=True).stdout
        for chunk in out.split("\x1e")[1:]:
            lines = [l for l in chunk.splitlines() if l.strip()]
            if lines:
                log.append((lines[0], [prefix + l for l in lines[1:]]))
    return log


def plan_items(plans: list[dict], progress: dict | None, root: Path) -> list[dict]:
    items = []
    for xp in plans:
        for t in xp["tickets"]:
            body = ""
            with contextlib.suppress(OSError):
                body = (root / t["path"]).read_text(errors="ignore")[:1500]
            items.append({"id": t["id"], "plan": xp["slug"], "num": t["num"], "title": t["title"], "text": body,
                          "kind": KIND.get(t["bucket"], "queued"), "status": t["bucket"], "source": t["path"]})
    for m in (progress or {}).get("milestones", []):
        items.append({"id": f"progress: {m['name']}", "plan": None, "num": None, "title": m["name"],
                      "text": f"{m['name']} {m['note']}", "kind": KIND.get(m["status"], "queued"),
                      "status": m["status"], "source": m["source"]})
    return items


def link(root: Path, comps: list[dict], items: list[dict], files: list[str],
         log: list[tuple[str, list[str]]] | None = None, bookkeeping: list[str] | None = None) -> None:
    """Set item['components'] and item['how'] in place: commits, then paths, then names. Free: git and text only."""
    from draft import match, norm_glob, strip_dot_slash  # sibling module
    globs = [(c["name"], [norm_glob(g, root) for g in c["paths"]]) for c in comps]

    def comp_for(path: str) -> str | None:
        return next((n for n, gs in globs if any(match(path, g) for g in gs)), None)

    log = commit_log(root) if log is None else log
    # files that record plans rather than do the work: a commit touching only these links nothing
    skip = tuple(str(d.relative_to(root)) + "/" for d in tracker_dirs(root)) + (".orchestrator/",)
    skip_files = set(bookkeeping or [])
    nums: dict[str, set[str]] = {}
    for it in items:
        if it["num"]:
            nums.setdefault(str(int(it["num"])), set()).add(it["plan"])
    words = [(c["name"], [w for w in [c["name"], *c.get("aliases", [])] if len(w) >= 3]) for c in comps]
    for it in items:
        hits: set[str] = set()
        how = None
        code = CODE_RE.match(it["title"]) if it["plan"] is None else None
        n = str(int(it["num"])) if it["num"] else None
        for subj, changed in log:
            if code:
                ok = re.match(rf"{re.escape(code.group(1))}\b[:\s]", subj)
            elif n:
                ok = re.search(rf"(?:\b(?:ticket|issue)\s*#?|#)0*{n}\b", subj, re.I)
                if ok and len(nums.get(n, ())) > 1:  # the same number in two plans: only when the plan is named
                    ok = it["plan"].lower() in subj.lower()
            else:
                ok = False
            if ok:
                hits |= {c for c in map(comp_for, (f for f in changed if not f.startswith(skip) and f not in skip_files)) if c}
        if hits:
            how = "commit"
        if not hits:
            for tok in re.findall(r"[\w.-]+/[\w./*-]*", it["text"]):
                tok = strip_dot_slash(tok).rstrip("./*")
                if not tok or tok.startswith(("http", "www")):
                    continue
                c = comp_for(tok) or next((comp_for(f) for f in files if f.startswith(tok + "/") or f == tok), None)
                if c:
                    hits.add(c)
            how = "path" if hits else None
        if not hits:
            text = f"{it['title']} {it['text']}".lower()
            for name, ws in words:
                if any(re.search(rf"(?<![\w-]){re.escape(w.lower())}(?![\w-])", text) for w in ws):
                    hits.add(name)
            how = "name" if hits else None
        it["components"], it["how"] = sorted(hits), how
        it.pop("text", None)
