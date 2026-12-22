# Impact is described by unravel and turned into a Release checklist by weave-run

**Status:** accepted (2026-12-12)

"What could break if this changes" sounds like a judgement, which ADR-0008 keeps out of `/unravel`. We split it. **Impact** is a set of facts: what a change reaches by following imports backwards (three steps at most), the tests that cover it, the Flows and Journeys that pass through it, and the files that change with it at least 30% of the time (code-maat's method, reimplemented because code-maat is GPL). Each item names its evidence. `/unravel` and the dashboard show Impact for a Component or file the user picks, with no rating.

The **Release checklist** is acting, so it belongs to `/weave-run`. For a Feature branch's real diff, it groups Impact as Must check (direct importers, covering tests, Flows through it), Should check (two or three steps away, or strong change coupling) and FYI. Lines are fixed templates filled from the Weave map ("Billing may be affected (it uses Pricing). Check: Checkout still works. Tests: …"). A Component with no recorded Flow says so and invents nothing. "Rules that must hold" (import-linter-style constraints) are left out, since flagging a broken rule is an audit.

This extends ADR-0008: describing reach is still describing.
