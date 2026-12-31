# What v0.33 was tested on

Tried on 2026-12-31 on small throwaway projects: a Mac, a Windows 11 PC, and Ubuntu in WSL 2 on that PC, reached over ssh. Secrets were always made up. The automatic tests use stand-ins; this page is about what only real computers show.

## Copies and switches

| Tried | Result |
|---|---|
| A Test copy from the Mac on Ubuntu and on Windows, with work in the Mac's copy going on | works |
| Refresh, with and without edits in the Test copy | works; the edits are shown first and nothing is replaced without a yes |
| Switch Mac → Ubuntu → Mac → Windows → Mac, with new work on both sides each time | works; the work of both was joined every time, in 6 to 10 seconds |
| Secrets: kept back, approved one by one, and removed from the old copy after a switch | works; only names were shown |
| A file that git ignores and only the Test copy had, at a switch | works; it was kept in a dated folder, and named |
| `git push` in a Test copy | blocked |
| `loom spool --run` in a Test copy on Ubuntu and on Windows | works; in a copy with an approved `.env` only an approved command ran, and the value it printed came back as `[redacted: DEMO_TOKEN]` |
| The Live copy lost, a Test copy made live, and the lost one coming back | works; it became a Test copy, and its own work could be brought in |
| The hidden mark in a private GitHub repo | works, also for a copy that was away and found out before its push |

## Lending

- A planned Change was built on Ubuntu, an idea was planned and built on Windows, and a third Change was built on the Mac at the same time. Both came back up to date and tested.
- Each Test copy refused everything that wasn't lent to it.
- Antigravity (Gemini) built a lent Change in a Test copy on Ubuntu, and a second Antigravity Session reviewed it there, both in Auto and on the subscription. It came back to the Mac, joined and tested, in 3 seconds.
- `loom lend --suggest` left the Change under way on the Mac, gave a free one to Windows by its processors, memory and free Sessions, and left out the copy that was already building.
- A Change was taken back early. What was committed there afterwards arrived on a branch of its own.

## Copies of a project whose secrets are hidden

The settings that `loom selvage --on` puts into Claude Code were in place on the Mac, with a made-up `.env`.

| Tried | Result |
|---|---|
| Making and refreshing a Test copy on Ubuntu and on Windows, with a `.env` that can't be read | works; `.env` stays behind, and both now say so |
| Switch Mac → Windows | the settings stay behind and the user's own rule goes along; a Claude Code Session starts there. With the Mac's settings it refuses to start |
| Switch back to the Mac, with settings of their own on both | each computer keeps its own; on the Mac they are as before |
| Lending to a Test copy in which a `.env` was put by hand | refused, with the reason |
| An Unattended run there, with a lent Change | doesn't start, and says that agents could read `.env` |

## Limits

The whole automatic test suite ran on Ubuntu, and once more with weave believing that the computer suits only one Session, as on a very small one.

## Not tried on real computers

- Computers whose clocks are hours apart. Automatic tests refresh, switch and lend with the other clock 7 hours ahead and behind, in another time zone. What is newer never follows from a clock. The time shown for a refresh is that of the computer which made it.
- A switch straight between Windows and Ubuntu, and one started from a Test copy on the PC. The Mac was one side each time.
- A project with Docker volumes. A switch leaves them and names them as missing.
- An Unattended run in a copy that holds a lent Change, and `--auto on` over a night. Both have automatic tests only.
- `loom selvage --on` itself, and its timer, around a switch: the trial above put the same settings in directly. A Move of such a project to another computer has automatic tests only.
- A Hub on three computers. Hubs have automatic tests, with a Change of one repo lent and brought back.
