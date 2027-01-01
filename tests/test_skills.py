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

    def test_the_backup_is_told_where_settings_and_copies_are(self):
        readme, start = (SKILLS.parent / "README.md").read_text(encoding="utf-8"), text("weave/reference/welcome/weave.md")
        for where, body, commands in (("weave-settings", text("weave-settings/SKILL.md"), ("weave settings backup", "weave settings backup add")),
                                      ("copies.md", text("weave/reference/copies.md"), ("weave copies restore",)),
                                      ("README", readme, ("weave settings backup", "weave settings backup add", "weave copies restore")),
                                      ("Start here", start, ("weave settings backup", "weave copies restore"))):
            for command in commands:
                with self.subTest(where, command=command):
                    self.assertRegex(body, rf"`{command}[ `]")

    def test_plain_requests(self):
        skill = text("weave/SKILL.md")
        for request, command in (("what's left on my plan?", "weave status usage"), ("work on this tonight", "weave autorun now"),
                                 ("hide my secrets", "weave settings secrets on")):
            with self.subTest(request):          # the command follows its request, before the next one is quoted
                self.assertRegex(skill, f'"{re.escape(request)}"[^"]*`{command}`')

    def test_formats_stay(self):
        """What loom.py reads of a Ticket and of the notes. The names are written out here, so that a new word can't slip into one."""
        ticket = text("weave/reference/ticket-format.md")
        for name in ("What to build", "Blocked by", "Status", "State", "Attempts", "Provisional", "Rejected", "Fixes", "Last try", "Type", "Owns",
                     "Size", "Risk", "Tier", "Verify", "Source", "Area", "Repo", "Harness", "Needs", "Hold", "Pictures", "Machine", "Migrates",
                     "Change", "Proof", "Reference", "Formal", "Journey", "Journey owns", "Sign-off"):
            with self.subTest(name):
                self.assertRegex(ticket, rf"\*\*{re.escape(name)}:?\*\*")
        self.assertIn("## Test contract", ticket)
        notes = {"implementer": ("## Summary", "## Acceptance criteria → evidence", "## Commands run", "## Decisions", "## Untested behaviour",
                                 "## Known issues / follow-ups", "## Done", "## Now", "## Next", "## Problems", "```decisions"),
                 "reviewer": ("VERDICT: pass", "VERDICT: fail"),
                 "breaking": ("## Findings", "## Tried to break it", "## Broken", "## Outside this Ticket", "Criterion:", "File:", "Run:", "Steps:"),
                 "prover": ("PROOF: pass", "PROOF: fail"),
                 "unattended": ("## Defaults taken", "QUESTION:", "SCOPE:", "PERMISSION:"),
                 "move": ("## Open questions", "## Choices not recorded yet", "## Next step"),
                 "changes": ("## What it does now",)}
        for file, marks in notes.items():
            for mark in marks:
                with self.subTest(file=file, mark=mark):
                    self.assertIn(mark, text(f"weave/reference/{file}.md"))


if __name__ == "__main__":
    unittest.main()
