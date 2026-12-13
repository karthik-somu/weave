# Codex

What weave uses it for: a Harness (OpenAI's Codex CLI). loom reads Codex's own model catalog to pick models and context windows, and reaches Codex natively, through T3 Code, or over ACP via `codex-acp`.

## What loom reads and calls

- `$CODEX_HOME/models_cache.json` (default `~/.codex`), read only: `models[]` with `slug`, `visibility` (`list`/`hide`), `context_window`, `effective_context_window_percent` (`models.py:codex_catalog`, `codex_listed`).
- Window = `context_window * effective_context_window_percent / 100` (`models.py:lookup`).
- `loom rethread` keeps only the default models Codex lists, else uses the first listed slug as `fast` (`loom.py:harness_tables`).
- Home detection env: `CODEX_THREAD_ID`, `CODEX_SESSION_ID`, `CODEX_SANDBOX`; CLI model flag `-m`; ACP command `codex-acp` (`harness.py:KNOWN`).
- Through T3 Code the provider instance id is `codex` (`harness.py:HOSTS`).

## Confirmed by the trial (2026-12-13)

- Codex 0.177.4: `codex debug models` and `models_cache.json` list models with `slug`, `visibility`, `context_window` 272000 and `effective_context_window_percent` 95 (trial).
- This ChatGPT account listed only `gpt-6-luna` and `gpt-5.6-luna`, not weave's defaults (`gpt-6.3-astra`, `gpt-6.2-sol`) (trial).
- No `codex-acp` adapter was installed, so Codex was reached through T3 Code; a Codex (gpt-6-luna) thread ran the whole loom procedure (trial).

## Unconfirmed

- Codex sub-agents inside `codex exec` (proposal).
- `codex-acp` behaviour over ACP (not installed).

## Gotchas

- The cache file is Codex's, not a public format; its fields may change between versions. loom falls back to its snapshot (`models.py:SNAPSHOT`) when the file is missing.
- T3 Code can run several Codex instances with different `CODEX_HOME`s (providers-codex docs); loom reads only one.

## Sources

- Trial, 2026-12-13 (Codex 0.177.4).
- T3 Code docs, `providers-codex.md` (read 2026-12-12).
