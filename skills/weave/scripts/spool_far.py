"""spool_far: what a Move does on the other computer (v0.25, ADR-0031). Standard library only, one file.

spool.py sends this file over SSH and runs it there, one operation per connection: nothing is installed. spool.py
also imports it, so both ends list files, read git and decide what is rebuildable with the same code.

Everything it answers is a file name, a count, a size, a hash or a fixed word, or what weave itself prints there. Text from git or
docker, which can quote a remote's address or a file's content, never leaves this file.
"""
import contextlib
import fnmatch
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import time
import uuid
from io import BytesIO
from pathlib import Path

WINDOWS = os.name == "nt"

MARK = "WEAVE-SPOOL "          # starts the one line of output spool.py reads
CHUNK = 1 << 20
SPLIT_REFS = "refs/weave/split/"
MAX_SUGGESTED = 6
BY_NAME = {"node_modules", "__pycache__"}
TAG = b"Signature: 8a477f597d28d172789f06886806bc55"      # https://bford.info/cachedir/
TOOL_DIRS = ("%ProgramFiles%/Git/cmd", "%LOCALAPPDATA%/Programs/Git/cmd", "%ProgramFiles%/Docker/Docker/resources/bin") if WINDOWS else \
    ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin", "/usr/bin", "/bin", "/usr/sbin")
SKILL_DIRS = ("~/.claude/skills", "~/.agents/skills", "~/.hermes/skills", "~/.gemini/config/skills")
# weave's own files that belong to one copy only, relative to the project folder
OWN = {".orchestrator/claude-settings.json", ".orchestrator/move.json", ".orchestrator/copy.json", ".orchestrator/copies.json", ".orchestrator/COPY.md", ".orchestrator/.lock", ".orchestrator/claims",
       ".orchestrator/carried", ".orchestrator/carried.json", ".orchestrator/rejoin.json", ".orchestrator/moves/pending.json", ".orchestrator/moves/log.txt", ".orchestrator/moves/set-up.txt"}
JOURNALS = {"journal.json", "volumes.json"}      # in the staging folder: what a swap did, so it can be put back
SETUP_MARKER = "weave-setup.json"


class Far(Exception):
    """A problem described in fixed words and file names only."""


# ---------------------------------------------------------------- names and bytes, the same on every system

def slash(p):
    """A path as every system reads it."""
    return p.replace("\\", "/") if WINDOWS else p


def under(path, top):
    """`path` as it is named inside `top`, with `/`."""
    return slash(os.path.relpath(path, top))


def encode(text):
    return text.encode("utf-8", "surrogateescape")


def decode(b):
    return b.decode("utf-8", "surrogateescape")


def drop(path):
    """Delete a file, also one git made read-only, which Windows refuses to delete."""
    try:
        os.unlink(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        os.unlink(path)


def drop_tree(path):
    for left in ((3, 2, 1, 0) if WINDOWS else (0,)):
        try:
            return shutil.rmtree(path)
        except OSError:
            if not left:
                raise
            for d, _, files in os.walk(path):
                for f in files:
                    with contextlib.suppress(OSError):
                        os.chmod(os.path.join(d, f), stat.S_IWRITE)
            time.sleep(0.2)


# ---------------------------------------------------------------- git, quietly

def git_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in ("GIT_SSH_COMMAND", "GIT_SSH")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")   # `git status` must not rewrite the index
    return env


def git(cwd, *args, stdin=None, env=None, check=True):
    """git's stdout as text. A failure names the command's first word and exit code, never git's own message."""
    r = subprocess.run(["git", *args], cwd=str(cwd), input=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       env=dict(git_env(), **(env or {})))
    if r.returncode != 0:
        if check:
            word = next((a for a in args if not a.startswith("-") and "=" not in a), "git")
            raise Far(f"git {word} failed (exit {r.returncode})")
        return None
    return decode(r.stdout)


def refs_of(repo):
    out = git(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(x.split(" ", 1) for x in out.splitlines() if " " in x)


def checkout_facts(path, gone=()):
    """HEAD and what `git status` says but for the new files `gone`, without this account's global ignore file (it differs between computers)."""
    head = (git(path, "rev-parse", "--verify", "-q", "HEAD", check=False) or "").strip()
    ref = (git(path, "symbolic-ref", "-q", "HEAD", check=False) or "").strip()
    st = git(path, "-c", "core.excludesFile=/dev/null", "-c", "core.fsmonitor=false", "status", "--porcelain", "-z",
             "--untracked-files=all")
    rows = sorted(x for x in st.split("\0") if x and not (x.startswith("?? ") and x[3:] in gone))
    return {"head": head, "ref": ref, "status": hashlib.sha256(encode("\0".join(rows))).hexdigest(), "dirty": len(rows)}


def stashes(repo):
    return (git(repo, "stash", "list", "--format=%H", check=False) or "").split()


# ---------------------------------------------------------------- a file as git and the other systems see it
# On Windows git writes `\r\n` into text files, keeps links as small files and has no mode for "may be run". A copy is always
# listed, compared and sent as a Mac or Linux has it, so two copies on different systems can be compared file by file.

_views = {}


def git_view(checkout):
    """{path: "text", "link", "run"} of the tracked files of a checkout that differ between Windows and the others."""
    gd = os.path.join(checkout, ".git")
    with contextlib.suppress(OSError):
        if os.path.isfile(gd):
            with open(gd, encoding="utf-8", errors="surrogateescape") as fh:
                gd = os.path.join(checkout, fh.read().removeprefix("gitdir:").strip())
        st = os.stat(os.path.join(gd, "index"))
        sig = (st.st_mtime_ns, st.st_size)
        if _views.get(checkout, ("",))[0] != sig:
            auto = (git(checkout, "config", "core.autocrlf", check=False) or "").strip().lower() in ("true", "input")
            _views[checkout] = sig, view_of(git(checkout, "ls-files", "-s", "--eol", "-z", check=False) or "", auto)
        return _views[checkout][1]
    return {}


def view_of(listed, auto):
    out = {}
    for x in listed.split("\0"):
        if x.count("\t") < 2:
            continue
        meta, eol, name = x.split("\t", 2)
        index, _, attr = eol.partition("attr/")
        how = {"120000": "link", "100755": "run"}.get(meta[:6], "")
        # git turns `\r\n` into `\n` when it reads such a file, unless what it holds already has `\r\n`
        if how != "link" and index.split()[0] in ("i/lf", "i/none") and "-text" not in attr and "eol=crlf" not in attr and ("text" in attr or auto):
            how += " text"
        if how:
            out[name] = how
    return out


def kind_of(path):
    """What `git_view` says of one file."""
    d = os.path.dirname(path)
    while not os.path.lexists(os.path.join(d, ".git")):
        if d == (d := os.path.dirname(d)):
            return ""
    return git_view(d).get(under(path, d), "")


def content(path):
    """A small file's bytes, as a Mac or Linux has them."""
    with open(path, "rb") as fh:
        b = fh.read()
    return b.replace(b"\r\n", b"\n") if WINDOWS and b"\r\n" in b and b"\0" not in b[:8000] and "text" in kind_of(path) else b


def reader(path):
    """The file to send, open: its real bytes, or on Windows git's own text."""
    return BytesIO(content(path)) if WINDOWS and "text" in kind_of(path) else open(path, "rb")


def size_of(path):
    return len(content(path)) if WINDOWS and "text" in kind_of(path) else os.path.getsize(path)


def make_link(target, path):
    """A link, or on Windows what git makes there of one: a file that holds its target."""
    if WINDOWS:
        with open(path, "wb") as fh:
            fh.write(encode(target))
    else:
        os.symlink(target, path)


def link_target(path):
    """Where a link leads; None for anything else."""
    if os.path.islink(path):
        return slash(os.readlink(path))
    if WINDOWS and os.path.isfile(path) and os.path.getsize(path) < 5000:
        with open(path, "rb") as fh:
            return decode(fh.read())
    return None


def unix_mode(rel, how, folder):
    """The mode a file from Windows gets on a Mac or Linux: git says what may be run, and what may hold a secret is the owner's alone."""
    name, kept = rel.rsplit("/", 1)[-1], re.search(r"(^|/)\.orchestrator/(moves|carried)(/|$)", rel)
    if folder:
        return 0o700 if kept else 0o755
    if in_git(rel):
        return 0o444 if "/objects/" in rel else 0o755 if "/hooks/" in rel and not name.endswith(".sample") else 0o644
    if kept or name.startswith(".env") or name.endswith((".env", ".pem", ".key")):
        return 0o600
    return 0o755 if "run" in how else 0o644


# ---------------------------------------------------------------- listing files

def is_cache(d):
    """Why a folder can be made again ('' when loom can't tell): its name, a virtualenv's file, or the cache marker."""
    if os.path.basename(d) in BY_NAME:
        return "name"
    top, name = os.path.split(d)
    if name == "Pods" and os.path.isfile(os.path.join(top, "Podfile")) or \
            name == "bundle" and os.path.basename(top) == "vendor" and os.path.isfile(os.path.join(os.path.dirname(top), "Gemfile")):
        return "packages"           # CocoaPods and Bundler, built for one system
    with contextlib.suppress(OSError):
        if os.path.isfile(os.path.join(d, "pyvenv.cfg")):
            return "virtualenv"
        tag = os.path.join(d, "CACHEDIR.TAG")
        if os.path.isfile(tag):
            with open(tag, "rb") as fh:
                if fh.read(len(TAG)) == TAG:
                    return "cache"
    return ""


def rebuildable(d, checkout):
    """A cache git ignores, with no tracked file in it."""
    if not checkout or not is_cache(d):
        return False
    rel = under(d, checkout)
    if git(checkout, "check-ignore", "-q", "--", rel + "/", check=False) is None:
        return False
    return not (git(checkout, "ls-files", "-z", "--", rel, check=False) or "")


def tree_size(d):
    n = 0
    for base, _, files in os.walk(d):
        for f in files:
            with contextlib.suppress(OSError):
                n += os.lstat(os.path.join(base, f)).st_size
    return n


def walk(top, project=True):
    """Everything under `top` that travels. `project`: it is the project folder (weave's own files are known there).

    {"files": {rel: [kind, mode, size, mtime_ns, link]}, "skipped": [rel], "special": [rel], "unreadable": [rel],
     "repos": [rel], "linked": [rel of worktree or submodule checkouts]}. rel uses `/`; the top itself is "."."""
    out = {"files": {}, "skipped": [], "special": [], "unreadable": [], "repos": [], "linked": []}
    top = str(top)

    def visit(d, rel, checkout, in_git):
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name)
        except FileNotFoundError:
            return
        except OSError:
            out["unreadable"].append(rel or ".")
            return
        if not in_git:
            dot = next((e for e in entries if e.name == ".git"), None)
            if dot is not None:
                checkout = d
                out["repos" if dot.is_dir(follow_symlinks=False) else "linked"].append(rel or ".")
        for e in entries:
            r = f"{rel}/{e.name}" if rel else e.name
            if project and own(r):
                continue
            if in_git and e.name.startswith("fsmonitor--daemon"):
                continue
            try:
                st = e.stat(follow_symlinks=False)
                m, mode, n = st.st_mode, stat.S_IMODE(st.st_mode), st.st_size
                if WINDOWS:
                    if st.st_reparse_tag == 0xA0000003:        # a junction: a folder that is somewhere else
                        out["special"].append(r)
                        continue
                    how = git_view(checkout).get(under(e.path, checkout), "") if checkout and not in_git else ""
                    mode = unix_mode(r, how, stat.S_ISDIR(m))
                    if how == "link" and stat.S_ISREG(m) and (to := link_target(e.path)) is not None:
                        out["files"][r] = ["l", 0o777, 0, st.st_mtime_ns, to]
                        continue
                    n = len(content(e.path)) if "text" in how and stat.S_ISREG(m) else n
                if stat.S_ISLNK(m):
                    out["files"][r] = ["l", mode, 0, st.st_mtime_ns, slash(os.readlink(e.path))]
                elif stat.S_ISDIR(m):
                    if not in_git and e.name != ".git" and rebuildable(e.path, checkout):
                        out["skipped"].append(r)
                        continue
                    out["files"][r] = ["d", mode, 0, st.st_mtime_ns, ""]
                    visit(e.path, r, checkout, in_git or e.name == ".git")
                elif stat.S_ISREG(m):
                    if not os.access(e.path, os.R_OK) and os.path.lexists(e.path):
                        out["unreadable"].append(r)
                        continue
                    out["files"][r] = ["f", mode, n, st.st_mtime_ns, ""]
                else:
                    out["special"].append(r)
            except FileNotFoundError:
                continue              # gone since the folder was read, as when git packs its objects in the background
            except OSError:
                out["unreadable"].append(r)

    visit(top, "", None, False)
    return out


def digest(path, raw=False):
    """SHA-256 of a file as `reader` gives it; `raw`: of what is on the disk."""
    h = hashlib.sha256()
    with (open(path, "rb") if raw else reader(path)) as fh:
        while b := fh.read(CHUNK):
            h.update(b)
    return h.hexdigest()


def event_count(folder):
    try:
        with open(os.path.join(folder, ".orchestrator", "events.jsonl"), "rb") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def in_git(rel):
    return ".git" in rel.split("/")


def own(rel):
    """One of weave's files that belong to one copy only, in the project's record or a Child repo's (ADR-0035)."""
    i = rel.find("/.orchestrator/")
    return (rel[i + 1:] if i >= 0 else rel) in OWN


def weaves(rel, kids=()):
    """In weave's record: the project's, or that of a Child repo whose folder (`infra/`) is in `kids`."""
    return any(rel == f"{k}.orchestrator" or rel.startswith(f"{k}.orchestrator/") for k in ("", *kids))


def ignored(tops, keys):
    """Those of these files that git ignores, each asked of the checkout it is in."""
    by, out = {}, set()
    for k in keys:
        path = at(tops, k)
        d = os.path.dirname(path)
        while len(d) > len(tops[int(k.partition('/')[0])]) and not os.path.lexists(os.path.join(d, ".git")):
            d = os.path.dirname(d)
        by.setdefault(d, {})[under(path, d)] = k
    for d, names in by.items():
        got = git(d, "check-ignore", "-z", "--stdin", stdin=encode("\0".join(names) + "\0"), check=False) or ""
        out |= {names[x] for x in got.split("\0") if x in names}
    return out


def tracked(tops, key):
    path = at(tops, key)
    return bool(git(os.path.dirname(path), "ls-files", "-z", "--", os.path.basename(path), check=False))


def as_record(top, rel, v):
    """One listed file as a Split record holds it: [size, hash]."""
    return [v[2], digest(os.path.join(top, rel)) if v[0] == "f" else "link:" + v[4]]


def work_files(tops):
    """{key: [size, hash]} of the files of a copy, but for git's and weave's own."""
    out = {}
    for i, top in enumerate(tops):
        for rel, v in (walk(top, i == 0)["files"] if os.path.isdir(top) else {}).items():
            if v[0] != "d" and not in_git(rel) and not (i == 0 and weaves(rel)):
                with contextlib.suppress(OSError):
                    out[f"{i}/{rel}"] = as_record(top, rel, v)
    return out


def as_left(rec, tops, key):
    """Whether a file is still as weave's own test run left it (`rec["tested"]`)."""
    was, path = rec.get("tested", {}).get(key), at(tops, key)
    if not was:
        return False
    with contextlib.suppress(OSError):
        if os.path.islink(path):
            return was == [0, "link:" + slash(os.readlink(path))]
        return was == [size_of(path), digest(path)]
    return False


def note_test_run(folder, mid, tops, before):
    """Write into the record which files a test run made or changed. A file that the Live copy sent, or that someone here had
    made or changed before the run, is never the run's: what is written to it may be the user's, also while the run went on."""
    if not (rec := record_of(folder, mid)):
        return
    tested = {k: v for k, v in rec.get("tested", {}).items() if before.get(k, v) == v}      # changed since an earlier run: theirs from now on
    for k, v in work_files(tops).items():
        if k not in rec["files"] and v != before.get(k) and (k not in before or before[k] == tested.get(k)):
            tested[k] = v
    save(os.path.join(folder, ".orchestrator", "moves", f"{mid}.json"), {**rec, "tested": tested})


def changed_since(rec, tops, seen=None):
    """What differs from a Split record, in words: [] when this copy is as it was when the two parted. `seen` gets the files' names."""
    out, new = [], []
    for key, r in rec["repos"].items():
        path = at(tops, key)
        now = {k: v for k, v in (refs_of(path) if os.path.isdir(path) else {}).items() if k.startswith("refs/heads/")}
        if now != {k: v for k, v in r["refs"].items() if k.startswith("refs/heads/")}:
            out.append(f"branches{'' if key == '0/.' else ' in ' + key.split('/', 1)[1]}")
        if os.path.isdir(path) and "stashes" in r and stashes(path) != r["stashes"]:
            out.append(f"stashes{'' if key == '0/.' else ' in ' + key.split('/', 1)[1]}")
        head = (git(path, "rev-parse", "--verify", "-q", "HEAD", check=False) or "").strip() if os.path.isdir(path) else ""
        if head and head != r.get("heads", {}).get(key, head) and head not in now.values():
            out.append(f"commits on no branch{'' if key == '0/.' else ' in ' + key.split('/', 1)[1]}")
    kids = rec.get("records", {})
    if event_count(tops[0]) != rec["events"]:
        out.append("weave's history")
    out += [f"weave's history in {k.rstrip('/')}" for k, n in kids.items() if event_count(os.path.join(tops[0], k)) != n]
    stays, quiet = set(rec.get("links_left", [])), set(rec.get("ignored", []))         # `ignored`: test output and settings, which are no work
    left, n = {k: v for k, v in rec["files"].items() if k not in quiet}, 0
    for i, top in enumerate(tops):
        for rel, v in (walk(top, i == 0)["files"] if os.path.isdir(top) else {}).items():
            if v[0] == "d" or in_git(rel) or (i == 0 and weaves(rel, kids)) or f"{i}/{rel}" in stays or f"{i}/{rel}" in quiet:
                continue
            was = left.pop(f"{i}/{rel}", None)
            if was is None and as_left(rec, tops, f"{i}/{rel}"):        # a file the Live copy sent is compared with what it sent
                continue
            if was is None and rec.get("tracked"):
                new.append(f"{i}/{rel}")
            elif was is None or was[0] != v[2] or was[1] != (digest(os.path.join(top, rel)) if v[0] == "f" else "link:" + v[4]):
                n += 1
                seen is not None and seen.append(f"{i}/{rel}")
    new = sorted(set(new) - ignored(tops, new))
    gone = [k for k in left if not weaves(k.split("/", 1)[1], kids) or not k.startswith("0/")]
    n += len(new) + len(gone)
    if seen is not None:
        seen += new + gone
    if n:
        out.append(f"{n} file{'s' if n != 1 else ''}")
    return out


def at(tops, key):
    """The path of `<number of the folder>/<path in it>`."""
    i, _, rel = key.partition("/")
    return os.path.normpath(os.path.join(tops[int(i)], rel))


# ---------------------------------------------------------------- this computer

def computer_id():
    """A random name for this computer, so a Move back is known to join the same two folders. Kept in ~/.weave."""
    p = Path.home() / ".weave" / "computer-id"
    with contextlib.suppress(OSError):
        if t := p.read_text(encoding="utf-8").strip():
            return t
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(uuid.uuid4().hex + "\n", encoding="utf-8")
    return p.read_text(encoding="utf-8").strip()


def find_tools():
    path = os.environ.get("PATH", "").split(os.pathsep)
    path += [d for d in (os.path.expandvars(os.path.expanduser(d)) for d in TOOL_DIRS) if d not in path and "%" not in d]
    os.environ["PATH"] = os.pathsep.join(path)


def have_git():
    exe = shutil.which("git")
    if exe == "/usr/bin/git" and sys.platform == "darwin":   # Apple's stub opens an installer window when git isn't there
        r = subprocess.run(["xcode-select", "-p"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    return exe is not None


def weave_versions():
    """{version: path to loom.py} for each weave installed for this account."""
    out = {}
    for d in SKILL_DIRS:
        p = Path(os.path.expanduser(d)) / "weave" / "scripts" / "loom.py"
        with contextlib.suppress(OSError):
            if m := re.search(r'^LOOM_VERSION = "([^"]+)"', p.read_text(encoding="utf-8", errors="replace"), re.M):
                out.setdefault(m[1], str(p))
    return out


def the_folder(name):
    p = os.path.expanduser(name)
    if not os.path.isabs(p):
        p = os.path.join(os.path.expanduser("~"), p)
    return os.path.realpath(p)


def the_tops(folder, wts):
    """The project folder and its worktree folders, as this computer names them."""
    name = os.path.basename(folder)
    return [folder] + [os.path.normpath(os.path.join(folder, w.replace("{name}", name))) for w in wts]


def staging_of(folder, mid):
    return f"{folder}.incoming-{mid}"


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, data, mode=0o600):
    """Owner-only from the first byte, and whole or not at all."""
    tmp = f"{path}.tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
        fh.flush()
        os.fsync(fh.fileno())
    replace(tmp, path)


def replace(tmp, path):
    for left in range(20 if WINDOWS else 0, -1, -1):
        try:
            return os.replace(tmp, path)
        except PermissionError:           # Windows, while another program reads the old one
            if not left:
                raise
            time.sleep(0.05)


def record_of(folder, mid):
    return load(os.path.join(folder, ".orchestrator", "moves", f"{mid}.json"))


# ---------------------------------------------------------------- the Live copy and its Test copies (ADR-0047)

NO_PUSH = "this-is-a-test-copy.push-from-the-live-copy://"       # git knows no such kind of address, so a push to the remote's name fails, and says this


def values(repo, key):
    return (git(repo, "config", "--local", "--get-all", key, check=False) or "").splitlines()


def set_values(repo, key, new):
    if values(repo, key):
        git(repo, "config", "--local", "--unset-all", key)
    for v in new:
        git(repo, "config", "--local", "--add", key, v)


def pushing(repo, on):
    """Let a repo push to its remotes, or stop it. Reading stays as it is, and an own push address comes back later."""
    for name in (git(repo, "remote", check=False) or "").splitlines():
        key, kept = f"remote.{name}.pushurl", f"weave-copy.{name}.pushurl"
        blocked = NO_PUSH in values(repo, key)
        if not on and not blocked:
            set_values(repo, kept, values(repo, key))
            set_values(repo, key, [NO_PUSH])
        elif on and blocked:
            set_values(repo, key, values(repo, kept))
            set_values(repo, kept, [])


def copy_file(folder):
    return os.path.join(folder, ".orchestrator", "copy.json")


def note_of(c):
    """COPY.md: what a Session has to know of the copy it is in."""
    live, out = c.get("live") or {}, ["<!-- Written by weave. Don't edit it: weave writes it again. -->", ""]
    if c["kind"] == "live":
        return "\n".join([*out, "# This is the Live copy", "",
                          "It holds this project's newest work. Only here are plans approved, Tickets queued and merged, and branches pushed.",
                          "Copies of it are for testing: `weave copies` lists them.", ""])
    out += ["# This is a Test copy", "",
            f"- **The Live copy** is on {live.get('name') or 'another computer'}, in `{live.get('folder', '?')}`. Work goes on there.",
            f"- **Last refreshed:** {c.get('refreshed') or c.get('at', '?')}. It may be behind.",
            f"- **Secrets:** {'it holds some, or may' if c.get('secrets', True) else 'none'}.", "", "What a Session may do here:", ""]
    if c.get("secrets", True):
        out += ["- **No agent works in this copy**, since it holds secrets. Stop here and tell the user.",
                "- From the Live copy, weave runs the approved test commands here: `weave copies run COPY`."]
    else:
        out += ["- Try things and run tests. An edit made here stays here, unless the user has it brought into the Live copy.",
                "- Once, before the work starts, tell the user: the Live copy belongs on the computer they mainly use, so that it is never out of reach."]
    if c.get("docker"):
        out += [f"- A Docker stack started by hand gets a project name of its own, so that it shares nothing with another copy: `COMPOSE_PROJECT_NAME=<repo>-{c['docker']}`."]
    if n := c.get("loan"):
        out += [f"- **Build the Change `{n['mark']}`,** which was lent to this copy: plan, approve, queue and merge it into its own branch, as in any project.",
                f"  It may touch only: {', '.join(f'`{x}`' for x in n['areas'])}. A Ticket that needs another file waits.", "- Work on no other Change, and push nothing."]
        return "\n".join([*out, ""])
    return "\n".join([*out, "- Approve, queue, merge and push nothing: weave refuses, and git's own push is blocked.",
                      "- The user can make this the Live copy: `weave copies live`, in their own terminal.", ""])


def set_copy(folder, repos, c):
    """Say which kind of copy this is. `repos`: the paths of its repos."""
    if not c.get("family"):             # a teammate's copies of the same repo are another family, and nothing here is about them
        c["family"] = load(copy_file(folder)).get("family") or os.urandom(6).hex()
    save(copy_file(folder), c)
    note = os.path.join(folder, ".orchestrator", "COPY.md")
    with open(note + ".tmp", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(note_of(c))
    replace(note + ".tmp", note)
    for r in repos:
        pushing(r, c["kind"] == "live")


# ---------------------------------------------------------------- operations

def op_probe(q, _):
    """Facts about this computer and the destination. Changes nothing."""
    folder = the_folder(q["folder"])
    tops = the_tops(folder, q["wts"])
    up = os.path.dirname(folder)
    while not os.path.isdir(up):
        up = os.path.dirname(up)
    leftovers = sorted(n for n in (os.listdir(up) if os.access(up, os.R_OK) else [])
                       if n.startswith((os.path.basename(folder) + ".incoming-", os.path.basename(folder) + ".before-"))
                       and up == os.path.dirname(folder))
    home = os.path.expanduser("~")
    d = {"home": home, "folder": slash(folder), "tops": [slash(t) for t in tops], "arch": platform.machine(), "system": platform.system(), "long": long_paths(),
         "git": have_git(), "weave": weave_versions(), "free": shutil.disk_usage(up).free, "writable": WINDOWS or os.access(up, os.W_OK | os.X_OK),
         "leftovers": leftovers, "docker": docker_ok() if q.get("docker") else None, "computer": f"{sys.platform}"}
    if d["git"]:
        d["identity"] = bool((git(home, "config", "--global", "user.email", check=False) or "").strip())
        d["lfs"] = git(home, "lfs", "version", check=False) is not None
        d["there"] = existing(tops)
    return d


def long_paths():
    """Whether a path may be longer than 259 characters here."""
    if not WINDOWS:
        return True
    import winreg
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as k:
        return winreg.QueryValueEx(k, "LongPathsEnabled")[0] == 1
    return False


def existing(tops):
    """What is already at the destination, or None: names, sizes and commit ids, so the sender can say what it lacks."""
    if not any(os.path.lexists(t) for t in tops):
        return None
    if os.path.isdir(tops[0]) and not os.listdir(tops[0]) and not any(os.path.lexists(t) for t in tops[1:]):
        return None
    out = {"repo": False, "roots": [], "refs": {}, "dirty": {}, "files": {}, "move": {}, "unchanged": False, "splits": {}}
    for i, top in enumerate(tops):
        if not os.path.isdir(top):
            continue
        w = walk(top, i == 0)
        for rel in w["repos"]:
            with contextlib.suppress(Far):
                out["refs"][f"{i}/{rel}"] = {k: v for k, v in refs_of(at(tops, f"{i}/{rel}")).items() if not k.startswith(SPLIT_REFS)}
        for rel in w["repos"] + w["linked"]:
            with contextlib.suppress(Far):
                if n := checkout_facts(at(tops, f"{i}/{rel}"))["dirty"]:
                    out["dirty"][f"{i}/{rel}"] = n
        for rel, v in w["files"].items():
            if v[0] != "d" and not in_git(rel):
                out["files"][f"{i}/{rel}"] = v[2]
    if os.path.isdir(os.path.join(tops[0], ".git")):
        out["repo"] = True
        out["roots"] = (git(tops[0], "rev-list", "--max-parents=0", "--all", check=False) or "").split()
    out["move"] = {k: v for k, v in load(os.path.join(tops[0], ".orchestrator", "move.json")).items() if k in ("id", "role", "locked", "checked")}
    out["splits"] = splits(tops)
    if out["move"].get("role") == "old" and (rec := record_of(tops[0], out["move"]["id"])):
        with contextlib.suppress(Far, KeyError):
            out["unchanged"] = not changed_since(rec, tops)
    return out


def splits(tops):
    """{id: what changed since} for each Split record this copy holds, so two copies of one Move can find each other."""
    d, out = os.path.join(tops[0], ".orchestrator", "moves"), {}
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if n.endswith(".json") and n != "pending.json" and (rec := load(os.path.join(d, n))):
            with contextlib.suppress(Far, KeyError):
                out[n[:-5]] = changed_since(rec, tops)
    return out


# ---------------------------------------------------------------- a Rejoin reads this copy (ADR-0032); only `lock` writes

GIVE = "WEAVE-FILES"


def survey(tops, hashes=True):
    """Every file and repo of a copy: {"files": {key: [kind, mode, size, mtime_ns, link, sha256]}, "repos": [...]}."""
    files, repos, keys = {}, [], []
    for i, top in enumerate(tops):
        if not os.path.isdir(top):
            continue
        w = walk(top, i == 0)
        if w["unreadable"]:
            raise Far(f"can't read {len(w['unreadable'])} of the files, such as {w['unreadable'][0]}")
        for rel, v in w["files"].items():
            h = ""
            if hashes and v[0] == "f":
                try:
                    h = digest(os.path.join(top, rel))
                except FileNotFoundError:
                    continue
            files[f"{i}/{rel}"] = [*v, h]
        keys += [f"{i}/{r}" for r in w["repos"]]
    real = [os.path.realpath(t) for t in tops]
    for key in keys:
        path = at(tops, key)
        raw = git(path, "worktree", "list", "--porcelain", "-z", check=False)
        if raw is None:
            continue
        r = {"at": key, "autocrlf": (git(path, "config", "core.autocrlf", check=False) or "").strip(), "refs": refs_of(path), "stashes": stashes(path), "main": checkout_facts(path), "worktrees": [], "outside": []}
        for p in [x[9:] for x in raw.split("\0") if x.startswith("worktree ")][1:]:
            if not os.path.isdir(p):
                continue
            q = os.path.realpath(p)
            i = next((i for i, t in enumerate(real) if q.startswith(t + os.sep)), None)
            if i is None:
                r["outside"].append(os.path.basename(p))
                continue
            name = os.path.basename((git(p, "rev-parse", "--absolute-git-dir") or "").strip())
            r["worktrees"].append({"at": f"{i}/{under(q, real[i])}", "name": name, **checkout_facts(p)})
        repos.append(r)
    return {"files": files, "repos": repos}


def is_paused(folder):
    """Whether the last `pause` in a record's log still holds."""
    on = False
    with contextlib.suppress(OSError):
        with open(os.path.join(folder, ".orchestrator", "events.jsonl"), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                with contextlib.suppress(ValueError, AttributeError):
                    ev = json.loads(line).get("ev")
                    on = True if ev == "pause" else False if ev == "resume" else on
    return on


def busy(tops, repos):
    """Claims and Leads that nobody has ended, in the project's record and each Child repo's."""
    out = []
    for key in dict.fromkeys(["0/.", *(r["at"] for r in repos if r["at"].startswith("0/"))]):
        d = os.path.join(at(tops, key), ".orchestrator", "claims")
        where = "" if key == "0/." else f" in {key[2:]}"
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if n.endswith(".json") and "__" in n:
                out.append(f"Ticket {n[:-5].replace('__', '/')}{where}")
            elif n.endswith(".lead"):
                out.append(f"the Lead of {n[:-5].replace('.', '/')}")
    return out


def op_survey(q, _):
    folder = the_folder(q["folder"])
    tops = the_tops(folder, q["wts"])
    d = survey(tops, q.get("hashes", True))
    return {**d, "folder": slash(folder), "tops": [slash(t) for t in tops], "system": platform.system(), "paused": is_paused(folder), "busy": busy(tops, d["repos"])}


def op_give(q, src):
    """Send files: the wanted names come first, one JSON line each; then per file its name and size, then its bytes."""
    tops, want = the_tops(the_folder(q["folder"]), q["wts"]), []
    while line := src.readline():
        e = json.loads(line)
        if e.get("end"):
            break
        parts = e["p"].split("/")
        if ".." in parts or "" in parts or not parts[0].isdigit() or int(parts[0]) >= len(tops):
            raise Far("a file name that leaves the folder was refused")
        want.append(e["p"])
    else:
        raise Far("the connection ended early")
    out, gone = sys.stdout.buffer, []
    sys.stdout.flush()
    out.write(b"\n" + GIVE.encode() + b"\n")
    for p in want:
        path = at(tops, p)
        try:
            if os.path.islink(path):
                raise FileNotFoundError(path)
            fh = reader(path)
        except FileNotFoundError:
            gone.append(p)
            continue
        with fh:
            n = left = fh.seek(0, os.SEEK_END)
            fh.seek(0)
            out.write(json.dumps({"p": p, "s": n}).encode() + b"\n")
            while left and (b := fh.read(min(CHUNK, left))):
                out.write(b)
                left -= len(b)
            while left:             # it shrank: keep the count right, and the hash says it differs
                out.write(b"\0" * min(CHUNK, left))
                left -= min(CHUNK, left)
    out.write(b'{"end": true}\n')
    out.flush()
    return {"gone": gone}


def op_lock(q, _):
    """The one thing a Rejoin writes in the Incoming copy."""
    folder = the_folder(q["folder"])
    if q["id"] not in (load(os.path.join(folder, ".orchestrator", "move.json")).get("id"), record_of(folder, q["id"]).get("id")):
        raise Far("the copy there isn't the one this Rejoin read")
    save(os.path.join(folder, ".orchestrator", "move.json"), {"id": q["id"], "role": "old", "locked": True, "rejoined": True, "at": q["at"], "to": q["to"],
                                                              "folder": q["back"], "wts": q["wts"], "volumes": []})
    if q.get("copy"):
        tops = the_tops(folder, q["wts"])
        set_copy(folder, [at(tops, r) for r in q["repos"]], q["copy"])
    return {}


def op_have(q, _):
    """What an earlier, interrupted run already brought, by hash."""
    st = q["staging"]
    if not os.path.isdir(st):
        return {"files": {}, "dirs": []}
    if load(os.path.join(st, "journal.json")):
        put_back(q)      # it broke off while folders were being swapped: undo that first
    out, folders = {}, []
    for base, dirs, files in os.walk(st):
        for n in dirs:                    # an earlier run may have set a folder read-only already
            if not os.path.islink(p := os.path.join(base, n)):
                os.chmod(p, 0o700)
            folders.append(under(p, st))
        for n in files:
            p = os.path.join(base, n)
            rel = under(p, st)
            if rel not in JOURNALS and not os.path.islink(p):
                out[rel] = [os.path.getsize(p), digest(p, raw=True)]
    return {"files": out, "dirs": folders}


def inside(staging, rel):
    """The staged path of `rel`, refusing anything that would land outside the staging folder."""
    parts = rel.split("/")
    if os.path.isabs(rel) or ".." in parts or "" in parts or not parts[0].isdigit():
        raise Far("a file name that leaves the folder was refused")
    p = os.path.join(staging, *parts)
    parent = os.path.dirname(p)
    if os.path.realpath(parent) != parent:
        raise Far("a file behind a link was refused")
    return p


def op_recv(q, src):
    """Files into the staging folder: one JSON line per entry, then its bytes."""
    st = q["staging"]
    os.makedirs(os.path.dirname(st), exist_ok=True)
    if not os.path.isdir(st):
        os.mkdir(st, 0o700)
    st = os.path.realpath(st)
    n = 0
    while line := src.readline():
        e = json.loads(line)
        if e.get("end"):
            return {"got": n}
        p = inside(st, e["p"])
        kind = e["k"]
        if kind == "d":
            if os.path.islink(p) or (os.path.lexists(p) and not os.path.isdir(p)):
                drop(p)
            os.makedirs(p, mode=0o700, exist_ok=True)
            continue
        if os.path.isdir(p) and not os.path.islink(p):
            drop_tree(p)
        elif os.path.lexists(p):
            drop(p)
        if kind == "l":
            make_link(e["l"], p)
        elif kind == "f":
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                left = e["s"]
                while left:
                    b = src.read(min(CHUNK, left))
                    if not b:
                        raise Far("the connection ended early")
                    fh.write(b)
                    left -= len(b)
            os.utime(p, ns=(e["t"], e["t"]))          # before the mode: Windows changes nothing of a read-only file
            os.chmod(p, e["m"])
        elif kind != "x":      # x: gone from the old copy, so gone here
            raise Far("an unknown entry was refused")
        n += 1
    raise Far("the connection ended early")


def op_check(q, src):
    """Compare every staged file with the list, reading it back from the disk. `bad` names what differs."""
    st = os.path.realpath(q["staging"])
    want, bad = {}, []
    while line := src.readline():
        e = json.loads(line)
        if e.get("end"):
            break
        want[e["p"]] = e
    else:
        raise Far("the connection ended early")
    have = set()
    for base, dirs, files in os.walk(st):
        for n in dirs + files:
            have.add(under(os.path.join(base, n), st))
    have -= JOURNALS
    bad += sorted(have - set(want))
    for rel, e in want.items():
        p = os.path.join(st, rel)
        try:
            if e["k"] == "l":
                ok = (WINDOWS or os.path.islink(p)) and link_target(p) == e["l"]
            elif e["k"] == "d":
                ok = os.path.isdir(p) and not os.path.islink(p)
            else:
                ok = not os.path.islink(p) and os.path.getsize(p) == e["s"] and digest(p, raw=True) == e["h"]
        except OSError:
            ok = False
        if not ok:
            bad.append(rel)
    if q.get("seal") and not bad:
        for rel in sorted((r for r, e in want.items() if e["k"] == "d"), key=lambda r: -r.count("/")):
            p = os.path.join(st, rel)
            os.utime(p, ns=(want[rel]["t"], want[rel]["t"]))
            os.chmod(p, want[rel]["m"])
    return {"bad": bad, "n": len(want)}


def free_name(path):
    """`<path>.before-<date>`, with a number when that is taken."""
    base = f"{path}.before-{time.strftime('%Y-%m-%d')}"
    name, n = base, 2
    while os.path.lexists(name):
        name, n = f"{base}-{n}", n + 1
    return name


def ignored_files(tops):
    """Every file git ignores in a copy's checkouts, but for what `walk` leaves out as rebuildable."""
    out = []
    for i, top in enumerate(tops):
        if os.path.isdir(top):
            out += [f"{i}/{rel}" for rel, v in walk(top, i == 0)["files"].items() if v[0] != "d" and not in_git(rel)]
    return sorted(ignored(tops, out))


def own_files(tops):
    """What git ignores in a copy, but for weave's own files: a database, settings, test output. No commit holds it, so it is never deleted unasked."""
    return [k for k in ignored_files(tops) if not weaves(k.partition("/")[2]) and "/.weave/" not in k]


def op_place(q, _):
    """Put the incoming folders into position. A journal lets `undo` put everything back, also after a break."""
    st, tops, mode = q["staging"], q["tops"], q["mode"]
    j = {"tops": tops, "moved": [], "placed": [], "kept": []}
    journal = os.path.join(st, "journal.json")
    keep, files = [], []
    if mode == "in-place":
        j["own"] = own_files(tops)
    if mode == "in-place" and q.get("keep_ignored"):       # a Test copy's own test output, installed packages and secret files stay in it
        files = [k for k in ignored_files(tops) if not weaves(k.partition("/")[2])]
    if mode == "in-place":
        for i, top in enumerate(tops):
            if os.path.isdir(top) and not os.path.islink(top):
                keep += [f"{i}/{r}" for r in walk(top, i == 0)["skipped"]]
    if os.path.isdir(tops[0]) and not os.listdir(tops[0]):
        os.rmdir(tops[0])
    for top in tops:
        if os.path.lexists(top):
            if not mode:
                raise Far("the project folder appeared there meanwhile")
            j["moved"].append([top, free_name(top)])
    save(journal, j)
    for a, b in j["moved"]:
        os.rename(a, b)
    for i, top in enumerate(tops):
        if os.path.isdir(os.path.join(st, str(i))):
            os.makedirs(os.path.dirname(top), exist_ok=True)
            j["placed"].append([i, top])
            save(journal, j)
            os.rename(os.path.join(st, str(i)), top)
    before = dict(map(tuple, j["moved"]))
    for key in keep:                      # installed dependencies stay with the folder they were in
        i, _, rel = key.partition("/")
        old, new = os.path.join(before.get(tops[int(i)], ""), rel), os.path.join(tops[int(i)], rel)
        if os.path.isdir(old) and not os.path.lexists(new) and os.path.isdir(os.path.dirname(new)):
            j["kept"].append([old, new])
            save(journal, j)
            os.rename(old, new)
    folders = len(j["kept"])
    for key in files:
        i, _, rel = key.partition("/")
        if tops[int(i)] not in before:
            continue
        old, new = os.path.join(before[tops[int(i)]], rel), os.path.join(tops[int(i)], rel)
        tree = os.path.dirname(old)                    # the checkout it was in: a worktree that isn't here any more takes its files with it
        while len(tree) > len(before[tops[int(i)]]) and not os.path.lexists(os.path.join(tree, ".git")):
            tree = os.path.dirname(tree)
        if not os.path.lexists(os.path.join(tops[int(i)], under(tree, before[tops[int(i)]]), ".git")):
            continue
        if os.path.lexists(old) and not os.path.lexists(new):
            j["kept"].append([old, new])
            save(journal, j)
            os.makedirs(os.path.dirname(new), exist_ok=True)
            os.rename(old, new)
    return {"before": [slash(b) for _, b in j["moved"]], "kept": folders}


def put_back(q):
    """Undo `place`: every rename that happened, backwards."""
    st = q["staging"]
    journal = os.path.join(st, "journal.json")
    j = load(journal)
    for old, new in reversed(j.get("kept", [])):
        if os.path.lexists(new) and not os.path.lexists(old):
            os.rename(new, old)
    for i, top in reversed(j.get("placed", [])):
        back = os.path.join(st, str(i))
        if os.path.isdir(top) and not os.path.lexists(back):
            os.rename(top, back)
    for a, b in reversed(j.get("moved", [])):
        if os.path.lexists(b) and not os.path.lexists(a):
            os.rename(b, a)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(journal)


def op_undo(q, _):
    put_back(q)
    return {}


def join(repo, wt, name):
    """Point a copied worktree and its repo at each other. `git worktree repair` before git 2.48 leaves a copy joined
    to the original while that still exists. Relative links (git 2.48's option) are right already."""
    admin = os.path.join(repo, ".git", "worktrees", name)
    for path, text in ((os.path.join(wt, ".git"), f"gitdir: {slash(admin)}\n"), (os.path.join(admin, "gitdir"), slash(os.path.join(wt, ".git")) + "\n")):
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            old = fh.read().removeprefix("gitdir:").strip()
        if re.match(r"/|\\|[A-Za-z]:", old):            # a full path, of whichever system it came from
            os.unlink(path)                              # git hides `.git` on Windows, which lets nobody write over a hidden file
            with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as fh:
                fh.write(text)


def new_sizes(checkout):
    """git's index holds each file's size, and a file of another size is changed for it, whatever is in it. Text from Windows
    comes without its `\\r`, so forget the size of the files whose content is as it was: git then reads them again."""
    listed = [x for x in (git(checkout, "ls-files", "-s", "-z", check=False) or "").split("\0") if x]
    for x in listed:
        if x.startswith("160000 ") and os.path.lexists(sub := os.path.join(checkout, x.partition("\t")[2], ".git")):
            new_sizes(os.path.dirname(sub))
    seems = (git(checkout, "diff-files", "--name-only", "-z", check=False) or "").split("\0")
    if not any(seems):
        return
    changed = set((git(checkout, "diff", "--name-only", "-z", check=False) or "").split("\0"))
    same = {x for x in seems if x and x not in changed}
    rows = [x for x in listed if x.partition("\t")[2] in same]
    if rows:
        git(checkout, "update-index", "-z", "--index-info", stdin=encode("\0".join(rows) + "\0"))


def at_home(repo, source):
    """What a repo's own config says of the computer it is on, after a Move from another system. `source`: the old copy's
    system and how git treats line ends there. A copy on Windows keeps the line ends it came with."""
    here = platform.system()
    if WINDOWS:
        new = {"core.symlinks": "false", "core.longpaths": "true"}
        if source["system"] != here:
            new.update({"core.filemode": "false", "core.ignorecase": "true", "core.autocrlf": source["autocrlf"] or "false", "core.eol": "lf"})
    elif source["system"] == here:
        return
    else:
        new = {"core.filemode": "true", "core.symlinks": "true", "core.ignorecase": "true" if here == "Darwin" else "false"}
        if (git(repo, "config", "--local", "core.autocrlf", check=False) or "").strip().lower() == "true":
            new["core.autocrlf"] = "input"
    for k, v in new.items():
        git(repo, "config", "--local", k, v)


def op_gitcheck(q, _):
    """Repair every worktree's paths first, since a copied one still points at the old repo. Then compare each repo
    and checkout with what the old copy said."""
    tops, bad = q["tops"], []
    for r in q["repos"]:
        path = at(tops, r["at"])
        if q.get("source"):
            at_home(path, {"system": q["source"], "autocrlf": r.get("autocrlf", "")})
        for w in r["worktrees"]:
            join(path, at(tops, w["at"]), w["name"])
        if r["worktrees"]:
            git(path, "worktree", "repair", *[at(tops, w["at"]) for w in r["worktrees"]], check=False)
    for r in q["repos"]:
        path, name = at(tops, r["at"]), r["at"].split("/", 1)[1]
        name = "the project" if name == "." else name
        try:
            if refs_of(path) != r["refs"]:
                bad.append(f"{name}: its branches differ")
            if stashes(path) != r["stashes"]:
                bad.append(f"{name}: its stashes differ")
            if git(path, "fsck", "--connectivity-only", "--no-dangling", check=False) is None:
                bad.append(f"{name}: git fsck found missing objects")
            for c in [{"at": r["at"], **r["main"]}] + r["worktrees"]:
                p = at(tops, c["at"])
                common = git(p, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
                if common is None or os.path.realpath(common.strip()) != os.path.realpath(os.path.join(path, ".git")):
                    bad.append(f"{c['at'].split('/', 1)[1]}: it isn't joined to the new repo")
                    continue
                new_sizes(p)
                now = checkout_facts(p)
                if any(now[k] != c[k] for k in ("head", "ref", "status")):
                    bad.append(f"{c['at'].split('/', 1)[1] if c['at'] != '0/.' else 'the project'}: git status differs "
                               f"({c['dirty']} changes there, {now['dirty']} here)")
        except Far as exc:
            bad.append(f"{name}: {exc}")
    return {"bad": bad}


def same_file(a, b):
    if os.path.islink(a) or os.path.islink(b):
        return link_target(a) == link_target(b)
    return os.path.isfile(b) and size_of(a) == size_of(b) and digest(a) == digest(b)


def thin(old, new):
    """In-place: a dated folder keeps only what the new copy replaced or lacks, and each repo's old .git whole."""
    for base, dirs, files in os.walk(old, topdown=False):
        rel = under(base, old)
        if in_git(rel):
            continue
        for n in files + [d for d in dirs if os.path.islink(os.path.join(base, d))]:
            p, q = os.path.join(base, n), os.path.normpath(os.path.join(new, rel, n))
            with contextlib.suppress(OSError):
                if os.path.lexists(q) and not in_git(n) and same_file(p, q):
                    drop(p)
        with contextlib.suppress(OSError):
            os.rmdir(base)


def drop_records(folder, tops, repos, mid, ends):
    """A finished Move replaces the Split records of earlier ones between the same two folders."""
    d = os.path.join(folder, ".orchestrator", "moves")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        old = n[:-5]
        if n.endswith(".json") and n != "pending.json" and old != mid and sorted(load(os.path.join(d, n)).get("ends", [])) == sorted(ends):
            drop_snapshots([at(tops, r) for r in repos], old)
            os.unlink(os.path.join(d, n))


def drop_snapshots(paths, mid):
    for p in paths:
        with contextlib.suppress(Far):
            for ref in refs_of(p):
                if ref.startswith(f"{SPLIT_REFS}{mid}/"):
                    git(p, "update-ref", "-d", ref, check=False)


def same(a, b):
    """The same file or link in both places."""
    if os.path.islink(a) or os.path.islink(b):
        return os.path.islink(a) and os.path.islink(b) and os.readlink(a) == os.readlink(b)
    return os.path.isfile(a) and os.path.isfile(b) and os.path.getsize(a) == os.path.getsize(b) and digest(a) == digest(b)


def op_finish(q, _):
    """The new copy is right: say so in it, tidy up. Safe to run twice."""
    tops, st = q["tops"], q["staging"]
    orch = os.path.join(tops[0], ".orchestrator")
    j = load(os.path.join(st, "journal.json"))
    if q.get("copy", {}).get("kind") == "test":       # an older weave sees a Locked copy, and accepts no work here
        live = q["copy"]["live"]
        save(os.path.join(orch, "move.json"), {"id": q["id"], "role": "old", "locked": True, "checked": True, "at": q["date"], "to": live["name"], "folder": live["folder"],
                                               "wts": q["wts"], "volumes": []})
    else:
        save(os.path.join(orch, "move.json"), {"id": q["id"], "role": "new", "at": q["date"], "checked": True, "from": q["from"]})
    if q.get("copy"):
        if q.get("secret"):             # what it had of its own stays in it, so it may hold secrets that weave didn't send
            names = [k.rsplit("/", 1)[-1] for k in ignored_files(tops)]
            q["copy"]["secrets"] = bool(q["copy"].get("secrets")) or any(fnmatch.fnmatch(n.lower(), g) for n in names for g in q["secret"] if not n.endswith(tuple(q["shared"])))
        set_copy(tops[0], [at(tops, r) for r in q["repos"]], q["copy"])
    if q.get("copies") is not None:
        save(os.path.join(orch, "copies.json"), {"copies": q["copies"]})
    if q["mode"] == "in-place":
        aside = dict(map(tuple, j.get("moved", [])))
        rec = record_of(aside[tops[0]], q["tidy"]) if q.get("tidy") and tops[0] in aside else {}
        was = [aside.get(t, t + ".none") for t in tops]
        only = any(os.path.lexists(p := at(was, k)) and not same(p, at(tops, k)) for k in j.get("own", []))         # nothing else has it
        # what a test run left, but for caches, is kept beside: a file someone made while it ran looks the same
        only = only or any(os.path.lexists(at(was, k)) and not BY_NAME.intersection(k.split("/")) for k in rec.get("tested", {}))
        # what a run left that git ignores stayed in the copy, and is still known as the run's, unless the Live copy has now sent it
        if (new_rec := record_of(tops[0], q["id"])) and (left := {k: v for k, v in rec.get("tested", {}).items() if k not in new_rec["files"] and as_left(rec, tops, k)}):
            save(os.path.join(orch, "moves", f"{q['id']}.json"), {**new_rec, "tested": left})
        if rec and not only and not changed_since(rec, was):
            for old in aside.values():
                drop_tree(old)              # a Test copy as weave made it: nothing in it was its own
        for new, old in aside.items():
            if os.path.isdir(old) and os.path.isdir(new):
                thin(old, new)
    drop_records(tops[0], tops, q["repos"], q["id"], q["ends"])
    if os.path.isdir(st):
        drop_tree(st)
    return {"before": [slash(b) for _, b in j.get("moved", []) if os.path.lexists(b)]}


def login_env():
    """The environment of a terminal here, as far as finding programs goes."""
    env = dict(os.environ)
    if not WINDOWS:                 # `ssh host command` reads no profile, and package managers are often only on the PATH it sets
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            r = subprocess.run([env.get("SHELL") or "sh", "-lc", 'printf "\\n%s" "$PATH"'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
            if (p := decode(r.stdout).rpartition("\n")[2]) and r.returncode == 0:
                env["PATH"] = p + os.pathsep + env.get("PATH", "")
    return env


def op_versions(q, _):
    return {"weave": weave_versions()}


def op_run(q, _):
    """Run the project's tests in this Test copy. weave's own errand.py here redacts what they print."""
    folder = the_folder(q["folder"])
    tops = the_tops(folder, q["wts"])
    before = work_files(tops)
    r = subprocess.run([sys.executable, q["errand"] or os.path.join(os.path.dirname(weave_versions()[q["version"]]), "errand.py"), "copy", folder],
                       input=json.dumps({"commands": q["commands"], "timeout": q["timeout"]}).encode(), env=login_env(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    note_test_run(folder, q["id"], tops, before)
    if r.returncode:
        raise Far("weave there couldn't run the tests")
    return {"results": json.loads(decode(r.stdout).splitlines()[-1])}


def op_autorun(q, _):
    """weave here says what a run of the Change that was lent to this copy would do, or starts it, as if that were typed here: each
    check and refusal is its own, and what it prints holds no secret of the project. Only `yes` starts it: the names stand behind
    `--`, where none of them can pass for an option."""
    folder = the_folder(q["folder"])
    c = load(copy_file(folder))
    if c.get("id") != q["copy"] or c.get("kind") != "test":
        raise Far("the folder there isn't that Test copy any more")
    if (c.get("loan") or {}).get("id") != q["loan"]:
        raise Far("that copy doesn't hold the Change that the Live copy lent to it")
    r = subprocess.run([sys.executable, q["weave"] or weave_versions()[q["version"]], "treadle", *q["options"],
                        *(["--yes"] if q["yes"] else []), "--", *q["features"]], cwd=folder, env=login_env(),
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return {"code": r.returncode, "out": decode(r.stdout), "err": decode(r.stderr),
            "name": "" if "microsoft" in platform.release().lower() else platform.node()}         # WSL answers with the name of its Windows, another computer


def op_setup(q, _):
    """After a Move to another system: loom there runs the project's own setup steps. Its answer holds names and exit codes only."""
    r = subprocess.run([sys.executable, q["weave"], "spool", "--set-up"], cwd=the_folder(q["folder"]), env=login_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL)
    return {"rows": [x[7:].strip() for x in decode(r.stdout).splitlines() if x.startswith("setup: ")], "code": r.returncode}


def unmerge(now, did):
    """An app's settings without what `loom selvage --on` put in (blocks.py). What the user changed since stays."""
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


def remerge(now, did):
    """The other way round: put back what a record says was put in."""
    d = json.loads(json.dumps(now))
    for what, where, *x in did:
        at = d
        for k in where[:-1]:
            at = at.setdefault(k, {})
        k = where[-1]
        if what == "added":
            at[k] = [*at.get(k, []), *(v for v in x[0] if v not in at.get(k, []))]
        elif what == "set":
            at[k] = x[0]
        elif k not in at:
            nested = any(w[: len(where)] == where and len(w) > len(where) for _, w, *_ in did)
            at[k] = {} if nested else []
    return d


LOCAL, BEFORE = ".claude/settings.local.json", ".before-weave"


def op_blocked(q, _):
    """What the blocking of secrets put into Claude Code's settings in this folder: {repo: its record}. It is for this computer only,
    so the new Live copy takes it out of its own (`unblock`)."""
    top, d, out = os.path.realpath(the_folder(q["folder"])), os.path.expanduser("~/.weave/secrets"), {}
    for n in os.listdir(d) if os.path.isdir(d) else []:
        for repo, r in ((load(os.path.join(d, n)).get("put") or {}).get("claude") or {}).items():
            if (p := os.path.realpath(repo)) == top or p.startswith(top + os.sep):
                out[under(p, top) if p != top else "."] = r["did"]
    return {"blocked": out}


def op_unblock(q, _):
    """Take out the blocking that came along from the other computer, and put back this one's own where its switch is on."""
    folder, mine = the_folder(q["folder"]), op_blocked(q, None)["blocked"]
    for repo in {*q["blocked"], *mine}:
        p = os.path.join(folder, repo, LOCAL)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(p + BEFORE)
        now = load(p)
        if new := remerge(unmerge(now, q["blocked"].get(repo, [])), mine.get(repo, [])):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            save(p, new)
        elif now:
            os.unlink(p)
    return {}


def op_turn(q, _):
    """Make this copy the Live one, or a Test copy. The first write decides it; the rest only follows from it, so it is safe to run twice."""
    folder = the_folder(q["folder"])
    orch, tops, c = os.path.join(folder, ".orchestrator"), the_tops(folder, q["wts"]), q["copy"]
    now = load(copy_file(folder))
    if now.get("id") != c["id"] and (now or not q.get("adopt")):         # `adopt`: a copy from before v0.33, which says nothing of itself
        raise Far("the folder there isn't the copy this switch began with, so nothing was changed in it")
    c["family"] = c.get("family") or now.get("family")
    if q.get("repos") is None:
        q["repos"] = [r["at"] for r in survey(tops, hashes=False)["repos"]]
    if q.get("record"):
        os.makedirs(os.path.join(orch, "moves"), mode=0o700, exist_ok=True)
        save(os.path.join(orch, "moves", f"{q['record']['id']}.json"), q["record"])
    if q.get("copies") is not None:
        save(os.path.join(orch, "copies.json"), {"copies": q["copies"]})
    save(copy_file(folder), c)
    set_copy(folder, [at(tops, r) for r in q["repos"]], c)
    save(os.path.join(orch, "move.json"), q["move"])
    if c["kind"] == "test":
        with contextlib.suppress(FileNotFoundError):
            os.unlink(os.path.join(orch, "copies.json"))
    drop_records(folder, tops, q["repos"], q["move"]["id"], q["ends"])
    if q.get("blocked") is not None:
        op_unblock(q, None)
    return {}


def op_loan(q, _):
    """Lend this Test copy a Change (`loan`), change the loan, or end it (None). `was`: the loan it must have now."""
    folder = the_folder(q["folder"])
    c = load(copy_file(folder))
    if c.get("id") != q["copy"] or c.get("kind") != "test":
        raise Far("the folder there isn't that Test copy any more")
    if not q["loan"] and not c.get("loan"):
        return {}                       # ended already, by a run that broke off after it
    if (c.get("loan") or {}).get("id", "") != q["was"]:
        raise Far("that copy has another loan than the Live copy thinks")
    if q["loan"] and c.get("secrets", True):
        raise Far("that copy holds secrets, or may, so no Change can be lent to it")
    if q.get("event"):                  # a run of the Live copy came along in the history, and it doesn't go on here
        with open(os.path.join(folder, ".orchestrator", "events.jsonl"), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(q["event"] + "\n")
    c.pop("loan", None)
    set_copy(folder, [], {**c, "loan": q["loan"]} if q["loan"] else c)
    return {}


def op_parcel(q, _):
    """What was done for the lent Change: its branches as a bundle, the Feature's files, and the history since the two parted."""
    folder = the_folder(q["folder"])
    tops, c = the_tops(folder, q["wts"]), load(copy_file(folder))
    if c.get("id") != q["copy"]:
        raise Far("the folder there isn't that Test copy any more")
    loan = c.get("loan")
    if not loan:
        return {"loan": None}
    rec, seen, at_ = record_of(folder, c["base"]), [], loan["at"]
    orch, box = os.path.join(folder, at_, ".orchestrator"), os.path.join(folder, ".orchestrator", "moves")
    mine, out = re.compile(r"refs/heads/weave/" + re.escape(loan["feature"]) + r"(\.\d+|-\d+)?"), {"loan": loan, "heads": {}, "files": [], "pack": []}
    for n, (key, r) in enumerate(rec["repos"].items()):
        repo = at(tops, key)
        heads = {k: v for k, v in refs_of(repo).items() if mine.fullmatch(k) and r["refs"].get(k) != v}
        if not heads:
            continue
        out["heads"][key] = heads
        have = [x for x in q["have"].get(key, []) if git(repo, "cat-file", "-e", x + "^{commit}", check=False) is not None]
        have = sorted(have, key=lambda x: x not in r["refs"].values())[:300]           # Windows takes about 700 on one command line
        name = f"loan-{n}.bundle"
        with contextlib.suppress(FileNotFoundError):
            drop(os.path.join(box, name))
        if git(repo, "bundle", "create", "--quiet", os.path.join(box, name), *heads, "--not", *have, check=False) is not None:
            out["pack"].append([key, f"0/.orchestrator/moves/{name}"])
    top = os.path.join(orch, "features", loan["feature"])
    for b, ds, fs in os.walk(top):
        ds[:] = [d for d in ds if d != "sessions"]
        out["files"] += [f"0/{under(os.path.join(b, f), folder)}" for f in fs]
    was = rec["events"] if not at_ else next((n for k, n in rec.get("records", {}).items() if k.strip("/") == at_), 0)
    with open(os.path.join(orch, "events.jsonl"), encoding="utf-8", errors="replace") as fh:
        out["events"] = [x.rstrip("\n") for i, x in enumerate(fh) if i >= was and x.strip()]
    changed_since(rec, tops, seen)
    inner = under(os.path.join(orch, "x"), folder)[:-1]
    out["also"] = [k.split("/", 1)[1] for k in seen if k.startswith("0/") and not k[2:].startswith(inner + "features/") and k[2:] not in (inner + "events.jsonl", inner + "STATUS.md")]
    return out


def op_told(q, _):
    """Another copy became the Live one while this Test copy wasn't looked at."""
    folder = the_folder(q["folder"])
    c = load(copy_file(folder))
    if c.get("id") == q["copy"] and c.get("kind") == "test":
        set_copy(folder, [], {**{k: v for k, v in c.items() if k != "handed"}, "live": q["live"]})
    return {}


def op_unlist(q, _):
    """Secret files taken out of one copy on the user's word: out of the Split record too, or a later joining takes that for a deletion."""
    folder = the_folder(q["folder"])
    if rec := record_of(folder, q["id"]):
        for k in q["files"]:
            rec["files"].pop(k, None)
        rec["ignored"] = [k for k in rec.get("ignored", []) if k not in q["files"]]
        save(os.path.join(folder, ".orchestrator", "moves", f"{q['id']}.json"), rec)
    return {}


def op_forget(q, _):
    """Take secret files out of a Test copy: only the named ones, and only as they were when the Live copy got them."""
    folder = the_folder(q["folder"])
    tops, c, left = the_tops(folder, q["wts"]), load(copy_file(folder)), []
    if c.get("id") != q["copy"] or c.get("kind") != "test":
        raise Far("the folder there isn't that Test copy, so nothing was removed")
    for k, h in q["files"].items():
        path = at(tops, k)
        if os.path.isfile(path) and not os.path.islink(path) and digest(path, raw=True) == h:
            drop(path)
        elif os.path.lexists(path):
            left.append(k)
    out = [k for k in q["files"] if k not in left]
    op_unlist({"folder": q["folder"], "id": c["base"], "files": out}, None)
    c.update(secrets=bool(left) or bool(q["rest"]), removed=out)
    set_copy(folder, [], c)
    return {"left": left}


def op_copies(q, _):
    return {"copies": load(os.path.join(the_folder(q["folder"]), ".orchestrator", "copies.json")).get("copies", [])}


def op_state(q, _):
    """For a second run, and for unlocking: which Move this copy came from, and what has changed since."""
    folder = the_folder(q["folder"])
    m = load(os.path.join(folder, ".orchestrator", "move.json"))
    out = {"id": m.get("id"), "role": m.get("role"), "checked": bool(m.get("checked")), "locked": bool(m.get("locked")), "changed": None, "files": [],
           "copy": load(copy_file(folder)), "carried": any(not e.get("answer") for e in load(os.path.join(folder, ".orchestrator", "carried.json")).get("files", [])),
           "swapped": bool(load(os.path.join(staging_of(folder, q["id"]), "journal.json")).get("placed"))}
    if m.get("id") == q["id"] and (rec := record_of(folder, q["id"])):
        with contextlib.suppress(Far, KeyError):
            out["changed"] = changed_since(rec, the_tops(folder, q["wts"]), out["files"])
    return out


def op_own(q, _):
    """The files git ignores there, with a fingerprint each, so that the Live copy can say which of them only that copy has."""
    tops = the_tops(the_folder(q["folder"]), q["wts"])
    rec = record_of(the_folder(q["folder"]), q["id"])
    return {"files": {k: digest(at(tops, k)) if os.path.isfile(at(tops, k)) else "" for k in own_files(tops) if not as_left(rec, tops, k)}}


def op_remove(q, _):
    """Delete a Test copy that weave made here: its project folder, and its worktrees one by one. Nothing else beside them."""
    folder = the_folder(q["folder"])
    c = load(copy_file(folder))
    if c.get("id") != q["copy"] or c.get("kind") != "test":
        raise Far("the folder there isn't the Test copy weave made, so nothing was deleted")
    tops, trees = the_tops(folder, q["wts"]), []
    for r in survey(tops, hashes=False)["repos"]:
        trees += [at(tops, w["at"]) for w in r["worktrees"] if not w["at"].startswith("0/")]
    for t in trees:
        drop_tree(t)
    for t in tops[1:]:
        with contextlib.suppress(OSError):
            os.rmdir(t)                 # only when nothing else is in it
    drop_tree(folder)
    return {"left": [slash(t) for t in tops if os.path.lexists(t)]}


def op_id(q, _):
    """This computer's random name; made on the first Move, so only `--go` asks."""
    return {"id": computer_id()}


def memory():
    """Physical memory in bytes, or 0 when it can't be read. Works on macOS, Linux and Windows."""
    if WINDOWS:
        with contextlib.suppress(OSError, AttributeError, ImportError):
            import ctypes
            import ctypes.wintypes as W

            class _Mem(ctypes.Structure):
                _fields_ = [("length", W.DWORD), ("load", W.DWORD), ("phys", ctypes.c_uint64), ("avail_phys", ctypes.c_uint64),
                            ("page", ctypes.c_uint64), ("avail_page", ctypes.c_uint64), ("virt", ctypes.c_uint64),
                            ("avail_virt", ctypes.c_uint64), ("avail_ext", ctypes.c_uint64)]

            k = ctypes.WinDLL("kernel32", use_last_error=True)
            fn = k.GlobalMemoryStatusEx
            fn.restype, fn.argtypes = W.BOOL, [ctypes.POINTER(_Mem)]
            m = _Mem(length=ctypes.sizeof(_Mem))
            if fn(ctypes.byref(m)) and m.phys > 0:
                return int(m.phys)
        return 0
    if sys.platform == "darwin":
        with contextlib.suppress(OSError, AttributeError, ImportError):
            import ctypes
            val = ctypes.c_uint64()
            size = ctypes.c_size_t(ctypes.sizeof(val))
            if ctypes.CDLL(None).sysctlbyname(b"hw.memsize", ctypes.byref(val), ctypes.byref(size), None, 0) == 0 and val.value > 0:
                return int(val.value)
        for exe in (shutil.which("sysctl"), "/usr/sbin/sysctl"):
            if exe:
                with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
                    r = subprocess.run([exe, "-n", "hw.memsize"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
                    txt = decode(r.stdout).strip()
                    if r.returncode == 0 and txt.isdigit():
                        return int(txt)
        return 0
    with contextlib.suppress(OSError, ValueError):
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return int(parts[1]) * 1024
    with contextlib.suppress(OSError, ValueError, AttributeError):
        pages, size = os.sysconf("SC_PHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and size > 0:
            return pages * size
    return 0


def sessions_for(cpus, gb):
    """The suggested Session limit: one for every two processors and every 4 GB, 6 at most. Mostly they wait for their model, and full test runs take turns."""
    return max(1, min(cpus // 2, int(gb) // 4 if gb and gb > 0 else MAX_SUGGESTED, MAX_SUGGESTED))


def op_strength(q, _):
    """This computer's system, processors, memory, Session limit, running Sessions and what is left of each Allowance."""
    cpus = max(1, os.cpu_count() or 1)
    total = memory()
    gb = max(1, round(total / (1024 ** 3))) if total and total > 0 else None
    weave = os.path.join(os.path.expanduser("~"), ".weave")
    own = load(os.path.join(weave, "limits.json")).get("sessions")
    limit = own if isinstance(own, int) and not isinstance(own, bool) and own >= 1 else sessions_for(cpus, gb)
    busy_n, now_t = 0, time.time()
    busy_dir = os.path.join(weave, "busy")
    for name in sorted(os.listdir(busy_dir)) if os.path.isdir(busy_dir) else []:
        if not name.endswith(".json"):
            continue
        d = load(os.path.join(busy_dir, name))
        with contextlib.suppress(KeyError, TypeError, ValueError):
            if d["until"] > now_t and (d["root"] == "helper" or os.path.isdir(d["root"])):
                busy_n += max(0, int(d["sessions"]))
    allowances = {}
    for h, entry in load(os.path.join(weave, "allowances.json")).items():
        if not isinstance(h, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,30}", h) or not isinstance(entry, dict):
            continue
        last = entry.get("last")
        if not isinstance(last, dict):
            continue
        wins = []
        for w in last.get("windows") or []:
            if not isinstance(w, dict):
                continue
            with contextlib.suppress(KeyError, TypeError, ValueError):
                mins, used, resets = int(w["minutes"]), float(w["used"]), float(w.get("resets") or 0)
                if mins > 0:
                    left = round(max(0.0, min(100.0, 100.0 - used)), 1)
                    scope = re.sub(r"[^A-Za-z0-9 ._-]+", "", str(w.get("scope") or ""))[:30]
                    wins.append({"minutes": mins, "left": left, "resets": resets, "scope": scope})
        if wins or last.get("refused"):
            at_ts = 0.0
            with contextlib.suppress(TypeError, ValueError):
                at_ts = float(last.get("at") or 0)
            allowances[h] = {"windows": wins, "at": at_ts, "refused": bool(last.get("refused"))}
    return {"system": platform.system(), "cpus": cpus, "memory_gb": gb, "limit": limit, "busy": busy_n, "allowances": allowances}


# ---------------------------------------------------------------- Docker volumes

def docker(*args, **kw):
    exe = shutil.which("docker")
    if not exe:
        raise Far("docker isn't installed")
    return subprocess.run([exe, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kw)


def docker_ok():
    try:
        r = docker("info", "--format", "{{.Architecture}}", timeout=20)
    except (Far, OSError, subprocess.TimeoutExpired):
        return ""
    return os.fsdecode(r.stdout).strip() if r.returncode == 0 else ""


def must(*args, **kw):
    r = docker(*args, **kw)
    if r.returncode != 0:
        raise Far(f"docker {args[0]} {args[1] if args[0] == 'volume' else ''}".strip() + f" failed (exit {r.returncode})")
    return os.fsdecode(r.stdout).strip()


def volume(name):
    """Labels, driver and options of a volume, or None."""
    r = docker("volume", "inspect", name)
    if r.returncode != 0:
        return None
    d = json.loads(r.stdout)[0]
    return {"labels": d.get("Labels") or {}, "driver": d.get("Driver", ""), "options": d.get("Options") or {}}


def users(name, every=False):
    """Containers that use a volume: running ones, or every one."""
    return must("ps", *(["-a"] if every else []), "--filter", f"volume={name}", "--format", "{{.Names}}").split()


@contextlib.contextmanager
def holder(name):
    """A container that holds the volume at /v and is never started, from an empty image made here."""
    image = f"weave-spool:{uuid.uuid4().hex[:12]}"
    must("import", "-", image, input=b"\0" * 10240)
    cid = ""
    try:
        cid = must("create", "--network", "none", "-v", f"{name}:/v", image, "x")
        yield cid
    finally:
        if cid:
            docker("rm", cid)
        docker("rmi", image)


class Tee:
    """Reads a tar stream while passing its bytes on."""
    def __init__(self, src, out=None):
        self.src, self.out, self.n = src, out, 0

    def read(self, n=-1):
        b = self.src.read(n)
        self.n += len(b)
        if self.out and b:
            self.out.write(b)
        return b


def tar_list(stream):
    """A fingerprint of every entry in a tar stream, for comparing two volumes. The top folder's time is left out."""
    h, n, size = [], 0, 0
    with tarfile.open(fileobj=stream, mode="r|") as t:
        for m in t:
            d = hashlib.sha256()
            if m.isreg():
                f = t.extractfile(m)
                while b := f.read(CHUNK):
                    d.update(b)
                size += m.size
            name = m.name.strip("/").removeprefix("./")
            h.append(json.dumps([name, m.type.decode("latin1"), m.mode, m.uid, m.gid, m.size, m.linkname, d.hexdigest()]))
            n += 1
    while stream.read(CHUNK):
        pass
    return {"n": n, "size": size, "sum": hashlib.sha256("\n".join(sorted(h)).encode("utf-8", "surrogateescape")).hexdigest()}


def volume_out(name, out=None):
    """Stream a volume as tar into `out`; returns its fingerprint."""
    with holder(name) as cid:
        p = subprocess.Popen([shutil.which("docker"), "cp", f"{cid}:/v", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            got = tar_list(Tee(p.stdout, out))
        except tarfile.TarError:
            p.kill()
            raise Far("docker's copy of a volume broke off") from None
        finally:
            p.stdout.close()
            rc = p.wait()
        if rc != 0:
            raise Far(f"docker cp failed (exit {rc})")
        return got


def volume_in(name, src):
    with holder(name) as cid:
        r = subprocess.run([shutil.which("docker"), "cp", "-a", "-", f"{cid}:/"], stdin=src, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode != 0:
            raise Far(f"docker cp failed (exit {r.returncode})")


def copy_volume(a, b, labels):
    must("volume", "create", *[x for k, v in labels.items() for x in ("--label", f"{k}={v}")], b)
    with holder(a) as ca:
        p = subprocess.Popen([shutil.which("docker"), "cp", f"{ca}:/v", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        volume_in(b, p.stdout)
        p.stdout.close()
        if p.wait() != 0:
            raise Far("docker cp failed")
    if volume_out(a) != volume_out(b):
        raise Far("a copied volume differs from its original")


def spare(name, mid):
    return f"{name}-incoming-{mid}"


def op_volinfo(q, _):
    """Before anything is sent: which of these names exist here, and which containers hold them."""
    return {"arch": docker_ok(), "there": {n: users(n, every=True) for n in q["names"] if volume(n) is not None}}


def op_volrecv(q, src):
    """One volume, into a spare name, checked against the sender's fingerprint later (`volcheck`)."""
    name = spare(q["name"], q["id"])
    if volume(name) is not None:
        must("volume", "rm", name)
    must("volume", "create", name)

    class Framed:              # the stream carries lengths, so its end is known without closing the connection
        def __init__(self):
            self.left, self.end = 0, False

        def read(self, n):
            while not self.left and not self.end:
                line = src.readline()
                if not line:
                    raise Far("the connection ended early")
                self.left = int(line)
                self.end = self.left == 0
            b = src.read(min(n, self.left)) if self.left else b""
            self.left -= len(b)
            return b

    f = Framed()
    with holder(name) as cid:
        p = subprocess.Popen([shutil.which("docker"), "cp", "-a", "-", f"{cid}:/"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while b := f.read(CHUNK):
                p.stdin.write(b)
            p.stdin.close()
        except BrokenPipeError:
            pass
        if (rc := p.wait()) != 0:
            raise Far(f"docker cp failed (exit {rc})")
    return volume_out(name)


def op_volplace(q, _):
    """Give each checked volume its real name. One that is in the way is copied to a dated name first."""
    journal = os.path.join(q["staging"], "volumes.json")
    j = {"before": {}, "placed": []}
    for v in q["volumes"]:
        name = v["name"]
        if (old := volume(name)) is not None:
            keep, n = f"{name}-before-{time.strftime('%Y-%m-%d')}", 2
            base = keep
            while volume(keep) is not None:
                keep, n = f"{base}-{n}", n + 1
            copy_volume(name, keep, {"weave.before": name, **{f"weave.was.{k}": x for k, x in old["labels"].items()}})
            j["before"][name] = keep
            save(journal, j)
            must("volume", "rm", name)
        j["placed"].append(name)
        save(journal, j)
        copy_volume(spare(name, q["id"]), name, v["labels"])
        must("volume", "rm", spare(name, q["id"]))
    return {"before": j["before"]}


def op_volundo(q, _):
    """Take back what `volplace` did, by its journal, and drop what was only received."""
    journal = os.path.join(q["staging"], "volumes.json")
    j = load(journal)
    for name in q["names"]:
        if volume(spare(name, q["id"])) is not None:
            must("volume", "rm", spare(name, q["id"]))
        keep = j.get("before", {}).get(name)
        if keep and (was := volume(keep)) is not None:
            if volume(name) is not None:
                must("volume", "rm", name)
            copy_volume(keep, name, {k.removeprefix("weave.was."): x for k, x in was["labels"].items() if k.startswith("weave.was.")})
            must("volume", "rm", keep)
        elif name in j.get("placed", []) and volume(name) is not None:
            must("volume", "rm", name)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(journal)
    return {}


OPS = {n[3:]: f for n, f in list(globals().items()) if n.startswith("op_")}


def serve(src=None):
    """Read one request, do it, answer with one line. A lost connection doesn't stop a swap half way."""
    src = src or sys.stdin.buffer
    with contextlib.suppress(ValueError, AttributeError):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    os.umask(0o077)
    find_tools()
    q = json.loads(src.readline())
    try:
        out = {"ok": OPS[q["op"]](q, src)}
    except Far as exc:
        out = {"far": str(exc)}
    except OSError as exc:
        name = os.path.basename(str(exc.filename)) if exc.filename else ""
        out = {"far": f"{exc.strerror or 'the disk failed'}{': ' + name if name else ''}"}
    except Exception as exc:            # its message could quote anything, so only its kind is said
        out = {"far": f"{type(exc).__name__} while doing {q['op']}"}
    with contextlib.suppress(OSError):
        sys.stdout.buffer.write(encode("\n" + MARK + json.dumps(out) + "\n"))
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    serve()
