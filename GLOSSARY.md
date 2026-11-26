# weave

A harness-agnostic skill that turns high-level objectives into verified code through tickets that live in the repo. The repo, not the conversation, holds all progress.

## Language

**Orchestrator**:
The role that plans, dispatches, verifies and integrates Tickets. It is the only role that may mark a Ticket verified or integrated.
_Avoid_: coordinator, manager, lead agent

**Ticket**:
One independently executable and verifiable unit of work, sized to fit one Session.
_Avoid_: task, work unit, job, issue

**Session**:
One bounded run of one agent in one harness. It starts and ends; it holds no state that isn't written back to the repo.
_Avoid_: conversation, chat, run

**Harness**:
The agent environment a Session runs in (Claude Code, Codex, Cursor, OpenCode, Hermes).
_Avoid_: provider, platform, environment, IDE

**Feature**:
A coherent objective that has been broken into Tickets, with its own spec and feature branch.
_Avoid_: epic, milestone, project

**Claim**:
An agent's live assertion that it is working a Ticket right now, kept fresh by a heartbeat. A Claim is a fact about an agent, not a Ticket state.
_Avoid_: assignment, dispatch, lock

**Checkpoint**:
A recorded snapshot of a Ticket's progress (work done, git ref, test results, next steps) sufficient for a fresh Session to resume it.
_Avoid_: save point, snapshot

**Handover**:
The structured report an Implementer leaves when its Session ends, whether the Ticket is finished or not.
_Avoid_: summary, hand-off note, completion report

**Test contract**:
The named test cases and verification commands the Orchestrator attaches to a Ticket before any implementation starts.
_Avoid_: test plan, verification requirements

**Tier**:
An abstract model strength (`deep`, `standard`, `fast`) that a Harness maps to a concrete model.
_Avoid_: model, model class

**Implementer**:
The sub-agent that carries out one Ticket inside its own Session.
_Avoid_: worker, sub-agent (as a role name), coder

**Reviewer**:
An independent sub-agent, with a fresh context, that checks an Implementer's work against the Ticket.
_Avoid_: verifier, checker, QA agent

**Weave map**:
The architecture picture of a repo: its Components, built or planned, and how they connect. Tickets in flight are shown on the Components they touch.
_Avoid_: map (on its own; a wayfinder map is a plan), diagram, architecture graph (the Graph is the Ticket dependency picture)

**Component**:
One named part of the codebase on the Weave map, with a one-line purpose and the paths it covers (none yet if it is only planned).
_Avoid_: module, service, layer, box

**External plan**:
A plan that lives outside weave and that weave only displays, such as a wayfinder effort in Matt Pocock's local tracker or a repo's own progress docs. Weave never edits it.
_Avoid_: imported plan, legacy plan, Feature (a Feature is weave's own)

**External Ticket**:
One issue in an External plan. It keeps the status its source gives it; weave can take it over by creating a Ticket that links back to it.
_Avoid_: imported ticket, issue (on its own)
