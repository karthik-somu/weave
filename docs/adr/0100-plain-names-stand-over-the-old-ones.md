# Plain names stand over the old ones, which go on working

**Status:** proposed

**Date:** 2027-01-02

**Decided in:** `docs/proposals/v0-34.md`, section 5

**weave's commands get plain names in three layers: nine in the chat, eleven in the terminal (`weave …`), and everything else one step below. The old names are not removed: a new name is turned into the old one before anything else in loom looks at it (ADR-0050).**

## Why

There were far too many commands, and words such as `treadle` or `selvage` couldn't be guessed. Timers, Helpers, approved commands and projects from older versions use the old names, so they can't go. With one name inside, each block on an agent holds for the old and the new name alike.

## What else was considered

- **Rename and remove the old names.** Breaks timers, Helpers and older projects.
- **Rename inside the code too:** the parser, config keys, event names and stored fields. Older versions read them (ADR-0096), and every guard would have to change with them.
- **Keep the names and only write better help.** The words would still have to be learned.
- **Cut features instead of hiding them.** Nothing weave can do is removed.
