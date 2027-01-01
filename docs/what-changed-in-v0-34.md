# What changed in v0.34

For someone who used v0.33. The design is in [DESIGN.md](DESIGN.md), the words in [GLOSSARY.md](../GLOSSARY.md).

## Every old command and its new one

`weave` is the command you type, and `loom` is a second name for it. **Every old name goes on working,** so timers, Helpers, approved commands and older projects need no change. A person who types one is told the new name once.

| v0.33 | v0.34 |
|---|---|
| `loom pattern` | `weave status` |
| `loom tapestry` | `weave map` (`weave map file` only writes the page) |
| `loom motif` | `weave status features` |
| `loom watch` | `weave status watch` |
| `loom skein` | `weave status usage` |
| `loom creel` | `weave tasks` |
| `loom thread` | `weave review plan` |
| `loom weft` | `weave review decisions` |
| `loom inspect --human pass` or `fail` | `weave review accept` or `weave review reject` |
| `loom snag --answer` | `weave review answer` |
| `loom darn` | `weave review rework` |
| `loom cut` | `weave review cancel` |
| `loom checklist` | `weave review release` |
| `loom treadle` | `weave autorun` |
| `loom tie` | `weave pause` |
| `loom rethread --resume` | `weave resume` |
| `loom spool` | `weave copies move`; `weave copies` lists the copies |
| `loom lend` | `weave copies lend` |
| `loom frame` | `weave computers` |
| `loom heddle` | `weave computers this` |
| `loom guard` | `weave settings spending` |
| `loom selvage` | `weave settings secrets` |
| `loom limits` | `weave settings limits` |
| `loom warp --token-mode` | `weave settings detail` |
| `loom host` | `weave settings apps` |
| `loom bind --base-merge` | `weave settings merging` |
| `loom warp` | `weave settings project` |
| `loom warp --repo` | `weave settings repos add` |
| `loom workspace` | `weave settings repos plan` and `records` |
| `loom adopt` | `weave settings repos adopt` |
| `loom unravel` | `weave unravel`, unchanged |
| `loom update` | `weave update` |
| `loom uninstall` | `weave update --remove` |
| `loom welcome` | `weave help --open` |
| `loom help` | `weave help` |
| `loom shuttle` | `weave dispatch` |
| `loom collect` | `weave collect` |
| `loom wait` | `weave wait` |
| `loom pick` | `weave claim` |
| `loom knot` | `weave checkpoint` |
| `loom splice` | `weave handover` |
| `loom inspect` | `weave check` |
| `loom bind` | `weave merge` |
| `loom snag` | `weave block` |
| `loom rethread` | `weave recover` |
| `loom draft` | `weave map draw` |
| `loom mend` | `weave refresh` |
| `loom ply` | `weave share-fact` |
| `loom compare` | `weave compare` |
| `loom fibre` | `weave get-skill` |
| `loom pipeline` | `weave pipeline` |
| `loom migrate` | `weave migrate` |
| `loom braid` | `weave across-repos` |
| `loom lead` | `weave lead` |
| `loom seat` | `weave manager` |

`weave help` shows eleven commands. `weave help --all` lists every command and option.

## What you notice

**Commands**
- The chat has nine commands: `/weave`, `/weave-run`, `/weave-autorun`, `/weave-pause`, `/weave-move`, `/unravel`, `/weave-map`, `/weave-settings` and `/weave-help`.
- The installer adds `weave` and `loom`. Where another program is called `weave` already, it leaves that one alone and adds only `loom`.
- In your own terminal, a command that used to need a second run with `--yes` or `--go` asks you once. Without a person there, it still needs the option.

**Words**

| Before | Now | What it means |
|---|---|---|
| Harness | agent | the AI that does the work |
| Host | app | the window you see agents work in |
| Hub | group of repos | one folder over several git repos that belong together |
| Unattended run | autorun | weave works through approved work with nobody there |
| Provisional | waiting for your review | merged into the Feature branch already, and you can still reject it |
| Parked | waiting for your answer | stopped at a question only you can answer |
| Allowance | plan limit | what is left of your subscription until it resets |

**New things**
- **Your phone.** `weave settings phone on` links a Telegram bot of your own. weave then tells you when an autorun needs you, has stopped or is finished, and you can answer a question, pause, resume or ask for the status. It is off until you set it up.
- **Backup.** `weave settings backup PLACE` saves what GitHub doesn't have to a folder or another computer of yours, by itself. `weave copies restore PLACE` lists the backups and restores one as a Test copy. Files that git ignores, such as `.env`, are listed but not saved until you add each with `weave settings backup add FILE`.
- **What past work shows.** `weave status learned` says which model got which kind of work right the first time, and what Features cost. It suggests another model only after 10 finished Tickets of a kind.
- **The fastest computer.** Rank your computers with `weave computers rank`. Before an autorun starts, weave shows what runs where, about how long it takes and why. A full test run on another of your computers can count, so this one doesn't repeat it. `weave check full FEATURE` runs more when you want.
- **Your app shows other computers' work.** `weave autorun now --in APP` names the app, and `--copy COPY` starts the run on a Test copy.
- **Clean-up.** What weave made for tests is removed, and `weave settings leftovers` shows what is still there.
- **The map** (`/weave-map`) opens on your Features. `standard` and `full` have a model draw it again.
- **Settings.** `/weave-settings` and `weave settings` show every setting with its meaning. The dashboard has a page that shows them.
- **A way in for what had none:** `/weave-run challenge`, `prove` and `release`, `/weave pipeline`, `/weave decisions` and `/weave remember "FACT"`.

**Fixed**
- A Test copy can be refreshed after weave ran its tests there, without a question about the files those runs left.

## What doesn't change

Your Tickets, records and settings stay as they are. Code, config keys and event names keep the old words. What only you may run stays so under the old and the new name.
