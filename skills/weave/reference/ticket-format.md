# Ticket format

A Ticket is Matt Pocock's local ticket (`# NN: Title`, `**What to build:**`, `**Blocked by:**`, `**Status:**`, `- [ ]` criteria) plus these bold-line fields and one section. `loom thread` enforces all of them. `**State:**` and `**Attempts:**` belong to loom; leave them out.

```markdown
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

- **Owns**: comma-separated paths or globs this Ticket may change, tests included. Anything else in the diff fails verification. Tickets whose Owns overlap run one after another, so draw Owns tight to keep parallel lanes open. Keep Owns inside one Component's paths in `.orchestrator/weave-map.md` where you can, so the Weave map shows the work in the right place.
- **Size**: the free room a Session needs, in tokens of context after its Harness's own prompt and the brief's reading: **XS** about 12k, **S** about 40k, **M** about 100k (`[run] room` changes them). **L** is a signal to split. Judge by files read and touched, test scope, and how much is unknown. **XS** is for mechanical work only (Tier `fast`, at most two paths in Owns), so small-window Harnesses such as a local model can take it; draft XS splits only when such a Harness is set up. `loom thread` checks that some Harness fits every Ticket.
- **Risk**: **high** for auth, payments, data migrations, security, or anything production-facing; it adds a separate test author and a human review. **medium** for shared or public interfaces. **low** otherwise.
- **Tier**: model strength for the Implementer: `deep` for subtle or cross-cutting work, `standard` by default, `fast` for mechanical changes.
- **Verify**: commands run from the worktree root that exit 0 on success. Keep them targeted to this Ticket so they are fast; the full suite runs at integration.
- **Test contract**: one line per acceptance criterion naming the test and what it asserts. Written now, before any code, by the Orchestrator.
- **Source** (optional): the path of the External Ticket this Ticket takes over, such as `.scratch/<effort>/issues/12-x.md`. The dashboard then shows that issue as taken over. Never edit the source file.
- **Repo** (workspace only, then required): the one repo this Ticket changes: a child's name from `[workspace] repos`, or `hub` for the hub's own files. Every Owns path then starts with that repo's folder (`northwind-infra/stacks/edge/**`), and Verify runs from that repo's worktree root, so Verify paths drop the folder (`docker compose -f stacks/edge/compose.yml config -q`). Work that touches two repos is two Tickets, the second `Blocked by` the first when it needs the first's result. A Feature may span repos.
- **Harness** (optional): pin the Implementer to one Harness profile from `config.toml` (`codex`, `opencode`, …) instead of loom's choice. `loom thread` refuses a pin that doesn't fit, and shows where every other Ticket goes.
- **Blocked by**: Ticket numbers in this Feature (`01, 03`) or `<feature>/<NN>` across Features.
- **(existing)**: end a Test contract line with `(existing)` when its test covers behaviour that is already there. Every other line's test must fail on the Feature branch without this Ticket's work; loom checks this (the can-fail check).

## Proof (only when the user said yes)

`loom thread <slug> --proofs` lists the offers with token costs. For each Ticket the user accepts:

```markdown
**Proof:**
- `npx playwright test proof/login.spec.ts`
- `python3 "$WEAVE_LOOM" compare out/orbit.csv proof/orbit-ref.csv --rtol 1e-9` (existing)

**Reference:** Kepler's third law, analytic solution
```

- **Proof**: commands that drive the app's real surface and exit 0 on success. The Prover writes the tests they run, inside Owns, so Owns must cover them. A Proof command that `compare`s numbers needs **Reference**, the source of the expected numbers, unless the line is `(existing)`.
- **Formal** (only when `[proof] formal = "ask"`): `yes` when the user accepted formal verification for this high-risk Ticket.
- **Journey** (in `spec.md`, not a Ticket): `**Journey:**` commands for one end-to-end path across the whole Feature, and `**Journey owns:**` globs for its test files. A Prover writes them once every Ticket is integrated.
