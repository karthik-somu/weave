# `weave settings` changes a guarded switch only through its own command

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/18

**Superseded by:** ADR-0054

A switch with a command of its own is changed by calling that command under its new name, so its guard decides as before; only plain config.toml keys are written by settings.py, after the checks loom makes for a command that changes the record.
