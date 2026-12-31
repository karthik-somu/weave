"""workspace: one hub git repo holding weave state for child git repos (ADR-0011).

A hub declares its children in .orchestrator/config.toml:

    [workspace]
    repos = { "infra" = "northwind-infra" }   # name = folder inside the hub
    records = "own"                          # each repo keeps its own .orchestrator/ (ADR-0035); without it, the hub
                                             # holds every record (ADR-0011)

Every path weave stores is hub-relative: a child's file is its own path prefixed with the child's folder
(`northwind-infra/stacks/edge/compose.yml`). This module lists files and runs the few git questions weave
asks (what changed since a stamp, what is dirty, what a file looked like) across the hub and every child,
translating paths on the way in and out. A stamp's commit names one commit per repo:
`hub@1a2b3c4+infra@5d6e7f8`. Without a [workspace] table every function is the plain single-repo call.
"""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import threading
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import system
import textio as T

HUB = "hub"
WINDOWS = os.name == "nt"
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


class WorkspaceError(Exception):
    pass


def put(path: Path, text: str) -> None:
    """Write a file in one step, so a reader that holds no lock sees the old text or the new, never half of it.
    The `*.tmp` beside it is gitignored in a record and no `*.md` or `*.json` glob finds it."""
    path = path.resolve() if path.is_symlink() else path
    tmp = path.with_name(f".{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        T.write(tmp, text)
        if path.exists():
            shutil.copymode(path, tmp)
        for left in range(40, -1, -1):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:        # Windows refuses while another process has the file open; readers close it at once
                if not WINDOWS or not left:
                    raise
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Repo:
    name: str          # HUB for the hub itself
    path: Path         # absolute
    prefix: str        # "" for the hub, "northwind-infra/" for a child
    settings: dict = field(default_factory=dict, compare=False, hash=False)  # [workspace.<name>]

    @property
    def is_hub(self) -> bool:
        return self.name == HUB


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    import errand            # it needs this module first
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, env=errand.git_env(["git", *args], cwd), **T.TEXT)


_CFG: dict[tuple, dict | None] = {}


def config(root: Path) -> dict | None:
    """The [workspace] table, or None in single-repo mode. Re-read whenever config.toml changes."""
    dot = Path(root) / ".git"
    if dot.is_file() and "/worktrees/" in T.read(dot, "ignore").replace("\\", "/"):
        return None   # a worktree of the hub holds the committed config, but none of the child repos (a submodule may)
    p = Path(root) / ".orchestrator" / "config.toml"
    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p), st.st_mtime_ns, st.st_size)
    if key not in _CFG:
        try:
            ws = T.load_toml(p).get("workspace")
        except (OSError, tomllib.TOMLDecodeError):
            ws = None
        _CFG[key] = ws if isinstance(ws, dict) and "repos" in ws else None
    return _CFG[key]


def is_workspace(root: Path) -> bool:
    return config(root) is not None


def own_records(root: Path) -> bool:
    """A Hub whose Child repos each hold their own record (ADR-0035)."""
    return (config(root) or {}).get("records") == "own"


def absent(root: Path) -> list[str]:
    """Child repos a Hub with own records names that aren't in this clone. The others work without them."""
    if not own_records(root):
        return []
    repos = config(root).get("repos")
    return [f"{n} ({f})" for n, f in repos.items() if isinstance(f, str) and not (Path(root) / f / ".git").exists()] \
        if isinstance(repos, dict) else []


def forget() -> None:
    """After a config file was written: read the Child repos and their settings again."""
    _CFG.clear()
    _KIDS.clear()


def _own_settings(path: Path) -> dict:
    """What [workspace.<name>] says in an ADR-0011 Hub, from a Child repo's own config."""
    try:
        c = T.load_toml(path / ".orchestrator" / "config.toml")
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    keys = {"base": "git", "worktree_dir": "git", "suite": "verify", "test_globs": "verify", "setup": "worktree", "env": "run", "env_allow": "run"}
    return {k: c[t][k] for k, t in keys.items() if isinstance(c.get(t), dict) and k in c[t]}


def hub(root: Path) -> Repo:
    return Repo(HUB, Path(root), "")


def children(root: Path) -> list[Repo]:
    """The declared child repos, checked: each a git repo in its own folder inside the hub."""
    ws = config(root)
    if ws is None:
        return []
    key = (str(root), id(ws))
    if key not in _KIDS:
        _KIDS[key] = _children(Path(root), ws)
    return list(_KIDS[key])


_KIDS: dict[tuple, list[Repo]] = {}


def _children(root: Path, ws: dict) -> list[Repo]:
    repos = ws.get("repos")
    if not isinstance(repos, dict) or not repos:
        raise WorkspaceError('[workspace] repos must name at least one child: repos = { "name" = "folder" }')
    out = []
    for name, rel in repos.items():
        if name in (HUB, "repos"):
            raise WorkspaceError(f"'{name}' is reserved; give that repo another name in [workspace] repos")
        if not NAME_RE.fullmatch(name):
            raise WorkspaceError(f"repo name '{name}' may use only letters, digits, '-' and '_'")
        if not isinstance(rel, str) or not rel.strip():
            raise WorkspaceError(f"repo '{name}': give its folder as a string")
        parts = PurePosixPath(rel.strip().replace("\\", "/")).parts
        parts = tuple(x for x in parts if x != ".")
        if not parts or PurePosixPath(rel).is_absolute() or ".." in parts or parts[0] == ".orchestrator":
            raise WorkspaceError(f"repo '{name}': '{rel}' must be a folder inside the group's folder")
        folder = "/".join(parts)
        path = Path(root) / folder
        if not (path / ".git").exists() and ws.get("records") == "own":
            continue
        if not (path / ".git").exists():
            raise WorkspaceError(f"repo '{name}': {path} is missing or is not a git repo")
        settings = ws.get(name) if isinstance(ws.get(name), dict) else {}
        if ws.get("records") == "own":
            settings = {**settings, **_own_settings(path)}
        out.append(Repo(name, path, folder + "/", settings))
    pre = sorted(r.prefix for r in out)
    for a, b in zip(pre, pre[1:]):
        if b.startswith(a):
            raise WorkspaceError(f"child folders may not nest: {a} holds {b}")
    return out


def repos(root: Path) -> list[Repo]:
    """The hub first, then each child. Single-repo mode: just the repo itself."""
    return [hub(root)] + children(root)


def named(root: Path, name: str) -> Repo | None:
    """A repo by its name, or by its folder."""
    name = name.strip().strip("`* ").rstrip("/")
    for r in repos(root):
        if name == r.name or (r.prefix and name == r.prefix.rstrip("/")):
            return r
    return None


def repo_for(root: Path, path: str, kids: list[Repo] | None = None) -> Repo:
    """The repo a hub-relative path (or glob) lives in."""
    kids = children(root) if kids is None else kids
    for r in kids:
        if path.startswith(r.prefix) or path == r.prefix.rstrip("/"):
            return r
    return hub(root)


def rel(root: Path, path: str) -> str:
    return path[len(repo_for(root, path).prefix):]


def top_dir(root: Path, path: str) -> str | None:
    """The top-level folder of a path within its own repo, hub-relative; None for a repo's top-level file."""
    r = repo_for(root, path)
    if r.prefix and own_records(root):
        return r.prefix.rstrip("/")   # the Hub's map is an overview: a Child repo is one box, and its own map has the rest
    rest = path[len(r.prefix):]
    return r.prefix + rest.split("/")[0] if "/" in rest else None


def _keep(r: Repo, f: str, kids: list[Repo]) -> bool:
    """A path a repo reports that is really its own: not weave's state, not a child seen from the hub."""
    if not f or f.startswith(".orchestrator/"):
        return False
    return not (r.is_hub and any(f.startswith(k.prefix) or f == k.prefix.rstrip("/") for k in kids))


def ls_files(root: Path) -> list[str]:
    """Tracked plus untracked-but-not-ignored files of the hub and every child, hub-relative, no .orchestrator/."""
    kids = children(root)
    out = set()
    for r in [hub(root)] + kids:
        res = _git(r.path, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        out |= {r.prefix + f for f in res.stdout.split("\0") if _keep(r, f, kids)}
    return [f for f in sorted(out) if (Path(root) / f).is_file()]


def head(root: Path) -> str:
    """The commit a stamp records: a short sha, or `hub@sha+name@sha` in a workspace ('' with no commits)."""
    if not is_workspace(root):
        r = _git(root, "rev-parse", "--short", "HEAD")
        return r.stdout.strip() if r.returncode == 0 else ""
    parts = []
    for r in repos(root):
        res = _git(r.path, "rev-parse", "--short", "HEAD")
        if res.returncode == 0:
            parts.append(f"{r.name}@{res.stdout.strip()}")
    return "+".join(parts)


def branch_head(root: Path, branch: str, rs: list[Repo]) -> str:
    """Like head(), for one branch name in the given repos (a Feature's branch)."""
    shas = []
    for r in rs:
        res = _git(r.path, "rev-parse", "--short", branch)
        shas.append((r, res.stdout.strip() if res.returncode == 0 else ""))
    if not is_workspace(root):
        return shas[0][1] if shas else ""
    return "+".join(f"{r.name}@{s}" for r, s in shas if s)


def commits(root: Path, token: str) -> list[tuple[Repo, str | None]]:
    """Each repo with the commit a stamp names for it (None: the stamp predates that repo)."""
    if not is_workspace(root):
        return [(hub(root), token)]
    rs = repos(root)
    if "@" not in token:  # stamped before workspace mode: the hub's own commit at most
        return [(rs[0], token)] + [(r, None) for r in rs[1:]]
    parts = dict(p.split("@", 1) for p in token.split("+") if "@" in p)
    return [(r, parts.get(r.name)) for r in rs]


def commit_ok(root: Path, token: str) -> bool:
    """Every commit the token names is still in its repo's history."""
    named_ = [(r, s) for r, s in commits(root, token) if s]
    return bool(named_) and all(
        _git(r.path, "cat-file", "-e", f"{s}^{{commit}}").returncode == 0 for r, s in named_)


def _select(root: Path, r: Repo, paths: list[str] | None, kids: list[Repo]) -> list[str] | None:
    if paths is None:
        return None
    return [p[len(r.prefix):] for p in paths if repo_for(root, p, kids) == r]


def changed(root: Path, token: str, added: bool = False, paths: list[str] | None = None) -> list[str]:
    """Files changed (or only added) between the stamp and HEAD, hub-relative. A repo the stamp doesn't name is all new."""
    kids = children(root)
    out = []
    for r, sha in commits(root, token):
        sel = _select(root, r, paths, kids)
        if sel == []:
            continue
        tail = ["--", *sel] if sel is not None else []
        if sha is None:
            res = _git(r.path, "ls-files", *tail)
        else:
            res = _git(r.path, "diff", "--name-only", *(["--diff-filter=A"] if added else []), sha, "HEAD", *tail)
        out += [r.prefix + f for f in res.stdout.split() if _keep(r, f, kids)]
    return out


def untracked(root: Path) -> list[str]:
    kids = children(root)
    out = []
    for r in [hub(root)] + kids:
        out += [r.prefix + f for f in _git(r.path, "ls-files", "--others", "--exclude-standard").stdout.split()
                if _keep(r, f, kids)]
    return out


def dirty(root: Path, paths: list[str] | None = None) -> list[str]:
    """Paths with uncommitted changes (`git status`), hub-relative; a rename reports its new name."""
    kids = children(root)
    out = []
    for r in [hub(root)] + kids:
        sel = _select(root, r, paths, kids)
        if sel == []:
            continue
        res = _git(r.path, "status", "--porcelain", *(["--", *sel] if sel is not None else []))
        for line in res.stdout.splitlines():
            f = line[3:].strip().split(" -> ")[-1]
            if _keep(r, f, kids):
                out.append(r.prefix + f)
    return out


def tree(root: Path, token: str, dirs_only: bool = False) -> list[str]:
    """Paths at the stamp: every file, or (dirs_only) each repo's top-level folders. Hub-relative."""
    kids = children(root)
    out = []
    for r, sha in commits(root, token):
        if not sha:
            continue
        args = ["ls-tree", "--name-only", "-d", sha] if dirs_only else ["ls-tree", "-r", "--name-only", sha]
        out += [r.prefix + f for f in _git(r.path, *args).stdout.split() if _keep(r, f, kids)]
    return out


def show(root: Path, token: str, path: str) -> str | None:
    """A file's text at the stamp, or None."""
    kids = children(root)
    r = repo_for(root, path, kids)
    sha = dict((x.name, s) for x, s in commits(root, token)).get(r.name)
    if not sha:
        return None
    res = _git(r.path, "show", f"{sha}:{path[len(r.prefix):]}")
    return res.stdout if res.returncode == 0 else None


def diff_text(root: Path, token: str, paths: list[str]) -> str:
    """`git diff <stamp> -- paths` across repos; in a workspace each repo's part is headed by its name."""
    kids = children(root)
    out = []
    for r, sha in commits(root, token):
        sel = _select(root, r, paths, kids)
        if not sha or not sel:
            continue
        text = _git(r.path, "diff", sha, "--", *sel).stdout
        if text and kids:
            text = f"# repo {r.name} (paths below are inside {r.prefix or 'the folder of the group of repos'})\n" + text
        out.append(text)
    return "".join(out)


def git_roots(root: Path) -> list[tuple[Path, str]]:
    """(folder, path prefix) for every repo whose history weave reads."""
    return [(r.path, r.prefix) for r in repos(root)]


def origin(r: Repo) -> str:
    res = _git(r.path, "remote", "get-url", "origin")
    return res.stdout.strip() if res.returncode == 0 else ""


def enclosing_hub(repo_root: Path) -> Path | None:
    """The hub that declares this repo as a child, looking upward from it."""
    repo_root = repo_root.resolve()
    for anc in repo_root.parents:
        if (anc / ".orchestrator" / "config.toml").exists():
            try:
                if any(r.path.resolve() == repo_root for r in children(anc)):
                    return anc
            except WorkspaceError:
                continue
    return None


# ---------------------------------------------------------------- repos that belong together (v0.20, ADR-0026)

SIBLING_FILES = {
    "compose": re.compile(r"^(?:docker-)?compose(?:[.-][\w-]+)?\.ya?ml$", re.I),
    "package.json": re.compile(r"^package\.json$"),
    "pyproject.toml": re.compile(r"^pyproject\.toml$"),
    "go.mod": re.compile(r"^go\.mod$"),
    "Cargo.toml": re.compile(r"^Cargo\.toml$"),
}
SIBLING_RE = {
    "compose": re.compile(r"^\s*(?:-\s*)?(?:build|context):\s*['\"]?(\.\.[^'\"\s#]*)"),
    "package.json": re.compile(r"\"(?:file|link):(\.\.[^\"]*)\""),
    "pyproject.toml": re.compile(r"\bpath\s*=\s*\"(\.\.[^\"]*)\"|@\s*file:(?://)?(\.\.[^\"\s;,]*)"),
    "go.mod": re.compile(r"=>\s*(\.\.\S*)"),
    "Cargo.toml": re.compile(r"\bpath\s*=\s*\"(\.\.[^\"]*)\""),
}
SKIP_DIRS = ("node_modules/", "vendor/", ".venv/", "venv/", "target/", "dist/", "build/")


def _git_top(path: Path, stop: Path) -> Path | None:
    """The git repo a path lies in, looking upward but not past `stop`."""
    p = path
    while True:
        if (p / ".git").exists():
            return p
        if p == stop or p.parent == p:
            return None
        p = p.parent


def siblings(root: Path) -> list[dict]:
    """Repos outside this one that its files point at with `../` paths: compose build contexts, `file:` and path
    dependencies in package.json, pyproject.toml, go.mod and Cargo.toml. Only targets that are git repos count.
    [{name, path, via}], one per repo, `via` citing the first file:line that points there."""
    root = Path(root).resolve()
    res = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    found: dict[Path, dict] = {}
    for f in res.stdout.split("\0"):
        if not f or any(f.startswith(d) or f"/{d}" in f for d in SKIP_DIRS):
            continue
        name = PurePosixPath(f).name
        kind = next((k for k, rx in SIBLING_FILES.items() if rx.match(name)), None)
        if not kind:
            continue
        try:
            lines = T.read(root / f, "replace").splitlines()
        except OSError:
            continue
        folder = (root / f).parent
        for n, line in enumerate(lines, 1):
            for m in SIBLING_RE[kind].finditer(line):
                rel = next((g for g in m.groups() if g), "")
                target = (folder / rel).resolve()
                if target == root or root in target.parents:
                    continue
                top = _git_top(target, root.parent)
                if top and top != root and top not in found:
                    found[top] = {"name": top.name, "path": str(top), "via": f"{f}:{n}"}
    return sorted(found.values(), key=lambda d: d["name"])


def _wt_dir(repo: Path) -> tuple[str, bool]:
    """A repo's worktree folder setting, relative to it, and whether the repo set it itself."""
    default = f"../{repo.name}.weave"
    p = repo / ".orchestrator" / "config.toml"
    try:
        raw = T.load_toml(p).get("git", {}).get("worktree_dir")
    except (OSError, tomllib.TOMLDecodeError):
        raw = None
    raw = (raw or default).replace("{repo}", repo.name)
    return raw, raw.rstrip("/") != default


def worktrees(repo: Path) -> list[Path]:
    """A repo's linked worktrees (not its main checkout)."""
    res = _git(repo, "worktree", "list", "--porcelain")
    paths = [Path(x[9:]) for x in res.stdout.splitlines() if x.startswith("worktree ")]
    return [p for p in paths[1:]]


def move_plan(repos: list[Path], parent: Path | None = None) -> dict:
    """The one-folder layout for repos that belong together (ADR-0026): where the hub is, the moves, the worktree
    repairs, the adopts, the .gitignore lines and the [workspace] table. Nothing is run here.

    The hub is the repos' common parent when it holds only them (and their `<repo>.weave` folders); otherwise
    `parent`, a folder the user names. Each repo's `../<repo>.weave` moves beside it, so it is the child's default
    worktree folder again; a custom worktree_dir is pinned under [workspace.<child>]."""
    repos = sorted({Path(r).resolve() for r in repos}, key=lambda p: p.name)
    names = [r.name for r in repos]
    common = repos[0].parent if repos and all(r.parent == repos[0].parent for r in repos) else None
    own = set(names) | {f"{n}.weave" for n in names}
    in_place = common is not None and parent is None and all(
        p.name in own or p.name.startswith(".") for p in common.iterdir())
    hub_dir = common if in_place else (Path(parent).expanduser().resolve() if parent else None)
    out = {"hub": str(hub_dir) if hub_dir else "", "in_place": in_place, "repos": [], "moves": [], "repairs": [],
           "adopts": [], "gitignore": [], "pins": {}, "notes": [], "hub_is_repo": bool(hub_dir and (hub_dir / ".git").exists())}
    if len(set(names)) != len(names):
        out["notes"].append("two repos share a folder name; rename one before moving them into one folder")
    for r in repos:
        dest = (hub_dir / r.name) if hub_dir else None
        raw, custom = _wt_dir(r)
        wt_old = (r / raw).resolve()
        wt_new = (dest / raw).resolve() if dest and not Path(raw).is_absolute() else wt_old
        moved_wts = []
        if dest and dest != r:
            out["moves"].append((str(r), str(dest)))
            if not custom and wt_old.exists():
                out["moves"].append((str(wt_old), str(wt_new)))
        for w in worktrees(r):
            new = w
            if dest and not custom:
                try:
                    new = wt_new / w.relative_to(wt_old)
                except ValueError:
                    pass
            moved_wts.append(str(new))
        if dest and dest != r and moved_wts:
            out["repairs"].append((str(dest), moved_wts))
        if custom:
            out["pins"][r.name] = raw
            if hub_dir and hub_dir not in (wt_new.parents if not Path(raw).is_absolute() else ()):
                out["notes"].append(f"{r.name}'s worktree_dir ({raw}) is outside the folder for these repos; it stays where it is")
        if (r / ".orchestrator").is_dir() and hub_dir and is_workspace(hub_dir) and not own_records(hub_dir):
            out["adopts"].append(r.name)      # an ADR-0011 hub takes its record; in any other hub it stays where it is
        out["gitignore"] += [f"/{r.name}/"] + ([] if custom else [f"/{r.name}.weave/"])
        out["repos"].append({"name": r.name, "from": str(r), "to": str(dest) if dest else ""})
    return out


def pin_lines(plan: dict) -> list[str]:
    """Where a repo's custom worktree folder is written after it joins the hub."""
    if plan["hub"] and is_workspace(Path(plan["hub"])) and not own_records(Path(plan["hub"])):
        return ["and keep each custom worktree folder under the child's table in .orchestrator/config.toml:"] + \
            [f"  [workspace.{n}] worktree_dir = {_json(v)}" for n, v in plan["pins"].items()]
    return ["and keep each custom worktree folder in that repo's own .orchestrator/config.toml, under [git]:"] + \
        [f"  {n}: worktree_dir = {_json(v)}" for n, v in plan["pins"].items()]


def plan_text(plan: dict, after_moves: bool = False) -> list[str]:
    """The plan as numbered steps; `after_moves` leaves out the moves and repairs (for what is left after --apply)."""
    hub = plan["hub"] or "<parent>"
    steps: list[list[str]] = []
    if not after_moves:
        if not plan["hub"]:
            steps.append(["Name a new parent folder for these repos (their common folder holds other things): "
                          "`weave settings repos plan --parent <folder> …`"])
        elif plan["in_place"]:
            steps.append([f"{hub} already holds them, so nothing moves."])
        else:
            steps.append([f"Move the repos, and each one's worktree folder, into {hub}:", f"     mkdir -p {system.quote(hub)}"]
                         + [f"     mv {system.quote(a)} {system.quote(b)}" for a, b in plan["moves"]])
        if plan["repairs"]:
            steps.append(["git records worktree paths as absolute paths, and both ends moved, so repair them:"]
                         + [f"     git -C {system.quote(r)} worktree repair {' '.join(system.quote(w) for w in ws)}" for r, ws in plan["repairs"]])
    if not plan["hub_is_repo"]:
        steps.append(["Make that folder a git repo, so weave's state has history (you run these; weave never does):",
                      f"     cd {system.quote(hub)} && git init",
                      "     add the .gitignore lines below, commit, and optionally create a remote for it "
                      "(for example on GitHub) and push"])
    steps.append(["Its .gitignore keeps the repos in it (and their worktrees) out of its history: "
                  + " ".join(plan["gitignore"])])
    pairs = " ".join(f"--repo {x['name']}={x['name']}" for x in plan["repos"])
    warp = [f"Set up the group of repos (one folder over several git repos that belong together): cd {system.quote(hub)} && weave settings project {pairs}"]
    if plan["pins"]:
        warp += ["   " + x for x in pin_lines(plan)]
    steps.append(warp)
    if plan["adopts"]:
        steps.append(["Move each repo's own weave state into the group's: "
                      + "; ".join(f"weave settings repos adopt {n}" for n in plan["adopts"])])
    out = []
    for i, lines in enumerate(steps, 1):
        out += [f"{i}. {lines[0]}", *lines[1:]]
    out += [f"note: {n}" for n in plan["notes"]]
    if plan["moves"]:
        out.append("note: Sessions of agents and IDEs opened on the old paths need reopening after the move.")
    return out


def _json(s: str) -> str:
    import json
    return json.dumps(s)
