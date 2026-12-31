# Which backups are the newest seven follows the order they were made, not their dates

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/03

**Evidence:** `skills/weave/scripts/backup_when.py`

**Superseded by:** ADR-0053

The schedule state keeps the ids in the order they were made, so a clock that was ahead and then corrected can't make new backups look oldest. Backups not in that list are ordered by date, those dated in the future last.
