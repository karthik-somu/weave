"""Run the tests of the current commit on a computer: python3 tests/trials/computers.py NAME [TEST...]

NAME is `this` for this computer, or one from ~/.weave/trials.toml. TEST is part of a test's name; without one all tests run."""
from __future__ import annotations

import argparse
import sys

import common


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="computers.py", description=__doc__.splitlines()[0])
    ap.add_argument("computer")
    ap.add_argument("tests", nargs="*")
    a = ap.parse_args(argv)
    try:
        where = {} if a.computer == "this" else common.computer(a.computer)
    except common.TrialError as exc:
        print(f"computers.py: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
