# One question at a terminal stands for the second run

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/03

**Evidence:** `docs/proposals/v0-34.md`

loom.py shows the change by running the command as before, asks the question of its row in names.py, and on a yes runs the same call with `--yes` or `--go` set. So every guard of the second run still holds. Only a person at a terminal is asked; a pipe, an agent and a timer get the text of v0.33. Turning on the hiding of secrets also tries each installed app.
