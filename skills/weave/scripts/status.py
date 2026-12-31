"""status: `.orchestrator/STATUS.md`, a page that says what's done, what's running and what comes next (v0.20, ADR-0024).

Standard library only. loom writes it from the same snapshot as STATE.json every time it rebuilds, with no model.
It is gitignored and derived: the committed Ticket files stay the record, so a fresh clone rebuilds the same page.
`build` is pure: loom gathers the few facts the snapshot lacks (the pause, worktrees, Compose stacks, gates) and
passes the result through redact before writing. It never shows an environment variable's value.
"""
from __future__ import annotations

import re

SECTIONS = ("Paused", "Task list", "Features", "Done", "Running", "Next", "Blockers and decisions", "Decisions",
            "Git and worktrees", "Runtime", "Safety")


def _cell(x) -> str:
    return str(x if x not in (None, "") else "–").replace("|", "\\|").replace("\n", " ")


def _table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + \
        ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]


# Words a person wouldn't know on sight (docs/proposals/v0-34.md, section 5): the word, how it appears, what it means.
PLAIN_WORDS = (
    ("agent", r"agents?(?!\w|\.\w|/)", "the AI that does the work, such as Claude Code, Codex or Antigravity"),
    ("app", r"apps?(?!\w|\.\w|/)", "the window you see agents work in, such as T3 Code, Orca or herdr"),
    ("group of repos", r"groups? of repos", "one folder over several git repos that belong together"),
    ("autorun", r"autoruns?", "weave works through approved work with nobody there"),
    ("waiting for your review", r"waiting for your review", "merged into the Feature branch already, and you can still reject it"),
    ("waiting for your answer", r"waiting for your answer", "stopped at a question only you can answer; the rest goes on"),
    ("plan limit", r"plan limits?", "what is left of your subscription until it resets"),
)


def meanings(text: str) -> list[str]:
    """A line for each new word `text` uses, saying what it means. A one-line answer has no room for it."""
    if "\n" not in text.strip():
        return []
    return [f"{word}: {meaning}" for word, shown, meaning in PLAIN_WORDS
            if meaning not in text and re.search(rf"(?<![\w./-]){shown}", text, re.I)]


def explain_words(text: str) -> str:
    """`text`, closing with its `meanings`."""
    lines = meanings(text)
    return text.rstrip("\n") + "\n\n" + "\n".join(lines) + "\n" if lines else text


def snag_said(snag: str) -> str:
    """A Ticket's `Snag` as a person reads it. The field itself stays as it is: older versions read it."""
    m = re.match(r"Parked \((\w+)\): (.*?)(?: \(was [A-Z_]+\))?$", snag, re.S)
    return f"waiting for your answer ({m[1]}): {m[2]}" if m else snag


def build(state: dict, facts: dict) -> str:
    tix = state.get("tickets") or {}
    feats = [c for f in state.get("features") or [] for c in f.get("changes") or [f]]      # a row for each Change (ADR-0045)
    out = [f"# Status: {state.get('project', '')}", "",
           f"_Written by loom from its state at {state.get('generated', '')}; rewritten whenever loom changes its state (`weave map file` rewrites it now). "
           "Don't edit it: the Ticket files are the record._", ""]

    if copy := facts.get("copy"):
        out += ["## Test copy", "", f"This is a Test copy, last refreshed on {copy['refreshed']}. The Live copy is on {copy['live']}: work goes on there.", ""]

    p = facts.get("paused")
    if p and not copy:
        out += ["## Paused", "", f"Paused since {p['since']}: {p['reason'] or 'no reason given'}. "
                "Running Sessions keep going; no new ones start. `/weave-run` resumes.", ""]

    if facts.get("returns"):     # only for a project that ran unattended (ADR-0037)
        out += ["## Waiting for you", "", *(x if x.startswith("- ") else f"\n{x}\n" for x in facts["returns"]), ""]

    mine, who = state.get("tasks") or [], {"you": "You", "both": "You and an agent", "agent": "Agents"}
    out += ["## Task list", ""]
    out += _table(["Whose", "What", "Now", "How"], [[who[r["owner"]], f"{r['id']}: {r['text']}", " · ".join(filter(None, [
        r["now"], "added by an agent" if r.get("by") == "agent" else ""])), f"`{r['do']}`" if r["do"].startswith(("loom ", "weave ")) else r["do"]] for r in mine]) if mine else ["Nothing to do."]
    if state.get("workspace") and "repo_tasks" in state:
        out += ["", "Each repo of this group of repos has its own list; `weave tasks` here shows them together."]
    out.append("")

    out += ["## Features", ""]
    if feats:
        out += _table(["Feature", "What it's for", "Progress", "Branch"],
                      [[f["slug"], f["title"], f"{f['counts'].get('INTEGRATED', 0)}/{len(f['tickets'])} integrated"
                        + ("" if f["approved"] else " · plan not approved")
                        + (f" · {len(f['added'])} added or changed Ticket{' waits' if len(f['added']) == 1 else 's wait'} for your yes" if f.get("added") else ""), f["branch"]] for f in feats])
    else:
        out.append("No Features yet: plan one with `/weave <objective>`.")
    out.append("")

    done = [t for t in tix.values() if t["state"] == "INTEGRATED"]
    out += ["## Done", ""]
    out += _table(["Ticket", "Title", "Commit"], [[t["id"], t["title"], facts.get("commits", {}).get(t["id"], "")]
                                                  for t in done]) if done else ["Nothing integrated yet."]
    out.append("")

    run = [t for t in tix.values() if t["state"] in ("IN_PROGRESS", "AWAITING_VERIFICATION")]
    out += ["## Running", ""]
    if run:
        rows = []
        for t in run:
            c = t.get("claim") or {}
            ran = (t.get("ran_on") or {})
            role = (t.get("note") or {}).get("role") or c.get("role") or "implementer"
            hm = c.get("harness") and f"{c.get('harness')} · {c.get('model', '')}" or ran.get(role, "")
            rows.append([t["id"], t["state"].lower().replace("_", " "), facts.get("worktree_of", {}).get(t["id"], ""),
                         t["branch"], " · ".join(x for x in [c.get("machine", ""), c.get("route", ""), hm] if x),
                         ("live" if t.get("claim_live") else "no live Claim") if c else "–",
                         (t.get("note") or {}).get("status", "")])
        out += _table(["Ticket", "State", "Worktree", "Branch", "App · Agent · model", "Session", "Note says"], rows)
    else:
        out.append("No Session is running.")
    out.append("")

    if facts.get("machines"):
        out += ["## Machines", ""]
        out += _table(["Machine", "Now", "Sessions", "Labels", "Screen held by"],
                      [[m["name"], m["line"], f"{len(m['sessions'])}/{m['cap']}"
                        + "".join(f" · {x['ticket']} {x['role']}" for x in m["sessions"]), ", ".join(m["labels"]), m["screen"]]
                       for m in facts["machines"]])
        out.append("")

    ready = [i for i in (state.get("work_order") or {}).get("ready", []) if i in tix] or \
        [i for i, t in tix.items() if t["state"] in ("READY", "PAUSED", "REWORK")]
    out += ["## Next", ""]
    out += [f"- {i}: {tix[i]['title']} ({tix[i]['state'].lower()})" for i in ready] or ["Nothing is ready."]
    nxt = state.get("next") or []
    if nxt:
        out += ["", "loom's next steps:"] + [f"- {n}" for n in nxt[:12]]
    out.append("")

    out += ["## Blockers and decisions", ""]
    blk = [f"- {t['id']} {t['state'].lower()}: {snag_said(t.get('snag') or 'see events')}" for t in tix.values()
           if t["state"] in ("BLOCKED", "PAUSED")]
    gates = [n for n in nxt if n.startswith("human:")]
    dec = state.get("waiting_decisions") or []
    if dec:
        blk.append(f"- Decisions waiting for you: {len(dec)} (`weave review decisions --accept <id>…`): "
                   + "; ".join(f"{d['id']} {d['title']}" for d in dec[:8]) + (f"; {len(dec) - 8} more" if len(dec) > 8 else ""))
    out += blk + [f"- {g}" for g in gates] or ["Nothing is waiting for you."]
    out.append("")

    out += ["## Decisions", ""]
    out += [f"- [{a}]({a})" for a in facts.get("adrs", [])] or ["No decision records (docs/adr/) yet."]
    out.append("")

    out += ["## Git and worktrees", ""]
    wts = facts.get("worktrees", [])
    out += _table(["Task", "Path", "Branch", "Uncommitted", "Session"],
                  [[w["task"], w["path"], w["branch"], w["uncommitted"], w["session"]] for w in wts]) \
        if wts else ["No worktrees besides the main checkout."]
    out.append("")

    rt = facts.get("runtime") or {}
    out += ["## Runtime", ""]
    if rt.get("no_docker"):
        out.append("Docker not found: runtime checks skipped.")
    else:
        if not rt.get("isolate", True):
            out.append("Isolation is off (`[runtime] isolate = false`): Compose stacks use their own project names, as before v0.20.")
        stacks = rt.get("stacks", [])
        out += _table(["Worktree", "Compose project", "Services", "Host ports", "Stack"],
                      [[s["worktree"], s["project"], ", ".join(s["services"]), ", ".join(map(str, s["ports"])) or "none",
                        s["status"]] for s in stacks]) if stacks else ["No worktree has a Compose stack."]
        if rt.get("warnings"):
            out += ["", "What one Compose project per worktree can't separate (Tickets using these run one at a time):"]
            out += [f"- {w}" for w in rt["warnings"]]
        if rt.get("volumes"):
            out += ["", "Volumes left by bound Tickets (kept with their data; each is removed only when you say yes, "
                    "with `weave merge --remove-volumes <project>`):"]
            out += [f"- {v['project']}: {', '.join(v['volumes'])}" for v in rt["volumes"]]
    out.append("")

    sf = facts.get("safety") or {}
    out += ["## Safety", ""]
    out += [f"- autonomy: {sf.get('autonomy', 'supervised')}"]
    out += [f"- {k.replace('_', ' ')}: {'on' if v is True else 'off' if v is False else v}" for k, v in (sf.get("gates") or {}).items()]
    out += [f"- {line}" for line in sf.get("acp", [])]
    out.append("")
    return explain_words("\n".join(out))
