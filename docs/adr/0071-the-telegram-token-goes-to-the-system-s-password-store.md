# The Telegram token goes to the system's password store or a private file, and only straight to Telegram

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/08

**Evidence:** `tests/test_phone.py`

phone.py gives the token to Keychain or Credential Manager, else to a file in ~/.weave/phone that only the user's account can read. It goes only to api.telegram.org, with no proxy, redirect or setting in between, and no error text of Telegram's or Python's is passed on.
