# Each repo keeps its own record, and the Hub points to it

**Status:** accepted, to be built in v0.27 (decided in a grilling session on 2026-12-23). Details are in `docs/proposals/hubs-and-leads.md`. This replaces the Hub-only record of ADR-0011 (decision 5) and amends ADR-0004 and ADR-0006.

ADR-0011 put every Ticket in the Hub, so that Child repos stayed free of weave files and one Feature could span repos. In use, that has two costs. Work inside a Child repo depends on the Hub, and `/weave-run` there acts on every repo's Tickets. And the Hub fills up with the tasks of every folder under it.

**So every git repo holds the record of its own work. The Hub has its own tasks, plus the path to each Child repo's record.**

## Decisions

**1. Where does a task live?** In the record of the git repo it changes. An Area that is only a folder uses the record of the repo that contains it, and its tasks are marked with the Area.

**2. Does the Hub copy status?** No. It stores the path, and loom reads the status when the user asks or opens the dashboard. Two copies of one fact would drift apart.

**3. How does work span repos?** A Hub task lists one part per repo, with its path and the order. Each part is an ordinary Feature in its own repo. A part that must wait shows as waiting, and loom won't start it from the Hub or from its repo until the earlier part is done. The Hub task is done when every part is finished and any check the user set across the repos passes. The user closes it.

**4. Who may manage a repo?** One managing Session per repo or Area at a time. A second one is told who has it, and can look but not start work. If the first has stopped, the second can take over.

**5. Are records committed?** Yes, by default, so they travel with the repo. For a public or shared repo loom asks first, and can keep them out of git, because anyone who can read the repo could read its plans.

**6. Settings and limits.** The Hub's settings are the default, and a Child repo can override any except the shared limits on Sessions. A Child repo cloned alone uses its own settings and weave's defaults.

**7. Maps.** Each repo has its own detailed Weave map. The Hub's is an overview, with one box per repo or Area and the links between them.

**8. Pause and move.** A pause in the Hub covers everything under it. A pause in a Child repo covers that repo. A Move always takes the whole Hub.

**9. Existing Hubs** are moved by one command that shows its plan and runs only on a yes. Until then they work as they do now.

## Consequences

- A Child repo cloned without its Hub keeps its tasks and works on its own.
- Child repos now hold `.orchestrator/`, which ADR-0011 set out to avoid.
- A Move's Split record (ADR-0031) has to cover several records. Rejoin (ADR-0032) is built after this, so that it is built once.

## Considered options

- **One record in the Hub, with each Session limited to its repo.** Less to build, and one place to look. The user wants sub-folder tasks out of the Hub, and Child repos that work without it.
- **Copy each repo's status into the Hub.** Faster to show, but wrong as soon as someone works in the Child repo.
- **A record per folder.** An Area isn't a git repo, so its record would have no history of its own.
