# Agent Client Protocol (ACP)

What weave uses it for: starting one Session of any ACP agent on one Brief, with no Host. loom does this only for a Harness whose profile says `dispatch = "acp"`; only the user sets that.

## What loom calls

`skills/weave/scripts/acp.py` (a minimal client), started detached by `harness.py:launch_acp`.

- Launch: the profile's `acp` command, or the first installed one from `KNOWN[...]["acp"]` (`harness.py:profiles`), e.g. `opencode acp`, `claude-agent-acp`, `codex-acp`, `gemini --acp`, `hermes acp`. `acp_model_flag` appends `<flag> <model>` only when the agent has no model option (`acp.py:run`).
- Framing: JSON-RPC 2.0, one message per line on stdin/stdout (`Client._send`, `Client._read`).
- `initialize {protocolVersion: 1, clientCapabilities: {fs: {readTextFile: false, writeTextFile: false}, terminal: false}, clientInfo}` (`run`).
- `session/new {cwd, mcpServers: []}`; reads `sessionId` and `configOptions` (`run`).
- `session/set_config_option {sessionId, configId, value}` for the option whose `category` is `"model"`; the value matches exactly, as `provider:model`, or by display `name` (`set_model`, `match_model`).
- `session/prompt {sessionId, prompt: [{type: "text", text}]}`; `stopReason: "end_turn"` = exit 0 (`run`).
- Agent requests: `session/request_permission` is answered with the first `allow_once`/`allow_always` option as `{outcome: {outcome: "selected", optionId}}`, else `cancelled` (`_answer`). Any other request gets -32601.
- Notifications: `session/update` with `agent_message_chunk` (text kept) and `tool_call`/`tool_call_update` (logged) (`_notify`).
- Errors: code -32000 or "auth" in the message = exit 3, "log in first" (`request`).

## Confirmed by the trial (2026-12-13)

- NDJSON framing works with OpenCode 2.4.6 (trial).
- initialize -> session/new -> set_config_option (model) -> session/prompt -> `end_turn` worked end to end; OpenCode asked for no permissions, so permission answering was exercised only by the tests' fake agent (trial).
- Hermes lists models as `provider:model` (e.g. `openrouter:<id>`) (trial). Its adapter answered `initialize`, then returned a bare "Internal error" to `session/new`, `session/prompt` and `set_config_option`; likely Hermes-side, possibly an unfinished `hermes update` (trial).
- `claude-agent-acp` must not get `--model` on its command line (trial); it offers a model option instead.

## From the schema

- `-32000` is `auth_required`; the client is expected to call `authenticate` with a method from `initialize` (ACP schema). loom does not authenticate; it exits 3.
- `cwd` must be absolute (ACP schema).
- Stop reasons: `end_turn`, `max_tokens`, `max_turn_requests`, `refusal`, `cancelled` (ACP schema).
- A permission option's `kind` is `allow_once`, `allow_always`, `reject_once` or `reject_always` (ACP schema).
- `opencode acp` takes only `--login` (run auth login instead) (OpenCode source, commands.ts).

## Where the schema disagreeds with loom's code (fixed 2026-12-13)

1. **Grouped model options**: a select option's `options` may be a flat list or a list of groups, each with its own `options` (ACP schema, `SessionConfigSelectOptions`). `set_model` reads only the flat form; with groups it finds no values and logs "model not among the agent's choices", so the agent runs its default model. **Fixed:** `acp.py:set_model` flattens groups.
2. **`category` is UX only**: the schema says it must not be required for correctness and may be missing (ACP schema). loom finds the model option only by `category == "model"`; an agent that omits it gets no model set (logged as "offers no model option"). **Fixed:** `set_model` falls back to an option whose id or name is `model`.

## Unconfirmed

- Whether every agent offers a model option (proposal); Claude's adapter and OpenCode do (trial).
- `codex-acp`, `gemini --acp`, `agy acp`, `goose acp`, `kiro-cli acp`, `copilot --acp`, `cursor-agent acp`: launch commands from the ACP registry, untested.

## Gotchas

- loom approves every permission request it is offered; that is why only the user may set `dispatch = "acp"`.
- With `fs` and `terminal` off, the agent must use its own file and shell tools.
- Setup requests time out after 600 s; the prompt turn after 4 h (`run`).

## Sources

- ACP JSON schema (`schema.json`, agentclientprotocol.com; read 2026-12-12).
- OpenCode CLI source, `commands.ts` (read 2026-12-12).
- Trial, 2026-12-13.
