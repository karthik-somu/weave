"""backup_restore: puts a project from a backup into a new folder as a Test copy (v0.34). Standard library only.

  restore(backup_folder, dest)   restores a finished backup into a new folder, never touching anything outside it
  report(restored)               formats what the user needs to know: age, missing items, left-out secrets, and the live command
"""
from __future__ import annotations

import contextlib
import datetime as dt
import os
import posixpath
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import backup
import copies as C
import spool_far as F
import system
import textio as T


class RestoreError(backup.BackupError):
    """A backup couldn't be restored; nothing outside the new folder was written."""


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
    live_command: str = "weave copies --live --lost"
    notes: tuple[str, ...] = ()


def _git_env() -> dict[str, str]:
    return {
        **F.git_env(),
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_COMMITTER_NAME": "weave",
        "GIT_COMMITTER_EMAIL": "weave@local",
    }


def _run_git(cwd: Path, *args: str, stdin: bytes = b"") -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        env=_git_env(),
    )


def _git(cwd: Path, *args: str, stdin: bytes = b"") -> str:
    r = _run_git(cwd, *args, stdin=stdin)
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


def _is_safe_rel(raw: str) -> bool:
    s = _norm_slash(raw)
    if not s or s.startswith("/") or re.match(r"^[A-Za-z]:", s) or "\0" in s:
        return False
    parts = s.split("/")
    return all(part not in ("", ".", "..", ".git") for part in parts)


def _is_safe_link(file_path: str, target: str) -> bool:
    t = _norm_slash(target)
    if not t or t.startswith("/") or re.match(r"^[A-Za-z]:", t) or "\0" in t:
        return False
    parent = posixpath.dirname(_norm_slash(file_path))
    resolved = posixpath.normpath(posixpath.join(parent, t)) if parent else posixpath.normpath(t)
    return resolved != ".." and not resolved.startswith("../")


def _is_safe_remote_name(name: str) -> bool:
    if not isinstance(name, str) or not name or name.startswith("-") or name == "@":
        return False
    if name.startswith("/") or name.endswith("/") or name.endswith("."):
        return False
    if "//" in name or ".." in name or "@{" in name:
        return False
    if any(ord(c) < 0x20 or ord(c) == 0x7F or c in " ~^:?*[\\" for c in name):
        return False
    return all(part and not part.startswith(".") and not part.endswith(".lock") for part in name.split("/"))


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


def _validate_backup(src: Path) -> dict:
    """Verify fingerprints, schema, and every path and link before anything is written."""
    if not backup._real_folder(src) or src.name.startswith(backup.PART) or os.path.lexists(src / backup.OPEN):
        raise RestoreError(f"{backup._text(src)} isn't a finished backup folder. Nothing was written")
    if not backup._real_file(src / backup.LIST) or not backup._real_file(src / backup.SUMS):
        raise RestoreError(f"{backup._text(src)} is missing its backup list or fingerprints. Nothing was written")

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

    if backup.LIST not in sums or backup._fingerprint(src / backup.LIST) != sums[backup.LIST]:
        raise RestoreError("this backup's fingerprint doesn't match, so it may be damaged or changed. Nothing was written")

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
        or (m.get("at") is not None and not isinstance(m.get("at"), str))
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

    repos = m["repos"]
    for r in repos:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str):
            raise RestoreError("this backup has an invalid repo entry. Nothing was written")
        rname = _norm_slash(r["name"])
        if rname != "." and not _is_safe_rel(rname):
            raise RestoreError(f"this backup has a repo path that leads outside ({backup._text(rname)}). Nothing was written")
        objects = r.get("objects")
        if objects is not None and objects not in ("sha1", "sha256"):
            raise RestoreError("this backup has an unsupported git object format. Nothing was written")
        remotes = r.get("remotes")
        if remotes is not None:
            if not isinstance(remotes, dict):
                raise RestoreError("this backup has an invalid remotes table. Nothing was written")
            for name, url in remotes.items():
                if not _is_safe_remote_name(name):
                    raise RestoreError(f"this backup has an unsafe remote name ({backup._text(name)}). Nothing was written")
                if not _is_safe_remote_url(url):
                    raise RestoreError(f"this backup has an unsafe remote address ({backup._text(url)}). Nothing was written")
        if not _is_str_tuple_list(r.get("refs"), 3) or not _is_str_tuple_list(r.get("heads"), 2) or not _is_str_tuple_list(r.get("stashes"), 2):
            raise RestoreError("this backup has invalid git metadata. Nothing was written")
        bsha = r.get("bundle")
        if bsha is not None and (not isinstance(bsha, str) or backup._at(bsha) not in m["files"]):
            raise RestoreError("this backup is missing a repo bundle. Nothing was written")

    for c in m["checkouts"]:
        if not isinstance(c, dict) or not isinstance(c.get("path"), str) or not c["path"]:
            raise RestoreError("this backup has an invalid checkout entry. Nothing was written")
        ridx = c.get("repo")
        if isinstance(ridx, bool) or not isinstance(ridx, int) or ridx < 0 or ridx >= len(repos):
            raise RestoreError("this backup has an invalid checkout reference. Nothing was written")
        if (c.get("head") is not None and not isinstance(c.get("head"), str)) or (c.get("branch") is not None and not isinstance(c.get("branch"), str)):
            raise RestoreError("this backup has an invalid checkout head or branch. Nothing was written")
        c_files = c.get("files")
        c_staged = c.get("staged")
        if (c_files is not None and not isinstance(c_files, list)) or (c_staged is not None and not isinstance(c_staged, list)):
            raise RestoreError("this backup has an invalid checkout file list. Nothing was written")
        link_paths: set[str] = set()
        for entry in c_files or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                raise RestoreError("this backup has an invalid file entry. Nothing was written")
            fpath = entry["path"]
            if not _is_safe_rel(fpath):
                raise RestoreError(f"this backup has a file path that leads outside ({backup._text(fpath)}). Nothing was written")
            norm_f = _norm_slash(fpath)
            if "link" in entry:
                if not isinstance(entry["link"], str) or not _is_safe_link(norm_f, entry["link"]):
                    raise RestoreError(f"this backup has a link that points outside ({backup._text(fpath)} -> {backup._text(entry.get('link', ''))}). Nothing was written")
                link_paths.add(norm_f)
            elif "sha256" in entry and (not isinstance(entry["sha256"], str) or backup._at(entry["sha256"]) not in m["files"]):
                raise RestoreError("this backup is missing a stored file. Nothing was written")
        for entry in c_files or []:
            norm_f = _norm_slash(entry["path"])
            parts = norm_f.split("/")
            for i in range(1, len(parts)):
                if "/".join(parts[:i]) in link_paths:
                    raise RestoreError(f"this backup writes through a link ({backup._text(norm_f)}). Nothing was written")
        for entry in c_staged or []:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                raise RestoreError("this backup has an invalid staged entry. Nothing was written")
            fpath = entry["path"]
            if not _is_safe_rel(fpath):
                raise RestoreError(f"this backup has a staged path that leads outside ({backup._text(fpath)}). Nothing was written")
            if "sha256" in entry and (not isinstance(entry["sha256"], str) or backup._at(entry["sha256"]) not in m["files"]):
                raise RestoreError("this backup is missing a staged file. Nothing was written")

    return m


def _wt_dest(dest: Path, raw_path: str, used: set[Path]) -> tuple[Path, bool]:
    """Place a worktree inside `dest`. Returns (path, uses_internal_dir)."""
    s = _norm_slash(raw_path).rstrip("/")
    if _is_safe_rel(s):
        p = dest / s
        if p not in used:
            used.add(p)
            return p, False
    leaf = re.sub(r"[^\w.-]+", "-", s.rsplit("/", 1)[-1]).strip("-.") or "worktree"
    base = dest / ".weave" / "worktrees"
    cand, n = base / leaf, 2
    while cand in used:
        cand, n = base / f"{leaf}-{n}", n + 1
    used.add(cand)
    return cand, True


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


def _format_age(at: str, now: dt.datetime | None = None) -> str:
    try:
        made = dt.datetime.fromisoformat(at)
        if made.tzinfo is None:
            made = made.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return "of unknown age"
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

    cloned = False
    if fetch and remotes:
        primary = "origin" if "origin" in remotes else next(iter(remotes))
        res = _run_git(repo_dir.parent, "clone", "--quiet", "--no-checkout", "-o", primary, "--", remotes[primary], str(repo_dir))
        if res.returncode == 0:
            cloned = True
            for name, url in remotes.items():
                if name != primary:
                    _run_git(repo_dir, "remote", "add", "--", name, url)
                    if _run_git(repo_dir, "fetch", "--quiet", "--", name).returncode != 0:
                        missing.append(f"commits only on remote '{name}' ({url})")
        else:
            if existed:
                for child in list(repo_dir.iterdir()):
                    if child.is_dir() and not child.is_symlink():
                        system.rmtree(child)
                    else:
                        child.unlink(missing_ok=True)
            elif repo_dir.exists():
                system.rmtree(repo_dir)

    if not cloned:
        repo_dir.mkdir(parents=True, exist_ok=True)
        init_args = ["init", "--quiet"]
        if objects != "sha1":
            init_args.append(f"--object-format={objects}")
        _git(repo_dir, *init_args)
        for name, url in remotes.items():
            _run_git(repo_dir, "remote", "add", "--", name, url)
        if remotes:
            names_str = ", ".join(f"'{n}' ({u})" for n, u in remotes.items())
            missing.append(f"remote {names_str} couldn't be reached; fetch from it when you have a connection")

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

    for refname, oid, symref in r.get("refs") or []:
        if refname.startswith(backup.OURS) or refname == "refs/stash":
            continue
        if symref:
            _run_git(repo_dir, "symbolic-ref", refname, symref)
        elif _has_object(repo_dir, oid):
            _run_git(repo_dir, "update-ref", refname, oid)
        else:
            missing.append(f"{refname} ({oid[:9]})")

    for oid, msg in reversed(r.get("stashes") or []):
        if _has_object(repo_dir, oid):
            _run_git(repo_dir, "update-ref", "--create-reflog", "-m", msg or "stash", "refs/stash", oid)
        else:
            missing.append(f"stash ({oid[:9]})")

    return missing


def _apply_staged(src: Path, co_dir: Path, staged: list[dict]) -> None:
    lines: list[str] = []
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
        lines.append(f"{mode} {oid} {stage}\t{rel}\n")
    if lines:
        _git(co_dir, "update-index", "--index-info", stdin=F.encode("".join(lines)))


def _apply_files(src: Path, co_dir: Path, files: list[dict], chosen: set[str], dest: Path) -> None:
    for entry in files:
        rel = _norm_slash(entry["path"])
        target = co_dir / rel
        if entry.get("deleted"):
            if os.path.lexists(target):
                if target.is_dir() and not target.is_symlink():
                    system.rmtree(target)
                else:
                    target.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(target):
            if target.is_dir() and not target.is_symlink():
                system.rmtree(target)
            else:
                target.unlink()
        if "link" in entry:
            F.make_link(entry["link"], str(target))
        elif "sha256" in entry:
            shutil.copyfile(src / backup._at(entry["sha256"]), target)
            if not system.WINDOWS:
                proj_rel = F.under(str(target), str(dest))
                mode = 0o600 if proj_rel in chosen else 0o755 if entry.get("run") else 0o644
                os.chmod(target, mode)
            if mtime := entry.get("mtime"):
                with contextlib.suppress(OSError):
                    os.utime(target, ns=(mtime, mtime))


def restore(
    backup_folder: Path | str | backup.Backup,
    dest: Path | str,
    *,
    now: dt.datetime | None = None,
    fetch: bool = True,
) -> Restored:
    """Restore a finished backup into a new (or empty) folder `dest`."""
    src = _source(backup_folder)
    dest_path = _check_dest(dest, src)
    m = _validate_backup(src)
    chosen = set(m.get("chosen") or [])

    repos = m.get("repos") or []
    repo_dirs: dict[int, Path] = {}
    missing: list[str] = []
    for idx, r in enumerate(repos):
        rname = _norm_slash(r["name"])
        rdir = dest_path if rname == "." else dest_path / rname
        repo_dirs[idx] = rdir
        missing.extend(_restore_repo(src, rdir, r, fetch))

    used_paths: set[Path] = set(repo_dirs.values())
    worktrees: list[Path] = []
    for c in m.get("checkouts") or []:
        ridx = c["repo"]
        r = repos[ridx]
        rdir = repo_dirs[ridx]
        is_main = _norm_slash(c["path"]) == _norm_slash(r["name"])
        head = c.get("head") or ""
        branch = c.get("branch") or ""

        if is_main:
            co_dir = rdir
            if head and _has_object(co_dir, head):
                if branch:
                    _run_git(co_dir, "symbolic-ref", "HEAD", branch)
                    _git(co_dir, "reset", "--hard", "--quiet", head)
                else:
                    _git(co_dir, "checkout", "--detach", "--force", "--quiet", head)
            elif branch:
                _run_git(co_dir, "symbolic-ref", "HEAD", branch)
        else:
            co_dir, internal = _wt_dest(dest_path, c["path"], used_paths)
            worktrees.append(co_dir)
            if internal:
                _add_exclude(dest_path, ".weave/worktrees/")
            if head and _has_object(rdir, head):
                co_dir.parent.mkdir(parents=True, exist_ok=True)
                _git(rdir, "worktree", "add", "--quiet", "--detach", "--no-checkout", str(co_dir), head)
                if branch:
                    _run_git(co_dir, "symbolic-ref", "HEAD", branch)
                _git(co_dir, "reset", "--hard", "--quiet", "HEAD")
            else:
                co_dir.mkdir(parents=True, exist_ok=True)

        if (co_dir / ".git").exists() and (not head or _has_object(co_dir, head)):
            _apply_staged(src, co_dir, c.get("staged") or [])
        _apply_files(src, co_dir, c.get("files") or [], chosen, dest_path)

    (dest_path / ".orchestrator").mkdir(parents=True, exist_ok=True)
    for pat in (".orchestrator/copy.json", ".orchestrator/COPY.md"):
        _add_exclude(dest_path, pat)
    at_str = m.get("at") or ""
    F.set_copy(
        str(dest_path),
        [str(d) for d in repo_dirs.values()],
        {
            "kind": C.TEST,
            "id": C.new_id(),
            "name": "restored",
            "at": at_str[:10],
            "refreshed": at_str[:16].replace("T", " "),
            "secrets": bool(chosen),
            "live": {"name": "the backed-up computer", "to": "", "folder": m.get("project") or ""},
        },
    )

    for name, why in m.get("missed") or []:
        missing.append(f"{backup._text(name)} ({why})")
    for name in m.get("uncertain") or []:
        missing.append(f"{backup._text(name)} (changed while the backup was made)")

    secrets_left_out = tuple(backup._text(name) for name, why in (m.get("left_out") or []) if why == backup.SECRET)
    age = _format_age(at_str, now)
    live_command = "weave copies --live --lost"

    notes = [
        f"Restored {backup._text(m['project'])} into {backup._text(dest_path)} as a Test copy, so it can't push or merge.",
        f"This backup is {age} (from {at_str[:19].replace('T', ' ')} UTC).",
    ]
    if secrets_left_out:
        notes.append("Secret files left out of this backup: " + ", ".join(secrets_left_out))
    if missing:
        notes.append("Missing: " + "; ".join(missing))
    notes.append(f"To make this the Live copy (only you may run this, in your own terminal): {live_command}")

    return Restored(
        folder=dest_path,
        backup_id=m["id"],
        project=m["project"],
        at=at_str,
        age=age,
        worktrees=tuple(worktrees),
        secrets_left_out=secrets_left_out,
        missing=tuple(missing),
        live_command=live_command,
        notes=tuple(notes),
    )


def report(restored: Restored) -> str:
    return "\n".join(restored.notes)
