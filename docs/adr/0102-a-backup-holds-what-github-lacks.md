# A backup holds what GitHub doesn't have

**Status:** proposed

**Date:** 2027-01-02

**Decided in:** `docs/proposals/v0-34.md`, section 2

**weave backs up what GitHub doesn't have: branches and commits that weren't pushed, stashes, uncommitted and untracked files, the worktrees of Tickets under way and weave's own records. It goes to another computer of the user's or to a folder on a disk they choose. A restore puts the project in a new folder as a Test copy. Files that git ignores, and other files that look secret, are left out and listed by name; the user can add a file to the backups one by one. A secret inside a commit that wasn't pushed, also one a later commit removed, goes into the backup with the commit and is only listed by name.**

## Why

GitHub already holds what was pushed. Ignored files are often large and can be made again, and those that can't are often secrets, so the user picks them. A backup of the rest is small enough to make by itself: when an autorun ends, at a pause, and at most once an hour while work goes on, with the last seven kept. A script makes it, so no agent reads what is in it. A restore as a Test copy can't clash with a main computer that turns out to be fine.

## What else was considered

- **GitHub or a cloud service.** Work that wasn't pushed would leave the user's own computers. Not in this release.
- **Copying the whole project folder,** ignored files and all, each time. Larger, slower, and it takes secrets along.
- **Pushing everything to GitHub as work goes on.** It publishes unfinished work, and still misses uncommitted files.
- **Restoring over the old folder, or as the live copy.** Two live copies could then exist.
