"""v0.34, section 5: nothing old is left in what a person reads, in any module, and each thing has one word."""
from __future__ import annotations

import ast
import functools
import re
import unittest
from pathlib import Path

import quick  # noqa: F401  first: it decides where compiled files go
import test_spool
from test_treadle import QueueCase
from test_treadle import KEYS, OLD_WORDS, printed

import allowance
import loom as L
import names
import status
import tapestry

# Every module in skills/weave/scripts: read from the folder, so that a new one is checked from its first day.
MODULES = sorted(p.stem for p in Path(names.__file__).parent.glob("*.py"))

# (module, part of the text): why it may still name an old command
MAY_NAME = {
    ("areas", "`loom mend` writes this file."): "the head of a generated CHANGELOG.md, compared byte for byte, also by older versions",
    ("loom", "loom {}"): "the Ticket's `Planned with` field, which older versions read",
    ("unattended", "loom {}"): "the same field",
    ("names", "loom {} {}"): "`weave help --all` lists what only weave's own scripts call, which has no new name",
}
# (module, words of a command that is put together): why they are not a command of weave's table
MAY_BUILD = {
    ("harness", ("thread", "list", "--json")): "T3 Code's own `t3 thread list`",
    ("harness", ("thread", "show", "--json")): "T3 Code's own `t3 thread show`",
    ("harness", ("host", "list", "--json")): "Orca's own `orca host list`",
    ("shown", ("watch",)): "the choices of shown.py's own command line, which only weave starts",
    ("treadle", ("treadle", "--step", "--root")): "what the timer runs; names.py gives it no new name, since only weave's own scripts use it",
    ("helper", ("heddle", "--step")): "the same for the Helper's timer",
    ("loom", ("warp",)): "weave starts it itself, and nobody reads it",
    ("loom", ("adopt",)): "the same",
    ("spool_far", ("spool", "--set-up")): "the same",
    ("spool_far", ("treadle", "--")): "the same, in a Test copy, whose weave has this same version (switch.same_weave)",
    ("spool_far", ("treadle", "--yes", "--")): "the same, after the user's yes",
    ("settings", ("guard",)): "run inside weave for what it shows; nobody reads the command",
    ("settings", ("limits",)): "the same",
    ("settings", ("selvage",)): "the same",
    ("settings", ("host",)): "the same",
    ("settings", ("treadle", "--rule", "builds=1")): "read by loom's own parser, to ask its checks; never run or shown",
    ("spool_far", ("copy",)): "errand.py's own command line, which only weave starts",
}
# (module, part of the text): why it may still say an old word. Only that part is excused, not the text round it.
CONFIG = "a key or a table of config.toml"
BRIEF = "a line of a brief, which an agent reads"
MAY_SAY = {
    ("areas", "(not in this repo or hub)"): "a line of a generated INDEX.md, compared byte for byte, also by older versions",
    ("draft", "  hub  (this folder)"): "the repo's identifier in a group of repos, as a Ticket's `Repo` field writes it",
    ("draft", " (hub)"): "the same identifier in the drawing",
    ("harness", "usage: harness.py herdr-launch"): "a script's file name",
    ("loom", 'hosts = ["'): CONFIG,
    ("loom", "[harness."): CONFIG,
    ("loom", "harnesses = "): CONFIG,
    ("loom", ".harness.<name>]"): CONFIG,
    ("loom", "[harness.*]"): CONFIG,
    ("loom", "\\s*harness\\s*="): "matches an old config.toml key",
    ("loom", "harness.{}"): CONFIG,
    ("loom", "{harness}"): "a hole in the config template",
    ("loom", "old top-level `harness`"): "names the old config.toml key that was moved",
    ("loom", "top-level `harness`"): "a comment in config.toml naming that key",
    ("loom", "old `harness` and [models.*]"): "names the old config.toml key",
    ("loom", 'ssh = "user@host"'): "an SSH address",
    ("loom", "brief/hub"): "a folder's name",
    ("loom", "**Harness:**"): "a field of the Ticket file",
    ("loom", "(the hub's own files, at "): BRIEF,
    ("loom", "- Repo: hub"): BRIEF,
    ("loom", "Weave state stays in the hub"): BRIEF,
    ("loom", "- Harness: "): BRIEF,
    ("loom", "if your Harness doesn't show"): BRIEF,
    ("loom", "files of the Hub, which isn't on this computer"): BRIEF,
    ("loom", "- Hub files your Ticket names:"): BRIEF,
    ("learn_show", "harness.{}.models"): CONFIG,
    ("leads", "as hub/CODE"): "what a person types: the identifier of the group's own place",
    ("hubs", 'settings = "hub"'): CONFIG,
    ("runtime", "both publish host port "): "a network port of Docker's host",
    ("status", "Host ports"): "the same",
    ("tapestry", "Host ports"): "the same",
    ("tapestry", "HOST"): "a name in the page's script",
    ("tapestry", ".harness"): "a field of the record that the page's script reads",
    ("spool", "host key verification failed"): "what ssh prints, which weave looks for",
    ("spool", "host key yet"): "ssh's own name for it",
    ("unattended", r"^Parked \("): "the Ticket's `Snag` field, which older versions read",
    ("unattended", "Parked ({}): {} (was {})"): "writes that field",
    ("unattended", "parked: {}"): "the reason of the event that news.py reads",
    ("welcome", "harness-{}"): "an anchor of the Start here page, which its texts link to",
    ("welcome", "#start:harness-{}"): "the same anchor",
    ("welcome", "{#harness-{}}"): "the same anchor",
    ("welcome", "<!-- harness:"): "a mark in reference/welcome that is filled in",
    ("welcome", "`[run] hosts`"): CONFIG,
}
ONLY_OLD = names.OLD - {"help", "update", "unravel"}          # these three are new names too
OLD = "|".join(map(re.escape, sorted(ONLY_OLD)))
RENAMED = "|".join(sorted({r.old.split()[0] for r in names.TABLE if r.old and r.words and r.old.split()[0] != r.words.split()[0]}))
OLD_COMMAND = re.compile(rf"\bloom(?:\.py)? +(?:(?:{OLD})\b(?!\.py)|\{{\}})|\bweave +(?:{RENAMED})\b(?=[^a-z]*(?:`|--|$))|\{{\}} +(?:{RENAMED})\b(?!\{{)")
QUOTED = re.compile(r"(?:`|→ *|&& *|\brun +)weave +([a-z][a-z-]*(?: +[a-z][a-z-]*){0,2})")

# the seven words of section 5 of docs/proposals/v0-34.md, each with what stands beside it
WORDS = {
    "agent": "the AI that does the work, such as Claude Code, Codex or Antigravity",
    "app": "the window you see agents work in, such as T3 Code, Orca or herdr",
    "group of repos": "one folder over several git repos that belong together",
    "autorun": "weave works through approved work with nobody there",
    "waiting for your review": "merged into the Feature branch already, and you can still reject it",
    "waiting for your answer": "stopped at a question only you can answer; the rest goes on",
    "plan limit": "what is left of your subscription until it resets",
}


def texts(module: str):
    for line, text in printed(module):
        if not (module == "loom" and text == L.HELP):     # never printed: v0.33's list of commands, which other tests read
            yield line, text


@functools.cache
def tree(module: str) -> ast.Module:
    return ast.parse((Path(names.__file__).parent / f"{module}.py").read_text(encoding="utf-8"))


def called(n: ast.Call) -> str:
    return getattr(n.func, "id", getattr(n.func, "attr", ""))


@functools.cache
def builders() -> dict[str, tuple[str, ...]]:
    """Each function that hands its own `*args` on as the words of a command, such as `loom_line`, with the words it puts before them.
    They are found, not listed, so that a new one is read too."""
    found = {"loom": ()}                     # system.loom, which most of them end in
    functions = []
    for module in MODULES:
        for n in ast.walk(tree(module)):
            if isinstance(n, ast.FunctionDef) and n.args.vararg:
                functions.append((n.name, n))
            elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Lambda) and n.value.args.vararg:
                functions.append((ast.unparse(n.targets[0]), n.value))
    before = None
    while before != len(found):              # one may call another
        before = len(found)
        for name, f in functions:
            for c in (c for c in ast.walk(f) if isinstance(c, ast.Call)):
                if called(c) in found:
                    parts, first = c.args, found[called(c)]
                elif called(c) == "join" and c.args and isinstance(c.args[0], ast.List):
                    parts, first = c.args[0].elts, ()
                else:
                    continue
                if any(isinstance(p, ast.Starred) and ast.unparse(p.value) == f.args.vararg.arg for p in parts):
                    found.setdefault(name, (*first, *(p.value for p in parts if isinstance(p, ast.Constant))))
    return found


def built(module: str):
    """(line, words) for each command that a module puts together: by a function of `builders`, or as a list that starts loom.py."""
    yield from test_spool.built(module)
    for n in ast.walk(tree(module)):
        if isinstance(n, ast.Call) and called(n) in builders() and called(n) not in test_spool.COMMANDS:
            first, parts = builders()[called(n)], n.args
        elif isinstance(n, ast.List) and len(n.elts) > 2 and ast.unparse(n.elts[0]) == "sys.executable" and re.search(r"LOOM_PATH|script|weave", ast.unparse(n.elts[1])):
            first, parts = (), n.elts[2:]
        else:
            continue
        for words in test_spool.typed(parts):
            if words:
                yield n.lineno, [*first, *words]


class WordsTests(unittest.TestCase):
    def test_no_old_word_is_left(self):
        commands = {r.words for r in names.rows() if r.words and not r.option and r.layer != names.CHAT} | {"unravel"}
        firsts = {c.split()[0] for c in commands}
        bad, used = [], set()
        exists = test_spool.PlainWordsTests()._exists

        def excused(table, module, text):
            found = [k for k in table if k[0] == module and k[1] in text]
            used.update(found)
            for _, part in sorted(found, key=lambda k: -len(k[1])):
                text = text.replace(part, " ")
            return text

        for module in MODULES:
            for line, text in texts(module):
                rest = excused(MAY_NAME, module, text)
                found = [m[0] for m in OLD_COMMAND.finditer(rest)]
                for m in QUOTED.finditer(rest):          # a command in quotes is one of the table
                    words = m[1].split()
                    if not any(" ".join(words[:n]) in commands for n in (1, 2, 3)) and (words[0] in firsts | names.OLD or m[0].startswith("`")):
                        found.append(f"weave {m[1]}")
                if text not in KEYS and not re.fullmatch(r"[a-z0-9_.-]+", text):          # a name inside the code
                    found += [m[0] for m in OLD_WORDS.finditer(excused(MAY_SAY, module, text))]
                bad += [f"{module}.py:{line} {x!r} in {text[:160]!r}" for x in found]
            for line, words in built(module):
                if words[0].startswith("weave "):        # written out whole, so it was read above
                    continue
                if (module, tuple(words)) in MAY_BUILD:
                    used.add((module, tuple(words)))
                elif words[0] in ONLY_OLD or not exists(words):
                    bad.append(f"{module}.py:{line} builds {' '.join(words)!r}")
        self.assertEqual(bad, [], "\n" + "\n".join(bad))
        self.assertEqual({*MAY_NAME, *MAY_SAY, *MAY_BUILD} - used, set(), "an exception that nothing needs any more")


    def test_every_function_that_builds_a_command_is_read(self):
        self.assertLessEqual({*test_spool.COMMANDS, "loom_line", "for_you"}, set(builders()))
        self.assertEqual(builders()["for_you"], ("tasks",))
        self.assertIn(["update", "--remove", "--go"], [words for _, words in built("install")])


class OneWordTests(QueueCase):
    def test_one_word_one_meaning(self):
        self.plan("Login form", "Session cookie", risk="high")
        self.does(**{"auth/02 implementer": ["denied"]})
        self.start()
        summary = self.steps() + self.loom("treadle", "--stop") + self.loom("treadle")
        said = {"help": self.loom("help") + self.loom("help", "--all"), "summary": summary,
                "STATUS.md": (self.repo / ".orchestrator/STATUS.md").read_text(encoding="utf-8")}

        # one table of the seven words: STATUS.md's and an autorun's say the same as section 5 of the proposal
        self.assertEqual({word: meaning for word, _, meaning in status.PLAIN_WORDS}, WORDS)
        self.assertEqual(allowance.PLAIN, WORDS)
        for name, text in said.items():
            self.assertEqual([m[0] for m in OLD_WORDS.finditer(text)], [], f"{name}:\n{text}")
            self.assertIn("autorun", text, name)
            self.assertIn(WORDS["autorun"], text, name)
        for word in ("agent", "app", "group of repos", "plan limit"):
            self.assertIn(word, said["help"])
        for word in ("waiting for your review", "waiting for your answer"):
            self.assertIn(f"{word}: {WORDS[word]}", said["STATUS.md"])
            self.assertIn(word, said["STATUS.md"].split("## Task list")[1])
        self.assertIn("waiting for your answer (permission): Bash", said["STATUS.md"].split("## Blockers and decisions")[1])
        t = self.state("auth/02")                    # the page shows `said`, and reads no field itself
        self.assertRegex(t["snag"], r"^Parked \(permission\): Bash.* \(was [A-Z_]+\)$")
        self.assertRegex(t["said"], r"^waiting for your answer \(permission\): Bash((?! \(was ).)*$")
        self.assertNotIn("said", self.state("auth/01"))
        self.assertIn("esc(t.said", tapestry.PAGE)
        self.assertNotIn("Parked", tapestry.PAGE + Path(status.__file__).read_text(encoding="utf-8"))
        self.assertIn("Waiting for your review (the most blocking first):", summary)

if __name__ == "__main__":
    unittest.main()
