# A backup holds what GitHub doesn't have

**Status:** proposed

**Date:** 2027-01-02

**Decided in:** `docs/proposals/v0-34.md`, section 2

**weave backs up only what would be lost with the main computer: branches and commits that weren't pushed, uncommitted edits, the worktrees of Tickets under way, its own records since the last push, and the files git ignores. It goes to another computer of the user's or to a folder on a disk they choose. A restore puts the project in a new folder as a Test copy. Secrets are left out and listed by name, unless the user adds a file.**

## Why

GitHub already holds what was pushed, so a backup of the rest is small enough to make by itself: when an autorun ends, at a pause, and at most once an hour while work goes on, with the last seven kept. A script makes it, so no agent reads a secret. A restore as a Test copy can't clash with a main computer that turns out to be fine.

## What else was considered

- **GitHub or a cloud service.** Work that wasn't pushed, and ignored files, would leave the user's own computers. Not in this release.
- **Copying the whole project folder** each time. Larger, slower, and it takes secrets along.
- **Pushing everything to GitHub as work goes on.** It publishes unfinished work, and still misses uncommitted and ignored files.
- **Restoring over the old folder, or as the live copy.** Two live copies could then exist.
