# News and orders go through the user's own Telegram bot

**Status:** proposed

**Date:** 2027-01-02

**Decided in:** `docs/proposals/v0-34.md`, section 1

**weave reaches the user while they are away through a Telegram bot that the user makes. It is off until they set it up. A message says the project's name, the kind of news and the Ticket's title, never code, file contents or secrets. From the phone the user can answer a waiting question, pause, resume and ask for the status, and nothing else.**

## Why

One way works for every agent and app. A script sends and reads, so it uses none of the plan. Each user has their own bot, so weave runs no service and nobody else holds the messages, though Telegram can read what a bot sends. Approving plans, merging, spending, secrets and settings stay on the computer, so that a lost phone can't do them.

## What else was considered

- **A way for each agent and app,** such as their own mobile apps. One to build and keep working for each, and not all have one.
- **Only the computer's notifications.** None on Linux, and nothing on a phone.
- **A service that weave runs** in between. It would cost money and see every project's news.
- **Every command from the phone.** Anyone holding the phone could approve and merge.
