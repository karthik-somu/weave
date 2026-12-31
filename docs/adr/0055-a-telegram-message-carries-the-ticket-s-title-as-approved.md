# A Telegram message carries the Ticket's title as approved, and no other project text

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/10

**Evidence:** `tests/test_news.py`

A Ticket's title is sent to Telegram unfiltered, only cut when long, because the user approved it and a filter spoiled ordinary titles while still missing cases. Text from an event, a reason or a question is never sent.
