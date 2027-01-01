"""v0.34, section 5: what the chat skills and their references tell an agent. Run: python3 -m unittest discover -s tests -p "test_skills.py" """
from __future__ import annotations

import re
import unittest
from pathlib import Path

import quick  # noqa: F401  first: it decides where compiled files go
from test_loom import L  # noqa: E402,F401  puts the scripts folder on sys.path

import names as N  # noqa: E402

SKILLS = Path(__file__).resolve().parent.parent / "skills"
FILES = sorted([*SKILLS.glob("*/SKILL.md"), *SKILLS.glob("*/reference/*.md")])


def text(name: str) -> str:
    return (SKILLS / name).read_text(encoding="utf-8")


def spans(body: str) -> list[str]:
    """What is set as code: the lines of each fenced block, and the words between single backticks elsewhere."""
    fence = r"(?ms)^ *(`{3,})[a-z]*\n(.*?)^ *\1"
    blocks = [x.strip() for _, b in re.findall(fence, body) for x in b.splitlines()]
    found = re.findall(r"`([^`\n]+)`", re.sub(fence, "", body)) + blocks
    return [y.strip() for x in found for y in re.split(r"; (?=weave |loom )| && ", x)]


NOT_COMMANDS = {"host"}          # a value of the map's `Is` column


def wrong(span: str, rows: list) -> str:
    """Why `span` is a command that isn't there under its new name, or ""."""
    first, *rest = span.split() or [""]
    if "·" in rest:          # a line that weave prints, such as `areas ·`
        return ""
    chat = {r.words.split()[0] for r in rows if r.layer == N.CHAT}
    if re.match(r"/(weave|unravel)", first):
        return "" if first in chat else "no such command in the chat"
    commands = [r for r in rows if r.words and r.layer != N.CHAT and not r.option]
    if first not in ("weave", "loom"):
        old = N.OLD - {r.words.split()[0] for r in commands}
        return "an old name" if first in old - NOT_COMMANDS else ""
    if not rest or rest == ["help", "--all"]:          # names.py answers this one without a row
        return ""
    if rest[0].endswith(":"):          # a line that weave prints, such as `weave map: stale`
        return ""
    row = max((r for r in commands if rest[:len(r.words.split())] == r.words.split()), key=lambda r: len(r.words.split()), default=None)
    if not row:
        return "no such command"
    after = rest[len(row.words.split()):]
    if after and re.fullmatch(r"[a-z][a-z-]*", after[0]) and not N.takes_a_word(row) and row.words != "settings":
        return f"`{row.words}` takes no word"
    of = {row.words} | ({"unravel glance"} if rest[0] == "unravel" else set())          # the table lists `--level` once for all of them
    options = {r.words.rpartition(" ")[2] for r in rows if r.option and r.words.rpartition(" ")[0] in of}
    options |= set(re.findall(r"--[a-z-]+", row.args))
    return next((f"`{row.words}` has no {x}" for x in after if x.startswith("--") and x.strip("[],.") not in options), "")


class SkillTests(unittest.TestCase):
    def test_commands_exist(self):
        rows = N.rows()
        bad = [f"{f.relative_to(SKILLS)}: `{s}`: {why}" for f in FILES for s in spans(f.read_text(encoding="utf-8")) if (why := wrong(s, rows))]
        self.assertEqual(bad, [], "\n" + "\n".join(bad))

    def test_each_skill_says_that_loom_works_as_well(self):
        for name in ("weave", "weave-run", "weave-move", "weave-pause", "unravel"):
            with self.subTest(name):
                self.assertEqual(len(re.findall(r"`loom[^`]*` works as well", text(f"{name}/SKILL.md"))), 1)


if __name__ == "__main__":
    unittest.main()
