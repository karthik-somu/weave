# Machines are reached through herdr; loom keeps the record and places work by default

**Status:** accepted and built in v0.21, with a trial on a real second computer still to come (decided in a grilling session on 2026-12-18). Amended 2026-12-20: a brief's own weave files go to the worker as redacted copies; a computer-use terminal is closed before its lock is released; `loom wait` never starts a Session (ADR-0024). Details are in `docs/proposals/machines.md`. Evidence is in `docs/research/herdr.md` (Machines) and `docs/research/skydive.md`. Extended by ADR-0033 (2026-12-23) for Windows workers, from v0.26. Amended by ADR-0043 (2026-12-28), from v0.31: Machines can also be reached without herdr, and code can travel through GitHub or a shared folder. This extends ADR-0018 and ADR-0019: Hosts still carry Sessions, and loom still keeps the record and every gate.

People have more than one computer on their network, and some work needs a screen of its own. Computer-use agents (Codex · GPT-6.3 Astra with `computer_use`, Claude Code's `computer-use` server) take over the screen they run on, and only one Session can control a screen at a time. Running them on the main machine takes it away from the user. herdr-core (`hc`) can already start, watch and steer terminals on other machines over SSH (`hc machine add`, `hc run --on`).

**So a Machine is a computer that herdr reaches. loom sends Sessions to Machines and brings their work back. The main machine keeps all weave state and every gate. Where a Ticket runs is decided by a pin, then the user's rules, then fixed defaults.**

## Reaching Machines

- **herdr only.** Remote Sessions go only through herdr. Any Harness hc can run in a terminal works on any Machine. OpenCode's `machine` workers and Codex's `app-server --remote` are not used.
- **The user adds Machines.** The user runs `hc machine add`, and loom only reads `hc machine ls`. loom never adds a Machine, logs in to one or updates one. It points to the hc command instead.
- **`loom frame <machine>`** checks which Harnesses are installed there with `hc exec --on` and writes that Machine's entry in `config.toml`. The user sets its labels (such as `computer-use`) and `computer_use = true` on the Harness profiles that can use the computer. loom never guesses either.
- **The main machine keeps the record.** `.orchestrator/`, Claims, `collect`, the Reviewer choice, the can-fail check, `bind` and the dashboard stay on the machine running `/weave-run`. A worker holds only a worktree and one note file (ADR-0019).

## Moving code

- **Git over the SSH that hc already uses.** loom keeps one clone per repo on each worker, under `~/.weave/clones/<repo>-<short hash>`. The main machine `git push`es the Ticket's branch into it, makes the worktree there, and `git fetch`es the commits back. Workers never need to reach the main machine. Machines added with `--via` (no plain SSH) can't take coding Tickets in v0.21.
- **Nothing untracked is copied.** loom runs the Ticket's setup commands on the worker and copies none of the local files git doesn't track (ADR-0016). A per-Machine `copy = [...]` list in `config.toml`, set only by the user, is the only way to send one. The weave files a brief names (Ticket, spec, guides, skills) do go, as redacted copies in the worktree's ignored `.weave/brief/`, since a worker can't open them here. A worker that needs a secret stops and asks, and the user moves it. (A Move, ADR-0031, does copy them: the user starts it for one named computer.)
- **Collecting.** `loom wait` reads the worker's note with `hc file read --on` and its state with `hc get <machine>/<terminal> --json`, at no token cost. On `DONE`, loom fetches the branch back and runs the usual checks.
- **Cleanup.** `bind` closes the Ticket's remote terminals (`hc kill` and `hc rm`) and removes the remote worktree. The clone stays.

## Computer use

- **A property of the Ticket.** At planning, `/weave` adds `**Needs:** computer-use` (about five tokens) when a criterion needs a GUI. Such a Ticket goes only to a Machine labelled `computer-use` with a Harness profile that has `computer_use = true`. The order of the user's `prefer` list decides between Harnesses.
- **Tools only where needed.** loom launches every other Ticket with the computer-use tools off: `--disable computer_use` for Codex, and no `computer-use` server for Claude Code. So coding Sessions never carry those tool definitions. The user's own Harness settings are not changed.
- **One per Machine.** loom holds a per-Machine lock while a computer-use Session runs. If every computer-use Machine is busy, the Ticket stays READY and loom says why in one sentence. `/weave-run` dispatches it when the lock frees.
- **No commits needed** for a computer-use Ticket none of whose criteria ask for a code change. A `DONE` note with evidence is accepted. Planning marks which kind each Ticket is.
- **Evidence is text first.** The worker saves at most 3 screenshots (10 in high mode, ADR-0021) in `.weave/evidence/` and names each one in its note next to the criterion it shows. The Reviewer, on another Harness and without computer use, opens a screenshot only for a criterion that can't be judged from text.
- **People approve.** Remote Sessions start in the Harness's normal permission mode, never with bypass flags. Approval prompts show as `blocked` in herdr. `loom wait` reports "stopped, waiting at its prompt on <machine>".
- **Skydive** (the ChatGPT macOS app's computer-use mode) has no CLI or API, so it gets only the `manual` route until one ships.

## Where a Ticket runs

1. **A pin** on the Ticket: `**Machine:** <name>`.
2. **The user's rules** in `config.toml` under `[placement]`. Each key is a role or a `Needs` value, and each value is a Machine, `main` or `workers`, for example `prover = "main"` or `needs.gpu = "tower"`. Rules written as prose in plans or ADRs don't count, because reading them would cost tokens on every dispatch.
3. **The defaults:**
   - **Headless work** (Implementers, Test authors, Reviewers) goes to a free worker with a capable Harness, or to the main machine at once if none is free. `implementer = "workers"` makes it wait instead.
   - **Provers, journey Provers and `**Needs:** you-look` Tickets** run on the main machine, so the user can see them and give feedback. At planning, `/weave` adds `you-look` when a criterion says the user confirms something by sight.
   - **Computer use plus `you-look`** runs on a computer-use worker, and loom says how to watch it ("open Screen Sharing to mini"). It runs on the main machine only if the user labelled the main machine `computer-use`.
   - **The main machine** runs at most 2 Sessions at once by default (`[machine.main] cap`). Headless work that fell back to it counts toward that limit.

Placement changes only *where* a Ticket runs. Dependency order and readiness still decide which Ticket starts next. Planning shows each Ticket's Machine and why, for example "mini (headless, default)".

## Failures and display

- **An offline Machine**, or one in `needs_login`, is skipped at dispatch, with one sentence saying so and pointing to `hc machine login <name>`.
- **A worker that drops off** mid-Session is shown as "unreachable", not ended, because hc terminals keep running there. Only `session_timeout` pauses the Ticket.
- **Display.** The dashboard's Agents tab and `/unravel` show "<machine> · <Harness> · <model>" for each Session, and which Machines hold a computer-use lock.

With no Machines in `config.toml`, nothing changes, so `DESIGN.md`'s off-switch rule needs no switch.

## Considered options

- **OpenCode machine workers or Codex's remote app-server as routes too.** Each has its own setup and auth, and Codex marks its route experimental. herdr runs any Harness, and weave already uses it as a Host.
- **Push branches through GitHub.** It needs network access and puts unfinished branches on GitHub.
- **Workers fetch from the main machine.** It needs SSH from each worker back to the hub, which herdr doesn't set up.
- **A shared drive.** It is slow, and git worktrees on network drives can break.
- **Copy the worktree's untracked files to workers.** That would move secrets such as `.env` to other computers without anyone deciding to.
- **A computer-use role or Tier.** "Needs a screen" is a separate question from who does the work and how strong a model it needs. A `Needs` line can also carry `gpu`, `windows` or `you-look`.
- **Computer-use tools on in every Session.** Their tool definitions would cost context in every coding Session.
- **Building a Skydive route now.** There is nothing to drive: no CLI, API or SDK, and no way to tell when it has finished.
- **Wait for a worker when none is free.** It keeps the main machine clear, but leaves work idle. It is available as a rule.
- **Batch `you-look` Tickets** so the user is asked once. It delays work, so placement stays separate from order.
