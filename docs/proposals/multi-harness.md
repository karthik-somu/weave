# Proposal: many Harnesses from one repo (v0.13)

Status: built in v0.13 (ADR-0018). Every decision here was settled in a grilling session on 2026-12-13; "Built differently" at the end lists where the code departs from it. Facts about outside tools were checked against their docs and source on 2026-12-12 and 13. Items marked *unconfirmed* must be checked before the code that depends on them is written.

## The problem

A main Session in T3 Code, Orca or herdr can open threads in Claude Code, Codex, OpenCode, Antigravity, Hermes and more. Their models range from 1M-token frontier models to 4k-context local models. weave's state already works across all of them: the repo is the record, and a brief is self-contained. What's missing is routing.
- `Loom.harness` guesses one Harness from environment variables.
- `model_for()` reads one model table.
- `HARNESS_TIER` sends everything except Claude Code to `manual`.
- Ticket Size assumes a Claude-sized window.
- "A different model for the Reviewer" is checked inside one Harness only.

## Terms (GLOSSARY.md)

- **Harness** keeps its meaning: the agent itself. "Provider" stays on its _Avoid_ list.
- **Harness profile** (new): one `[harness.<name>]` table in `config.toml` saying what a Harness can do and how to reach it.
- **Home Harness** (new): the Harness the Orchestrator's own Session runs in.
- **Host** (new): an app the user has open that can run Sessions in many Harnesses and show them (T3 Code, Orca, herdr). _Avoid_: provider, multiplexer, IDE (on its own).

## Harness profiles

```toml
[harness.claude-code]
models = { deep = "opus", standard = "sonnet", fast = "haiku" }
context = 1000000          # filled by warp/rethread from published data; a value you set wins
overhead = 20000           # the Harness's own system prompt and tools; default per Harness, editable
acp = "claude-agent-acp"   # filled from the ACP registry when the adapter is installed
# dispatch = "acp"         # only you set this (see ACP below)

[harness.opencode]
models = { standard = "ollama/qwen-coder", fast = "ollama/qwen-coder" }   # no deep: never offered deep Tickets
context = 32768            # asked from the running Ollama: the loaded window, not the model's maximum
overhead = 8000
roles = ["implementer", "reviewer"]   # optional; default every role
concurrency = 1                        # optional per-Harness cap; the global [run] concurrency still applies
acp = "opencode acp"
model_flag = ""            # optional: how to pass the model when the agent offers no ACP model option

[run]
home = "auto"                                  # auto: WEAVE_HARNESS → this → environment → manual
prefer = ["claude-code", "codex", "opencode"]  # tie-break order
hosts = ["t3", "orca", "herdr"]                # order when you're inside none of them
room = { XS = 12000, S = 40000, M = 100000 }   # tokens of free room each Size needs
```

### Only what is installed

loom detects which Harness CLIs and ACP adapters are on `PATH` and offers only those. It never installs or downloads anything. A Harness that isn't installed simply isn't offered, and `warp` lists it once as "not found". A profile may still name `npx …` if you write that yourself.

### Context windows and ACP commands, from published data

These are filled in by `warp` and `rethread`, never on each dispatch, with no model call.

1. **Hosted models:** [models.dev](https://models.dev/api.json) (MIT, no key), fetched only for the providers in use, cached with ETag. The `limit.context` field is the window. OpenRouter's `GET /api/v1/models` (`context_length`) is the second source. Its free models have ids ending `:free`. Without a key it answered on 2026-12-12, but whether that continues is *unconfirmed*.
2. **Local models are asked from the running server, never taken from a catalogue:**
   - **Ollama:** `/api/ps` `context_length` for a loaded model. Otherwise the `OLLAMA_CONTEXT_LENGTH` value, or Ollama's memory-based default (4k below 24 GiB, 32k up to 48 GiB, 256k above), capped by `/api/show` `<arch>.context_length`.
   - **LM Studio:** `loaded_instances[].config.context_length`.
   - **llama.cpp:** `/props` `n_ctx`.
3. **Planning uses the loaded window.** When it is smaller than the model's maximum, loom shows both and prints the one-line fix (for example `OLLAMA_CONTEXT_LENGTH=65536`). It never changes the server's settings.
4. **No answer:** `context` is unknown. `warp` asks you, and the fit check skips that Harness until you give one.
5. **Offline:** weave ships a snapshot of only context and output limits (a few KB, not models.dev's 6.9 MB). Likewise, ACP launch commands come from the [ACP registry](https://github.com/agentclientprotocol/registry), with a small shipped table.

### Migration

On its first v0.13 run, `loom rethread` adds `[harness.*]` tables built from `[models.*]` plus the detected defaults. It comments the old tables out, never deletes them, and prints what it changed. Until then loom keeps reading `[models.*]`.

## Choosing a Harness (loom, no model)

For each dispatch:

1. **Pinned.** If the Ticket has `**Harness:**`, use it. If that Harness fails the checks below, `loom thread` refuses the plan.
2. **Eligible** Harnesses:
   - have a model for the Ticket's `Tier`
   - allow the role
   - are under their cap
   - pass the **fit check**: `context × ⅔ − overhead − fixed reading ≥ room[Size]`

   *Fixed reading* is the brief plus the files it names (Ticket, spec, Context files, the latest Checkpoint, the role file), counted at 4 characters per token, like `loom unravel estimate`. weave's own role files are about 300–600 tokens each.
3. **Rank:**
   - Reviewer, Prover and Test author first prefer a Harness other than the Implementer's, then a different model, then the same model with a note. They never block.
   - Next, the Home Harness when it has `native` dispatch.
   - Then `prefer` order.
4. **Nothing eligible** is caught at planning: "fits no Harness (needs 40k room, the widest has 18k): split it or pin a Harness".

`loom thread` shows the choice as a column in the plan. Approving the plan approves the routing.

**Size XS** (new): `fast` tier only, at most two files in Owns, `room.XS` of free room. The planner offers XS splits only when a Harness that fits XS but not S is set up. A Harness too small even for XS gets no work, and `warp` warns about it. S, M and L keep their meaning, now stated as room. L still means split.

## Dispatch, in order

| # | Route | When | How |
|---|---|---|---|
| 1 | `native` | The Home Harness has its own sub-agents | Claude Code, Codex (interactive; inside `codex exec` *unconfirmed*), OpenCode, Antigravity, Hermes. Hermes picks sub-agent models from its config, not per call, so loom treats its delegation model as its only model for every Tier |
| 2 | Host | A Host is **running**: the one you're inside, else the first in `[run] hosts`. loom never starts a Host | See below |
| 3 | `acp` | You set `dispatch = "acp"` on that Harness, and its adapter is installed | loom's ACP client, run from the worktree |
| 4 | `manual` | Always available | Paste the brief. Or, with VS Code chosen, loom opens the worktree window and hands the brief to chat |

Every route uses **the worktree loom made**. No Host's worktree option is ever used.

### Hosts

Detection uses each Host's environment variable:
- T3 Code: `T3CODE_THREAD_ID`
- Orca: `ORCA_TERMINAL_HANDLE` or `ORCA_CLI_COMMAND`
- herdr: `HERDR_ENV=1`

Whether a Host is running is checked with:
- T3 Code: the `t3` CLI doesn't fail with "No running T3 Code server"
- Orca: `orca status --json`
- herdr: `herdr status`

- **T3 Code** (MIT; needs its server, which can run headless with `t3 serve`):
  - Inside T3, the Orchestrator uses T3's `delegate_task` tool, which wakes it when the child finishes.
  - Otherwise, loom runs `t3 project add <worktree>`, then `t3 thread start <worktree> - --provider <instance> --model <slug> --json` without waiting.
  - Exit code 2 means the thread is waiting for you in T3.
  - `--provider` takes a T3 *provider instance id*. Mapping Harness names to instance ids is *unconfirmed*.
  - `bind` removes the project if T3 offers a remove command (*unconfirmed*). Otherwise it leaves it and says so once.
- **Orca** (MIT; the app or `orca serve` must be running):
  - **Setup, asked once:** `warp` (or the first Orca dispatch) asks before running `orca repo add --path <repo>` and `orca repo set --repo path:<repo> --external-worktree-visibility show`, which change Orca's configuration. The answer is saved in `config.toml`.
  - **Dispatch:** `orca agent launch --agent <id> --worktree path:<worktree> --model <id> --prompt - --json`. This returns once the prompt is delivered.
  - **Orchestration mode:** when the Orchestrator runs in an Orca terminal *and* the user has turned on Orca's experimental orchestration mode, loom dispatches through `orca orchestration worker-start … --agent --model`. The brief's last step is then `orca orchestration send --type worker_done …`, so Orca wakes the Orchestrator. loom never turns the mode on. Whether `worker-start` accepts a `path:` worktree selector is *unconfirmed*.
- **herdr** (Apache-2.0; needs `herdr server` or its TUI running):
  1. `herdr workspace create --cwd <worktree> --label <agent> --no-focus`
  2. `herdr agent start <agent> --kind <kind> --pane <pane> -- <model flag> <model>`, run in the background, because it blocks up to 30 seconds until the agent is ready
  3. `herdr agent prompt <agent> "<brief>"`

  herdr has no model option of its own, so the model goes as the Harness's own flag (`model_flag`).

### ACP client

A plain-Python client of about 250 lines, `skills/weave/scripts/acp.py`, for [ACP](https://agentclientprotocol.com) (Apache-2.0):
1. It starts the profile's `acp` command in the worktree.
2. It sends `initialize`, advertising no filesystem or terminal capabilities, so the agent uses its own tools.
3. It opens a session with `session/new {cwd: <worktree>, mcpServers: []}`.
4. It sets the model through the session option whose `category` is `"model"` (`session/set_config_option`), or through `model_flag` when the agent offers none.
5. It sends `session/prompt` with the brief.
6. It answers each `session/request_permission` with the first `allow_once` or `allow_always` option and logs it.
7. It ends on the `stopReason`.

If the agent asks to authenticate, the client fails with "log in to <agent> first".

- **Only where you opted in:** `warp` never sets `dispatch = "acp"`. It approves everything because no one is there to ask. Owns checks, the can-fail check and the Reviewer are the backstop.
- **Logs:** `features/<slug>/sessions/<agent>.log` is gitignored and deleted at `bind`. The Handover is the committed record.
- **Agents without ACP** are the only case for a plain headless command template.

Known launch commands from the registry:
- `claude-agent-acp`, `codex-acp` (npm adapters, Apache-2.0)
- `opencode acp`, `gemini --acp`, `agy acp`, `hermes acp`, `goose acp`, `kiro-cli acp`, `copilot --acp`, `cursor-agent acp`

Whether every agent offers a model option over ACP is *unconfirmed*; Claude's adapter does. Line framing on stdio is to be checked against the spec when building.

### Before dispatch

- **Permissions:** a T3 child thread can't exceed its parent's permissions. Where a Host shows the parent's mode, `shuttle` refuses a read-only parent with the fix ("switch this thread to accept-edits, then re-run"). Where it can't tell, the brief's first step checks that it can write to the worktree, and hands over BLOCKED if not.

### Knowing a Session ended

The committed Handover is the only signal. loom doesn't use Hosts' wait commands or "done" states, and adds no Stop hooks.

`loom wait <ID…>` (new) blocks until those Tickets hand over or their Claims go stale. It watches the repo's files, at no token cost. Where the Orchestrator's Harness wakes it when a background command ends (Claude Code does), the Orchestrator runs `loom wait` in the background. Otherwise it ends its turn, and the next `/weave-run` picks up the Handovers. Native sub-agents, T3's `delegate_task` and Orca's orchestration mode wake it directly.

## Briefs and Claims

- **Prefix:** the brief's command prefix sets `WEAVE_HARNESS=<name> WEAVE_MODEL=<model>`. `pick` records both in the Claim and the round record. The Agents and Verification tabs show "codex · gpt-6.3-astra". Nothing is guessed from the environment.
- **Window:** the brief states it: "Your context window is 272k. Checkpoint near 180k, and also after each Test contract item if your Harness doesn't show how full your context is."
- **Header:** `manual` briefs open with `Paste into: <harness> · <model>`.

## Install

- `install.sh` links into every skills folder present: `~/.claude/skills` and `~/.agents/skills` by default, plus `~/.hermes/skills` and `~/.gemini/config/skills` when they exist. `~/.agents/skills` is read by Codex, OpenCode and Gemini, and by Antigravity in a workspace.
- Each skill ships Codex's `agents/openai.yaml` with `policy.allow_implicit_invocation: false`, because Codex ignores `disable-model-invocation`. Claude Code and OpenCode honour it.
- The README says that the skills may load on their own in Antigravity (and probably Gemini), at a small context cost.

## Corrections to the first draft

- Codex removed `--full-auto`; the current flag is `--sandbox workspace-write`.
- Gemini CLI was replaced by Antigravity's `agy` in June 2026.
- Claude `-p`, OpenCode `run` and `agy -p` have no working-directory flag.
- Codex now has native sub-agents.

## Changes, by file

- `loom.py`:
  - `HarnessProfile` from `[harness.*]`, falling back to `[models.*]`
  - `Loom.home`
  - installed-Harness detection
  - `choose_harness(ticket, role, exclude)`
  - the fit check and the XS rules in `cmd_thread`
  - a Harness column in `shuttle --frontier`
  - `brief()` names Harness, model, window and route
  - `loom_cmd()` exports `WEAVE_HARNESS` and `WEAVE_MODEL`
  - `pick` and `inspect` record them
  - Reviewer and Prover diversity across Harnesses
  - Host detection and dispatch (T3, Orca, herdr)
  - the VS Code opener for `manual`
  - `rethread` migration
  - `loom wait`
  - deleting session logs at `bind`
  - T3 project cleanup
- `skills/weave/scripts/models.py` (new): context windows from models.dev, OpenRouter and local servers, plus ACP commands from the registry; ETag cache and shipped snapshot.
- `skills/weave/scripts/acp.py` (new): the ACP client.
- `skills/weave/reference/ticket-format.md`: the `**Harness:**` field; Size defined as room, with XS.
- `skills/weave-run/SKILL.md`: dispatch reads the route per brief; `loom wait` in the background where supported.
- `tapestry.py`: Harness · model on the Agents and Verification tabs.
- `install.sh`: every present skills folder; `agents/openai.yaml` per skill.
- `GLOSSARY.md`: Harness profile, Home Harness, Host.
- `DESIGN.md`:
  - the Models and Execution sections
  - the Scope line for v0.13, replacing v2's "Codex profile"
  - "Done when": a release that adds token cost or changes what passes verification must be switchable off; others needn't be
- `README.md`: the configuration table, Hosts, ACP, install.
- `tests/test_loom.py`:
  - selection: pin, missing Tier, role, cap, fit with overhead, XS, reviewer diversity, tie-break
  - refusal at planning
  - a migration test
  - a v0.10 single-Harness repo gives the same briefs apart from the two new lines
  - `loom wait`
  - the ACP client against a fake agent script
  - context lookups against recorded responses, offline

## Done when

- Unit tests pass offline.
- A trial on a scratch clone (never the user's real repos) runs with Claude Code as Home inside T3 Code:
  - one Ticket `native`
  - one Ticket through T3 in Codex, with its Reviewer automatically on a Harness other than Codex
  - one Ticket over `acp` in OpenCode with a local Ollama model, where the loaded window is detected and an S Ticket is refused and split to XS
  - `loom wait` waking the Orchestrator
- Orca and herdr each dispatch one Ticket in a second trial.
- The dashboard shows each Session's Harness and model.
- Nothing is installed by loom at any point.

## To confirm while building (*unconfirmed* above)

Still open: Orca's `worker-start` with `path:` · Codex sub-agents inside `codex exec` · whether every agent offers an ACP model option. Settled by the trial below: T3's provider instance id for OpenCode is `opencode`, T3's CLI takes flags before its arguments, `t3 project remove` exists, OpenRouter's model list answered without a key, and ACP framing is one JSON message per line.

## Trial (2026-12-13)

A throwaway repo (`textkit`, three Tickets in one Feature), with Claude Code as Home and T3 Code running:

| Ticket | Implementer | Route | Reviewer | Result |
|---|---|---|---|---|
| helpers/01 (S) | Claude Code · sonnet | native sub-agent | OpenCode over ACP (another Harness, chosen by loom); recorded its own verdict; `rethread` settled it | integrated |
| helpers/02 (S) | OpenCode · free model | T3 Code thread in weave's worktree | Hermes over ACP failed inside Hermes ("Internal error" on every request after `initialize`), so Claude Code natively | integrated |
| helpers/03 (XS) | OpenCode · free model | ACP | Claude Code natively | integrated |
| more/01 (XS) | Codex · gpt-6-luna, pinned | T3 Code thread (no `codex-acp` installed) | Claude Code natively (not Codex, the Implementer's Harness) | integrated |

OpenCode over ACP and in T3 Code ran the whole Implementer procedure through loom (claim, TDD, heartbeat, checkpoint, commit, Handover). `loom wait` in the background woke the Orchestrator on each Handover and verdict. Context windows came live from models.dev (OpenCode, 200k) and OpenRouter (Hermes's model, 1,000k).

Fixed from the trial: T3 flags before arguments; the T3 probe (`thread list` fails outside a T3 project while the server runs); ACP model names under a provider prefix (Hermes lists `openrouter:<id>`); an exit marker so `loom wait` reports an ACP Session that ended without reporting; T3's real reason when it refuses to remove a project at `bind` (it rejected removing one that still has a thread). From the Codex leg: `rethread` now adds a profile for a Harness installed after `warp` (it only did so at the one-time migration, though `loom host` told you to run it); Codex's profile and windows come from Codex's own model catalog (`$CODEX_HOME/models_cache.json`, read only), because an account may not have weave's default models (this one listed only `gpt-6-luna` and `gpt-5.6-luna`, 272k at 95% use); `loom wait` no longer reports a Handover written a moment before `splice` moves the state.

Not covered here (the user tests them separately): Orca, herdr and a local Ollama model, and OpenCode asking for permissions over ACP (it asked for none, so the approval log was exercised only by the tests' fake agent).

## Built differently

Where v0.13's code departs from the decisions above, and why:

- **Unknown windows.** A Harness with no known `context` is skipped, except the Home Harness, which is assumed to fit as it did before v0.13. Otherwise a repo that hasn't run `rethread` yet couldn't dispatch at all.
- **ACP launch commands** come from a table shipped in `harness.py` (`KNOWN`), taken from the registry on 2026-12-13. Refreshing it from the registry isn't built, because the registry's machine-readable format is unconfirmed.
- **Parent permissions.** No Host exposes the parent thread's permission mode, so only the brief-side check is built: an Implementer checks it can write in the worktree and hands over (not done) if not.
- **Remote verdicts.** A Reviewer started in another Harness records its own verdict (`inspect <ID> --review`, the only command a Reviewer may run). A Prover runs `inspect <ID> --proof` itself. `rethread` moves a Ticket whose verdicts are all in to VERIFIED, because only the Orchestrator may do that.
- **herdr means herdr-core (`hc`).** herdr's current release replaced the `herdr` multiplexer CLI with `hc`, whose model is a terminal you `run`, `wait` on and `send` to. loom starts the Harness's CLI with `hc run --bg` in weave's worktree, waits until it is ready, then sends the Brief; the older `herdr` CLI is no longer supported (docs/research/herdr.md).
- **Orca's orchestration mode is not used.** Orca's docs show `orchestration worker-start` needs an Orca Task and takes only `current`, `new-child` or `new-top-level` as its worktree, so it can't run in weave's worktree. loom always uses `orca agent launch`; `[host.orca] orchestration` is ignored, and `loom host` says so (docs/research/orca.md).
- **T3 provider ids** default to T3's own instance names (`claudeAgent`, `codex`, `opencode`, …). Override them per profile with `hosts = { t3 = "…" }` until this is confirmed.
- **Launching.** `loom shuttle <ID>` (and the Reviewer and Prover `--brief` commands) start the Session themselves; `--no-launch` only prints it.
- **Ollama, model not loaded.** loom can't see graphics memory, so it plans for Ollama's smallest default window (4k) and prints the fix.
- **models.dev** is fetched whole, re-checked by ETag, rather than as per-provider shards (the sharded API is experimental).
- **Codex** is `native` when it is the Home Harness, whether or not its sub-agents work inside `codex exec`.
