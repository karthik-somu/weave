# The Orchestrator is a chain of resumable Sessions, not a background process

**Status:** accepted (2026-11-25)

There is no long-running orchestrator process. Every invocation of the skill reconstructs its picture of the project from `.orchestrator/` and git, does a bounded amount of work, and writes everything back before ending. We chose this over a daemon because it works identically in every Harness (including subscription plans with no background execution), has nothing to install or keep alive, and makes "repo is the source of truth" structurally true rather than a convention. Scheduled waking, if added later, is just another way of starting a Session.
