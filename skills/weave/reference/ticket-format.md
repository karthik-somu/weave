# Ticket format

A Ticket is Matt Pocock's local ticket (`# NN: Title`, `**What to build:**`, `**Blocked by:**`, `**Status:**`, `- [ ]` criteria) plus these bold-line fields and one section. `weave review plan` enforces all of them. `**State:**` and `**Attempts:**` belong to weave; leave them out, and the same goes for `**Provisional:**`, `**Rejected:**`, `**Fixes:**` and `**Last try:**`.

```markdown
**Type:** code

**Owns:** src/auth/login.ts, src/auth/login.test.ts, src/auth/forms/**

**Size:** S

**Risk:** low

**Tier:** standard

**Verify:**
- `npm test -- src/auth/login`
- `npm run typecheck`

## Test contract

- `login.test.ts › rejects empty password`: submitting with no password shows the error and sends no request.
- `login.test.ts › redirects on success`: a 200 response navigates to /dashboard.
```

## Fields

- **Type**: what the work is made of: `code`, `infra`, `data` or `doc` (ADR-0020), or a list such as `code, infra`. Name every Type of the Components Owns covers (the Weave map's Type column); `weave review plan` warns when Owns reaches a Component of a Type the line leaves out. The Type decides the Test contract lines the Ticket needs, below, and its shape on the Graph.
- **Owns**: comma-separated paths or globs this Ticket may change, tests included. Anything else in the diff fails verification. Tickets whose Owns overlap run one after another, so draw Owns tight to keep parallel lanes open. Keep Owns inside one Component's paths in `.orchestrator/weave-map.md` where you can, so the Weave map shows the work in the right place.
- **Size**: the free room a Session needs, in tokens of context after its agent's own prompt and the brief's reading: **XS** about 12k, **S** about 40k, **M** about 100k (`[run] room` changes them). **L** is a signal to split. Judge by files read and touched, test scope, and how much is unknown. **XS** is for mechanical work only (Tier `fast`, at most two paths in Owns), so small-window agents (the AI that does the work) such as a local model can take it; draft XS splits only when such an agent is set up. `weave review plan` checks that some agent fits every Ticket.
- **Risk**: **high** for auth, payments, data migrations, security, or anything production-facing; it adds a separate test author and a human review. **medium** for shared or public interfaces. **low** otherwise.
- **Tier**: model strength for the Implementer: `deep` for subtle or cross-cutting work, `standard` by default, `fast` for mechanical changes.
- **Verify**: commands run from the worktree root that exit 0 on success. Keep them targeted to this Ticket so they are fast; the full suite runs at integration.
- **Test contract**: one line per acceptance criterion naming the test and what it asserts. Written now, before any code, by the Orchestrator.
- **Source** (optional): the path of the External Ticket this Ticket takes over, such as `.scratch/<effort>/issues/12-x.md`. The dashboard then shows that issue as taken over. Never edit the source file.
- **Area** (weave writes it): under a group of repos whose repos keep their own records, the Area whose files the Ticket changes.
- **Repo** (only in a workspace from before v0.27, then required; elsewhere leave it out, since a Ticket changes the repo its record is in): the one repo this Ticket changes: a child's name from `[workspace] repos`, or `hub` for the group folder's own files. Every Owns path then starts with that repo's folder (`northwind-infra/stacks/edge/**`), and Verify runs from that repo's worktree root, so Verify paths drop the folder (`docker compose -f stacks/edge/compose.yml config -q`). Work that touches two repos is two Tickets, the second `Blocked by` the first when it needs the first's result. A Feature may span repos.
- **Harness** (optional): pin the Implementer to one agent profile from `config.toml` (`codex`, `opencode`, …) instead of weave's choice. `weave review plan` refuses a pin that doesn't fit, and shows where every other Ticket goes.
- **Needs** (only when `weave status` prints `machine` lines): what the work needs of the computer it runs on, a comma list. `computer-use` when a criterion can only be checked through a GUI; `you-look` when a criterion says the user confirms something by sight; `windows` when it can only be built or tested on Windows (it then runs on a Windows Machine, and weave runs its Verify and Proof commands there with Git for Windows' `sh`, so write them for that: `python`, not `python3`, and no `$WEAVE_LOOM`); any other word (`gpu`) must be a Machine's label or have a `needs.<word>` rule.
- **Hold** (optional): why the Ticket needs the user there, such as `it sends the newsletter`. It, and every Ticket that builds on it, stays out of an autorun (weave works through approved work with nobody there; [queue.md](queue.md)). `/weave-run` ignores the line.
- **Pictures** (optional): image files in this repo, comma-separated, that show how the result should look. The Implementer and the Reviewer both get them.
- **Machine** (optional): pin the Ticket to one Machine, `main` or `workers`, only when the user asks for it.
- **Verify: evidence**: write `**Verify:** evidence` in place of commands on a `computer-use` Ticket none of whose criteria ask for a file change, and leave Owns out. Its Test contract lines say what must be seen. A `DONE` note with evidence then needs no commits, and the Reviewer judges the evidence.
- **Migrates** (written by `weave migrate --tickets`): `move` or `links`. The brief then gives the worker the one weave command that does the mechanical part.
- **A Ticket in an Area** (`status` prints `areas ·`): Type `doc`, with Owns inside one Area's folder (`pricing/**`), so it is filed there when the Feature is done. In a `product` or `study` Area it is verified when the free Decision checks pass on its branch and the user has answered each Decision it proposed.
- **Change** (weave writes it when you leave it out): which Change of its Feature the Ticket is in, a number. No line means the first. Write it only to plan two Changes at once ([changes.md](changes.md)).
- **Blocked by**: Ticket numbers in this Feature (`01, 03`) or `<feature>/<NN>` across Features.
- **Checks by Type** (`[verify] by_type = true`, the default): the Test contract needs at least one line for each Type listed. Start a line with its Type; an untagged line is a code test.
  - **code**: a test, as above, with the can-fail check.
  - **infra**: `- infra: \`terraform validate\`: the new module is valid.` A check command in backticks (`terraform validate` or `plan`, `docker compose config -q`, a smoke check), listed in Verify too so weave runs it. Mark it `(existing)` when the command can't fail before the change; the can-fail check runs on the rest.
  - **data**: `- data: \`pytest tests/test_migrations.py\`: 0042 runs up and down on a scratch database.` A migration test that runs up and down on a scratch database.
  - **doc**: `- doc: the runbook covers restore from backup, step by step.` The Reviewer's verdict against this line and the acceptance criteria is the check. A doc-only Ticket may have no Verify commands. **Sign-off:** `<person>` (optional) makes the Ticket wait for that person's `weave review accept <ID>`, even under `autonomy = "autonomous"`.

  With `by_type = false`, every Ticket is checked as before v0.16 (a test for every criterion); the Type line is still drawn.
- **(existing)**: end a Test contract line with `(existing)` when its test covers behaviour that is already there. Every other line's test must fail on the Feature branch without this Ticket's work; weave checks this (the can-fail check).

## Proof (only when the user said yes)

`weave review plan <slug> --proofs` lists the offers with token costs. For each Ticket the user accepts:

```markdown
**Proof:**
- `npx playwright test proof/login.spec.ts`
- `python3 "$WEAVE_LOOM" compare out/orbit.csv proof/orbit-ref.csv --rtol 1e-9` (existing)

**Reference:** Kepler's third law, analytic solution
```

- **Proof**: commands that drive the app's real surface and exit 0 on success. The Prover writes the tests they run, inside Owns, so Owns must cover them. A Proof command that `compare`s numbers needs **Reference**, the source of the expected numbers, unless the line is `(existing)`.
- **Formal** (only when `[proof] formal = "ask"`): `yes` when the user accepted formal verification for this high-risk Ticket.
- **Journey** (in `spec.md`, not a Ticket): `**Journey:**` commands for one end-to-end path across the whole Feature, and `**Journey owns:**` globs for its test files. A Prover writes them once every Ticket is integrated.

## Shared context (ADR-0034)

In a group of repos, put a fact that workers in several repos need in `SHARED.md` with `weave share-fact "<fact>"`, never by hand; when it is full, suggest lines to cut and let the user decide. For a repo or Area whose work isn't code (marketing, research) and that has no `SPECIALTY.md`, offer to draft one: how the field works, skills, preferred Tier, what a Reviewer checks, at most 60 lines. Write it only on the user's yes. A `SPECIALTY.md` above a Ticket's files names the Tier to prefer.
