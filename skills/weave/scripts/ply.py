"""ply: the short files loom names in briefs, `SHARED.md` and `SPECIALTY.md` (ADR-0034), as text in and text out.

`SHARED.md` has two owners. The part between the two markers is loom's: one line per fact, with who wrote it. Everything
else is the user's, and comes back byte for byte."""
from __future__ import annotations

import re
from pathlib import Path

SHARED, SPECIALTY = "SHARED.md", "SPECIALTY.md"
SHARED_MAX, SPECIALTY_MAX, FACT_MAX = 100, 60, 300   # lines, lines, characters
BEGIN, END = "<!-- weave:facts -->", "<!-- /weave:facts -->"
NEW = f"""# Shared facts

Every worker in every repo of this group of repos reads this file. At most {SHARED_MAX} lines.

## Yours

(Write common facts and the paths of shared material here: branding, research, figures, preferences. loom never changes this part.)
"""


class PlyError(Exception):
    pass


def lines(text: str) -> int:
    return len(text.splitlines())


def facts(text: str) -> list[str]:
    """loom's own lines, without who wrote them."""
    if BEGIN not in text:
        return []
    part = text.split(BEGIN, 1)[1].split(END, 1)[0]
    return [re.sub(r" \([^()]*, \d{4}-\d\d-\d\d\)$", "", x[2:].rstrip()) for x in part.splitlines() if x.startswith("- ")]


def add(text: str | None, fact: str, by: str, day: str) -> str:
    """`text` (None: no file yet) with one more fact in loom's part. Raises PlyError, changing nothing, when it can't."""
    fact = fact.strip()
    if not fact:
        raise PlyError("no fact given")
    if len(fact.splitlines()) > 1:
        raise PlyError("one fact is one line")
    if len(fact) > FACT_MAX:
        raise PlyError(f"that is {len(fact)} characters, and a fact has at most {FACT_MAX}: every worker reads it. "
                       "Put the detail in a file and add its path")
    if "<!--" in fact or "-->" in fact:
        raise PlyError("a fact can't hold an HTML comment")
    old = NEW if text is None else text
    if (old.count(BEGIN), old.count(END)) not in ((0, 0), (1, 1)) or old.find(BEGIN) > old.find(END):
        raise PlyError(f"its `{BEGIN}` and `{END}` lines are damaged, so loom can't tell its part from yours; "
                       "put both back, or remove both")
    if " ".join(fact.split()).lower() in {" ".join(x.split()).lower() for x in facts(old)}:
        raise PlyError("that fact is already there")
    nl = "\r\n" if "\r\n" in old else "\n"
    line = f"- {fact} ({by}, {day}){nl}"
    if BEGIN in old:
        i = old.index(END)
        new = old[:i] + line + old[i:]
    else:
        gap = "" if not old or old.endswith(nl * 2) else nl if old.endswith("\n") else nl * 2
        new = f"{old}{gap}## Facts from weave{nl}{nl}{BEGIN}{nl}{line}{END}{nl}"
    if lines(new) > SHARED_MAX:
        raise PlyError(f"it is full ({lines(old)} of {SHARED_MAX} lines). Suggest to the user which lines to cut; "
                       "they decide, and either of you can add this fact once there is room")
    return new


def nearest(root: Path, folders: list[str]) -> list[Path]:
    """The `SPECIALTY.md` that applies to each folder (relative to the repo `root`): its own, else the next one up."""
    out: list[Path] = []
    for f in folders:
        at = root / f
        while True:
            p = at / SPECIALTY
            if p.is_file():
                if p not in out:
                    out.append(p)
                break
            if at == root or root not in at.parents:
                break
            at = at.parent
    return out
