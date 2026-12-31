# The installer puts `weave` and `loom` in ~/.local/bin, and only takes away programs that carry its own mark

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/02

On every system the two programs lie in ~/.local/bin, a folder that other tools use too. Each holds a line that says weave's installer made it and what it starts. A file or link without that line is never changed or removed. If any other program called `weave` is on PATH, weave makes only `loom`.
