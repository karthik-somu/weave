# Start here {#what}

<!-- harness:nav -->

<!-- guide -->

## 1. What weave does

weave turns an objective into a plan of small, checkable Tickets kept in your repo, runs each Ticket in its own worker Session, and checks the work before it merges. In more words than the guide above, as {{home}} writes the commands:

- **Plan:** `{{weave}} <objective or bug report>` grills you on the objective, writes a spec, and splits it into Tickets that each fit one Session. Bare `{{weave}}` shows the Overview.
- **Act:** `{{weave_run}}` recovers interrupted work, dispatches ready Tickets, verifies them and merges them into the Feature branch.
- **Understand:** `{{unravel}}` explains how the repo is built: the Overview, one Component, one Flow, or all, at the depth you ask for. It only describes.
- **Pause:** `{{weave_pause}} ["reason"]` stops new work without stopping running work, so you can walk away for a day or a month.
- **Move:** `{{weave_move}}` takes the work to another app, or to another computer.

`{{weave_help}}` opens this page again; `{{weave_help}} <topic>` opens one section (an agent's name, `modes`, `machines`, `rules`, `loop`, `pause`, `move`, `status`, `docker` or `repos`).

## 2. A typical loop {#loop}

1. `{{weave}} add password reset`: weave reads the Weave map, asks you questions until the objective is clear, and shows a table of Tickets with their Size, Risk and the agent each will run in.
2. You approve the plan.
3. `{{weave_run}}`: weave starts a worker Session per ready Ticket, each in its own worktree. Each worker commits and writes one note.
4. weave runs the Ticket's checks and a Reviewer of another agent reads the diff. Failing work goes back for rework, at most `[gates] max_rework` times.
5. `weave merge` merges each verified Ticket into the Feature branch. When the Feature is done, you open the PR.
6. Stepping away? `{{weave_pause}} "back on Monday"`. Running Sessions finish; nothing new starts. The next `{{weave_run}}` resumes, after free checks on what changed while you were gone.

The dashboard shows it all as it happens: the Roadmap, the Board, the Weave map and this tab.

**With nobody there (an autorun).** When you approve a plan of two or more Tickets, `{{weave}}` offers to work it with nobody there: now, or saved for the end of your subscription's week. A script on this computer then builds, reviews and merges into the Feature branch, waits out each usage limit, and spends nothing beyond your subscriptions unless you allow it and give the run an amount. Its Sessions show in the app you started it from. Work that needs your review is **waiting for your review**: merged into the Feature branch already, and you can still reject it. A question only you can answer leaves its Ticket **waiting for your answer**, and the rest goes on. Nothing reaches your base branch before you have seen it. `weave autorun` shows the run, `weave settings spending` shows what keeps it within your subscriptions, and your next `{{weave_run}}` starts with the list of what waits for you.

## 3. Your agent {#harness}

<!-- harness:yours -->

## 4. Token modes {#modes}

This repo's token mode is **{{mode}}**. **Low** keeps token use down: each paid pass is offered with its estimate. **High** spends more tokens for more detail. A repo picks its mode once, on its first `{{weave}}`; `weave settings detail low` or `weave settings detail high` changes it, and so does the `token_mode = ...` line at the top of `.orchestrator/config.toml`. The mode of a **group of repos** (one folder over several git repos that belong together) applies to its repos unless one sets its own.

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
- **Gates never change:** the Reviewer of another agent, the can-fail check, Test authors for high-risk Tickets, Claims, rework limits and `weave merge` are the same in both modes.

## 5. Other agents, apps and computers {#others}

- **Agents found on this computer:** {{harnesses}}. Each has a profile in `.orchestrator/config.toml`; weave routes each Ticket to one that fits its Size, and sends the Reviewer to a different one where it can. `weave settings apps` lists them.
- **Apps:** {{hosts}}. A running app (T3 Code, Orca, herdr, Hermes kanban) starts worker Sessions you can watch; weave never starts an app itself. `[run] hosts` lists the ones weave may use.
- **Computers:** {{machines}}. Other computers can run worker Sessions. With weave installed there too, a Helper works through T3 Code, Orca or herdr: in your own terminal, `weave computers <name> --pair --through folder:PATH|github|herdr` here makes a pairing code, and `weave computers this join …` there takes it. Without weave there, herdr alone reaches it: `hc machine add <ssh target>`, then `weave computers <name>`. Headless work goes to a free one, but to a Windows PC only when a Ticket or your rule asks for it; Provers and anything you must look at stay here. Work that controls a screen goes only to a computer you labelled `computer-use`, one Session at a time. This computer keeps every record and every check.
- **How much at once:** every computer has a limit for Sessions, set from its processors and memory. `weave settings limits` shows it, and `weave settings limits sessions N` changes it.

How to call weave in each agent: <!-- harness:nav -->

<!-- harness:others -->

## 6. Pausing and resuming {#pause}

- **`{{weave_pause}} ["reason"]`** runs `weave pause`. It records the pause in `events.jsonl`, which is committed, so another computer sees it too.
- **Running Sessions are never stopped.** weave lists each one (app, agent, model, state). Where the app can deliver a message (herdr, T3 Code, Orca workers) it offers to ask them to commit and write a `NOT DONE` note now: `weave pause --checkpoint`. Native sub-agents and ACP Sessions are only listed.
- **Your own uncommitted changes** are listed by repo and never committed, stashed or reset.
- **Resuming:** `{{weave_run}}` runs `weave resume`. It reports, in one line each and with no model: branches someone else moved, Sessions that are alive, stopped or gone, new uncommitted changes, stacks that aren't running, and sign-in setting names that aren't set (names only, never values).

## 7. Moving to another app or computer {#move}

- **Another app on this computer:** `{{weave_move}} codex`. Nothing is copied: the plan is already in the repo. weave writes a short note of what only this chat holds, shows it to you, and the next `{{weave_run}}` reads it once.
- **Another computer:** `{{weave_move}} mini`, where `mini` is anything `ssh` accepts. A project has one **Live copy**, which alone approves, merges and pushes. The others are **Test copies**. weave asks what you want:
  - **Test there and go on here.** Secret files such as `.env` stay behind unless you approve them one by one.
  - **Go on there.** The new copy becomes the live one, and this one a Test copy. weave joins the work of both and checks every file first, and says when the old one is safe to delete.
  - **Build one Change there** while you go on here: you lend it, and it comes back tested. `weave copies lend` shows how far it is.
- **First:** the other computer needs Remote Login (SSH), git, Python 3.11 or later and the same weave version. Mac, Windows and Linux all work, in any direction.
- **What decides something is yours to run,** in your own terminal: weave gives you the command.
- **Keep the Live copy on the computer you mainly use.** If it is lost, `weave copies live --lost` in a Test copy makes that one live.
- **Back up what GitHub doesn't have:** `weave settings backup PLACE` chooses a folder on another disk or computer, and weave saves there by itself. `weave copies restore PLACE` lists the backups and restores one as a Test copy.
- **`weave copies`** lists the copies and how old they are. `weave copies refresh NAME` brings one up to date.

## 8. The status file {#status}

`.orchestrator/STATUS.md` is a page weave rewrites, for free, whenever it changes its state: whether weave is paused, each Feature's progress, what's done, what's running and where, what's next, what waits for you, the worktrees, each worktree's Compose stack, and which gates are on. It is gitignored and rebuilt from the Ticket files, like the dashboard. A `project-status.md` that you or another tool wrote is left alone.

## 9. Docker stacks {#docker}

When a repo has a compose file, each worktree weave makes gets its own Compose project, so two Tickets' stacks never share containers, volumes or networks: `COMPOSE_PROJECT_NAME` is `<repo>-<feature>-<NN>` (`…-canfail` for the can-fail check, `<repo>-<feature>-integration` where `weave merge` runs the suite).

- **Host ports:** Tickets whose stacks publish the same host port run one after the other. To run them together, write the port as `"${WEAVE_PORT_5432:-5432}:5432"`: weave sets `WEAVE_PORT_5432` to 5432 + 100 × each worktree's slot (the first keeps 5432), and outside weave the default applies.
- **Warnings:** a fixed `container_name`, `external: true` volumes or networks, and bind mounts outside the repo can't be separated, so Tickets using them run one at a time.
- **Data stays:** `weave merge` stops a stack with `docker compose down`, never `-v`. Left-over volumes are listed in `STATUS.md`; `weave merge --remove-volumes <project>` removes one project's volumes after you say yes.
- **Off switch:** `[runtime] isolate` set to false keeps stacks as they were before v0.20. No `docker` command: all of this is skipped.

## 10. Several repos {#repos}

A project made of several repos lives in one parent folder, the **group of repos**: a git repo, with each repo a gitignored folder inside it that keeps its own remote. Each repo keeps its own Tickets and Weave map in its own `.orchestrator/`, so you can work inside one without the rest. The group keeps its own Tickets, and reads the others' status when you ask. When weave sees a repo pointing at a sibling (`../api` in a compose file, a `file:../shared` dependency), `weave status` names it and `weave settings repos plan` prints the moves. The plan moves each repo's worktree folder with it and repairs its worktrees. `weave settings repos plan --apply` runs it only after your yes, refuses while a repo has uncommitted changes or a running Session, and never runs `git init` or pushes.

- **Work across repos** is a task of the group: one Feature in each repo, and their order. A part can't start until the one before it is merged. You close the task.
- **Larger work in one repo** can get a Lead: a session of its own that you can open and talk to. weave shows the cost and asks first. You approve every plan; a Lead never does.
- **One session manages a repo or Area at a time.** Another can look, but not start work, until the first has stopped.
- **Pausing** in the group's folder covers every repo; in one repo, only that one. A Move always takes the whole group.
- **Public or shared repos:** weave asks before a record is committed there, and can keep it on this computer only.
- **A group made before v0.27** keeps all records in the group's repo and works as before. `weave settings repos records` shows how each repo would get its own, and changes nothing until you say yes.

## 11. House rules {#rules}

- **State changes only through `weave`.** Never edit files under `.orchestrator/` by hand; weave's skills and workers change state only with weave commands.
- **Pausing never stops a Session;** it only stops new ones starting.
- **One folder per project:** a project with several repos keeps them in one group folder (ADR-0026).
- **Rebuilt files:** `STATE.json`, `STATUS.md` and the dashboard are rebuilt by weave from the Ticket files and events, and are gitignored. Edits to them are lost.
- **Plans weave didn't write are read-only.** Issues from your own tracker show as External plans; a Ticket that takes one over points to it and leaves it untouched.
- **Workers never run weave.** They commit and write one note file; weave collects it and checks the work itself.

## 12. More {#more}

- [README]({{readme}}): install, commands, the full config reference, agents and apps, secrets.
- `weave help --all` lists every command; `loom` works too, as a second name for `weave`. `weave status` shows where the repo stands.
