"""blocks: put a project's approved list into the settings of the apps that can hold it, and take it out again (v0.33, ADR-0016).

  Claude Code   <repo>/.claude/settings.local.json of each main checkout, which its linked worktrees use too (not on Windows)
  Antigravity   its one settings file for the whole computer: weave adds only rules for this project's own files
  Codex         nothing on disk for the Sessions weave starts; `codex_config` is what the user can add for their own

A Session that weave starts with nobody there gets the same on its command line (`claude`, `codex`, `antigravity`), so it
doesn't hang on a file that something else changed. Paths are exact: patterns are slow in the sandboxes on Linux, and some
aren't followed there. Standard library only.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import guard as G
import hidden as HI
import system
import textio as T
from hidden import HiddenError

LOCAL = ".claude/settings.local.json"
BEFORE = ".before-weave"
STATE = ("secrets", "errands/done", "errands/work", "guard.json")     # in ~/.weave: an agent that could write these could change what is blocked


def errands() -> Path:
    return Path.home() / ".weave" / "errands"


def _make() -> None:
    """A sandbox on Linux can neither hide nor open a folder that isn't there yet when its Session starts."""
    for x in ("ask", "done", "work"):
        (errands() / x).mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- what is blocked

def worktrees(repo: Path) -> list[Path]:
    """A repo's linked worktrees that exist, wherever they are."""
    out = []
    for g in sorted((repo / ".git" / "worktrees").glob("*/gitdir")):
        with contextlib.suppress(OSError):
            p = (g.parent / T.read(g).strip()).parent          # git may name it from there
            if p.is_dir():
                out.append(Path(os.path.realpath(p)))
    return out


def paths(d: dict) -> list[Path]:
    """Every file to hide: the approved ones, the copies of them in worktrees, and what a link among them points to."""
    root, out = Path(d["root"]), []
    repos = sorted((Path(r["path"]) for r in d["repos"].values()), key=lambda p: -len(str(p)))
    trees = {r: list(dict.fromkeys([*worktrees(r), *_folders(next(x["trees"] for x in d["repos"].values() if x["path"] == str(r)))])) for r in repos}
    for f in d["files"]:
        p = root / f
        out.append(p)
        repo = next((r for r in repos if p.is_relative_to(r)), None)
        out += [c for wt in trees.get(repo, []) if os.path.lexists(c := wt / os.path.relpath(p, repo))]
    out += [Path(t) for p in list(out) if (t := os.path.realpath(p)) != str(p)]
    out += map(Path, d.get("elsewhere", []))
    return list(dict.fromkeys(out))


def _folders(trees: str) -> list[Path]:
    with contextlib.suppress(OSError):
        return sorted(p for p in Path(trees).iterdir() if p.is_dir())
    return []


def folders(d: dict) -> list[Path]:
    """Folders that hold copies of secrets: what a move of the project carried, and the private copies that tests run in."""
    tops = dict.fromkeys([d["root"], *(r["path"] for r in d["repos"].values())])
    return [Path(t) / ".orchestrator" / x for t in tops for x in ("carried", "moves")] + [errands() / "work"]


def everywhere(d: dict) -> dict:
    """The list of a Session that weave starts: this project's, with the files of every other project whose switch is on. An agent
    could open those by their path."""
    more = [p for o in HI.projects() if o.get("on") and o["root"] != d["root"] for p in (*paths(o), *folders(o))]
    return {**d, "elsewhere": [str(p) for p in dict.fromkeys(more)]}


# ---------------------------------------------------------------- Claude Code

def rule(p: Path | str) -> str:
    """A path as a rule names it: `//` in front, and on Windows `C:\\x` as `/c/x`."""
    at = re.sub(r"^([A-Za-z]):", lambda m: "/" + m[1].lower(), Path(p).as_posix())
    return "/" + re.sub(r"([*?\[\]\\])", r"\\\1", at)


def claude(d: dict) -> dict:
    """Claude Code settings that keep its file tools, its commands and their tests from what is hidden."""
    weave = Path.home() / ".weave"
    ask = [str(errands() / "ask")] if d.get("commands") else []
    own = [Path(r["path"]) / ".claude" / n for r in d["repos"].values() for n in ("settings.json", "settings.local.json")]
    state = [weave / s for s in STATE]
    deny = [f"Read({rule(p)})" for p in paths(d)] + [f"Read({rule(p)}/**)" for p in folders(d)]
    deny += [f"Edit({rule(p)})" for p in own] + [f"Edit({rule(p)}{'' if p.suffix else '/**'})" for p in state]
    deny += [f"Edit({rule(r['trees'])}/**/.claude/settings*.json)" for r in d["repos"].values()]
    if system.WINDOWS:       # Claude Code has no sandbox there, and wouldn't start with one asked for
        return {"permissions": {"deny": deny}}
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "weave" / "fibre"
    return {"permissions": {"deny": deny}, "sandbox": {
        "enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
        "filesystem": {"denyRead": [str(p) for p in (*paths(d), *folders(d))],
                       "denyWrite": [str(p) for p in (*own, *state)],
                       # agents commit in the worktrees; loom, run by an agent, caches skills and leaves Errands. Never the whole of ~/.weave:
                       # weave's own code is in there, and the timers run it outside every sandbox
                       "allowWrite": [*(r["trees"] for r in d["repos"].values()), str(cache), *ask]},
        **({"credentials": {"envVars": [{"name": v, "mode": "deny"} for v in d["vars"]]}} if d.get("vars") else {})}}


def _merge(was: dict, more: dict, at: tuple = ()) -> tuple[dict, list]:
    """(settings with `more` in them, what that changed): lists get what they lack, values are set, the rest stays."""
    out, did = json.loads(json.dumps(was)), []
    for k, v in more.items():
        where = [*at, k]
        if k in out and type(out[k]) is not type(v):
            raise HiddenError(f"{'.'.join(where)} isn't laid out as weave knows it. Nothing was changed")
        if isinstance(v, dict):
            if k not in out:
                out[k] = {}
                did.append(["made", where])
            out[k], sub = _merge(out[k], v, tuple(where))
            did += sub
        elif isinstance(v, list):
            if k not in out:
                out[k] = []
                did.append(["made", where])
            if new := [x for x in v if x not in out[k]]:
                out[k] = out[k] + new
                did.append(["added", where, new])
        elif out.get(k) != v:
            did.append(["set", where, v, out.get(k)])
            out[k] = v
    return out, did


def _unmerge(now: dict, did: list) -> dict:
    """The settings without what weave put in. What the user changed since stays."""
    d = json.loads(json.dumps(now))
    for what, where, *x in reversed(did):
        at = d
        for k in where[:-1]:
            at = at.get(k) if isinstance(at, dict) else None
        k = where[-1]
        if not isinstance(at, dict) or k not in at:
            continue
        if what == "added" and isinstance(at[k], list):
            at[k] = [v for v in at[k] if v not in x[0]]
        elif what == "set" and at[k] == x[0]:
            if x[1] is None:
                del at[k]
            else:
                at[k] = x[1]
        elif what == "made" and at[k] in ({}, []):
            del at[k]
    return d


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return T.ask(["git", *args], repo)


def _settings(p: Path) -> tuple[dict, str]:
    try:
        return G._read(p)
    except G.GuardError as exc:
        raise HiddenError(str(exc)) from None


def _put(p: Path, more: dict, old: dict | None) -> dict:
    """Bring one settings file up to date. Returns the record that takes it out again."""
    now, text = _settings(p)
    bare = _unmerge(now, old["did"]) if old else now
    new, did = _merge(bare, more)
    rec = {"did": did, "fresh": old["fresh"] if old else not p.exists()}
    if not old and p.exists() and not p.with_name(p.name + BEFORE).exists():       # another project's switch may have kept the first one
        shutil.copy2(p, p.with_name(p.name + BEFORE))        # beside it, with its permissions
    if new != now or not p.exists():
        G._write(p, new, text)
    return rec


def _hand_on(rec: dict, d: dict) -> dict:
    """Antigravity has one file for all projects. What another project still needs, and how the file was before any of them,
    goes to that project's record; what is left goes out now."""
    others = [o for o in HI.projects() if o["root"] != d["root"] and (o.get("put") or {}).get("antigravity")]
    if not others:
        return rec
    need = {x for o in others for x in antigravity(o)["permissions"]["deny"]}
    kept, mine = [], []
    for what, where, *x in rec["did"]:
        if what != "added":
            kept.append([what, where, *x])
            continue
        for part, to in (([v for v in x[0] if v in need], kept), ([v for v in x[0] if v not in need], mine)):
            if part:
                to.append([what, where, part])
    heir = others[0]
    heir["put"]["antigravity"] = {"did": [*kept, *heir["put"]["antigravity"]["did"]], "fresh": rec["fresh"] or heir["put"]["antigravity"]["fresh"]}
    HI.save(heir)
    return {"did": mine, "fresh": False, "shared": True}


def _take(p: Path, rec: dict) -> None:
    before = p.with_name(p.name + BEFORE)
    if p.exists():
        now, text = _settings(p)
        bare = _unmerge(now, rec["did"])
        if rec["fresh"] and not bare:
            p.unlink()
            with contextlib.suppress(OSError):
                p.parent.rmdir()                             # only when nothing else is in it
        elif before.exists() and _settings(before)[0] == bare:
            G.put(p, before.read_bytes().decode("utf-8"))    # to the letter
        elif bare != now:
            G._write(p, bare, text)
    if not rec.get("shared"):
        before.unlink(missing_ok=True)


def _exclude(repo: Path, lines: list[str], on: bool) -> list[str]:
    """Keep files of weave's out of `git status`, in the repo's own list that git never commits. Returns the lines it added."""
    r = _git(repo, "rev-parse", "--git-path", "info/exclude")
    if r.returncode:
        return []
    p = repo / r.stdout.strip()
    text = T.read(p) if p.exists() else ""
    have = text.splitlines()
    if on:
        new = [x for x in lines if x not in have]
        if new:
            p.parent.mkdir(parents=True, exist_ok=True)
            T.write(p, text + ("\n" if text and not text.endswith("\n") else "") + "\n".join(new) + "\n")
        return new
    if any(x in have for x in lines):
        T.write(p, "".join(x for x in text.splitlines(keepends=True) if x.rstrip("\n") not in lines))
    return []


# ---------------------------------------------------------------- Antigravity

def antigravity(d: dict) -> dict:
    """Its rules cover its file tools; its sandbox reads the same rules for commands."""
    return {"permissions": {"deny": [f"read_file({system.slash(p)})" for p in (*paths(d), *folders(d))]}}


# ---------------------------------------------------------------- Codex

def codex_args(d: dict, wt: Path | None = None, common: str = "", own: str = "", read_only: bool = False) -> list[str]:
    """`-c` lines for a permission profile. With `never`, a command that needs more than the profile fails: nothing can let it out."""
    fs = {str(p): "deny" for p in (*paths(d), *folders(d))}
    if not read_only:
        fs |= {str(p): "write" for p in (common, own) if p}
        fs |= {str(errands() / "ask"): "write", str(errands() / "done"): "read"} if d.get("commands") else {}
        fs |= {str(p): "read" for p in git_runs(common, own)}
    table = "{" + ", ".join(f"{_toml(k)} = {_toml(v)}" for k, v in fs.items()) + "}"
    out = ['default_permissions = "weave"', f'permissions.weave.extends = "{":read-only" if read_only else ":workspace"}"',
           f"permissions.weave.filesystem = {table}", 'approval_policy = "never"', "allow_login_shell = false"]
    if d.get("vars"):
        out.append(f"shell_environment_policy.exclude = [{', '.join(_toml(v) for v in d['vars'])}]")
    return out


def git_runs(common: str, own: str = "") -> list[Path]:
    """What in a repo's git folder runs, or names what runs, the next time that someone uses git there, outside any sandbox."""
    return [Path(common) / x for x in ("hooks", "config", "config.worktree")] + ([Path(own) / x for x in ("config.worktree", "commondir", "gitdir")] if own else []) if common else []


def _toml(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


# ---------------------------------------------------------------- Sessions that weave starts

def flags(name: str, d: dict, wt: Path, common: str = "", own: str = "", pay: bool = False, brief: Path | str = "") -> list[str]:
    """What a Session of this app with nobody there gets on its command line, in a project whose switch is on."""
    _make()
    d = everywhere(d)
    if name == "claude-code":
        return ["--settings", json.dumps({**({} if pay else json.loads(G.blank())), **claude(d)})]
    if name == "codex":
        # not the user's settings and rules: either can start programs outside the sandbox, or switch the profile off
        mine = G._toml(Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml")
        mine["windows.sandbox"] = (mine.get("windows") or {}).get("sandbox") if isinstance(mine.get("windows"), dict) else None
        keep = [f"{k} = {_toml(mine[k])}" for k in ("model", "model_reasoning_effort", "windows.sandbox") if isinstance(mine.get(k), str)]
        return ["--ignore-user-config", "--ignore-rules", *(x for c in [*keep, *codex_args(d, wt, common, own)] for x in ("-c", c))]
    if name == "antigravity":
        user = G._json(G.antigravity_settings()).get("permissions")
        deny = [x for x in (user or {}).get("deny", []) if isinstance(x, str)] if isinstance(user, dict) else []
        # The user's allow rules stay out: what they allow may run outside the sandbox. Without a rule of its own, a look at a file
        # outside the worktree ends the whole Session, since nobody is there to say yes (tried 2026-12-31)
        look = [f"read_file({system.slash(x)})" for x in dict.fromkeys([*([brief] if brief else []), d["root"], *(y for r in d["repos"].values() for y in (r["path"], r["trees"])),
                                                                             *([errands() / "done", HI.folder(), Path(__file__).resolve().parent] if d.get("commands") else [])])]
        rules = [*dict.fromkeys([*deny, *antigravity(d)["permissions"]["deny"], *(f"write_file({system.slash(p)})" for p in git_runs(common, own)),
                                "unsandboxed(*)", "mcp(*)"])]
        ask = ["--add-dir", str(errands() / "ask")] if d.get("commands") else []
        return [*ask, "--settings", json.dumps({"toolPermission": "proceed-in-sandbox", "enableTerminalSandbox": True, "permissions": {"allow": look, "deny": rules}})]
    raise HiddenError(HI.cannot(name))


def holes(name: str, where: list[Path]) -> list[str]:
    """Settings that let an app's commands past the block, each as "WHAT in FILE"."""
    if name == "codex":          # it reads such a path as a pattern, and then the file itself isn't blocked
        return [f"a path with one of *?[]{{}} in it: {p}" for f in where if (d := HI.on(f)) for p in paths(everywhere(d)) if re.search(r"[*?\[\]{}]", str(p))]
    if name != "claude-code":
        return []
    out = []
    project = [f / ".claude" / n for f in where for n in ("settings.json", "settings.local.json")]
    for p in dict.fromkeys([G.settings_path(), *G.managed_files(), *project]):
        s = G._json(p)
        box = s.get("sandbox") if isinstance(s.get("sandbox"), dict) else {}
        fs = box.get("filesystem") if isinstance(box.get("filesystem"), dict) else {}
        out += [f"{k} in {p}" for k, v in (("sandbox.excludedCommands", box.get("excludedCommands")), ("sandbox.filesystem.allowRead", fs.get("allowRead")),
                                          ("sandbox.filesystem.disabled", fs.get("disabled")), ("hooks", p in project and s.get("hooks")),
                                          ("sandbox.enabled = false", box.get("enabled") is False and p not in project),
                                          ("sandbox.allowUnsandboxedCommands", box.get("allowUnsandboxedCommands") is True and p not in project)) if v]
    return out


# ---------------------------------------------------------------- the switch

def put(d: dict, names: tuple[str, ...] = ("claude-code", "antigravity")) -> None:
    """Put the list into the apps' settings and remember how to take it out. Also brings an earlier one up to date."""
    was = d.get("put") or {}
    done: dict = {"claude": dict(was.get("claude") or {}), "exclude": dict(was.get("exclude") or {})}
    if was.get("antigravity"):
        done["antigravity"] = was["antigravity"]
    repos = [Path(p) for p in dict.fromkeys(r["path"] for r in d["repos"].values())] if "claude-code" in names else []
    for repo in repos:           # before anything is changed
        if _git(repo, "ls-files", "--error-unmatch", LOCAL).returncode == 0:
            raise HiddenError(f"git holds {repo / LOCAL}, so weave can't keep settings for this computer in it. Take it out of git first: "
                              f"git rm --cached {LOCAL}. Nothing was changed")
        _merge(_settings(repo / LOCAL)[0], claude(d))
    _make()
    try:
        for repo in repos:
            lines = [f"/{LOCAL}", f"/{LOCAL}{BEFORE}"]
            done["exclude"][str(repo)] = [*dict.fromkeys([*done["exclude"].get(str(repo), []), *_exclude(repo, lines, True)])]
            done["claude"][str(repo)] = _put(repo / LOCAL, claude(d), done["claude"].get(str(repo)))
        if "antigravity" in names:
            done["antigravity"] = _put(G.antigravity_settings(), antigravity(d), done.get("antigravity"))
    finally:                     # also when it stops half way, so that `take` can undo the half
        d["put"] = done
        HI.save(d)


def take(d: dict) -> None:
    """Take everything out again."""
    done = d.get("put") or {}
    for repo, rec in (done.get("claude") or {}).items():
        _take(Path(repo) / LOCAL, rec)
    if done.get("antigravity"):
        _take(G.antigravity_settings(), _hand_on(done["antigravity"], d))
    for repo, lines in (done.get("exclude") or {}).items():
        if lines and Path(repo).is_dir():
            _exclude(Path(repo), lines, False)
    d.pop("put", None)
    d["on"] = False
    HI.save(d)


def state(d: dict) -> dict[str, str]:
    """on | part | off, for each app whose settings hold the list. Reads the settings, not what weave remembers."""
    done = d.get("put") or {}

    def whole(p: Path, want: dict) -> bool:
        try:
            return not _merge(_settings(p)[0], want)[1]
        except HiddenError:
            return False
    out = {"claude-code": all(whole(Path(repo) / LOCAL, claude(d)) for repo in done.get("claude") or [])} if done.get("claude") else {}
    if done.get("antigravity"):
        out["antigravity"] = whole(G.antigravity_settings(), antigravity(d))
    return {k: "on" if v else "part" for k, v in out.items()}
