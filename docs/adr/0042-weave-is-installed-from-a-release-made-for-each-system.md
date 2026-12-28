# weave is installed from a release made for each system, and updated only by the user

**Status:** accepted, built in v0.30 (decided in a grilling session on 2026-12-27). Details are in `docs/proposals/v0-30.md`.

Installing weave meant cloning the whole repo and linking each Harness's skills folder to it. Every computer got the tests, the design docs and the git history. On the user's Mac, a merge also went live at the next pull, with no separate step to say so.

**So one command for each system downloads that system's files from a GitHub release, and another updates them when the user runs it.**

## Decisions

- **Each install holds one system's parts** and the shared code. No tests, design docs or history.
- **One copy per computer.** Every Harness's skills folder points to it.
- **weave never looks for updates by itself.** It promises to work offline, and a version shouldn't change under a run.
- **It installs nothing else.** It says what is missing, such as Python or Git.
- **The user's GitHub sign-in is used while the repo is private.** The same command works if it becomes public.
- **A clone linked by hand stays possible,** for people who work on weave.

## Settled while building

- **The copy is `~/.weave/app` on every system.** A skills folder links to it, on Windows with a junction, which needs no Developer Mode or administrator.
- **`tools/release.py` makes the release's files** from a commit, one zip per system. Publishing them stays a step of the user's.
- **An update puts the whole new copy in place at once.** If that fails, the version that was there still works.
- **Nothing is replaced or removed while an Unattended run goes on.**
- **`loom uninstall` leaves work that other computers sent here** (ADR-0023), and says so.

## Considered options

- **Keep the clone.** Nothing to build, and `git pull` updates it. It brings everything everywhere, and its symlinks may fail on Windows.
- **One download for all systems.** Simpler to publish, and only a few KB larger. The user asked for only what the computer needs.
- **A notice when a new version exists.** Handy, but it needs the network in the background.
