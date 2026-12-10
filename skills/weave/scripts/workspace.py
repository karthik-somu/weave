"""workspace: one hub git repo holding weave state for child git repos (ADR-0011).

A hub declares its children in .orchestrator/config.toml:

    [workspace]
    repos = { "infra" = "northwind-infra" }   # name = folder inside the hub

Every path weave stores is hub-relative: a child's file is its own path prefixed with the child's folder
(`northwind-infra/stacks/edge/compose.yml`). This module lists files and runs the few git questions weave
asks (what changed since a stamp, what is dirty, what a file looked like) across the hub and every child,
translating paths on the way in and out. A stamp's commit names one commit per repo:
`hub@1a2b3c4+infra@5d6e7f8`. Without a [workspace] table every function is the plain single-repo call.
"""
from __future__ import annotations

import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

HUB = "hub"
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


class WorkspaceError(Exception):
    pass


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
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


_CFG: dict[tuple, dict | None] = {}


def config(root: Path) -> dict | None:
    """The [workspace] table, or None in single-repo mode. Re-read whenever config.toml changes."""
    p = Path(root) / ".orchestrator" / "config.toml"
    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p), st.st_mtime_ns, st.st_size)
    if key not in _CFG:
        try:
            ws = tomllib.loads(p.read_text()).get("workspace")
        except (OSError, tomllib.TOMLDecodeError):
            ws = None
        _CFG[key] = ws if isinstance(ws, dict) and "repos" in ws else None
    return _CFG[key]


def is_workspace(root: Path) -> bool:
    return config(root) is not None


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
            raise WorkspaceError(f"repo '{name}': '{rel}' must be a folder inside the hub")
        folder = "/".join(parts)
        path = Path(root) / folder
        if not (path / ".git").exists():
            raise WorkspaceError(f"repo '{name}': {path} is missing or is not a git repo")
        settings = ws.get(name) if isinstance(ws.get(name), dict) else {}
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
            text = f"# repo {r.name} (paths below are inside {r.prefix or 'the hub'})\n" + text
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
