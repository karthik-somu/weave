# A trial with a real agent is refused when it might cost money, also where paid use is allowed

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/16

**Evidence:** `tests/trials/apps.md`

The trial scripts read the user's real settings with weave's guard before the first agent. A yes to paid use was given for other work, so it doesn't count for a trial. Settings that can't be read and agents that weave can't check are refused too.
