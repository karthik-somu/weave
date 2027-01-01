# A line that weave itself reads keeps the old command name

**Status:** superseded by ADR-0097

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/06

**Evidence:** `skills/weave/scripts/names.py`

A command that shows its change names its own second run, and names.Offer reads the old words off that line to choose the question. Those lines keep the old name until names.py can read the new one. The old name goes on working.
