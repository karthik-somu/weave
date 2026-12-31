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

import nodes as nd
import textio as T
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

| Component | Type | Purpose | Paths | Status | Also called |
|---|---|---|---|---|---|
{components}

## Edges

| From | To | Label | Evidence |
|---|---|---|---|
{edges}

{deployment}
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

def table(text: str, heading: str, header: list[str] | None = None) -> list[list[str]]:
    """The rows under a `## heading` table. Pass a list as `header` to get the header row's cells too."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$", text, re.M | re.I)
    if not m:
        return []
    rows, started, last = [], False, None
    for line in text[m.end():].splitlines():
        if line.startswith("## "):
            break
        if SEP_RE.match(line):
            if not started and last is not None and header is not None:
                header[:] = last
            started = True
            continue
        if r := ROW_RE.match(line):
            cells = [c.strip() for c in r.group(1).split("|")]
            if started:
                rows.append(cells)
            else:
                last = cells
    return rows


# ---------------------------------------------------------------- Types (ADR-0020)

TYPES = ("code", "infra", "data", "doc")   # what a Ticket's work can be
COMP_TYPES = TYPES + ("area",)             # a Component can also be an Area (ADR-0028)
COMP_COLUMNS = ("component", "type", "purpose", "paths", "status", "also called")
OLD_COLUMNS = ("component", "purpose", "paths", "status", "also called")  # maps from before v0.16: no Type
INFRA_RE = re.compile(
    r"(^|/)(Dockerfile[^/]*|[^/]*\.dockerfile|(docker-)?compose[^/]*\.ya?ml|[^/]*\.tf|[^/]*\.tfvars|[^/]*\.hcl|"
    r"\.terraform\.lock\.hcl|Chart\.ya?ml|values[^/]*\.ya?ml|kustomization\.ya?ml|Jenkinsfile|Procfile|"
    r"\.gitlab-ci\.yml|azure-pipelines\.yml|bitbucket-pipelines\.yml|fly\.toml|render\.yaml|netlify\.toml|vercel\.json|"
    r"app\.yaml|serverless\.ya?ml|template\.ya?ml|samconfig\.toml|cdk\.json|Pulumi[^/]*\.ya?ml|ansible\.cfg|"
    r"playbook[^/]*\.ya?ml|nginx[^/]*\.conf)$"
    r"|(^|/)(\.github/workflows|\.circleci|\.buildkite)/"
    r"|(^|/)(k8s|kubernetes|helm|charts|manifests|deploy|deployment|infra|terraform|ansible)/.*\.(ya?ml|tpl|json|j2)$", re.I)
DATA_RE = re.compile(
    r"(^|/)(migrations?|migrate|alembic|flyway|liquibase|seeds?)/|\.sql$|\.prisma$|(^|/)schema\.(rb|graphql|gql)$"
    r"|(^|/)(db|database)/schema[^/]*$|\.dbml$", re.I)
DOC_RE = re.compile(r"\.(md|mdx|markdown|rst|adoc|txt|pdf|docx?|odt|pptx?|key)$|(^|/)(LICEN[CS]E|NOTICE|AUTHORS)[^/]*$", re.I)
NEUTRAL_RE = re.compile(r"\.(png|jpe?g|gif|svg|ico|webp|lock|sum)$|(^|/)\.(gitignore|gitattributes|editorconfig)$"
                        r"|(^|/)\.env(\.[^/]*)?$", re.I)


def type_of_file(path: str) -> str | None:
    """The Type one file points to, or None for files that say nothing (images, lockfiles, dotfiles)."""
    if INFRA_RE.search(path):
        return "infra"
    if DATA_RE.search(path):
        return "data"
    if DOC_RE.search(path):
        return "doc"
    if NEUTRAL_RE.search(path):
        return None
    return "code"


def suggest_type(files: list[str]) -> tuple[str, Counter]:
    """The Type most of a Component's files belong to. Documents count only when there is nothing else,
    and code wins a tie, so a code folder that also holds a Dockerfile stays `code`."""
    n = Counter(t for f in files if (t := type_of_file(f)))
    built = {k: n[k] for k in ("code", "infra", "data") if n[k]}
    if not built:
        return ("doc" if n["doc"] else "code"), n
    return max(("code", "infra", "data"), key=lambda k: (built.get(k, 0), k == "code")), n


def type_problems(c: dict, files: list[str]) -> str | None:
    """A warning when a written Type clearly disagrees with the files: none of them is of that Type
    (for doc: most of them are something else)."""
    if not c.get("type_written") or not files:
        return None
    if c["type"] == "area":
        return None if any(f.endswith("/INDEX.md") for f in files) else \
            f"Component '{c['name']}' is Type area, but its folder has no INDEX.md (`weave map draw --areas <folder>` proposes one)"
    want = c["type"]
    guess, n = suggest_type(files)
    if guess == want or not sum(n.values()):
        return None
    if want == "doc" and n["code"] + n["infra"] + n["data"] <= n["doc"]:
        return None  # mostly documents: a stray script or page doesn't make it code
    if n[want] and want != "doc":
        return None
    kinds = ", ".join(f"{k} {n[k]}" for k in TYPES if n[k])
    return f"Component '{c['name']}' is Type {want}, but its files look {guess} ({kinds})"


def has_type_column(text: str) -> bool:
    head: list[str] = []
    table(text, "Components", head)
    return "type" in [h.strip("`* ").lower() for h in head]


def parse_type(cell: str) -> str:
    return cell.strip("`* ").lower()


def parse(text: str) -> dict:
    stamp = STAMP_RE.search(text)
    attrs = dict(ATTR_RE.findall(stamp.group("attrs"))) if stamp else {}
    comps = []
    head: list[str] = []
    rows = table(text, "Components", head)
    names = [h.strip("`* ").lower() for h in head]
    cols = names if "component" in names and "type" in names else OLD_COLUMNS  # old 5-column maps read as all code
    at = {k: cols.index(k) for k in COMP_COLUMNS if k in cols}
    for row in rows:
        row += [""] * (len(cols) - len(row))
        cell = lambda k: row[at[k]] if k in at and at[k] < len(row) else ""  # noqa: E731
        name, purpose, paths = cell("component").strip("`* "), cell("purpose"), cell("paths")
        status = "planned" if cell("status").strip("`* ").lower().startswith("plan") else "built"
        globs = re.findall(r"`([^`]+)`", paths) or paths.split(",")
        globs = [g.strip() for g in globs if g.strip()]
        aliases = [x.strip(" `*") for x in cell("also called").split(",") if x.strip(" `*") and not x.strip().startswith("<")]
        typ = parse_type(cell("type"))
        if typ.startswith("<"):
            typ = ""
        comps.append({"name": name, "type": typ or "code", "type_written": bool(typ), "purpose": purpose,
                      "paths": globs, "status": status, "aliases": aliases})
    edges = []
    for row in table(text, "Edges"):
        row += [""] * (4 - len(row))
        if row[0] or row[1]:
            edges.append({"from": row[0].strip("`* "), "to": row[1].strip("`* "), "label": row[2], "evidence": row[3]})
    commit = attrs.get("commit")
    nodes, runs, has = nd.parse_tables(text, table)  # ADR-0020 Stage B: where Components run
    return {"components": comps, "edges": edges, "nodes": nodes, "runs_on": runs, "has_deployment": has,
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


def owners(m: dict, files: list[str], root: Path | None = None) -> dict[str, str]:
    """file → the Component that owns it."""
    return {f: c for c, fs in assign(files, m["components"], root)[0].items() for f in fs}


def validate(m: dict, files: list[str], detail: str, root: Path | None = None,
             services: set[str] | frozenset[str] = frozenset()) -> tuple[list[str], list[str], list[str]]:
    """Return (errors, warnings, unmapped files). `services` names the Outside services loom knows (services.json
    plus the repo's own): an Edge may end at one with no Component row, as long as its other end is a Component."""
    errors, warnings = [], []
    comps = m["components"]
    if not comps:
        errors.append("no Components (fill the '## Components' table: Component | Purpose | Paths)")
    limit = DETAIL.get(detail, DETAIL["standard"])["max_components"]
    if limit and (n := sum(c.get("type") != "area" for c in comps)) > limit:   # Areas are declared, not chosen here
        errors.append(f"{n} Components; detail '{detail}' allows {limit}. Merge some, or use detail 'full'")
    names = [c["name"] for c in comps]
    for n, k in Counter(names).items():
        if k > 1:
            errors.append(f"Component '{n}' appears {k} times")
    for c in comps:
        if not c["name"]:
            errors.append("a Component row has no name")
        planned = c.get("status") == "planned"
        if c.get("type", "code") not in COMP_TYPES:
            errors.append(f"Component '{c['name']}': unknown Type '{c['type']}' (use one of: {', '.join(COMP_TYPES)})")
        if not c["paths"] and not planned:
            errors.append(f"Component '{c['name']}' has no Paths (mark it `planned` if it isn't built yet)")
        for g in c["paths"]:
            ng = norm_glob(g, root)
            if not planned and not any(match(f, ng) for f in files):
                errors.append(f"Component '{c['name']}': path `{g}` matches no files")
    known = set(names)
    outside = set(services) - known  # a Component of the same name wins
    for e in m["edges"]:
        bad = [e[end] for end in ("from", "to") if e[end] not in known and e[end] not in outside]
        for n in bad:
            near = next((x for x in sorted(known | outside) if x.lower() == n.lower()), None)
            errors.append(f"edge {e['from']} → {e['to']}: unknown Component or Outside service '{n}'"
                          + (f"; did you mean '{near}'?" if near else ""))
        if not bad and e["from"] not in known and e["to"] not in known:
            errors.append(f"edge {e['from']} → {e['to']}: neither end is a Component (an Edge to an Outside service "
                          "starts or ends at one of this repo's Components)")
    e2, w2 = nd.validate(m.get("nodes", []), m.get("runs_on", []), known)
    errors += e2
    warnings += w2
    owned, unmapped, overlapping = assign(files, comps, root)
    docs = (".md", ".txt", ".rst", ".pdf", ".docx", ".png", ".jpg", ".svg")
    for c in comps:
        code = [f for f in owned.get(c["name"], []) if not f.lower().endswith(docs)]  # a spec alone isn't a build
        if c.get("status") == "planned" and code:
            warnings.append(f"Component '{c['name']}' is marked planned but already has {len(code)} code files; mark it built")
        if c.get("type", "code") in COMP_TYPES and (w := type_problems(c, owned.get(c["name"], []))):
            warnings.append(w)
    if unmapped:
        shown = ", ".join(unmapped[:8]) + (f" … (+{len(unmapped) - 8})" if len(unmapped) > 8 else "")
        warnings.append(f"{len(unmapped)} files belong to no Component: {shown}")
    if overlapping:
        shown = "; ".join(overlapping[:5]) + (f" … (+{len(overlapping) - 5})" if len(overlapping) > 5 else "")
        warnings.append(f"{len(overlapping)} files match more than one Component (first in table order wins): {shown}")
    return errors, warnings, unmapped


MERMAID_SHAPE = {"code": ('["', '"]'), "infra": ('[["', '"]]'), "data": ('[("', '")]'), "doc": ('[/"', '"/]'),
                 "area": ('[/"', '"\\]')}


def frames(m: dict, root: Path | None = None) -> list[dict]:
    """One frame per repo, holding its Components (ADR-0020). A Component lives where its first path is;
    in a hub each child repo gets its own frame, and the hub's frame holds the rest."""
    comps = m["components"]
    if root is None or not ws.is_workspace(root):
        return [{"name": root.name if root is not None else "this repo", "components": [c["name"] for c in comps]}]
    kids = ws.children(root)
    by: dict[str, list[str]] = {}
    for c in comps:
        r = ws.repo_for(root, strip_dot_slash(c["paths"][0]), kids) if c["paths"] else ws.hub(root)
        by.setdefault(r.name, []).append(c["name"])
    order = [ws.hub(root).name] + [k.name for k in kids]
    label = {ws.hub(root).name: f"{root.name} (hub)", **{k.name: k.name for k in kids}}
    return [{"name": label[n], "components": by[n]} for n in order if by.get(n)]


def mermaid(m: dict, framed: list[dict] | None = None) -> str:
    ids = {c["name"]: f"c{i + 1}" for i, c in enumerate(m["components"])}
    q = lambda s: s.replace('"', "#quot;")
    out = ["flowchart LR"]
    framed = framed if framed is not None else frames(m)
    by = {c["name"]: c for c in m["components"]}
    for i, fr in enumerate(framed):
        out.append(f'  subgraph r{i + 1}["{q(fr["name"])}"]')
        for n in fr["components"]:
            c = by[n]
            typ = c.get("type", "code") if c.get("type", "code") in COMP_TYPES else "code"
            a, b = MERMAID_SHAPE[typ]
            label = q(c["name"]) + f"<br/><small><i>{typ}</i></small>" + (f"<br/><small>{q(c['purpose'])}</small>" if c["purpose"] else "")
            out.append(f'    {ids[c["name"]]}{a}{label}{b}')
        out.append("  end")
        out.append(f"  style r{i + 1} fill:none,stroke-dasharray:3 3")
    # an Edge to an Outside service (validated against services.json): a hexagon outside every repo frame
    sids: dict[str, str] = {}
    for e in m["edges"]:
        for end in ("from", "to"):
            n = e[end]
            if n and n not in ids and n not in sids and (e["from"] in ids or e["to"] in ids):
                sids[n] = f"s{len(sids) + 1}"
                out.append(f'  {sids[n]}{{{{"{q(n)}"}}}}')
    if sids:
        out += ["  classDef outside stroke:#2f8f9a", f"  class {','.join(sids.values())} outside"]
    at = ids | sids
    for e in m["edges"]:
        if e["from"] in at and e["to"] in at:
            lbl = f'|"{q(e["label"])}"|' if e["label"] else ""
            out.append(f"  {at[e['from']]} -->{lbl} {at[e['to']]}")
    drawn = {(e["from"], e["to"]) for e in m["edges"]}
    for e in m.get("tag_edges", []):   # an Edge row for the same pair already has words
        if e["from"] in ids and e["to"] in ids and (e["from"], e["to"]) not in drawn:
            out.append(f'  {ids[e["from"]]} -.->|"{q(e["label"])}"| {ids[e["to"]]}')
    planned = [ids[c["name"]] for c in m["components"] if c.get("status") == "planned"]
    if planned:
        out.append("  classDef planned stroke-dasharray: 5 5")
        out.append(f"  class {','.join(planned)} planned")
    return "\n".join(out)


GENERIC_LABELS = ("calls", "uses", "reports to", "runs on")


def generic_labels(m: dict) -> list[dict]:
    """Edges whose label is one generic verb (or empty): the mapper proposes words saying what information moves.
    loom never rewrites a label itself; the Edges table doesn't say who wrote it (ADR-0020)."""
    return [e for e in m["edges"] if e.get("label", "").strip("`* ").lower() in GENERIC_LABELS + ("",)]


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


def with_diagram(text: str, m: dict, index: str | None = None, root: Path | None = None) -> str:
    """Redraw the diagram; replace the Context index when one is given, otherwise keep the one there."""
    if root is not None and any(c.get("type") == "area" for c in m["components"]):
        import areas  # sibling module
        m = dict(m, tag_edges=areas.edges(areas.load(root), owners(m, repo_files(root), root)))
    block = (f"{DIAGRAM_HEAD}\n\n<!-- generated by `weave map draw` from the tables above; edit the tables, not this -->\n\n"
             f"```mermaid\n{mermaid(m, frames(m, root) if root is not None else None)}\n```\n")
    i = text.find(f"\n{DIAGRAM_HEAD}")
    head = text if i < 0 else text[:i]
    j = text.find(f"\n{INDEX_HEAD}")
    old_index = text[j + 1:].rstrip() + "\n" if j >= 0 else ""
    if j >= 0 and j < i:  # an index above the diagram: keep the head without it
        head = text[:j]
    idx = index if index is not None else old_index
    return head.rstrip() + "\n\n" + block + ("\n" + idx if idx else "")


LOOM_STATES = ("links only", "guide", "Feature", "Area index")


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
    return TEMPLATE.format(repo=repo, detail=detail, diagram_head=DIAGRAM_HEAD, deployment=nd.template_tables(),
                           overview="<One paragraph: what this repo is and how a request or command flows through it.>",
                           components="| <Name> | <code, infra, data or doc> | <one-line purpose> | `<path/glob>`, `<path/glob>` | built | <2-5 other names the docs use, comma-separated> |",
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
            src = T.read(p, "ignore")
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
        lines.append("## Repos (a group of repos: this folder plus child repos; every path below is relative to this folder)")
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
        return {"stale": True, "reason": "never stamped by `weave map draw`", "new_unmapped": [], "dirs_added": [], "dirs_removed": []}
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

    import areas  # sibling module
    fresh = {f for f in added + [u for u in untracked if appeared_later(u)]
             if not f.startswith(".orchestrator/") and not areas.wrote(root, f)}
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
