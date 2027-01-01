# weave removes only what it wrote down

**Status:** proposed

**Date:** 2027-01-02

**Decided in:** `docs/proposals/v0-34.md`, section 6

**What weave makes only to build or test something is written down before it is made, and weave removes nothing that isn't on that list. Uncommitted work, unmerged branches and build Sessions are never on it. The one exception is a folder that weave made for a trial of its own, which goes with the work in it (ADR-0088).**

## Why

Other projects' scratch folders and records lie beside weave's, and a wrong removal can't be undone. Only a list of what weave made can tell them apart; ADR-0052 says how it is checked. Build Sessions stay as the record of how the work was done: weave never offers to remove them.

## What else was considered

- **Remove by name or age,** such as all folders that start with `weave-`. It would take other people's files.
- **Remove nothing and list what is there.** Trial records and scratch folders had filled the apps' sidebars and gigabytes of disk.
- **Remove build Sessions too.** The record of the work would be gone.
