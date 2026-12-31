# Which backups are the newest seven follows the order they were made, also for ones made by hand

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/03

**Evidence:** `skills/weave/scripts/backup_when.py`

**Supersedes:** ADR-0051

The schedule state keeps the ids in the order they were made, so a clock that was ahead and then corrected can't make new backups look oldest. A backup not in that list (made by hand, say) counts as newer than the listed ones, unless its date is before that of a listed one which is not ahead of the clock. With no list, dates decide, and those in the future go last.
