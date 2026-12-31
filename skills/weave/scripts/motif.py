"""motif: a Feature that lasts, and its page (v0.32, ADR-0045). Standard library only.

The page is `features/<slug>/feature.md`: what the Feature does now, its past Changes with their pull requests, ideas for
later, and the Components it uses. loom writes it when a Change is merged, or when the user has something put on it. Until then
the same is worked out from the Tickets each time, so a project from before v0.32 opens as it was, with no new file.
"""
from __future__ import annotations

import re
from pathlib import Path

import changes as CH
import draft
import textio as T

NOW, CHANGES, IDEAS = "What it does now", "Changes", "Ideas for later"
WRITES = ("components", "now", "idea", "join", "apart", "pull", "merged", "reject", "keep")
UPKEEP_TITLE = "Upkeep: work that belongs to no other Feature, such as updates and clean-up"
SMALL = {"with", "from", "that", "this", "into", "page", "pages", "feature", "support", "weave", "change", "make", "have", "when", "then", "more"}


# ---------------------------------------------------------------- the page

def path(loom, feature: str) -> Path:
    return loom.orch / "features" / feature / "feature.md"


def _names(line: str) -> list[str]:
    return [x for x in (y.strip().strip("`").strip() for y in line.split(",")) if x]


class Page:
    """A Feature's page. What loom doesn't know in it, such as a section of the user's own, stays as it is."""

    def __init__(self, loom, feature: str):
        self.feature, self.path = feature, path(loom, feature)
        self.there = self.path.exists()
        self.title, self.fields, self.lead = "", {}, []
        self.sections: list[list] = []           # [heading, text]
        fence = False
        for line in T.read(self.path).splitlines() if self.there else []:
            fence ^= line.lstrip().startswith(("```", "~~~"))
            if not fence and (m := re.match(r"##\s+(.+?)\s*$", line)):
                self.sections.append([m[1], ""])
            elif self.sections:
                self.sections[-1][1] += line + "\n"
            elif not self.title and (m := re.match(r"#\s+(.+?)\s*$", line)):
                self.title = m[1]
            elif m := re.match(r"\*\*(Components|Joined):\*\*\s*(.*)$", line):
                self.fields[m[1]] = _names(m[2])
            else:
                self.lead.append(line)

    def get(self, heading: str) -> str:
        return next((x.strip() for h, x in self.sections if h.lower() == heading.lower()), "")

    def put(self, heading: str, text: str) -> None:
        for s in self.sections:
            if s[0].lower() == heading.lower():
                s[1] = f"\n{text.strip()}\n\n"
                return
        order = [NOW, CHANGES, IDEAS]
        after = [n for n, s in enumerate(self.sections) if s[0] in order[:order.index(heading)]]
        self.sections.insert(max(after, default=-1) + 1, [heading, f"\n{text.strip()}\n\n"])

    @property
    def ideas(self) -> list[str]:
        return [m[1].strip() for x in self.get(IDEAS).splitlines() if (m := re.match(r"\s*[-*]\s+(.+)$", x))]

    def save(self, loom) -> None:
        for h in (NOW, CHANGES, IDEAS):
            if not any(s[0].lower() == h.lower() for s in self.sections):
                self.put(h, "")
        head = [f"# {self.title or self.feature}", ""] + [f"**{k}:** {', '.join(v)}" for k in ("Components", "Joined") if (v := self.fields.get(k))]
        lead = "\n".join(self.lead).strip()
        body = "".join(f"## {h}\n{x if x.strip() else chr(10)}" for h, x in self.sections)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        T.write(self.path, loom.clean("\n".join(head).rstrip() + "\n\n" + (lead + "\n\n" if lead else "") + body.rstrip() + "\n"))


def joined(loom) -> dict[str, str]:
    """Each Feature that was joined to another → that one."""
    to = {x: p.parent.name for p in sorted((loom.orch / "features").glob("*/feature.md")) for x in Page(loom, p.parent.name).fields.get("Joined", [])}
    out = {}
    for x in to:
        end, seen = to[x], {x}
        while end in to and end not in seen:
            seen.add(end)
            end = to[end]
        if end != x:
            out[x] = end
    return out


def family(loom, feature: str, to: dict[str, str] | None = None) -> list[str]:
    """A Feature and the ones that were joined to it."""
    to = joined(loom) if to is None else to
    return [feature, *sorted(x for x, y in to.items() if y == feature)]


def section(text: str, heading: str) -> str:
    """What stands under a heading in a spec or a Ticket, without its comments."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
    return re.sub(r"<!--.*?-->", "", m[1], flags=re.S).strip() if m else ""


def said(loom, k: str, ts: list) -> str:
    """What the Feature does after this Change, as its spec or a Ticket of it says."""
    p = CH.spec(loom, k)
    return next((x for q in [p, *(t.path for t in ts)] if q.exists() and (x := section(T.read(q, "replace"), NOW))), "")


def grown(now: str, ts: list) -> str:
    """Where nothing says it: what was there, and the criteria that this Change's Tickets met."""
    have = {x.strip().lstrip("-* ").strip() for x in now.splitlines()}
    new = [f"- {c['text']}" for t in ts for c in t.criteria if c["text"] not in have]
    return "\n".join(filter(None, [now.strip(), "\n".join(dict.fromkeys(new))]))


# ---------------------------------------------------------------- its Changes

def _state(k: str, ts: list, lg, approved: set[str]) -> str:
    get = CH._get
    if k in lg.rejected:
        return "rejected"
    if all(get(t, "state") == "CANCELLED" for t in ts):
        return "cancelled"
    if k in lg.stopped:
        return "stopped"
    if k in lg.merged:
        return "merged"
    if CH.built(ts):
        return "built"
    if k in lg.began or any(get(t, "state") in CH.STARTED for t in ts):
        return "being built"
    return "waiting" if k in approved else "planned"


def rounds(loom, feature: str, tix: dict, lg, approved: set[str], to: dict[str, str]) -> list[dict]:
    """Every Change of a Feature and of the ones joined to it, the oldest first."""
    fam, out = family(loom, feature, to), []
    for k, ts in CH.groups(tix).items():
        if CH.feature_of(k) not in fam:
            continue
        url = lg.merged.get(k) or next((u for (_, b), u in lg.pulls.items() if b == loom.feature_branch(k)), "")
        out.append({"key": k, "n": CH.number(k), "title": CH.title(loom, k, ts), "tickets": [CH._get(t, "id") for t in ts], "state": _state(k, ts, lg, approved), "url": url})
    return sorted(out, key=lambda c: (fam.index(CH.feature_of(c["key"])) == 0, CH.feature_of(c["key"]), c["n"]))


def table(rows: list[dict]) -> str:
    cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    return "\n".join(["| Change | What | Tickets | Pull request |", "| --- | --- | --- | --- |"]
                     + [f"| {c['key']} | {cell(c['title'])} | {', '.join(c['tickets'])} | {c['url'] or 'merged without one'} |" for c in rows if c["state"] == "merged"])


# ---------------------------------------------------------------- Components

def _map(loom) -> list[dict]:
    return draft.parse(T.read(loom.map_path))["components"] if loom.map_path.exists() else []


def touched(loom, comps: list[dict], ts: list) -> list[str]:
    """The Components whose files these Tickets change, in the map's order."""
    api = CH._api(loom)
    owns = [CH._get(t, "owns") for t in ts if CH._get(t, "state") != "CANCELLED"]
    return [c["name"] for c in comps if any(api.owns_overlap(o, [draft.norm_glob(g, loom.root) for g in c["paths"]]) for o in owns)]


def uses(loom, feature: str, tix: dict, comps: list[dict], page: Page, to: dict[str, str]) -> tuple[list[str], bool]:
    """(the Components of a Feature, whether the user confirmed them)."""
    if page.fields.get("Components"):
        return page.fields["Components"], True
    fam = family(loom, feature, to)
    return touched(loom, comps, [t for t in tix.values() if CH._get(t, "feature") in fam]), False


# ---------------------------------------------------------------- for the snapshot, the dashboard and the map

def facts(loom, feats: list[dict], tix: dict, mp: dict | None) -> None:
    """Give each Feature in a snapshot its page. Only reads."""
    lg, to, comps = CH.Log(loom, tix), joined(loom), (mp or {}).get("components") or []
    real, ok = None, {c["slug"] for c in CH.each(feats) if c["approved"]}
    for f in feats:
        k = f["slug"]
        page = Page(loom, k)
        names, sure = uses(loom, k, tix, comps, page, to)
        rows = rounds(loom, k, tix, lg, ok, to)
        now = page.get(NOW)
        if not page.there and (done := [c for c in rows if c["state"] == "merged"]):
            real = real if real is not None else loom.tickets()
            now = _worked_out(loom, done, real)
        for c in CH.each([f]):
            if c["slug"] in lg.merged:
                c["merged"] = True
            if rests := sorted({x for (ck, _), ps in lg.rests.items() if ck == c["slug"] for x in ps}):
                c["rests_on"] = rests
        f["page"] = {"title": page.title or _title(loom, k), "components": names, "confirmed": sure, "now": now, "ideas": page.ideas, "changes": rows,
                     **({"joined_to": to[k]} if k in to else {}), **({"joined": xs} if (xs := family(loom, k, to)[1:]) else {})}


def _worked_out(loom, rows: list[dict], tix: dict) -> str:
    now = ""
    for c in rows:
        ts = [tix[i] for i in c["tickets"] if i in tix and tix[i].state == "INTEGRATED"]
        now = said(loom, c["key"], ts) or grown(now, ts)
    return now


def _title(loom, feature: str) -> str:
    p = CH.spec(loom, feature)
    m = re.search(r"^#\s+(.+)$", T.read(p), re.M) if p.exists() else None
    return m[1].strip() if m else UPKEEP_TITLE if feature == CH.UPKEEP else feature


# ---------------------------------------------------------------- writing it

def _open(loom, feature: str) -> Page:
    """The page to write on, begun from what is known when there is none."""
    page = Page(loom, feature)
    page.title = page.title or _title(loom, feature)
    return page


def _write(loom, page: Page, now: str | None = None) -> None:
    tix, to = loom.tickets(), joined(loom)
    if page.fields.get("Joined"):
        to = {**to, **{x: page.feature for x in page.fields["Joined"]}}
    rows = rounds(loom, page.feature, tix, CH.Log(loom, tix), loom.approved_features(), to)
    done = [c for c in rows if c["state"] == "merged"]
    if now is None and not page.there:
        now = _worked_out(loom, done, tix)
    if now is not None:
        page.put(NOW, now)
    page.put(CHANGES, table(done) if done else "None merged yet.")
    page.save(loom)


def merged(loom, k: str) -> None:
    """A Change is merged: its Feature's page says what it does now, and links the pull request."""
    to = joined(loom)
    home = to.get(CH.feature_of(k), CH.feature_of(k))
    page = _open(loom, home)
    if page.there:
        ts = [t for t in loom.in_change(k).values() if t.state == "INTEGRATED"]
        _write(loom, page, said(loom, k, ts) or grown(page.get(NOW), ts))
    else:
        _write(loom, page)


def look(loom, ask: bool = True) -> list[str]:
    """For a step the user is at: which Changes were merged or rejected since, and what rests on them brought up to date."""
    out = CH.settle(loom, ask=ask)
    tix = loom.tickets()
    lg = CH.Log(loom, tix)
    for k, ts in CH.groups(tix).items():
        if CH.built(ts) and k not in lg.merged and k not in lg.rejected and lg.below(k):
            try:
                out += freshen(loom, k)
            except CH._api(loom).LoomError as exc:
                out.append(f"'{k}': {exc}")
    return out


def freshen(loom, k: str) -> list[str]:
    """Bring a finished Change up to date with the ones below it, and say when its pull request needs the new commits."""
    lg, out = CH.Log(loom, loom.tickets()), []
    for r in CH.repos(loom):
        if (k, r.name) in lg.rests and (got := CH.catch_up(loom, k, r)):
            fb = loom.feature_branch(k)
            out += got + ([f"  push it, so that its pull request has this too: git -C {r.path} push origin {fb}"] if (r.name, fb) in lg.pulls else [])
    return out


# ---------------------------------------------------------------- planning

def planned(loom, feature: str) -> dict:
    """The Tickets that a plan of this Feature is about: those of its unfinished Changes, or all when every one is finished."""
    tix = loom.tickets(feature)
    going = {k for k, ts in CH.groups(tix).items() if not CH.over(ts)}
    return {i: t for i, t in tix.items() if t.change in going} if going else tix


def hints(loom, feature: str, tix: dict, comps: list[dict], fresh: bool) -> list[str]:
    """What to ask or add before the user approves."""
    everything, to, out = loom.tickets(), joined(loom), []
    home = CH.feature_of(feature)
    if fresh and home in to:
        out.append(f"'{home}' is part of '{to[home]}' now, so plan new work there")
    page = Page(loom, to.get(home, home))
    names = touched(loom, comps, list(tix.values()))
    if fresh and home not in to and home != CH.UPKEEP and names:
        near = [(x, both) for x in loom.features() if x not in (home, CH.UPKEEP) and x not in to
                and (both := [c for c in uses(loom, x, everything, comps, Page(loom, x), to)[0] if c in names])]
        if near:
            out.append(f"'{home}' is a new Feature on Components that {', '.join(f'{x!r} ({_list(c)})' for x, c in near[:3])} uses too. "
                       "Ask the user: is this part of it? If so, make it a Change there")
    if page.fields.get("Components") and (more := [c for c in names if c not in page.fields["Components"]]):
        out.append(f"this also changes {_list(more)}, which '{page.feature}' didn't use so far. On the user's yes: "
                   f"weave status features {page.feature} --components \"{', '.join([*page.fields['Components'], *more])}\"")
    for k, ts in CH.groups(tix).items():
        if CH.number(k) > 1 and not CH.over(ts) and not said(loom, k, ts):
            out.append(f"'{k}': nothing says what the Feature does after it, so its page would get the acceptance criteria. "
                       f"Write '## {NOW}' in {'its Ticket' if len(ts) == 1 else CH.spec(loom, k).name}")
    return out


def _list(xs: list[str]) -> str:
    return ", ".join(xs)


def _words(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"\w{4,}", text.lower().replace("_", " ")) if w not in SMALL}


def together(loom, tix: dict, comps: list[dict], to: dict[str, str]) -> list[tuple[str, str, list[str]]]:
    """Features that look like one: they use mostly the same Components and share a word in their names. Only suggested."""
    apart = {frozenset(e["data"]["features"]) for e in loom.events()[0] if e.get("ev") == "features-apart"}
    fs = [f for f in loom.features() if f not in to and f != CH.UPKEEP]
    use = {f: set(uses(loom, f, tix, comps, Page(loom, f), to)[0]) for f in fs}
    name = {f: _words(f"{f.replace('-', ' ')} {_title(loom, f)}") for f in fs}
    return [(a, b, sorted(use[a] & use[b])) for n, a in enumerate(fs) for b in fs[n + 1:]
            if use[a] & use[b] and 2 * len(use[a] & use[b]) >= len(use[a] | use[b]) and name[a] & name[b] and frozenset((a, b)) not in apart]


# ---------------------------------------------------------------- the command

def find(loom, wanted: list[str]) -> list[tuple[int, str, list[str]]]:
    """Features that something the user asks for may belong to, the likeliest first: by Component, by file, then by word."""
    tix, comps, to = loom.tickets(), _map(loom), joined(loom)
    names = {}
    api = CH._api(loom)
    globs = {c["name"]: [draft.norm_glob(g, loom.root) for g in c["paths"]] for c in comps}
    for w in wanted:
        if c := next((c for c in comps if w.lower() in (c["name"].lower(), *(x.lower() for x in c.get("aliases") or []))), None):
            names[c["name"]] = w
        elif "/" in w or "." in w or "*" in w:
            names.update({c: w for c, gs in globs.items() if api.owns_overlap([draft.norm_glob(w, loom.root)], gs)})
    words, out = _words(" ".join(wanted)), []
    for f in loom.features():
        if f in to or f == CH.UPKEEP:
            continue
        fam, page = family(loom, f, to), Page(loom, f)
        mine = [t for t in tix.values() if t.feature in fam]
        use = uses(loom, f, tix, comps, page, to)[0]
        why = [f"uses {c}" for c in use if c in names]
        score = 3 * len(why)
        files = [w for w in wanted if ("/" in w or "." in w) and any(api.owns_overlap([draft.norm_glob(w, loom.root)], t.owns) for t in mine if t.state != "CANCELLED")]
        why += [f"has changed {w}" for w in files]
        score += 4 * len(files)
        text = " ".join([f.replace("-", " "), page.title or _title(loom, f), page.get(NOW), *page.ideas, *(t.title for t in mine)])
        if hit := words & _words(text):
            why.append("shares the words " + ", ".join(sorted({w.lower() for w in re.findall(r"\w{4,}", " ".join(wanted)) if w.lower()[:5] in hit})))
            score += 2 * len(hit)
        if score:
            out.append((score, f, why))
    return sorted(out, key=lambda x: (-x[0], x[1]))


def _next(loom, feature: str) -> str:
    """Where new work on a Feature goes."""
    g = CH.groups(loom.tickets(feature))
    opened = next((k for k, ts in reversed(list(g.items())) if not CH.over(ts)), "")
    k = opened or CH.key(feature, max((CH.number(x) for x in g), default=0) + 1)
    line = f"**Change:** {CH.number(k)}, " if CH.number(k) > 1 else ""
    at = CH.spec(loom, k).relative_to(loom.root).as_posix()
    return (f"New work: {'more of the open Change' if opened else 'a new Change,'} '{k}'. Its first new Ticket is {CH.next_number(loom, feature):02d} ({line}"
            f"in features/{feature}/issues/), and its spec, if it needs one, {at}")


def show(loom, feature: str) -> None:
    s = loom.snapshot()
    f = next((x for x in s["features"] if x["slug"] == feature), None)
    p = f["page"] if f else {"title": _title(loom, feature), "components": [], "confirmed": False, "now": "", "ideas": [], "changes": []}
    print(f"{loom.mark(feature)}: {p['title']}")
    if p.get("joined_to"):
        print(f"Part of '{p['joined_to']}' now: weave status features {p['joined_to']}")
    if p["components"]:
        print(f"Components: {_list(p['components'])}" + ("" if p["confirmed"] else f"  (suggested; on the user's yes: weave status features {feature} --components \"{', '.join(p['components'])}\")"))
    if p.get("joined"):
        print(f"Joined to it: {_list(p['joined'])}")
    print(f"\n{NOW}:\n{p['now'] or '  nothing yet: no Change of it is merged'}")
    print("\nChanges:")
    for c in p["changes"]:
        print(f"  {c['key']}  {c['title']}  [{c['state']}]  {len(c['tickets'])} Ticket{'s' if len(c['tickets']) != 1 else ''}" + (f"  {c['url']}" if c["url"] else ""))
    if not p["changes"]:
        print("  none yet")
    if p["ideas"]:
        print(f"\n{IDEAS}:\n" + "\n".join(f"  - {x}" for x in p["ideas"]))
    if not p.get("joined_to"):
        print("\n" + _next(loom, feature))


def overview(loom) -> None:
    tix, comps, to = loom.tickets(), _map(loom), joined(loom)
    lg, ok = CH.Log(loom, tix), loom.approved_features()
    fs = [f for f in loom.features() if f not in to and f != CH.UPKEEP]
    for f in [*fs, CH.UPKEEP]:
        names, sure = uses(loom, f, tix, comps, Page(loom, f), to)
        rows = rounds(loom, f, tix, lg, ok, to)
        going = [f"{c['key']} {c['state']}" for c in rows if c["state"] not in ("merged", "cancelled", "rejected")]
        print(f"{loom.mark(f)}: {Page(loom, f).title or _title(loom, f)}")
        print(f"    {len(rows)} Change{'s' if len(rows) != 1 else ''}" + (f" ({_list(going)})" if going else "")
              + (f" · {_list(names)}{'' if sure else ' (suggested)'}" if names else ""))
    for a, b, both in together(loom, tix, comps, to):
        print(f"\nask: do '{loom.mark(a)}' and '{loom.mark(b)}' belong together? Both use {_list(both)}. Yes → weave status features {a} --join {b}; no → weave status features {a} --apart {b}")


def _feature(loom, api, name: str, new: bool = False) -> str:
    if not CH.KEY.fullmatch(name) or (not new and name != CH.UPKEEP and CH.feature_of(name) not in loom.features()):
        raise api.LoomError(f"no Feature '{name}' (see: weave status features)")
    return name


def command(loom, api, a) -> None:
    """`loom motif …`: look at Features, or write on a page. Joining, confirming and rejecting are the user's."""
    if a.find:
        if a.feature:
            raise api.LoomError("--find looks through every Feature; leave the name out")
        found = [(n, rec, f, why) for rec in loom.every_record() for n, f, why in find(rec, a.find)]
        for _, rec, f, why in sorted(found, key=lambda x: -x[0])[:5]:
            print(f"{rec.mark(f)}: {Page(rec, f).title or _title(rec, f)}\n    {'; '.join(why)}\n    {_next(rec, f)}")
        print("\nAsk the user: is this part of one of these? Yes → a Change there. No → a new Feature." if found else
              "No Feature has this yet, so it is a new one.")
        return print(f"Work that belongs to no Feature, such as updates and clean-up, goes in '{CH.UPKEEP}'.")
    if not a.feature:
        if any(getattr(a, k) for k in WRITES):
            raise api.LoomError("name the Feature first: weave status features <feature> …")
        for rec in loom.every_record():
            overview(rec)
        return None
    loom, name = loom.whose(a.feature)
    k = _feature(loom, api, name)
    if not any(getattr(a, x) for x in WRITES):
        return show(loom, CH.feature_of(k))
    loom.require_role("orchestrator")
    with loom.lock():
        _edit(loom, api, a, k)
        loom.rebuild(promote=False)
    return None


def _edit(loom, api, a, k: str) -> None:
    f, to = CH.feature_of(k), joined(loom)
    tix = loom.tickets()
    if a.pull or a.merged or a.reject or a.keep:
        ts = CH.groups(tix).get(k)
        if not ts:
            raise api.LoomError(f"'{k}' has no Tickets")
        return _became(loom, api, a, k, ts)
    if f in to:
        raise api.LoomError(f"'{f}' is part of '{to[f]}' now: weave status features {to[f]} …")
    page = _open(loom, f)
    now = None
    if a.components:
        page.fields["Components"] = names = list(dict.fromkeys(_names(a.components)))
        if (known := [c["name"] for c in _map(loom)]) and (bad := [c for c in names if c not in known]):
            raise api.LoomError(f"the Weave map has no Component '{bad[0]}'; it has: {_list(known)}")
        line = f"the Components of '{f}' are {_list(names)}"
    elif a.now:
        p = Path(a.now)
        if not p.is_file():
            raise api.LoomError(f"no file {a.now}")
        now, line = T.read(p).strip(), f"the page of '{f}' says what it does now"
        if re.search(r"^#{1,2}\s", now, re.M):
            raise api.LoomError("leave out headings of the first two levels; this is one section of the page")
    elif a.idea:
        page.put(IDEAS, page.get(IDEAS) + f"\n- {' '.join(a.idea.split())}")
        line = f"noted as an idea for '{f}'"
    else:
        others = [_feature(loom, api, x) for x in a.join or a.apart]
        if bad := [x for x in others if x == f or "." in x or CH.UPKEEP in (x, f)]:
            raise api.LoomError(f"'{bad[0]}' can't be joined to '{f}'" + (f": '{CH.UPKEEP}' stays on its own" if CH.UPKEEP in (bad[0], f) else ""))
        if a.apart:
            for x in others:
                loom.event("features-apart", None, features=sorted([f, x]))
            return print(f"noted: {_list(others)} and '{f}' stay apart")
        if bad := [x for x in others if x in to]:
            raise api.LoomError(f"'{bad[0]}' is already part of '{to[bad[0]]}'")
        was = {x: Page(loom, x) for x in others}
        page.fields["Joined"] = list(dict.fromkeys([*page.fields.get("Joined", []), *others]))
        if page.fields.get("Components"):
            page.fields["Components"] = list(dict.fromkeys([*page.fields["Components"], *(c for p in was.values() for c in p.fields.get("Components", []))]))
        if page.there or any(p.there for p in was.values()):
            lg = CH.Log(loom, tix)
            g = CH.groups(tix)
            text = lambda p, x: p.get(NOW) if p.there else _worked_out(loom, [{"key": c, "tickets": [t.id for t in g[c]]} for c in g if CH.feature_of(c) == x and c in lg.merged], tix)  # noqa: E731
            now = "\n".join(filter(None, [text(page, f), *(text(p, x) for x, p in was.items())]))
        if ideas := [i for p in was.values() for i in p.ideas]:
            page.put(IDEAS, "\n".join(filter(None, [page.get(IDEAS), *(f"- {i}" for i in ideas)])))
        loom.event("features-joined", None, feature=f, joined=others)
        line = f"{_list(others)} {'is' if len(others) == 1 else 'are'} part of '{f}' now. Their Tickets and branches keep their names"
    _write(loom, page, now)
    print(line)
    return None


def _became(loom, api, a, k: str, ts: list) -> None:
    lg = CH.Log(loom, loom.tickets())
    if a.keep:
        if k not in lg.stopped:
            raise api.LoomError(f"'{k}' hasn't stopped")
        loom.event("change-kept", None, change=k)
        return print(f"'{k}' goes on, with the work of the rejected Change in it")
    if not CH.built(ts):
        raise api.LoomError(f"'{k}' isn't built yet")
    if a.pull:
        name = re.match(r"https://[^/\s]+/([^/\s]+/[^/\s]+)/pull/\d+$", a.pull.strip())
        repos = loom.feature_repos([t for t in ts if t.state == "INTEGRATED"])
        r = next((r for r in repos if name and CH.pulls.github(r) == name[1]), repos[0] if len(repos) == 1 else None)
        if not name or not r:
            raise api.LoomError(f"{a.pull} isn't the address of a pull request in {' or '.join(x.name for x in repos)}")
        loom.event("pull", None, repo=r.name, branch=loom.feature_branch(k), base=loom.base_of(r), url=a.pull.strip())
        if k in lg.merged:
            loom.event("change-merged", None, change=k, url=a.pull.strip())
            home = joined(loom).get(CH.feature_of(k), CH.feature_of(k))
            _write(loom, _open(loom, home))
        return print(f"noted: {a.pull.strip()} is the pull request of '{k}'")
    if a.merged:
        if k in lg.merged:
            return print(f"'{k}' is already noted as merged")
        url = next((u for (_, b), u in lg.pulls.items() if b == loom.feature_branch(k)), "")
        loom.event("change-merged", None, change=k, url=url)
        merged(loom, k)
        return print(f"'{k}' is merged: the page of '{joined(loom).get(CH.feature_of(k), CH.feature_of(k))}' is up to date")
    if k in lg.merged:
        raise api.LoomError(f"'{k}' is merged already; undo it with a new Change")
    return print("\n".join(CH.reject(loom, k, a.reject)))
