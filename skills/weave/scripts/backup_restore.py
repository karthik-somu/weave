"""backup_restore: puts a project from a backup into a new folder as a Test copy (v0.34). Standard library only.

  restore(backup_folder, dest)   restores a finished backup into a new folder, never touching anything outside it
  report(restored)               formats what the user needs to know: age, missing items, left-out secrets, and the live command
"""
from __future__ import annotations

import contextlib
import copy
import datetime as dt
import json
import os
import posixpath
import re
import shutil
import subprocess
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import backup
import copies as C
import spool_far as F
import system
import textio as T
import wtsetup

LIVE_COMMAND = "weave copies --live --lost"
WORKTREES = ".weave-worktrees"          # where a restored copy keeps the worktrees that were outside the project
MODES = ("100644", "100755", "120000", "160000")


class RestoreError(backup.BackupError):
    """A backup couldn't be restored; nothing outside the new folder was written."""

    def __init__(self, said: str):
        super().__init__(backup._text(said))        # a part of it can come from the backup


@dataclass(frozen=True)
class Restored:
    """Result of restoring a backup into a new folder as a Test copy."""
    folder: Path
    backup_id: str
    project: str
    at: str
    age: str
    worktrees: tuple[Path, ...] = ()
    secrets_left_out: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    live_command: str = LIVE_COMMAND
    notes: tuple[str, ...] = ()


def _git_env() -> dict[str, str]:
    return {
        **F.git_env(),
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_COMMITTER_NAME": "weave",
        "GIT_COMMITTER_EMAIL": "weave@local",
    }


def _run_git(cwd: Path, *args: str, stdin: bytes = b"", env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        # no hook runs while restoring, wherever one comes from
        ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        env={**_git_env(), **(env or {})},
    )


def _git(cwd: Path, *args: str, stdin: bytes = b"", env: dict[str, str] | None = None) -> str:
    r = _run_git(cwd, *args, stdin=stdin, env=env)
    if r.returncode:
        raise RestoreError(f"git {args[0]} failed in {backup._text(cwd)} (exit {r.returncode})")
    return F.decode(r.stdout)


def _has_object(repo: Path, oid: str) -> bool:
    return bool(oid) and _run_git(repo, "cat-file", "-e", oid).returncode == 0


def _check_dest(dest: Path | str, src: Path) -> Path:
    p = Path(os.path.abspath(os.path.expanduser(dest)))
    if os.path.lexists(p):
        if os.path.islink(p) or not os.path.isdir(p):
            raise RestoreError(f"{backup._text(p)} already exists and isn't an empty folder. Nothing was written")
        if os.listdir(p):
            raise RestoreError(f"{backup._text(p)} already exists and isn't empty. Choose a new folder. Nothing was written")
    if system.inside(p, src):
        raise RestoreError(f"{backup._text(p)} is inside the backup folder. Choose a new folder outside it. Nothing was written")
    return p


def _source(backup_folder: Path | str | backup.Backup) -> Path:
    return backup_folder.folder if isinstance(backup_folder, backup.Backup) else Path(os.path.expanduser(backup_folder))


def _norm_slash(raw: str) -> str:
    return raw.replace("\\", "/")


def _is_git_name(part: str) -> bool:
    """`.git` under any name that a Mac or Windows disk takes for it: other case, dots or spaces after it, a short name."""
    p = "".join(c for c in part if unicodedata.category(c) != "Cf").casefold().split(":", 1)[0].rstrip(". ")
    return p == ".git" or bool(re.fullmatch(r"git~\d+", p))


def _is_safe_rel(raw: str) -> bool:
    s = _norm_slash(raw)
    if not s or s.startswith("/") or "\0" in s:
        return False
    return all(
        part not in ("", ".", "..") and not _is_git_name(part) and not (system.WINDOWS and re.match(r"^[A-Za-z]:", part))
        for part in s.split("/")
    )


def _has_drive(target: str) -> bool:
    """`D:…` on Windows, and `D:/…` anywhere: it names a disk. `c:x` is a plain file name elsewhere."""
    return bool(re.match(r"^[A-Za-z]:" if system.WINDOWS else r"^[A-Za-z]:([\\/]|$)", target))


def _is_place(raw: str) -> bool:
    """Whether a repo or worktree can keep this name. Also `D:/…`, from a Windows backup, is outside the project."""
    return _is_safe_rel(raw) and not re.match(r"^[A-Za-z]:([\\/]|$)", raw)


def _key(path: str) -> str:
    """Two names with the same key can be one file on a Mac or Windows disk."""
    return unicodedata.normalize("NFC", path).casefold()


def _leads_outside(path: str, links: dict[str, str]) -> bool:
    """Whether the link at `path` ends outside its folder or in git's own, followed through the other links there.
    `links`: key → target."""
    todo, done, hops = path.split("/"), [], 0
    while todo:
        part = todo.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            if not done:
                return True
            done.pop()
            continue
        if _is_git_name(part):
            return True
        done.append(part)
        target = links.get(_key("/".join(done)))
        if target is None:
            continue
        hops += 1
        if not target or hops > 40 or target.startswith(("/", "\\")) or _has_drive(target) or "\0" in target:
            return True
        done.pop()
        todo = (_norm_slash(target) if system.WINDOWS else target).split("/") + todo
    return False


def _through(path: str, links: dict[str, str]) -> bool:
    parts = path.split("/")
    return any(_key("/".join(parts[:i])) in links for i in range(1, len(parts)))


def _is_oid(val) -> bool:
    return isinstance(val, str) and bool(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", val))


def _is_ref_name(name: str) -> bool:
    """git's own rules for the name of a ref or a remote, and no name that git would read as an option."""
    if not isinstance(name, str) or not name or name.startswith("-") or name == "@":
        return False
    if name.startswith("/") or name.endswith("/") or name.endswith("."):
        return False
    if "//" in name or ".." in name or "@{" in name:
        return False
    if any(ord(c) < 0x20 or ord(c) == 0x7F or c in " ~^:?*[\\" for c in name):
        return False
    return all(part and not part.startswith(".") and not part.endswith(".lock") for part in name.split("/"))


def _is_full_ref(name: str) -> bool:
    return _is_ref_name(name) and name.startswith("refs/")


def _is_safe_remote_url(url: str) -> bool:
    if not isinstance(url, str) or not url or url.startswith("-"):
        return False
    if any(c in url for c in ("\0", "\r", "\n")):
        return False
    head = url.split("://", 1)[0].split("/", 1)[0]
    if "::" in head:
        return False
    return True


def _is_str_list(val) -> bool:
    return val is None or (isinstance(val, list) and all(isinstance(x, str) for x in val))


def _is_str_tuple_list(val, width: int) -> bool:
    return val is None or (
        isinstance(val, list)
        and all(isinstance(x, list) and len(x) == width and all(isinstance(s, str) for s in x) for x in val)
    )


def _no_symlinks_under(base: Path, rel: str) -> bool:
    cur = base
    parts = rel.split("/")
    for part in parts[:-1]:
        cur = cur / part
        if not backup._real_folder(cur):
            return False
    return backup._real_file(cur / parts[-1])


def _two_links(one: str, other: str) -> RestoreError:
    return RestoreError(f"this backup has two links that can be one on a disk ({backup._text(one)} and {backup._text(other)})")


def _check_once(files: list[dict], staged: list[dict]) -> None:
    """Refuse a list that names one path twice, also when only upper and lower case differ: what the disk keeps of the two
    isn't sure. A removal beside a new name is fine, since that is how a file gets another case."""
    listed = [(e, e.get("stage", 0)) for e in staged]
    for rows in ([(e, 0) for e in files], listed):
        seen: set[tuple[str, int]] = set()
        names: dict[str, str] = {}
        for e, stage in rows:
            path = _norm_slash(e["path"])
            other = path if e.get("deleted") else names.setdefault(_key(path), path)
            if (path, stage) in seen or other != path:
                raise RestoreError(f"this backup lists {backup._text(path)} twice. Nothing was written")
            seen.add((path, stage))
    merged = {_norm_slash(e["path"]) for e, stage in listed if stage}
    for e, stage in listed:
        if not stage and _norm_slash(e["path"]) in merged:
            raise RestoreError(f"this backup lists {backup._text(e['path'])} twice. Nothing was written")


def _check_links(files: list[dict], staged: list[dict], committed: dict[str, tuple[str, str]], src: Path) -> dict[str, tuple[str, str]]:
    """Refuse a link that leads outside, and a path that goes through a link. `committed`: the links of the checked-out
    commit, key → (name, target). Returns the links that the folder will have, in the same shape."""
    old = {k: target for k, (_, target) in committed.items()}
    links, names = dict(old), {k: name for k, (name, _) in committed.items()}
    for entry in files:
        path = _norm_slash(entry["path"])
        if names.get(_key(path)) == path:           # by its exact name: `D` doesn't take `d` away on every disk
            del links[_key(path)], names[_key(path)]
    for entry in files:
        path = _norm_slash(entry["path"])
        if "link" in entry and not entry.get("deleted"):
            if _key(path) in names:
                raise _two_links(path, names[_key(path)])
            links[_key(path)], names[_key(path)] = entry["link"], path
    for entry in files:
        path = _norm_slash(entry["path"])
        if _through(path, old if entry.get("deleted") else links):
            raise RestoreError(f"this backup writes through a link ({backup._text(path)}). Nothing was written")
    for key, name in names.items():
        if _leads_outside(name, links):
            raise RestoreError(f"this backup has a link that points outside or into .git ({backup._text(name)} -> {backup._text(links[key])}). Nothing was written")
    for entry in staged:
        if entry.get("mode") == "120000" and "sha256" in entry:
            path = _norm_slash(entry["path"])
            target = F.decode((src / backup._at(entry["sha256"])).read_bytes())
            if _leads_outside(path, {**links, _key(path): target}):
                raise RestoreError(f"this backup has a staged link that points outside or into .git ({backup._text(path)}). Nothing was written")
    return {key: (name, links[key]) for key, name in names.items()}


def _behind_links(files: list[dict]) -> list[dict]:
    """The checkout's files, where one that is listed behind a link of the same list is a removal. In the project a folder
    was replaced by that link: git calls the folder's files removed, and the backup found others through the link. Only an
    exactly equal name counts: `Docs` and `docs` can be two folders, and `docs\\a` can be a file."""
    links = {e["path"] for e in files if "link" in e and not e.get("deleted")}
    out = []
    for e in files:
        parts = e["path"].split("/")
        behind = any("/".join(parts[:i]) in links for i in range(1, len(parts)))
        out.append({"path": e["path"], "deleted": True, "behind": True} if behind else e)
    return out


def _commit_links(repo_dir: Path, head: str) -> dict[str, tuple[str, str]]:
    """The links that checking out `head` makes: key → (name, target)."""
    out: dict[str, tuple[str, str]] = {}
    for row in _git(repo_dir, "ls-tree", "-r", "-z", "--full-tree", head).split("\0"):
        meta, _, name = row.partition("\t")
        if meta.startswith("120000 "):
            if _key(name) in out:
                raise _two_links(name, out[_key(name)][0])
            out[_key(name)] = name, _git(repo_dir, "cat-file", "blob", meta.split(" ")[2])
    return out


def _read_sums(src: Path) -> dict[str, str]:
    """The fingerprints that a backup lists: name in the backup → SHA-256."""
    try:
        sum_lines = T.read(src / backup.SUMS).splitlines()
    except T.BAD_FILE as exc:
        raise RestoreError(f"can't read fingerprints: {T.explain(exc)}. Nothing was written") from None

    sums: dict[str, str] = {}
    for line in sum_lines:
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            raise RestoreError("this backup's fingerprints file is malformed. Nothing was written")
        sha, rel = match[1], match[2]
        if rel != backup.LIST and (not rel.startswith("files/") or not _is_safe_rel(rel)):
            raise RestoreError(f"this backup names an unsafe file path ({backup._text(rel)}). Nothing was written")
        sums[rel] = sha
    return sums


def _read_list(src: Path) -> dict:
    """`backup.json`, when it has the shape of one."""
    try:
        m = T.load_json(src / backup.LIST)
    except T.BAD_FILE as exc:
        raise RestoreError(f"can't read backup list: {T.explain(exc)}. Nothing was written") from None

    if (
        not isinstance(m, dict)
        or m.get("weave") != "backup"
        or m.get("format") != backup.FORMAT
        or not isinstance(m.get("id"), str)
        or not m.get("id")
        or not isinstance(m.get("project"), str)
        or not m.get("project")
        or not isinstance(m.get("repos"), list)
        or not isinstance(m.get("checkouts"), list)
        or not isinstance(m.get("files"), dict)
        or not _is_str_list(m.get("chosen"))
        or not _is_str_list(m.get("uncertain"))
        or not _is_str_list(m.get("in_commits"))
        or not _is_str_tuple_list(m.get("left_out"), 2)
        or not _is_str_tuple_list(m.get("missed"), 2)
    ):
        raise RestoreError("this folder isn't a valid weave backup. Nothing was written")
    try:
        _when(m.get("at"))
    except ValueError:
        raise RestoreError("this backup doesn't say when it was made. Nothing was written") from None
    return m


def _check_stored(src: Path, sums: dict[str, str], m: dict) -> None:
    """Every stored content is there and has its fingerprint."""
    for rel, meta in m["files"].items():
        if not isinstance(rel, str) or not rel.startswith("files/") or not _is_safe_rel(rel):
            raise RestoreError(f"this backup names an unsafe stored file ({backup._text(rel)}). Nothing was written")
        if not isinstance(meta, dict) or sums.get(rel) != meta.get("sha256"):
            raise RestoreError("this backup's fingerprint doesn't match, so it may be damaged or changed. Nothing was written")
        p = src / rel
        if not _no_symlinks_under(src, rel) or os.lstat(p).st_size != meta.get("size") or backup._fingerprint(p) != meta["sha256"]:
            raise RestoreError("this backup's fingerprint doesn't match, so it may be damaged or changed. Nothing was written")

    for rel, sha in sums.items():
        if rel == backup.LIST or rel in m["files"]:
            continue
        if not _no_symlinks_under(src, rel) or backup._fingerprint(src / rel) != sha:
            raise RestoreError("this backup's fingerprint doesn't match, so it may be damaged or changed. Nothing was written")


def _check_repo(r, stored: dict) -> None:
    if not isinstance(r, dict) or not isinstance(r.get("name"), str):
        raise RestoreError("this backup has an invalid repo entry. Nothing was written")
    objects = r.get("objects")
    if objects is not None and objects not in ("sha1", "sha256"):
        raise RestoreError("this backup has an unsupported git object format. Nothing was written")
    remotes = r.get("remotes")
    if remotes is not None:
        if not isinstance(remotes, dict):
            raise RestoreError("this backup has an invalid remotes table. Nothing was written")
        for name, url in remotes.items():
            if not _is_ref_name(name):
                raise RestoreError(f"this backup has an unsafe remote name ({backup._text(name)}). Nothing was written")
            if not _is_safe_remote_url(url):
                raise RestoreError(f"this backup has an unsafe remote address ({backup._text(url)}). Nothing was written")
    if not _is_str_tuple_list(r.get("refs"), 3) or not _is_str_tuple_list(r.get("heads"), 2) or not _is_str_tuple_list(r.get("stashes"), 2):
        raise RestoreError("this backup has invalid git metadata. Nothing was written")
    if (
        not all(_is_full_ref(n) and _is_oid(o) and (not to or _is_full_ref(to)) for n, o, to in r.get("refs") or [])
        or not all(_is_oid(o) for _, o in r.get("heads") or [])
        or not all(_is_oid(o) for o, _ in r.get("stashes") or [])
    ):
        raise RestoreError("this backup has an invalid ref or commit name. Nothing was written")
    bsha = r.get("bundle")
    if bsha is not None and (not isinstance(bsha, str) or backup._at(bsha) not in stored):
        raise RestoreError("this backup is missing a repo bundle. Nothing was written")


def _check_file(entry, stored: dict) -> None:
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        raise RestoreError("this backup has an invalid file entry. Nothing was written")
    fpath = entry["path"]
    if not _is_safe_rel(fpath):
        raise RestoreError(f"this backup has a file path that leads outside ({backup._text(fpath)}). Nothing was written")
    if "link" in entry:
        if not isinstance(entry["link"], str):
            raise RestoreError("this backup has an invalid file entry. Nothing was written")
    elif "sha256" in entry and (not isinstance(entry["sha256"], str) or backup._at(entry["sha256"]) not in stored):
        raise RestoreError("this backup is missing a stored file. Nothing was written")
    if entry.get("mtime") is not None and (type(entry["mtime"]) is not int or not -(2**63) <= entry["mtime"] < 2**63):
        raise RestoreError("this backup has an invalid file time. Nothing was written")


def _check_staged(entry, stored: dict) -> None:
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        raise RestoreError("this backup has an invalid staged entry. Nothing was written")
    fpath = entry["path"]
    if not _is_safe_rel(fpath):
        raise RestoreError(f"this backup has a staged path that leads outside ({backup._text(fpath)}). Nothing was written")
    if "sha256" in entry and (not isinstance(entry["sha256"], str) or backup._at(entry["sha256"]) not in stored):
        raise RestoreError("this backup is missing a staged file. Nothing was written")
    stage = entry.get("stage", 0)
    if (
        type(stage) is not int or not 0 <= stage <= 3
        or (not entry.get("deleted") and entry.get("mode") not in MODES)
        or (entry.get("commit") is not None and not _is_oid(entry["commit"]))
    ):
        raise RestoreError("this backup has an invalid staged entry. Nothing was written")


def _check_checkout(src: Path, c, repos: list, stored: dict) -> None:
    if not isinstance(c, dict) or not isinstance(c.get("path"), str) or not c["path"]:
        raise RestoreError("this backup has an invalid checkout entry. Nothing was written")
    ridx = c.get("repo")
    if isinstance(ridx, bool) or not isinstance(ridx, int) or ridx < 0 or ridx >= len(repos):
        raise RestoreError("this backup has an invalid checkout reference. Nothing was written")
    if (c.get("head") is not None and not isinstance(c.get("head"), str)) or (c.get("branch") is not None and not isinstance(c.get("branch"), str)):
        raise RestoreError("this backup has an invalid checkout head or branch. Nothing was written")
    if (c.get("head") and not _is_oid(c["head"])) or (c.get("branch") and not _is_full_ref(c["branch"])):
        raise RestoreError("this backup has an invalid checkout head or branch. Nothing was written")
    c_files = c.get("files")
    c_staged = c.get("staged")
    if (c_files is not None and not isinstance(c_files, list)) or (c_staged is not None and not isinstance(c_staged, list)):
        raise RestoreError("this backup has an invalid checkout file list. Nothing was written")
    for entry in c_files or []:
        _check_file(entry, stored)
    for entry in c_staged or []:
        _check_staged(entry, stored)
    _check_once(c_files or [], c_staged or [])
    c["files"] = _behind_links(c_files or [])
    _check_links(c["files"], c_staged or [], {}, src)


def _validate_backup(src: Path) -> dict:
    """Verify fingerprints, schema, and every path and link before anything is written."""
    if not backup._real_folder(src) or src.name.startswith(backup.PART) or os.path.lexists(src / backup.OPEN):
        raise RestoreError(f"{backup._text(src)} isn't a finished backup folder. Nothing was written")
    if not backup._real_file(src / backup.LIST) or not backup._real_file(src / backup.SUMS):
        raise RestoreError(f"{backup._text(src)} is missing its backup list or fingerprints. Nothing was written")
    sums = _read_sums(src)
    if backup.LIST not in sums or backup._fingerprint(src / backup.LIST) != sums[backup.LIST]:
        raise RestoreError("this backup's fingerprint doesn't match, so it may be damaged or changed. Nothing was written")
    m = _read_list(src)
    _check_stored(src, sums, m)
    for r in m["repos"]:
        _check_repo(r, m["files"])
    for c in m["checkouts"]:
        _check_checkout(src, c, m["repos"], m["files"])
    folders = [_norm_slash(c["path"]).rstrip("/") for c in m["checkouts"]]
    if twice := next((f for i, f in enumerate(folders) if f in folders[:i]), None):
        raise RestoreError(f"this backup lists the folder {backup._text(twice)} twice. Nothing was written")
    return m


def _wt_dest(dest: Path, repo_dir: Path, raw_path: str, used: set[str]) -> Path:
    """Place a worktree inside `dest`: where it was if that was in the project, else where loom in this copy will look.
    `used`: the keys of the folders that are taken."""
    s = _norm_slash(raw_path).rstrip("/")
    if _is_place(s) and _key(str(dest / s)) not in used:
        used.add(_key(str(dest / s)))
        return dest / s
    leaf = re.sub(r"[^\w.-]+", "-", s.rsplit("/", 1)[-1]).strip("-.") or "worktree"
    base = dest / WORKTREES if repo_dir == dest else repo_dir.with_name(f"{repo_dir.name}.weave")
    cand, n = base / leaf, 2
    while _key(str(cand)) in used:
        cand, n = base / f"{leaf}-{n}", n + 1
    used.add(_key(str(cand)))
    return cand


def _keep_worktrees_inside(dest: Path, repo_dirs: list[Path], has_worktrees: bool) -> list[str]:
    """Point loom in this copy at worktree folders inside it, for each repo. A copied setting can name the original's, which
    loom would then write in. What to tell the user."""
    said = []
    for d in repo_dirs:
        if d != dest:
            said.append(_set_worktree_dir(dest, d, d / ".orchestrator" / "config.toml", ("git",), f"../{d.name}.weave", False))
    cfg = dest / ".orchestrator" / "config.toml"
    with contextlib.suppress(*T.BAD_FILE):
        for name, folder in _table(T.load_toml(cfg), ("workspace", "repos")).items():
            if isinstance(folder, str) and _is_place(rel := posixpath.normpath(_norm_slash(folder))):
                said.append(_set_worktree_dir(dest, dest / rel, cfg, ("workspace", name), f"../{posixpath.basename(rel)}.weave", False))
    said.append(_set_worktree_dir(dest, dest, cfg, ("git",), WORKTREES, has_worktrees))
    return [x for x in said if x]


def _table(settings: dict, path: tuple[str, ...]) -> dict:
    for key in path:
        settings = settings.get(key) if isinstance(settings, dict) else None
    return settings if isinstance(settings, dict) else {}


def _set_worktree_dir(dest: Path, repo_dir: Path, cfg: Path, table: tuple[str, ...], value: str, always: bool) -> str:
    """Set `worktree_dir` in one table of one config when it leads out of this copy. `always`: also when it isn't set. What to
    tell the user, or ''."""
    if not backup._real_file(cfg):
        return ""
    name = backup._text(F.under(str(cfg), str(dest)))
    try:
        settings = T.load_toml(cfg)
    except T.BAD_FILE:
        return f"loom's worktree folder couldn't be set, since {name} can't be read"
    now = _table(settings, table).get("worktree_dir")
    if now is None and not always or now is not None and system.inside(repo_dir / str(now), dest):
        return ""
    lines = T.read(cfg).split("\n")
    head, line = ".".join(table), f"worktree_dir = {json.dumps(value, ensure_ascii=False)}"
    here, at = "", None
    for i, text in enumerate(lines):
        if found := re.match(r"\s*\[+\s*([^\]]*?)\s*\]", text):
            here = re.sub(r"[\s\"']", "", found[1])
            if here == head:
                at = i
        elif here == head and re.match(r"\s*worktree_dir\s*=", text):
            lines[i] = line
            break
    else:
        lines[at + 1:at + 1] = [line] if at is not None else []
        if at is None:
            lines += [f"[{head}]", line, ""]
    text = "\n".join(lines)
    wanted = copy.deepcopy(settings)
    inner = wanted
    for key in table:
        inner = inner.setdefault(key, {}) if isinstance(inner, dict) else {}
    if isinstance(inner, dict):
        inner["worktree_dir"] = value
    try:
        ok = tomllib.loads(text) == wanted
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        return backup._text(f'set worktree_dir under [{head}] in {name} to "{value}" before you run any work here')
    T.write(cfg, text)
    _add_exclude(dest, f"{F.under(os.path.normpath(repo_dir / value), str(dest))}/*")
    return backup._text(f'worktree_dir under [{head}] in {name} is now "{value}", so that loom keeps its worktrees inside this copy')


def _add_exclude(repo_dir: Path, pattern: str) -> None:
    exclude = repo_dir / ".git" / "info" / "exclude"
    if not exclude.parent.is_dir():
        return
    have = T.read(exclude).splitlines() if exclude.exists() else []
    if pattern not in have:
        T.write(exclude, "\n".join([*have, pattern]) + "\n")


def _bundle_prereqs(bundle_path: Path) -> list[str]:
    """Commit SHAs a git bundle requires from a remote before it can be unbundled."""
    out: list[str] = []
    with open(bundle_path, "rb") as fh:
        for raw in fh:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                break
            if line.startswith("-"):
                sha = line[1:].split(" ", 1)[0]
                if sha:
                    out.append(sha)
    return out


def _when(at) -> dt.datetime:
    """The moment that a backup was made, in UTC. ValueError when `at` isn't one."""
    try:
        made = dt.datetime.fromisoformat(at)
        return made.replace(tzinfo=dt.timezone.utc) if made.tzinfo is None else made.astimezone(dt.timezone.utc)
    except (TypeError, OverflowError) as exc:
        raise ValueError("no date") from exc


def _format_age(made: dt.datetime, now: dt.datetime | None = None) -> str:
    ref = now if now is not None else dt.datetime.now(dt.timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=dt.timezone.utc)
    secs = max(0, int((ref - made).total_seconds()))
    if secs < 60:
        return "less than a minute old"
    if secs < 3600:
        n = secs // 60
        return f"{n} minute{'s' if n != 1 else ''} old"
    if secs < 86400:
        n = secs // 3600
        return f"{n} hour{'s' if n != 1 else ''} old"
    n = secs // 86400
    return f"{n} day{'s' if n != 1 else ''} old"


def _restore_repo(src: Path, repo_dir: Path, r: dict, fetch: bool) -> list[str]:
    """Clone or init one repo, apply its bundle, refs and stashes. Returns missing descriptions."""
    missing: list[str] = []
    remotes: dict[str, str] = r.get("remotes") or {}
    objects = r.get("objects") or "sha1"
    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    existed = repo_dir.exists()

    primary = "origin" if "origin" in remotes else next(iter(remotes), "")
    cloned = False
    if fetch and remotes:
        cloned = _run_git(repo_dir.parent, "clone", "--quiet", "--no-checkout", "-o", primary, "--", remotes[primary], str(repo_dir)).returncode == 0
        if cloned:
            backed_up = {name for name, _, _ in r.get("refs") or []}
            for name in _git(repo_dir, "for-each-ref", "--format=%(refname)", "refs/heads/").splitlines():
                if name not in backed_up:       # the clone's own branch for the remote's default
                    _git(repo_dir, "update-ref", "--no-deref", "-d", name)
        elif existed:
            for child in list(repo_dir.iterdir()):
                _clear(child)
        elif repo_dir.exists():
            system.rmtree(repo_dir)

    if not cloned:
        repo_dir.mkdir(parents=True, exist_ok=True)
        init_args = ["init", "--quiet"]
        if objects != "sha1":
            init_args.append(f"--object-format={objects}")
        _git(repo_dir, *init_args)
    others = [name for name in remotes if not cloned or name != primary]
    for name in others:
        _run_git(repo_dir, "remote", "add", "--", name, remotes[name])
    F.pushing(str(repo_dir), False)
    # one remote can have what another one can't give any more
    lost = [n for n in others if not fetch or n == primary or _run_git(repo_dir, "fetch", "--quiet", "--", n).returncode]
    if lost:
        names_str = ", ".join(f"'{n}' ({remotes[n]})" for n in lost)
        missing.append(
            f"remote {names_str} couldn't be reached. Once it can, restore this backup again into a new folder: "
            "this one can't be completed later"
        )

    bundle_sha = r.get("bundle")
    if bundle_sha:
        bundle_path = src / backup._at(bundle_sha)
        res = _run_git(repo_dir, "bundle", "unbundle", str(bundle_path))
        if res.returncode != 0:
            prereqs = _bundle_prereqs(bundle_path)
            if prereqs:
                shas = ", ".join(s[:9] for s in prereqs)
                missing.append(f"commits from the remote ({shas}) needed before the backup's bundle can be applied")
            else:
                missing.append("commits in backup bundle that depend on an unreachable remote")
    if r.get("shallow"):
        _mark_shallow(repo_dir)

    for refname, oid, symref in r.get("refs") or []:
        if refname.startswith(backup.OURS) or refname == "refs/stash":
            continue
        if symref:
            done = _run_git(repo_dir, "symbolic-ref", refname, symref).returncode == 0
        else:
            done = _has_object(repo_dir, oid) and _run_git(repo_dir, "update-ref", refname, oid).returncode == 0
        if not done:
            missing.append(f"{refname} ({oid[:9]})")

    for oid, msg in reversed(r.get("stashes") or []):
        if not _has_object(repo_dir, oid) or _run_git(repo_dir, "update-ref", "--create-reflog", "-m", msg or "stash", "refs/stash", oid).returncode:
            missing.append(f"stash ({oid[:9]})")

    return missing


def _mark_shallow(repo_dir: Path) -> None:
    """Tell git where the history of a shallow project ends, when no remote had the rest: at each commit without its parents."""
    rows = _git(repo_dir, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)").splitlines()
    commits = [row.split(" ")[0] for row in rows if row.endswith(" commit")]
    if not commits:
        return
    log = _git(repo_dir, "log", "--no-walk=unsorted", "--no-show-signature", "--format=%H %P", "--stdin", stdin="\n".join(commits).encode() + b"\n")
    here = set(commits)
    ends = [oid for oid, *parents in (row.split() for row in log.splitlines()) if not here.issuperset(parents)]
    if ends:
        shallow = repo_dir / ".git" / "shallow"
        have = T.read(shallow).split() if shallow.exists() else []
        T.write(shallow, "".join(f"{oid}\n" for oid in dict.fromkeys(have + ends)))


def _apply_staged(src: Path, co_dir: Path, staged: list[dict]) -> None:
    lines: list[str] = []
    merged: set[str] = set()
    for entry in staged:
        rel = _norm_slash(entry["path"])
        if entry.get("deleted"):
            _run_git(co_dir, "update-index", "--force-remove", "--", rel)
            continue
        stage = int(entry.get("stage", 0))
        mode = entry.get("mode", "100644")
        if mode == "160000" and entry.get("commit"):
            oid = entry["commit"]
        elif "sha256" in entry:
            raw = (src / backup._at(entry["sha256"])).read_bytes()
            oid = _git(co_dir, "hash-object", "-w", "--stdin", stdin=raw).strip()
        else:
            continue
        if stage and rel not in merged:         # git keeps the commit's own entry beside the sides of a merge, unless it goes first
            merged.add(rel)
            lines.append(f"0 {'0' * len(oid)}\t{rel}\0")
        lines.append(f"{mode} {oid} {stage}\t{rel}\0")
    if lines:
        _git(co_dir, "update-index", "-z", "--index-info", stdin=F.encode("".join(lines)))


def _real_parents(co_dir: Path, rel: str) -> bool:
    """Whether every folder above `rel` that exists is a folder itself. Refuses a link or a file in that place."""
    cur = co_dir
    for part in rel.split("/")[:-1]:
        cur = cur / part
        if not os.path.lexists(cur):
            return False
        if not backup._real_folder(cur):
            raise RestoreError(f"this backup writes through a link or a file ({backup._text(rel)})")
    return True


def _clear(target: Path) -> None:
    if os.path.lexists(target):
        if backup._real_folder(target):
            system.rmtree(target)
        else:
            target.unlink()


def _to_apply(checkout: dict) -> list[dict]:
    """The checkout's files, and each removal that is only staged: the checkout of the commit brings such a file back."""
    files = checkout.get("files") or []
    listed = {_norm_slash(e["path"]) for e in files}
    return files + [
        {"path": e["path"], "deleted": True}
        for e in checkout.get("staged") or []
        if e.get("deleted") and _norm_slash(e["path"]) not in listed
    ]


def _write_file(source: Path, target: Path, secret: bool, run: bool) -> None:
    """A new file, which nobody else can read before it has its own mode."""
    if system.WINDOWS:
        shutil.copyfile(source, target)
        return
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out, open(source, "rb") as fh:
        shutil.copyfileobj(fh, out)
    os.chmod(target, 0o600 if secret else 0o755 if run else 0o644)


def _project_name(checkout: dict, entry: dict) -> str:
    """A file as the backup's `chosen` names it: from the original project's folder."""
    return posixpath.normpath(posixpath.join(_norm_slash(checkout["path"]), entry["path"]))


def _take_links(co_dir: Path, names: list[str]) -> dict[str, str]:
    """Take the links that git just made off the disk, so that nothing can be written through one: name → target."""
    out = {}
    for name in names:
        if os.path.islink(co_dir / name):       # git makes a file of it where links are off
            out[name] = os.readlink(co_dir / name)
            os.unlink(co_dir / name)
    return out


def _put_links(co_dir: Path, checkout: dict, committed: dict[str, str]) -> None:
    """The links of one checkout, once every file is written: those of its commit that nothing took the place of, then its own."""
    entries = _to_apply(checkout)
    listed = {_norm_slash(e["path"]) for e in entries}
    written = {_norm_slash(e["path"]) for e in entries if not e.get("deleted")}
    own = [(_norm_slash(e["path"]), e["link"]) for e in entries if "link" in e and not e.get("deleted")]
    kept = [(n, t) for n, t in committed.items() if n not in listed and not any(str(p) in written for p in PurePosixPath(n).parents)]
    for rel, target in kept + own:
        _real_parents(co_dir, rel)
        (co_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        _clear(co_dir / rel)
        F.make_link(target, str(co_dir / rel))


def _apply_files(src: Path, co_dir: Path, checkout: dict, chosen: set[str]) -> None:
    """The checkout's removals and files. Its links come later, with `_put_links`."""
    for entry in sorted(_to_apply(checkout), key=lambda e: not e.get("deleted")):
        rel = _norm_slash(entry["path"])
        target = co_dir / rel
        there = _real_parents(co_dir, rel)
        if entry.get("deleted"):
            # never a whole folder: what is in it has its own entries, or is a repo of its own
            if there and not backup._real_folder(target):
                _clear(target)
            continue
        if "link" in entry:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        _real_parents(co_dir, rel)
        _clear(target)
        if "sha256" in entry:
            _write_file(src / backup._at(entry["sha256"]), target, _project_name(checkout, entry) in chosen, bool(entry.get("run")))
            if mtime := entry.get("mtime"):
                with contextlib.suppress(OSError):
                    os.utime(target, ns=(mtime, mtime))


def _remove_restored(dest: Path, existed: bool) -> None:
    """Take away all of a restore that broke off. `dest` was new or empty, so everything in it is ours."""
    if not backup._real_folder(dest):
        return
    if not existed:
        system.rmtree(dest)
        return
    for child in list(dest.iterdir()):
        _clear(child)


def restore(
    backup_folder: Path | str | backup.Backup,
    dest: Path | str,
    *,
    now: dt.datetime | None = None,
    fetch: bool = True,
) -> Restored:
    """Restore a finished backup into a new (or empty) folder `dest`. When it breaks off, `dest` is left as it was."""
    src = _source(backup_folder)
    dest_path = _check_dest(dest, src)
    m = _validate_backup(src)
    existed = os.path.lexists(dest_path)
    try:
        return _build(src, dest_path, m, now, fetch)
    except BaseException as exc:
        try:
            _remove_restored(dest_path, existed)
        except OSError:
            raise RestoreError(f"the restore broke off, and {backup._text(dest_path)} couldn't be emptied. Delete it yourself") from exc
        if isinstance(exc, OSError):
            raise RestoreError(f"the restore broke off: {T.explain(exc)}. What it had made is removed") from exc
        if isinstance(exc, F.Far):
            raise RestoreError(f"the restore broke off: {exc}. What it had made is removed") from exc
        raise


def _places(dest: Path, m: dict) -> tuple[list[Path], list[Path]]:
    """Where each repo and each checkout goes. Only works names out, and writes nothing."""
    repos, checkouts = m["repos"], m["checkouts"]
    names = [_norm_slash(r["name"]) for r in repos]
    repo_dirs = {i: dest if n == "." else dest / n for i, n in enumerate(names) if n == "." or _is_place(n)}
    co_dirs: dict[int, Path] = {}
    used = {_key(str(d)) for d in repo_dirs.values()}
    placed = -1
    while placed != len(repo_dirs) + len(co_dirs):
        placed = len(repo_dirs) + len(co_dirs)
        for j, c in enumerate(checkouts):
            i = c["repo"]
            if j not in co_dirs and i in repo_dirs:
                is_main = _norm_slash(c["path"]) == names[i]
                co_dirs[j] = repo_dirs[i] if is_main else _wt_dest(dest, repo_dirs[i], c["path"], used)
        # a submodule or other repo in a worktree that was outside goes to where that worktree goes
        for i, name in enumerate(names):
            if i in repo_dirs:
                continue
            around = [
                (path, j)
                for j in co_dirs
                if checkouts[j]["repo"] != i and name.startswith((path := _norm_slash(checkouts[j]["path"]).rstrip("/")) + "/")
            ]
            if around:
                path, j = max(around, key=lambda x: len(x[0]))
                if _is_place(rest := name[len(path) + 1:]):
                    repo_dirs[i] = co_dirs[j] / rest
                    used.add(_key(str(repo_dirs[i])))
    for i, name in enumerate(names):
        if i not in repo_dirs:
            raise RestoreError(f"this backup has a repo path that leads outside ({backup._text(name)}). Nothing was written")
    taken: set[str] = set()
    for folder in (*repo_dirs.values(), *(d for j, d in co_dirs.items() if d != repo_dirs[checkouts[j]["repo"]])):
        if (key := _key(str(folder))) in taken:
            raise RestoreError(f"this backup puts two repos or worktrees in one folder ({backup._text(F.under(str(folder), str(dest)))}). Nothing was written")
        taken.add(key)
    return [repo_dirs[i] for i in range(len(repos))], [co_dirs[j] for j in range(len(checkouts))]


def _real_way(dest: Path, folder: Path) -> None:
    """Make `folder`, where every folder from `dest` down to it has to be a folder itself."""
    cur = dest
    for part in folder.relative_to(dest).parts:
        cur = cur / part
        if not os.path.lexists(cur):
            cur.mkdir()
        elif not backup._real_folder(cur):
            raise RestoreError(f"this backup puts a link or a file where a folder has to be ({backup._text(F.under(str(cur), str(dest)))})")


def _make_folders(src: Path, dest: Path, m: dict, repo_dirs: list[Path], co_dirs: list[Path], fetch: bool) -> list[str]:
    """Every repo, and every worktree as yet without files, what is around a folder before what is in it. Returns what is
    missing."""
    checkouts = m["checkouts"]
    todo = [(d, "repo", i) for i, d in enumerate(repo_dirs)]
    todo += [(d, "worktree", j) for j, d in enumerate(co_dirs) if d != repo_dirs[checkouts[j]["repo"]]]
    restored: set[int] = set()
    missing: list[str] = []
    while todo:
        unit = next(
            (
                u for u in sorted(todo, key=lambda u: len(u[0].parts))
                if not any(other[0] in u[0].parents for other in todo) and (u[1] == "repo" or checkouts[u[2]]["repo"] in restored)
            ),
            None,
        )
        if unit is None:
            raise RestoreError("this backup puts a repo inside its own worktree")
        todo.remove(unit)
        folder, kind, i = unit
        if kind == "repo":
            missing.extend(_restore_repo(src, folder, m["repos"][i], fetch))
            restored.add(i)
            continue
        _real_way(dest, folder)
        rdir, head = repo_dirs[checkouts[i]["repo"]], checkouts[i].get("head") or ""
        if head and _has_object(rdir, head):
            _git(rdir, "worktree", "add", "--quiet", "--detach", "--no-checkout", str(folder), head)
    return missing


def _check_places(src: Path, dest: Path, m: dict, repo_dirs: list[Path], co_dirs: list[Path]) -> None:
    """Every link that the folders will have, those of the commits too, before any file is checked out."""
    folders = {d for d in (*repo_dirs, *co_dirs) if d != dest}
    together: dict[str, tuple[str, str]] = {}
    for c, co_dir in zip(m["checkouts"], co_dirs):
        rdir, head = repo_dirs[c["repo"]], c.get("head") or ""
        committed = _commit_links(rdir, head) if head and _has_object(rdir, head) else {}
        links = _check_links(_to_apply(c), c.get("staged") or [], committed, src)
        top = F.under(str(co_dir), str(dest))
        for folder in folders:
            if co_dir not in folder.parents:
                continue
            rel = F.under(str(folder), str(co_dir))
            if _key(rel) in links or _through(rel, {k: target for k, (_, target) in links.items()}):
                raise RestoreError(f"this backup puts a repo or worktree where a link is ({backup._text(rel)})")
        for name, target in links.values():
            full = name if top == "." else f"{top}/{name}"
            if together.setdefault(_key(full), (full, target)) != (full, target):
                raise _two_links(full, together[_key(full)][0])
    # a link of one checkout can lead on through the links of another one
    targets = {k: target for k, (_, target) in together.items()}
    for name, target in together.values():
        if _leads_outside(name, targets):
            raise RestoreError(f"this backup has a link that points outside or into .git ({backup._text(name)} -> {backup._text(target)})")


def _no_filters(co_dir: Path) -> tuple[set[str], dict[str, str]]:
    """The filters that this computer's git has, such as Git LFS, and the variables that make git do without them."""
    keys = F.decode(_run_git(co_dir, "config", "-z", "--name-only", "--get-regexp", r"^filter\..+\.").stdout).split("\0")
    names = {k[len("filter."):].rpartition(".")[0] for k in keys if k}
    off = [(f"filter.{n}.{k}", v) for n in sorted(names) for k, v in (("smudge", ""), ("process", ""), ("required", "false"))]
    env = {"GIT_CONFIG_COUNT": str(len(off))}
    for i, (key, value) in enumerate(off):
        env |= {f"GIT_CONFIG_KEY_{i}": key, f"GIT_CONFIG_VALUE_{i}": value}
    return names, env


def _files_of_commit(co_dir: Path, *args: str) -> dict[str, str]:
    """Put a commit's files in the folder with the git command `args`. One filter that fails would stop all of it, as Git LFS
    does for a file that no server has. Such a file stays as git keeps it. Returns those: name → its filter."""
    if _run_git(co_dir, *args).returncode == 0:
        return {}
    names, off = _no_filters(co_dir)
    _git(co_dir, *args, env=off)
    tracked = _git(co_dir, "ls-files", "-z")
    row = _git(co_dir, "check-attr", "-z", "--stdin", "filter", stdin=F.encode(tracked)).split("\0")
    failed: dict[str, str] = {}
    for name, used in zip(row[0::3], row[2::3]):
        if used not in names or not backup._real_file(co_dir / name):
            continue
        again = ("checkout-index", "--force", "--index", "--", name)
        (co_dir / name).unlink()            # git leaves a file alone that looks as it should
        if _run_git(co_dir, *again).returncode:
            _clear(co_dir / name)
            _git(co_dir, *again, env=off)
            failed[name] = used
    return failed


def _check_out(src: Path, dest: Path, m: dict, c: dict, co_dir: Path, rdir: Path, chosen: set[str]) -> tuple[list[str], dict[str, str]]:
    """Put one checkout's commit, staged changes and files in its folder. Returns what is missing, and the links of the
    commit, which aren't there yet."""
    missing: list[str] = []
    links: dict[str, str] = {}
    r = m["repos"][c["repo"]]
    head, branch = c.get("head") or "", c.get("branch") or ""
    here = not head or _has_object(rdir, head)
    is_main = co_dir == rdir
    label = "the main folder" if co_dir == dest else F.under(str(co_dir), str(dest))
    what = label if is_main else f"the worktree {label}"
    _real_way(dest, co_dir)

    failed: dict[str, str] = {}
    if head and here:
        if branch and _run_git(co_dir, "symbolic-ref", "HEAD", branch).returncode:
            missing.append(f"{what} isn't on {branch}")
        if branch or not is_main:
            failed = _files_of_commit(co_dir, "reset", "--hard", "--quiet", head if is_main else "HEAD")
        else:
            failed = _files_of_commit(co_dir, "checkout", "--detach", "--force", "--quiet", head)
        links = _take_links(co_dir, [name for name, _ in _commit_links(rdir, head).values()])
    elif branch and is_main:
        _run_git(co_dir, "symbolic-ref", "HEAD", branch)

    staged = c.get("staged") or []
    if here and (co_dir / ".git").exists():
        _apply_staged(src, co_dir, staged)
    else:
        missing.append(
            f"{what}{f' (branch {branch})' if branch else ''}: commit {head[:9]} isn't here, "
            "so only its changed files are there, as plain files"
        )
        if staged:
            missing.append(f"what was staged in {what}: " + ", ".join(sorted({backup._text(e["path"]) for e in staged})))
    _apply_files(src, co_dir, c, chosen)

    own = {_norm_slash(e["path"]) for e in _to_apply(c)}          # these came from the backup itself
    for used in sorted(set(failed.values())):
        if names := [backup._text(n) for n, f in failed.items() if f == used and n not in own]:
            missing.append(f"the content of {', '.join(names)} in {label}: git's filter '{used}' couldn't get it, so only what git itself keeps is there")
    for entry in c.get("files") or []:
        if entry.get("behind") and _project_name(c, entry) in chosen:
            missing.append(f"{backup._text(_project_name(c, entry))} (a secret file that you added. Its folder is a link now)")
    for entry in [*(c.get("files") or []), *staged]:
        if "\\" in entry["path"] and not entry.get("deleted"):
            missing.append(
                f"{backup._text(entry['path'])} in {label} under its own name: it came back as "
                f"{backup._text(_norm_slash(entry['path']))}, since `\\` was read as a folder"
            )
    for where, oid in r.get("heads") or []:
        if where == c["path"] and oid != head:
            missing.append(f"a merge, cherry-pick, revert or rebase that was under way in {label} (with commit {oid[:9]}) isn't restored as such")
    return list(dict.fromkeys(missing)), links


def _check_disk(dest: Path) -> None:
    """The last word on every link: where it really leads, now that all of them are there. Names alone can't tell on every disk."""
    top = Path(os.path.realpath(dest))
    for d, subs, names in os.walk(dest):
        links = [n for n in names if os.path.islink(os.path.join(d, n))]
        links += [n for n in subs if not backup._real_folder(Path(d, n))]
        subs[:] = [n for n in subs if n != ".git" and n not in links]           # git's own folder: nothing of the backup's lists is in it
        for n in links:
            end = Path(os.path.realpath(os.path.join(d, n)))
            if not end.is_relative_to(top) or any(_is_git_name(part) for part in end.relative_to(top).parts):
                raise RestoreError(f"this backup has a link that points outside or into .git ({backup._text(F.under(os.path.join(d, n), str(dest)))})")


def _real_records(dest: Path, repo_dirs: list[Path]) -> None:
    """weave writes in `.orchestrator` next, so that has to be a folder itself, and nothing may stand where its own marks go."""
    for d in repo_dirs:
        if d != dest and os.path.lexists(d / ".orchestrator"):
            _real_way(dest, d / ".orchestrator")
    _real_way(dest, dest / ".orchestrator")
    for name in ("copy.json", "COPY.md"):
        for mark in (name, f"{name}.tmp"):
            _clear(dest / ".orchestrator" / mark)


def _holds_secrets(folders: list[Path]) -> bool:
    """Whether a file's name in the restored folders says it holds secrets, as `copies.secrets_here` reads names."""
    return any(
        wtsetup.secret_names(_git(d, "ls-files", "-z", "--cached", "--others").split("\0"))
        for d in folders
        if (d / ".git").exists()
    )


def _build(src: Path, dest_path: Path, m: dict, now: dt.datetime | None, fetch: bool) -> Restored:
    chosen = set(m.get("chosen") or [])
    repo_dirs, co_dirs = _places(dest_path, m)
    dest_path.mkdir(parents=True, exist_ok=True)
    missing = _make_folders(src, dest_path, m, repo_dirs, co_dirs, fetch)
    _check_places(src, dest_path, m, repo_dirs, co_dirs)

    links: list[dict[str, str]] = []
    for c, co_dir in zip(m["checkouts"], co_dirs):
        said, of_commit = _check_out(src, dest_path, m, c, co_dir, repo_dirs[c["repo"]], chosen)
        missing.extend(said)
        links.append(of_commit)
    for c, co_dir, of_commit in zip(m["checkouts"], co_dirs, links):
        _put_links(co_dir, c, of_commit)
    _check_disk(dest_path)
    _real_records(dest_path, repo_dirs)

    worktrees = [d for c, d in zip(m["checkouts"], co_dirs) if d != repo_dirs[c["repo"]]]
    for d in worktrees:
        if d.parent.name == WORKTREES or d.parent.name.endswith(".weave"):
            _add_exclude(dest_path, f"{F.under(str(d.parent), str(dest_path))}/*")
    moved = _keep_worktrees_inside(dest_path, repo_dirs, dest_path in repo_dirs and bool(worktrees))

    for pat in (".orchestrator/copy.json", ".orchestrator/COPY.md"):
        _add_exclude(dest_path, pat)
    made, project = _when(m["at"]), backup._text(m["project"])
    F.set_copy(
        str(dest_path),
        [str(d) for d in repo_dirs],
        {
            "kind": C.TEST,
            "id": C.new_id(),
            "name": "restored",
            "at": f"{made:%Y-%m-%d}",
            "refreshed": f"{made:%Y-%m-%d %H:%M}",
            "secrets": bool(chosen or m.get("in_commits")) or _holds_secrets([dest_path, *co_dirs, *repo_dirs]),
            "live": {"name": "the backed-up computer", "to": "", "folder": project},
        },
    )

    for name, why in m.get("missed") or []:
        missing.append(f"{backup._text(name)} ({why})")
    for name in m.get("uncertain") or []:
        missing.append(f"{backup._text(name)} (changed while the backup was made)")
    ignored = [backup._text(name) for name, why in (m.get("left_out") or []) if why == backup.IGNORED]
    if ignored:
        missing.append(f"what git ignores: {', '.join(ignored)}")

    secrets_left_out = tuple(backup._text(name) for name, why in (m.get("left_out") or []) if why == backup.SECRET)
    age = _format_age(made, now)
    missing = [backup._text(x) for x in missing]
    notes = [
        f"Restored {project} into {backup._text(dest_path)} as a Test copy, so it can't push or merge.",
        f"This backup is {age} (from {made:%Y-%m-%d %H:%M:%S} UTC).",
    ]
    if secrets_left_out:
        notes.append("Secret files left out of this backup: " + ", ".join(secrets_left_out))
    if m.get("in_commits"):
        notes.append("These look like secrets and came back inside commits: " + ", ".join(backup._text(x) for x in m["in_commits"]))
    if missing:
        notes.append("Missing: " + "; ".join(missing))
    notes += moved
    notes.append(f"To make this the Live copy (only you may run this, in your own terminal, in {backup._text(dest_path)}): {LIVE_COMMAND}")

    return Restored(
        folder=dest_path,
        backup_id=backup._text(m["id"]),
        project=project,
        at=made.isoformat(),
        age=age,
        worktrees=tuple(worktrees),
        secrets_left_out=secrets_left_out,
        missing=tuple(missing),
        notes=tuple(notes),
    )


def report(restored: Restored) -> str:
    return "\n".join(restored.notes)
