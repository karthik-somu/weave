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


if __name__ == "__main__":
    unittest.main()
