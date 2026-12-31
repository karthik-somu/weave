# Backup schedule state lives under ~/.weave/backup and renewed check dates live in a checked.txt sidecar

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/03

**Evidence:** `skills/weave/scripts/backup_when.py`

**Superseded by:** ADR-0054

Schedule state and lock files stay outside the project so they never perturb project change detection; renewed check dates are written to checked.txt beside backup.json so fingerprints.txt stays valid for backup.listed and backup.drop.
