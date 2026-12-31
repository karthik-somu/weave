"""Run loom as `python3 loom.py` does, but imported, so Python reuses its compiled copy (loom.py is long: compiling it
takes longer than most commands). Tests that need the script itself still start LOOM."""
import os
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parent.parent / "skills" / "weave" / "scripts")
import loom  # noqa: E402

if os.environ.get("TEST_TERMINAL"):       # on Windows, where a test can't give loom a terminal
    loom.spool.terminal = lambda: True
if os.environ.get("TEST_PERSON"):         # the coding agent that runs these tests isn't above the command they try as the user
    loom.hubs.harness_pid = lambda: None
if os.environ.get("TEST_BEFORE_V32"):     # as v0.31 was: two Features of one repo under way at the same time
    loom.CH.Turn.why_not = lambda *_: ""
if os.environ.get("TEST_BEFORE_V33"):     # as v0.32 was: a copy the user unlocked after a Move accepted work like any other
    loom.copies.test_copy = lambda *_: None
    loom.copies.unsure = lambda *_: False
sys.exit(loom.main())
