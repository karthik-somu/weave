# The test runner tells what a run left by what that run made, never by name or age

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/14

**Evidence:** `tests/parallel.py`

Each test has its own folder for temporary files inside the run's folder, and processes carry the run's name in their environment, group or folder. Temporary files that a Python process makes elsewhere are noted as they are made. A failed test's files are copied aside until it passes.
