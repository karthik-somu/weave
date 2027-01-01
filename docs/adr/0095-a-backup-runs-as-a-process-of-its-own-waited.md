# A backup runs as a process of its own, waited for at most a minute

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34-finish/01

A pause, the end of an autorun and an hourly step start the backup script apart and never wait longer than 60 seconds; only the user adds a secret file to it.
