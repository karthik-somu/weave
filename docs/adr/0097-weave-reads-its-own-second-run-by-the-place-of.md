# weave reads its own second run by the place of each word, in the new names

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/07

**Supersedes:** ADR-0077

**Evidence:** `skills/weave/scripts/names.py`, `tests/test_ask_once.py`

A command that shows its change names its own second run, now with the new command names, and names.Offer reads that line to choose the one question it asks at a terminal. Only the place of a word says what it is: the last command of the line, behind `weave` or the path of loom.py, up to `--yes` or `--go` outside quotes. So the name of a folder, a computer, a Feature or a Ticket is never taken for a command. The command on the line must also be the one that was typed, because a yes runs that one again. When either isn't certain, nothing is asked and the line is printed. Old names on such a line are still read.
