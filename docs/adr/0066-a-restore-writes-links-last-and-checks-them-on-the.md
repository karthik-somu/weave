# A restore writes links last and checks them on the disk

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/04

**Evidence:** `skills/weave/scripts/backup_restore.py`

Names alone can't tell where a link leads on every disk. A restore writes all files first and all links last, then follows every link on the disk before it changes a setting. One that leads out of the new folder or into `.git` refuses the backup, and what the restore made is removed. A backup that lists one path twice, also when only the case differs, is refused (ADR-0066).
