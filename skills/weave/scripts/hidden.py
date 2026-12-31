"""hidden: which files and variables of a project agents may not read, and which apps can be trusted with that (v0.33, ADR-0016).

The user approves a list for each project, by name; no value is ever stored. Everything is for one computer:

  ~/.weave/secrets/<project>.json   the list, the approved commands, and what the switch put into each app's settings
  ~/.weave/secrets/tried.json       what each app did in a trial with a made-up secret, by its version

`blocks.py` puts the list into the apps' settings, `probe.py` tries them, `errand.py` runs what needs the secrets.
Standard library only.
"""
from __future__ import annotations

import contextlib
import fnmatch
import functools
import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import allowance as AL
import guard as G
import redact
import system
import textio as T
import workspace
import wtsetup

# A project with secret files gets no unattended Session even before its switch is on: the user's decision, 2026-12-31
# (docs/proposals/v0-33.md, section 3). False: only a project whose switch is on is held to its apps' trials.
BEFORE_ON = True

ABLE = ("claude-code", "codex", "antigravity")      # weave knows how to ask these to block, and tries them
TITLES = {"claude-code": "Claude Code", "codex": "Codex", "antigravity": "Antigravity", "opencode": "OpenCode", "hermes": "Hermes", "pi": "Pi",
          "cursor": "Cursor", "grok": "Grok Build"}
MORE = ("*.p12", "*.pfx", "*.jks", "*.keystore", "id_rsa", "id_ed25519", "id_ecdsa", ".pgpass", ".netrc", "*.tfvars", "credentials.json",
        "service-account*.json", "service_account*.json", "secrets.json", "secrets.yml", "secrets.yaml", "secrets.toml")
SKIP = redact.PRUNE | {"target", ".next", ".cache", ".gradle", "Pods", ".weave"}


class HiddenError(Exception):
    pass


@dataclass
class Suggestion:
    files: list[str] = field(default_factory=list)      # to hide, relative to the project
    tracked: list[str] = field(default_factory=list)    # look secret, but git holds them: hiding the file hides nothing
    vars: list[str] = field(default_factory=list)


def title(name: str) -> str:
    return TITLES.get(name, name)


# ---------------------------------------------------------------- what weave remembers on this computer

def folder() -> Path:
    return Path.home() / ".weave" / "secrets"


def store_path(root: Path | str) -> Path:
    root = os.path.realpath(root)
    slug = re.sub(r"[^a-z0-9]+", "-", Path(root).name.lower()).strip("-") or "project"
    return folder() / f"{slug}-{hashlib.sha256(os.path.normcase(root).encode()).hexdigest()[:10]}.json"


def save(d: dict) -> None:
    old = d.pop("was_at", "")
    G.put(store_path(d["root"]), json.dumps(d, indent=1) + "\n")
    if old:
        store_path(old).unlink(missing_ok=True)
    forget()


def drop(root: Path | str) -> None:
    store_path(root).unlink(missing_ok=True)
    forget()


@functools.lru_cache(maxsize=None)
def _all(where: str) -> tuple[dict, ...]:
    out = []
    for p in sorted(Path(where).glob("*.json")) if Path(where).is_dir() else []:
        if p.name == "tried.json":
            continue
        try:
            d = T.load_json(p)
        except (OSError, ValueError) as exc:
            raise HiddenError(f"{p} can't be read ({exc}), so weave can't tell what is secret there") from None
        if isinstance(d, dict) and d.get("root"):
            out.append(d)
    return tuple(out)


def projects() -> list[dict]:
    return [json.loads(json.dumps(d)) for d in _all(str(folder()))]


def forget() -> None:
    """Look again: files on disk changed."""
    for f in (_all, _suggest, _version):
        f.cache_clear()


def born(root: Path | str) -> str:
    """The first commit of a project's repo: it stays the same when the folder moves."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        r = subprocess.run(["git", "rev-list", "--max-parents=0", "HEAD"], cwd=root, capture_output=True, **T.TEXT, timeout=20)
        return (r.stdout.split() or [""])[-1]
    return ""


def moved_here(root: str) -> dict | None:
    """The list of a project that was at another place, which is gone, now that it is here. `was_at` names that place."""
    gone = [d for d in projects() if d.get("born") and not Path(d["root"]).exists()]
    if not gone or not (b := born(root)) or not (d := next((d for d in gone if d["born"] == b), None)):
        return None
    old, new = Path(d["root"]), Path(root)
    at = lambda p: str(new / Path(p).relative_to(old)) if Path(p).is_relative_to(old) else p  # noqa: E731
    put = d.get("put") or {}
    if put:
        d["put"] = {**put, **{k: {at(p): v for p, v in (put.get(k) or {}).items()} for k in ("claude", "exclude")}}
    return {**d, "root": root, "on": False, "was_at": str(old)}


def main_of(path: Path | str) -> Path:
    """The main checkout that a folder belongs to, also from a linked worktree. The folder itself when git knows nothing of it."""
    p = Path(os.path.realpath(path))
    for d in (p, *p.parents):
        g = d / ".git"
        if g.is_dir():
            return d
        with contextlib.suppress(OSError):
            if g.is_file():
                at = Path(os.path.realpath(d / T.read(g).removeprefix("gitdir:").strip()))
                return at.parents[2] if at.parent.name == "worktrees" and at.parents[1].name == ".git" else d
    return p


def of(path: Path | str) -> dict | None:
    """The approved list that covers a folder: the project's own folders, its worktrees and what is in them."""
    here, best = Path(os.path.realpath(path)), ((0, False), None)
    main = main_of(here)
    for d in projects():
        its = any(system.inside(main, r["path"]) for r in d["repos"].values())         # two projects may keep their worktrees in one folder
        for top in {d["root"], *(x for r in d["repos"].values() for x in (r["path"], r["trees"]))}:
            if (len(top), its) > best[0] and any(system.inside(s, top) for s in (here, main)):
                best = ((len(top), its), d)
    return best[1]


def on(path: Path | str) -> dict | None:
    """The same, only when the switch is on there."""
    d = of(path)
    return d if d and d.get("on") else None


def files(root: Path | str) -> list[str] | None:
    """What the user approved as secret in a project, relative to it; None when nothing was approved yet."""
    d = of(root)
    return list(d["files"]) if d else None


# ---------------------------------------------------------------- what looks secret

def suggest(root: Path | str, trees: tuple[str, ...] = ()) -> Suggestion:
    """What looks secret in a project. Example files are left out. Values are neither kept nor shown."""
    s = _suggest(os.path.realpath(root), tuple(trees))
    return Suggestion(list(s.files), list(s.tracked), secret_vars())


def looks_secret(p: Path) -> bool:
    n = p.name
    if n.endswith(redact.NOT_REAL) or not (wtsetup.secret_names([n]) or any(fnmatch.fnmatch(n, g) for g in MORE)):
        return False
    if n.endswith(".pem"):       # most are certificates, which everyone may read
        with contextlib.suppress(OSError):
            return "PRIVATE KEY" in T.read(p, "replace")[:redact.MAX_FILE]
    return True


@functools.lru_cache(maxsize=None)
def _suggest(root: str, trees: tuple[str, ...]) -> Suggestion:
    found: dict[str, list[str]] = {}                 # by the repo that holds them
    repo_of = {root: root}
    for d, subs, names in os.walk(root):
        repo_of.setdefault(d, d if os.path.exists(os.path.join(d, ".git")) else repo_of.get(os.path.dirname(d), root))
        subs[:] = [] if "pyvenv.cfg" in names else sorted(x for x in subs if x not in SKIP and os.path.join(d, x) not in trees)
        found.setdefault(repo_of[d], []).extend(p for n in names if looks_secret(Path(p := os.path.join(d, n))))
    s = Suggestion()
    for repo, ps in found.items():
        held = _held(repo, ps)
        for p in ps:
            (s.tracked if p in held else s.files).append(Path(os.path.relpath(p, root)).as_posix())
    s.files.sort()
    s.tracked.sort()
    return s


def _held(repo: str, ps: list[str]) -> set[str]:
    """Which of these files git has in the repo's current commit or index."""
    if not ps:
        return set()
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        r = subprocess.run(["git", "--literal-pathspecs", "ls-files", "-z", "--", *ps], cwd=repo, capture_output=True, **T.TEXT, timeout=20)
        return {os.path.join(repo, *x.split("/")) for x in r.stdout.split("\0") if x}
    return set()


def secret_vars(environ: dict | None = None) -> list[str]:
    """Names of the shell's variables that look secret. Not the ones that mark a Session of an app."""
    env = os.environ if environ is None else environ
    own = (*AL.SESSION_ENV, "PWD", "OLDPWD", "SSH_*", "GIT_CONFIG_*")
    return sorted(k for k, v in env.items() if v and redact.secret_name(k) and not any(fnmatch.fnmatch(k, g) for g in own))


def missing(d: dict) -> list[str]:
    """Files that look secret now, but which the user was never asked about."""
    known = {*d["files"], *d.get("out", [])}
    return [f for f in suggest(d["root"], tuple(r["trees"] for r in d["repos"].values())).files if f not in known]


# ---------------------------------------------------------------- which apps are trusted here

def tried_path() -> Path:
    return folder() / "tried.json"


def trials() -> dict:
    with contextlib.suppress(OSError, ValueError):
        d = T.load_json(tried_path())
        return d if isinstance(d, dict) else {}
    return {}


def note_trial(name: str, result: dict) -> None:
    G.put(tried_path(), json.dumps({**trials(), name: result}, indent=1) + "\n")


@functools.lru_cache(maxsize=None)
def _version(exe: str) -> str:
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        r = subprocess.run([exe, "--version"], capture_output=True, **T.TEXT, timeout=20, stdin=subprocess.DEVNULL)
        if m := re.search(r"\d+(?:\.\d+)+\S*", r.stdout):
            return m[0]
    return ""


def version_of(name: str, exe: str = "") -> str:
    """The version of an app that would start here, or '' when it doesn't say."""
    return _version(exe or AL.CAN_READ.get(name, name))


def cannot(name: str) -> str:
    """Why an app can't keep an agent from a file on this system, whatever its settings, or ''."""
    if name not in ABLE:
        return f"{title(name)} can't keep its agents from reading a file"
    if name == "claude-code" and system.WINDOWS:
        return "Claude Code can't keep its commands from reading a file on Windows itself; use it in WSL"
    return ""


def untrusted(name: str, exe: str = "", variables: bool = False) -> str:
    """Why an app isn't trusted here with a project whose switch is on, or ''. `variables`: some are on its list."""
    if why := cannot(name):
        return why
    t, again = trials().get(name), "→ weave settings secrets try"
    if not t or t.get("system") != system.NAME:
        return f"{title(name)} wasn't tried with a made-up secret on this computer yet {again}"
    if not t.get("ok"):
        return f"an agent in {title(name)} read a made-up secret on this computer" if "read" in t.get("what", {}).values() else \
            f"the last trial of {title(name)} with a made-up secret wasn't clear {again}"
    if (v := version_of(name, exe)) != t.get("version") or not v:
        return f"{title(name)} was updated since its trial ({t.get('version')} → {v or 'a version it does not tell'}) {again}"
    if variables and t.get("what", {}).get("variable") != "blocked":
        return f"{title(name)} doesn't keep the variables on the project's list from its agents"
    return ""


def readable(folder: Path | str) -> list[str]:
    """The secret files that keep unattended work out of a project whose switch isn't on."""
    if not BEFORE_ON or on(folder):
        return []
    d, main = of(folder), main_of(folder)
    return missing({**d, "files": []}) if d else suggest(workspace.enclosing_hub(main) or main).files


def why_not(name: str, folders: list[Path], exe: str = "", how: str = "") -> str:
    """Why no Session may start here with nobody there, or ''. `how`: a way of starting that weave's trial doesn't cover."""
    import blocks            # it needs this module first
    for f in dict.fromkeys(folders):
        d = of(f)
        if not d or not d.get("on"):
            if readable(f):
                return "this project has secret files that agents can read → weave settings secrets on, in your own terminal"
            continue
        if not d["files"] and not d.get("vars"):
            continue
        if new := missing(d):
            return f"{', '.join(new[:3])} looks secret and isn't on the project's list → weave settings secrets on, in your own terminal"
        if why := untrusted(name, exe, bool(d.get("vars"))) or how:
            return f"this project has secrets, and {why}"
        # what an app reads in the main checkout counts in a worktree too
        if gaps := blocks.holes(name, [*dict.fromkeys([*folders, main_of(f), *(Path(r["path"]) for r in d["repos"].values())])]):
            return f"this project has secrets, and these settings let {title(name)}'s commands past the block: {'; '.join(gaps[:3])}"
    return ""


def kept(folder: Path) -> str:
    """A Helper copies the user's own files for a project into each worktree, where every agent can read them."""
    return f"{folder} holds secret files that its agents could read; keep a project's secrets off a Helper" if BEFORE_ON and folder.is_dir() and suggest(folder).files else ""


def loose(name: str, exe: str = "") -> str:
    """Why a Session that the user opens, or watches in another app, isn't held as one that weave starts in the background, or ''."""
    if name == "codex":
        return "Codex holds only the Sessions that weave starts in the background, unless you add weave's profile to it (`weave settings secrets print codex`)"
    if name == "antigravity":
        return "Antigravity's Auto mode can run a command outside its sandbox, and its desktop app has rules of its own"
    own = (trials().get(name) or {}).get("own")
    return "" if own and not {"read", "unclear"} & {*own.values()} else \
        f"weave hasn't seen a Session of {title(name)} that you open yourself keep a made-up secret hidden"


def warning(name: str, folders: list[Path], exe: str = "") -> str:
    """What the user should know before a Session they watch starts here, or ''. They decide."""
    import blocks
    held = [d for f in folders if (d := on(f)) and d["files"] + d.get("vars", [])]
    why = why_not(name, folders, exe) or (loose(name, exe) if held else "")
    if not why and any(blocks.state(d).get(name, "part") != "on" for d in held):
        why = f"weave's settings for {title(name)} are missing here, or part of them → weave settings secrets on"
    return f"agents may read this project's secrets: {why}" if why else ""
