"""Cited links (ADR-0017): links between Components that imports can't show, proposed by a model reading the code,
kept only while the lines they cite still show them.

Everything here is deterministic. A model only proposes rows; this module decides which are kept. Evidence is one
cited line in the From Component and one in the To Component that share a literal (a route, topic, setting or type
name), or a single line in From whose literal names To (its name, an alias, or one of its file names). Written in the
Edges table's Evidence column as

    `web/api.ts:42` → `orders/routes.py:17` (`/orders`)

and prefixed with `stale: ` once the literal is gone from a cited file.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath

import lenses

EV_CITE = re.compile(r"(?<![\w/.@+-])`?([\w./@+-]*[\w-]):(\d+)`?")  # backticks are optional: models drop them
EV_LIT = re.compile(r"\(`([^`]+)`\)")
STR_LIT = re.compile(r"""(["'`])([^"'`\n]{3,120})\1""")
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")
COMMON = {"self", "this", "true", "false", "null", "none", "None", "return", "import", "from", "const", "await", "async",
          "function", "string", "public", "private", "static", "class", "void", "final", "data", "value", "error",
          "response", "request", "result", "json", "http", "https", "print", "println", "console", "throw", "catch"}
MIN_LITERAL = 3


def parse(cell: str) -> dict | None:
    """An Evidence cell, or None when it is empty (a row written by hand or by the mapping agent)."""
    cell = (cell or "").strip()
    lit = EV_LIT.search(cell)
    cites = [(f, int(n)) for f, n in EV_CITE.findall(EV_LIT.sub("", cell))]  # a literal like `host:8080` is no citation
    if not cites:
        return None
    return {"stale": cell.lower().startswith("stale"), "cites": cites, "literal": lit.group(1) if lit else ""}


def render(cites: list[tuple[str, int]], literal: str, stale: bool = False) -> str:
    s = " → ".join(f"`{f}:{n}`" for f, n in cites) + (f" (`{literal}`)" if literal else "")
    return "stale: " + s if stale else s


def _lines(root: Path, f: str) -> list[str] | None:
    text = lenses._read(root, f)
    return None if text is None else text.splitlines()


def names_of(comp: dict, owned: list[str]) -> tuple[list[str], set[str]]:
    """What a single cited line may name to point at a Component: its name and aliases, and its file names."""
    names = [n for n in [comp["name"], *comp.get("aliases", [])] if n]
    stems = {PurePosixPath(f).stem.lower() for f in owned if len(PurePosixPath(f).stem) >= 4}
    return names, stems


def points_to(literal: str, comp: dict, owned: list[str]) -> bool:
    low = literal.lower()
    names, stems = names_of(comp, owned)
    if any(re.search(r"(?<![a-z0-9])" + re.escape(n.lower()) + r"(?![a-z0-9])", low) for n in names):
        return True
    return low in stems or bool(set(re.findall(r"[a-z0-9_]+", low)) & stems)


def check(root: Path, ev: dict, frm: str, to: str, comps: dict[str, dict], comp_of: dict[str, str],
          owned: dict[str, list[str]], strict: bool) -> tuple[str, list[tuple[str, int]], str]:
    """(status, cites, reason). status: ok, moved (line numbers updated), stale, or rejected (strict only).

    strict is for a new proposal: every cited line must hold the literal exactly where cited. A stored row is
    re-anchored for free when the literal moved within its file, and stale when it is gone."""
    bad = "rejected" if strict else "stale"
    cites, lit = list(ev["cites"]), ev["literal"]
    if frm == to or frm not in comps or to not in comps:
        return bad, cites, "both ends must be different Components on the Weave map"
    if len(cites) not in (1, 2):
        return bad, cites, "cite one line in each Component, or one line in the From Component"
    if len(lit) < MIN_LITERAL:
        return bad, cites, "name the shared literal, at least 3 characters, as (`literal`)"
    sides = [frm, to][: len(cites)]
    for (f, _), side in zip(cites, sides):
        if f not in comp_of:
            return bad, cites, f"`{f}` is not a file in the repo"
        if comp_of[f] != side:
            return bad, cites, f"`{f}` belongs to {comp_of[f]}, not {side}"
    if strict and len(cites) == 2 and not distinctive(lit):
        return bad, cites, (f"`{lit}` is too plain to tie two lines together; cite a route, setting, topic or type "
                            "name, or one line that names the target")
    if len(cites) == 1 and not points_to(lit, comps[to], owned.get(to, [])):
        return bad, cites, f"`{lit}` doesn't name {to}; cite a line in {to} too"
    out, moved = [], False
    for f, n in cites:
        lines = _lines(root, f)
        if lines is None:
            return bad, cites, f"`{f}` can't be read"
        if 1 <= n <= len(lines) and lit in lines[n - 1]:
            out.append((f, n))
            continue
        if strict:
            return "rejected", cites, f"`{f}:{n}` doesn't contain `{lit}`"
        hits = [i + 1 for i, line in enumerate(lines) if lit in line]
        if not hits:
            return "stale", cites, f"`{lit}` is no longer in `{f}`"
        out.append((f, min(hits, key=lambda i: (abs(i - n), i))))
        moved = True
    return ("moved" if moved else "ok"), out, ""


def distinctive(literal: str) -> bool:
    """A literal two lines can share by chance is a short plain word (`shop`, `orders`). A route, setting, topic,
    header or type name has punctuation, inner capitals, or length."""
    return bool(re.search(r"[^A-Za-z0-9]", literal) or re.search(r".[A-Z]", literal) or len(literal) >= 8)


COMMENT = re.compile(r"^\s*(#|//|/\*|\*|--|<!--)")


def weakness(root: Path, ev: dict) -> tuple[int, int]:
    """How weak a proposal's lines are, to choose among several for one link: test files, then comment lines."""
    import unravel
    tests = sum(unravel.is_test(f) for f, _ in ev["cites"])
    comments = 0
    for f, n in ev["cites"]:
        lines = _lines(root, f) or []
        comments += 1 <= n <= len(lines) and bool(COMMENT.match(lines[n - 1]))
    return tests, comments


def _tokens(line: str) -> list[str]:
    strs = [m.group(2).strip() for m in STR_LIT.finditer(line) if len(m.group(2).strip()) >= MIN_LITERAL]
    words = [w for w in WORD.findall(line) if w not in COMMON and w.lower() not in COMMON]
    return strs + words


def from_guide(guide: dict, comps: dict[str, dict], comp_of: dict[str, str], owned: dict[str, list[str]],
               root: Path, cite_re: re.Pattern) -> list[dict]:
    """Proposals from a Component guide's Talks to rows, at no cost: rows whose mechanism cites file:line."""
    out = []
    me = guide["name"]
    for row in guide.get("talks_to", []):
        other = row["component"].strip("`* ")
        if other not in comps or other == me or row["mechanism"].strip().startswith("<"):
            continue
        frm, to = (other, me) if row["direction"].strip().lower().startswith("in") else (me, other)
        cites = [(m.group(1), int(m.group(2))) for m in cite_re.finditer(row["mechanism"]) if m.group(2)]
        a = next(((f, n) for f, n in cites if comp_of.get(f) == frm), None)
        b = next(((f, n) for f, n in cites if comp_of.get(f) == to), None)
        if not a:
            continue
        la = (_lines(root, a[0]) or [""] * a[1])
        line_a = la[a[1] - 1] if 1 <= a[1] <= len(la) else ""
        lit = ""
        if b:
            lb = (_lines(root, b[0]) or [""] * b[1])
            line_b = lb[b[1] - 1] if 1 <= b[1] <= len(lb) else ""
            shared = [t for t in _tokens(line_a) if t in line_b]
            lit = max(shared, key=lambda t: (t in [m.group(2).strip() for m in STR_LIT.finditer(line_a)], len(t)), default="")
        if not lit:
            b = None
            names, stems = names_of(comps[to], owned.get(to, []))
            for n in names:
                m = re.search(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", line_a, re.I)
                if m:
                    lit = m.group(0)
                    break
            if not lit:
                lit = next((t for t in _tokens(line_a) if t.lower() in stems), "")
        if not lit:
            continue
        label = re.sub(r"\s+", " ", cite_re.sub("", row["mechanism"])).strip(" ,;:.()-")
        out.append({"from": frm, "to": to, "label": lenses._cut(label, 40),
                    "evidence": render([a] + ([b] if b else []), lit)})
    return out


def fingerprint(root: Path, files: list[str]) -> str:
    """Changes when any of a Component's source files changes (size or modification time; no reading)."""
    h = hashlib.sha1()
    for f in sorted(files):
        if PurePosixPath(f).suffix not in lenses.SOURCE_EXT:
            continue
        try:
            st = (root / f).stat()
        except OSError:
            continue
        h.update(f"{f}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16]


def estimate(root: Path, files: list[str]) -> int:
    """Tokens one Component adds to the pass: its source, capped, since the reader searches rather than reads all.

    Calibrated on one trial: a fast-tier agent used 94k tokens,
    about 39k past its fixed overhead, so roughly one token per 10 bytes of source."""
    size = 0
    for f in files:
        if PurePosixPath(f).suffix in lenses.SOURCE_EXT:
            try:
                size += (root / f).stat().st_size
            except OSError:
                pass
    return 2_000 + min(size // 10, 12_000)
