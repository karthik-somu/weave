# The end of a build clears only what was noted from its own finished worktrees

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/13

Each note records the folder of the program that made it (ADR-0087). A note made from anywhere else, or before this build's autorun, stays listed and `weave settings leftovers` shows it. Work still going on keeps its things.
