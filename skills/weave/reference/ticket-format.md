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
- **Size**: the Session budget. **S** fits comfortably in one Session; **M** fills most of one. **L** is a signal to split. Judge by files read and touched, test scope, and how much is unknown.
- **Risk**: **high** for auth, payments, data migrations, security, or anything production-facing; it adds a separate test author and a human review. **medium** for shared or public interfaces. **low** otherwise.
- **Tier**: model strength for the Implementer: `deep` for subtle or cross-cutting work, `standard` by default, `fast` for mechanical changes.
- **Verify**: commands run from the worktree root that exit 0 on success. Keep them targeted to this Ticket so they are fast; the full suite runs at integration.
- **Test contract**: one line per acceptance criterion naming the test and what it asserts. Written now, before any code, by the Orchestrator.
- **Source** (optional): the path of the External Ticket this Ticket takes over, such as `.scratch/<effort>/issues/12-x.md`. The dashboard then shows that issue as taken over. Never edit the source file.
- **Blocked by**: Ticket numbers in this Feature (`01, 03`) or `<feature>/<NN>` across Features.
