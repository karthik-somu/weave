# Another computer is worked by weave's own helper, and code reaches it through GitHub, a shared folder or herdr

**Status:** accepted, built in v0.31 (decided in a grilling session on 2026-12-28). Details are in `docs/proposals/v0-31.md`. This amends ADR-0023, which reached Machines through herdr only and rejected both GitHub and a shared drive for moving code, and ADR-0033: with a Helper on a PC, a Ticket that needs Windows is reviewed there too, by a separate Session. ADR-0044 amends this: unattended work goes into the user's app once the guards hold there. Since v0.33 a Helper does several jobs at once, up to its own computer's Session limit.

People already have ways to work on several computers: T3 Code, Orca or herdr. T3 and Orca can start a Session on another computer, but no way was found for loom to run a check there through T3 without an agent in between, so the result would pass through a model.

**So weave runs on the other computer too, as a Helper. The main computer gives it one job at a time. It starts the Session with that computer's own app, runs the checks itself and sends the result back.**

## Decisions

- **The Helper has no model.** That computer's own timer starts it (ADR-0041).
- **It never chooses Tickets and never merges.** The main computer keeps the record, checks each result and merges one Ticket at a time.
- **It obeys one main computer,** paired once with a code. It runs only approved commands, and can be turned off on either computer.
- **Code travels through GitHub, a shared folder or herdr.** Jobs and results go the same way, except that a public project's never go through GitHub.
- **Nobody works inside the shared folder.** It only holds packed commits, jobs and results.
- **An app gets unattended work only once a test shows it holds a permission limit.** Until then the Helper runs Claude Code directly.

## Considered options

- **T3's or Orca's own link between computers.** Nothing to install, but each works differently, T3's sign-in ends after 30 days, and T3 needs a model to run a check.
- **A small script that an agent starts there.** Less to install, with the same problem: a model reports the result.
- **herdr only, as before.** It works, but asks people who use another app to set up herdr as well.
- **Let the other computer merge.** Two computers could then merge at once, each on checks the other hasn't seen.

## Settled while building (2026-12-28)

**How does a job prove that it comes from the paired main computer?** The main computer makes a code of 128 random bits, shown once in the user's own terminal, and the user types it on the other computer. Each message is signed with a key made from that code (HMAC-SHA256, one key for each direction), over the pair, the box, the message's name and its whole content. Anything else is refused, listed, and left where it is. Python's standard library has no public-key signatures, and weave installs nothing, so both sides hold the same secret; it is in a file only the user can read, never in a repo, a shared folder or `config.toml`.
- **The same job twice:** the Helper writes a job's ID down before it does anything with it, and keeps it for 30 days. A job older than 7 days is refused, so an old one can't be sent again. If the computer stops while a Session is starting, that counts as started.
- **Approved commands:** the project's checks and setup steps the user said yes to with `loom frame <name> --go`, and the Verify and Proof lines of the Ticket in the job. A change to the first asks again.

**What about a computer that herdr reaches and that has no weave?** It works as before (ADR-0023). An Unattended run uses only computers with a Helper.

**What is a Machine now?** A computer that runs Sessions: the main one, or a worker with a Helper or reached through herdr.

**Can T3 Code or Orca hold a Session to a permission limit?** Yes, through their settings. This record first said no, which was wrong: neither command line has an option for it, but both apps have a permission setting, and v0.31's trial used the defaults, which are full access (`docs/proposals/v0-31-tested.md`). Since v0.32 unattended work shows in these apps (ADR-0044).

**Smaller choices**
- One message is one file: commits as a git bundle and screenshots travel inside it. Through GitHub it is a ref under `refs/weave/mail/`, which shows in no branch list and starts no Actions, and is deleted once read. GitHub may keep unreachable commits for a while, one more reason why public projects never use it.
- Before each write loom asks GitHub whether the repo is private. No answer counts as no, and so does a repo that is `internal`.
- An `.env` file anywhere in the history that would be sent stops the project from going. Files the project needs and git ignores are put there by the user, in a folder the Helper copies from.
- A failed check on the Helper fails the Ticket, even when the main computer's own run passes.
- A Session that stops without a final note is given up after 30 minutes, so that the user can go on with it in its app before then.
- The main computer turns a Helper off with a signed job; only the computer itself turns it on. Off starts nothing more and ends an unattended Session, which no app shows.
- A job counts as lost only when the Helper has looked for new jobs 15 minutes after it was sent and doesn't have it. The Ticket is Parked then.
- `queue.builds` stays the limit for all computers together, so a Helper adds no builds to an Unattended run.
- Sessions the user starts from `/weave-run` in T3 Code or Orca have full access there, as on the main computer: neither command line offers less. T3's own link between computers, where the user chose Auto, isn't used.
