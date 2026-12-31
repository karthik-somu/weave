# What weave made for a test is listed before it is made, and only the list decides what goes

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/12

**Evidence:** `docs/proposals/v0-34.md`

leftovers.py writes each folder, process and app Session to ~/.weave/leftovers/list.jsonl first. A folder also needs the marker with its random id, a process its start time, and a Claude Code record the exact path. Whatever may hold work, or can't be read, stays and is named.
