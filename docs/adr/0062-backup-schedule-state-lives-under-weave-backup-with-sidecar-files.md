# Backup schedule state lives under ~/.weave/backup, with sidecar files beside a backup

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/03

**Evidence:** `skills/weave/scripts/backup_when.py`

**Supersedes:** ADR-0058

**Superseded by:** ADR-0063

Schedule state and lock files stay outside the project so they never disturb change detection. Renewed check dates are written to checked.txt beside backup.json, so fingerprints.txt stays valid. Only when the schedule state can't be saved, the project fingerprint is written to unsaved.txt beside the backup, so an unchanged project isn't backed up again.
