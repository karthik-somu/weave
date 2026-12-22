# Proposal: Windows workers and shared context (v0.26)

Status: built in v0.26 (ADR-0033, ADR-0034), not yet tried with an agent on a real PC. "Built differently" at the end lists what the code settled. The user confirmed the plan on 2026-12-23. The release order is in `docs/proposals/hubs-and-leads.md`.

## Settled (2026-12-23)

1. **v0.26 makes the user's second computer work with weave.** Rejoin was in this release at first. It moved to v0.28, after the records it depends on have changed.
2. **That computer runs Windows 11, reached natively through herdr.** WSL isn't needed for Sessions.
3. **v0.26 starts from `main` with v0.25 in it** (merged as `064b93c`).
4. **A trial on real computers isn't a condition for v0.26.** The user will ask for one in a build session.
5. **Sessions only.** `/weave-move` keeps refusing Windows.
6. **Git for Windows is required on the PC,** for git and its Unix tools. loom checks and says what's missing; it never installs.
7. **The PC gets a Ticket only when chosen:** the Ticket names it, needs Windows, or matches a placement rule the user set.
8. **No computer use on Windows** in this release.
9. **Commits travel through herdr's connection** to and from Windows workers, packed by git and sent in parts when large. No SSH key is needed. Macs and Linux workers keep git over SSH.
10. **A Ticket that needs Windows is checked on the PC,** started by loom and never by the agent that did the work. Other Tickets are still checked on the main machine.

## Also in v0.26

`SHARED.md` and `SPECIALTY.md`, named in every brief that they apply to (`docs/proposals/hubs-and-leads.md`, round 6). They need only the brief and one loom command that adds an entry, and nothing in them depends on where task records live. Workers on another computer get copies, as they do of the other files a brief names.

## Facts found (2026-12-23)

- The PC (Windows 11, build 26100) is connected in herdr 0.1.23, and `hc exec` runs programs there.
- **Tools:** Git for Windows 2.56.1 is installed. `git` is on the PATH. `sh` isn't, but `C:\Program Files\Git\bin\sh.exe` runs and has `tar`, `chmod`, `rm`, `cat`, `test` and `grep`. No Claude Code or Codex was found.
- **Paths:** `--cwd` accepts `C:/Users/...`, and rejects `/c/Users/...`, which is what `sh` gives for `$HOME`. `cygpath -m` converts it. `machines.home_of` accepts only a path that starts with `/`.
- **Line endings:** git's system setting there is `core.autocrlf=true`, which would change line endings in worktrees unless loom's clone turns it off.
- **git over SSH doesn't work yet:** a plain `ssh` from the Mac is refused without a password (`Permission denied`), and loom's git never answers prompts.
- **Data through herdr:** 3 MB of binary data sent with `hc exec -i` arrived unchanged. So did 3 MB coming back. herdr returns at most 8 MB of output per command, so larger results have to come in parts.

## To check once an agent is installed on the PC

- Whether `hc exec` and `hc run` find it, and how it behaves in a worktree there.

## Bug to fix in v0.26: the first file name loses its first letter

When a Session says a Ticket is done but leaves changes uncommitted, loom's message can name `lpha.py` instead of `alpha.py`.

- **Cause:** `git()` in `skills/weave/scripts/loom.py` strips its output. A `git status --porcelain` line for an unstaged change starts with a space, so the first line loses a character, and `unsaved()` then cuts three characters from every line.
- **Effect:** only the name shown is wrong. Every uncommitted file is still counted, and the Ticket is still held back.
- **When:** the first file listed is a tracked file with an unstaged change. Reproduced on a throwaway repo on 2026-12-23. The v0.25 branch has it too.
- **Fix:** keep the leading space for this call, as `machines.py` already does for workers (`rstrip()`).
- **Done when:** a test with an unstaged change to `alpha.py` as the first file sees the full name in the message.

## Built differently

- **Every command goes through `sh.exe` as base64.** Git's `sh.exe` re-reads its command line and drops quotes, so loom sends the real command encoded and the shell there decodes it. Tried on the user's PC on 2026-12-23 with quotes, `*`, `$HOME`, accents, backslashes and a line break: all arrived unchanged.
- **Finding `sh.exe`:** from where Windows finds `git`, then Git's usual folders. `loom frame` writes `os = "windows"` and `sh = "…"` under `[machine.<name>]`.
- **Commits** are git bundles holding only what the other side lacks, sent in parts of 3 MB. Each side compares a SHA-256 before git reads it, and git itself refuses a bundle with something missing.
- **loom's clone there** also sets `core.eol = lf` and `core.longpaths = true` (Windows stops at 260 characters by default).
- **A check on the PC** uses a new worktree of the exact commit, not the agent's, and removes it afterwards. The Machine's `copy` files and the worktree setup apply to it. herdr stops a command after 600 seconds, so a longer `run.command_timeout` doesn't help there.
- **Not available in a check there:** `$WEAVE_LOOM`, since loom isn't on the PC. Git for Windows has no `python3` either; the PC's own is usually `python`.
- **herdr names a PC by its address by default** (`100.66.…`), and a Machine's name can't hold dots. Rename it first with `hc machine rename`.

## Still to try on the real PC

Only read-only commands ran there. Not tried: a Harness starting in a worktree, a brief typed into it, git writing the clone and worktrees, commits both ways, and a check. The offline tests do all of these against a fake PC.
