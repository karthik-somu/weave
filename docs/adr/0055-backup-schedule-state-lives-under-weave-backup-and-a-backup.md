# Backup schedule state lives under ~/.weave/backup, and a backup's sidecar files stand in when it can't be saved

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/03

**Evidence:** `skills/weave/scripts/backup_when.py`

**Supersedes:** ADR-0054

Schedule state and lock files stay outside the project so they never disturb change detection. Renewed check dates are written to checked.txt beside backup.json, so fingerprints.txt stays valid. Only when the schedule state can't be saved, the project fingerprint is written to unsaved.txt beside the backup, so an unchanged project isn't backed up again. While the newest backup has that file, its check date also counts for the hour between backups during work. The file is removed when the next backup starts. A damaged schedule file counts as none.
