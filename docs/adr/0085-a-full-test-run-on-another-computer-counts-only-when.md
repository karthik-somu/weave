# A full test run on another computer counts only when weave itself received a pass of the same tree and parents

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/27

**Evidence:** `skills/weave/scripts/far_tests.py`

Weave takes the result from a signed answer of a paired computer, or over its own ssh call to a Test copy's computer. A failure, a stopped run, unknown skipped tests or no answer never decides: the tests then run on the main computer.
