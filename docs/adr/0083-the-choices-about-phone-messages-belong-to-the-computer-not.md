# The choices about phone messages belong to the computer, not to the project

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/11

**Evidence:** `tests/test_settings.py`

phone.short and phone.quiet are kept in ~/.weave/phone beside the bot's token, since one bot serves all projects and a project's config.toml can be shared with others.
