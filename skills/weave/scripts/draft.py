"""draft: the Weave map (.orchestrator/weave-map.md) and the progress digest (.orchestrator/PROGRESS.md).

weave-map.md is canonical and committed. It holds a Components table and an Edges table, which
agents write and loom parses, plus a Mermaid diagram that loom regenerates from those tables.
This module is pure: it parses, validates, renders Mermaid, outlines a repo and measures drift.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fnmatch
import re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

import workspace as ws

DETAIL = {
    # max Components (0 = no limit), outline folder depth, outline line cap, files scanned for imports
    "standard": {"max_components": 12, "depth": 3, "lines": 2000, "scan": 4000},
    "full": {"max_components": 0, "depth": 5, "lines": 6000, "scan": 20000},
}

STAMP_RE = re.compile(r"<!--\s*weave:map\b(?P<attrs>[^>]*)-->")
ATTR_RE = re.compile(r"(\w+)=(\S+)")
ROW_RE = re.compile(r"^\s*\|(.+)\|\s*$")
SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}")
DIAGRAM_HEAD = "## Diagram"
NOTABLE = re.compile(
    r"(^|/)(README[^/]*|package\.json|pyproject\.toml|setup\.py|Cargo\.toml|go\.mod|Gemfile|pom\.xml|"
    r"build\.gradle(\.kts)?|Dockerfile|docker-compose\.ya?ml|Makefile|"
    r"(main|index|app|server|cli|__main__|manage|wsgi|asgi)\.[A-Za-z]+)$")
SKIP_PARTS = {"node_modules", "vendor", "dist", "build", ".git", ".venv", "venv", "__pycache__", ".next", "target"}

TEMPLATE = """\
# Weave map: {repo}

<!-- weave:map commit=none detail={detail} -->

{overview}

## Components

| Component | Purpose | Paths | Status | Also called |
|---|---|---|---|---|
{components}

## Edges

| From | To | Label | Evidence |
|---|---|---|---|
{edges}

{diagram_head}
"""


# ---------------------------------------------------------------- files and globs

def repo_files(root: Path) -> list[str]:
    """Tracked plus untracked-but-not-ignored files, POSIX paths, without .orchestrator/.

    In a workspace (ADR-0011): the hub's own files, then each child's, prefixed with the child's folder."""
    return ws.ls_files(root)


def strip_dot_slash(path: str) -> str:
    """Drop leading `./` only. A leading dot is part of the name (`.github`, `.env`)."""
    while path.startswith("./"):
        path = path[2:]
    return path


def norm_glob(g: str, root: Path | None = None) -> str:
    g = strip_dot_slash(g.strip().strip("`").strip())
    if g.endswith("/"):
        return g + "**"
    if root is not None and not any(c in g for c in "*?[") and (root / g).is_dir():
        return g.rstrip("/") + "/**"
    return g


def match(path: str, glob: str) -> bool:
    # fnmatch's * crosses '/', so `src/api/*` and `src/api/**` both cover the whole subtree
    return fnmatch.fnmatch(path, glob) or (glob.endswith("/**") and path == glob[:-3])


# ---------------------------------------------------------------- weave-map.md

def table(text: str, heading: str) -> list[list[str]]:
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$", text, re.M | re.I)
    if not m:
        return []
    rows, started = [], False
    for line in text[m.end():].splitlines():
        if line.startswith("## "):
            break
        if SEP_RE.match(line):
            started = True
            continue
        if (r := ROW_RE.match(line)) and started:
            rows.append([c.strip() for c in r.group(1).split("|")])
    return rows


def parse(text: str) -> dict:
    stamp = STAMP_RE.search(text)
    attrs = dict(ATTR_RE.findall(stamp.group("attrs"))) if stamp else {}
    comps = []
    for row in table(text, "Components"):
        row += [""] * (5 - len(row))
        name, purpose, paths = row[0].strip("`* "), row[1], row[2]
        status = "planned" if row[3].strip("`* ").lower().startswith("plan") else "built"
        globs = re.findall(r"`([^`]+)`", paths) or paths.split(",")
        globs = [g.strip() for g in globs if g.strip()]
        aliases = [x.strip(" `*") for x in row[4].split(",") if x.strip(" `*") and not x.strip().startswith("<")]
        comps.append({"name": name, "purpose": purpose, "paths": globs, "status": status, "aliases": aliases})
    edges = []
    for row in table(text, "Edges"):
        row += [""] * (4 - len(row))
        if row[0] or row[1]:
            edges.append({"from": row[0].strip("`* "), "to": row[1].strip("`* "), "label": row[2], "evidence": row[3]})
    commit = attrs.get("commit")
    return {"components": comps, "edges": edges,
            "commit": None if commit in (None, "none") else commit,
            "drawn": attrs.get("drawn"), "detail": attrs.get("detail", "standard")}


def assign(files: list[str], comps: list[dict], root: Path | None = None) -> tuple[dict[str, list[str]], list[str], list[str]]:
    """Each file belongs to the first Component whose paths match it. Returns (by component, unmapped, overlapping)."""
    globs = [(c["name"], [norm_glob(g, root) for g in c["paths"]]) for c in comps]
    owned: dict[str, list[str]] = {c["name"]: [] for c in comps}
    unmapped, overlapping = [], []
    for f in files:
        hits = [n for n, gs in globs if any(match(f, g) for g in gs)]
        if not hits:
            unmapped.append(f)
            continue
        owned[hits[0]].append(f)
        if len(hits) > 1:
            overlapping.append(f"{f} ({', '.join(hits)})")
    return owned, unmapped, overlapping


def validate(m: dict, files: list[str], detail: str, root: Path | None = None) -> tuple[list[str], list[str], list[str]]:
    """Return (errors, warnings, unmapped files)."""
    errors, warnings = [], []
    comps = m["components"]
    if not comps:
        errors.append("no Components (fill the '## Components' table: Component | Purpose | Paths)")
    limit = DETAIL.get(detail, DETAIL["standard"])["max_components"]
    if limit and len(comps) > limit:
        errors.append(f"{len(comps)} Components; detail '{detail}' allows {limit}. Merge some, or use detail 'full'")
    names = [c["name"] for c in comps]
    for n, k in Counter(names).items():
        if k > 1:
            errors.append(f"Component '{n}' appears {k} times")
    for c in comps:
        if not c["name"]:
            errors.append("a Component row has no name")
        planned = c.get("status") == "planned"
        if not c["paths"] and not planned:
            errors.append(f"Component '{c['name']}' has no Paths (mark it `planned` if it isn't built yet)")
        for g in c["paths"]:
            ng = norm_glob(g, root)
            if not planned and not any(match(f, ng) for f in files):
                errors.append(f"Component '{c['name']}': path `{g}` matches no files")
    known = set(names)
    for e in m["edges"]:
        for end in ("from", "to"):
            if e[end] not in known:
                errors.append(f"edge {e['from']} → {e['to']}: unknown Component '{e[end]}'")
    owned, unmapped, overlapping = assign(files, comps, root)
    docs = (".md", ".txt", ".rst", ".pdf", ".docx", ".png", ".jpg", ".svg")
    for c in comps:
        code = [f for f in owned.get(c["name"], []) if not f.lower().endswith(docs)]  # a spec alone isn't a build
        if c.get("status") == "planned" and code:
            warnings.append(f"Component '{c['name']}' is marked planned but already has {len(code)} code files; mark it built")
    if unmapped:
        shown = ", ".join(unmapped[:8]) + (f" … (+{len(unmapped) - 8})" if len(unmapped) > 8 else "")
        warnings.append(f"{len(unmapped)} files belong to no Component: {shown}")
    if overlapping:
        shown = "; ".join(overlapping[:5]) + (f" … (+{len(overlapping) - 5})" if len(overlapping) > 5 else "")
        warnings.append(f"{len(overlapping)} files match more than one Component (first in table order wins): {shown}")
    return errors, warnings, unmapped


def mermaid(m: dict) -> str:
    ids = {c["name"]: f"c{i + 1}" for i, c in enumerate(m["components"])}
    q = lambda s: s.replace('"', "#quot;")
    out = ["flowchart LR"]
    for c in m["components"]:
        label = q(c["name"]) + (f"<br/><small>{q(c['purpose'])}</small>" if c["purpose"] else "")
        out.append(f'  {ids[c["name"]]}["{label}"]')
    for e in m["edges"]:
        if e["from"] in ids and e["to"] in ids:
            lbl = f'|"{q(e["label"])}"|' if e["label"] else ""
            out.append(f"  {ids[e['from']]} -->{lbl} {ids[e['to']]}")
    planned = [ids[c["name"]] for c in m["components"] if c.get("status") == "planned"]
    if planned:
        out.append("  classDef planned stroke-dasharray: 5 5")
        out.append(f"  class {','.join(planned)} planned")
    return "\n".join(out)


def restamp(text: str, **attrs: str) -> str:
    stamp = "<!-- weave:map " + " ".join(f"{k}={v}" for k, v in attrs.items()) + " -->"
    if STAMP_RE.search(text):
        return STAMP_RE.sub(stamp, text, count=1)
    lines = text.splitlines()
    at = next((i + 1 for i, l in enumerate(lines) if l.startswith("# ")), 0)
    lines[at:at] = ["", stamp]
    return "\n".join(lines) + "\n"


INDEX_HEAD = "## Context index"
INDEX_NOTE = ("<!-- generated by loom: it owns the File and State columns and the Component and Feature rows. "
              "Your \"Load when\" notes and any rows you add for your own files are kept. -->")


def replace_edges(text: str, edges: list[dict]) -> str:
    """Rewrite the Edges table (four columns: the Evidence column holds a Cited link's lines, ADR-0017)."""
    rows = ["| From | To | Label | Evidence |", "|---|---|---|---|"] + [
        "| " + " | ".join(e.get(k, "") or "" for k in ("from", "to", "label", "evidence")) + " |" for e in edges]
    lines = text.split("\n")
    h = next((i for i, l in enumerate(lines) if re.match(r"^##\s+Edges\s*$", l)), None)
    if h is None:
        d = next((i for i, l in enumerate(lines) if l.strip() == DIAGRAM_HEAD), len(lines))
        return "\n".join(lines[:d] + ["## Edges", ""] + rows + [""] + lines[d:])
    end_sec = next((i for i in range(h + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    start = next((i for i in range(h + 1, end_sec) if lines[i].strip().startswith("|")), None)
    if start is None:
        return "\n".join(lines[:h + 1] + [""] + rows + lines[h + 1:])
    end = start
    while end < end_sec and lines[end].strip().startswith("|"):
        end += 1
    return "\n".join(lines[:start] + rows + lines[end:])


def with_diagram(text: str, m: dict, index: str | None = None) -> str:
    """Redraw the diagram; replace the Context index when one is given, otherwise keep the one there."""
    block = (f"{DIAGRAM_HEAD}\n\n<!-- generated by `loom draft` from the tables above; edit the tables, not this -->\n\n"
             f"```mermaid\n{mermaid(m)}\n```\n")
    i = text.find(f"\n{DIAGRAM_HEAD}")
    head = text if i < 0 else text[:i]
    j = text.find(f"\n{INDEX_HEAD}")
    old_index = text[j + 1:].rstrip() + "\n" if j >= 0 else ""
    if j >= 0 and j < i:  # an index above the diagram: keep the head without it
        head = text[:j]
    idx = index if index is not None else old_index
    return head.rstrip() + "\n\n" + block + ("\n" + idx if idx else "")


LOOM_STATES = ("links only", "guide", "Feature")


def index_rows(text: str) -> list[dict]:
    """The Context index as written: | File | For | Load when | State |."""
    return [{"file": r[0].strip("` "), "for": r[1] if len(r) > 1 else "", "load_when": r[2] if len(r) > 2 else "",
             "state": r[3] if len(r) > 3 else ""} for r in table(text, INDEX_HEAD[3:]) if r and r[0]]


def index_md(rows: list[dict], old: list[dict]) -> str:
    """Generated rows, keeping each row's Load when note and every row the user added (ADR-0014)."""
    notes = {r["file"]: r["load_when"] for r in old}
    ours = {r["file"] for r in rows}
    cell = lambda s: str(s).replace("|", "/").replace("\n", " ")  # noqa: E731
    out = [INDEX_HEAD, "", INDEX_NOTE, "",
           "Agents: read this table, then open only the files your task names. Never load all of `.orchestrator/`.", "",
           "| File | For | Load when | State |", "|---|---|---|---|"]
    for r in rows:
        out.append(f"| `{r['file']}` | {cell(r['for'])} | {cell(notes.get(r['file']) or r.get('load_when', ''))} | {cell(r['state'])} |")
    for r in old:  # a row loom wrote for a Component or Feature that is gone is dropped; the user's own rows stay
        if r["file"] and r["file"] not in ours and not r["state"].startswith(LOOM_STATES):
            out.append(f"| `{r['file']}` | {cell(r['for'])} | {cell(r['load_when'])} | user-added |")
    return "\n".join(out) + "\n"


def template(repo: str, detail: str) -> str:
    return TEMPLATE.format(repo=repo, detail=detail, diagram_head=DIAGRAM_HEAD,
                           overview="<One paragraph: what this repo is and how a request or command flows through it.>",
                           components="| <Name> | <one-line purpose> | `<path/glob>`, `<path/glob>` | built | <2-5 other names the docs use, comma-separated> |",
                           edges="| <From> | <To> | <optional short label, e.g. HTTP> | |")


# ---------------------------------------------------------------- outline (what the mapping agent reads)

PY_IMPORT = re.compile(r"^\s*(?:from\s+(\.*[\w.]*)\s+import|import\s+([\w.]+))", re.M)
JS_IMPORT = re.compile(r"""(?:from\s*|require\(\s*|import\(\s*|^\s*import\s+)['"]([^'"]+)['"]""", re.M)


def unit_of(path: str, depth: int) -> str:
    parts = PurePosixPath(path).parts[:-1]
    return "/".join(parts[:depth]) or "."


def import_edges(root: Path, files: list[str], depth: int, scan: int) -> Counter:
    """Imports between folders at `depth`, counted."""
    edges: Counter = Counter()
    for f, t in import_pairs(root, files, scan):
        su, tu = unit_of(f, depth), unit_of(t, depth)
        if su != tu:
            edges[(su, tu)] += 1
    return edges


def import_pairs(root: Path, files: list[str], scan: int) -> list[tuple[str, str]]:
    """(importing file, imported file) for imports that resolve inside the repo (Python and JS/TS)."""
    fileset = set(files)
    py_mods: dict[str, str] = {}
    for f in files:
        if f.endswith(".py"):
            mod = f[:-3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[: -len(".__init__")]
            parts = mod.split(".")
            for i in range(len(parts)):  # src/pkg/mod.py is importable as pkg.mod too
                py_mods.setdefault(".".join(parts[i:]), f)
    pairs: list[tuple[str, str]] = []
    scanned = 0
    for f in files:
        if scanned >= scan:
            break
        ext = PurePosixPath(f).suffix
        if ext not in {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}:
            continue
        try:
            p = root / f
            if p.stat().st_size > 200_000:
                continue
            src = p.read_text(errors="ignore")
        except OSError:
            continue
        scanned += 1
        targets = []
        if ext == ".py":
            for a, b in PY_IMPORT.findall(src):
                name = a or b
                if name.startswith("."):
                    base = PurePosixPath(f).parent
                    dots = len(name) - len(name.lstrip("."))
                    for _ in range(dots - 1):
                        base = base.parent
                    rest = name.lstrip(".").replace(".", "/")
                    cand = str(base / rest) if rest else str(base)
                    for c in (cand + ".py", cand + "/__init__.py"):
                        if c in fileset:
                            targets.append(c)
                else:
                    parts = name.split(".")
                    for i in range(len(parts), 0, -1):
                        if (hit := py_mods.get(".".join(parts[:i]))):
                            targets.append(hit)
                            break
        else:
            for spec in JS_IMPORT.findall(src):
                if not spec.startswith("."):
                    continue
                base = (PurePosixPath(f).parent / spec).as_posix()
                norm = []
                for part in base.split("/"):
                    if part == "..":
                        norm and norm.pop()
                    elif part not in ("", "."):
                        norm.append(part)
                base = "/".join(norm)
                for c in [base] + [base + e for e in (".ts", ".tsx", ".js", ".jsx", ".mjs", "/index.ts", "/index.tsx", "/index.js")]:
                    if c in fileset:
                        targets.append(c)
                        break
        pairs += [(f, t) for t in targets]
    return pairs


def outline(root: Path, detail: str) -> str:
    cfg = DETAIL.get(detail, DETAIL["standard"])
    files = [f for f in repo_files(root) if not (set(PurePosixPath(f).parts) & SKIP_PARTS)]
    kids = ws.children(root)
    depth, cap = cfg["depth"] + (1 if kids else 0), cfg["lines"]  # a child's folder is one more level
    lines = [f"# Outline of {root.name} ({len(files)} files, detail {detail}, folders to depth {depth})", ""]
    if kids:
        lines.append("## Repos (a workspace: the hub plus child repos; every path below is hub-relative)")
        own = sum(1 for f in files if ws.repo_for(root, f, kids).is_hub)
        lines.append(f"  hub  (this folder)  {own} files")
        for k in kids:
            n = sum(1 for f in files if f.startswith(k.prefix))
            rules = [x for x in ("CLAUDE.md", "AGENTS.md") if (k.path / x).exists()]
            lines.append(f"  {k.name}  {k.prefix}  {n} files" + (f"  (own rules: {', '.join(rules)})" if rules else ""))
        lines.append("")
    # folders with file counts and dominant extensions
    counts: dict[str, Counter] = defaultdict(Counter)
    for f in files:
        parts = PurePosixPath(f).parts
        for d in range(1, min(depth, len(parts) - 1) + 1):
            counts["/".join(parts[:d])][PurePosixPath(f).suffix or "(none)"] += 1
    lines.append("## Folders (files, top extensions)")
    for d in sorted(counts, key=lambda p: p.split("/")):
        c = counts[d]
        indent = "  " * (d.count("/"))
        exts = ", ".join(f"{e}×{n}" for e, n in c.most_common(3))
        lines.append(f"{indent}{d.split('/')[-1]}/  {sum(c.values())}  ({exts})")
    top_files = [f for f in files if "/" not in f]
    if top_files:
        lines += ["", "## Top-level files", "  " + ", ".join(top_files)]
    notable = [f for f in files if NOTABLE.search(f) and f.count("/") < depth + 1]
    if notable:
        lines += ["", "## Entry points and manifests (read these first)"] + [f"  {f}" for f in notable[:80]]
    edges = import_edges(root, files, min(depth, 2), cfg["scan"])
    if edges:
        lines += ["", "## Imports between folders (from → to, count)"]
        lines += [f"  {a} → {b}  {n}" for (a, b), n in edges.most_common(80)]
    if len(lines) > cap:
        extra = len(lines) - cap
        lines = lines[:cap] + [f"… {extra} more lines cut (detail {detail}); use --detail full for more"]
    return "\n".join(lines)


# ---------------------------------------------------------------- drift

def drift(root: Path, m: dict, files: list[str]) -> dict:
    """Cheap check (git only, no model) of whether the Weave map has fallen behind the code."""
    commit = m.get("commit")
    if not commit:
        return {"stale": True, "reason": "never stamped by `loom draft`", "new_unmapped": [], "dirs_added": [], "dirs_removed": []}
    if not ws.commit_ok(root, commit):
        return {"stale": True, "reason": f"drawn at {commit}, which is no longer in history",
                "new_unmapped": [], "dirs_added": [], "dirs_removed": []}
    added = ws.changed(root, commit, added=True)
    untracked = ws.untracked(root)
    drawn = None
    if m.get("drawn"):
        with contextlib.suppress(ValueError):
            drawn = dt.datetime.strptime(m["drawn"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()

    def appeared_later(f: str) -> bool:  # untracked files already there when the Weave map was drawn were accepted then
        with contextlib.suppress(OSError):
            return drawn is None or (root / f).stat().st_mtime > drawn + 1  # stamp has 1s resolution
        return False

    fresh = {f for f in added + [u for u in untracked if appeared_later(u)] if not f.startswith(".orchestrator/")}
    _, unmapped, _ = assign(sorted(fresh & set(files)), m["components"], root)
    top = lambda f: ws.top_dir(root, f)  # a repo's top-level folder (hub-relative in a workspace)
    then = set(ws.tree(root, commit, dirs_only=True))
    now_dirs = {d for f in files if (d := top(f))}
    _, all_unmapped, _ = assign(files, m["components"], root)
    loose = {d for f in all_unmapped if (d := top(f))}
    referenced = {top(norm_glob(g) + "/_") for c in m["components"] for g in c["paths"]}
    loose &= {d for f in fresh if (d := top(f))}
    dirs_added = sorted((now_dirs - then - {".orchestrator"}) & loose)  # only folders the Weave map doesn't cover
    dirs_removed = sorted((then - now_dirs - {".orchestrator"}) & referenced)  # only folders the Weave map points at
    reasons = []
    if unmapped:
        reasons.append(f"{len(unmapped)} new files unmapped")
    if dirs_added:
        reasons.append("new folders " + ", ".join(dirs_added))
    if dirs_removed:
        reasons.append("removed folders " + ", ".join(dirs_removed))
    return {"stale": bool(reasons), "reason": "; ".join(reasons), "new_unmapped": unmapped,
            "dirs_added": dirs_added, "dirs_removed": dirs_removed}
