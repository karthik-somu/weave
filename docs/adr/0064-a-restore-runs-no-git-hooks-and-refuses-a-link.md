# A restore runs no git hooks and refuses a link that leads into .git

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/04

A backup's fingerprints are unsigned, so whoever can write to the backup disk can change it. A restore turns git hooks off and refuses any link whose target passes through `.git`, also when an untouched project had such a link (ADR-0064).
