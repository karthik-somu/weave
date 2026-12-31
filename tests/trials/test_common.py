"""The base of the trial scripts. Run: python3 -m unittest discover -s tests/trials -p "test_common.py" """
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import quick  # noqa: E402,F401  (an empty home for this process: nothing here touches that of whoever runs the tests)

import computers  # noqa: E402


def call(main, *args, **kw) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = main(list(args), **kw)
    return code, out.getvalue()


class TrialTests(unittest.TestCase):
    def test_without_the_private_file(self):
        code, said = call(computers.main, "made-up-box")
        self.assertNotEqual(code, 0)
        self.assertIn(str(Path.home() / ".weave" / "trials.toml"), said)
        self.assertIn("[computers.made-up-linux]", said)
        self.assertIn('wsl = "Ubuntu"', said)


if __name__ == "__main__":
    unittest.main()
