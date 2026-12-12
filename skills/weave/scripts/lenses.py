"""lenses: the links between Components, found by code alone (ADRs 0012, 0013).

Everything here is deterministic and stdlib-only. No model is called. What it finds:

- **code links**: file imports (Python via `ast`, JS/TS and Go by scanning; dependency-cruiser's JSON when it is
  installed in the repo), rolled up to Components;
- **Outside services**: from imports of known SDKs, environment variable names and URL hosts (services.json);
- **change coupling**: files that usually change in the same commit (code-maat's method, reimplemented);
- **Impact**: everything a change can reach, each item with its evidence, grouped Must / Should / FYI;
- **work order**: the critical path through unfinished Tickets (`graphlib`).

The dashboard draws these with a vendored Graphviz (vendor/viz-global.js); this module writes the DOT.
"""
from __future__ import annotations

import ast
import contextlib
import fnmatch
import json
import re
import subprocess
from collections import Counter, defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path, PurePosixPath

import draft
import unravel

HERE = Path(__file__).resolve().parent


def code_stamp() -> str:
    """Changes when this module or the services list changes, so cached links are redrawn after an upgrade."""
    import hashlib
    h = hashlib.sha1()
    for p in (Path(__file__), HERE / "services.json"):
        with contextlib.suppress(OSError):
            h.update(p.read_bytes())
    return h.hexdigest()[:12]
JVM_EXT = {".kt", ".kts", ".java", ".scala"}
CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".go"} | JVM_EXT
JS_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}
COUPLING = {"min_revs": 5, "min_shared": 5, "min_coupling": 0.30, "max_changeset": 30}
MAX_HOPS = 3
MAX_BYTES = 200_000

ENV_RES = [
    re.compile(r"""(?:getenv|environ\.get|env\.get|os\.Getenv|LookupEnv|env)\(\s*['"]([A-Z][A-Z0-9_]{2,})['"]"""),
    re.compile(r"""environ\[\s*['"]([A-Z][A-Z0-9_]{2,})['"]"""),
    re.compile(r"""process\.env\.([A-Z][A-Z0-9_]{2,})"""),
    re.compile(r"""process\.env\[\s*['"]([A-Z][A-Z0-9_]{2,})['"]"""),
    re.compile(r"""import\.meta\.env\.([A-Z][A-Z0-9_]{2,})"""),
]
ENV_FILE_RE = re.compile(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]{2,})\s*=", re.M)
HOST_RE = re.compile(r"""https?://([a-z0-9][a-z0-9.-]*\.[a-z]{2,})""", re.I)
GO_IMPORT_BLOCK = re.compile(r"^import\s*\(([^)]*)\)", re.M | re.S)
GO_IMPORT_ONE = re.compile(r'^import\s+(?:\w+\s+)?"([^"]+)"', re.M)
JVM_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)", re.M)
JVM_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)", re.M)
GRADLE_DEP = re.compile(r"""(?:implementation|api|compileOnly|runtimeOnly|testImplementation|kapt|ksp)\s*\(?\s*["']([\w.-]+):([\w.-]+)""")


# ---------------------------------------------------------------- reading files

def _read(root: Path, f: str) -> str | None:
    p = root / f
    try:
        if p.stat().st_size > MAX_BYTES:
            return None
        return p.read_text(errors="ignore")
    except OSError:
        return None


def py_modules(src: str) -> list[tuple[int, str]]:
    """(relative level, module) for each import; `ast` first, a regex if the file doesn't parse.

    `from pkg import mod` gives "pkg.mod|pkg": try the submodule first, then the package."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        out = []
        for a, b in draft.PY_IMPORT.findall(src):
            name = a or b
            level = len(name) - len(name.lstrip("."))
            out.append((level, name.lstrip(".")))
        return out
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(0, n.name) for n in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names = [n.name for n in node.names if n.name != "*"]
            if not names:
                out.append((node.level, mod))
            out += [(node.level, (f"{mod}.{n}|{mod}" if mod else f"{n}|" if node.level else n)) for n in names]
    return out


# ---------------------------------------------------------------- the import graph

def import_graph(root: Path, files: list[str]) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """(importing file, imported file) pairs inside the repo, and the method used per language."""
    fileset = set(files)
    pairs: set[tuple[str, str]] = set()
    methods: dict[str, str] = {}
    # Python: module names to files
    py_mods: dict[str, str] = {}
    for f in files:
        if f.endswith(".py"):
            mod = f[:-3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[: -len(".__init__")]
            parts = mod.split(".")
            for i in range(len(parts)):
                py_mods.setdefault(".".join(parts[i:]), f)
    js_done, js_note = _depcruise(root, fileset, pairs)
    if js_done:
        methods["JS/TS"] = "dependency-cruiser (exact)"
    elif js_note:
        methods["JS/TS"] = js_note
    go_mod = _go_module(root)
    go_dirs: dict[str, list[str]] = defaultdict(list)
    for f in files:
        if f.endswith(".go") and not f.endswith("_test.go"):
            go_dirs[str(PurePosixPath(f).parent)].append(f)
    jvm_pkgs: dict[str, list[str]] = defaultdict(list)  # package -> files, and package.Class -> file
    jvm_src: dict[str, str] = {}
    for f in files:
        if PurePosixPath(f).suffix in JVM_EXT:
            src = _read(root, f)
            if src is None:
                continue
            jvm_src[f] = src
            m = JVM_PACKAGE.search(src)
            if m:
                jvm_pkgs[m.group(1)].append(f)
                jvm_pkgs[m.group(1) + "." + PurePosixPath(f).stem].append(f)
    for f in files:
        ext = PurePosixPath(f).suffix
        if ext not in CODE_EXT or (ext in JS_EXT and js_done):
            continue
        if ext in JVM_EXT:
            methods.setdefault("Kotlin/Java", "built-in scan of package and import lines (same-package use is not seen)")
            for imp in JVM_IMPORT.findall(jvm_src.get(f, "")):
                parts = imp.split(".")
                for i in range(len(parts), 1, -1):  # the class itself, else its package
                    hit = jvm_pkgs.get(".".join(parts[:i]))
                    if hit:
                        for g in hit[:20]:
                            if g != f:
                                pairs.add((f, g))
                        break
            continue
        src = _read(root, f)
        if src is None:
            continue
        if ext == ".py":
            methods.setdefault("Python", "built-in (ast)")
            for level, alts in py_modules(src):
                hit = None
                for name in alts.split("|"):
                    hit = _py_resolve(f, level, name, fileset, py_mods)
                    if hit:
                        break
                if hit and hit != f:
                    pairs.add((f, hit))
            continue
        if ext in JS_EXT:
            methods.setdefault("JS/TS", "built-in scan (install dependency-cruiser in the repo for exact links)")
            for spec in draft.JS_IMPORT.findall(src):
                if not spec.startswith("."):
                    continue
                norm: list[str] = []
                for part in (PurePosixPath(f).parent / spec).as_posix().split("/"):
                    if part == "..":
                        if norm:
                            norm.pop()
                    elif part not in ("", "."):
                        norm.append(part)
                base = "/".join(norm)
                for c in [base] + [base + e for e in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".svelte",
                                                       "/index.ts", "/index.tsx", "/index.js")]:
                    if c in fileset:
                        if c != f:
                            pairs.add((f, c))
                        break
        elif ext == ".go" and go_mod:
            methods.setdefault("Go", "built-in scan of go.mod module paths")
            imps = GO_IMPORT_ONE.findall(src)
            for block in GO_IMPORT_BLOCK.findall(src):
                imps += re.findall(r'"([^"]+)"', block)
            for imp in imps:
                if imp.startswith(go_mod + "/"):
                    d = imp[len(go_mod) + 1:]
                    for g in go_dirs.get(d, [])[:20]:
                        pairs.add((f, g))
    return sorted(pairs), methods


def _py_resolve(f: str, level: int, name: str, fileset: set[str], py_mods: dict[str, str]) -> str | None:
    if level:
        base = PurePosixPath(f).parent
        for _ in range(level - 1):
            base = base.parent
        rest = name.replace(".", "/")
        cand = str(base / rest) if rest else str(base)
        return next((c for c in (cand + ".py", cand + "/__init__.py") if c in fileset), None)
    parts = name.split(".")
    for i in range(len(parts), 0, -1):
        hit = py_mods.get(".".join(parts[:i]))
        if hit:
            return hit
    return None


def _go_module(root: Path) -> str | None:
    with contextlib.suppress(OSError):
        m = re.search(r"^module\s+(\S+)", (root / "go.mod").read_text(), re.M)
        return m.group(1) if m else None
    return None


DEPCRUISE_CONFIGS = (".dependency-cruiser.js", ".dependency-cruiser.cjs", ".dependency-cruiser.mjs", ".dependency-cruiser.json")


def _depcruise(root: Path, fileset: set[str], pairs: set) -> tuple[bool, str]:
    """Use dependency-cruiser's JSON when the repo has it installed. Never downloads anything, never writes in the repo.

    Returns (used, note). The repo's own config is used when it has one; otherwise a temporary config that only
    points at tsconfig.json (so path aliases resolve) and stops at node_modules. An empty result is not trusted."""
    exe = root / "node_modules" / ".bin" / "depcruise"
    if not exe.exists():
        return False, ""
    js = sorted(f for f in fileset if PurePosixPath(f).suffix in JS_EXT and not f.startswith("node_modules/"))
    if not js:
        return False, ""
    targets = sorted({f.split("/")[0] for f in js if "/" in f}) + [f for f in js if "/" not in f]
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        cfg = next((root / c for c in DEPCRUISE_CONFIGS if (root / c).exists()), None)
        if cfg is None:
            cfg = Path(tmp) / "weave-depcruise.cjs"
            opts = {"doNotFollow": {"path": "node_modules"}, "tsPreCompilationDeps": True}
            if (root / "tsconfig.json").exists():
                opts["tsConfig"] = {"fileName": "tsconfig.json"}
            cfg.write_text("module.exports = " + json.dumps({"options": opts}) + ";\n")
        try:
            out = subprocess.run([str(exe), "--config", str(cfg), "--output-type", "json", *targets], cwd=root,
                                 capture_output=True, text=True, timeout=180)
            data = json.loads(out.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return False, "dependency-cruiser is installed but didn't run; built-in scan used"
    found = 0
    for m in data.get("modules", []):
        if m.get("source") in fileset:
            found += 1
        for d in m.get("dependencies", []):
            a, b = m.get("source"), d.get("resolved")
            if a in fileset and b in fileset and a != b:
                pairs.add((a, b))
    if not found:  # e.g. a TypeScript version it doesn't support: it reads nothing and says nothing
        return False, ("dependency-cruiser read no files (check `npx depcruise --info` for an unsupported "
                       "TypeScript version); built-in scan used")
    return True, ""


# ---------------------------------------------------------------- Outside services

def load_services(extra: Path | None = None) -> list[dict]:
    data = json.loads((HERE / "services.json").read_text())["services"]
    if extra and extra.exists():
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(extra.read_text()).get("services", []) + data
    return data


def _pkg_match(name: str, pats: list[str]) -> bool:
    for p in pats:
        if p.endswith("/") and name.startswith(p):
            return True
        if "*" in p and fnmatch.fnmatchcase(name, p):
            return True
        if name == p or name.lower() == p.lower():
            return True
    return False


def imported_packages(src: str, ext: str) -> set[str]:
    """Names of outside packages a file imports (top-level for Python, package for JS, path for Go)."""
    out: set[str] = set()
    if ext == ".py":
        for level, alts in py_modules(src):
            for name in alts.split("|"):
                if not level and name:
                    out.add(name.split(".")[0])
                    out.add(name)
    elif ext in JS_EXT:
        for spec in draft.JS_IMPORT.findall(src):
            if spec.startswith(".") or spec.startswith("/"):
                continue
            out.add("/".join(spec.split("/")[:2]) if spec.startswith("@") else spec.split("/")[0])
            out.add(spec)
    elif ext == ".go":
        imps = GO_IMPORT_ONE.findall(src)
        for block in GO_IMPORT_BLOCK.findall(src):
            imps += re.findall(r'"([^"]+)"', block)
        out |= {i if i.endswith("/") else i + "/" for i in imps} | set(imps)
    elif ext in JVM_EXT:
        out |= {i + "." for i in JVM_IMPORT.findall(src)}  # matched by prefixes like "com.stripe."
    return out


def manifest_packages(root: Path, files: list[str]) -> set[str]:
    """Package names declared in dependency manifests (repo level: evidence is only 'possible')."""
    out: set[str] = set()
    for f in files:
        name = PurePosixPath(f).name
        src = None
        if name in ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "Pipfile", "build.gradle", "build.gradle.kts",
                    "pom.xml", "libs.versions.toml") or (
                name.startswith("requirements") and name.endswith(".txt")):
            src = _read(root, f)
        if not src:
            continue
        if name == "package.json":
            with contextlib.suppress(ValueError):
                d = json.loads(src)
                for k in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                    out |= set((d.get(k) or {}).keys())
        elif name in ("build.gradle", "build.gradle.kts", "libs.versions.toml"):
            out |= {f"{g}:{a}" for g, a in GRADLE_DEP.findall(src)}
            out |= {f"{g}:{a}" for g, a in re.findall(r"""module\s*=\s*["']([\w.-]+):([\w.-]+)""", src)}
            out |= {f"{g}:{a}" for g, a in re.findall(r"""["']([\w.-]+):([\w.-]+):[\w.$-]+["']""", src)}
        elif name == "pom.xml":
            out |= {f"{g}:{a}" for g, a in re.findall(r"<groupId>([\w.-]+)</groupId>\s*<artifactId>([\w.-]+)</artifactId>", src)}
        elif name == "go.mod":
            out |= {m + "/" for m in re.findall(r"^\s*(?:require\s+)?([\w.-]+\.[\w.-]+/\S+)\s+v", src, re.M)}
        else:
            for line in src.splitlines():
                m = re.match(r"""^\s*["']?([A-Za-z0-9][A-Za-z0-9._-]*)""", line)
                if m and not line.lstrip().startswith(("#", "[")) and "=" not in line.split(m.group(1))[0]:
                    out.add(m.group(1))
                    out.add(m.group(1).replace("-", "_"))
    return out


def find_services(root: Path, files: list[str], owned: dict[str, list[str]], services: list[dict]) -> list[dict]:
    """Each Outside service found, with the Components that use it and the evidence for each."""
    comp_of = {f: c for c, fs in owned.items() for f in fs}
    found: dict[str, dict] = {}

    def note(svc: dict, comp: str | None, kind: str, what: str) -> None:
        s = found.setdefault(svc["name"], {"name": svc["name"], "kind": svc["kind"], "uses": {}, "possible": []})
        if comp is None:
            if what not in s["possible"]:
                s["possible"].append(what)
            return
        ev = s["uses"].setdefault(comp, [])
        if len(ev) < 6 and (kind, what) not in [(e["kind"], e["what"]) for e in ev]:
            ev.append({"kind": kind, "what": what})

    env_files = [f for f in files if PurePosixPath(f).name.startswith(".env") or PurePosixPath(f).name in ("env.example", "example.env")]
    for f in files:
        ext = PurePosixPath(f).suffix
        if ext not in CODE_EXT and f not in env_files:
            continue
        src = _read(root, f)
        if src is None:
            continue
        comp = comp_of.get(f)
        pk = imported_packages(src, ext) if ext in CODE_EXT else set()
        envs = set(ENV_FILE_RE.findall(src)) if f in env_files else {m for rx in ENV_RES for m in rx.findall(src)}
        hosts = {h.lower() for h in HOST_RE.findall(src)} if ext in CODE_EXT else set()
        owner = {}  # each address belongs to the service with the most specific match (fcm.googleapis.com is Firebase)
        for h in hosts:
            best = max(((len(x), s["name"]) for s in services for x in s.get("hosts", []) if h == x or h.endswith("." + x)),
                       default=None)
            if best:
                owner[h] = best[1]
        for svc in services:
            hit = next((p for p in sorted(pk) if _pkg_match(p, svc.get("packages", []))), None)
            if hit:
                note(svc, comp, "import", f"{f} imports {hit.rstrip('/')}")
            ev = next((e for e in sorted(envs) if any(e.startswith(x) for x in svc.get("env", []))), None)
            if ev:
                note(svc, comp, "setting", f"{f} reads {ev}")
            h = next((h for h in sorted(hosts) if owner.get(h) == svc["name"]), None)
            if h:
                note(svc, comp, "address", f"{f} calls {h}")
    declared = manifest_packages(root, files)
    for svc in services:
        hit = next((p for p in sorted(declared) if _pkg_match(p, svc.get("packages", []))), None)
        if hit:
            note(svc, None, "manifest", f"{hit.rstrip('/')} is listed in a dependency manifest")
    out = []
    for s in found.values():
        s["uses"] = [{"component": c, "evidence": ev} for c, ev in sorted(s["uses"].items())]
        # one weak signal alone (a manifest entry, or a single setting name) is only "possible"
        strong = any(e["kind"] in ("import", "address") for u in s["uses"] for e in u["evidence"])
        s["status"] = "found" if strong else "possible"
        out.append(s)
    return sorted(out, key=lambda s: (s["status"] != "found", s["name"]))


# ---------------------------------------------------------------- change coupling

def coupling(history: list[dict], files: set[str], cfg: dict | None = None) -> list[dict]:
    """Pairs of files that usually change together: shared commits over the average of their commits."""
    c = dict(COUPLING, **(cfg or {}))
    revs: Counter = Counter()
    shared: Counter = Counter()
    for commit in history:
        touched = sorted(f for f in commit["added"] if f in files)
        if not touched or len(commit["added"]) > c["max_changeset"]:
            continue
        revs.update(touched)
        for i, a in enumerate(touched):
            for b in touched[i + 1:]:
                shared[(a, b)] += 1
    out = []
    for (a, b), n in shared.items():
        if n < c["min_shared"] or revs[a] < c["min_revs"] or revs[b] < c["min_revs"]:
            continue
        deg = n / ((revs[a] + revs[b]) / 2)
        if deg >= c["min_coupling"]:
            out.append({"a": a, "b": b, "shared": n, "degree": round(deg, 2)})
    return sorted(out, key=lambda x: (-x["degree"], x["a"], x["b"]))


# ---------------------------------------------------------------- putting it together

def build(root: Path, m: dict, files: list[str], owned: dict[str, list[str]], history: list[dict],
          flows: list[dict] | None = None, cfg: dict | None = None) -> dict:
    """Every link the Lenses need, from code. Cached by loom per commit."""
    comp_of = {f: c for c, fs in owned.items() for f in fs}
    pairs, methods = import_graph(root, files)
    code_edges: Counter = Counter()
    examples: dict[tuple, list] = defaultdict(list)
    for a, b in pairs:
        ca, cb = comp_of.get(a), comp_of.get(b)
        if ca and cb and ca != cb:
            code_edges[(ca, cb)] += 1
            if len(examples[(ca, cb)]) < 3:
                examples[(ca, cb)].append(f"{a} imports {b}")
    services = find_services(root, files, owned, load_services(root / ".orchestrator" / "services.json"))
    couples = coupling(history, set(files), (cfg or {}).get("coupling"))
    comp_couple: dict[tuple, dict] = {}
    for x in couples:
        ca, cb = comp_of.get(x["a"]), comp_of.get(x["b"])
        if ca and cb and ca != cb:
            k = tuple(sorted((ca, cb)))
            cur = comp_couple.setdefault(k, {"a": k[0], "b": k[1], "degree": 0, "pairs": []})
            cur["degree"] = max(cur["degree"], x["degree"])
            if len(cur["pairs"]) < 3:
                cur["pairs"].append(x)
    tests = test_map(pairs, files)
    data = {
        "methods": methods or {"code": "no Python, JS/TS or Go files found; links come from the Weave map only"},
        "pairs": pairs,
        "code_edges": [{"from": a, "to": b, "count": n, "examples": examples[(a, b)]} for (a, b), n in sorted(code_edges.items())],
        "services": services,
        "coupling": couples[:400],
        "comp_coupling": sorted(comp_couple.values(), key=lambda x: (-x["degree"], x["a"], x["b"])),
        "tests": tests,
    }
    data["impact"] = {c["name"]: impact(data, m, owned, owned.get(c["name"], []), flows or [], start_comps=[c["name"]])
                      for c in m["components"]}
    data["inside"] = {c["name"]: inside(c["name"], owned.get(c["name"], []), pairs) for c in m["components"]}
    data["dot"] = map_dot(m, data)
    return data


def test_map(pairs: list[tuple[str, str]], files: list[str]) -> dict[str, list[str]]:
    """file -> test files that import it, or are named after it."""
    is_test = unravel.is_test
    out: dict[str, set] = defaultdict(set)
    for a, b in pairs:
        if is_test(a) and not is_test(b):
            out[b].add(a)
    tests = [f for f in files if is_test(f)]
    by_stem: dict[str, list[str]] = defaultdict(list)
    for t in tests:
        stem = PurePosixPath(t).stem.lower()
        for s in re.split(r"[._-]", stem):
            if len(s) >= 4 and s not in ("test", "tests", "spec"):
                by_stem[s].append(t)
    for f in files:
        if is_test(f):
            continue
        st = PurePosixPath(f).stem.lower()
        if len(st) >= 4:
            out[f] |= set(by_stem.get(st, []))
    return {k: sorted(v) for k, v in out.items() if v}


def reverse_reach(pairs: list[tuple[str, str]], start: list[str], limit: int | None = None) -> dict[str, tuple[int, str]]:
    """Files that import the start files, directly or through others: file -> (hops, the file it imports on the way)."""
    rev: dict[str, list[str]] = defaultdict(list)
    for a, b in pairs:
        rev[b].append(a)
    seen: dict[str, tuple[int, str]] = {}
    q = deque((s, 0) for s in start)
    starts = set(start)
    while q:
        f, d = q.popleft()
        if limit is not None and d >= limit:
            continue
        for g in sorted(rev.get(f, [])):
            if g in starts or g in seen:
                continue
            seen[g] = (d + 1, f)
            q.append((g, d + 1))
    return seen


def impact(data: dict, m: dict, owned: dict[str, list[str]], changed: list[str], flows: list[dict],
           start_comps: list[str] | None = None) -> dict:
    """What a change can reach, grouped Must / Should / FYI, each item with its evidence (ADR-0013)."""
    comp_of = {f: c for c, fs in owned.items() for f in fs}
    starts = sorted(set(start_comps or []) | {comp_of[f] for f in changed if f in comp_of})
    reach = reverse_reach(data["pairs"], changed)
    items: dict[str, dict] = {}

    def add(key: str, group: str, kind: str, name: str, why: str) -> None:
        rank = {"must": 0, "should": 1, "fyi": 2}
        cur = items.get(key)
        if cur is None or rank[group] < rank[cur["group"]]:
            items[key] = {"group": group, "kind": kind, "name": name, "why": [why]}
        elif why not in cur["why"] and len(cur["why"]) < 4:
            cur["why"].append(why)

    for f, (hops, via) in sorted(reach.items(), key=lambda x: (x[1][0], x[0])):
        c = comp_of.get(f)
        if not c or c in starts:
            continue
        group = "must" if hops == 1 else "should" if hops <= MAX_HOPS else "fyi"
        add("c:" + c, group, "component", c, f"{f} imports {via}" + (f" ({hops} steps away)" if hops > 1 else ""))
    # the Weave map's own edges: a Component that uses a changed one
    for e in m["edges"]:
        if e["to"] in starts and e["from"] not in starts:
            add("c:" + e["from"], "must", "component", e["from"],
                f"the Weave map says {e['from']} uses {e['to']}" + (f" ({e['label']})" if e.get("label") else ""))
    cset = set(changed)
    for x in data["coupling"]:
        for here, there in ((x["a"], x["b"]), (x["b"], x["a"])):
            if here in cset and there not in cset:
                c = comp_of.get(there)
                why = f"{there} changed with {here} in {int(x['degree'] * 100)}% of their commits"
                if c and c not in starts:
                    add("c:" + c, "should", "component", c, why)
                elif unravel.is_test(there):
                    add("t:" + there, "should", "test", there, why)
                else:
                    add("f:" + there, "should", "file", there, why)
    tests = data["tests"]
    for f in changed:
        for t in tests.get(f, []):
            add("t:" + t, "must", "test", t, f"covers {f}")
    for f, (hops, _) in reach.items():
        for t in tests.get(f, []):
            add("t:" + t, "must" if hops == 1 else "should", "test", t, f"covers {f}, which uses the change")
    for f, (hops, via) in reach.items():  # tests that import the change themselves
        if unravel.is_test(f):
            add("t:" + f, "must" if hops == 1 else "should", "test", f, f"imports {via}")
    touched = set(starts) | {i["name"] for i in items.values() if i["kind"] == "component" and i["group"] == "must"}
    for fl in flows:
        through = sorted({s["component"] for s in fl.get("steps", [])} & touched)
        if through:
            add("j:" + fl["title"], "must", "flow", fl["title"], f"passes through {', '.join(through)}")
    for s in data["services"]:
        users = [u["component"] for u in s["uses"] if u["component"] in starts]
        if users:
            add("s:" + s["name"], "fyi", "service", s["name"], f"used by {', '.join(users)}")
    groups = {"must": [], "should": [], "fyi": []}
    for it in sorted(items.values(), key=lambda i: (i["kind"], i["name"])):
        groups[it["group"]].append({k: it[k] for k in ("kind", "name", "why")})
    return {"changed": sorted(changed)[:200], "components": starts, **groups}


def inside(name: str, files: list[str], pairs: list[tuple[str, str]], limit: int = 20) -> dict:
    """The Code zoom-in: files (or folders, past `limit`) inside one Component and the imports between them."""
    fs = set(files)
    base = PurePosixPath(_common(files))
    depth = len(base.parts)

    def unit(f: str, d: int) -> str:
        parts = PurePosixPath(f).parts
        return "/".join(parts[: d + 1]) if len(parts) > d + 1 else f

    code = [f for f in files if PurePosixPath(f).suffix in CODE_EXT]
    d = depth
    units = {f: f for f in code}
    while len(set(units.values())) > limit and d < depth + 6:
        units = {f: unit(f, d) for f in code}
        if len(set(units.values())) <= limit:
            break
        d += 1
    if len(set(units.values())) > limit:
        units = {f: unit(f, depth) for f in code}
    edges: Counter = Counter()
    for a, b in pairs:
        if a in fs and b in fs and a in units and b in units and units[a] != units[b]:
            edges[(units[a], units[b])] += 1
    nodes = sorted(set(units.values()))
    size = Counter(units.values())
    return {"nodes": [{"name": n, "files": size[n]} for n in nodes],
            "edges": [{"from": a, "to": b, "count": n} for (a, b), n in sorted(edges.items())],
            "dot": inside_dot(name, nodes, size, edges, str(base) if depth else "")}


def _common(files: list[str]) -> str:
    if not files:
        return ""
    parts = [PurePosixPath(f).parts[:-1] for f in files]
    out = []
    for segs in zip(*parts):
        if len(set(segs)) == 1:
            out.append(segs[0])
        else:
            break
    return "/".join(out)


# ---------------------------------------------------------------- work order

def work_order(tickets: dict[str, dict]) -> dict:
    """The critical path (the longest chain of unfinished Tickets) and the Tickets that can start now."""
    done = {i for i, t in tickets.items() if t["state"] in ("INTEGRATED", "CANCELLED")}
    live = {i: [d for d in t["deps"] if d in tickets and d not in done] for i, t in tickets.items() if i not in done}
    try:
        order = list(TopologicalSorter(live).static_order())
    except CycleError as e:
        return {"critical": [], "ready": [], "cycle": [str(x) for x in e.args[1]]}
    best: dict[str, tuple[int, str | None]] = {}
    for i in order:
        if i not in live:
            continue
        prev = max(((best[d][0], d) for d in live[i] if d in best), default=(0, None))
        best[i] = (prev[0] + 1, prev[1])
    crit: list[str] = []
    if best:
        cur: str | None = max(sorted(best), key=lambda i: best[i][0])
        while cur:
            crit.append(cur)
            cur = best[cur][1]
    ready = sorted(i for i, ds in live.items() if not ds and tickets[i]["state"] in ("PLANNED", "READY"))
    return {"critical": list(reversed(crit)) if len(crit) > 1 else [], "ready": ready, "cycle": []}


# ---------------------------------------------------------------- DOT for the renderer

def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _h(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


HEAD = ('  graph [rankdir=LR, nodesep=0.45, ranksep=0.85, bgcolor="transparent", fontname="Helvetica", pad=0.2];\n'
        '  node [shape=box, style="rounded,filled", fillcolor="white", fontname="Helvetica", fontsize=11, margin="0.18,0.08"];\n'
        '  edge [fontname="Helvetica", fontsize=9, arrowsize=0.7];\n')


def map_dot(m: dict, data: dict) -> str:
    """One graph for every Lens, so Components never move: lenses only show or hide edges by class."""
    ids = {c["name"]: f"c{i + 1}" for i, c in enumerate(m["components"])}
    out = ["digraph weave {", HEAD.rstrip("\n")]
    for c in m["components"]:
        planned = c.get("status") == "planned"
        label = f'<<b>{_h(_cut(c["name"], 30))}</b><br/><font point-size="9">{_h(_cut(c.get("purpose", ""), 40))}</font>>'
        out.append(f'  {ids[c["name"]]} [id={_q("n-" + ids[c["name"]])}, class={_q("comp" + (" planned" if planned else ""))}, '
                   f'label={label}, tooltip={_q(c["name"] + ": " + c.get("purpose", ""))}'
                   + (', style="rounded,dashed,filled"' if planned else "") + "];")
    sids = {}
    for i, s in enumerate(data["services"]):
        sid = sids[s["name"]] = f"s{i + 1}"
        shape = "cylinder" if s["kind"] == "data" else "hexagon"
        cls = f"svc kind-{s['kind']}" + (" possible" if s["status"] == "possible" else "")
        out.append(f'  {sid} [id={_q("n-" + sid)}, class={_q(cls)}, shape={shape}, style="filled{",dashed" if s["status"] == "possible" else ""}", '
                   f'label={_q(_cut(s["name"], 28))}, tooltip={_q(s["name"] + " (" + s["kind"] + ")" + (" · possible" if s["status"] == "possible" else ""))}];')
    mapped = {(e["from"], e["to"]): e for e in m["edges"] if e["from"] in ids and e["to"] in ids}
    code = {(e["from"], e["to"]): e for e in data["code_edges"] if e["from"] in ids and e["to"] in ids}
    order = list(ids)
    done: set = set()
    for k in sorted(set(mapped) | set(code), key=lambda k: (order.index(k[0]), order.index(k[1]))):
        if k in done:
            continue
        back = (k[1], k[0])
        both = back in mapped or back in code
        done |= {k, back}
        es = [x for x in (mapped.get(k), mapped.get(back)) if x]
        cs = [x for x in (code.get(k), code.get(back)) if x]
        cls = "uses" + (" map" if es else "") + (" code" if cs else "")
        words = [x["label"] for x in es if x.get("label")]
        label = " / ".join(dict.fromkeys(words))  # stored words only; counts go in the hover text
        n = sum(x["count"] for x in cs)
        tip = "; ".join([f"the Weave map: {x['from']} → {x['to']}" for x in es]
                        + [f"{x['from']} imports {x['to']} {x['count']}×" for x in cs] + [ex for x in cs for ex in x.get("examples", [])[:2]])
        width = 1 + min(2.5, (n ** 0.5) / 4) if n else 1
        out.append(f'  {ids[k[0]]} -> {ids[k[1]]} [id={_q("e-" + ids[k[0]] + "-" + ids[k[1]])}, class={_q(cls + (" both" if both else ""))}, '
                   f'label={_q(_cut(label, 30))}, tooltip={_q(tip)}, penwidth={width:.2f}' + (", dir=both" if both else "") + "];")
    for s in data["services"]:
        for u in s["uses"]:
            if u["component"] in ids:
                tip = "; ".join(e["what"] for e in u["evidence"][:3])
                verb = {"data": "stores data in", "payments": "takes payments via", "ai": "asks", "email": "sends email via",
                        "messaging": "sends messages via", "auth": "signs users in via", "monitoring": "reports to",
                        "analytics": "reports to", "cloud": "runs on", "api": "calls"}.get(s["kind"], "uses")
                out.append(f'  {ids[u["component"]]} -> {sids[s["name"]]} [id={_q("e-" + ids[u["component"]] + "-" + sids[s["name"]])}, '
                           f'class="uses svcedge", label={_q(verb)}, tooltip={_q(tip)}];')
    for x in data["comp_coupling"]:
        if x["a"] in ids and x["b"] in ids:
            tip = "; ".join(f"{p['a']} + {p['b']}: {int(p['degree'] * 100)}% of commits" for p in x["pairs"])
            out.append(f'  {ids[x["a"]]} -> {ids[x["b"]]} [id={_q("k-" + ids[x["a"]] + "-" + ids[x["b"]])}, class="together", '
                       f'style=dotted, dir=none, constraint=false, label={_q(str(int(x["degree"] * 100)) + "% together")}, tooltip={_q(tip)}];')
    out.append("}")
    return "\n".join(out)


def inside_dot(name: str, nodes: list[str], size: Counter, edges: Counter, base: str) -> str:
    ids = {n: f"u{i + 1}" for i, n in enumerate(nodes)}
    out = ["digraph inside {", HEAD.rstrip("\n")]
    for n in nodes:
        short = n[len(base) + 1:] if base and n.startswith(base + "/") else n
        is_dir = not PurePosixPath(n).suffix
        label = f"{_cut(short, 34)}{'/' if is_dir else ''}" + (f"\\n{size[n]} files" if is_dir else "")
        out.append(f'  {ids[n]} [id={_q("n-" + ids[n])}, class="unit", label="{_cut(label, 60).replace(chr(34), "")}", '
                   f'tooltip={_q(n)}{", shape=folder" if is_dir else ""}];')
    for (a, b), k in sorted(edges.items()):
        out.append(f'  {ids[a]} -> {ids[b]} [class="uses", label={_q("imports" + (f" ×{k}" if k > 1 else ""))}];')
    out.append("}")
    return "\n".join(out)


# ---------------------------------------------------------------- words for people (fixed templates, ADR-0013)

def checklist_md(title: str, imp: dict, m: dict, flows: list[dict], base: str, head: str) -> str:
    purpose = {c["name"]: c.get("purpose", "") for c in m["components"]}
    flows_by = defaultdict(list)
    for fl in flows:
        for s in fl.get("steps", []):
            if fl["title"] not in flows_by[s["component"]]:
                flows_by[s["component"]].append(fl["title"])
    def line(it: dict) -> str:
        why = "; ".join(it["why"])
        if it["kind"] == "component":
            check = ", ".join(f"*{f}* still works" for f in flows_by.get(it["name"], [])) or "no journey recorded"
            p = f" ({purpose[it['name']]})" if purpose.get(it["name"]) else ""
            return f"- [ ] **{it['name']}**{p} may be affected: {why}. Check: {check}."
        if it["kind"] == "test":
            return f"- [ ] Run `{it['name']}`: it {why}."
        if it["kind"] == "flow":
            return f"- [ ] Journey **{it['name']}** still works: it {why}."
        if it["kind"] == "service":
            return f"- [ ] **{it['name']}** is still reachable with the right settings: it is {why}."
        return f"- [ ] `{it['name']}`: {why}."

    out = [f"# Release checklist: {title}", "",
           f"<!-- weave:checklist base={base} head={head} generated by `loom checklist`; regenerate, don't edit -->", "",
           f"Changed: {len(imp['changed'])} files in {', '.join(imp['components']) or 'no mapped Component'}. "
           "Every line names why it is listed.", ""]
    for key, head_ in (("must", "Must check"), ("should", "Should check"), ("fyi", "FYI")):
        out.append(f"## {head_}")
        out.append("")
        out += [line(i) for i in imp[key]] or ["- nothing"]
        out.append("")
    return "\n".join(out)


def summary(imp: dict) -> str:
    return f"{len(imp['must'])} Must, {len(imp['should'])} Should, {len(imp['fyi'])} FYI"
