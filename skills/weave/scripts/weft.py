"""weft: record Decisions from a ` ```decisions ` block, and accept them (v0.24, ADR-0029). No model, stdlib only.

- A Session, a grill round or a ticket ends with a block; `record` issues ids and writes each entry as `proposed`.
- Only a person accepts: `accept` runs on their word, and it alone moves an entry to `accepted`, `superseded` or `retired`.
- Reading a block again records nothing twice: an entry with the same title in the same Area is that Decision.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import areas as A
import external

ACTIONS = ("new", "supersede", "retire", "open")
ITEM_RE = re.compile(r"^\s{0,3}[-*]\s+(?P<do>[a-z]+)\s+(?P<ref>[A-Z][A-Z0-9]{1,5}(?:-(?:\d{2,4}|NEW\d*))?)\s*(?::\s*(?P<title>.*))?$")
KEY_RE = re.compile(r"^\s*(?P<k>decided[ _]in|evidence|supersedes|date|statement|as|left[ _]proposed)\s*:\s*(?P<v>.*)$", re.I)
NEW_RE = re.compile(r"[A-Z][A-Z0-9]{1,5}-NEW\d*")


class WeftError(ValueError):
    pass


@dataclass
class Item:
    do: str
    code: str
    line: int
    title: str = ""
    old: tuple[str, int] | None = None     # the Decision a supersede or retire names
    mark: str = ""                         # `PRC-NEW1`: what the Session wrote in its prose until the id exists
    given: tuple[str, int] | None = None   # the id loom put in place of the mark the first time it read this block
    supersedes: list[tuple[str, int]] = field(default_factory=list)
    decided_in: str = ""
    evidence: str = ""
    date: str = ""
    left: str = ""                         # why it stays proposed, said by the Session
    statement: list[str] = field(default_factory=list)


def parse(text: str) -> list[Item]:
    """Every item of every ` ```decisions ` block. An example inside a longer fence isn't a block."""
    out: list[Item] = []
    fence, inside, cur = "", False, None
    for n, line in enumerate(text.splitlines(), 1):
        m = re.match(r"\s*(```+|~~~+)\s*([\w-]*)", line)
        if m and (not fence or (m[1].startswith(fence) and not m[2])):
            fence, inside, cur = ("", False, None) if fence else (m[1], m[2].lower() == "decisions", None)
            continue
        if not inside or not line.strip():
            if inside and cur and cur.statement:
                cur.statement.append("")
            continue
        if m := ITEM_RE.match(line):
            cur = _item(m, n)
            out.append(cur)
        elif re.match(r"[-*]\s", line) or cur is None:
            raise WeftError(f"line {n}: `{line.strip()}` isn't `- new|open <CODE>: …` or `- supersede|retire <ID>: …`")
        elif m := KEY_RE.match(line):
            k, v = m["k"].lower().replace(" ", "_"), m["v"].strip()
            if k == "supersedes":
                cur.supersedes = A.ids(v)
            elif k == "statement":
                cur.statement.append(v)
            elif k == "as":
                _mark(cur, v, n)
            elif k == "date":
                if not A.DATE_RE.fullmatch(v):
                    raise WeftError(f"line {n}: date '{v}' isn't YYYY-MM-DD")
                cur.date = v
            else:
                setattr(cur, "left" if k == "left_proposed" else k, v)
        else:
            cur.statement.append(line.strip())
    for x in out:
        while x.statement and not x.statement[-1]:
            x.statement.pop()
        for s in x.statement:   # it would read back as a field, or end the entry
            fm = external.FIELD_RE.match(re.sub(r"^[-*+]\s+", "", s))
            if s.startswith("#") or (fm and fm["k"].strip().lower() in A.ENTRY_FIELDS):
                raise WeftError(f"line {x.line}: a statement can't have the line `{s}`; loom writes headings and fields itself")
    return out


def _mark(x: Item, v: str, n: int) -> None:
    if A.ID_RE.fullmatch(v):
        x.given = A.ids(v)[0]
    elif NEW_RE.fullmatch(v):
        x.mark = v
    else:
        raise WeftError(f"line {n}: `{v}` must look like PRC-NEW1")


def _item(m: re.Match, n: int) -> Item:
    do, ref, title = m["do"], m["ref"], A._plain(m["title"] or "")
    if do not in ACTIONS:
        raise WeftError(f"line {n}: '{do}' is none of {', '.join(ACTIONS)}")
    x = Item(do, ref.split("-")[0], n, title)
    if do in ("supersede", "retire"):
        got = A.ids(ref)
        if not got:
            raise WeftError(f"line {n}: {do} names the Decision it changes, such as `{do} {x.code}-03: …`")
        x.old = got[0]
    elif "-" in ref:
        _mark(x, ref, n)
    if not title and do != "retire":
        raise WeftError(f"line {n}: say in one line what `{do} {ref}` decides")
    return x


# ---------------------------------------------------------------- writing entries

def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", A._plain(s).lower()).strip()


def is_adr(e: A.Entry) -> bool:
    return bool(A.ADR_FILE.match(PurePosixPath(e.file).name))


def set_fields(root: Path, e: A.Entry, **values: str | None) -> None:
    """Set (None: remove) an entry's fields, leaving every other line as written. The file is read again each time,
    so an earlier change to it doesn't matter."""
    p = root / e.file
    lines = p.read_text().split("\n")
    if is_adr(e):
        start = next((i for i, x in enumerate(lines) if x.startswith("# ")), -1) + 1
        end = min(len(lines), start + 30)
    else:
        now = next((x for x in A.parse_entries(p.read_text(), e.file, e.area) if x.key == e.key and x.ident == e.ident), None)
        if not now:
            raise WeftError(f"{e.id} is no longer in {e.file}")
        start, end = now.line, now.end
    for key, v in values.items():
        name = key.replace("_", " ").capitalize()
        at = last = None
        for i in range(start, end):
            fm = external.FIELD_RE.match(re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip())
            if fm and (fm["k"].strip().lower() in A.ENTRY_FIELDS or (is_adr(e) and lines[i].startswith("**"))):
                last = i
                if fm["k"].strip().lower() == name.lower():
                    at = i
                    break
        if at is not None and v is None:
            del lines[at]
            end -= 1
        elif at is not None:
            m = re.match(r"^(\s*(?:[-*+]\s+)?\**[A-Za-z][A-Za-z -]*?\**:\**\s*)(.*)$", lines[at])
            rest = re.sub(r"^[A-Za-z]+", "", m[2]) if is_adr(e) and key == "status" else ""   # "accepted (2026-01-02)"
            lines[at] = f"{m[1].rstrip()} {v}{rest}"
        elif v is not None:
            new = [f"**{name}:** {v}"] if is_adr(e) else [f"- {name}: {v}"]
            where = start if last is None else last + 1
            if is_adr(e):
                new = ["", *new]
            lines[where:where] = new
            end += len(new)
    p.write_text("\n".join(lines))


def _names(st: A.State, keys: list[tuple[str, int]]) -> str:
    return ", ".join(A.shown(k, st) for k in dict.fromkeys(keys))


def _path_form(v: str, a: A.Area | None = None) -> str:
    """A path is written in backticks, and Evidence inside the Area as the Area sees it, so it can move."""
    first, sep, rest = v.partition(" ")
    bare = first.strip("`")
    if "/" not in bare or "://" in bare or "](" in bare:
        return v
    if a and a.path and bare.startswith(a.path + "/"):
        bare = bare[len(a.path) + 1:]
    return f"`{bare}`{sep}{rest}"


def _write_entry(root: Path, a: A.Area, num: int, width: int, x: Item, decided: str, supersedes: str, day: str) -> tuple[str, str]:
    """Returns (id, file)."""
    says = x.statement or ([] if x.do == "open" else [x.title.rstrip(".") + "."])
    decided = _path_form(x.decided_in or decided)
    folder = next((d for d in a.layouts if d != "DECISIONS.md"), "/" if a.is_adr_folder else "")
    if folder and "DECISIONS.md" not in a.layouts:
        id_ = f"{a.code}-{num:0{width}d}"
        slug = "-".join(re.findall(r"[a-z0-9]+", x.title.lower())[:10]) or "decision"
        f = A._join(A._join(a.path, folder.strip("/")), f"{num:0{width}d}-{slug}.md")
        rows = [("Status", "proposed"), ("Date", day), ("Decided in", decided), ("Evidence", _path_form(x.evidence, a)),
                ("Supersedes", supersedes)]
        body = f"# {x.title}\n\n" + "\n\n".join(f"**{k}:** {v}" for k, v in rows if v)
        (root / f).write_text(body + "\n\n" + "\n".join(says) + "\n")
        return id_, f
    id_ = f"{a.code}-{num:02d}"
    f = A._join(a.path, "DECISIONS.md")
    p = root / f
    old = p.read_text() if p.exists() else "# Decisions\n"
    rows = [("Status", "proposed"), ("Decided in", decided), ("Evidence", _path_form(x.evidence, a)),
            ("Supersedes", supersedes), ("Date", day)]
    p.write_text(old.rstrip() + f"\n\n## {id_} {x.title}\n" + "\n".join(f"- {k}: {v}" for k, v in rows if v)
                 + ("\n\n" + "\n".join(says) if says else "") + "\n")
    return id_, f


@dataclass
class Recorded:
    rows: list[dict] = field(default_factory=list)       # {id, title, do, was}: was = it was already there
    files: list[str] = field(default_factory=list)
    left: dict[str, str] = field(default_factory=dict)   # id → why it stays proposed
    marks: dict[str, str] = field(default_factory=dict)  # PRC-NEW1 → PRC-08


def record(root: Path, items: list[Item], decided: str = "", refs: list[tuple[Path, str]] = (),
           more: A.State | None = None, today: str = "") -> Recorded:
    """Write each item. `refs` are other commits whose ids are taken too (the base, other Tickets' branches).
    Everything is checked before the first file is touched."""
    st = A.load(root, more)
    if st is None:
        raise WeftError("this repo has no Area yet, so a Decision has no home here (`loom draft --areas` proposes some)")
    today = today or dt.date.today().isoformat()
    top: dict[str, int] = {}
    for k in st.by_id:
        top[k[0]] = max(top.get(k[0], 0), k[1])
    for repo, ref in refs:
        for e in A.entries_at(repo, ref):
            top[e.code] = max(top.get(e.code, 0), e.num)
    plan: list[tuple[Item, A.Area, list[A.Entry], A.Entry | None]] = []
    for x in items:
        olds = []
        for k in dict.fromkeys(([x.old] if x.old else []) + x.supersedes):
            e = st.get(k)
            if not e or e.area not in st.areas:
                raise WeftError(f"line {x.line}: {A.shown(k)} " + ("is in another repo; replace it there" if e else "doesn't exist"))
            if e.status in ("superseded", "retired") and x.do != "retire" \
                    and not any(_norm(n.title) == _norm(x.title) for s in e.successor if (n := st.get(s))):
                raise WeftError(f"line {x.line}: {e.id} is already {e.status}"
                                + (f" by {_names(st, e.successor)}" if e.successor else ""))
            olds.append(e)
        same = [a for a in st.areas if a.code == x.code]
        if x.do == "supersede" and olds[0].area.code != x.code:
            same = [olds[0].area]     # an entry a split moved keeps its code; its replacement takes the sub-Area's
        if len(same) != 1 and x.do != "retire":
            known = ", ".join(f"{a.code} ({a.shown})" for a in st.areas)
            raise WeftError(f"line {x.line}: " + (f"two Areas have the code {x.code}" if same else f"no Area here has the code {x.code} (Areas: {known})"))
        area = olds[0].area if x.do == "retire" else same[0]
        was = next((e for e in area.entries if _norm(e.title) == _norm(x.title)), None) if x.do != "retire" else None
        if x.given and not (was and was.key == x.given):
            raise WeftError(f"line {x.line}: loom issues ids, so {A.shown(x.given)} can't be chosen here (write `{x.code}-NEW1`)")
        plan.append((x, area, olds, was))
    out = Recorded()
    fresh: dict[tuple[str, str], str] = {}   # one block may say the same thing twice
    issued: dict[tuple[str, int], str] = {}
    for x, a, olds, was in plan:
        if x.do == "retire":
            e = olds[0]
            done = bool(e.retire) or e.status == "retired"
            if not done and e.status == "accepted":
                set_fields(root, e, retire=x.title or "no longer applies")
            elif not done:     # never accepted, so nothing decided is lost
                _drop(root, st, e)
            out.rows.append({"id": e.id, "title": e.title, "do": "retire", "was": done})
            out.files.append(e.file)
            continue
        key = (a.path, _norm(x.title))
        id_ = was.id if was else fresh.get(key, "")
        old = bool(id_)
        if not id_:
            top[a.code] = top.get(a.code, 0) + 1
            width = max([len(e.id.split("-")[1]) for e in a.entries if e.code == a.code and is_adr(e)], default=4)
            id_, f = _write_entry(root, a, top[a.code], width, x, decided, _names(st, [e.key for e in olds]), x.date or today)
            fresh[key] = id_
            out.files.append(f)
            for e in olds:
                issued[A.ids(id_)[0]] = id_
                e.successor += A.ids(id_)
                set_fields(root, e, superseded_by=", ".join(issued.get(k) or A.shown(k, st) for k in e.successor))
                out.files.append(e.file)
        out.rows.append({"id": id_, "title": x.title, "do": x.do, "was": old})
        if x.mark:
            out.marks[x.mark] = id_
        if x.left:
            out.left[id_] = x.left
    out.files = list(dict.fromkeys(out.files + _fill(root, st, out.marks)))
    return out


def _fill(root: Path, st: A.State, marks: dict[str, str]) -> list[str]:
    """Put the issued ids where a Session wrote `PRC-NEW1`, never in a tracker (ADR-0007)."""
    if not marks:
        return []
    files = set(A.ws.ls_files(root))
    away = tuple(str(d.relative_to(root)) + "/" for d in external.tracker_dirs(root))
    names = "|".join(sorted(map(re.escape, marks), key=len, reverse=True))
    out = []
    for f in sorted({f for f, _, _ in A.grep(root, names, files)}):
        if not f.startswith(away):
            old = (root / f).read_text()
            if (new := fill(old, marks)) != old:
                (root / f).write_text(new)
                out.append(f)
    return out


def fill(text: str, marks: dict[str, str]) -> str:
    return re.sub(r"(?<![\w-])" + NEW_RE.pattern + r"(?![\w-])", lambda m: marks.get(m[0], m[0]), text)


def _drop(root: Path, st: A.State, e: A.Entry) -> None:
    """A proposal nobody accepted is withdrawn: the Decisions it would have replaced forget it."""
    for k in e.supersedes:
        old = st.get(k)
        if old and old.area in st.areas:
            keep = [x for x in old.successor if x != e.key]
            set_fields(root, old, superseded_by=_names(st, keep) if keep else None)
    set_fields(root, e, supersedes=None, status="retired")


# ---------------------------------------------------------------- what waits for a person, and their yes

def waits(e: A.Entry) -> bool:
    """A person has to answer: a proposal with a statement, or an accepted Decision someone wants retired."""
    return (e.status == "proposed" and e.statement) or (e.status == "accepted" and bool(e.retire))


def accept(root: Path, st: A.State, e: A.Entry) -> tuple[dict[str, str], list[str]]:
    """The person said yes to one entry. Returns ({id: title} it settled, files)."""
    if e.retire and e.status == "accepted":
        set_fields(root, e, retire=None, status="retired")
        return {e.id: e.title}, [e.file]
    if e.status != "proposed":
        raise WeftError(f"{e.id} is {e.status or 'without a status'}, not proposed")
    if not e.statement:
        raise WeftError(f"{e.id} is still open: it has no statement to accept")
    olds = [st.get(k) for k in e.supersedes]
    if None in olds or any(o.area not in st.areas for o in olds):
        raise WeftError(f"{e.id} replaces a Decision that isn't in this repo")
    set_fields(root, e, status="accepted")
    done, files = {e.id: e.title}, [e.file]
    for o in olds:
        # another proposal may point at it too; only this one replaced it
        set_fields(root, o, status="superseded", superseded_by=_names(st, [k for k in o.successor if k != e.key and
                   (x := st.get(k)) and x.status == "accepted"] + [e.key]), retire=None)
        done[o.id] = o.title
        files.append(o.file)
    return done, files
