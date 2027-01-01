# A program beside the step looks for answers and tells the news

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/11

**Evidence:** `tests/test_phone_run.py`

A step reads the bot once, before its lock. While a question waits or news isn't told yet, one process per project (treadle.watch) does the rest and holds no lock that a step, a build or a check waits for. Looking ends with the autorun. Telling goes on until the news has arrived, also after the quiet hours.
