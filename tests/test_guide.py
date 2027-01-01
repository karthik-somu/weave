"""v0.34, section 5: a short guide, one text that the README and the Start here page both show."""
from __future__ import annotations

import html
import re
import shlex
import unittest
from pathlib import Path

import quick  # noqa: F401  first: it decides where compiled files go

import names
import welcome as W

ROOT = Path(__file__).resolve().parent.parent
GUIDE = W.DIR / "guide.md"
README = ROOT / "README.md"
EXAMPLES = ("Understand a project you were handed", "Add something", "Fix a bug", "Let it work while you sleep",
            "Use up the week's plan limit", "Come back after a break", "Test on another computer", "Keep secrets from agents")
# weave's own words, each of which the guide explains where it uses it
WEAVE_WORDS = ("plan limit", "autorun", "Feature", "agent", "Test copy", "pull request", "plan")
SPANS = re.compile(r"`([^`]+)`")


def guide() -> str:
    return GUIDE.read_text(encoding="utf-8")


def page() -> str:
    return W.sections("claude-code", W.facts("claude-code", ["claude-code"], [], "low", "file:///README.md", []))


class GuideTests(unittest.TestCase):
    def test_one_screen_and_eight_examples(self):
        text = guide()
        self.assertLessEqual(len(text.splitlines()), 60)
        lines = text.splitlines()
        for name in EXAMPLES:
            at = [i for i, x in enumerate(lines) if x.startswith(f"- **{name}:**")]
            self.assertEqual(len(at), 1, name)
            told = lines[at[0] + 1]
            self.assertTrue(told.startswith("  - You see "), f"{name}: what the user sees")
            self.assertIn("You decide", told, name)

    def test_weave_words_are_explained(self):
        text = guide()
        for word in WEAVE_WORDS:
            self.assertRegex(text, rf"(?m)^- \*\*{word}\*\*: ", word)

    def test_one_source(self):
        text = guide()
        readme = README.read_text(encoding="utf-8")
        self.assertEqual(readme.count(text), 1, "README holds the guide as it is in reference/welcome/guide.md")
        self.assertIn(W.to_html(text), page())

    def test_commands_exist(self):
        found = [s for s in SPANS.findall(guide()) if s.startswith(("/", "weave ", "loom "))]
        self.assertTrue(found)
        for span in found:
            first, _, rest = span.partition(" ")
            if first.startswith(("/", "$")):
                skill = first[1:].removeprefix("skill:")
                f = ROOT / "skills" / skill / "SKILL.md"
                self.assertTrue(f.exists(), span)
                if first == "/weave-autorun" and rest:
                    self.assertIn(rest, re.search(r'argument-hint: "\[(.*)\]"', f.read_text(encoding="utf-8"))[1].split(" | "), span)
            else:
                call = names.read(shlex.split(rest))
                self.assertEqual((call.code, call.say), (0, ""), span)

    def test_readme_uses_new_names(self):
        text = README.read_text(encoding="utf-8")
        start = text.index("## Old names")
        text = text[:start] + text[text.index("\n## ", start + 3):]
        old = names.OLD - {"help", "update", "unravel"}
        bad = [m[0] for m in re.finditer(r"\bloom(?:\.py)? +([a-z-]+)(?: +--step)?", text) if m[1] in old and not m[0].endswith("--step")]
        renamed = {r.old.split()[0] for r in names.TABLE if r.old and r.words and r.old.split()[0] != r.words.split()[0]}
        bad += [m[0] for m in re.finditer(r"`weave ([a-z-]+)[^`]*`", text) if m[1] in renamed]
        bad += [m[0] for m in re.finditer(r"/weave-status\b", text)]
        # the old words, outside what is a name in a file: a config key, a Ticket's field, a folder
        prose = re.sub(r"`[^`]*`|\]\([^)]*\)|(?s:```.*?```)", " ", text)
        bad += [m[0] for m in re.finditer(r"\b(Harness(es)?|Hosts?(?! ports?)|Hub|Unattended|Provisional|Parked|Parks|Allowance)\b", prose)]
        self.assertEqual(bad, [])

    def test_install_comes_first(self):
        heads = re.findall(r"(?m)^## (.*)$", README.read_text(encoding="utf-8"))
        self.assertEqual(heads[:2], ["Install", html.unescape(guide().splitlines()[0].removeprefix("## "))])
        before = README.read_text(encoding="utf-8").split("## Install")[0].strip()
        self.assertEqual(before, "# weave")


if __name__ == "__main__":
    unittest.main()
