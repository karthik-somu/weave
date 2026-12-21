# Skydive and GPT-6.3 Astra (computer use)

What weave uses it for: nothing yet. Skydive has no CLI, API or SDK, so a computer-use Ticket can reach it only through the `manual` route (ADR-0023). GPT-6.3 Astra is already Codex's `deep` model in weave's defaults, and is the preferred computer-use worker through the Codex CLI.

Read 2026-12-18. Skydive launched on 2026-12-14, and most coverage is days old, from news sites and blogs rather than OpenAI's own pages. Check again before building anything on it.

## Skydive

- **What it is.** Skydive is a computer-use mode inside the **ChatGPT macOS desktop app**, not a model. It sends a live video feed of the desktop instead of repeated screenshots, and takes voice input (MacStories; Fortune).
- **Speed.** OpenAI's OSWorld 2.1 figures, as reported: about 2 minutes per task instead of about 11, with similar accuracy to the same model's usual computer-use mode (MacStories; secondary).
- **No developer surface.** No API, SDK or CLI is mentioned in the release coverage. The screen-video pipeline and overlay are part of the desktop client (mcp.so; dev.to). It draws on the user's ChatGPT and Codex usage limits (dev.to, citing the announcement).
- **Access.** Reports differ: Pro and Business Premium in one, Plus able to pick GPT-6.3 Astra in another. *Unconfirmed.*
- **Copies.** An open-source copy, "Freefall", was reportedly built with Astra 6.3 and Fable 5.2 within hours (Cybernews). It is not evaluated here.

## What weave can drive today for computer use

| Harness | How | Read |
|---|---|---|
| Codex CLI · gpt-6.3-astra | the `computer_use` feature (`codex features list`: stable, on by default on the test Mac); `--enable` / `--disable <feature>` per launch | `codex --help`, 2026-12-18 |
| Claude Code | the built-in `computer-use` MCP server: macOS, interactive Sessions only (not `-p`), off until enabled, one Session controls the machine at a time | Claude Code computer-use docs, 2026-12-18 |
| Codex app | the Computer Use plugin; the docs say to enable it on a remote host for remote browser or desktop tasks | Codex docs, 2026-12-18 |

- weave's model snapshot already lists `gpt-6.3-astra` with a 272k window for Codex (`models.py`).
- An earlier trial account listed only `gpt-6-luna` models (`docs/research/codex.md`), so Astra's availability depends on the account.

- **Claude Code's lock** (docs, read 2026-12-20): a Session takes the screen at its first computer-use action and gives it up when the Session exits, not when the task finishes. The server is enabled in the `/mcp` menu; no flag, variable or setting for one launch is documented.

## Sources

- https://www.macstories.net/stories/openais-skydive-redefines-computer-use-again/
- https://fortune.com/2026/12/15/why-openais-gpt-6-3-astra-skydive-releases-make-me-more-bullish-on-the-future-of-voice-ai/
- https://mcp.so/blog/openai-skydive-api
- https://dev.to/hassann/openai-skydive-what-it-is-and-how-to-use-it-2a49
- https://cybernews.com/ai-news/skydive-alternative-freefall/
- https://code.claude.com/docs/en/computer-use
- https://developers.openai.com/codex/app/computer-use
- https://developers.openai.com/codex/remote-connections
