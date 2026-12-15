"""unravel: explains how a repo is built (ADR 0008). Describes, never judges; writes only in .orchestrator/.

- **glance** (free): facts loom extracts per Component (files, parts, symbols, dependencies, entry
  points, tests, git history, AI-assisted share). Cached in .orchestrator/unravel/facts.json (derived).
- **Component guides** (.orchestrator/unravel/<slug>.md) and **Flows** (.orchestrator/unravel/flows/<slug>.md)
  are written by a model from those facts; loom validates them, stamps them, draws their diagrams and
  names the files that changed since.
"""
from __future__ import annotations

import ast
import contextlib
import datetime as dt
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

import draft
import workspace

DEFAULT_AI_PATTERNS = [
    r"(?im)^co-authored-by:.*\b(claude|anthropic|codex|openai|chatgpt|copilot|cursor|gemini|devin|aider|windsurf)\b",
    r"(?i)^weave: integrate ",
]
DOC_EXT = (".md", ".txt", ".rst", ".adoc", ".pdf", ".json", ".yaml", ".yml", ".csv", ".png", ".jpg", ".svg")


def is_test(path: str) -> bool:
    return not path.lower().endswith(DOC_EXT) and bool(TEST_RE.search(path) or TEST_CASED_RE.search(path))


TEST_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|[._-](test|spec)\.[a-z]+$", re.I)
# Case-sensitive: `FooTest.kt` and Gradle or Kotlin Multiplatform test source sets (`src/jvmTest/`),
# but not `Latest.kt` or a `latest/` folder
TEST_CASED_RE = re.compile(r"(^|/)src/[a-z][A-Za-z]*Test/|(^|/|[a-z0-9])Tests?\.[A-Za-z]+$")
ENTRY_MARKERS = (re.compile(r"""^if __name__ == ['"]__main__['"]""", re.M), re.compile(r"^\s*(?:suspend\s+)?fun main\(", re.M),
                 re.compile(r"^func main\(\)", re.M), re.compile(r"public static void main\("),
                 re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn main\(", re.M), re.compile(r"@main\b"))
SYMBOL_RES = {
    (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"): re.compile(
        r"^\s*export\s+(?:default\s+)?(?:async\s+)?(function\*?|class|interface|type|enum|const)\s+([A-Za-z_$][\w$]*)", re.M),
    (".kt", ".kts"): re.compile(
        r"^\s*(?:(?:public|private|internal|protected|data|sealed|abstract|open|inline|value|enum|annotation|suspend|"
        r"override|expect|actual|fun)\s+)*(class|interface|object|fun|typealias)\s+(?:<[^>]*>\s*)?([A-Za-z_][\w]*)", re.M),
    (".java", ".cs"): re.compile(
        r"^\s*(?:(?:public|private|protected|static|final|abstract|sealed|partial|internal)\s+)*"
        r"(class|interface|enum|record|struct)\s+(\w+)", re.M),
    (".go",): re.compile(r"^(func)\s+(?:\([^)]*\)\s*)?(\w+)|^(type)\s+(\w+)\s+(?:struct|interface)", re.M),
    (".rs",): re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(fn|struct|enum|trait)\s+(\w+)", re.M),
    (".swift",): re.compile(
        r"^\s*(?:(?:public|private|internal|fileprivate|open|final)\s+)*(class|struct|enum|protocol|actor|func)\s+(\w+)", re.M),
}
CAPS = {"standard": {"files": 400, "symbols": 120, "lines": 400}, "full": {"files": 2000, "symbols": 600, "lines": 1500}}


# ---------------------------------------------------------------- facts (free)

def lines_of(root: Path, f: str) -> int:
    with contextlib.suppress(OSError):
        p = root / f
        if p.stat().st_size > 2_000_000:
            return 0
        return p.read_bytes().count(b"\n")
    return 0


def symbols(root: Path, f: str) -> list[tuple[str, str, int]]:
    """(kind, name, line) for top-level declarations. Python via ast, others via regex."""
    p = root / f
    with contextlib.suppress(OSError):
        if p.stat().st_size > 400_000:
            return []
    try:
        src = p.read_text(errors="ignore")
    except OSError:
        return []
    ext = PurePosixPath(f).suffix
    if ext == ".py":
        try:
            tree = ast.parse(src)
        except (SyntaxError, ValueError):
            return []
        out = []
        for n in tree.body:
            if isinstance(n, ast.ClassDef):
                out.append(("class", n.name, n.lineno))
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append(("def", n.name, n.lineno))
        return out
    for exts, rx in SYMBOL_RES.items():
        if ext in exts:
            out = []
            for m in rx.finditer(src):
                g = [x for x in m.groups() if x]
                if len(g) >= 2:
                    out.append((g[0], g[1], src.count("\n", 0, m.start()) + 1))
            return out
    return []


def git_history(root: Path, limit: int = 5000) -> list[dict]:
    """Every recent commit with its author, date, whether it is marked AI-assisted, and lines added per file."""
    commits = []
    roots = workspace.git_roots(root)
    for cwd, prefix in roots:  # each child's history too, its paths prefixed, in a workspace
        out = subprocess.run(["git", "log", f"-n{limit}", "--numstat", "--format=%x1e%H%x1f%an%x1f%aI%x1f%s%x1f%b%x1d"],
                             cwd=cwd, capture_output=True, text=True).stdout
        for chunk in out.split("\x1e")[1:]:
            head, _, stat = chunk.partition("\x1d")
            parts = head.split("\x1f")
            if len(parts) < 5:
                continue
            added = {}
            for line in stat.strip().splitlines():
                bits = line.split("\t")
                if len(bits) == 3 and bits[0].isdigit():
                    added[prefix + bits[2]] = int(bits[0])
            commits.append({"sha": parts[0][:7], "author": parts[1], "date": parts[2][:10], "iso": parts[2],
                            "subject": parts[3], "body": parts[4], "added": added})
    if len(roots) > 1:
        commits.sort(key=lambda c: c["iso"], reverse=True)
    return commits


def is_ai(commit: dict, patterns: list[str]) -> bool:
    text = commit["subject"] + "\n" + commit["body"]
    return any(re.search(p, text) for p in patterns)


def base_of(files: list[str]) -> str:
    if not files:
        return ""
    parts = [PurePosixPath(f).parts[:-1] for f in files]
    common = []
    for segs in zip(*parts):
        if len(set(segs)) == 1:
            common.append(segs[0])
        else:
            break
    return "/".join(common)


def component_facts(root: Path, comp: dict, files: list[str], all_files: list[str], history: list[dict],
                    ai_patterns: list[str], test_globs: list[str], detail: str = "standard") -> dict:
    cap = CAPS.get(detail, CAPS["standard"])
    fl = [(f, lines_of(root, f)) for f in files]
    base = base_of(files)
    depth = len(PurePosixPath(base).parts) if base else 0
    parts: dict[str, list] = defaultdict(lambda: [0, 0])
    for f, n in fl:
        segs = PurePosixPath(f).parts
        key = segs[depth] if len(segs) > depth + 1 else "(top level)"
        parts[key][0] += 1
        parts[key][1] += n
    syms = []
    for f, _ in fl[: cap["files"]]:
        syms += [{"kind": k, "name": n, "file": f, "line": ln} for k, n, ln in symbols(root, f)]
    entries = []
    for f, _ in fl:
        if draft.NOTABLE.search(f) and not f.lower().endswith(".md"):
            entries.append(f)
            continue
        if PurePosixPath(f).suffix in {".py", ".kt", ".go", ".java", ".rs", ".swift"}:
            with contextlib.suppress(OSError):
                src = (root / f).read_text(errors="ignore")[:200_000]
                if any(rx.search(src) for rx in ENTRY_MARKERS):
                    entries.append(f)
    # tests: inside the Component, or elsewhere and named after one of its files
    stems = {PurePosixPath(f).stem.lower() for f in files if len(PurePosixPath(f).stem) >= 4}
    inside = [f for f in files if is_test(f)]
    outside = [f for f in all_files if f not in files and is_test(f)
               and any(s in PurePosixPath(f).stem.lower() for s in stems)]
    # dependencies: imports that don't resolve inside the repo
    deps: Counter = Counter()
    local = {seg for a in all_files if a.endswith(".py") for seg in PurePosixPath(a[:-3]).parts}  # repo's own modules
    edges = draft.import_edges(root, files, depth + 1, 4000) if base or files else Counter()
    for f, _ in fl[: cap["files"]]:
        ext = PurePosixPath(f).suffix
        with contextlib.suppress(OSError):
            src = (root / f).read_text(errors="ignore")[:100_000]
            if ext == ".py":
                for m in re.finditer(r"^\s*(?:from\s+([\w]+)[\w.]*\s+import|import\s+([\w]+))", src, re.M):
                    name = m.group(1) or m.group(2)
                    if name not in sys.stdlib_module_names and name not in local:
                        deps[name] += 1
            elif ext in {".ts", ".tsx", ".js", ".jsx", ".mjs"}:
                for spec in re.findall(r"""(?:from\s*|require\(\s*)['"]([^'".][^'"]*)['"]""", src):
                    deps["/".join(spec.split("/")[:2]) if spec.startswith("@") else spec.split("/")[0]] += 1
            elif ext in {".kt", ".java"}:
                own = re.search(r"^package\s+([\w]+\.[\w]+)", src, re.M)
                for imp in re.findall(r"^import\s+([\w.]+)", src, re.M):
                    root_pkg = ".".join(imp.split(".")[:2])
                    if not own or root_pkg != own.group(1):
                        deps[root_pkg] += 1
            elif ext == ".go":
                for imp in re.findall(r'"([\w.-]+\.[\w.-]+/[^"]+)"', src):
                    deps["/".join(imp.split("/")[:3])] += 1
    # git: per-file lines added, by commit; AI-assisted only when a commit says so
    fileset = set(files)
    total = ai = 0
    authors: Counter = Counter()
    dates = []
    n_commits = n_ai = 0
    for c in history:
        touched = {f: n for f, n in c["added"].items() if f in fileset}
        if not touched:
            continue
        n_commits += 1
        added = sum(touched.values())
        total += added
        authors[c["author"]] += 1
        dates.append(c["date"])
        if is_ai(c, ai_patterns):
            ai += added
            n_ai += 1
    return {
        "name": comp["name"], "status": comp.get("status", "built"), "base": base,
        "files": len(fl), "lines": sum(n for _, n in fl),
        "parts": sorted(({"part": k, "files": v[0], "lines": v[1]} for k, v in parts.items()), key=lambda p: -p["lines"]),
        "part_edges": [{"from": a.split("/")[-1], "to": b.split("/")[-1], "count": n} for (a, b), n in edges.most_common(30)],
        "largest": [{"file": f, "lines": n} for f, n in sorted(fl, key=lambda x: -x[1])[:10]],
        "symbols": syms[: cap["symbols"]], "symbol_count": len(syms),
        "entries": entries[:20], "tests_inside": inside[:40], "tests_elsewhere": outside[:40],
        "deps": [{"name": n, "uses": k} for n, k in deps.most_common(20)],
        "git": {"commits": n_commits, "first": min(dates) if dates else None, "last": max(dates) if dates else None,
                "authors": [{"name": a, "commits": k} for a, k in authors.most_common(3)],
                "lines_added": total, "ai_lines": ai, "ai_commits": n_ai,
                "ai_share": round(ai / total, 3) if total else None},
    }


def facts_text(f: dict, detail: str = "standard") -> str:
    """The facts as the terse text a model reads before writing a guide."""
    cap = CAPS.get(detail, CAPS["standard"])["lines"]
    g = f["git"]
    out = [f"# Facts: {f['name']} ({f['status']}) · {f['files']} files, {f['lines']} lines · base {f['base'] or '.'}"]
    out.append("## Parts (files, lines)")
    out += [f"  {p['part']}  {p['files']}  {p['lines']}" for p in f["parts"]]
    if f["part_edges"]:
        out.append("## Imports between parts")
        out += [f"  {e['from']} → {e['to']}  {e['count']}" for e in f["part_edges"]]
    out.append("## Largest files")
    out += [f"  {x['file']}  {x['lines']}" for x in f["largest"]]
    if f["entries"]:
        out.append("## Entry points\n  " + ", ".join(f["entries"]))
    out.append(f"## Declarations ({f['symbol_count']}; first {len(f['symbols'])})")
    out += [f"  {s['kind']} {s['name']}  {s['file']}:{s['line']}" for s in f["symbols"]]
    if f["deps"]:
        out.append("## External dependencies\n  " + ", ".join(f"{d['name']}×{d['uses']}" for d in f["deps"]))
    out.append(f"## Tests\n  inside: {len(f['tests_inside'])} · elsewhere: {', '.join(f['tests_elsewhere'][:10]) or 'none'}")
    share = "n/a" if g["ai_share"] is None else f"{round(100 * g['ai_share'])}% of added lines ({g['ai_commits']} commits)"
    out.append(f"## History\n  {g['commits']} commits, {g['first']} → {g['last']} · top authors: "
               + ", ".join(f"{a['name']} ({a['commits']})" for a in g["authors"]) + f"\n  AI-assisted (marked in commits): {share}")
    if len(out) > cap:
        out = out[:cap] + [f"… cut at {cap} lines (detail {detail})"]
    return "\n".join(out)


def glance_line(f: dict) -> str:
    g = f["git"]
    share = "" if g["ai_share"] is None else f" · {round(100 * g['ai_share'])}% marked AI-assisted"
    return (f"{f['name']}: {f['files']} files, {f['lines']} lines, {len(f['parts'])} parts, {f['symbol_count']} declarations, "
            f"{len(f['tests_inside']) + len(f['tests_elsewhere'])} test files · {g['commits']} commits, last {g['last'] or '—'}{share}")


# ---------------------------------------------------------------- cost estimates (arithmetic only)

# Calibrated on trials (v0.5.0): a 957-line Component guide cost 82k tokens, a 22-step Flow 89k.
AGENT_OVERHEAD = 55_000  # a sub-agent's fixed context: system prompt, tools, instructions, facts
TOKENS_PER_LINE = 25     # reading code, including the context that grows as it reads
FLOW_TOKENS = 90_000


def estimate(level: str, facts: list[dict], flows: int = 0) -> int:
    if level == "glance":
        return 0
    total = 0
    for f in facts:
        variable = min(f["lines"], 4000) * TOKENS_PER_LINE
        total += AGENT_OVERHEAD + (variable if level == "guide" else 2 * variable + 25_000)
    return total + flows * FLOW_TOKENS


# ---------------------------------------------------------------- guides and flows

def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "x"


STAMP_RE = re.compile(r"<!--\s*weave:(?P<kind>guide|flow)\b(?P<attrs>[^>]*)-->")
CITE_RE = re.compile(r"`([\w./@+-]+\.[\w]+)(?::(\d+))?`")

GUIDE_TEMPLATE = """\
# Component guide: {name}

<!-- weave:guide commit=none level={level} -->

## Purpose

<One paragraph: what this Component does for the rest of the repo, in the code's own terms.>

## Inside

| Part | Purpose | Files |
|---|---|---|
| <part> | <one line> | `<path or glob>` |

## Internal edges

| From | To | Label |
|---|---|---|
| <part> | <part> | <optional: calls, events, SQL> |

## How a call moves through it

1. <step> (`<file>:<line>`)

## Key types and functions

| Name | Where | Role |
|---|---|---|
| <name> | `<file>:<line>` | <one line> |

## Talks to

| Component | Direction | Mechanism |
|---|---|---|
| <Weave map Component> | in / out | <how> |

## Tests

- <what the tests cover, as facts>
{detail_section}"""

DETAIL_SECTION = """
## Key files

| File | What it holds |
|---|---|
| `<file>` | <one line> |
"""

FLOW_TEMPLATE = """\
# Flow: {title}

<!-- weave:flow commit=none component={component} -->

## Trigger

<What starts this journey: a user action, a schedule, a request.>

## Steps

| # | Component | What happens | Where |
|---|---|---|---|
| 1 | <Weave map Component, or User / External> | <one line> | `<file>:<line>` |

## Data

- <what is passed between steps>
"""


def sections(text: str) -> dict[str, str]:
    out, cur, buf = {}, None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur, buf = line[3:].strip().lower(), []
        elif cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def stamp_of(text: str) -> dict:
    m = STAMP_RE.search(text)
    return dict(re.findall(r"(\w+)=(\S+)", m.group("attrs"))) if m else {}


def restamp(text: str, kind: str, **attrs: str) -> str:
    stamp = f"<!-- weave:{kind} " + " ".join(f"{k}={v}" for k, v in attrs.items()) + " -->"
    if STAMP_RE.search(text):
        return STAMP_RE.sub(stamp, text, count=1)
    lines = text.splitlines()
    at = next((i + 1 for i, l in enumerate(lines) if l.startswith("# ")), 0)
    lines[at:at] = ["", stamp]
    return "\n".join(lines) + "\n"


def _placeholder(s: str) -> bool:
    return s.strip().startswith("<") and s.strip().endswith(">")


def parse_guide(text: str) -> dict:
    sec = sections(text)
    title = re.search(r"^#\s+(?:Component guide:\s*)?(.+)$", text, re.M)
    steps = [re.sub(r"^\d+\.\s*", "", l.strip()) for l in sec.get("how a call moves through it", "").splitlines()
             if re.match(r"^\s*\d+\.\s+", l)]
    return {
        "name": title.group(1).strip() if title else "", "stamp": stamp_of(text),
        "purpose": sec.get("purpose", ""),
        "parts": [{"part": r[0], "purpose": r[1] if len(r) > 1 else "", "files": r[2] if len(r) > 2 else ""}
                  for r in draft.table(text, "Inside") if r and r[0]],
        "edges": [{"from": r[0], "to": r[1], "label": r[2] if len(r) > 2 else ""}
                  for r in draft.table(text, "Internal edges") if len(r) >= 2 and r[0]],
        "steps": steps,
        "key_types": [{"name": r[0].strip("`"), "where": r[1].strip("`") if len(r) > 1 else "", "role": r[2] if len(r) > 2 else ""}
                      for r in draft.table(text, "Key types and functions") if r and r[0]],
        "talks_to": [{"component": r[0], "direction": r[1] if len(r) > 1 else "", "mechanism": r[2] if len(r) > 2 else ""}
                     for r in draft.table(text, "Talks to") if r and r[0]],
        "tests": sec.get("tests", ""),
        "key_files": [{"file": r[0].strip("`"), "what": r[1] if len(r) > 1 else ""} for r in draft.table(text, "Key files") if r and r[0]],
        "origin": sec.get("where it came from", ""),
    }


def parse_flow(text: str) -> dict:
    sec = sections(text)
    title = re.search(r"^#\s+(?:Flow:\s*)?(.+)$", text, re.M)
    steps = []
    for r in draft.table(text, "Steps"):
        r += [""] * (4 - len(r))
        if r[1]:
            steps.append({"n": r[0], "component": r[1].strip("`* "), "what": r[2], "where": r[3].strip("` ")})
    return {"title": title.group(1).strip() if title else "", "stamp": stamp_of(text),
            "trigger": sec.get("trigger", ""), "steps": steps, "data": sec.get("data", "")}


def cited(text: str, files: set[str]) -> list[str]:
    return sorted({m.group(1) for m in CITE_RE.finditer(text) if m.group(1) in files})


def check_cites(text: str, files: set[str], root: Path) -> list[str]:
    errs = []
    for m in CITE_RE.finditer(text):
        f, line = m.group(1), m.group(2)
        if "/" not in f and f not in files:
            continue  # a bare name like `Foo.kt` may be prose; only paths are checked
        if f not in files:
            errs.append(f"`{f}` is not a file in the repo")
        elif line and int(line) > max(1, lines_of(root, f) + 1):
            errs.append(f"`{f}:{line}` is past the end of the file")
    return errs


def validate_guide(g: dict, text: str, comp_names: set[str], files: set[str], root: Path) -> list[str]:
    errs = []
    if not g["purpose"] or _placeholder(g["purpose"]):
        errs.append("Purpose is empty")
    if not g["parts"] or any(_placeholder(p["part"]) for p in g["parts"]):
        errs.append("Inside needs at least one real part (Part | Purpose | Files)")
    names = {p["part"] for p in g["parts"]}
    for e in g["edges"]:
        if _placeholder(e["from"]):
            continue
        for end in ("from", "to"):
            if e[end] not in names:
                errs.append(f"internal edge {e['from']} → {e['to']}: '{e[end]}' is not a part in Inside")
    for p in g["parts"]:
        for gl in re.findall(r"`([^`]+)`", p["files"]) or [x.strip() for x in p["files"].split(",") if x.strip()]:
            ng = draft.norm_glob(gl, root)
            if not any(draft.match(f, ng) for f in files):
                errs.append(f"part '{p['part']}': `{gl}` matches no files")
    if not g["steps"]:
        errs.append("'How a call moves through it' needs numbered steps")
    for t in g["talks_to"]:
        if not _placeholder(t["component"]) and t["component"] not in comp_names:
            errs.append(f"Talks to: '{t['component']}' is not a Component on the Weave map")
    errs += check_cites(text, files, root)
    return errs


def validate_flow(fl: dict, text: str, comp_names: set[str], files: set[str], root: Path) -> tuple[list[str], list[str]]:
    errs, warns = [], []
    if not fl["trigger"] or _placeholder(fl["trigger"]):
        errs.append("Trigger is empty")
    real = [s for s in fl["steps"] if not _placeholder(s["component"])]
    if len(real) < 2:
        errs.append("Steps needs at least two rows (# | Component | What happens | Where)")
    for s in real:
        if s["component"] not in comp_names and s["component"].lower() not in {"user", "external", "device", "os"}:
            warns.append(f"step {s['n']}: '{s['component']}' is not a Weave map Component (drawn as an outside actor)")
    errs += check_cites(text, files, root)
    return errs, warns


def guide_mermaid(g: dict) -> str:
    ids = {p["part"]: f"p{i + 1}" for i, p in enumerate(g["parts"])}
    q = lambda s: s.replace('"', "#quot;")
    out = ["flowchart LR"] + [f'  {ids[p["part"]]}["{q(p["part"])}<br/><small>{q(p["purpose"])}</small>"]' for p in g["parts"]]
    for e in g["edges"]:
        if e["from"] in ids and e["to"] in ids:
            out.append(f"  {ids[e['from']]} -->{'|' + chr(34) + q(e['label']) + chr(34) + '|' if e['label'] else ''} {ids[e['to']]}")
    return "\n".join(out)


def flow_mermaid(fl: dict) -> str:
    out, seen, prev = ["sequenceDiagram"], [], None
    for s in fl["steps"]:
        if s["component"] not in seen:
            seen.append(s["component"])
    ids = {c: f"a{i + 1}" for i, c in enumerate(seen)}
    out += [f'  participant {ids[c]} as {c.replace(";", ",")}' for c in seen]
    for s in fl["steps"]:
        cur = ids[s["component"]]
        what = re.sub(r"[;#]", ",", s["what"])[:80]
        out.append(f"  {prev or cur}->>{cur}: {s['n']}. {what}")
        prev = cur
    return "\n".join(out)


def replace_section(text: str, heading: str, body: str) -> str:
    """Replace (or append) a '## heading' section that loom owns."""
    pat = re.compile(rf"^## {re.escape(heading)}\s*$.*?(?=^## |\Z)", re.M | re.S)
    block = f"## {heading}\n\n{body.rstrip()}\n\n"
    return pat.sub(lambda _: block, text, count=1) if pat.search(text) else text.rstrip() + "\n\n" + block


def origin_text(f: dict) -> str:
    g = f["git"]
    share = ("no commits marked as AI-assisted" if not g["ai_commits"] else
             f"{round(100 * (g['ai_share'] or 0))}% of added lines come from {g['ai_commits']} commits marked AI-assisted "
             "(by a co-author trailer or a weave integration; unmarked AI help can't be seen)")
    return ("<!-- written by loom from git; not edited by hand -->\n\n"
            f"- {g['commits']} commits touch it, from {g['first'] or '—'} to {g['last'] or '—'}\n"
            f"- Most commits by: {', '.join(a['name'] for a in g['authors']) or '—'}\n- {share}")


def stale(root: Path, stamp: dict, paths: list[str]) -> list[str]:
    """Files among `paths` (globs allowed) that changed after the stamped commit, committed or not."""
    commit = stamp.get("commit")
    if not commit or commit == "none":
        return ["(never checked with `loom unravel check`)"]
    if not workspace.commit_ok(root, commit):
        return [f"(stamped at {commit}, which is no longer in history)"]
    changed = workspace.changed(root, commit)
    drawn = None
    with contextlib.suppress(ValueError, TypeError):
        drawn = dt.datetime.strptime(stamp.get("drawn", ""), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    for f in workspace.dirty(root):
        with contextlib.suppress(OSError):
            if drawn is None or (root / f).stat().st_mtime > drawn + 1:
                changed.append(f)
    globs = [draft.norm_glob(p, root) for p in paths]
    return sorted({f for f in changed if not f.startswith(".orchestrator/") and any(draft.match(f, g) for g in globs)})
