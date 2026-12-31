"""rehome: `loom workspace records` moves an ADR-0011 Hub's records into its Child repos (v0.27, ADR-0035).

1. **Plan.** What goes where. Nothing is written.
2. **Build** (`--apply`). Every new record is made beside the old one, in `.orchestrator.moving/`. The Hub goes on working
   from the old record, so a break here changes nothing and the next run starts the build again.
3. **Switch.** Folder renames only, noted in `.orchestrator.switch.json` in the Hub. Until they are all done every other
   loom command stops, and running the command again carries on where it broke.

The records as they were are kept in `.orchestrator/before-records/`, which git ignores.
Standard library only; `api` carries the loom.py functions this needs, so this module never imports it.
"""
from __future__ import annotations

import json
import re
import shutil
import tomllib
from pathlib import Path

import areas
import creel
import draft
import external
import hubs
import mend
import nodes
import spool
import system
import textio as T
import unravel
import workspace

NEW, OLD, KEPT = ".orchestrator.moving", ".orchestrator.before", "before-records"
STAGE = ".orchestrator.switch.json"
HIDE = [NEW + "/", OLD + "/", ".orchestrator.switch.*"]
ONCE = ("carried", "moves")       # the user's secrets and a Move's Split record: moved by rename, so there is never a second copy
DONE = {"INTEGRATED", "CANCELLED"}
STAY = {"volumes-left", "volumes-removed", "machine-left", "machine-cleaned", "pause", "resume", "move"}   # the Hub sees to these
Problem = workspace.WorkspaceError


def refuse_if_moving(loom, a) -> None:
    """While records change places, only the command that moves them may run."""
    if a.cmd in ("help", "welcome") or (a.cmd == "workspace" and getattr(a, "action", "") == "records"):
        return
    if root := moving(loom.root):
        raise Problem(f"this group's records are part-way through moving into its repos. Finish it first: in {root}, "
                      "`weave settings repos records --apply`")


def moving(at: Path) -> Path | None:
    """The Hub at or above a folder whose switch isn't done. Found by its file: its config may be between two places."""
    return next((p for p in (at, *at.parents) if (p / STAGE).exists()), None)


# ---------------------------------------------------------------- what goes where

def paths_under(globs: list[str], pre: str) -> bool:
    return bool(globs) and all(draft.strip_dot_slash(g).startswith(pre) for g in globs)


def strip(text: str, pre: str) -> str:
    """Backticked paths under a repo's folder, as that repo names them."""
    return re.sub(rf"`(?:\./)?{re.escape(pre)}([^`\s]+)`", r"`\1`", text)


class Plan:
    """Which Tickets go to which repo, and the Hub tasks that keep the order between them."""

    def __init__(self, loom):
        self.loom, self.stops = loom, []
        self.kids = loom.repos()[1:]
        self.tix = loom.tickets()
        self.home = {i: loom.repo_of(t).name for i, t in self.tix.items()}
        self.features = {}                       # feature -> [repo names], in the Hub's order of repos
        order = [r.name for r in loom.repos()]
        for f in loom.features():
            self.features[f] = sorted({self.home[i] for i, t in self.tix.items() if t.feature == f}, key=order.index)
        self.tasks: dict[str, hubs.Task] = {}
        self.journeys = {f: j for f in self.features if (j := self.journey(f))}
        self._tasks()

    def going(self, repo: str) -> list[str]:
        return [f for f, rs in self.features.items() if repo in rs]

    def journey(self, f: str) -> dict | None:
        """A Feature's journey and the one repo that keeps it: the one its spec names, else its only one. '' when that is none."""
        cmds, owns = self.loom.spec_proof(f)
        rs = self.features[f]
        if not cmds or not rs:
            return None
        spec = T.read(self.loom.orch / "features" / f / "spec.md")
        m = re.search(r"^\*\*Journey repo:\*\*[ \t]*(.*)$", spec, re.M | re.I)
        named = m[1].strip().strip("`") if m else ""
        return {"cmds": cmds, "named": named, "home": named if named in rs else rs[0] if len(rs) == 1 and not named else ""}

    def _tasks(self) -> None:
        after: dict[tuple, set[tuple]] = {}      # (repo, feature) -> the parts it still waits for
        for i, t in self.tix.items():
            for d in t.deps if t.state not in DONE else []:
                x = self.tix.get(d)
                if x and x.state not in DONE and self.home[d] != self.home[i]:
                    after.setdefault((self.home[i], t.feature), set()).add((self.home[d], x.feature))
        for f, rs in self.features.items():
            j = self.journeys.get(f)
            if len(rs) > 1 or (j and not j["home"]):
                parts = [hubs.Part(r, f, sorted(b for b, g in after.get((r, f), ()) if g == f)) for r in rs]
                self.tasks[f] = hubs.Task(f, self.title(f), parts)
                if j and not j["home"]:
                    self.tasks[f].about = (f"Its journey ran {'in ' + j['named'] if j['named'] else 'in no named repo'}, which has no Ticket of this Feature, "
                                           "so no repo keeps it: " + ", ".join(f"`{c}`" for c in j["cmds"])
                                           + f". `weave across-repos {f} --check \"…\"` makes a command that passes in the group of repos a check of this task.")
        for (r, f), waits in sorted(after.items()):
            for b, g in sorted(waits):
                if g != f:
                    slug = self._slug(f"{f}-after-{g}")
                    self.tasks[slug] = hubs.Task(slug, f"{f} after {g}", [hubs.Part(b, g), hubs.Part(r, f, [b])])
        if ring := hubs.circle(self.tasks.values()):
            self.stops.append("these wait for each other in a circle, which parts in separate repos can't do: "
                              + ", ".join(ring) + ". Finish one side of it here first")

    def _slug(self, s: str) -> str:
        n, out = 2, s
        while out in self.tasks or out in self.features:
            out, n = f"{s}-{n}", n + 1
        return out

    def title(self, feature: str) -> str:
        spec = self.loom.orch / "features" / feature / "spec.md"
        m = re.search(r"^#\s+(.+)$", T.read(spec), re.M) if spec.exists() else None
        return m[1].strip() if m else feature


def look(loom, a, api) -> tuple[Plan, dict[str, str], list[str]]:
    """(plan, answers about public repos, questions still open)."""
    p = Plan(loom)
    if busy := api.open_sessions(loom):
        p.stops.append("a Session still works from this record. Wait for it, or close it and run `weave recover`: "
                       + "; ".join(api.session_text(x) for x in busy))
    elif held := [i for i in p.tix if loom.claim(i)]:
        p.stops.append(f"Tickets still have a Claim: {', '.join(held)}. `weave recover` clears a dead one")
    if n := len(spool.carried_waiting(loom)):
        p.stops.append(f"{hubs.many(n, 'secret file')} came along with a Move and must be put back, or declined, before the records move. "
                       f"The user runs this in their own terminal: {spool.loom_cmd(loom, 'copies', 'unpack')}")
    answers, asks = api.record_answers(loom, a.records), []
    for r in p.kids:
        orch = r.path / ".orchestrator"
        if orch.exists():
            if clash := [f for f in p.going(r.name) if (orch / "features" / f).exists()]:
                p.stops.append(f"{r.name} already has a record with Feature {', '.join(clash)}; rename one of the two first")
            if (orch / "claims").is_dir() and any((orch / "claims").glob("*__*.json")):
                p.stops.append(f"{r.name} has a record of its own with Tickets under way; let them finish first")
        if answers.get(r.name) == "private" and workspace._git(r.path, "ls-files", "--", ".orchestrator").stdout.strip():
            p.stops.append(f"{r.name}'s record is in its git history already, so it can't be kept out. The user runs "
                           f"`git rm -r --cached .orchestrator` there and commits; what was pushed stays readable")
        if r.name not in answers and (why := hubs.exposure(r)):
            asks.append(api.record_question(loom, r, why, "weave settings repos records --apply"))
    return p, answers, asks


def lines(p: Plan, answers: dict[str, str]) -> list[str]:
    loom = p.loom
    out = [f"Plan for {loom.root.name}: each repo gets its own record, and the group of repos (one folder over several git repos that belong together) keeps its own work and the order between repos."]
    for r in p.kids:
        fs = p.going(r.name)
        n = sum(h == r.name for h in p.home.values())
        out.append(f"  {r.name}  → {r.prefix}.orchestrator/  {hubs.many(len(fs), 'Feature')}, {hubs.many(n, 'Ticket')}"
                   + (f" ({', '.join(fs)})" if fs else "")
                   + (" · kept out of git" if answers.get(r.name) == "private" else "")
                   + (" · joins the record it already has" if (r.path / ".orchestrator").exists() else ""))
    mine = p.going(workspace.HUB)
    out.append(f"  the group keeps {hubs.many(len(mine), 'Feature')} of its own" + (f" ({', '.join(mine)})" if mine else "")
               + ", every line of its history, SHARED.md and the settings its repos share")
    for t in p.tasks.values():
        out.append(f"  group task {t.slug}: " + ", ".join(f"{x.repo} ({x.feature}" + (f", after {', '.join(x.after)}" if x.after else "") + ")" for x in t.parts))
    for f, j in p.journeys.items():
        if not j["home"]:
            out.append(f"  {f}'s journey goes to no repo, since {'its spec names ' + j['named'] + ', which has' if j['named'] else 'its spec names none, and several have'} "
                       f"{'no Ticket' if j['named'] else 'Tickets'} of it. Its commands are noted in the group task {f}")
        elif len(p.features[f]) > 1:
            out.append(f"  {f}'s journey goes to {j['home']} only. If it needs the other repos too, make it a check of the group task: weave across-repos {f} --check \"{j['cmds'][0]}\"")
    out.append("  the Weave map, progress digest and guides are split by folder; the group's map becomes an overview, one box per repo")
    out.append(f"  the records as they are now stay in .orchestrator/{KEPT}/, which git ignores. Nothing is committed for you")
    return out


# ---------------------------------------------------------------- building the new records

def _events(loom) -> list[tuple[str, dict]]:
    p, out = loom.orch / "events.jsonl", []
    for line in T.read(p).splitlines() if p.exists() else []:
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(e, dict):
            out.append((line, e))
    return out


def events_for(p: Plan, r, all_: list[tuple[str, dict]]) -> list[str]:
    fs, out = set(p.going(r.name)), []
    for line, e in all_:
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("ev") in STAY:
            continue
        if e.get("ev") == "filed":
            got = {i: x[len(r.prefix):] for i, x in (d.get("tickets") or {}).items() if x.startswith(r.prefix)}
            if got:
                out.append(json.dumps({**e, "data": {**d, "tickets": got}}, sort_keys=True))
        elif e.get("ticket"):
            if p.home.get(e["ticket"]) == r.name:
                out.append(line)
        elif d.get("feature") in fs or d.get("repo") == r.name:
            out.append(json.dumps({**e, "data": {**d, "repo": workspace.HUB}}, sort_keys=True) if d.get("repo") == r.name else line)
    return out


def copy_feature(p: Plan, f: str, repo: str, src: Path, dest: Path) -> None:
    """A Feature's folder for one repo: files and folders of another repo's Tickets are left out, by their number."""
    away = {i.split("/")[1] for i, h in p.home.items() if i.startswith(f + "/") and h != repo}

    def skip(folder, names):
        return [n for n in names if (m := re.match(r"(\d+)(?=\D|$)", n)) and m[1].zfill(2) in away]
    shutil.copytree(src, dest, ignore=skip, dirs_exist_ok=True, symlinks=True)


def fix_ticket(p: Plan, path: Path, feature: str, pre: str, here: str, Ticket) -> None:
    t = Ticket(path, feature)
    if pre:
        T.write(path, strip(t.text, pre))
        t.reload()
        t.set_field("Owns", ", ".join(draft.strip_dot_slash(g).removeprefix(pre) for g in t.owns))
    t.set_field("Repo", None)
    gone = [d for d in t.deps if d in p.home and p.home[d] != here]
    if gone:
        left = [d for d in t.deps if d not in gone]
        t.set_field("Blocked by", ", ".join(d if d.split("/")[0] != feature else d.split("/")[1] for d in left) or "None")


def fix_spec(p: Plan, path: Path, feature: str, pre: str, here: str) -> None:
    """A Feature's spec in one repo. Only the repo that keeps the journey has its fields, and none names a repo."""
    if not path.exists():
        return
    j = p.journeys.get(feature)
    keep = bool(j and j["home"] == here)
    out, inside = [], False
    for line in (strip(T.read(path), pre) if pre else T.read(path)).splitlines():
        m = re.match(r"^\*\*(Journey(?: owns| repo)?):\*\*[ \t]*(.*)$", line, re.I)
        key = m[1].lower() if m else ""
        inside = key == "journey" or (inside and not m and (not line.strip() or bool(re.match(r"\s*[-*]\s+`.+`\s*(?:\(existing\))?\s*$", line))))
        if key == "journey repo" or (not keep and (key or (inside and line.strip()))):
            continue
        if key == "journey owns":
            line = f"**{m[1]}:** " + ", ".join(draft.strip_dot_slash(g.strip().strip("`")).removeprefix(pre) for g in m[2].split(",") if g.strip())
        out.append(line)
    T.write(path, "\n".join(out) + "\n")


def split_map(p: Plan, boxes: dict[str, str]) -> dict[str, str]:
    """{repo: map text}, for the Hub ('hub') and each repo with a Component of its own."""
    loom = p.loom
    if not loom.map_path.exists():
        return {}
    text = T.read(loom.map_path)
    m = draft.parse(text)
    parts: dict[str, list[dict]] = {r.name: [] for r in p.kids}
    mine, at = [], {}
    for c in m["components"]:
        rest = list(c["paths"])
        for r in p.kids:
            got = [g for g in rest if draft.strip_dot_slash(g).startswith(r.prefix)]
            if got:
                parts[r.name].append(dict(c, paths=[draft.strip_dot_slash(g)[len(r.prefix):] for g in got]))
                rest = [g for g in rest if g not in got]
                at.setdefault(c["name"], []).append(r.name)
        if rest or not c["paths"]:
            mine.append(dict(c, paths=rest))
            at.setdefault(c["name"], []).append(workspace.HUB)
    ns, runs, tabled = nodes.parse_tables(text, draft.table)
    out = {}

    def write(name: str, comps: list[dict], edges: list[dict], base: str, title: str) -> str:
        new = mend.replace_table(base, "Components", mend.render_components(comps, name == workspace.HUB or draft.has_type_column(text)))
        new = draft.replace_edges(new, edges)
        new = re.sub(r"^# .*$", lambda _: f"# Weave map: {title}", new, count=1, flags=re.M)
        new = re.sub(rf"\n{re.escape(draft.INDEX_HEAD)}.*\Z", "\n", new, flags=re.S)
        return draft.restamp(new, commit="none", detail=m["detail"])
    for r in p.kids:
        if not parts[r.name]:
            continue
        have = {c["name"] for c in parts[r.name]}
        edges = [dict(e, evidence=strip(e.get("evidence", ""), r.prefix)) for e in m["edges"]
                 if (e["from"] in have or e["to"] in have) and all(x in have or x not in at for x in (e["from"], e["to"]))]
        base = strip(text, r.prefix)
        if tabled:
            rr = [dict(x, evidence=strip(x["evidence"], r.prefix)) for x in runs if x["component"] in have]
            used = {x["node"] for x in rr}
            grew = True
            while grew:                          # a Node's parents come along
                more = {n["inside"] for n in ns if n["name"] in used and n["inside"]} - used
                used |= more
                grew = bool(more)
            nn = [dict(n, evidence=strip(n["evidence"], r.prefix), defined_by=n["defined_by"].removeprefix(r.prefix)) for n in ns
                  if n["name"] in used or r.prefix in n["evidence"] or n["defined_by"].startswith(r.prefix)]
            base = nodes_in(base, nn, rr)
        out[r.name] = write(r.name, parts[r.name], edges, base, r.path.name)
    # the Hub's: its own Components, and one box per repo
    names = {c["name"] for c in mine}
    label = {}
    for r in p.kids:
        label[r.name] = r.name if r.name not in names else f"{r.name} (repo)"
        mine.append({"name": label[r.name], "type": "code" if r.settings.get("kind") != "decisions" else "doc", "type_written": True,
                     "purpose": boxes.get(r.name) or "not described yet", "paths": [f"{r.prefix}**"], "status": "built", "aliases": []})
    edges, seen = [], set()
    for e in m["edges"]:
        for x in at.get(e["from"], [None]):
            for y in at.get(e["to"], [None]):
                a, b = (label[x] if x in label else e["from"]), (label[y] if y in label else e["to"])
                words = e.get("label", "")
                if a != b and (a, b, words) not in seen and (x in label or y in label or (x and y) or a in names or b in names):
                    seen.add((a, b, words))
                    edges.append(dict(e, **{"from": a, "to": b, "evidence": e.get("evidence", "") if a == e["from"] and b == e["to"] else ""}))
    base = text
    if tabled:
        keep = [x for x in runs if x["component"] in names]
        base = nodes_in(base, [n for n in ns if not any(r.prefix in n["evidence"] or n["defined_by"].startswith(r.prefix) for r in p.kids)
                               or n["name"] in {x["node"] for x in keep}], keep)
    out[workspace.HUB] = write(workspace.HUB, mine, edges, base, loom.root.name)
    return out


def nodes_in(text: str, ns: list[dict], runs: list[dict]) -> str:
    """The map's two deployment tables, with these rows."""
    block = nodes.render(ns, runs).strip()
    rx = re.compile(rf"^## {re.escape(nodes.DEPLOY)}\s*$.*?(?=^## (?!{re.escape(nodes.RUNS)})|\Z)", re.M | re.S | re.I)
    return rx.sub(lambda _: block + "\n\n", text, count=1) if rx.search(text) else text


MS = ["| Milestone | Status | Source | Note |", "|---|---|---|---|"]


def split_progress(p: Plan) -> dict[str, str]:
    path = p.loom.progress_path
    if not path.exists():
        return {}
    text, out = T.read(path), {}
    ms = external.progress_parse(text)["milestones"]
    row = lambda x, cut: f"| {x['name']} | {x['status']} | `{x['source'][cut:]}` | {x['note']} |"  # noqa: E731
    left = list(ms)
    for r in p.kids:
        got = [x for x in ms if draft.strip_dot_slash(x["source"]).startswith(r.prefix)]
        if got:
            left = [x for x in left if x not in got]
            new = mend.replace_table(strip(text, r.prefix), "Milestones", "\n".join(MS + [row(dict(x, source=draft.strip_dot_slash(x["source"])), len(r.prefix)) for x in got]))
            out[r.name] = external.progress_restamp(new, commit="none", drawn="none", sources="none")
    if len(left) != len(ms):
        out[workspace.HUB] = external.progress_restamp(mend.replace_table(text, "Milestones", "\n".join(MS + [row(x, 0) for x in left])),
                                                       commit="none", drawn="none", sources="none") if left else ""
    return out


def guides_for(p: Plan) -> dict[str, dict[str, str]]:
    """{repo: {path in unravel/: text}}: a guide goes with its Component, a Flow with the files it cites."""
    loom, out = p.loom, {}
    comps = draft.parse(T.read(loom.map_path))["components"] if loom.map_path.exists() else []
    at = {unravel.slug(c["name"]): r for c in comps for r in p.kids if paths_under(c["paths"], r.prefix)}
    d = loom.unravel_dir
    for f in (sorted(d.glob("*.md")) + sorted((d / "flows").glob("*.md"))) if d.is_dir() else []:
        text, flow = T.read(f), f.parent.name == "flows"
        st = unravel.stamp_of(text)
        cites = [c for c in str(st.get("cites", "none")).split(",") if c and c != "none"]
        r = next((r for r in p.kids if paths_under(cites, r.prefix)), None) if flow else at.get(f.stem)
        if not r:
            continue
        attrs = dict(st, commit="none", cites=",".join(c.removeprefix(r.prefix) for c in cites) or "none")
        out.setdefault(r.name, {})[f.relative_to(d).as_posix()] = unravel.restamp(strip(text, r.prefix), "flow" if flow else "guide", **attrs)
    return out


TABLES = {"base": "git", "worktree_dir": "git", "suite": "verify", "test_globs": "verify", "setup": "worktree", "env": "run", "env_allow": "run"}


def child_settings(r) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for k, v in {"base": "main", "suite": [], **r.settings}.items():
        if k in TABLES:
            out.setdefault(TABLES[k], {})[k] = v
    return out


def hub_config(text: str, kids, answers: dict[str, str]) -> str:
    """`records = "own"`, and each [workspace.<name>] keeps only what is the Hub's to say."""
    out, table = [], ""
    for line in text.splitlines():
        if m := re.match(r"^\s*\[+\s*([^\]]+?)\s*\]+", line):
            table = m[1].replace('"', "").replace("'", "")
        k = re.match(r"^\s*([\w-]+)\s*=", line)
        out.append(("# in that repo's own config now (ADR-0035): " + line.strip())
                   if table.startswith("workspace.") and k and k[1] in TABLES and line.count("[") == line.count("]") else line)
    text = re.sub(r"^\[workspace\][ \t]*(#.*)?$", '[workspace]\nrecords = "own"   # each repo keeps its own Tickets in its own .orchestrator/ (ADR-0035)',
                  "\n".join(out) + "\n", count=1, flags=re.M)
    c = tomllib.loads(text)
    for r in kids:
        if r.name in answers and (c["workspace"].get(r.name) or {}).get("record") != answers[r.name]:
            line = f'record = "{answers[r.name]}"   # your answer (ADR-0035)'
            head = re.compile(rf"^\[workspace\.(?:{re.escape(r.name)}|\"{re.escape(r.name)}\")\][^\n]*$", re.M)
            text = head.sub(lambda m, x=line: f"{m[0]}\n{x}", text, count=1) if head.search(text) else \
                text.rstrip() + f"\n\n[workspace.{r.name}]\n{line}\n"
    if tomllib.loads(text)["workspace"].get("records") != "own":
        raise Problem("loom couldn't write `records = \"own\"` under [workspace] in config.toml; is [workspace] written another way?")
    return text


def build(p: Plan, answers: dict[str, str], api) -> list[Path]:
    """Every new record, beside the old one. Returns the folders, the Hub's last."""
    loom, src = p.loom, p.loom.orch
    Ticket = type(next(iter(p.tix.values()))) if p.tix else None
    folders = [r.path for r in p.kids] + [loom.root]
    for f in folders:                            # before the first write, so a break leaves nothing for `git add -A` to take
        hubs.hide_while_moving(workspace.hub(f), HIDE)
        system.rmtree(f / NEW, ignore_errors=True)
    for r in p.kids:
        if answers.get(r.name) == "private":
            hubs.keep_out_of_git(r)
    evs = _events(loom)
    maps, progress, guides = split_map(p, {}), split_progress(p), guides_for(p)
    for r in p.kids:
        new, own = r.path / NEW, r.path / ".orchestrator"
        if own.exists():
            shutil.copytree(own, new, symlinks=True, ignore=lambda d, ns, own=own: [n for n in ns if n in ONCE and Path(d) == own])
        for d in ("features", "claims"):
            (new / d).mkdir(parents=True, exist_ok=True)
        if not (new / "config.toml").exists():
            T.write(new / "config.toml", hubs.child_config(child_settings(r)))
        for f in p.going(r.name):
            dest = new / "features" / f
            copy_feature(p, f, r.name, src / "features" / f, dest)
            for kind in ("checkpoints", "handovers", "verification"):       # records from before v0.10 keep these outside
                if (src / kind / f).is_dir():
                    copy_feature(p, f, r.name, src / kind / f, dest / kind)
            for t in sorted((dest / "issues").glob("*.md")) if (dest / "issues").is_dir() else []:
                if re.match(r"\d+-", t.name):
                    fix_ticket(p, t, f, r.prefix, r.name, Ticket)
            fix_spec(p, dest / "spec.md", f, r.prefix, r.name)
        T.append(new / "events.jsonl", *events_for(p, r, evs))
        for name, text in (("weave-map.md", maps.get(r.name)), ("PROGRESS.md", progress.get(r.name)),
                           *((f"unravel/{k}", v) for k, v in guides.get(r.name, {}).items())):
            if text and not (new / name).exists():
                (new / name).parent.mkdir(parents=True, exist_ok=True)
                T.write(new / name, text)
    new = loom.root / NEW
    shutil.copytree(src, new, symlinks=True, ignore=lambda d, ns: [n for n in ns if n in (".lock", KEPT, *ONCE) and Path(d) == src])
    (new / "claims").mkdir(exist_ok=True)
    for f, rs in p.features.items():
        if workspace.HUB not in rs and rs:
            system.rmtree(new / "features" / f)
            for kind in ("checkpoints", "handovers", "verification"):
                system.rmtree(new / kind / f, ignore_errors=True)
        elif len(rs) > 1:
            system.rmtree(new / "features" / f)
            copy_feature(p, f, workspace.HUB, src / "features" / f, new / "features" / f)
            for kind in ("checkpoints", "handovers", "verification"):
                if (src / kind / f).is_dir():
                    system.rmtree(new / kind / f)
                    copy_feature(p, f, workspace.HUB, src / kind / f, new / kind / f)
        if workspace.HUB in rs:
            fix_spec(p, new / "features" / f / "spec.md", f, "", workspace.HUB)
        for t in sorted((new / "features" / f / "issues").glob("*.md")):
            if re.match(r"\d+-", t.name):
                fix_ticket(p, t, f, "", workspace.HUB, Ticket)
    if maps:
        T.write(new / "weave-map.md", maps[workspace.HUB])
    if workspace.HUB in progress:
        T.write(new / "PROGRESS.md", progress[workspace.HUB]) if progress[workspace.HUB] else (new / "PROGRESS.md").unlink(missing_ok=True)
    for name, files in guides.items():
        for k in files:
            (new / "unravel" / k).unlink(missing_ok=True)
    creel.rehome(new / creel.FOLDER, p.home)
    T.write(new / "config.toml", hub_config(T.read(src / "config.toml"), p.kids, answers))
    (new / "tasks").mkdir(exist_ok=True)
    for t in p.tasks.values():
        path = hubs.write_task(loom, t)          # written with the Hub's folder names, then moved into the new record
        path.replace(new / "tasks" / path.name)
    if (src / "tasks").is_dir() and not any((src / "tasks").iterdir()):
        (src / "tasks").rmdir()
    away = {i: h for i, h in p.home.items() if h != workspace.HUB}
    T.append(new / "events.jsonl", json.dumps({
        "ts": api.iso(), "ev": "records-moved", "ticket": None, "role": loom.role, "agent": loom.agent,
        "session": loom.session, "harness": loom.harness, "data": {
            "tickets": away, "features": [f for f, rs in p.features.items() if rs and workspace.HUB not in rs],
            "tasks": sorted(p.tasks)}}, sort_keys=True))
    return folders


# ---------------------------------------------------------------- the switch

def swap(folder: Path) -> None:
    """One folder's new record into place. Safe to repeat from any point."""
    new, now, old = folder / NEW, folder / ".orchestrator", folder / OLD
    if new.exists():
        if now.exists():
            if old.exists():
                raise Problem(f"{old} is in the way of the switch; move it out of the folder, then run this again")
            now.rename(old)
        new.rename(now)
    if old.exists():
        for d in ONCE:
            if (old / d).exists():
                if (now / d).exists():
                    raise Problem(f"{now / d} is in the way of the switch; move it out of the folder, then run this again")
                (old / d).rename(now / d)
        T.write(old / ".gitignore", "*\n")   # before it gets a place git can see
        kept = now / KEPT
        n = 2
        while kept.exists():
            kept, n = now / f"{KEPT}-{n}", n + 1
        old.rename(kept)


def finish(root: Path, st: dict, api) -> list[str]:
    """After the renames: git, agent files, maps and derived files of each record."""
    out = []
    workspace.forget()
    hub = api.Loom(root=root)
    for rec in [*hub.every_record()[1:], hub]:
        r = workspace.hub(rec.root)
        if rec is not hub:
            hubs.keep_out_of_git(r, st["answers"].get(rec.name) == "private")
        rec.ensure_gitignore()
        if rec is not hub and not rec.private:
            api.agent_files(rec)
        elif rec is hub:
            for name in ("AGENTS.md", "CLAUDE.md"):
                f = root / name
                if f.exists() and "<!-- weave:start -->" in T.read(f):
                    api.upsert_block(f, api.agents_block(rec))
                    break
        if rec.map_path.exists():
            text = T.read(rec.map_path)
            m = draft.parse(text)
            T.write(rec.map_path, draft.with_diagram(text, m, api.context_index(rec, m, text), root=rec.root))
        rec.rebuild(promote=False)
        if rec is not hub:
            out.append(f"{rec.name}: {hubs.many(len(rec.tickets()), 'Ticket')} in {rec.orch.relative_to(root).as_posix()}/"
                       + (" (kept out of git)" if rec.private else " (not committed: review and commit it there)"))
    return out


def run(loom, a, api) -> None:
    loom.require_role("orchestrator")
    root = moving(loom.root) or loom.root
    stage = root / STAGE
    if stage.exists():
        if not a.apply:
            return print("a move of this group's records broke off part-way. `weave settings repos records --apply` finishes it")
        return switch(root, T.load_json(stage), api)
    loom.require_warped()
    if loom.hub:
        raise Problem(f"run this in the group of repos: {loom.hub.root}")
    if not loom.ws:
        raise Problem("this repo has no Child repos, so there is nothing to move")
    if loom.split:
        return print("each repo of this group already keeps its own record")
    if not a.apply:
        p, answers, asks = look(loom, a, api)
        print("\n".join([*lines(p, answers), *asks, *(f"first: {x}" for x in p.stops)]))
        given = "".join(f" --records {x}" for x in a.records or [])
        return print("Show this to the user. On a yes: weave settings repos records --apply" + given)
    with loom.lock():
        p, answers, asks = look(loom, a, api)
        if p.stops or asks:
            raise Problem("nothing was moved yet:\n" + "\n".join(f"  {x}" for x in [*p.stops, *asks]))
        folders = build(p, answers, api)
        st = {"answers": answers, "folders": [f.relative_to(root).as_posix() for f in folders]}
        tmp = stage.with_suffix(".tmp")
        T.write(tmp, json.dumps(st))
        tmp.replace(stage)
        switch(root, st, api)


def switch(root: Path, st: dict, api) -> None:
    for f in st["folders"]:
        swap(root / f)
    said = finish(root, st, api)
    for f in st["folders"]:
        hubs.hide_while_moving(workspace.hub(root / f), HIDE, False)
    (root / STAGE).unlink()
    print("each repo now keeps its own record:")
    print("\n".join(f"  {x}" for x in said))
    print(f"The group's own changes aren't committed either. What was there before is in .orchestrator/{KEPT}/; delete it once you're satisfied.")
    print("Maps, digests and guides were split by code: run `weave map draw` in a repo to check its map.")
