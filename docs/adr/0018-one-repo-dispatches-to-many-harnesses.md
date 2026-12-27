# One repo dispatches to many Harnesses, through Hosts and ACP, chosen by loom

**Status:** accepted, built in v0.13 (decided in a grilling session on 2026-12-13). Details are in `docs/proposals/multi-harness.md`. This extends ADR-0005; it does not replace it.

ADR-0005 detects one Harness per repo, maps Tiers to that Harness's models and picks one dispatch tier. People now run one main Session that opens threads in several Harnesses through a **Host**: T3 Code, Orca or herdr. Those Harnesses include Claude Code, Codex, OpenCode, Antigravity and Hermes, and their models run from 1M-token frontier models to 4k-context local Ollama models. weave could already be *worked* from any of them, because state lives in the repo and briefs stand alone. It could not *route* work between them.

So `config.toml` describes each installed Harness as a **Harness profile**:
- models per Tier, context window, its own overhead, the roles it may take, an optional cap
- how to reach it over ACP

loom fills in context windows and ACP launch commands from published data:
- **Hosted models:** models.dev, then OpenRouter, with a small snapshot shipped with weave.
- **Local models:** asked from the running server. The window actually loaded is the one used.
- **ACP commands:** the ACP registry.
- **Neither answers:** the value is asked for, never guessed.

loom detects what is installed and uses only that. It never installs anything.

**loom chooses a Harness for each dispatch, by a rule that costs no model.** The Harness must offer the Ticket's Tier and allow the role. Its window, minus its overhead and the brief's reading, must leave the room the Ticket's Size needs. A new Size **XS** lets small local models take mechanical work. Reviewers, Provers and Test authors prefer a different Harness from the Implementer's. Planning shows the choice, and `**Harness:**` pins one.

**Dispatch goes, in order:**
1. `native`: sub-agents of the Home Harness.
2. A running Host: T3 Code, Orca or herdr. loom never starts one, and always passes loom's own worktree.
3. `acp`: weave's own plain-Python ACP client, only where the user enabled it.
4. `manual`: VS Code can open the window and hand over the brief.

The committed Handover remains the only signal that a session finished. `loom wait` lets an Orchestrator be woken by it.

There is no off switch. This release adds no model cost and changes nothing that passes verification, so `DESIGN.md`'s rule narrows to require off switches only for releases that do.

**Added 2026-12-22: a Home Harness with no models listed runs on its current model.** loom knows default models only for Claude Code and Codex. Until now, opening weave in any other Harness detected it and then gave it no Tickets, so switching Harness meant editing `config.toml` first. Now its sub-agents inherit the model you are using, every Tier included. This holds only for the Home Harness and only while its profile lists no models: any `models` you write restore the Tier rule, and `roles = []` keeps it out entirely. Cursor, Grok Build, Antigravity and Pi are detected from variables their agents' shells set.

**Added 2026-12-26 (ADR-0039):** from v0.29, loom also weighs how much of each subscription is left when it picks between Harnesses that fit.

## Considered options

- **The Orchestrator model picks a Harness per Ticket.** It costs context on every dispatch, varies between runs, and is invisible until it happens. A rule in loom is free and shows in the plan.
- **One adapter per Harness in loom.** This was rejected in ADR-0005 and is still wrong: each CLI has its own flags, permission model and output, and they change monthly. ACP is one protocol for about ten Harnesses. Hosts are reached by short command sequences.
- **Bundle T3 Code's launcher with weave.** T3's `t3 thread start` needs a running T3 server. Its drivers are private TypeScript packages built on Effect, and the build is about 180 MB. weave uses T3 when it is running, and ships a 250-line ACP client instead. ACP is the protocol T3 itself uses for several Harnesses.
- **Let a Host create worktrees.** This would give a second, Host-specific way to make worktrees. It would know nothing of weave's branch names, resumption after rework, can-fail checkouts or `bind`. loom keeps making them for every route.
- **Use the Hosts' own "done" signals or Stop hooks.** A Host's "done" doesn't say whether the work succeeded. Hooks would write Harness settings into the user's repo. The Handover already is the signal.
- **A background process that watches threads.** This is ruled out by ADR-0001. Every route starts one bounded Session that writes back through loom.
