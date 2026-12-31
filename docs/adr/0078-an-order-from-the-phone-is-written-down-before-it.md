# An order from the phone is written down before it is carried out, and only the one linked Telegram account gives orders

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/09

**Evidence:** `tests/test_phone_orders.py`

The account is told by its numeric id, which is kept only in ~/.weave/phone. The four orders are answer, pause, resume and status. A step that breaks off is finished from the journal beside it, so each message counts once. Question numbers are never used again on a computer.
