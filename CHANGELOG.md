<!-- weave:generated -->
# Decision changelog

Every Decision in this repo by date, newest first. `loom mend` writes this file.

## 2027-01-02

- ADR-0099 Sessions on other computers show through the app's own remote feature, while weave keeps the checks and merging · proposed
- ADR-0100 Plain names stand over the old ones, which go on working · proposed
- ADR-0101 News and orders go through the user's own Telegram bot · proposed
- ADR-0102 A backup holds what GitHub doesn't have · proposed
- ADR-0103 weave removes only what it wrote down · proposed

## 2027-01-01

- ADR-0048 What past work shows is kept as numbers under hashes, apart from project paths · proposed
- ADR-0049 What the cost estimate of a Ticket or Feature is, since weave records none · proposed
- ADR-0050 A command has one plain name, turned into its old one before any guard looks · proposed
- ADR-0051 One question at a terminal stands for the second run · proposed
- ADR-0052 What weave made for a test is listed before it is made, and only the list decides what goes · proposed
- ADR-0053 `weave settings` changes a guarded switch only through its own command · proposed
- ADR-0054 `weave settings` changes a guarded switch behind the same guard as before · proposed · replaces ADR-0053
- ADR-0055 A Telegram message carries the Ticket's title as approved, and no other project text · proposed
- ADR-0056 A backup is a folder of contents under their fingerprints, and gets its name only when it is whole · proposed
- ADR-0057 A backup on another computer is made here first, and checked there by backup.py's own code · proposed
- ADR-0058 Backup schedule state lives under ~/.weave/backup and renewed check dates live in a checked.txt sidecar · proposed
- ADR-0059 Which backups are the newest seven follows the order they were made, not their dates · proposed
- ADR-0060 A restored copy keeps its worktrees inside its own folder · proposed
- ADR-0061 Which backups are the newest seven follows the order they were made, also for ones made by hand · proposed · replaces ADR-0059
- ADR-0062 Backup schedule state lives under ~/.weave/backup, with sidecar files beside a backup · proposed · replaces ADR-0058
- ADR-0063 Backup schedule state lives under ~/.weave/backup, and a backup's sidecar files stand in when it can't be saved · proposed · replaces ADR-0062
- ADR-0064 A restore runs no git hooks and refuses a link that leads into .git · proposed
- ADR-0065 Every repo of a restored copy keeps its worktrees inside the copy · proposed · replaces ADR-0060
- ADR-0066 A restore writes links last and checks them on the disk · proposed
- ADR-0067 A model suggestion is carried out with `weave settings model AGENT OLD NEW` · proposed
- ADR-0068 weave suggests only a model of the same agent · proposed
- ADR-0069 A Feature's cost or estimate is unknown when any of its finished Tickets lacks it · proposed
- ADR-0070 The installer puts `weave` and `loom` in ~/.local/bin, and only takes away programs that carry its own mark · proposed
- ADR-0071 The Telegram token goes to the system's password store or a private file, and only straight to Telegram · proposed
- ADR-0072 An install still succeeds when `weave` and `loom` can't be written · proposed
- ADR-0073 The dashboard's Settings tab is built by Python into state.js and cleaned of secrets · proposed
- ADR-0074 A trial script clears everything in its own workspace · proposed
- ADR-0075 Which computer gets a kind of work · proposed
- ADR-0076 New words are explained by code, except "agent" and "app" · proposed
- ADR-0077 A line that weave itself reads keeps the old command name · superseded by ADR-0097
- ADR-0078 An order from the phone is written down before it is carried out, and only the one linked Telegram account gives orders · proposed
- ADR-0079 /weave-map full states its estimate as a rough range in the skill · proposed
- ADR-0081 A challenge or proof the user asks for changes no Ticket · proposed
- ADR-0082 A program beside the step looks for answers and tells the news · proposed
- ADR-0083 The choices about phone messages belong to the computer, not to the project · proposed
- ADR-0084 The test runner tells what a run left by what that run made, never by name or age · proposed
- ADR-0085 A full test run on another computer counts only when weave itself received a pass of the same tree and parents · proposed
- ADR-0086 A pull request names the system that the full tests ran on, never the computer · proposed
- ADR-0087 The end of a build clears only what was noted from its own finished worktrees · proposed
- ADR-0088 A folder made for weave's own trial goes with the uncommitted work in it · proposed
- ADR-0089 What the user changes with --on is kept with the run and followed by it alone · proposed
- ADR-0090 A trial with a real agent is refused when it might cost money, also where paid use is allowed · proposed
- ADR-0091 A run on a Test copy is started from the Live copy, and shows in the app the user works in · proposed
- ADR-0092 An app that the user names for a run is strict at the start and lenient during the run · proposed
- ADR-0093 weave doesn't say whether T3 Code is connected to another computer · proposed
- ADR-0094 GitHub runs the full tests on a Mac whenever it runs them on Windows · proposed
- ADR-0095 A backup runs as a process of its own, waited for at most a minute · proposed
- ADR-0096 Stored fields keep their old words and are reworded only where shown · proposed
- ADR-0097 weave reads its own second run by the place of each word, in the new names · proposed · replaces ADR-0077
- ADR-0098 An autorun keeps this computer's queue until its last backup is done · proposed

## 2026-12-31

- ADR-0045 A Feature lasts, and each round of work on it is a Change · accepted
- ADR-0046 One Task list, read from where things are · accepted
- ADR-0047 A project has one Live copy, and its other copies are for testing · accepted

## 2026-12-28

- ADR-0043 Another computer is worked by weave's own helper, and code reaches it through GitHub, a shared folder or herdr · accepted
- ADR-0044 Nothing is spent beyond the subscription unless the user allows it, and weave works in the app the user started from · accepted

## 2026-12-27

- ADR-0040 loom merges into the base branch only where the user switched it on · accepted
- ADR-0041 weave runs on Mac, Windows and Linux, and projects move between them · accepted
- ADR-0042 weave is installed from a release made for each system, and updated only by the user · accepted

## 2026-12-26

- ADR-0037 An unattended run goes on past the user's reviews, provisionally · accepted
- ADR-0038 A script runs the queue, and a timer starts it · accepted
- ADR-0039 Work goes to the Allowance most likely to lapse, and never beyond a subscription · accepted

## 2026-12-23

- ADR-0033 Windows workers get their commits through herdr's connection, and Windows Tickets are checked there · accepted
- ADR-0034 Shared context and Specialties reach workers through loom's briefs, not through a Harness's own files · accepted
- ADR-0035 Each repo keeps its own record, and the Hub points to it · accepted
- ADR-0036 A Coordinator runs the Hub, and Leads run larger work in one repo or Area · accepted

## 2026-12-22

- ADR-0030 Areas from day one, and offered as a project grows · accepted
- ADR-0031 Work in progress moves to another app or computer by one command the user runs · accepted
- ADR-0032 Two copies that both changed rejoin one way, Ticket by Ticket · accepted

## 2026-12-21

- ADR-0027 Free hygiene checks on trackers and hub docs · accepted
- ADR-0028 Decisions live in Areas, one home each, cited by id everywhere else · accepted
- ADR-0029 Decisions are recorded by loom from a block and accepted only by a person · accepted

## 2026-12-20

- ADR-0024 A safe pause, a derived status file, and free checks on resume · accepted
- ADR-0025 Runtime isolation per worktree: Compose project names, a port rule, warnings, and cleanup that keeps data · accepted
- ADR-0026 A project with several repos lives in one parent folder, which is the hub; weave recommends the move and makes it only on a yes · accepted

## 2026-12-18

- ADR-0021 A token mode sets defaults for the optional passes, never the gates · accepted
- ADR-0022 The welcome is pre-written, filled in by loom and opened in the browser, never generated · accepted
- ADR-0023 Machines are reached through herdr; loom keeps the record and places work by default · accepted

## 2026-12-15

- ADR-0020 Components have a Type; where they run is a Deployment picture of its own · accepted

## 2026-12-13

- ADR-0018 One repo dispatches to many Harnesses, through Hosts and ACP, chosen by loom · accepted
- ADR-0019 Hosts carry Sessions; workers write one note; loom keeps the record and the gates · accepted

## 2026-12-12

- ADR-0012 Lenses are drawn by a vendored renderer in the browser, never by a model or a public service · accepted
- ADR-0013 Impact is described by unravel and turned into a Release checklist by weave-run · accepted
- ADR-0014 One Context file per Component, routed by a Context index, so agents load only what a task needs · accepted
- ADR-0015 Projects weave builds from scratch get a folder and an in-place Context file per Component · accepted
- ADR-0016 Worktree setup reuses harness files, and loom runs them itself · accepted
- ADR-0017 Links code can't find are proposed by a model and kept only with checked citations · accepted

## 2026-12-10

- ADR-0010 Proofs are opt-in per Ticket, chosen during planning with a cost shown up front · accepted
- ADR-0011 Workspace mode: one hub repo holds all weave state for its child repos · accepted

## 2026-11-30

- ADR-0008 Unravel only describes, and understanding is separate from acting · accepted
- ADR-0009 High-risk Tickets have their tests written up front by a separate author · accepted

## 2026-11-27

- ADR-0006 Map and dashboard are rendered from static files, with no local server · accepted
- ADR-0007 Weave only displays plans it didn't create · accepted

## 2026-11-25

- ADR-0001 The Orchestrator is a chain of resumable Sessions, not a background process · accepted
- ADR-0002 Outside skills are fetched on use and followed inline, not invoked or bundled · accepted
- ADR-0003 All state changes go through the `loom` script · accepted
- ADR-0004 Ticket files and the event log are canonical; STATE.json is a derived index · accepted
- ADR-0005 Dispatch adapts to Harness capability in three tiers · accepted
