"""Areas and Decisions (v0.23, ADR-0028): one home per Decision, cited everywhere else by id. No model, stdlib only.

- An **Area** is a folder whose `INDEX.md` declares a `code:`. No such file, and nothing here does anything.
- Its Decisions are entries in `DECISIONS.md`, or one file each in an ADR folder.
- A **Tagged mention** (`US$5k (PRC-07)`) is found with `git grep`, in any file of the repo or hub.
- loom writes only files that carry its mark, and named regions a person placed in their own files.

Every path is relative to the root (hub-relative in a workspace).
"""
from __future__ import annotations

import contextlib
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import external
import workspace as ws

STATUSES = ("proposed", "accepted", "superseded", "retired")
SAME_STATUS = {"deprecated": "retired", "rejected": "retired"}   # words ADR files use
KINDS = ("feature", "product", "study")
CODE_RE = re.compile(r"[A-Z][A-Z0-9]{1,5}")
ID_RE = re.compile(r"(?<![\w-])([A-Z][A-Z0-9]{1,5})-(\d{2,4})(?!\w|-\d)")
ENTRY_RE = re.compile(r"^##\s+([A-Z][A-Z0-9]{1,5})-(\d{2,4})(?!\w)[\s:.–—-]*(.*)$")
ADR_FILE = re.compile(r"^(\d{2,4})-(.+)\.md$")
ADR_DIRS = ("adr", "adrs")
ENTRY_FIELDS = {"status", "decided in", "evidence", "supersedes", "superseded by", "date", "retire"}
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MARK = "<!-- weave:generated -->"
REGIONS = ("areas", "changelog", "decisions")
START_RE = re.compile(r"^\s*<!-- weave:start (areas|changelog|decisions)(?: ([A-Z][A-Z0-9]{1,5}))? -->\s*$")
END_RE = re.compile(r"^\s*<!-- weave:end (areas|changelog|decisions) -->\s*$")
LINK_RE = re.compile(r"\]\(\s*<?([^)\s>]+)")
# prefixes of well-known ids, so a proposed Area code never makes `ISO-9001` a Tagged mention
NOT_CODES = {"ISO", "UTF", "SHA", "RFC", "CVE", "CWE", "PEP", "AES", "RSA", "IEC", "ANSI", "IEEE", "HTTP", "GPT", "WCAG", "ES", "MD"}
# a header line of a ticket or ADR, not prose: `**Any key:** v`, or a known plain one
HEADER_RE = re.compile(r"\*\*[^*]{1,40}:\*\*|\*\*[^*]{1,40}\*\*:|(status|date|type|owner|author|blocked by|decided in|evidence)\s*:", re.I)
SUMMARY_LEN = 160


@dataclass
class Entry:
    """One Decision."""
    code: str
    num: int
    id: str           # as written: PRC-07, ADR-0028
    title: str
    file: str
    line: int
    end: int
    area: "Area"
    ident: str        # what tells two entries with one id apart: the title, or the ADR file's name
    status: str = ""
    word: str = ""    # the status as written
    date: str = ""
    supersedes: list[tuple[str, int]] = field(default_factory=list)
    successor: list[tuple[str, int]] = field(default_factory=list)
    evidence: str = ""
    evidence_line: int = 0
    retire: str = ""  # why someone wants an accepted Decision retired; a person answers (ADR-0029)
    statement: bool = False

    @property
    def key(self) -> tuple[str, int]:
        return self.code, self.num


@dataclass
class Area:
    path: str         # its folder, "" for the root
    repo: str         # the prefix of the repo it is in
    code: str
    kind: str
    summary: str
    name: str
    ours: bool        # INDEX.md carries weave's mark, so loom regenerates it
    text: str
    files: list[str] = field(default_factory=list)      # its own files, without INDEX.md or a sub-Area's
    subs: list["Area"] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)
    kids: list[str] = field(default_factory=list)       # child repos inside it (a hub's root Area)
    layouts: list[str] = field(default_factory=list)    # where its entries are: DECISIONS.md, or ADR folders

    @property
    def index(self) -> str:
        return _join(self.path, "INDEX.md")

    @property
    def is_root(self) -> bool:
        return self.path == self.repo.rstrip("/")

    @property
    def shown(self) -> str:
        return self.path + "/" if self.path else "./"

    @property
    def is_adr_folder(self) -> bool:
        return PurePosixPath(self.path).name in ADR_DIRS

    def accepted(self) -> list[Entry]:
        return [e for e in self.entries if e.status == "accepted"]

    def cites(self) -> list[tuple[str, int]]:
        """The outside ids its index listed last time: how a moved Area still knows the codes it cites."""
        m = re.search(r"^## Cites\s*\n(.*?)(?=^## |\Z)", self.text, re.M | re.S)
        return [k for line in (m[1].splitlines() if m else []) if line.startswith("- ") for k in ids(line)[:1]]


@dataclass
class State:
    root: Path
    areas: list[Area]
    files: list[str]
    by_id: dict[tuple[str, int], list[Entry]]
    hits: list[tuple[str, int, tuple[str, int], str, str]]   # file, line, id, id as written, the line's text
    partial: bool = False   # a worktree of one repo: the hub's other repos are known, not here

    def get(self, key: tuple[str, int]) -> Entry | None:
        return (self.by_id.get(key) or [None])[0]


def _join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else ""


def ids(text: str) -> list[tuple[str, int]]:
    return [(c, int(n)) for c, n in ID_RE.findall(text)]


def shown(key: tuple[str, int], st: "State | None" = None) -> str:
    """An id as its entry writes it (`ADR-0002`), else in two digits."""
    e = st.get(key) if st else None
    return e.id if e else f"{key[0]}-{key[1]:02d}"


# ---------------------------------------------------------------- reading files

def frontmatter(text: str) -> tuple[dict[str, str], int]:
    """(`key: value` pairs, the line the body starts on, from 0)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, 0
    out = {}
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return out, i + 1
        if m := re.match(r"([A-Za-z_][\w-]*):\s*(.*)$", line):
            v = m[2].strip()
            out[m[1].lower()] = v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'" else v
    return {}, 0


def is_generated(text: str) -> bool:
    return frontmatter(text)[0].get("generated") == "weave" or \
        any(x.strip() == MARK for x in text.splitlines()[:5])


def wrote(root: Path, f: str) -> bool:
    """loom made this INDEX.md or CHANGELOG.md, so it is no news for the Weave map."""
    if PurePosixPath(f).name not in ("INDEX.md", "CHANGELOG.md"):
        return False
    with contextlib.suppress(OSError):
        return is_generated((root / f).read_text(errors="ignore"))
    return False


def _plain(s: str) -> str:
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
    return re.sub(r"\s+", " ", re.sub(r"\*\*|__", "", s)).strip()


def _cut(s: str, n: int = SUMMARY_LEN) -> str:
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def summary_of(name: str, text: str, titled: bool = True) -> str:
    """Free: `summary:` in frontmatter, else the title and first sentence, else 'no summary'."""
    fm, start = frontmatter(text)
    if fm.get("summary"):
        return _cut(_plain(fm["summary"]))
    if not name.lower().endswith((".md", ".markdown", ".mdx")):
        return "no summary"
    title, para = "", []
    for line in external._prose("\n".join(text.splitlines()[start:])):
        s = line.strip()
        if m := re.match(r"#{1,6}\s+(.+)$", s):
            if para:
                break
            title = title or _plain(m[1])
        elif not s:
            if para:
                break
        elif para or not (re.match(r"([-*+>|]|\d+[.)])\s?|!\[|<|```|~~~|---", s) and not s.startswith("**")) \
                and not HEADER_RE.match(s):
            para.append(s)
    first = re.split(r"(?<=[.!?])\s", _plain(" ".join(para)), maxsplit=1)[0]
    return _cut(": ".join(x for x in (title.rstrip(" .:") if titled or not first else "", first) if x)) or "no summary"


# ---------------------------------------------------------------- finding Areas and their entries

def _reader(root: Path):
    def read(f: str) -> str:
        with contextlib.suppress(OSError):
            return (root / f).read_text(errors="replace")
        return ""
    return read


def _folder_of(f: str) -> str:
    return f.rpartition("/")[0]


def area_of(path: str, areas: list[Area]) -> Area | None:
    """The nearest Area above a file. A root Area owns only its own repo's files."""
    best = None
    for a in areas:
        if (path.startswith(a.path + "/") or (a.is_root and path.startswith(a.repo)
                                               and not path.startswith(tuple(a.kids)))) \
                and (best is None or len(a.path) > len(best.path)):
            best = a
    return best


def parse(files: list[str], read, prefixes: list[str], bodies: bool = True) -> list[Area]:
    """Every Area among `files`. `bodies=False` skips reading ADR files: their names already give the ids."""
    areas = []
    for f in files:
        if PurePosixPath(f).name != "INDEX.md":
            continue
        text = read(f)
        fm, start = frontmatter(text)
        if not CODE_RE.fullmatch(fm.get("code", "")):
            continue
        path = _folder_of(f)
        repo = max((p for p in prefixes if f.startswith(p)), key=len, default="")
        title = next((_plain(x[2:]) for x in text.splitlines()[start:] if x.startswith("# ")), "")
        areas.append(Area(path=path, code=fm["code"], kind=fm.get("kind", ""), summary=fm.get("summary", ""),
                          repo=repo, kids=[p for p in prefixes if p and not repo],
                          name=title or PurePosixPath(path).name or "Root", ours=is_generated(text), text=text))
    if not areas:
        return []
    for f in files:
        a = area_of(f, areas)
        if a and f != a.index and not (a.is_root and "/" in f[len(a.repo):] and not _adr_num(a, f)
                                       and not f[len(a.repo):].startswith("tickets/")):
            a.files.append(f)   # a root Area lists its top level only: the rest of the repo isn't its content
    for a in areas:
        up = area_of(a.path, [x for x in areas if x is not a]) if a.path else None
        if up:
            up.subs.append(a)
        for f in a.files:
            if f == _join(a.path, "DECISIONS.md"):
                a.entries += parse_entries(read(f), f, a)
                a.layouts.append("DECISIONS.md")
            elif _adr_num(a, f):
                a.entries.append(parse_adr(read(f) if bodies else "", f, a))
                d = _folder_of(f)[len(a.path):].strip("/") + "/"
                if d not in a.layouts:
                    a.layouts.append(d)
        a.entries.sort(key=lambda e: (e.code, e.num, e.file, e.line))
    return areas


def _adr_num(a: Area, f: str) -> bool:
    rel = f[len(a.path):].lstrip("/")
    folder, _, name = rel.rpartition("/")
    if not ADR_FILE.match(name):
        return False
    return folder in ("adr", "adrs", "docs/adr", "docs/adrs") or (not folder and a.is_adr_folder)


def _status(raw: str) -> tuple[str, str]:
    word = re.split(r"[^A-Za-z-]", raw.strip().strip("*`").strip(), maxsplit=1)[0].lower()
    word = SAME_STATUS.get(word, word)
    return (word if word in STATUSES else ""), raw


def _set(e: Entry, k: str, v: str, line: int) -> None:
    if k == "status":
        e.status, e.word = _status(v)
        if e.status == "superseded" and not e.successor:   # "Superseded by ADR-0012"
            e.successor = [x for x in ids(v) if x != e.key]
        e.date = e.date or (DATE_RE.search(v) or [""])[0]
    elif k == "date":
        e.date = (DATE_RE.search(v) or [""])[0]
    elif k == "supersedes":
        e.supersedes = ids(v)
    elif k == "superseded by":
        e.successor = ids(v)
    elif k == "evidence":
        e.evidence, e.evidence_line = v, line
    elif k == "retire":
        e.retire = v


def parse_entries(text: str, f: str, a: Area) -> list[Entry]:
    out: list[Entry] = []
    cur = None
    lines = external._prose(text)
    for i, line in enumerate(lines, 1):
        if m := ENTRY_RE.match(line):
            title = _plain(m[3])
            cur = Entry(m[1], int(m[2]), f"{m[1]}-{m[2]}", title, f, i, i, a, title.lower())
            out.append(cur)
        elif re.match(r"#{1,2}\s", line):
            cur = None
        elif cur and line.strip():
            cur.end = i
            fm = external.FIELD_RE.match(re.sub(r"^\s*[-*+]\s+", "", line).strip())
            k = fm["k"].strip().lower() if fm else ""
            if k in ENTRY_FIELDS:
                _set(cur, k, fm["v"].strip().strip("*").strip(), i)
            else:
                cur.statement = True
    return out


def parse_adr(text: str, f: str, a: Area) -> Entry:
    m = ADR_FILE.match(PurePosixPath(f).name)
    lines = text.splitlines()
    title = re.sub(r"^(?:ADR[- ]?)?\d{1,4}\s*[:.–—-]\s*", "", _plain(external.heading(text))) or m[2].replace("-", " ")
    e = Entry(a.code, int(m[1]), f"{a.code}-{m[1]}", title, f, 1, len(lines) or 1, a, m[2], statement=True)
    for k, v in (external.fields(text) | {k: v for k, v in frontmatter(text)[0].items() if k in ENTRY_FIELDS}).items():
        if k in ENTRY_FIELDS and k != "evidence":
            _set(e, k, v, 1)
    return e


def has_any(root: Path) -> bool:
    """Is there an Area at all? One `git ls-files` per repo, so a repo without Areas pays next to nothing."""
    for r in ws.repos(root):
        for f in _git(r.path, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
                      ":(glob)**/INDEX.md").split("\0"):
            if f and not f.startswith(".orchestrator/"):
                with contextlib.suppress(OSError):
                    if CODE_RE.fullmatch(frontmatter((r.path / f).read_text(errors="replace"))[0].get("code", "")):
                        return True
    return False


def grep(root: Path, pattern: str, fileset: set[str]) -> list[tuple[str, int, str]]:
    """(file, line, text) for an extended regular expression, in every repo's own tracked and new files."""
    out = []
    for r in ws.repos(root):
        for line in _git(r.path, "grep", "--untracked", "--no-color", "-I", "-n", "-z", "-E", "-e", pattern).split("\n"):
            m = re.match(r"([^\0]+)\0(\d+)[\0:](.*)$", line, re.S)
            if m and r.prefix + m[1] in fileset:
                out.append((r.prefix + m[1], int(m[2]), m[3]))
    return out


def load(root: Path, more: State | None = None) -> State | None:
    """Everything the checks, the map and the generated files need, or None in a repo with no Area. For a worktree,
    `more` is the whole project's state: its Decisions resolve ids that live in the hub's other repos."""
    root = Path(root)
    if not has_any(root):
        return None
    files = ws.ls_files(root)
    areas = parse(files, _reader(root), [r.prefix for r in ws.repos(root)])
    if not areas:
        return None
    by_id: dict[tuple[str, int], list[Entry]] = {}
    for a in areas:
        for e in a.entries:
            by_id.setdefault(e.key, []).append(e)
    codes_here = {a.code for a in areas} | {c for c, _ in by_id}
    for k, es in (more.by_id if more else {}).items():
        if k[0] not in codes_here:   # this repo's own codes are read from the worktree alone
            by_id[k] = es[:1]
    here = {a.code for a in areas} | {c for c, _ in by_id}
    outside = {a.path: {c for c, _ in a.cites()} for a in areas}
    codes = sorted(here.union(*outside.values()))
    ours: dict[str, set[int]] = {}   # lines loom wrote in each file: a copy it keeps fresh isn't a mention
    hits = []
    for f, n, line in grep(root, f"({'|'.join(codes)})-[0-9][0-9]", set(files)):
        if f not in ours:
            ours[f] = _our_lines(root, f)
        if n in ours[f] or -1 in ours[f]:
            continue
        a = area_of(f, areas)
        for m in ID_RE.finditer(line):
            if m[1] in here or (a and m[1] in outside[a.path]):
                hits.append((f, n, (m[1], int(m[2])), m[0], line))
    return State(root, areas, files, by_id, hits, partial=more is not None)


def _our_lines(root: Path, f: str) -> set[int]:
    """The lines loom generated in a file: {-1} for the whole file, else the insides of its named regions."""
    if not f.endswith(".md"):
        return set()
    text = _reader(root)(f)
    if is_generated(text):
        return {-1}
    out = {n for _, _, a, b in regions(text) for n in range(a + 1, b)}
    lines = text.splitlines()
    if "<!-- weave:start -->" in lines and "<!-- weave:end -->" in lines:   # weave's block in AGENTS.md shows an example id
        out |= set(range(lines.index("<!-- weave:start -->") + 1, lines.index("<!-- weave:end -->") + 2))
    return out


def regions(text: str) -> list[tuple[str, str, int, int]]:
    """(name, Area code or '', start line, end line) of each region a person placed, code blocks left out."""
    out, open_, fence = [], None, ""
    for i, line in enumerate(text.splitlines(), 1):
        if m := re.match(r"\s*(```+|~~~+)", line):
            if not fence or m[1].startswith(fence):
                fence = "" if fence else m[1]
            continue
        if fence:
            continue
        if m := START_RE.match(line):
            open_ = (m[1], m[2] or "", i)
        elif (m := END_RE.match(line)) and open_ and m[1] == open_[0]:
            out.append((*open_, i))
            open_ = None
    return out


# ---------------------------------------------------------------- the checks (free: they describe, never fix)

def _latest(st: State, e: Entry) -> list[Entry]:
    """What stands in for a replaced Decision now, following each pointer to its end."""
    out, seen, todo = [], {e.key}, list(e.successor)
    while todo:
        k = todo.pop(0)
        if k in seen:
            continue
        seen.add(k)
        x = st.get(k)
        if x and x.status == "superseded" and x.successor:
            todo += x.successor
        elif x:
            out.append(x)
    return out


def _is_history(st: State, f: str, trackers: list[str], cache: dict[str, bool]) -> bool:
    """Text that records what was true then: Decision entries, changelogs, and tracker tickets already done."""
    if f not in cache:
        p = PurePosixPath(f)
        cache[f] = p.name.lower().startswith("changelog") or is_filed(st, f) or any(e.file == f for es in st.by_id.values() for e in es) \
            or (p.name != "map.md" and any(f.startswith(t) for t in trackers)
                and external.bucket(external.fields(_reader(st.root)(f)).get("status", "")) == "done")
    return cache[f]


def _block_lines(text: str) -> set[int]:
    """The lines inside ` ```decisions ` blocks: a record of what was decided, not a use of it."""
    out, inside = set(), False
    for n, line in enumerate(text.splitlines(), 1) if "```decisions" in text else ():
        if line.lstrip().startswith("```"):
            inside = not inside and line.strip().lower() == "```decisions"
        elif inside:
            out.add(n)
    return out


def is_filed(st: State, f: str) -> bool:
    """A finished Ticket in its Area's `tickets/` folder (ADR-0029)."""
    a = area_of(f, st.areas)
    return bool(a and re.fullmatch(r"tickets/[a-z0-9][a-z0-9-]*-\d+-[^/]+\.md", f[len(a.path):].lstrip("/")))


def check(st: State | None, bases: dict[str, str] | None = None) -> list[dict]:
    """Each finding: {check, file, line, what, text}. `bases` names each repo's base branch, for clashing ids."""
    if st is None:
        return []
    out: list[dict] = []

    def add(check: str, file: str, line: int | None, what: str, where_first: bool = False) -> None:
        at = f"{file}:{line}" if line else file
        text = f"decisions: {check} · " + (f"{at} · {what}" if where_first else what)
        if not any(x["text"] == text for x in out):
            out.append({"check": check, "file": file, "line": line, "what": what, "text": text})

    trackers = [str(d.relative_to(st.root)) + "/" for d in external.tracker_dirs(st.root)]
    history: dict[str, bool] = {}
    blocks: dict[str, set[int]] = {}
    entries = [e for a in st.areas for e in a.entries]
    for f, n, key, written, line in st.hits:
        e = st.get(key)
        if e is None:
            if any(x.file == f and x.line <= n <= x.end and key in x.supersedes + x.successor for x in entries):
                continue   # a broken link, said once below
            add("unknown id", f, n, written, True)
        elif e.status in ("superseded", "retired") and not _is_history(st, f, trackers, history):
            if f not in blocks:
                blocks[f] = _block_lines((st.root / f).read_text(errors="ignore"))
            if n in blocks[f]:
                continue   # a decisions block says what it replaces
            now = _latest(st, e)
            if now and any(x.key in ids(line) for x in now):
                continue   # the line itself says what replaced it
            add("stale tag", f, n, f"{written} → {', '.join(x.id for x in now)}" if now else f"{written} is {e.status}", True)
    for key, es in sorted(st.by_id.items()):
        if len(es) > 1:
            add("id clash", es[0].file, es[0].line, f"{es[0].id} · " + ", ".join(f"{e.file}:{e.line}" for e in es))
    for r in ws.repos(st.root):
        base = (bases or {}).get(r.name)
        if base:
            for e, other in _base_clashes(st, r, base):
                add("id clash", e.file, e.line, f"{e.id} · also on {base}, as “{other.title}”")
    codes: dict[str, list[Area]] = {}
    for a in st.areas:
        codes.setdefault(a.code, []).append(a)
    for code, same in sorted(codes.items()):
        if len(same) > 1:
            add("code clash", same[0].index, None, f"{code} · {', '.join(a.shown for a in same)}")
    for a in st.areas:
        if len(a.layouts) > 1:
            add("two layouts", a.index, None, f"{a.shown} · {', '.join(a.layouts)}")
        for e in a.entries:
            for why in _entry_problems(e):
                add("incomplete", e.file, e.line, f"{e.id} · {why}")
            for why in _link_problems(st, e):
                add("broken link", e.file, e.line, f"{e.id} · {why}")
            if e.status == "accepted":
                new = [x for k in e.successor if (x := st.get(k))] + \
                      [x for xs in st.by_id.values() for x in xs if e.key in x.supersedes]
                if any(x.status == "accepted" for x in new):
                    add("still accepted", e.file, e.line, f"{e.id} · replaced by "
                        + ", ".join(dict.fromkeys(x.id for x in new if x.status == "accepted")))
        for f, n, target in _leaves(st, a):
            add("not self-contained", f, n, target, True)
    for path in sorted(outputs(st)):
        a = next((x for x in st.areas if x.index == path), None)
        what = f"index · {a.shown}" if a else f"generated text · {path}"
        out.append({"check": "stale index", "file": path, "line": None, "what": what,
                    "text": f"STALE: {what} (`loom mend` rewrites it)"})
    return out


def _entry_problems(e: Entry) -> list[str]:
    out = []
    if not e.status:
        out.append(f"Status \"{_cut(e.word, 40)}\" is none of {', '.join(STATUSES)}" if e.word else "no Status")
    if ADR_FILE.match(PurePosixPath(e.file).name):   # an ADR file keeps its own form: only the Status is needed
        return out
    if not e.date:
        out.append("no Date")
    if not e.statement and e.status != "proposed":
        out.append("no statement")
    return out


def _link_problems(st: State, e: Entry) -> list[str]:
    out = []
    for mine, theirs, words, back in ((e.supersedes, "successor", "Supersedes", "Superseded by"),
                                      (e.successor, "supersedes", "Superseded by", "Supersedes")):
        for k in mine:
            x = st.get(k)
            if x is None:
                out.append(f"{words} {shown(k)}, which doesn't exist")
            elif e.key not in getattr(x, theirs):
                out.append(f"{words} {x.id}, which has no {back} {e.id}")
    if e.status == "superseded" and not e.successor:
        out.append("superseded, but names no Superseded by")
    return out


def _leaves(st: State, a: Area) -> list[tuple[str, int, str]]:
    """Paths in an Area's own documents that point outside it. The repo's root files may be linked: they are what
    Areas share. An ADR folder is about the repo around it, so its links are left alone."""
    if a.is_root or a.is_adr_folder:
        return []
    out = []
    root_area = next((x for x in st.areas if x.is_root and x.repo == a.repo), None)

    def outside(target: str, base: str) -> bool:
        parts: list[str] = []
        for x in f"{base}/{target}".split("/"):
            if x == ".." and parts:
                parts.pop()
            elif x == "..":
                return True
            elif x not in ("", "."):
                parts.append(x)
        path = "/".join(parts)
        if path == a.path or path.startswith(a.path + "/"):
            return False
        # a root file may be linked, but one that isn't there was left behind when the Area moved
        return not (root_area and path.startswith(a.repo) and area_of(path, st.areas) is root_area and (st.root / path).exists())

    read = _reader(st.root)
    for f in a.files:
        if not f.endswith(".md") or is_filed(st, f):
            continue
        for i, line in enumerate(external._prose(read(f)), 1):
            for t in LINK_RE.findall(re.sub(r"`[^`]*`", "", line)):
                t = t.split("#")[0].split("?")[0]
                if t and not re.match(r"[a-z][a-z0-9+.-]*:|//", t, re.I) and (t.startswith("/") or outside(t, _folder_of(f))):
                    out.append((f, i, t))
    for e in a.entries:
        for t in re.findall(r"`([^`\s]+/[^`\s]+)`", e.evidence):
            if "://" not in t and not (st.root / a.path / t).exists() and \
                    (t.startswith(("/", "../")) or (st.root / a.repo / t).exists() or (st.root / t).exists()):
                out.append((e.file, e.evidence_line, t))
    return out


# ---------------------------------------------------------------- ids across branches

def entries_at(repo: Path, ref: str, bodies: bool = False) -> list[Entry]:
    """The Decisions in one commit's tree, never checked out. `bodies` reads ADR files too, for their Status."""
    files = [f for f in _git(repo, "ls-tree", "-r", "-z", "--name-only", ref).split("\0")
             if f.endswith(".md") and not f.startswith(".orchestrator/")]
    if not any(PurePosixPath(f).name == "INDEX.md" for f in files):
        return []
    return [e for a in parse(files, lambda f: _git(repo, "show", f"{ref}:{f}"), [""], bodies=bodies) for e in a.entries]


def _ref(repo: Path, name: str) -> str:
    return _git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}").strip()


def _new_ids(mine: list[Entry], repo: Path, a: str, b: str) -> list[Entry]:
    """The entries of `mine` whose id wasn't there where a and b parted."""
    fork = _git(repo, "merge-base", a, b).strip()
    old = {e.key for e in entries_at(repo, fork)} if fork else set()
    return [e for e in mine if e.key not in old]


def _base_clashes(st: State, r: ws.Repo, base: str) -> list[tuple[Entry, Entry]]:
    """Ids this checkout added that the base branch has since given to another Decision."""
    head, tip = _ref(r.path, "HEAD"), _ref(r.path, base)
    if not head or not tip or head == tip or _git(r.path, "merge-base", head, tip).strip() == tip:
        return []
    theirs = {e.key: e for e in entries_at(r.path, tip)}
    mine = [e for a in st.areas if a.repo == r.prefix for e in a.entries]
    return [(e, theirs[e.key]) for e in _new_ids(mine, r.path, head, tip)
            if e.key in theirs and theirs[e.key].ident != e.ident]


def merge_clashes(repo: Path, branch: str, into: str, others: list[str] = ()) -> list[dict]:
    """Ids a branch adds that are already taken where it would land (`into`, or one of `others`), each with a free one."""
    mine = entries_at(repo, branch)
    if not mine:
        return []
    refs = [r for r in dict.fromkeys([into, *others]) if _ref(repo, r)]
    theirs = {r: entries_at(repo, r) for r in refs}
    top: dict[str, int] = {}
    for e in mine + [e for es in theirs.values() for e in es]:
        top[e.code] = max(top.get(e.code, 0), e.num)
    out, seen = [], {}
    for e in _new_ids(mine, repo, branch, into):
        why = next((f"“{x.title}” on {r}" for r in refs for x in theirs[r] if x.key == e.key and x.ident != e.ident), "")
        if not why and e.key in seen:
            why = f"“{seen[e.key].title}” on the same branch"
        seen.setdefault(e.key, e)
        if why:
            top[e.code] += 1
            width = len(e.id.split("-")[1])
            out.append({"id": e.id, "title": e.title, "file": e.file, "taken": why, "free": f"{e.code}-{top[e.code]:0{width}d}"})
    return out


# ---------------------------------------------------------------- what loom writes

def _cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def _by_status(a: Area) -> str:
    n = len(a.entries)
    return f"{n} decision{'s' if n != 1 else ''}, {len(a.accepted())} accepted."


def _decisions_md(a: Area) -> str:
    return "\n".join(f"- {e.id} {e.title}" for e in a.accepted()) or "None yet."


def index_md(st: State, a: Area) -> str:
    """An Area's INDEX.md: its frontmatter and title stay as they are, the rest is written again."""
    read = _reader(st.root)
    _, start = frontmatter(a.text)
    head = a.text.splitlines()[:start]
    rows = []
    for s in sorted(a.subs, key=lambda x: x.path):
        if s.repo == a.repo:
            rows.append((s.path[len(a.path):].strip("/") + "/", f"Area {s.code}: {s.summary or s.name}", "loom" if s.ours else "human", ""))
    adrs = {e.file: e for e in a.entries}
    for f in a.files:
        text = read(f) if f.endswith((".md", ".markdown", ".mdx")) else ""
        rel = f[len(a.path):].lstrip("/")
        status = external.fields(text).get("status", "") or frontmatter(text)[0].get("status", "")
        if rel == "DECISIONS.md":
            what, status = _by_status(a), ""
        elif f in adrs:
            what, status = _cut(adrs[f].title), adrs[f].status
        else:
            what = summary_of(rel, text)
            if is_filed(st, f):
                what, status = _cut(_plain(external.heading(text))), external.fields(text).get("state", "").lower()
        rows.append((rel, what, "loom" if is_generated(text) else "human", _cut(_plain(re.split(r"[(;,.]", status)[0]), 30)))
    out = head + [f"# {a.name}", "", "## Contents", "| File | Summary | By | Status |", "|---|---|---|---|"]
    out += [f"| {_cell(f)} | {_cell(w)} | {by} | {_cell(s)} |".replace("|  |", "| |") for f, w, by, s in rows]
    out += ["", "## Current decisions", _decisions_md(a)]
    if waiting := [e for e in a.entries if e.status == "proposed"]:
        out += ["", "**Still open:**"] + [f"- {e.id} {e.title}" + (" (proposed)" if e.statement else "") for e in waiting]
    own = set(a.files)
    mine = {e.key for e in a.entries}
    cites = sorted({k for f, _, k, _, _ in st.hits if f in own and k not in mine and k[0] != a.code})
    if cites:
        out += ["", "## Cites"] + [f"- {e.id} {e.title}" if (e := st.get(k)) else f"- {shown(k)} (not in this repo or hub)"
                                   for k in cites]
    return "\n".join(out) + "\n"


def areas_md(st: State, prefix: str) -> str:
    """The map of Areas for one repo's root file. The hub's lists every Area of every repo."""
    rows = [a for a in sorted(st.areas, key=lambda a: a.path) if a.repo == prefix or not prefix]
    return "\n".join(["| Area | Code | Summary | Accepted decisions |", "|---|---|---|---|"] + [
        f"| [{_cell(a.name)}]({a.index[len(prefix):]}) | {a.code} | {_cell(a.summary or 'no summary')} | {len(a.accepted())} |"
        for a in rows])


def changelog_md(st: State, prefix: str, level: str = "##") -> str:
    """Every Decision by date, newest first."""
    by: dict[str, list[Entry]] = {}
    for a in st.areas:
        if a.repo == prefix:
            for e in a.entries:
                by.setdefault(e.date, []).append(e)
    out = []
    for day in sorted(by, reverse=True):
        out += [f"{level} {day or 'No date'}", ""]
        for e in sorted(by[day], key=lambda e: (e.code, e.num)):
            old = f" · replaces {', '.join(shown(k, st) for k in e.supersedes)}" if e.supersedes else ""
            new = f" by {', '.join(shown(k, st) for k in e.successor)}" if e.status == "superseded" and e.successor else ""
            out.append(f"- {e.id} {e.title} · {e.status or 'no status'}{new}{old}")
        out.append("")
    return "\n".join(out).rstrip()


def outputs(st: State) -> dict[str, str]:
    """{path: new text} for each generated file or region that is out of date."""
    out: dict[str, str] = {}
    for a in st.areas:
        if a.ours and (new := index_md(st, a)) != a.text:
            out[a.index] = new
    read = _reader(st.root)
    for prefix in sorted({a.repo for a in st.areas if a.entries or is_generated(read(a.repo + "CHANGELOG.md"))}):
        same = [f for f in st.files if f.lower() == (prefix + "changelog.md").lower()]
        path = same[0] if same else prefix + "CHANGELOG.md"
        old = read(path)
        if same and not is_generated(old):
            continue   # a person's changelog: loom fills only a `changelog` region in it
        new = (f"{MARK}\n# Decision changelog\n\nEvery Decision in this repo by date, newest first. "
               f"`loom mend` writes this file.\n\n{changelog_md(st, prefix) or 'None yet.'}\n")
        if new != old:
            out[path] = new
    trackers = [str(d.relative_to(st.root)) + "/" for d in external.tracker_dirs(st.root)]
    for f in sorted({f for f, _, _ in grep(st.root, "<!-- weave:start (areas|changelog|decisions)", set(st.files))}):
        old = read(f)
        if not f.endswith(".md") or is_generated(old) or any(f.startswith(t) for t in trackers):
            continue
        lines = old.split("\n")
        for name, code, a, b in reversed(regions(old)):
            body = _region(st, f, name, code)
            if body is not None:
                lines[a:b - 1] = body.split("\n")
        if (new := "\n".join(lines)) != old:
            out[f] = new
    return out


def _region(st: State, f: str, name: str, code: str) -> str | None:
    prefix = ws.repo_for(st.root, f).prefix
    if name == "areas":
        if st.partial and "/" not in f and not prefix and any(e.area not in st.areas for es in st.by_id.values() for e in es):
            return None   # a hub's worktree doesn't hold the other repos this map lists
        return areas_md(st, prefix)
    if name == "changelog":
        return changelog_md(st, prefix, "###") or "None yet."
    a = next((x for x in st.areas if x.code == code), None) if code else area_of(f, st.areas)
    return _decisions_md(a) if a else None


def write(root: Path, more: State | None = None) -> list[str]:
    """Bring every generated file and region up to date. Returns what changed."""
    done: list[str] = []
    for _ in range(3):   # a new CHANGELOG.md is one more line in a root Area's index
        st = load(root, more)
        todo = outputs(st) if st else {}
        if not todo:
            break
        for path, text in todo.items():
            (root / path).write_text(text)
            done.append(path)
    return list(dict.fromkeys(done))


# ---------------------------------------------------------------- the Weave map

def edges(st: State | None, comp_of: dict[str, str]) -> list[dict]:
    """Component → the Area whose Decisions it cites, with the ids and the lines that cite them."""
    out: dict[tuple[str, str], dict] = {}
    for f, n, key, _, _ in st.hits if st else []:
        e = st.get(key)
        frm, to = comp_of.get(f), comp_of.get(e.area.index) if e else None
        if not e or not frm or not to or frm == to:
            continue
        x = out.setdefault((frm, to), {"from": frm, "to": to, "ids": [], "evidence": []})
        if e.id not in x["ids"]:
            x["ids"].append(e.id)
        if len(x["evidence"]) < 5:
            x["evidence"].append(f"{f}:{n} ({e.id})")
    for x in out.values():
        x["ids"].sort()
        x["label"] = "cites " + ", ".join(x["ids"][:3]) + (f" +{len(x['ids']) - 3}" if len(x["ids"]) > 3 else "")
    return [out[k] for k in sorted(out)]


def map_rows(st: State | None, comps: list[dict]) -> list[str]:
    """Each Area is a Component of Type `area` on its folder. New rows go first, since the first match owns a file."""
    notes = []
    for a in sorted(st.areas if st else [], key=lambda a: (a.path.count("/"), a.path)):   # so a sub-Area ends up above its parent
        if a.is_root:
            continue
        c = next((c for c in comps if [g.strip("`").removeprefix("./").removesuffix("**").rstrip("/") for g in c["paths"]] == [a.path]), None)
        if c is None:
            name = a.name
            while any(x["name"].lower() == name.lower() for x in comps):
                name += f" ({a.code})"
            comps.insert(0, {"name": name, "type": "area", "type_written": True, "purpose": _cell(a.summary or "not described yet").replace("\\|", "/"),
                             "paths": [f"{a.path}/**"], "status": "built", "aliases": []})
            notes.append(f"added Area {name} for `{a.path}/**`")
        elif c["type"] != "area":
            c.update(type="area", type_written=True)
            notes.append(f"{c['name']} is now Type area ({a.code})")
    return notes


# ---------------------------------------------------------------- proposing Areas (`loom draft --areas`)

def propose_code(name: str, taken: set[str]) -> str:
    """A short code from a folder's name: `pricing` → PRC, `ops` → OPS."""
    s = re.sub(r"[^A-Z0-9]", "", name.upper()).lstrip("0123456789") or "AREA"
    bones = s[0] + re.sub(r"[AEIOU]", "", s[1:])
    tries = [s] if 2 <= len(s) <= 4 else []
    for src in (bones, s):
        tries += [src[:n] for n in (3, 4, 5, 6) if len(src) >= n]
    tries += [f"{(bones + 'X')[:3]}{n}" for n in range(2, 100)]
    return next(t for t in tries if CODE_RE.fullmatch(t) and t not in taken | NOT_CODES)


def propose(root: Path, wanted: list[str] | None = None) -> tuple[list[dict], list[str]]:
    """(proposed Areas, notes). `wanted` holds `folder[=CODE[:kind]]`; without it, top-level folders that hold only
    documents, and ADR folders."""
    import draft  # sibling module
    files = ws.ls_files(root)
    have = parse(files, _reader(root), [r.prefix for r in ws.repos(root)], bodies=False)
    taken = {a.code for a in have}
    skip = {str(d.relative_to(root)) for d in external.tracker_dirs(root)}
    kids = ws.children(root)
    out, notes = [], []

    def add(folder: str, code: str = "", kind: str = "") -> None:
        inside = [f for f in files if f.startswith(folder + "/")]
        old = [f for f in inside if f.lower() == f"{folder}/index.md".lower()]
        if any(a.path == folder for a in have):
            notes.append(f"{folder}/ is already an Area")
            return
        if old:
            notes.append(f"{folder}/ has its own {PurePosixPath(old[0]).name}, which loom won't change; "
                         "to make it an Area, add `code: <CODE>` to its frontmatter (the file must be named INDEX.md)")
            return
        code = code or propose_code(PurePosixPath(folder).name, taken)
        taken.add(code)
        words = {x.lower() for x in re.split(r"[-_/ ]", folder)}
        kind = kind or ("feature" if any(draft.type_of_file(f) in ("code", "infra", "data") for f in inside) else
                        "study" if words & {"research", "study", "studies", "findings", "experiments"} else
                        "feature" if words & set(ADR_DIRS) else "product")
        readme = next((f for f in inside if f.lower() == f"{folder}/readme.md".lower()), "")
        adr = PurePosixPath(folder).name in ADR_DIRS
        name = "Architecture decisions" if adr else re.sub(r"[-_.]+", " ", PurePosixPath(folder).name).strip().capitalize()
        summary = summary_of(readme, _reader(root)(readme), titled=False) if readme else "One file per architecture decision (ADR)." if adr else ""
        out.append({"path": folder, "code": code, "kind": kind, "name": name, "files": len(inside),
                    "summary": "" if summary == "no summary" else summary, "new": not inside})

    if wanted:
        for w in wanted:
            m = re.fullmatch(r"([^=]+?)/*(?:=([A-Z][A-Z0-9]{1,5})(?::(feature|product|study))?)?", w)
            folder = draft.strip_dot_slash(m[1]) if m else ""
            if not m:
                raise ValueError(f"'{w}' isn't <folder>, <folder>=<CODE> or <folder>=<CODE>:<{'|'.join(KINDS)}> "
                                 "(a code is 2 to 6 capitals or digits, such as PRC)")
            whole = folder in ("", ".") or any(folder == k.prefix.rstrip("/") for k in kids)
            if folder.startswith(("/", "..", ".orchestrator", ".git")) or "/../" in f"/{folder}/":
                raise ValueError(f"'{folder}' is not a folder in this repo")
            if whole and not m[2]:
                raise ValueError(f"'{folder}' is a whole repo; name a folder inside it, or give it a code to make it the root Area")
            if not whole and not any(f.startswith(folder + "/") for f in files) and (not m[2] or (root / folder).is_file()):
                raise ValueError(f"'{folder}' is not a folder with files in this repo (a new one needs its code: {folder}=CODE:kind)")
            if m[2] and (m[2] in taken or m[2] in NOT_CODES):
                raise ValueError(f"code {m[2]} is taken" if m[2] in taken else f"{m[2]}-… already means something else")
            if whole:
                folder = "" if folder == "." else folder
                if any(a.path == folder for a in have) or (root / folder / "INDEX.md").exists():
                    notes.append(f"{folder or '.'}/ is already an Area, or has its own INDEX.md")
                    continue
                taken.add(m[2])
                name = re.sub(r"[-_.]+", " ", PurePosixPath(folder).name or root.name).strip().capitalize()
                out.append({"path": folder, "code": m[2], "kind": m[3] or "product", "name": name, "files": len(files), "root": True,
                            "summary": "What the Areas share, and Decisions that cross them"})
                continue
            add(folder, m[2] or "", m[3] or "")
        return out, notes
    folders: dict[str, None] = {}
    for f in files:
        top = ws.top_dir(root, f)
        parts = f.split("/")
        for i, p in enumerate(parts[:-1]):
            if p in ADR_DIRS and ADR_FILE.match(parts[-1]) and i == len(parts) - 2:
                folders.setdefault("/".join(parts[:i + 1]))
        if top and not PurePosixPath(top).name.startswith((".", "_")) and PurePosixPath(top).name not in ("docs", "doc") \
                and top not in skip:
            inside = [x for x in files if x.startswith(top + "/")] if top not in folders else []
            if inside and any(x.endswith(".md") for x in inside) and \
                    all(draft.type_of_file(x) in ("doc", None) for x in inside):
                folders.setdefault(top)
    heads: dict[str, str] = {}
    for r in ws.repos(root):   # a decisions repo: its summary document's sections are Areas nobody has made yet
        own = [f for f in files if ws.repo_for(root, f, kids).prefix == r.prefix]
        readme = next((f for f in own if f.lower() == r.prefix + "readme.md"), "")
        if readme and all(draft.type_of_file(f) in ("doc", None) for f in own):
            for title, body, linked in sections(_reader(root)(readme)):
                folder = r.prefix + slug(title)
                if (linked or len([x for x in body.splitlines() if x.strip()]) >= 5) and slug(title) not in SAME_EVERYWHERE \
                        and slug(title) and not any(f.lower().startswith(folder + "/") for f in files):
                    heads.setdefault(folder, title)
    for folder in sorted(folders | dict.fromkeys(heads)):
        if not any(folder == a.path or folder.startswith(a.path + "/") or a.path.startswith(folder + "/")
                   for a in have if not a.is_root):
            add(folder)
            if folder in heads and out and out[-1]["path"] == folder:
                out[-1].update(name=heads[folder], heading=heads[folder])
    return out, notes


SAME_EVERYWHERE = {"areas", "contents", "table-of-contents", "overview", "status", "links", "install", "installation", "usage", "license",
                   "getting-started", "quick-start", "contributing", "references", "changelog", "decisions", "notes", "about",
                   "next-steps", "open-questions", "how-to-use", "background", "introduction", "summary", "glossary"}


def slug(title: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", _plain(title).lower())[:4])


def sections(text: str) -> list[tuple[str, str, bool]]:
    """(title, body, does it link a file here) for each `##` section outside code."""
    out: list[tuple[str, list[str]]] = []
    for line in external._prose(text):
        if m := re.match(r"##\s+(.+?)\s*#*$", line):
            out.append((_plain(m[1]), []))
        elif out:
            out[-1][1].append(line)
    return [(t, "\n".join(b), any(not re.match(r"[a-z][a-z0-9+.-]*:|//|#", x, re.I) for x in LINK_RE.findall("\n".join(b)))) for t, b in out]


def create(root: Path, proposed: list[dict]) -> None:
    for p in proposed:
        d = root / p["path"]
        if p.get("new"):   # nothing here yet: the Area starts with a place for each kind of thing (ADR-0030)
            d.mkdir(parents=True, exist_ok=True)
            if PurePosixPath(p["path"]).name not in ADR_DIRS:
                for name, text in (("DECISIONS.md", "# Decisions\n"), ("README.md", f"# {p['name']}\n"
                                   + "".join(f"\n## {h}\n" for h in HEADS.get(p["kind"], HEADS["feature"])))):
                    if not (d / name).exists():
                        (d / name).write_text(text)
        if p.get("root"):
            root_layout(d, p["name"])
        s = p["summary"]
        s = '"' + s.replace('"', "'") + '"' if re.search(r": |\s#|^[^\w(]", s) else s   # still YAML for other readers
        (root / p["path"] / "INDEX.md").write_text(
            f"---\ncode: {p['code']}\nkind: {p['kind']}\nsummary: {s}\ngenerated: weave\n---\n# {p['name']}\n")


HEADS = {"product": ("What it is", "Who it's for", "Terms"), "study": ("Question", "Method", "Findings"),
         "feature": ("Purpose", "Scope", "Status")}
REGION = "<!-- weave:start areas -->\n<!-- weave:end areas -->"


def root_layout(d: Path, name: str) -> None:
    """A decisions repo's root files (ADR-0030). A file that exists keeps every line; README gains the map of Areas."""
    readme = next((x for x in d.iterdir() if x.name.lower() == "readme.md"), d / "README.md")
    text = readme.read_text() if readme.exists() else f"# {name}\n"
    if not any(r[0] == "areas" for r in regions(text)):
        readme.write_text(text.rstrip() + f"\n\n## Areas\n\n{REGION}\n")
    if not (d / "DECISIONS.md").exists():
        (d / "DECISIONS.md").write_text("# Decisions\n")
    if not any(x.name.lower() == "changelog.md" for x in d.iterdir()):
        (d / "CHANGELOG.md").write_text(f"{MARK}\n")


# ---------------------------------------------------------------- `loom unravel impact <id>`

def find_id(st: State | None, text: str) -> Entry | None:
    m = ID_RE.fullmatch(text.strip())
    return st.get((m[1], int(m[2]))) if st and m else None


def impact(st: State, e: Entry, comp_of: dict[str, str]) -> str:
    """Every file and Component that cites a Decision, and the entries around it."""
    where: dict[str, list[int]] = {}
    for f, n, key, _, _ in st.hits:
        if key == e.key and not (f == e.file and e.line <= n <= e.end) and n not in where.setdefault(f, []):
            where[f].append(n)
    where = {f: ns for f, ns in where.items() if ns}
    out = [f"impact of {e.id} {e.title} ({e.status or 'no status'}, {e.area.shown}, `{e.file}:{e.line}`)"]
    for words, keys in (("supersedes", e.supersedes), ("superseded by", e.successor)):
        if keys:
            out.append(f"  {words}: " + ", ".join(f"{x.id} {x.title} ({x.status})" if (x := st.get(k)) else
                                                  f"{shown(k)} (doesn't exist)" for k in keys))
    out.append(f"  cited in {len(where)} file{'s' if len(where) != 1 else ''}" + (":" if where else ""))
    for f, ns in sorted(where.items()):
        out.append(f"    {f}:{','.join(map(str, ns))}" + (f"  ({comp_of[f]})" if comp_of.get(f) else ""))
    comps = sorted({comp_of[f] for f in where if comp_of.get(f)} - {comp_of.get(e.area.index)})
    if comps:
        out.append(f"  Components: {', '.join(comps)}")
    others = sorted({a.name for f in where if (a := area_of(f, st.areas)) and a is not e.area})
    if others:
        out.append(f"  Areas: {', '.join(others)}")
    return "\n".join(out)


def facts(st: State | None) -> list[dict]:
    return [{"code": a.code, "name": a.name, "path": a.path, "kind": a.kind, "summary": a.summary,
             "decisions": {s: sum(e.status == s for e in a.entries) for s in STATUSES},
             "entries": [{"id": e.id, "title": e.title, "status": e.status, "date": e.date, "at": f"{e.file}:{e.line}",
                          "open": e.status == "proposed" and not e.statement, "retire": e.retire,
                          "replaces": [shown(k, st) for k in e.supersedes], "by": [shown(k, st) for k in e.successor]}
                         for e in a.entries]} for a in (st.areas if st else [])]
