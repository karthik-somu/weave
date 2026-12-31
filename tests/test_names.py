"""The plain name of every command (names.py). Run: python3 -m unittest discover -s tests -p "test_names.py" """
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import quick
from quick import RUN_LOOM
from test_loom import LOOM, L, LoomTestCase

import names as N  # noqa: E402  (test_loom put the scripts folder on sys.path)

V033 = json.loads((Path(__file__).resolve().parent / "v033-commands.json").read_text(encoding="utf-8"))["commands"]
SPEC = {c["command"]: c for c in V033}
OLD_ROWS = [r for r in N.TABLE if r.old]


class TableTests(unittest.TestCase):
    def test_every_v033_command_has_a_new_name(self):
        olds = [r.old.split() for r in OLD_ROWS]
        missing = []
        for c in V033:
            mine = [o for o in olds if o[0] == c["command"]]
            if not any(all(x in ("*", *(w for p in c["words"] for w in p.get("choices", []))) or x.startswith("--") for x in o[1:]) for o in mine):
                missing.append(c["command"])
            for p in [p for p in c["words"] if "choices" in p]:
                missing += [f"{c['command']} {v}" for v in p["choices"] if not any(v in o for o in mine)]
            for opt in c["options"]:
                has = [o for o in mine if opt["name"] in o]
                left = [v for v in opt.get("choices", []) if not any(o[-1] == opt["name"] or v == o[o.index(opt["name"]) + 1] for o in has)]
                if not has or left:
                    missing.append(f"{c['command']} {opt['name']} {' '.join(left)}")
        self.assertEqual(missing, [])

    def test_the_table_names_nothing_that_is_not_there(self):
        for r in OLD_ROWS:
            cmd, *rest = r.old.split()
            opts = {o["name"]: o for o in SPEC[cmd]["options"]}
            words = {v for p in SPEC[cmd]["words"] for v in p.get("choices", [])} | {"*"} | {v for o in opts.values() for v in o.get("choices", [])}
            self.assertEqual([x for x in rest if x not in opts and x not in words], [], r)
            self.assertTrue(r.help, r)

    def test_only_what_weaves_own_scripts_call_has_no_new_name(self):
        self.assertEqual({r.old for r in N.TABLE if r.layer == N.SCRIPTS}, {"treadle --step", "treadle --root", "heddle --step"})
        self.assertEqual([r for r in N.TABLE if not r.words and r.layer != N.SCRIPTS], [])

    def test_no_new_words_stand_for_two_things(self):
        words = [r.words for r in N.TABLE if r.words]
        self.assertEqual(sorted({w for w in words if words.count(w) > 1}), [])


def value(d: dict) -> list[str]:
    """What a person might type for an option or a word: nothing for a switch."""
    if d["values"] == 0:
        return []
    return [d["choices"][-1] if "choices" in d else "3" if "type" in d else f"some {d['name'].strip('-')}"]


def typed(row) -> tuple[list[str], list[str]]:
    """The same call in new words and in old ones, with something for each word that has to follow."""
    cmd, *fixed = (row.old.rpartition(" ")[0] if row.option else row.old).split()
    spec = SPEC[cmd]
    opts = {o["name"]: o for o in spec["options"]}
    words = [x for p in spec["words"] if p["values"] != "?" and p["values"] != "*" and not any(c in fixed for c in p.get("choices", [])) for x in value(p)]
    last = value(opts[fixed[-1]]) if fixed and fixed[-1] in opts else []
    new = row.words.split()
    tail = [x for o in spec["options"] if o.get("required") and not row.old.endswith(o["name"]) for x in (o["name"], *value(o))]
    if row.option:
        o = row.old.split()[-1]
        tail += [o, *value(opts[o])]
    if "*" in fixed:            # the first word that is typed is the Ticket or task
        what = words or ["T1"]
        return [*new, *what, *last, *tail], [cmd, *what, fixed[-1], *last, *tail]
    extra = [*last, *words]
    if row.option:
        new, tail_new = new[:-1], [*tail[:-1 - len(value(opts[o]))], new[-1], *value(opts[o])]
        return [*new, *extra, *tail_new], [cmd, *fixed, *extra, *tail]
    return [*new, *extra, *tail], [cmd, *fixed, *extra, *tail]


class CallTests(unittest.TestCase):
    def parsed(self, argv: list[str]) -> dict:
        return vars(L.build_parser().parse_args(argv))

    def test_both_names_reach_the_same_call(self):
        for r in OLD_ROWS:
            if r.layer == N.SCRIPTS:
                continue
            new, old = typed(r)
            with self.subTest(new=new, old=old):
                self.assertEqual(self.parsed(N.read(new).argv), self.parsed(old))
                self.assertEqual(N.read(old).argv, old)            # an old name goes on as it was typed

    def test_examples_from_the_plan(self):
        for new, old in (("status", "pattern"), ("status usage", "skein"), ("pause", "tie"), ("resume", "rethread --resume"), ("tasks T1 --json", "creel T1 --json"),
                         ("review plan auth --approve", "thread auth --approve"), ("review accept auth/01", "inspect auth/01 --human pass"),
                         ("review reject auth/01 --note f --undo", "inspect auth/01 --human fail --note f --undo"),
                         ("review answer auth/01 -", "snag auth/01 --answer -"), ("autorun week auth --until 07:00 --yes", "treadle --start week auth --until 07:00 --yes"),
                         ("autorun stop", "treadle --stop"), ("copies lend auth.2 --to mini", "lend auth.2 --to mini"), ("copies undo", "spool --undo-rejoin"),
                         ("computers mini --go", "frame mini --go"), ("computers this", "heddle"), ("settings secrets on --yes", "selvage --on --yes"),
                         ("settings detail high", "warp --token-mode high"), ("settings merging off", "bind --base-merge off"), ("settings repos add web=site", "warp --repo web=site"),
                         ("dispatch --no-launch --ready", "shuttle --no-launch --frontier"), ("claim auth/01 --alive", "pick auth/01 --beat"), ("merge auth/01", "bind auth/01"),
                         ("update --remove --go", "uninstall --go"), ("help --open modes", "welcome modes"), ("unravel impact Core", "unravel impact Core")):
            with self.subTest(new):
                self.assertEqual(self.parsed(N.read(new.split()).argv), self.parsed(old.split()))

    def test_what_a_person_wrote_is_left_alone(self):
        self.assertEqual(N.read(["tasks", "add", "--ready"]).argv, ["creel", "--add", "--ready"])
        self.assertEqual(N.read(["share-fact", "review accept", "is new"]).argv, ["ply", "review accept", "is new"])


if __name__ == "__main__":
    unittest.main()
