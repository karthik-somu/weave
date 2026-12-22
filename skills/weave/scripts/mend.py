"""mend: refreshes the Weave map, the progress digest, and Component guides and Flows with code alone.

No model. Mend fixes what follows from the files and git: extending a Component to a folder beside it,
adding a Component for a new top-level folder, marking planned Components built, dropping deleted paths,
adding edges the imports show, re-finding cited lines that moved, and following progress checkboxes.
Everything it can't decide is returned as a leftover for a model or the user.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

import draft
import external
import unravel
import workspace

CHECKED = re.compile(r"☑|✅|✔|\[[xX]\]")
UNCHECKED = re.compile(r"☐|⬜|\[ \]")


# ---------------------------------------------------------------- helpers

def base_dir(glob: str) -> str:
    """The literal folder a glob lives in: `src/api/**` → `src/api`, `src/*.kt` → `src`, `README.md` → ``."""
    g = draft.norm_glob(glob)
    m = re.search(r"[*?\[]", g)
    if m:
        lit = g[: m.start()]
        return lit.rstrip("/") if lit.endswith("/") else (str(PurePosixPath(lit).parent) if "/" in lit else "")
    p = PurePosixPath(g)
    return (str(p.parent) if str(p.parent) != "." else "") if p.suffix else g.rstrip("/")


def old_lines(root: Path, commit: str | None, path: str) -> list[str] | None:
    if not commit or commit == "none":
        return None
    text = workspace.show(root, commit, path)
    return text.splitlines() if text is not None else None


def new_lines(root: Path, path: str) -> list[str] | None:
    try:
        return (root / path).read_text(errors="ignore").splitlines()
    except OSError:
        return None


def strip_marks(line: str) -> str:
    return " ".join(UNCHECKED.sub("", CHECKED.sub("", line)).split())


def refind(text: str, lines: list[str], near: int) -> int | None:
    """1-based line number of `text` (ignoring checkboxes and spacing) in `lines`, nearest to `near`."""
    want = strip_marks(text)
    if not want:
        return None
    hits = [i + 1 for i, l in enumerate(lines) if strip_marks(l) == want]
    return min(hits, key=lambda n: abs(n - near)) if hits else None


def readme_purpose(root: Path, folder: str) -> str:
    for name in ("README.md", "README", "readme.md", "Readme.md"):
        p = root / folder / name
        if p.is_file():
            for line in p.read_text(errors="ignore").splitlines():
                s = line.strip().lstrip("#").strip()
                if s and not s.startswith(("<!--", "![", "[!")):
                    return s[:120]
    return "not described yet"


def render_components(comps: list[dict], typed: bool | None = None) -> str:
    """The Components table. A map with a Type column keeps it, each Type exactly as written (a blank stays
    blank: mend never picks one, ADR-0020); a map from before v0.16 keeps its five columns."""
    typed = any(c.get("type_written") for c in comps) if typed is None else typed
    rows = (["| Component | Type | Purpose | Paths | Status | Also called |", "|---|---|---|---|---|---|"] if typed else
            ["| Component | Purpose | Paths | Status | Also called |", "|---|---|---|---|---|"])
    for c in comps:
        paths = ", ".join(f"`{p}`" for p in c["paths"])
        typ = f" {c['type']} |" if typed and c.get("type_written") else (" |" if typed else "")
        rows.append(f"| {c['name']} |{typ} {c['purpose']} | {paths} | {c.get('status', 'built')} | {', '.join(c.get('aliases', []))} |")
    return "\n".join(rows)


def render_edges(edges: list[dict]) -> str:
    return "\n".join(["| From | To | Label |", "|---|---|---|"] + [f"| {e['from']} | {e['to']} | {e['label']} |" for e in edges])


def replace_table(text: str, heading: str, table: str) -> str:
    pat = re.compile(rf"(^##\s+{re.escape(heading)}\s*\n)(.*?)(?=^##\s|\Z)", re.M | re.S)
    if not pat.search(text):
        return text.rstrip() + f"\n\n## {heading}\n\n{table}\n"
    return pat.sub(lambda m: m.group(1) + "\n" + table + "\n\n", text, count=1)


# ---------------------------------------------------------------- Weave map

def mend_map(root: Path, text: str, files: list[str], detail: str) -> tuple[str, list[str], list[str]]:
    """Returns (new text, changes made, leftovers). The caller restamps and redraws the diagram."""
    m = draft.parse(text)
    comps, edges = m["components"], m["edges"]
    typed = draft.has_type_column(text)
    d = draft.drift(root, m, files)
    changes, left = [], []
    limit = draft.DETAIL.get(detail, draft.DETAIL["standard"])["max_components"]

    # 1. new files no Component covers
    fresh = list(d["new_unmapped"])
    _, unmapped_now, _ = draft.assign(files, comps, root)
    fresh = [f for f in fresh if f in set(unmapped_now)]
    parents = {}  # folder that holds Component bases → Components with a base there
    for c in comps:
        for g in c["paths"]:
            b = base_dir(g)
            if b and "/" in workspace.rel(root, b):  # a child repo's own folder is a repo top, not a holder
                parents.setdefault(str(PurePosixPath(b).parent), set()).add(c["name"])
    new_comps: dict[str, list[str]] = {}
    top_of = lambda f: workspace.top_dir(root, f)  # a repo's top-level folder (hub-relative in a workspace)
    for f in sorted(fresh):
        top = top_of(f)
        if top is None:
            left.append(f"`{f}`: a top-level file no Component covers")
            continue
        holder = max((p for p in parents if f.startswith(p + "/")), key=len, default=None)
        if holder:
            owners = parents[holder]
            if len(owners) == 1:
                (owner,) = owners
                rest = PurePosixPath(f).relative_to(holder).parts
                glob = f"{holder}/{rest[0]}/**" if len(rest) > 1 else f
                c = next(c for c in comps if c["name"] == owner)
                if glob not in c["paths"]:
                    c["paths"].append(glob)
                    changes.append(f"extended {owner} with `{glob}`")
                continue
            left.append(f"`{f}`: sits beside {', '.join(sorted(owners))}; needs a choice")
            continue
        touched = any(top_of(base_dir(g) + "/_") == top or top_of(draft.norm_glob(g) + "/_") == top
                      for c in comps for g in c["paths"])
        if touched:
            left.append(f"`{f}`: inside `{top}/` but beside no single Component; needs a choice")
        else:
            new_comps.setdefault(top, []).append(f)
    for top, fs in sorted(new_comps.items()):
        if limit and sum(c["type"] != "area" for c in comps) >= limit:
            left.append(f"`{top}/` ({len(fs)} files): new folder, but the map is at its {limit}-Component limit; needs grouping")
            continue
        leaf = top.split("/")[-1]
        name = re.sub(r"[-_.]+", " ", leaf.lstrip(".")).strip().title() or leaf
        while any(c["name"].lower() == name.lower() for c in comps):
            name += " (new)"
        purpose = readme_purpose(root, top)
        comps.append({"name": name, "type": "code", "type_written": False, "purpose": purpose, "paths": [f"{top}/**"],
                      "status": "built", "aliases": []})
        changes.append(f"added Component {name} for `{top}/**` ({purpose})")
        if purpose == "not described yet":
            left.append(f"Component {name}: not described yet")

    # 2. planned Components that now have code
    owned, _, _ = draft.assign(files, comps, root)
    for c in comps:
        code = [f for f in owned.get(c["name"], []) if not f.lower().endswith(unravel.DOC_EXT)]
        if c.get("status") == "planned" and code:
            c["status"] = "built"
            changes.append(f"marked {c['name']} built ({len(code)} code files)")

    # 3. paths whose files are gone: only paths that had files when the map was drawn (never planned locations)
    then = []
    if m.get("commit"):
        then = workspace.tree(root, m["commit"])
    for c in comps:
        if c.get("status") == "planned":
            continue
        def had(g):
            ng = draft.norm_glob(g)
            return any(draft.match(f, ng) for f in then)
        gone = [g for g in c["paths"] if had(g) and not any(draft.match(f, draft.norm_glob(g, root)) for f in files)]
        keep = [g for g in c["paths"] if g not in gone]
        if gone:
            c["paths"] = keep
            changes.append(f"dropped {', '.join(f'`{g}`' for g in gone)} from {c['name']} (no files left)")
            if not keep:
                left.append(f"Component {c['name']}: no paths left; remove it or mark it planned")

    # 4. edges the imports show (never removed)
    comp_of = {}
    owned, _, _ = draft.assign(files, comps, root)
    for n, fs in owned.items():
        for f in fs:
            comp_of[f] = n
    counts: dict[tuple[str, str], int] = {}
    for f, t in draft.import_pairs(root, files, 8000):
        a, b = comp_of.get(f), comp_of.get(t)
        if a and b and a != b:
            counts[(a, b)] = counts.get((a, b), 0) + 1
    have = {(e["from"], e["to"]) for e in edges}
    for (a, b), n in sorted(counts.items()):
        if n >= 2 and (a, b) not in have:
            edges.append({"from": a, "to": b, "label": "imports"})
            changes.append(f"added edge {a} → {b} ({n} imports)")

    text = replace_table(text, "Components", render_components(comps, typed))
    text = replace_table(text, "Edges", render_edges(edges))
    return text, changes, left


def mend_areas(root: Path, text: str, st) -> tuple[str, list[str]]:
    """A row of Type `area` for each Area the map lacks (ADR-0028). The caller redraws the diagram."""
    import areas  # sibling module
    comps = draft.parse(text)["components"]
    notes = areas.map_rows(st, comps)
    return (replace_table(text, "Components", render_components(comps, True)) if notes else text), notes


# ---------------------------------------------------------------- progress digest

def mend_progress(root: Path, text: str, head: str) -> tuple[str, list[str], list[str]]:
    p = external.progress_parse(text)
    d = external.progress_drift(root, p)
    changed = set(d["changed"])
    changes, left = [], []
    if not changed:
        return text, changes, left
    for ms in p["milestones"]:
        src = ms["source"].strip("` ")
        file, _, num = src.partition(":")
        if file not in changed or not num.isdigit():
            continue
        n = int(num)
        now = new_lines(root, file)
        if now is None:
            left.append(f"{ms['name']}: `{file}` is gone")
            continue
        before = old_lines(root, p["commit"], file)
        old = before[n - 1] if before and 0 < n <= len(before) else None
        found = refind(old, now, n) if old else None
        if found is None:  # uncommitted source, or the line's words changed: fall back to the milestone's own words
            key = strip_marks(ms["name"]).split(":")[0].strip()
            hits = [i + 1 for i, l in enumerate(now) if key and key.lower() in l.lower()]
            found = min(hits, key=lambda h: abs(h - n)) if hits else None
            if found and old and strip_marks(now[found - 1]) != strip_marks(old):
                left.append(f"{ms['name']}: its line in `{file}` changed; needs a read")
        if found is None:
            left.append(f"{ms['name']}: can't find its line in `{file}` any more; needs a read")
            continue
        line = now[found - 1]
        status = ms["status"]
        if CHECKED.search(line) and status != "done":
            status = "done"
        elif UNCHECKED.search(line) and status == "done":
            status = "next"
        new_src = f"{file}:{found}"
        if status != ms["status"] or new_src != src:
            text = re.sub(rf"^(\|\s*{re.escape(ms['name'])}\s*\|)\s*{re.escape(ms['status'])}\s*\|\s*`?{re.escape(src)}`?\s*\|",
                          lambda m: f"{m.group(1)} {status} | `{new_src}` |", text, count=1, flags=re.M)
            what = []
            if status != ms["status"]:
                what.append(f"{ms['status']} → {status}")
            if new_src != src:
                what.append(f"line {n} → {found}")
            changes.append(f"progress: {ms['name']}: {', '.join(what)}")
    return text, changes, left


# ---------------------------------------------------------------- guides and Flows

def mend_cites(root: Path, text: str, stamp: dict, changed: list[str]) -> tuple[str, list[str], list[str]]:
    """Re-find cited lines in changed files. Returns (text, changes, leftovers)."""
    changes, left = [], []
    commit = stamp.get("commit")
    cache_old, cache_new = {}, {}

    def fix(m: re.Match) -> str:
        f, num = m.group(1), m.group(2)
        if not num or f not in changed:
            return m.group(0)
        n = int(num)
        if f not in cache_old:
            cache_old[f], cache_new[f] = old_lines(root, commit, f), new_lines(root, f)
        before, now = cache_old[f], cache_new[f]
        if now is None:
            left.append(f"`{f}:{n}`: the file is gone")
            return m.group(0)
        if before is None:
            left.append(f"`{f}:{n}`: can't compare (the file wasn't committed when this was written)")
            return m.group(0)
        old = before[n - 1] if 0 < n <= len(before) else ""
        found = refind(old, now, n)
        if found is None:
            left.append(f"`{f}:{n}`: the cited line changed")
            return m.group(0)
        if found != n:
            changes.append(f"`{f}:{n}` → `{f}:{found}`")
        return f"`{f}:{found}`"

    return unravel.CITE_RE.sub(fix, text), changes, left
