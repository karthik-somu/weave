# `weave settings` changes a guarded switch behind the same guard as before

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/18

**Supersedes:** ADR-0053

A switch with a command of its own is changed by calling that command under its new name, so its guard decides as before. Keys of config.toml, among them the autorun's rules when no run is active, are written by settings.py after the checks loom makes for a command that changes the record and after `guard.refuse_here()`; an autorun's rule needs `--yes`.
