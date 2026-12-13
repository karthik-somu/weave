# Local models: Ollama, llama.cpp, LM Studio

What weave uses them for: finding a local model's context window, so routing knows whether a Ticket's Size fits. A profile's model written `ollama/<name>`, `lmstudio/<name>` or `llamacpp/<name>` is looked up on the running server first (`models.py:lookup`). loom never starts a server. None of this was tested; the user will test Ollama next.

## What loom calls

All in `skills/weave/scripts/models.py`. Local requests time out after 2 s (`LOCAL_TIMEOUT`).

| Server | Call | Fields read |
|---|---|---|
| Ollama (`ollama`) | `POST $OLLAMA_HOST/api/show {"model": m}` (default `http://127.0.0.1:11434`) | `model_info["<arch>.context_length"]` as the model's maximum |
| | `GET $OLLAMA_HOST/api/ps` | `models[].name`/`model` and `context_length`: the loaded window |
| | env `OLLAMA_CONTEXT_LENGTH` | used when the model isn't loaded, capped at the maximum |
| | otherwise | plans for 4096, and suggests `OLLAMA_CONTEXT_LENGTH` (`Window.fix`) |
| LM Studio (`lmstudio`) | `GET $LMSTUDIO_HOST/api/v1/models` (default `http://127.0.0.1:1234`) | list under `models` (or `data`); match on `key`/`id`/`model`; `loaded_instances[].config.context_length`, else `max_context_length` |
| llama.cpp (`llamacpp`) | `GET $LLAMACPP_HOST/props` (default `http://127.0.0.1:8080`) | `default_generation_settings.n_ctx` |

## From the docs (untested)

- Ollama `POST /api/show` returns `model_info` with `general.architecture` and `<arch>.context_length` (e.g. `llama.context_length`) (Ollama API docs).
- llama.cpp `GET /props` returns `default_generation_settings`, which includes `n_ctx`; `-c/--ctx-size` sets it, 0 means the model's own (llama.cpp server README).
- LM Studio `GET /api/v1/models` returns `models[]` with `key`, `max_context_length` (may be null), and `loaded_instances[]` whose `config.context_length` is the loaded window; port 1234 in the examples (LM Studio REST docs).

## Where the docs disagreed with loom's code (fixed 2026-12-13)

1. **Ollama `/api/ps` shows no `context_length`** in the downloaded API doc's example (fields: name, model, size, digest, details, expires_at, size_vram) (Ollama API docs). If the running version doesn't return it, loom never sees the loaded window and falls back to `OLLAMA_CONTEXT_LENGTH` or 4096. The doc notes it is moving to docs.ollama.com/api, so a newer version may differ. **Fixed:** settled by the current docs: `/api/ps` returns `context_length` (docs.ollama.com/api/ps, read 2026-12-13). No change.
2. **`OLLAMA_CONTEXT_LENGTH` and the GPU-memory default (4k/32k/256k)** that loom assumes are not in the downloaded API doc. Unconfirmed from that source. **Fixed:** settled by the current docs: `OLLAMA_CONTEXT_LENGTH` is documented, and the default follows VRAM: 4k under 24 GiB, 32k to 48, 256k above (docs.ollama.com/context-length, docs.ollama.com/faq). No change.
3. **A Modelfile's `PARAMETER num_ctx`** (shown in `/api/show`'s `parameters`/`modelfile`) also sets the window (Ollama API docs). loom doesn't read it. **Fixed:** `models.ollama` reads `num_ctx` from `/api/show` `parameters`, after a loaded window and before `OLLAMA_CONTEXT_LENGTH`.
4. **llama.cpp router mode** needs `GET /props?model=<name>` and loads the model on request by default (llama.cpp README). loom calls `/props` with no model, and ignores the model name altogether: any llama-server on port 8080 answers for any `llamacpp/<name>`. **Fixed:** `models.llamacpp` reads `/v1/models` and answers only for the server's own model (id, file name or stem); in router mode it asks `/props?model=…&autoload=false`, then the router's measured `memory` in `/models`, and never loads a model.

## Gotchas

- llama.cpp's context is shared across slots (`-np`); per-slot `n_ctx` in `/slots` can be smaller than the total (llama.cpp README). Check which one `/props` reports when `-np` > 1.
- llama.cpp with `--api-key` may refuse `/props` without a key (llama.cpp README); loom sends none.
- An Ollama model run with a small window is reported as such, and `Window.fix` suggests raising `OLLAMA_CONTEXT_LENGTH` (up to 64k).

## What to check when testing (Ollama)

- `curl -s localhost:11434/api/ps` with the model loaded: is `context_length` present.
- `curl -s localhost:11434/api/show -d '{"model":"<m>"}'`: is `<arch>.context_length` present.
- With `OLLAMA_CONTEXT_LENGTH` set and the model unloaded: does `loom rethread` write that window.
- Which Harness runs the Ollama model (OpenCode, Hermes, ...) and with what model string; does it use the same window as Ollama reports.

## Sources

- Ollama API docs (`docs/api.md`, github.com/ollama/ollama; read 2026-12-12).
- llama.cpp server README (github.com/ggml-org/llama.cpp, tools/server; read 2026-12-12).
- LM Studio REST docs, https://lmstudio.ai/docs/developer/rest/list (read 2026-12-13).
- Ollama docs, https://docs.ollama.com/context-length, https://docs.ollama.com/faq, https://docs.ollama.com/api/ps (read 2026-12-13).
