# Start here {#what}

<!-- harness:nav -->

## 1. What weave does

weave turns an objective into a plan of small, checkable Tickets kept in your repo, runs each Ticket in its own worker Session, and checks the work before it merges. Three commands, typed in {{home}}:

- **Plan:** `{{weave}} <objective or bug report>` grills you on the objective, writes a spec, and splits it into Tickets that each fit one Session. Bare `{{weave}}` shows the Overview.
- **Act:** `{{weave_run}}` recovers interrupted work, dispatches ready Tickets, verifies them and merges them into the Feature branch.
- **Understand:** `{{unravel}}` explains how the repo is built: the Overview, one Component, one Flow, or all, at the depth you ask for. It only describes.

`{{weave_help}}` opens this page again; `{{weave_help}} <topic>` opens one section (a Harness name, `modes`, `machines`, `rules` or `loop`).

## 2. A typical loop {#loop}

1. `{{weave}} add password reset`: weave reads the Weave map, asks you questions until the objective is clear, and shows a table of Tickets with their Size, Risk and the Harness each will run in.
2. You approve the plan.
3. `{{weave_run}}`: loom starts a worker Session per ready Ticket, each in its own worktree. Each worker commits and writes one note.
4. loom runs the Ticket's checks and a Reviewer on another Harness reads the diff. Failing work goes back for rework, at most `[gates] max_rework` times.
5. `loom bind` merges each verified Ticket into the Feature branch. When the Feature is done, you open the PR.

The dashboard shows it all as it happens: the Roadmap, the Board, the Weave map and this tab.

## 3. Your Harness {#harness}

<!-- harness:yours -->

## 4. Token modes {#modes}

This repo's token mode is **{{mode}}**. **Low** keeps token use down: each paid pass is offered with its estimate. **High** spends more tokens for more detail. A repo picks its mode once, on its first `{{weave}}`; `loom warp --token-mode low` or `loom warp --token-mode high` changes it, and so does the `token_mode = ...` line at the top of `.orchestrator/config.toml`. In a workspace hub the hub's mode covers every child repo.

| What | Low (default) | High (more detail) |
|---|---|---|
| Weave map detail | standard: at most 12 Components | full: no limit, 2–3× the mapping tokens |
| `{{unravel}}` with no level | glance (free) | guide |
| Cited-links pass while mapping | offered with an estimate | runs, printing the estimate |
| Terraform/Helm/Kubernetes pass | offered with an estimate | runs when the objective is about where things run |
| Proofs while planning | offered with costs | proposed on every Size M Ticket; you can drop any |
| Ask before a guide or Flow above | `[unravel] confirm_above` | 5 × `[unravel] confirm_above` |

- **Each row has its own key**, and a key you set wins over the mode: `[map] detail`, `[unravel] default_level`, `[lenses] cited_links_pass`, `[lenses] nodes_pass`, `[proof] propose`.
- **Switches still win in both modes:** `[lenses] cited_links`, `[lenses] deployment`, `[proof] enabled` and `[proof] formal`. A pass that is switched off never runs.
- **Estimates stay.** A pass that runs without a yes prints what it costs first. `{{unravel}} all detail` still asks.
- **Gates never change:** the Reviewer on another Harness, the can-fail check, Test authors for high-risk Tickets, Claims, rework limits and `loom bind` are the same in both modes.

## 5. Other Harnesses, Hosts and Machines {#others}

- **Harnesses found on this computer:** {{harnesses}}. Each has a profile in `.orchestrator/config.toml`; loom routes each Ticket to one that fits its Size, and sends the Reviewer to a different one where it can. `loom host` lists them.
- **Hosts:** {{hosts}}. A running Host (T3 Code, Orca, herdr, Hermes kanban) starts worker Sessions you can watch; loom never starts a Host itself. `[run] hosts` lists the ones weave may use.
- **Machines:** {{machines}}. Other computers come through herdr in v0.21.

How to call weave in each Harness: <!-- harness:nav -->

<!-- harness:others -->

## 6. House rules {#rules}

- **State changes only through `loom`.** Never edit files under `.orchestrator/` by hand; weave's skills and workers change state only with loom commands.
- **Rebuilt files:** `STATE.json` and the dashboard are rebuilt by loom from the Ticket files and events, and are gitignored. Edits to them are lost.
- **Plans weave didn't write are read-only.** Issues from your own tracker show as External plans; a Ticket that takes one over points to it and leaves it untouched.
- **Workers never run loom.** They commit and write one note file; loom collects it and checks the work itself.

## 7. More {#more}

- [README]({{readme}}): install, commands, the full config reference, Harnesses and Hosts, secrets.
- `loom help` lists every loom command. `loom pattern` shows where the repo stands.
