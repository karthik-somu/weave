# What past work shows is kept as numbers under hashes, apart from project paths

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/23

`~/.weave/learn/tickets.json` and `times.json` hold numbers and agent and model names, each Ticket under a hash of its id and first event, so a moved or copied project counts once. Project paths are only in `projects.json`, filled from weave's records on this computer.
