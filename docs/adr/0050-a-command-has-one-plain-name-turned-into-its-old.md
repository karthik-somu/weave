# A command has one plain name, turned into its old one before any guard looks

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/01

**Evidence:** `docs/proposals/v0-34.md`

names.py holds one table. loom.py turns new words into the old command before the parser, so guards, timers, Helpers and older projects keep one name to know, and old names work for good. A new command has no old name and comes from a module's ROWS; loom refuses an agent where the row is for the user only.
