# A trial script clears everything in its own workspace

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/15

**Evidence:** `tests/trials/common.py`

A trial script empties the folder it made before leftovers.py removes it, so work that a trial left uncommitted or unmerged inside goes too. Folders that weave makes in other ways keep that protection.
