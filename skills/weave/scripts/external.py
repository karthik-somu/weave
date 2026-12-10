"""external: read-only views of plans weave didn't create (ADR 0007).

- **Tracker plans**: Matt Pocock's local tracker. Each `<tracker>/<effort>/` holding a wayfinder
  `map.md` or an `issues/` folder is one External plan; each `issues/NN-*.md` is an External Ticket.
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


def tracker_plans(root: Path, sources: dict[str, str] | None = None) -> list[dict]:
    """Every External plan in the repo's trackers. `sources` maps an issue path to the weave Ticket that took it over."""
    sources = sources or {}
    plans = []
    for tdir in tracker_dirs(root):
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
