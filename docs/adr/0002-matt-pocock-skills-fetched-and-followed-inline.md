# Outside skills are fetched on use and followed inline, not invoked or bundled

**Status:** accepted (2026-11-25)

Most of the skills weave relies on set `disable-model-invocation: true`, so a model can't call them through a Harness's skill tool. That covers Matt Pocock's `mattpocock/skills` (`to-spec`, `to-tickets`, `implement`, `handoff`, `wayfinder`, `triage`, `grill-with-docs`, …) and the test and verification skills from `cursor/plugins`: Lauren Tan's `pstack` and Cursor's `cursor-team-kit` and `cli-for-agent`. Instead, `loom fibre` downloads the one skill a phase needs from its source at `@main`, caches it by commit SHA (refreshed at most every 24h), and the agent reads its `SKILL.md` and follows it as instructions. A bare name means Matt's skill. A `<plugin>:<skill>` name, such as `pstack:blast-radius`, means that plugin's folder in `cursor/plugins`. This keeps the skills current, works in any Harness, and loads only the one skill a step needs. Briefs name only the skills that apply to that Ticket, and nothing lists the whole catalogue.

weave must also work with no network at all, as in controlled environments with no access to GitHub. The lookup order is:

1. A **Skill pack** set in `[fibre] pack`. It always wins, so a controlled environment gets the same version every time.
2. The network, unless `[fibre] offline = true`. It is tried with a short probe, and a failure stops further tries for an hour.
3. The cache.
4. A locally installed copy.
5. weave's own short stand-in (`skills/weave/reference/fallback/`), which the agent declares in its handover or reply.

Every skill a brief can name has a stand-in, and a test enforces this. The source used is recorded and shown on the Verification tab.

Considered options:
- **Vendoring full copies into weave.** It works offline with no setup, but weave would become a mirror to keep in sync with three upstreams, and users would get stale skills by default. A Skill pack gives the same offline result as the user's own copy, made on demand, with the MIT notices kept.
- **Requiring users to install the plugins.** That ties weave to one Harness's plugin system, and it still fails where the plugin source can't be reached.
