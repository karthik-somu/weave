# The dashboard's Settings tab is built by Python into state.js and cleaned of secrets

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket v0-34/21

`settings_page.py` makes the tab's HTML from `settings.every()` when state.js is written; the page shows and filters it and has nothing that changes a setting.
