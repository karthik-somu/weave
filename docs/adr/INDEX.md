---
code: ADR
kind: feature
summary: One file per architecture decision (ADR).
generated: weave
---
# Architecture decisions

## Contents
| File | Summary | By | Status |
|---|---|---|---|
| 0001-resumable-sessions-not-a-daemon.md | The Orchestrator is a chain of resumable Sessions, not a background process | human | accepted |
| 0002-matt-pocock-skills-fetched-and-followed-inline.md | Outside skills are fetched on use and followed inline, not invoked or bundled | human | accepted |
| 0003-state-changes-only-through-the-loom-script.md | All state changes go through the `loom` script | human | accepted |
| 0004-ticket-files-are-canonical-state-is-derived.md | Ticket files and the event log are canonical; STATE.json is a derived index | human | accepted |
| 0005-dispatch-tiers-by-harness-capability.md | Dispatch adapts to Harness capability in three tiers | human | accepted |
| 0006-map-and-dashboard-from-static-files.md | Map and dashboard are rendered from static files, with no local server | human | accepted |
| 0007-external-plans-are-read-only.md | Weave only displays plans it didn't create | human | accepted |
| 0008-unravel-describes-and-is-separate-from-acting.md | Unravel only describes, and understanding is separate from acting | human | accepted |
| 0009-high-risk-tests-written-up-front-by-a-separate-author.md | High-risk Tickets have their tests written up front by a separate author | human | accepted |
| 0010-proofs-are-opt-in-per-ticket-with-a-cost-shown-up-front.md | Proofs are opt-in per Ticket, chosen during planning with a cost shown up front | human | accepted |
| 0011-workspace-mode-one-hub-holds-weave-state-for-child-repos.md | Workspace mode: one hub repo holds all weave state for its child repos | human | accepted |
| 0012-lenses-drawn-by-a-vendored-renderer-in-the-browser.md | Lenses are drawn by a vendored renderer in the browser, never by a model or a public service | human | accepted |
| 0013-impact-is-described-by-unravel-and-checked-by-weave-run.md | Impact is described by unravel and turned into a Release checklist by weave-run | human | accepted |
| 0014-one-context-file-per-component-routed-by-a-context-index.md | One Context file per Component, routed by a Context index, so agents load only what a task needs | human | accepted |
| 0015-greenfield-projects-get-a-folder-and-context-file-per-component.md | Projects weave builds from scratch get a folder and an in-place Context file per Component | human | accepted |
| 0016-worktree-setup-reuses-harness-files.md | Worktree setup reuses harness files, and loom runs them itself | human | accepted |
| 0017-links-code-cant-find-are-proposed-by-a-model-and-kept-only-with-checked-citations.md | Links code can't find are proposed by a model and kept only with checked citations | human | accepted |
| 0018-one-repo-dispatches-to-many-harnesses.md | One repo dispatches to many Harnesses, through Hosts and ACP, chosen by loom | human | accepted |
| 0019-hosts-carry-sessions-loom-keeps-the-record.md | Hosts carry Sessions; workers write one note; loom keeps the record and the gates | human | accepted |
| 0020-component-types-and-a-deployment-picture.md | Components have a Type; where they run is a Deployment picture of its own | human | accepted |
| 0021-token-modes-set-defaults-never-gates.md | A token mode sets defaults for the optional passes, never the gates | human | accepted |
| 0022-the-welcome-is-pre-written-and-opens-in-the-browser.md | The welcome is pre-written, filled in by loom and opened in the browser, never generated | human | accepted |
| 0023-machines-through-herdr-and-default-placement.md | Machines are reached through herdr; loom keeps the record and places work by default | human | accepted |
| 0024-a-safe-pause-a-derived-status-file-and-checks-on-resume.md | A safe pause, a derived status file, and free checks on resume | human | accepted |
| 0025-runtime-isolation-per-worktree.md | Runtime isolation per worktree: Compose project names, a port rule, warnings, and cleanup that keeps data | human | accepted |
| 0026-a-multi-repo-project-lives-in-one-parent-folder.md | A project with several repos lives in one parent folder, which is the hub; weave recommends the move and makes it only on a yes | human | accepted |
| 0027-free-hygiene-checks-on-trackers-and-hub-docs.md | Free hygiene checks on trackers and hub docs | human | accepted |
| 0028-decisions-live-in-areas.md | Decisions live in Areas, one home each, cited by id everywhere else | human | accepted |
| 0029-decisions-are-recorded-by-loom-and-accepted-by-a-person.md | Decisions are recorded by loom from a block and accepted only by a person | human | accepted |
| 0030-areas-from-day-one-and-offered-as-a-project-grows.md | Areas from day one, and offered as a project grows | human | accepted |
| 0031-work-in-progress-moves-by-a-command-the-user-runs.md | Work in progress moves to another app or computer by one command the user runs | human | accepted |
| 0032-two-changed-copies-rejoin-ticket-by-ticket.md | Two copies that both changed rejoin one way, Ticket by Ticket | human | accepted |
| 0033-windows-workers-through-herdrs-connection.md | Windows workers get their commits through herdr's connection, and Windows Tickets are checked there | human | accepted |
| 0034-shared-context-reaches-workers-through-briefs.md | Shared context and Specialties reach workers through loom's briefs, not through a Harness's own files | human | accepted |
| 0035-each-repo-keeps-its-own-record-and-the-hub-points-to-it.md | Each repo keeps its own record, and the Hub points to it | human | accepted |
| 0036-a-coordinator-runs-the-hub-and-leads-run-larger-work.md | A Coordinator runs the Hub, and Leads run larger work in one repo or Area | human | accepted |
| 0037-an-unattended-run-goes-on-past-reviews-provisionally.md | An unattended run goes on past the user's reviews, provisionally | human | accepted |
| 0038-a-script-runs-the-queue-and-a-timer-starts-it.md | A script runs the queue, and a timer starts it | human | accepted |
| 0039-work-goes-to-the-allowance-most-likely-to-lapse.md | Work goes to the Allowance most likely to lapse, and never beyond a subscription | human | accepted |
| 0040-loom-merges-into-main-only-where-the-user-switched-it-on.md | loom merges into the base branch only where the user switched it on | human | accepted |
| 0041-weave-runs-on-mac-windows-and-linux-and-projects-move-between-them.md | weave runs on Mac, Windows and Linux, and projects move between them | human | accepted |
| 0042-weave-is-installed-from-a-release-made-for-each-system.md | weave is installed from a release made for each system, and updated only by the user | human | accepted |
| 0043-another-computer-is-worked-by-weaves-own-helper.md | Another computer is worked by weave's own helper, and code reaches it through GitHub, a shared folder or herdr | human | accepted |
| 0044-paid-use-only-when-the-user-allows-it-and-weave-stays-in-the-users-app.md | Nothing is spent beyond the subscription unless the user allows it, and weave works in the app the user started from | human | accepted |
| 0045-a-feature-lasts-and-each-round-of-work-on-it-is-a-change.md | A Feature lasts, and each round of work on it is a Change | human | accepted |
| 0046-one-task-list-read-from-where-things-are.md | One Task list, read from where things are | human | accepted |
| 0047-a-project-has-one-live-copy-and-the-others-are-for-testing.md | A project has one Live copy, and its other copies are for testing | human | accepted |
| 0048-what-past-work-shows-is-kept-as-numbers-under-hashes.md | What past work shows is kept as numbers under hashes, apart from project paths | human | proposed |
| 0049-what-the-cost-estimate-of-a-ticket-or-feature-is.md | What the cost estimate of a Ticket or Feature is, since weave records none | human | proposed |
| 0050-a-command-has-one-plain-name-turned-into-its-old.md | A command has one plain name, turned into its old one before any guard looks | human | proposed |
| 0051-one-question-at-a-terminal-stands-for-the-second-run.md | One question at a terminal stands for the second run | human | proposed |
| 0052-what-weave-made-for-a-test-is-listed-before-it.md | What weave made for a test is listed before it is made, and only the list decides what goes | human | proposed |
| 0053-weave-settings-changes-a-guarded-switch-only-through-its-own.md | `weave settings` changes a guarded switch only through its own command | human | proposed |
| 0054-weave-settings-changes-a-guarded-switch-behind-the-same-guard.md | `weave settings` changes a guarded switch behind the same guard as before | human | proposed |
| 0055-a-telegram-message-carries-the-ticket-s-title-as-approved.md | A Telegram message carries the Ticket's title as approved, and no other project text | human | proposed |
| 0056-a-backup-is-a-folder-of-contents-under-their-fingerprints.md | A backup is a folder of contents under their fingerprints, and gets its name only when it is whole | human | proposed |
| 0057-a-backup-on-another-computer-is-made-here-first-and.md | A backup on another computer is made here first, and checked there by backup.py's own code | human | proposed |
| 0058-backup-schedule-state-lives-under-weave-backup-and-renewed-check.md | Backup schedule state lives under ~/.weave/backup and renewed check dates live in a checked.txt sidecar | human | proposed |
| 0059-which-backups-are-the-newest-seven-follows-the-order-they.md | Which backups are the newest seven follows the order they were made, not their dates | human | proposed |
| 0060-a-restored-copy-keeps-its-worktrees-inside-its-own-folder.md | A restored copy keeps its worktrees inside its own folder | human | proposed |
| 0061-which-backups-are-the-newest-seven-follows-the-order-they.md | Which backups are the newest seven follows the order they were made, also for ones made by hand | human | proposed |
| 0062-backup-schedule-state-lives-under-weave-backup-with-sidecar-files.md | Backup schedule state lives under ~/.weave/backup, with sidecar files beside a backup | human | proposed |
| 0063-backup-schedule-state-lives-under-weave-backup-and-a-backup.md | Backup schedule state lives under ~/.weave/backup, and a backup's sidecar files stand in when it can't be saved | human | proposed |
| 0064-a-restore-runs-no-git-hooks-and-refuses-a-link.md | A restore runs no git hooks and refuses a link that leads into .git | human | proposed |
| 0065-every-repo-of-a-restored-copy-keeps-its-worktrees-inside.md | Every repo of a restored copy keeps its worktrees inside the copy | human | proposed |
| 0066-a-restore-writes-links-last-and-checks-them-on-the.md | A restore writes links last and checks them on the disk | human | proposed |
| 0067-a-model-suggestion-is-carried-out-with-weave-settings-model.md | A model suggestion is carried out with `weave settings model AGENT OLD NEW` | human | proposed |
| 0068-weave-suggests-only-a-model-of-the-same-agent.md | weave suggests only a model of the same agent | human | proposed |
| 0069-a-feature-s-cost-or-estimate-is-unknown-when-any.md | A Feature's cost or estimate is unknown when any of its finished Tickets lacks it | human | proposed |
| 0070-the-installer-puts-weave-and-loom-in-local-bin-and.md | The installer puts `weave` and `loom` in ~/.local/bin, and only takes away programs that carry its own mark | human | proposed |
| 0071-the-telegram-token-goes-to-the-system-s-password-store.md | The Telegram token goes to the system's password store or a private file, and only straight to Telegram | human | proposed |
| 0072-an-install-still-succeeds-when-weave-and-loom-can-t.md | An install still succeeds when `weave` and `loom` can't be written | human | proposed |
| 0073-the-dashboard-s-settings-tab-is-built-by-python-into.md | The dashboard's Settings tab is built by Python into state.js and cleaned of secrets | human | proposed |
| 0074-a-trial-script-clears-everything-in-its-own-workspace.md | A trial script clears everything in its own workspace | human | proposed |
| 0075-which-computer-gets-a-kind-of-work.md | Which computer gets a kind of work | human | proposed |
| 0076-new-words-are-explained-by-code-except-agent-and-app.md | New words are explained by code, except "agent" and "app" | human | proposed |
| 0077-a-line-that-weave-itself-reads-keeps-the-old-command.md | A line that weave itself reads keeps the old command name | human | superseded |
| 0078-an-order-from-the-phone-is-written-down-before-it.md | An order from the phone is written down before it is carried out, and only the one linked Telegram account gives orders | human | proposed |
| 0079-weave-map-full-states-its-estimate-as-a-rough-range.md | /weave-map full states its estimate as a rough range in the skill | human | proposed |
| 0081-a-challenge-or-proof-the-user-asks-for-changes-no.md | A challenge or proof the user asks for changes no Ticket | human | proposed |
| 0082-a-program-beside-the-step-looks-for-answers-and-tells.md | A program beside the step looks for answers and tells the news | human | proposed |
| 0083-the-choices-about-phone-messages-belong-to-the-computer-not.md | The choices about phone messages belong to the computer, not to the project | human | proposed |
| 0084-the-test-runner-tells-what-a-run-left-by-what.md | The test runner tells what a run left by what that run made, never by name or age | human | proposed |
| 0085-a-full-test-run-on-another-computer-counts-only-when.md | A full test run on another computer counts only when weave itself received a pass of the same tree and parents | human | proposed |
| 0086-a-pull-request-names-the-system-that-the-full-tests.md | A pull request names the system that the full tests ran on, never the computer | human | proposed |
| 0087-the-end-of-a-build-clears-only-what-was-noted.md | The end of a build clears only what was noted from its own finished worktrees | human | proposed |
| 0088-a-folder-made-for-weave-s-own-trial-goes-with.md | A folder made for weave's own trial goes with the uncommitted work in it | human | proposed |
| 0089-what-the-user-changes-with-on-is-kept-with-the.md | What the user changes with --on is kept with the run and followed by it alone | human | proposed |
| 0090-a-trial-with-a-real-agent-is-refused-when-it.md | A trial with a real agent is refused when it might cost money, also where paid use is allowed | human | proposed |
| 0091-a-run-on-a-test-copy-is-started-from-the.md | A run on a Test copy is started from the Live copy, and shows in the app the user works in | human | proposed |
| 0092-an-app-that-the-user-names-for-a-run-is.md | An app that the user names for a run is strict at the start and lenient during the run | human | proposed |
| 0093-weave-doesn-t-say-whether-t3-code-is-connected-to.md | weave doesn't say whether T3 Code is connected to another computer | human | proposed |
| 0094-github-runs-the-full-tests-on-a-mac-whenever-it.md | GitHub runs the full tests on a Mac whenever it runs them on Windows | human | proposed |
| 0095-a-backup-runs-as-a-process-of-its-own-waited.md | A backup runs as a process of its own, waited for at most a minute | human | proposed |
| 0096-stored-fields-keep-their-old-words-and-are-reworded-only.md | Stored fields keep their old words and are reworded only where shown | human | proposed |
| 0097-weave-reads-its-own-second-run-by-the-place-of.md | weave reads its own second run by the place of each word, in the new names | human | proposed |
| 0098-an-autorun-keeps-this-computer-s-queue-until-its-last.md | An autorun keeps this computer's queue until its last backup is done | human | proposed |
| 0099-sessions-on-other-computers-show-through-the-app.md | Sessions on other computers show through the app's own remote feature, while weave keeps the checks and merging | human | proposed |
| 0100-plain-names-stand-over-the-old-ones.md | Plain names stand over the old ones, which go on working | human | proposed |
| 0101-news-and-orders-go-through-the-users-own-telegram.md | News and orders go through the user's own Telegram bot | human | proposed |
| 0102-a-backup-holds-what-github-lacks.md | A backup holds what GitHub doesn't have | human | proposed |
| 0103-weave-removes-only-what-it-wrote-down.md | weave removes only what it wrote down | human | proposed |

## Current decisions
- ADR-0001 The Orchestrator is a chain of resumable Sessions, not a background process
- ADR-0002 Outside skills are fetched on use and followed inline, not invoked or bundled
- ADR-0003 All state changes go through the `loom` script
- ADR-0004 Ticket files and the event log are canonical; STATE.json is a derived index
- ADR-0005 Dispatch adapts to Harness capability in three tiers
- ADR-0006 Map and dashboard are rendered from static files, with no local server
- ADR-0007 Weave only displays plans it didn't create
- ADR-0008 Unravel only describes, and understanding is separate from acting
- ADR-0009 High-risk Tickets have their tests written up front by a separate author
- ADR-0010 Proofs are opt-in per Ticket, chosen during planning with a cost shown up front
- ADR-0011 Workspace mode: one hub repo holds all weave state for its child repos
- ADR-0012 Lenses are drawn by a vendored renderer in the browser, never by a model or a public service
- ADR-0013 Impact is described by unravel and turned into a Release checklist by weave-run
- ADR-0014 One Context file per Component, routed by a Context index, so agents load only what a task needs
- ADR-0015 Projects weave builds from scratch get a folder and an in-place Context file per Component
- ADR-0016 Worktree setup reuses harness files, and loom runs them itself
- ADR-0017 Links code can't find are proposed by a model and kept only with checked citations
- ADR-0018 One repo dispatches to many Harnesses, through Hosts and ACP, chosen by loom
- ADR-0019 Hosts carry Sessions; workers write one note; loom keeps the record and the gates
- ADR-0020 Components have a Type; where they run is a Deployment picture of its own
- ADR-0021 A token mode sets defaults for the optional passes, never the gates
- ADR-0022 The welcome is pre-written, filled in by loom and opened in the browser, never generated
- ADR-0023 Machines are reached through herdr; loom keeps the record and places work by default
- ADR-0024 A safe pause, a derived status file, and free checks on resume
- ADR-0025 Runtime isolation per worktree: Compose project names, a port rule, warnings, and cleanup that keeps data
- ADR-0026 A project with several repos lives in one parent folder, which is the hub; weave recommends the move and makes it only on a yes
- ADR-0027 Free hygiene checks on trackers and hub docs
- ADR-0028 Decisions live in Areas, one home each, cited by id everywhere else
- ADR-0029 Decisions are recorded by loom from a block and accepted only by a person
- ADR-0030 Areas from day one, and offered as a project grows
- ADR-0031 Work in progress moves to another app or computer by one command the user runs
- ADR-0032 Two copies that both changed rejoin one way, Ticket by Ticket
- ADR-0033 Windows workers get their commits through herdr's connection, and Windows Tickets are checked there
- ADR-0034 Shared context and Specialties reach workers through loom's briefs, not through a Harness's own files
- ADR-0035 Each repo keeps its own record, and the Hub points to it
- ADR-0036 A Coordinator runs the Hub, and Leads run larger work in one repo or Area
- ADR-0037 An unattended run goes on past the user's reviews, provisionally
- ADR-0038 A script runs the queue, and a timer starts it
- ADR-0039 Work goes to the Allowance most likely to lapse, and never beyond a subscription
- ADR-0040 loom merges into the base branch only where the user switched it on
- ADR-0041 weave runs on Mac, Windows and Linux, and projects move between them
- ADR-0042 weave is installed from a release made for each system, and updated only by the user
- ADR-0043 Another computer is worked by weave's own helper, and code reaches it through GitHub, a shared folder or herdr
- ADR-0044 Nothing is spent beyond the subscription unless the user allows it, and weave works in the app the user started from
- ADR-0045 A Feature lasts, and each round of work on it is a Change
- ADR-0046 One Task list, read from where things are
- ADR-0047 A project has one Live copy, and its other copies are for testing

**Still open:**
- ADR-0048 What past work shows is kept as numbers under hashes, apart from project paths (proposed)
- ADR-0049 What the cost estimate of a Ticket or Feature is, since weave records none (proposed)
- ADR-0050 A command has one plain name, turned into its old one before any guard looks (proposed)
- ADR-0051 One question at a terminal stands for the second run (proposed)
- ADR-0052 What weave made for a test is listed before it is made, and only the list decides what goes (proposed)
- ADR-0053 `weave settings` changes a guarded switch only through its own command (proposed)
- ADR-0054 `weave settings` changes a guarded switch behind the same guard as before (proposed)
- ADR-0055 A Telegram message carries the Ticket's title as approved, and no other project text (proposed)
- ADR-0056 A backup is a folder of contents under their fingerprints, and gets its name only when it is whole (proposed)
- ADR-0057 A backup on another computer is made here first, and checked there by backup.py's own code (proposed)
- ADR-0058 Backup schedule state lives under ~/.weave/backup and renewed check dates live in a checked.txt sidecar (proposed)
- ADR-0059 Which backups are the newest seven follows the order they were made, not their dates (proposed)
- ADR-0060 A restored copy keeps its worktrees inside its own folder (proposed)
- ADR-0061 Which backups are the newest seven follows the order they were made, also for ones made by hand (proposed)
- ADR-0062 Backup schedule state lives under ~/.weave/backup, with sidecar files beside a backup (proposed)
- ADR-0063 Backup schedule state lives under ~/.weave/backup, and a backup's sidecar files stand in when it can't be saved (proposed)
- ADR-0064 A restore runs no git hooks and refuses a link that leads into .git (proposed)
- ADR-0065 Every repo of a restored copy keeps its worktrees inside the copy (proposed)
- ADR-0066 A restore writes links last and checks them on the disk (proposed)
- ADR-0067 A model suggestion is carried out with `weave settings model AGENT OLD NEW` (proposed)
- ADR-0068 weave suggests only a model of the same agent (proposed)
- ADR-0069 A Feature's cost or estimate is unknown when any of its finished Tickets lacks it (proposed)
- ADR-0070 The installer puts `weave` and `loom` in ~/.local/bin, and only takes away programs that carry its own mark (proposed)
- ADR-0071 The Telegram token goes to the system's password store or a private file, and only straight to Telegram (proposed)
- ADR-0072 An install still succeeds when `weave` and `loom` can't be written (proposed)
- ADR-0073 The dashboard's Settings tab is built by Python into state.js and cleaned of secrets (proposed)
- ADR-0074 A trial script clears everything in its own workspace (proposed)
- ADR-0075 Which computer gets a kind of work (proposed)
- ADR-0076 New words are explained by code, except "agent" and "app" (proposed)
- ADR-0078 An order from the phone is written down before it is carried out, and only the one linked Telegram account gives orders (proposed)
- ADR-0079 /weave-map full states its estimate as a rough range in the skill (proposed)
- ADR-0081 A challenge or proof the user asks for changes no Ticket (proposed)
- ADR-0082 A program beside the step looks for answers and tells the news (proposed)
- ADR-0083 The choices about phone messages belong to the computer, not to the project (proposed)
- ADR-0084 The test runner tells what a run left by what that run made, never by name or age (proposed)
- ADR-0085 A full test run on another computer counts only when weave itself received a pass of the same tree and parents (proposed)
- ADR-0086 A pull request names the system that the full tests ran on, never the computer (proposed)
- ADR-0087 The end of a build clears only what was noted from its own finished worktrees (proposed)
- ADR-0088 A folder made for weave's own trial goes with the uncommitted work in it (proposed)
- ADR-0089 What the user changes with --on is kept with the run and followed by it alone (proposed)
- ADR-0090 A trial with a real agent is refused when it might cost money, also where paid use is allowed (proposed)
- ADR-0091 A run on a Test copy is started from the Live copy, and shows in the app the user works in (proposed)
- ADR-0092 An app that the user names for a run is strict at the start and lenient during the run (proposed)
- ADR-0093 weave doesn't say whether T3 Code is connected to another computer (proposed)
- ADR-0094 GitHub runs the full tests on a Mac whenever it runs them on Windows (proposed)
- ADR-0095 A backup runs as a process of its own, waited for at most a minute (proposed)
- ADR-0096 Stored fields keep their old words and are reworded only where shown (proposed)
- ADR-0097 weave reads its own second run by the place of each word, in the new names (proposed)
- ADR-0098 An autorun keeps this computer's queue until its last backup is done (proposed)
- ADR-0099 Sessions on other computers show through the app's own remote feature, while weave keeps the checks and merging (proposed)
- ADR-0100 Plain names stand over the old ones, which go on working (proposed)
- ADR-0101 News and orders go through the user's own Telegram bot (proposed)
- ADR-0102 A backup holds what GitHub doesn't have (proposed)
- ADR-0103 weave removes only what it wrote down (proposed)
