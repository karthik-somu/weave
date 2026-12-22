"""migrate: bring an existing decisions repo into Areas (v0.24, ADR-0029), and the offers a growing project gets
(ADR-0030). No model, stdlib only.

- `moves` says which Area each file outside one would move to, and why: what already cites it.
- The list is a file a person edits; `plan_tickets` turns it into the Feature's Tickets, and nothing moves before that.
- `move` and `links` do the moving in a Ticket's worktree: `git mv`, link targets rewritten, prose never touched, and a
  Move stub where an External plan names the old path, since weave can't fix that link (ADR-0007).
"""
from __future__ import annotations

import posixpath
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import areas as A
import external
import workspace as ws

STUB_RE = re.compile(r"Moved to `([^`\n]+)`\.\s*\Z")
AREA_LINE = re.compile(r"^- Area `(?P<path>[^`]+?)/?` · (?P<code>[A-Z][A-Z0-9]{1,5}) · (?P<kind>\w+) · (?P<name>[^·]+?)(?: · (?P<summary>.*))?$")
MOVE_LINE = re.compile(r"^- `(?P<old>[^`]+)` → (?:`(?P<new>[^`]+)`|\?)(?: · (?P<why>.*))?$")
LINK = re.compile(r"(\]\(\s*<?)([^)>\s]+)|(^\s{0,3}\[[^\]]+\]:\s*<?)([^>\s]+)", re.M)
KEEP = {"readme.md", "agents.md", "claude.md", "gemini.md", "changelog.md", "decisions.md", "license", "license.md",
        "contributing.md", "glossary.md", "index.md", "security.md", "code_of_conduct.md"}


class MigrateError(ValueError):
    pass


@dataclass
class Move:
    old: str
    new: str      # "" while nobody has said where it goes: it stays
    why: str = ""
    stub: bool = False


@dataclass
class Plan:
    prefix: str = ""                  # the decisions repo's folder in the hub
    areas: list[dict] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)

    @property
    def to(self) -> dict[str, str]:
        return {m.old: m.new for m in self.moves if m.new and m.new != m.old}


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise MigrateError(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout


def targets(text: str) -> list[str]:
    """Link targets outside code, as written."""
    out = []
    for line in external._prose(text):
        out += [m[2] or m[4] for m in LINK.finditer(re.sub(r"`[^`]*`", "", line))]
    return out


def resolve(target: str, doc: str, prefix: str) -> str:
    """The hub-relative path a link names, or '' for an address or an anchor."""
    t = re.split(r"[#?]", target)[0]
    if not t or re.match(r"[a-z][a-z0-9+.-]*:|//", t, re.I):
        return ""
    return posixpath.normpath(prefix + t.lstrip("/") if t.startswith("/") else posixpath.join(posixpath.dirname(doc), t))


# ---------------------------------------------------------------- the move list

def moves(root: Path, prefix: str, areas_: list[dict]) -> list[Move]:
    """Each document outside an Area and where what cites it says it belongs."""
    files = [f for f in ws.ls_files(root) if f.startswith(prefix)]
    st = A.load(root)
    have = [{"path": a.path, "code": a.code, "name": a.name} for a in st.areas if a.repo == prefix and not a.is_root] if st else []
    all_ = have + [a for a in areas_ if not a.get("root")]
    trackers = [str(d.relative_to(root)) + "/" for d in external.tracker_dirs(root)]
    read = A._reader(root)

    def home(f: str) -> dict | None:
        return max((a for a in all_ if f.startswith(a["path"] + "/")), key=lambda a: len(a["path"]), default=None)

    def movable(f: str) -> bool:
        rel = f[len(prefix):]
        return not (home(f) or rel.startswith((".", "docs/agents/")) or "/." in rel or PurePosixPath(f).name.lower() in KEEP
                    or any(f.startswith(t) for t in trackers) or (f.endswith(".md") and stub_target(read(f))))

    todo = [f for f in files if movable(f)]
    why: dict[str, dict[str, str]] = {f: {} for f in todo}
    readme = next((f for f in files if f.lower() == prefix + "readme.md"), "")
    by_heading = {A.slug(a.get("heading") or a["name"]): a for a in all_}
    for title, body, _ in A.sections(read(readme)) if readme else []:
        a = by_heading.get(A.slug(title))
        for t in targets(body) if a else []:
            if (f := resolve(t, readme, prefix)) in why:
                why[f].setdefault(a["code"], f"`{PurePosixPath(readme).name}` § {title} links it")
    for f in files:   # an Area's own documents
        a = home(f)
        for t in targets(read(f)) if a and f.endswith(".md") else []:
            if (x := resolve(t, f, prefix)) in why:
                why[x].setdefault(a["code"], f"`{f}` links it")
    codes = {a["code"]: a for a in all_}
    for f in todo:
        for code in {c for c, _ in A.ids(read(f))} & set(codes) if f.endswith(".md") else ():
            why[f].setdefault(code, f"it cites {code}'s Decisions")
    docs = _tracker_docs(root)
    named: set[str] = set()
    for doc, text in docs.items():
        found = {f for f in todo if _names(text, f, prefix, doc)}
        named |= found
        about = [a for a in all_ if a["path"][len(prefix):] + "/" in text or any(c == a["code"] for c, _ in A.ids(text))
                 or re.search(rf"\b{re.escape(a['name'])}\b", external.heading(text), re.I)]
        for f in found if len(about) == 1 else ():
            why[f].setdefault(about[0]["code"], f"`{doc}` names it")
    out, used = [], {f.lower() for f in files}
    for f in todo:
        if not why[f]:
            out.append(Move(f, "", "nothing says which Area", f in named))
        elif len(why[f]) > 1:
            out.append(Move(f, f, f"cited by {', '.join(sorted(why[f]))}, so it stays in the root", False))
        else:
            code, reason = next(iter(why[f].items()))
            new = codes[code]["path"] + "/" + re.sub(r"^docs?/", "", f[len(prefix):])
            if new.lower() in used:
                out.append(Move(f, "", f"{reason}, but `{new}` exists", f in named))
                continue
            used.add(new.lower())
            out.append(Move(f, new, reason, f in named))
    return out


def _tracker_docs(root: Path) -> dict[str, str]:
    """Every External plan's document, also where git ignores the tracker."""
    return {str(p.relative_to(root)): p.read_text(errors="ignore")
            for d in external.tracker_dirs(root) for p in sorted(d.rglob("*.md"))}


def _names(text: str, f: str, prefix: str, doc: str) -> bool:
    """Does this document name the file: by a link, its path in the repo, its path in the hub, or a relative path?"""
    for tok in set(re.findall(rf"[\w./@+-]*{re.escape(PurePosixPath(f).name)}(?![\w-])", text)):
        own = posixpath.normpath(posixpath.join(posixpath.dirname(doc), tok))
        if f in (own, posixpath.normpath(tok.lstrip("/")), posixpath.normpath(prefix + tok.lstrip("/"))):
            return True
    return False


def list_text(p: Plan) -> str:
    out = ["# Move list", "", "Edit any line before the Tickets are written. `→ ?` stays where it is. End a reason with "
           "`(model)` when a model chose the place, and with `· stub` where an External plan names the old path.", "", "## Areas", ""]
    out += [f"- Area `{a['path'] or '.'}/` · {a['code']} · {a['kind']} · {a['name']}" + (f" · {a['summary']}" if a["summary"] else "") for a in p.areas]
    out += ["", "## Moves", ""]
    return "\n".join(out + [f"- `{m.old}` → " + (f"`{m.new}`" if m.new else "?") + f" · {m.why}" + (" · stub" if m.stub else "")
                            for m in p.moves]) + "\n"


def parse_list(text: str, root: Path) -> Plan:
    p = Plan()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.startswith("- "):
            continue
        if m := AREA_LINE.match(line):
            at = "" if m["path"] in (".", "./") else m["path"]
            p.areas.append({"path": at, "code": m["code"], "kind": m["kind"], "name": m["name"].strip(),
                            "summary": (m["summary"] or "").strip(), "root": at == ws.repo_for(root, at).prefix.rstrip("/")})
        elif m := MOVE_LINE.match(line):
            why = m["why"] or ""
            stub = bool(re.search(r"(?:^|· )stub$", why))
            p.moves.append(Move(m["old"], m["new"] or "", re.sub(r"(?:^|\s*· )stub$", "", why), stub))
        else:
            raise MigrateError(f"move list line {n}: can't read `{line}`")
    paths = [a["path"] for a in p.areas] + [x for m in p.moves for x in (m.old, m.new) if x]
    for x in paths:
        if x.startswith("/") or ".." in x.split("/") or x.split("/")[0] in (".git", ".orchestrator"):
            raise MigrateError(f"move list: `{x}` must be a path inside the repo")
    if bad := next((a for a in p.areas if a["kind"] not in A.KINDS), None):
        raise MigrateError(f"move list: kind '{bad['kind']}' is none of {', '.join(A.KINDS)}")
    homes = {ws.repo_for(root, x).prefix for x in paths}
    if len(homes) > 1:
        raise MigrateError("move list: every path must be in one repo (" + ", ".join(sorted(h or "hub" for h in homes)) + ")")
    p.prefix = next(iter(homes), "")
    news = [m.new for m in p.moves if m.new]
    if twice := sorted({x for x in news if news.count(x) > 1}):
        raise MigrateError(f"move list: two files go to `{twice[0]}`")
    return p


# ---------------------------------------------------------------- moving, in a Ticket's worktree

def relink(text: str, was: str, now: str, to: dict[str, str], prefix: str, home: str = "", urls: list[str] = ()) -> str:
    """The text with each link target that a move broke rewritten; everything else is byte for byte the same.
    `was` and `now` are the document's hub-relative path before and after; `urls` are the moved repo's web addresses."""
    def new(target: str) -> str:
        head = re.split(r"[#?]", target)[0]
        rest = target[len(head):]
        for u in urls:
            m = re.match(rf"{re.escape(u)}/(blob|raw|tree)/([^/]+)/(.+)$", head)
            if m and prefix + m[3] in to:
                return f"{u}/{m[1]}/{m[2]}/{to[prefix + m[3]][len(prefix):]}{rest}"
        at = resolve(target, was, home)
        if not at:
            return target
        dest = to.get(at, at)
        if dest == at and (was == now or head.startswith("/")):
            return target
        if head.startswith("/"):
            return "/" + dest[len(home):] + rest
        return posixpath.relpath(dest, posixpath.dirname(now) or ".") + ("/" if head.endswith("/") else "") + rest

    def swap(m: re.Match) -> str:
        return (m[1] or m[3]) + new(m[2] or m[4])

    out, fence = [], ""
    for line in text.split("\n"):
        f = re.match(r"\s*(```+|~~~+)", line)
        if f and (not fence or f[1].startswith(fence)):
            fence = "" if fence else f[1]
        elif not fence:
            spans = [m.span() for m in re.finditer(r"`[^`]*`", line)]   # code in a line is prose, never a link
            line = LINK.sub(lambda m: m[0] if any(a <= m.start() < b for a, b in spans) else swap(m), line)
        out.append(line)
    return "\n".join(out)


def web(repo: Path) -> list[str]:
    r = subprocess.run(["git", "remote", "get-url", "origin"], cwd=repo, capture_output=True, text=True).stdout.strip()
    m = re.match(r"(?:git@|ssh://git@|https?://(?:[^@/]+@)?)([^:/]+)[:/](.+?)(?:\.git)?/?$", r)
    return [f"https://{m[1]}/{m[2]}"] if m else []


def _docs(top: Path) -> list[str]:
    """The documents of one checkout that weave may edit: never a tracker's (ADR-0007)."""
    away = tuple(str(d.relative_to(top)) + "/" for d in external.tracker_dirs(top, children=False))
    away += tuple(r.prefix for r in ws.children(top))   # a hub's children are other repos
    return [f for f in ws.ls_files(top) if f.endswith((".md", ".mdx", ".markdown")) and not (away and f.startswith(away))]


def move(top: Path, p: Plan) -> list[str]:
    """Do the list in this worktree: Areas, `git mv`, links, stubs. Safe to run again after being cut off."""
    cut = len(p.prefix)
    to = p.to
    for old, new in to.items():   # everything checked before anything moves
        o, n = top / old[cut:], top / new[cut:]
        done = n.exists() and (not o.exists() or stub_target(o.read_text(errors="ignore")))
        if not done and n.exists():
            raise MigrateError(f"`{new}` already exists")
        if not done and not o.exists():
            raise MigrateError(f"`{old}` isn't here")
    fresh = {a["path"] for a in p.areas if not (top / a["path"][cut:]).is_dir()}
    ready = [(o, n) for o, n in to.items() if not (top / n[cut:]).exists()]
    before = {f: (top / f).read_text(errors="surrogateescape") for f in _docs(top)}
    for old, new in ready:
        (top / new[cut:]).parent.mkdir(parents=True, exist_ok=True)
        _git(top, "mv", "--", old[cut:], new[cut:])
    moved = dict(ready)
    n = 0
    for f, text in before.items():
        now = moved.get(p.prefix + f, p.prefix + f)
        new = relink(text, p.prefix + f, now, moved, p.prefix, p.prefix, web(top))
        if new != text:
            (top / now[cut:]).write_text(new, errors="surrogateescape")
            n += 1
    for m in p.moves:
        if m.stub and m.old in to and not (top / m.old[cut:]).exists():
            (top / m.old[cut:]).parent.mkdir(parents=True, exist_ok=True)
            (top / m.old[cut:]).write_text(f"Moved to `{to[m.old][cut:]}`.\n")
    A.create(top, [dict(a, path=a["path"][cut:], new=a["path"] in fresh) for a in p.areas
                   if not (top / a["path"][cut:] / "INDEX.md").exists()])
    return [f"{len(p.areas)} Areas, {len(ready)} files moved, links rewritten in {n} files, "
            f"{sum(m.stub and m.old in to for m in p.moves)} Move stubs"]


def fix_links(top: Path, repo: ws.Repo, p: Plan, urls: list[str], write: bool = True) -> list[str]:
    """Rewrite another repo's links to moved files. Returns the files with one."""
    out = []
    for f in _docs(top):
        text = (top / f).read_text(errors="surrogateescape")
        new = relink(text, repo.prefix + f, repo.prefix + f, p.to, p.prefix, repo.prefix, urls)
        if new != text:
            out.append(f)
            if write:
                (top / f).write_text(new, errors="surrogateescape")
    return out


def mentions(top: Path, p: Plan) -> list[str]:
    """`file:line` where another repo names a moved file outside a link: a person or worker decides those."""
    olds = [o for o in p.to if "/" in o]
    if not olds:
        return []
    hits = A.grep(top, "|".join(re.escape(o) for o in olds), set(_docs(top)))
    return [f"{f}:{n}" for f, n, line in hits if any(o in re.sub(LINK, "", line) for o in olds)]


def check(top: Path, repo: ws.Repo, p: Plan, urls: list[str]) -> list[str]:
    """What is still to do in this worktree; empty when the Ticket's work holds."""
    if repo.prefix != p.prefix:
        return [f"{f} still links to a moved file" for f in fix_links(top, repo, p, urls, write=False)]
    cut, out = len(p.prefix), []
    stubs = {m.old for m in p.moves if m.stub}
    for old, new in p.to.items():
        o = top / old[cut:]
        if not (top / new[cut:]).exists():
            out.append(f"{new} is missing")
        if o.exists() and not stub_target(o.read_text(errors="ignore")):
            out.append(f"{old} is still there")
        elif old in stubs and not o.exists():
            out.append(f"{old} needs its Move stub")
    out += [f"{a['path'] or '.'}/INDEX.md is missing" for a in p.areas if not (top / a["path"][cut:] / "INDEX.md").exists()]
    for f in _docs(top):
        for t in targets((top / f).read_text(errors="ignore")):
            if (at := resolve(t, p.prefix + f, p.prefix)) in p.to:
                out.append(f"{f} still links to {at}")
    return out


# ---------------------------------------------------------------- Move stubs

def stub_target(text: str) -> str:
    m = STUB_RE.match(text.strip())
    return m[1] if m else ""


def idle_stubs(root: Path) -> list[str]:
    """Move stubs no document links to or names any more: safe to delete."""
    files = set(ws.ls_files(root))
    stubs = [f for f, n, _ in A.grep(root, r"^Moved to `[^`]+`\.$", files) if n == 1 and stub_target((root / f).read_text())]
    if not stubs:
        return []
    texts = _tracker_docs(root)
    for f in files:
        if f.endswith((".md", ".mdx", ".markdown")) and f not in stubs:
            texts.setdefault(f, (root / f).read_text(errors="ignore"))
    return sorted(s for s in stubs if not any(_names(t, s, ws.repo_for(root, s).prefix, d) for d, t in texts.items()))


# ---------------------------------------------------------------- the Feature's Tickets

def linked_repos(root: Path, p: Plan) -> list[str]:
    """In a Hub whose repos keep their own Tickets: the repos that link to files this plan moves."""
    if not ws.own_records(root):
        return []
    urls = web(next(r for r in ws.repos(root) if r.prefix == p.prefix).path)
    return [r.name for r in ws.repos(root) if r.prefix != p.prefix
            and (fix_links(r.path, r, p, urls, write=False) or mentions(r.path, p))]


def plan_tickets(root: Path, p: Plan, slug: str) -> dict[str, str]:
    """{file name: text} for the Move, each Link fix, and an Extract per Area."""
    hub = ws.is_workspace(root)
    mine = next(r for r in ws.repos(root) if r.prefix == p.prefix)
    urls = web(mine.path)
    out: dict[str, str] = {}

    def add(title: str, name: str, repo: ws.Repo, owns: list[str], size: str, what: str, criteria: list[tuple[str, str]],
            blocked: str = "None (can start immediately)", kind: str = "") -> None:
        n = len(out) + 1
        lines = [f"# {n:02d}: {title}", f"**What to build:** {what}", f"**Blocked by:** {blocked}", "**Status:** ready-for-agent",
                 "**Type:** doc", *([f"**Repo:** {repo.name}"] if hub else []), f"**Owns:** {', '.join(owns)}", f"**Size:** {size}",
                 "**Risk:** low", f"**Tier:** {'fast' if kind else 'standard'}"]
        if kind:
            lines += [f"**Migrates:** {kind}", f"**Verify:**\n- `python3 \"$WEAVE_LOOM\" migrate {slug} --check`"]
        lines += ["\n".join(f"- [ ] {c}" for c, _ in criteria), "## Test contract", "\n".join(f"- doc: {t}" for _, t in criteria)]
        out[f"{n:02d}-{name}.md"] = "\n\n".join(lines) + "\n"

    to = p.to
    touched = {p.prefix + f for f in _docs(mine.path)
               if relink(t := (mine.path / f).read_text(errors="ignore"), p.prefix + f, to.get(p.prefix + f, p.prefix + f),
                         to, p.prefix, p.prefix, urls) != t}
    readme = p.prefix + next((f for f in _docs(mine.path) if f.lower() == "readme.md"), "README.md")
    top = [readme] + [p.prefix + x for x in ("DECISIONS.md", "CHANGELOG.md", "INDEX.md")]
    owns = sorted({a["path"] + "/**" for a in p.areas if not a.get("root")} | (set(top) if any(a.get("root") for a in p.areas) else set()) | set(to) | set(to.values()) | {f for f in touched if f not in to})
    add("Move files into their Areas", "move-files-into-their-areas", mine, owns, "S",
        "Run the command in your brief: it moves the files on the approved list, rewrites link targets and leaves Move stubs. Then read the diff.",
        [("Every file on the move list is at its new path, and no link broke", "every line of the move list was carried out"),
         ("No prose changed", "the diff changes link targets only")], kind="move")
    for r in ws.repos(root) if not ws.own_records(root) else []:   # there, each repo keeps its own Tickets (ADR-0035)
        if r.prefix == p.prefix:
            continue
        linked, said = fix_links(r.path, r, p, urls, write=False), mentions(r.path, p)
        if linked or said:
            files = sorted({r.prefix + f for f in linked} | {r.prefix + x.rsplit(":", 1)[0] for x in said})
            add(f"Fix links in {r.name}", f"fix-links-in-{r.name.lower().replace('_', '-')}", r, files, "S",
                "Run the command in your brief to rewrite links to moved files. Where a path stands for a Decision, cite its id instead."
                + (f" Paths named outside a link, for you to correct: {', '.join(said)}." if said else ""),
                [("No link in this repo names an old path", "each link reaches the moved file")], "01", kind="links")
    for a in p.areas:
        if a.get("root"):
            continue
        add(f"Extract {a['code']}", f"extract-{a['code'].lower()}", mine, [a["path"] + "/**", readme], "M",
            f"Move what `{readme}` says about {a['name']} into `{a['path']}/README.md`, leaving one or two sentences and the link. "
            "List every Decision the Area's documents already made in your note's ```decisions block, each with `decided_in:` and "
            f"`evidence:`, giving each a mark (`new {a['code']}-NEW1: …`) and writing that mark beside every value it restates. "
            "Decide nothing new. Keep the `areas` markers in the root file, adding them if they are missing.",
            [(f"Every Decision about {a['name']} found in its documents is in the block, once, with where it was decided",
              "each entry is something the documents already say was decided"),
             ("Each restated value has its Decision's mark beside it", "no price, number or rule is restated untagged"),
             ("Nothing the root file said is lost", "every sentence that left the root file is in the Area")], "01")
    for a in [a for a in p.areas if a.get("root")]:
        stay = sorted({m.old for m in p.moves if m.old.endswith(".md") and (not m.new or m.new == m.old)})
        add(f"Extract {a['code']}", f"extract-{a['code'].lower()}", mine, top[:2] + stay, "M",
            "List every Decision that concerns several Areas, found in the root files and the documents that stayed there, in your "
            f"note's ```decisions block, each with `decided_in:` and `evidence:` and a mark (`new {a['code']}-NEW1: …`), and write "
            "that mark beside every value it restates. A Decision about one Area belongs to that Area's Ticket. Decide nothing new.",
            [("Every Decision that crosses Areas is in the block, once, with where it was decided",
              "each entry is something the documents already say was decided"),
             ("Each restated value has its Decision's mark beside it", "no price, number or rule is restated untagged")],
            ", ".join(["01"] + [f"{i:02d}" for i, n in enumerate(out, 1) if "-extract-" in n]))
    return out


def spec_text(p: Plan) -> str:
    return ("# Migrate decisions into Areas\n\n## Problem\n\nDecisions live in several documents, so no one can tell which is current.\n\n"
            "## Solution\n\nEach topic becomes an Area with its own Decisions. `moves.md` in this folder is the approved move list.\n\n"
            "## Areas\n\n" + "\n".join(f"- `{a['path']}/` {a['code']} {a['name']}" for a in p.areas) + "\n")


# ---------------------------------------------------------------- offers as a project grows (ADR-0030)

SIGNALS = {"doc_lines": 300, "doc_sections": 8, "folder_files": 15, "area_decisions": 40, "area_lines": 400}


def signals(root: Path, target: str = "", prefix: str = "") -> dict[str, tuple[int, str]]:
    """{signal: (value, what it was measured on)}, counted for free."""
    files = ws.ls_files(root)
    read = A._reader(root)
    st = A.load(root)
    out: dict[str, tuple[int, str]] = {}
    readme = next((f for f in files if f.lower() == prefix + "readme.md"), "")
    if readme:
        text = read(readme)
        out["doc_lines"] = len(text.splitlines()), readme
        out["doc_sections"] = len([1 for x in external._prose(text) if x.startswith("## ")]), readme
    if target:
        t = target.strip("/")
        if not (A.area_of(t + "/x", [a for a in st.areas if not a.is_root]) if st else None):
            out["folder_files"] = sum(f.startswith(t + "/") for f in files), t + "/"
    for a in st.areas if st else []:
        if a.is_adr_folder or a.is_root:
            continue
        for key, v in (("area_decisions", len(a.accepted())), ("area_lines", len(read(A._join(a.path, "README.md")).splitlines()))):
            if v > out.get(key, (0, ""))[0]:
                out[key] = v, a.shown
    return out


def over(found: dict[str, tuple[int, str]], cfg: dict) -> dict[str, tuple[int, str]]:
    """The signals past their limit, and, after a no, only those that have doubled since."""
    said_no = bool(cfg.get("declined"))
    then = cfg.get("declined_at") if said_no and isinstance(cfg.get("declined_at"), dict) else {}
    out = {}
    for k, (v, where) in found.items():
        limit = cfg.get(k, SIGNALS[k])
        if isinstance(limit, int) and v >= limit and (not said_no or v >= 2 * max(then.get(k, 0), 1)):
            out[k] = v, where
    return out
