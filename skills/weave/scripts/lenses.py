"""lenses: the links between Components, found by code alone (ADRs 0012, 0013).

Everything here is deterministic and stdlib-only. No model is called. What it finds:

- **code links**: file imports (Python via `ast`; JS/TS with tsconfig path aliases, Go, Kotlin/Java/Scala, Rust, C#,
  Ruby, PHP, Dart and C/C++ by scanning; dependency-cruiser's JSON when it is installed in the repo), rolled up to
  Components;
- **Outside services**: from imports of known SDKs, environment variable names and URL hosts (services.json);
- **change coupling**: files that usually change in the same commit (code-maat's method, reimplemented);
- **Cited links** (ADR-0017): Edges rows a model proposed with cited lines, checked again on every build (cited.py);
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
import shutil
import subprocess
from collections import Counter, defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path, PurePosixPath

import draft
import textio as T
import unravel

HERE = Path(__file__).resolve().parent


def code_stamp() -> str:
    """Changes when this module or the services list changes, so cached links are redrawn after an upgrade."""
    import hashlib
    h = hashlib.sha1()
    for p in (Path(__file__), HERE / "services.json", HERE / "cited.py", HERE / "nodes.py", HERE / "picture.py", HERE / "features_view.py"):
        with contextlib.suppress(OSError):
            h.update(p.read_bytes())
    return h.hexdigest()[:12]
JVM_EXT = {".kt", ".kts", ".java", ".scala"}
C_EXT = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".ipp", ".inl"}
JS_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}
CODE_EXT = ({".py", ".go", ".rs", ".cs", ".rb", ".php", ".dart"} | JS_EXT | JVM_EXT | C_EXT)
# files scanned for setting names and addresses: code, plus languages whose links aren't followed (ADR-0012)
SOURCE_EXT = CODE_EXT | {".swift", ".m", ".mm", ".ex", ".exs", ".erl", ".hs", ".lua", ".pl", ".pm", ".r", ".jl", ".clj",
                         ".groovy", ".fs", ".vb", ".sh", ".bash", ".zsh", ".ps1", ".rake", ".erb", ".twig"}
COUPLING = {"min_revs": 5, "min_shared": 5, "min_coupling": 0.30, "max_changeset": 30}
MAX_HOPS = 3
MAX_BYTES = 200_000

ENV_RES = [
    re.compile(r"""(?:getenv|environ\.get|env\.get|os\.Getenv|LookupEnv|env|GetEnvironmentVariable|env::var|env::var_os|"""
               r"""env!|option_env!|ENV\.fetch|fromEnvironment)\(\s*['"]([A-Z][A-Z0-9_]{2,})['"]"""),
    re.compile(r"""(?:environ|ENV|\$_ENV|\$_SERVER|environment|env)\[\s*['"]([A-Z][A-Z0-9_]{2,})['"]"""),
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
RUST_MOD = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;", re.M)
RUST_PATH = re.compile(r"\b(crate|self|super)((?:::\w+)*)(?:::\{([^{}]*)\})?")
RUST_USE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:use|extern\s+crate)\s+(\w+)((?:::\w+)*)", re.M)
RUST_LOCAL = {"crate", "self", "super", "std", "core", "alloc"}
CS_NS = re.compile(r"^\s*namespace\s+([\w.]+)", re.M)
CS_USING = re.compile(r"^\s*(?:global\s+)?using\s+(?:static\s+)?(?:\w+\s*=\s*)?([\w.]+)\s*;", re.M)
RB_REQ = re.compile(r"""^\s*require(_relative)?\s*\(?\s*['"]([^'"]+)['"]""", re.M)
PHP_NS = re.compile(r"^\s*namespace\s+([\w\\]+)\s*[;{]", re.M)
PHP_USE = re.compile(r"^use\s+(?:function\s+|const\s+)?\\?([\w\\]+?)\\?(?:\{([^}]*)\})?\s*(?:as\s+\w+\s*)?;", re.M)
PHP_INC = re.compile(r"""\b(?:require|include)(?:_once)?\s*\(?\s*(?:(?:__DIR__|dirname\(__FILE__\))\s*\.\s*)?['"]([^'"]+\.php)['"]""")
DART_DIR = re.compile(r"""^\s*(?:import|export|part)\s+['"]([^'"]+)['"]""", re.M)
C_INC = re.compile(r'^\s*#\s*(?:include|import)\s*"([^"]+)"', re.M)
JS_TRY = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".svelte", "/index.ts", "/index.tsx", "/index.js")
GRADLE_DEP = re.compile(r"""(?:implementation|api|compileOnly|runtimeOnly|testImplementation|kapt|ksp)\s*\(?\s*["']([\w.-]+):([\w.-]+)""")


# ---------------------------------------------------------------- reading files

def _read(root: Path, f: str) -> str | None:
    p = root / f
    try:
        if p.stat().st_size > MAX_BYTES:
            return None
        return T.read(p, "ignore")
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

    def link(a: str, bs) -> None:
        bs = [bs] if isinstance(bs, str) else list(bs)
        if not unravel.is_test(a):  # code never imports test sources; a package import would otherwise reach them
            bs = [b for b in bs if not unravel.is_test(b)]
        for b in bs[:20]:
            if b and b != a:
                pairs.add((a, b))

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
    ts_cfgs = _ts_configs(root, files) if not js_done else {}
    go_mod = _go_module(root)
    go_dirs: dict[str, list[str]] = defaultdict(list)
    for f in files:
        if f.endswith(".go") and not f.endswith("_test.go"):
            go_dirs[str(PurePosixPath(f).parent)].append(f)
    # languages that name packages or namespaces, not files: read them all first and index the names they declare
    srcs: dict[str, str] = {}
    names: dict[str, dict[str, list[str]]] = {"jvm": defaultdict(list), "cs": defaultdict(list), "php": defaultdict(list)}
    for f in files:
        ext = PurePosixPath(f).suffix
        kind = "jvm" if ext in JVM_EXT else "cs" if ext == ".cs" else "php" if ext == ".php" else None
        if kind is None:
            continue
        src = _read(root, f)
        if src is None:
            continue
        srcs[f] = src
        stem = PurePosixPath(f).stem
        rx, sep = {"jvm": (JVM_PACKAGE, "."), "cs": (CS_NS, "."), "php": (PHP_NS, "\\")}[kind]
        for ns in (rx.findall(src)[:1] if kind == "jvm" else rx.findall(src)):
            names[kind][ns].append(f)
            names[kind][ns + sep + stem].append(f)
    rust = _rust_crates(root, files, fileset)
    dart_pkgs = _dart_packages(root, files)
    by_name: dict[str, list[str]] = defaultdict(list)  # C/C++: file name -> files
    for f in files:
        if PurePosixPath(f).suffix in C_EXT:
            by_name[PurePosixPath(f).name].append(f)
    if any(f.endswith(".swift") for f in files):
        methods["Swift"] = ("not linked: files in one Swift module use each other without import lines, "
                            "so code alone can't see those links")
    for f in files:
        ext = PurePosixPath(f).suffix
        if ext not in CODE_EXT or (ext in JS_EXT and js_done):
            continue
        if ext in JVM_EXT:
            methods.setdefault("Kotlin/Java", "built-in scan of package and import lines (same-package use is not seen)")
            for imp in JVM_IMPORT.findall(srcs.get(f, "")):
                if imp.endswith("."):  # `import a.b.*`: the whole package
                    link(f, names["jvm"].get(imp.rstrip("."), []))
                    continue
                if (hit := names["jvm"].get(imp)):  # the class's own file
                    link(f, hit)
                    continue
                # else the files of its own package (or class, for a nested name) that declare it; never a parent
                # package: a generated class (SQLDelight's database) or another module's name gives no link
                head, _, name = imp.rpartition(".")
                outer = [g for g in names["jvm"].get(head, []) if PurePosixPath(g).stem == head.rsplit(".", 1)[-1]]
                if outer:  # a member of a class (Java `import static a.b.Cls.member`, a nested class)
                    link(f, outer)
                    continue
                decl = re.compile(rf"\b(?:fun|val|var|class|interface|object|typealias|enum class)\s+(?:<[^>]*>\s*)?"
                                  rf"(?:[\w.]+\.)?{re.escape(name)}\b")
                link(f, [g for g in names["jvm"].get(head, []) if decl.search(srcs.get(g, ""))])
            continue
        if ext == ".cs":
            methods.setdefault("C#", "built-in scan of using lines matched to namespace declarations (same-namespace use is not seen)")
            for imp in CS_USING.findall(srcs.get(f, "")):
                link(f, names["cs"].get(imp, []))
            continue
        if ext == ".php":
            methods.setdefault("PHP", "built-in scan of use lines matched to namespace declarations, and require/include "
                                      "of literal paths (same-namespace use is not seen)")
            src = srcs.get(f, "")
            for base, group in PHP_USE.findall(src):
                for item in (group.split(",") if group else [""]):
                    item = re.split(r"\s+as\s+", item.strip())[0].strip("\\ ")
                    full = base + ("\\" + item if item else "")
                    hit = names["php"].get(full) or (names["php"].get(full.rsplit("\\", 1)[0]) if "\\" in full else None)
                    link(f, hit or [])
            for spec in PHP_INC.findall(src):
                rel = spec.lstrip("/")
                link(f, next((c for c in (_norm(str(PurePosixPath(f).parent / rel)), _norm(rel)) if c in fileset), ""))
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
            cfg = _nearest(ts_cfgs, f)
            if cfg and "path aliases" not in methods["JS/TS"]:
                methods["JS/TS"] = (js_note.replace("built-in scan used", "built-in scan used, with path aliases from "
                                                    "tsconfig/jsconfig") if js_note else
                                    "built-in scan, with path aliases from tsconfig/jsconfig "
                                    "(install dependency-cruiser in the repo for exact links)")
            for spec in draft.JS_IMPORT.findall(src):
                if spec.startswith("."):
                    link(f, _js_file(_norm(str(PurePosixPath(f).parent / spec)), fileset) or "")
                elif cfg:
                    link(f, _ts_alias(spec, cfg, fileset) or "")
        elif ext == ".go" and go_mod:
            methods.setdefault("Go", "built-in scan of go.mod module paths")
            imps = GO_IMPORT_ONE.findall(src)
            for block in GO_IMPORT_BLOCK.findall(src):
                imps += re.findall(r'"([^"]+)"', block)
            for imp in imps:
                if imp.startswith(go_mod + "/"):
                    link(f, go_dirs.get(imp[len(go_mod) + 1:], []))
        elif ext == ".rs":
            methods.setdefault("Rust", "built-in scan of mod declarations and crate::/super::/self:: paths, "
                                       "and use of the workspace's own crates")
            for hit in _rust_links(f, src, rust, fileset):
                link(f, hit)
        elif ext == ".rb":
            methods.setdefault("Ruby", "built-in scan of require_relative (and require of files under lib/)")
            for rel, spec in RB_REQ.findall(src):
                spec = spec if spec.endswith(".rb") else spec + ".rb"
                cands = [_norm(str(PurePosixPath(f).parent / spec))] if rel else ["lib/" + spec, spec]
                link(f, next((c for c in cands if c in fileset), ""))
        elif ext == ".dart":
            methods.setdefault("Dart", "built-in scan of relative imports and package: imports of the repo's own packages")
            for spec in DART_DIR.findall(src):
                if spec.startswith("package:"):
                    pkg, _, rest = spec[len("package:"):].partition("/")
                    if pkg in dart_pkgs:
                        link(f, next((c for c in [_norm(f"{dart_pkgs[pkg]}/lib/{rest}")] if c in fileset), ""))
                elif ":" not in spec:
                    link(f, next((c for c in [_norm(str(PurePosixPath(f).parent / spec))] if c in fileset), ""))
        elif ext in C_EXT:
            methods.setdefault("C/C++", 'built-in scan of #include "..." lines, resolved next to the file, then by file name')
            for spec in C_INC.findall(src):
                link(f, _c_resolve(f, spec, fileset, by_name) or "")
    return sorted(pairs), methods


def _norm(path: str) -> str:
    """A repo-relative POSIX path with `.` and `..` folded away."""
    out: list[str] = []
    for part in path.split("/"):
        if part == "..":
            if out:
                out.pop()
        elif part not in ("", "."):
            out.append(part)
    return "/".join(out)


def _js_file(base: str, fileset: set[str]) -> str | None:
    for e in JS_TRY:
        if base + e in fileset:
            return base + e
    if base.endswith((".js", ".jsx", ".mjs")):  # TypeScript's ESM style: `./x.js` names x.ts
        stem = base.rsplit(".", 1)[0]
        return next((stem + e for e in (".ts", ".tsx", ".mts") if stem + e in fileset), None)
    return None


def jsonc(text: str):
    """JSON with comments and trailing commas, as tsconfig.json allows."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            in_str = c != '"'
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


def _ts_options(root: Path, rel: str, seen: set[str]) -> dict:
    """compilerOptions paths and baseUrl from one config, following relative `extends` and `references`.

    Returns {"paths": [(pattern, [repo-relative targets])], "base": repo-relative baseUrl or None}."""
    out: dict = {"paths": [], "base": None}
    if rel in seen or len(seen) > 8:
        return out
    seen.add(rel)
    src = _read(root, rel)
    try:
        cfg = jsonc(src) if src else {}
    except ValueError:
        return out
    if not isinstance(cfg, dict):
        return out
    here = str(PurePosixPath(rel).parent)
    here = "" if here == "." else here
    ext = cfg.get("extends")
    for e in ([ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []):
        if isinstance(e, str) and e.startswith("."):
            p = _norm(f"{here}/{e}")
            parent = _ts_options(root, p if p.endswith(".json") else p + ".json", seen)
            out["paths"] = parent["paths"] or out["paths"]
            out["base"] = parent["base"] if parent["base"] is not None else out["base"]
    co = cfg.get("compilerOptions") or {}
    if isinstance(co.get("baseUrl"), str):
        out["base"] = _norm(f"{here}/{co['baseUrl']}")
    if isinstance(co.get("paths"), dict):
        anchor = out["base"] if out["base"] is not None else here
        out["paths"] = [(k, [_norm(f"{anchor}/{t}") for t in v if isinstance(t, str)])
                        for k, v in co["paths"].items() if isinstance(v, list)]
    for r in cfg.get("references") or []:  # a solution-style tsconfig.json keeps its aliases in tsconfig.app.json
        if isinstance(r, dict) and isinstance(r.get("path"), str) and not out["paths"]:
            p = _norm(f"{here}/{r['path']}")
            sub = _ts_options(root, p if p.endswith(".json") else p + "/tsconfig.json", seen)
            out["paths"] = sub["paths"]
            out["base"] = out["base"] if out["base"] is not None else sub["base"]
    return out


def _ts_configs(root: Path, files: list[str]) -> dict[str, dict]:
    """folder -> its tsconfig.json (else jsconfig.json) options, for every folder that has one."""
    out: dict[str, dict] = {}
    for name in ("jsconfig.json", "tsconfig.json"):  # tsconfig wins in a folder that has both
        for f in files:
            if PurePosixPath(f).name == name and "node_modules/" not in f:
                opts = _ts_options(root, f, set())
                if opts["paths"] or opts["base"] is not None:
                    d = str(PurePosixPath(f).parent)
                    out["" if d == "." else d] = opts
    return out


def _nearest(cfgs: dict[str, dict], f: str) -> dict | None:
    d = str(PurePosixPath(f).parent)
    d = "" if d == "." else d
    while True:
        if d in cfgs:
            return cfgs[d]
        if not d:
            return None
        d = str(PurePosixPath(d).parent)
        d = "" if d == "." else d


def _ts_alias(spec: str, cfg: dict, fileset: set[str]) -> str | None:
    """Resolve `@/x`-style imports through `paths`, then bare ones through `baseUrl` (only to files that exist)."""
    best = None
    for pat, targets in cfg["paths"]:
        if "*" in pat:
            pre, _, post = pat.partition("*")
            if spec.startswith(pre) and spec.endswith(post) and len(spec) >= len(pre) + len(post):
                if best is None or len(pre) > best[0]:
                    best = (len(pre), [t.replace("*", spec[len(pre):len(spec) - len(post)], 1) for t in targets])
        elif spec == pat:
            best = (len(pat) + 1, targets)
            break
    for t in (best[1] if best else []):
        hit = _js_file(t, fileset)
        if hit:
            return hit
    if cfg["base"] is not None:
        return _js_file(_norm(f"{cfg['base']}/{spec}"), fileset)
    return None


def _rust_crates(root: Path, files: list[str], fileset: set[str]) -> dict:
    """Crate roots (folders holding lib.rs or main.rs) and the workspace's own crate names -> their root folder."""
    roots = {str(PurePosixPath(f).parent) for f in files if PurePosixPath(f).name in ("lib.rs", "main.rs")}
    named: dict[str, str] = {}
    for f in files:
        if PurePosixPath(f).name == "Cargo.toml":
            src = _read(root, f) or ""
            m = re.search(r'^\[package\][^\[]*?^\s*name\s*=\s*"([^"]+)"', src, re.M | re.S)
            d = str(PurePosixPath(f).parent)
            src_dir = _norm(f"{'' if d == '.' else d}/src")
            if m and f"{src_dir}/lib.rs" in fileset:
                named[m.group(1).replace("-", "_")] = src_dir
    return {"roots": roots, "named": named}


def _rust_resolve(root_dir: str, segs: list[str], fileset: set[str]) -> str | None:
    for i in range(len(segs), 0, -1):
        base = "/".join([root_dir] * bool(root_dir) + segs[:i])
        for c in (base + ".rs", base + "/mod.rs"):
            if c in fileset:
                return c
    return next((c for c in (f"{root_dir}/lib.rs", f"{root_dir}/main.rs") if c in fileset), None)


def _rust_links(f: str, src: str, rust: dict, fileset: set[str]) -> list[str]:
    d = str(PurePosixPath(f).parent)
    croot = None
    while True:
        if d in rust["roots"]:
            croot = d
            break
        if d in (".", ""):
            break
        d = str(PurePosixPath(d).parent)
    out = []
    if croot is not None:
        rel = f[len(croot) + 1:] if croot not in (".", "") else f
        segs = rel[:-3].split("/")
        if segs[-1] == "mod" or rel in ("lib.rs", "main.rs"):
            segs = segs[:-1] if segs[-1] == "mod" else []
        rd = "" if croot == "." else croot
        for name in RUST_MOD.findall(src):
            out.append(_rust_resolve(rd, segs + [name], fileset))
        for head, tail, group in RUST_PATH.findall(src):
            if not tail and not group:
                continue
            path = [p for p in tail.split("::") if p]
            base = [] if head == "crate" else segs if head == "self" else segs[:-1]
            while path and path[0] == "super":
                base, path = base[:-1], path[1:]
            items = [m.group(1).split("::") for it in (group.split(",") if group else [""])
                     if (m := re.match(r"\s*(\w+(?:::\w+)*)", it))] or [[]]
            for item in items:
                out.append(_rust_resolve(rd, base + path + [x for x in item if x != "self"], fileset))
    for name, tail in RUST_USE.findall(src):
        if name in rust["named"] and name not in RUST_LOCAL and rust["named"][name] != croot:
            out.append(_rust_resolve(rust["named"][name], [p for p in tail.split("::") if p], fileset))
    return [o for o in out if o]


def _dart_packages(root: Path, files: list[str]) -> dict[str, str]:
    out = {}
    for f in files:
        if PurePosixPath(f).name == "pubspec.yaml":
            m = re.search(r"""^name:\s*['"]?(\w+)""", _read(root, f) or "", re.M)
            if m:
                d = str(PurePosixPath(f).parent)
                out[m.group(1)] = "" if d == "." else d
    return out


def _c_resolve(f: str, spec: str, fileset: set[str], by_name: dict[str, list[str]]) -> str | None:
    near = _norm(str(PurePosixPath(f).parent / spec))
    if near in fileset:
        return near
    cands = [c for c in by_name.get(PurePosixPath(spec).name, []) if c == spec or c.endswith("/" + spec)]
    if not cands:
        return None
    here = PurePosixPath(f).parts
    def shared(c: str) -> int:
        n = 0
        for a, b in zip(here, PurePosixPath(c).parts):
            if a != b:
                break
            n += 1
        return n
    return max(sorted(cands), key=shared)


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
        m = re.search(r"^module\s+(\S+)", T.read(root / "go.mod"), re.M)
        return m.group(1) if m else None
    return None


DEPCRUISE_CONFIGS = (".dependency-cruiser.js", ".dependency-cruiser.cjs", ".dependency-cruiser.mjs", ".dependency-cruiser.json")


def _depcruise(root: Path, fileset: set[str], pairs: set) -> tuple[bool, str]:
    """Use dependency-cruiser's JSON when the repo has it installed. Never downloads anything, never writes in the repo.

    Returns (used, note). The repo's own config is used when it has one; otherwise a temporary config that only
    points at tsconfig.json (so path aliases resolve) and stops at node_modules. An empty result is not trusted."""
    exe = shutil.which("depcruise", path=str(root / "node_modules" / ".bin"))     # npm makes a .cmd beside it on Windows
    if not exe:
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
            T.write(cfg, "module.exports = " + json.dumps({"options": opts}) + ";\n")
        try:
            out = subprocess.run([exe, "--config", str(cfg), "--output-type", "json", *targets], cwd=root,
                                 capture_output=True, **T.TEXT, timeout=180)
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
    data = T.load_json(HERE / "services.json")["services"]
    if extra and extra.exists():
        with contextlib.suppress(OSError, ValueError):
            data = T.load_json(extra).get("services", []) + data
    return data


def _pkg_match(name: str, pats: list[str]) -> bool:
    for p in pats:
        if p.endswith(("/", ".", "\\", "::")) and name.startswith(p):  # a prefix: Go path, JVM/.NET or PHP namespace
            return True
        if "*" in p and fnmatch.fnmatchcase(name, p):
            return True
        if name == p or name.lower() == p.lower():
            return True
    return False


def imported_packages(src: str, ext: str) -> set[str]:
    """Names of outside packages a file imports (top-level for Python, package for JS, path for Go, namespace for
    JVM/.NET/PHP with a trailing separator, crate for Rust, gem for Ruby, package for Dart)."""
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
    elif ext == ".cs":
        for ns in CS_USING.findall(src):
            out |= {ns, ns + "."}
    elif ext == ".php":
        for base, group in PHP_USE.findall(src):
            out.add(base + "\\")
    elif ext == ".rs":
        out |= {name for name, _ in RUST_USE.findall(src) if name not in RUST_LOCAL}
    elif ext == ".rb":
        for rel, spec in RB_REQ.findall(src):
            if not rel:
                out |= {spec, spec.split("/")[0], spec + "/"}
    elif ext == ".dart":
        out |= {spec[len("package:"):].split("/")[0] for spec in DART_DIR.findall(src) if spec.startswith("package:")}
    return out


def manifest_packages(root: Path, files: list[str]) -> set[str]:
    """Package names declared in dependency manifests (repo level: evidence is only 'possible')."""
    out: set[str] = set()
    for f in files:
        name = PurePosixPath(f).name
        src = None
        if name in ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "Pipfile", "build.gradle", "build.gradle.kts",
                    "pom.xml", "libs.versions.toml", "Cargo.toml", "Gemfile", "composer.json", "pubspec.yaml",
                    "Directory.Packages.props", "packages.config") or name.endswith(".csproj") or (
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
        elif name == "Cargo.toml":
            section = ""
            for line in src.splitlines():
                h = re.match(r"^\s*\[([^\]]+)\]", line)
                if h:
                    section = h.group(1)
                    dep = re.match(r"(?:.*\.)?(?:dev-|build-)?dependencies\.([\w-]+)$", section)
                    if dep:
                        out |= {dep.group(1), dep.group(1).replace("-", "_")}
                    continue
                k = re.match(r"^\s*([\w-]+)\s*=", line)
                if k and re.search(r"(?:^|\.)(?:dev-|build-)?dependencies$", section):
                    out |= {k.group(1), k.group(1).replace("-", "_")}
        elif name.endswith(".csproj") or name in ("Directory.Packages.props", "packages.config"):
            out |= set(re.findall(r"""<(?:PackageReference|PackageVersion)\s+Include\s*=\s*["']([^"']+)["']""", src))
            out |= set(re.findall(r"""<package\s+id\s*=\s*["']([^"']+)["']""", src))
        elif name == "Gemfile":
            out |= set(re.findall(r"""^\s*gem\s+['"]([^'"]+)['"]""", src, re.M))
        elif name == "composer.json":
            with contextlib.suppress(ValueError):
                d = json.loads(src)
                for k in ("require", "require-dev"):
                    out |= {x for x in (d.get(k) or {}) if "/" in x}
        elif name == "pubspec.yaml":
            section = ""
            for line in src.splitlines():
                top = re.match(r"^(\w+):", line)
                if top:
                    section = top.group(1)
                    continue
                k = re.match(r"^  (\w+):", line)
                if k and section in ("dependencies", "dev_dependencies", "dependency_overrides"):
                    out.add(k.group(1))
        elif name == "go.mod":
            out |= {m + "/" for m in re.findall(r"^\s*(?:require\s+)?([\w.-]+\.[\w.-]+/\S+)\s+v", src, re.M)}
        else:
            for line in src.splitlines():
                m = re.match(r"""^\s*["']?([A-Za-z0-9][A-Za-z0-9._-]*)""", line)
                if m and not line.lstrip().startswith(("#", "[")) and "=" not in line.split(m.group(1))[0]:
                    out.add(m.group(1))
                    out.add(m.group(1).replace("-", "_"))
    return out


def used_as(svc: dict, token: str) -> str | None:
    """The kind `uses_as` in services.json gives this evidence: an address (or one under it), or a package
    or setting name that starts with one of the listed prefixes."""
    t = token.rstrip("/")
    for kind, marks in (svc.get("uses_as") or {}).items():
        if any(t == m or t.startswith(m) or t.endswith("." + m) for m in marks):
            return kind
    return "any" if svc.get("uses_as") else None  # a service of several products, and this names none of them


def use_kind(own: str, marks: set) -> str:
    """One Component's use of a service: the product its evidence names when there is one, `any` when the
    service has several products and the evidence names none (the arrow then says only "uses"), else the
    service's own kind."""
    named = {m for m in marks if m and m != "any"}
    if len(named) == 1:
        return named.pop()
    return "any" if not named and "any" in marks else own


def find_services(root: Path, files: list[str], owned: dict[str, list[str]], services: list[dict]) -> list[dict]:
    """Each Outside service found, with the Components that use it and the evidence for each."""
    comp_of = {f: c for c, fs in owned.items() for f in fs}
    found: dict[str, dict] = {}

    def note(svc: dict, comp: str | None, kind: str, what: str, token: str = "") -> None:
        s = found.setdefault(svc["name"], {"name": svc["name"], "kind": svc["kind"], "uses": {}, "possible": []})
        if comp is None:
            if what not in s["possible"]:
                s["possible"].append(what)
            return
        ev = s["uses"].setdefault(comp, [])
        if len(ev) < 6 and (kind, what) not in [(e["kind"], e["what"]) for e in ev]:
            ev.append({"kind": kind, "what": what, "as": used_as(svc, token)})

    env_files = [f for f in files if PurePosixPath(f).name.startswith(".env") or PurePosixPath(f).name in ("env.example", "example.env")]
    for f in files:
        ext = PurePosixPath(f).suffix
        if ext not in SOURCE_EXT and f not in env_files:
            continue
        src = _read(root, f)
        if src is None:
            continue
        comp = comp_of.get(f)
        pk = imported_packages(src, ext) if ext in CODE_EXT else set()
        envs = set(ENV_FILE_RE.findall(src)) if f in env_files else {m for rx in ENV_RES for m in rx.findall(src)}
        hosts = {h.lower() for h in HOST_RE.findall(src)} if ext in SOURCE_EXT else set()
        owner = {}  # each address belongs to the service with the most specific match (fcm.googleapis.com is Firebase)
        for h in hosts:
            best = max(((len(x), s["name"]) for s in services for x in s.get("hosts", []) if h == x or h.endswith("." + x)),
                       default=None)
            if best:
                owner[h] = best[1]
        for svc in services:
            # the most specific name (firebase/firestore over firebase) says which product is used
            hit = max((p for p in sorted(pk) if _pkg_match(p, svc.get("packages", []))), key=len, default=None)
            if hit:
                note(svc, comp, "import", f"{f} imports {hit.rstrip('/')}", hit)
            ev = next((e for e in sorted(envs) if any(e.startswith(x) for x in svc.get("env", []))), None)
            if ev:
                note(svc, comp, "setting", f"{f} reads {ev}", ev)
            h = next((h for h in sorted(hosts) if owner.get(h) == svc["name"]), None)
            if h:
                note(svc, comp, "address", f"{f} calls {h}", h)
    declared = manifest_packages(root, files)
    for svc in services:
        hit = next((p for p in sorted(declared) if _pkg_match(p, svc.get("packages", []))), None)
        if hit:
            note(svc, None, "manifest", f"{hit.rstrip('/')} is listed in a dependency manifest")
    out = []
    for s in found.values():
        # a use reads as the product its evidence names (Firebase push: messaging), when all of it agrees
        s["uses"] = [{"component": c, "evidence": [{k: v for k, v in e.items() if k != "as"} for e in ev],
                      "kind": use_kind(s["kind"], {e["as"] for e in ev})} for c, ev in sorted(s["uses"].items())]
        named = {u["kind"] for u in s["uses"]} - {"any"}
        if len(named) == 1:
            s["kind"] = named.pop()  # the one product the code names decides the box (push is not a data store)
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
          flows: list[dict] | None = None, cfg: dict | None = None, tags: list[dict] | None = None) -> dict:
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
    import cited as cited_mod
    comps = {c["name"]: c for c in m["components"]}
    cited_links = []
    for e in m["edges"]:
        ev = cited_mod.parse(e.get("evidence", ""))
        if ev:
            status, cites, reason = cited_mod.check(root, ev, e["from"], e["to"], comps, comp_of, owned, strict=False)
            cited_links.append({"from": e["from"], "to": e["to"], "label": e.get("label", ""), "status": status,
                                "reason": reason, "evidence": cited_mod.render(cites, ev["literal"])})
    data = {
        "methods": methods or {"code": "no code in a language weave reads was found; links come from the Weave map only"},
        "pairs": pairs,
        "code_edges": [{"from": a, "to": b, "count": n, "examples": examples[(a, b)]} for (a, b), n in sorted(code_edges.items())],
        "services": services,
        "coupling": couples[:400],
        "comp_coupling": sorted(comp_couple.values(), key=lambda x: (-x["degree"], x["a"], x["b"])),
        "tests": tests,
        "cited": cited_links,
        "tags": tags or [],   # Component → an Area whose Decisions it cites (ADR-0028)
    }
    data["impact"] = {c["name"]: impact(data, m, owned, owned.get(c["name"], []), flows or [], start_comps=[c["name"]])
                      for c in m["components"]}
    data["inside"] = {c["name"]: inside(c["name"], owned.get(c["name"], []), pairs) for c in m["components"]}
    data["frames"] = draft.frames(m, root)
    data["dot"] = map_dot(m, data, data["frames"])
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
    # the Weave map's own edges: a Component that uses a changed one. A Cited link counts both ways, with its lines
    # as the reason; one whose lines no longer show it counts for nothing (ADR-0017).
    cited = {(x["from"], x["to"]): x for x in data.get("cited", [])}
    for e in m["edges"]:
        cx = cited.get((e["from"], e["to"]))
        if cx and cx["status"] == "stale":
            continue
        ends = [(e["from"], e["to"])] + ([(e["to"], e["from"])] if cx else [])
        for there, here in ends:
            if here in starts and there not in starts:
                why = (f"{e['from']} → {e['to']}, found by a model reading the code: {cx['evidence']}" if cx else
                       f"the Weave map says {e['from']} uses {e['to']}" + (f" ({e['label']})" if e.get("label") else ""))
                add("c:" + there, "must", "component", there, why)
    for x in data.get("tags", []):
        if x["to"] in starts and x["from"] not in starts:
            add("c:" + x["from"], "should", "component", x["from"], f"{x['label']} at {', '.join(x['evidence'][:3])}")
    deployed(m, starts, add)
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


def _said(evidence: str) -> str:
    """A table row's evidence in words: what loom read, or the line a model cited."""
    e = evidence.strip()
    if e.lower().startswith("read:"):
        return "read from " + e[5:].strip()
    if e.lower().startswith("cited:"):
        return "found by a model reading " + e[6:].strip()
    return f"your row: {e}" if e else "your row in the Weave map"


def deployed(m: dict, starts: list[str], add) -> None:
    """Impact through where things run (ADR-0020 Stage B), both ways. A change to the Component that defines a Node
    reaches that Node, the Nodes inside it, and every Component running on them; a Component's own Impact names the
    Nodes it runs on and the Component that defines each. A stale cited row counts for nothing."""
    ns = [n for n in m.get("nodes", []) if not n.get("stale")]
    rs = [r for r in m.get("runs_on", []) if not r.get("stale")]
    if not ns:
        return
    by = {n["name"]: n for n in ns}
    kids: dict[str, list[str]] = defaultdict(list)
    for n in ns:
        if n["inside"] in by:
            kids[n["inside"]].append(n["name"])
    for n in ns:
        if n["defined_by"] not in starts:
            continue
        add("n:" + n["name"], "must", "node", n["name"], f"{n['defined_by']} defines it ({_said(n['evidence'])})")
        under, q = {n["name"]: 0}, deque([n["name"]])
        while q:
            cur = q.popleft()
            for k in kids.get(cur, []):
                if k not in under:
                    under[k] = under[cur] + 1
                    q.append(k)
                    add("n:" + k, "should", "node", k, f"inside {cur}, which {n['defined_by']} defines")
        for r in rs:
            if r["node"] in under and r["component"] not in starts:
                where = r["node"] if r["node"] == n["name"] else f"{r['node']}, inside {n['name']}"
                add("c:" + r["component"], "must" if under[r["node"]] == 0 else "should", "component", r["component"],
                    f"runs on {where}, which {n['defined_by']} defines ({_said(r['evidence'])})")
    for r in rs:
        if r["component"] not in starts or r["node"] not in by:
            continue
        nd = by[r["node"]]
        add("n:" + nd["name"], "fyi", "node", nd["name"], f"{r['component']} runs on it ({_said(r['evidence'])})")
        if nd["defined_by"] and nd["defined_by"] not in starts:
            add("c:" + nd["defined_by"], "fyi", "component", nd["defined_by"],
                f"defines {nd['name']}, where {r['component']} runs ({_said(nd['evidence'])})")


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


DOT_SHAPE = {"code": "box", "infra": "box3d", "data": "cylinder", "doc": "note", "area": "folder"}  # ADR-0020: shape shows the Type
SVC_VERB = {"data": "stores data in", "payments": "takes payments via", "ai": "asks", "email": "sends email via",
            "messaging": "sends messages via", "auth": "signs users in via", "monitoring": "reports to",
            "analytics": "reports to", "cloud": "calls", "api": "calls"}  # the map and the Deployment picture share them;
# using a cloud's API isn't running on it: where a Component runs is the Runs on table's job (ADR-0020)


def service_verb(m: dict, use: dict, svc: dict, verbs: dict | None = None) -> str:
    """The words on an arrow to an Outside service: the Edges table's label for that pair when the user or
    the mapper wrote one, else the verb for what the code uses it for."""
    row = next((e for e in m.get("edges", []) if e["from"] == use["component"] and e["to"] == svc["name"]
                and e.get("label")), None)
    if row:
        return row["label"]
    kind = use.get("kind") or svc["kind"]
    return (verbs or {}).get(kind) or SVC_VERB.get(kind, "uses")


def map_dot(m: dict, data: dict, framed: list[dict] | None = None) -> str:
    """One graph for every Lens, so Components never move: lenses only show or hide edges by class.

    Shape shows a Component's Type and colour stays for state (ADR-0020). Each repo's Components sit in one
    dotted frame, and Outside services sit outside every frame."""
    ids = {c["name"]: f"c{i + 1}" for i, c in enumerate(m["components"])}
    out = ["digraph weave {", HEAD.rstrip("\n")]
    framed = framed if framed is not None else draft.frames(m)
    by = {c["name"]: c for c in m["components"]}
    for i, fr in enumerate(framed):
        out.append(f'  subgraph cluster_r{i + 1} {{ id={_q("r-" + str(i + 1))}; class="repo"; label={_q(fr["name"])}; '
                   'labeljust=l; style="dotted,rounded"; color="#8a8a8a"; fontsize=10; margin=14;')
        for n in fr["components"]:
            c = by[n]
            planned = c.get("status") == "planned"
            typ = c.get("type", "code") if c.get("type", "code") in DOT_SHAPE else "code"
            style = ("rounded," if typ == "code" else "") + ("dashed," if planned else "") + "filled"
            label = (f'<<b>{_h(_cut(c["name"], 30))}</b><br/><font point-size="8" color="#8a8a8a">{typ}</font>'
                     f'<br/><font point-size="9">{_h(_cut(c.get("purpose", ""), 40))}</font>>')
            out.append(f'    {ids[n]} [id={_q("n-" + ids[n])}, class={_q("comp type-" + typ + (" planned" if planned else ""))}, '
                       f'shape={DOT_SHAPE[typ]}, style="{style}", label={label}, '
                       f'tooltip={_q(c["name"] + " (" + typ + "): " + c.get("purpose", ""))}];')
        out.append("  }")
    sids = {}
    for i, s in enumerate(data["services"]):
        sid = sids[s["name"]] = f"s{i + 1}"
        shape = "cylinder" if s["kind"] == "data" else "hexagon"
        cls = f"svc kind-{s['kind']}" + (" possible" if s["status"] == "possible" else "")
        out.append(f'  {sid} [id={_q("n-" + sid)}, class={_q(cls)}, shape={shape}, style="filled{",dashed" if s["status"] == "possible" else ""}", '
                   f'label={_q(_cut(s["name"], 28))}, tooltip={_q(s["name"] + " (" + s["kind"] + ")" + (" · possible" if s["status"] == "possible" else ""))}];')
    cited = {(x["from"], x["to"]): x for x in data.get("cited", [])}
    mapped = {(e["from"], e["to"]): e for e in m["edges"] if e["from"] in ids and e["to"] in ids
              and cited.get((e["from"], e["to"]), {}).get("status") != "stale"}
    code = {(e["from"], e["to"]): e for e in data["code_edges"] if e["from"] in ids and e["to"] in ids}
    tags = {(e["from"], e["to"]): e for e in data.get("tags", []) if e["from"] in ids and e["to"] in ids}
    order = list(ids)
    done: set = set()
    for k in sorted(set(mapped) | set(code) | set(tags), key=lambda k: (order.index(k[0]), order.index(k[1]))):
        if k in done:
            continue
        done.add(k)  # a two-way exchange is two Edges, never one double-headed arrow (ADR-0020)
        es = [x for x in (mapped.get(k),) if x]
        cs = [x for x in (code.get(k),) if x]
        cx = [cited[(x["from"], x["to"])] for x in es if (x["from"], x["to"]) in cited]
        cls = "uses" + (" map" if es else "") + (" code" if cs else "") + (" cited" if cx else "") + (" tag" if k in tags else "")
        words = [x["label"] for x in es if x.get("label")]
        if k in tags and not words:
            words = [tags[k]["label"]]
        label = " / ".join(dict.fromkeys(words))  # stored words only; counts go in the hover text
        n = sum(x["count"] for x in cs)
        def said(x: dict) -> str:
            c = cited.get((x["from"], x["to"]))
            if c:
                return f"{x['from']} → {x['to']}, found by a model reading the code: {c['evidence']}"
            if (x["from"], x["to"]) in code:
                return f"the Weave map: {x['from']} → {x['to']}"
            return f"the Weave map says {x['from']} → {x['to']}, with no evidence in the code"
        tip = "; ".join([said(x) for x in es]
                        + [f"{x['from']} imports {x['to']} {x['count']}×" for x in cs] + [ex for x in cs for ex in x.get("examples", [])[:2]]
                        + ([f"{k[0]} {tags[k]['label']}: {', '.join(tags[k]['evidence'])}"] if k in tags else []))
        width = 1 + min(2.5, (n ** 0.5) / 4) if n else 1
        out.append(f'  {ids[k[0]]} -> {ids[k[1]]} [id={_q("e-" + ids[k[0]] + "-" + ids[k[1]])}, class={_q(cls)}, '
                   f'label={_q(_cut(label, 30))}, tooltip={_q(tip)}, penwidth={width:.2f}'
                   + (", arrowhead=onormal, arrowtail=onormal" if cx and not cs else "") + "];")
    for s in data["services"]:
        for u in s["uses"]:
            if u["component"] in ids:
                tip = "; ".join(e["what"] for e in u["evidence"][:3])
                verb = service_verb(m, u, s)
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
        if it["kind"] == "node":
            return f"- [ ] Node **{it['name']}** still runs as it should: {why}."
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
