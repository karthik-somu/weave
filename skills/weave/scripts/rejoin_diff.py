"""rejoin_diff: what two copies of one Move each did since they parted (v0.28, ADR-0032). Standard library only.

It reads three states: the Split record, the Kept copy (this one) and the Incoming copy, of which rejoin.py has made a
mirror here. Nothing is changed. The result is what comes across by itself, what the user must choose, and which numbers change.
"""
from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import re
import tomllib
from pathlib import Path

import areas
import external
import hubs
import redact
import spool_far as F
import textio as T
import workspace
import wtsetup

KEPT, INCOMING = "kept", "incoming"
RANK = ["PLANNED", "READY", "BLOCKED", "PAUSED", "IN_PROGRESS", "REWORK", "AWAITING_VERIFICATION", "VERIFIED", "INTEGRATED"]
VOLATILE = {"state", "attempts", "snag", "status"}       # fields that say how far a Ticket is, not what its plan is
TICKET_FILE = re.compile(r"features/(?P<f>[^/]+)/issues/(?P<n>\d+)-[^/]*\.md$")
TICKET_REC = re.compile(r"(?:features/(?P<f>[^/]+)/(?:checkpoints|handovers|verification)|(?:checkpoints|handovers|verification)/(?P<g>[^/]+))/(?P<n>\d+)/.+$")
TICKET_SESSION = re.compile(r"features/(?P<f>[^/]+)/sessions/(?P<n>\d+)-[^/]*$")
INTEGRATE = re.compile(r"^weave: integrate ([a-z0-9][a-z0-9-]*/\d+) ")
OUTPUT = ("STATE.json", "STATUS.md", "dashboard.html", "state.js")
NOT_FILES = ("events.jsonl", "config.toml", ".gitignore")


def fp(*xs: str) -> str:
    return hashlib.sha256("\0".join(xs).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def many(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def read(path: Path) -> str:
    try:
        return F.decode(F.content(path))
    except (FileNotFoundError, NotADirectoryError):
        return ""


class Copy:
    """One side: its folders here, its files by key, its repos, and its records."""

    def __init__(self, tops: list[str], files: dict, repos: list[dict], loom, plans: list[str] = ()):
        self.plans = plans
        self.tops, self.repos, self.loom = tops, {r["at"]: r for r in repos}, loom
        # as the Split record writes them: [size, sha256 or "link:…"]
        self.files = {p: [v[2], v[5] if v[0] == "f" else "link:" + v[4]] for p, v in files.items() if v[0] != "d" and not F.in_git(p)}
        self.linked = sorted(p[:-5] for p, v in files.items() if v[0] == "f" and p.endswith("/.git"))      # worktrees and submodules
        self.records = {("" if r is loom else r.root.relative_to(loom.root).as_posix() + "/"): r for r in loom.every_record()}

    def path(self, key: str) -> Path:
        return Path(F.at(self.tops, key))

    def under(self, key: str) -> dict:
        return {p[len(key) + 1:]: v for p, v in self.files.items() if p.startswith(key + "/")}


class Item:
    """One thing both copies changed."""

    def __init__(self, key: str, what: str, kept: str, incoming: str, print_: str, suggest: str = "", texts=None, name: str = ""):
        self.key, self.what, self.kept, self.incoming, self.fp = key, what, kept, incoming, print_
        self.suggest = suggest          # "", KEPT or INCOMING
        self.texts = texts              # () -> [(title, original or None, kept, incoming)], for showing differences
        self.name = name or what
        self.answer = ""


def signature(text: str) -> str:
    """A Ticket's plan without how far it is."""
    out = []
    for line in text.splitlines():
        m = external.FIELD_RE.match(line)
        if (m and m["k"].strip().lower() in VOLATILE) or not line.strip():
            continue
        out.append(re.sub(r"^(\s*[-*]\s+)\[[ xX]\]", r"\1[ ]", line.rstrip()))
    return "\n".join(out)


def blocks(text: str) -> tuple[str, list[tuple[tuple[str, int], str]]]:
    """A DECISIONS.md as (what comes before the first entry, [(id, its lines)])."""
    lines, prose = text.splitlines(keepends=True), external._prose(text)
    starts = [(i, (m[1], int(m[2]))) for i, line in enumerate(prose) if (m := areas.ENTRY_RE.match(line))]
    if not starts:
        return text, []
    out = [(k, "".join(lines[i:(starts[n + 1][0] if n + 1 < len(starts) else len(lines))])) for n, (i, k) in enumerate(starts)]
    return "".join(lines[:starts[0][0]]), out


class Names:
    """The new numbers of one record (or repo, for Decisions), and how they are written into incoming text."""

    def __init__(self):
        self.features: dict[str, str] = {}
        self.tickets: dict[str, str] = {}
        self.decisions: dict[tuple[str, int], int] = {}
        self.adr: dict[str, str] = {}       # ADR file name -> new file name

    def __bool__(self) -> bool:
        return bool(self.features or self.tickets or self.decisions)

    def ticket(self, tid: str) -> str:
        if tid in self.tickets:
            return self.tickets[tid]
        f, _, n = tid.partition("/")
        return f"{self.features.get(f, f)}/{n}"

    def line(self, s: str) -> str:
        if self.decisions:
            s = areas.ID_RE.sub(lambda m: f"{m[1]}-{self.decisions[k]:0{len(m[2])}d}" if (k := (m[1], int(m[2]))) in self.decisions else m[0], s)
            for a, b in self.adr.items():
                s = s.replace(a, b)
        if self.tickets or self.features:
            s = re.sub(r"(?<![\w/-])([a-z0-9][a-z0-9-]*)/(\d{2,})(?![\w/-])", lambda m: self.ticket(m[0]) if m[0] in self.tickets or m[1] in self.features else m[0], s)
        return s

    def text(self, new: str, old: str) -> str:
        """`new` with its ids changed, only in lines that `old` (the text at the split) doesn't have."""
        if not self:
            return new
        had = set(old.splitlines())
        return "".join(x if x.rstrip("\r\n") in had else self.line(x) for x in new.splitlines(keepends=True))

    def ticket_text(self, new: str, old: str, tid: str) -> str:
        """A Ticket's own file: also its title's number, and bare numbers in Blocked by."""
        text = self.text(new, old)
        if not (self.tickets or self.features):
            return text
        f, _, n = tid.partition("/")
        to, out = self.ticket(tid), []
        for line in text.splitlines():
            m = external.FIELD_RE.match(line)
            if m and m["k"].strip().lower() == "blocked by":
                line = re.sub(r"(?<![\w/-])\d+(?![\w/-])", lambda m: self.ticket(f"{f}/{int(m[0]):02d}").split("/")[1]
                              if f"{f}/{int(m[0]):02d}" in self.tickets else m[0], line)
            elif (t := re.match(r"^(#\s+)(\d+)(\s*[:.-].*)$", line)) and int(t[2]) == int(n):
                line = f"{t[1]}{to.split('/')[1]}{t[3]}"
            out.append(line)
        return "\n".join(out) + ("\n" if text.endswith("\n") else "")


class Diff:
    """Everything the two copies did since the split."""

    def __init__(self, rec: dict, kept: Copy, incoming: Copy, derived: list[str], secrets: bool):
        self.rec, self.k, self.t, self.derived, self.secrets = rec, kept, incoming, derived, secrets
        self.mid = rec["id"]
        self.items: list[Item] = []         # what the user chooses
        self.notes: list[str] = []          # what the user should know
        self.names = {p: Names() for p in set(kept.records) & set(incoming.records)}
        self.tasks: dict[str, str] = {}     # Hub task slug there -> its new one
        self.take: dict[tuple[str, str], str] = {}      # (record, Ticket there) -> new | incoming | same | an Item's answer
        self._item: dict[tuple, Item] = {}
        self.base_ids: dict[str, dict] = {}
        self.converted = kept.loom.split and "records" not in rec
        for p in self.names:
            self._features(p)
        for p in self.names:
            self._decisions(p)
        self._tasks()
        self._tickets()
        self._decision_items()
        self._files()
        self._env()
        self._submodules()

    # -- the state at the split
    def q(self, repo_key: str) -> str:
        """The mirror of a repo. It reads both copies' commits (rejoin.py joins their object stores)."""
        return str(self.t.path(repo_key))

    def git(self, key: str, *args: str) -> str:
        return (F.git(self.q(key), *args, check=False) or "").strip()

    def is_in(self, key: str, a: str, b: str) -> bool:
        """Commit `a` is `b` or comes before it."""
        return bool(a and b) and F.git(self.q(key), "merge-base", "--is-ancestor", a, b, check=False) is not None

    def base_ref(self, key: str, branch: str) -> str:
        return (self.rec["repos"].get(key) or {"refs": {}})["refs"].get(f"refs/heads/{branch}", "")

    def plan_at_split(self, rel: str) -> str | None:
        """A plan file's text when the copies parted. After `workspace records` it may be known under the Hub's old path."""
        plans = self.rec["plans"]
        if rel in plans or not self.converted:
            return plans.get(rel)
        i = rel.find(".orchestrator/")
        return plans.get(rel[i:]) if i > 0 else None

    def split_tree(self, key: str, checkout: str = "") -> str:
        """The commit that shows a checkout at the split: its private snapshot, or its HEAD where there is none."""
        r = self.rec["repos"].get(key)
        if not r:
            return ""
        c = checkout or key
        got = r["snapshots"].get(c) and self.git(key, "rev-parse", "--verify", "-q", r["snapshots"][c])
        return got or r["heads"].get(c, "")

    def log(self, side: Copy, prefix: str) -> list[str]:
        return [x for x in read(side.records[prefix].orch / "events.jsonl").splitlines() if x.strip()]

    def parted(self, prefix: str) -> int:
        """How many lines both logs start with. The record says it; after a layout change only the lines themselves do."""
        a, b = self.log(self.k, prefix), self.log(self.t, prefix)
        n = self.rec["events"] if not prefix else (self.rec.get("records") or {}).get(prefix)
        if n is not None and a[:n] == b[:n] and len(a) >= n and len(b) >= n:
            return n
        return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))

    def changed(self, side: Copy, key: str) -> bool:
        return side.files.get(key) != self.rec["files"].get(key)

    # -- numbers
    def base_tickets(self, prefix: str) -> dict[str, str]:
        """{id: text at the split} of one record."""
        out = {}
        for rel, text in self.rec["plans"].items():
            own = f"{prefix}.orchestrator/"
            if rel.startswith(own) or (self.converted and rel.startswith(".orchestrator/")):
                if m := TICKET_FILE.fullmatch(rel[rel.index(".orchestrator/") + 14:]):
                    out.setdefault(f"{m['f']}/{int(m['n']):02d}", text)
        for line in self.log(self.k, prefix)[:self.parted(prefix)]:
            if '"ev": "filed"' in line:
                for tid, rel in (json.loads(line).get("data", {}).get("tickets") or {}).items():
                    if (text := self.rec["plans"].get(prefix + rel)) is not None:
                        out.setdefault(tid, text)
        return out

    def _features(self, p: str) -> None:
        """Two new Features with one slug, and two new Tickets with one number: the incoming one takes the next free."""
        nm, base = self.names[p], self.base_tickets(p)
        own = f"{p}.orchestrator/features/"
        old = {i.split("/")[0] for i in base} | {r[len(own):].split("/")[0] for r in self.rec["plans"] if r.startswith(own)}
        if self.converted:
            old |= {r.split("/")[2] for r in self.rec["plans"] if r.startswith(".orchestrator/features/")}
        kt, tt = self.k.records[p].tickets(), self.t.records[p].tickets()
        kf, tf = set(self.k.records[p].features()) | {t.feature for t in kt.values()}, set(self.t.records[p].features()) | {t.feature for t in tt.values()}
        used = kf | tf | old
        for f in sorted((kf & tf) - old):
            n = 2
            while f"{f}-{n}" in used:
                n += 1
            nm.features[f] = f"{f}-{n}"
            used.add(nm.features[f])
        top: dict[str, int] = {}
        for i in [*kt, *tt, *base]:
            f, n = i.split("/")
            top[f] = max(top.get(f, 0), int(n))
        for i in sorted(tt):
            f = i.split("/")[0]
            if i not in base and i in kt and f not in nm.features:
                top[f] += 1
                nm.tickets[i] = f"{f}/{top[f]:02d}"
        self.base_ids[p] = base

    def repo_keys(self, prefix: str) -> list[str]:
        """The repos whose Decisions a record's names cover: its own, and in a Hub with one record every Child repo."""
        if self.k.loom.split:
            return [f"0/{prefix.rstrip('/') or '.'}"]
        return [f"0/{r.prefix.rstrip('/') or '.'}" for r in self.k.loom.repos()]

    def record_of_repo(self, key: str) -> str:
        return (key[2:] + "/" if key != "0/." else "") if self.k.loom.split else ""

    def _entries(self, key: str, ref: str) -> dict[tuple[str, int], dict]:
        """{id: {title, date, file, text, ident}} of the Decisions in one commit."""
        out, texts = {}, {}
        for e in areas.entries_at(Path(self.q(key)), ref, bodies=True) if ref else []:
            if e.file not in texts:
                texts[e.file] = F.git(self.q(key), "show", f"{ref}:{e.file}", check=False) or ""
            out[e.key] = self._entry(e, texts[e.file])
        return out

    @staticmethod
    def _entry(e, text: str) -> dict:
        body = text if areas.ADR_FILE.match(e.file.rsplit("/", 1)[-1]) else dict(blocks(text)[1]).get(e.key, "")
        return {"title": e.title, "date": e.date, "status": e.status, "file": e.file, "text": body.strip(), "ident": e.ident, "id": e.id}

    def _side_entries(self, side: Copy, key: str, base: dict) -> dict[tuple[str, int], dict]:
        """The Decisions one side has that the split didn't, or changed: from its files, then its branches."""
        out: dict = {}
        prefix = "" if key == "0/." else key[2:] + "/"
        st = areas.load(side.path(key)) if side.path(key).is_dir() else None
        for a in st.areas if st else []:
            for e in a.entries:
                if not a.repo:
                    x = self._entry(e, read(side.path(key) / e.file))
                    if not base.get(e.key) or base[e.key]["text"] != x["text"]:
                        out[e.key] = x
        r = side.repos.get(key)
        unfinished = self._ticket_branches(side, key, done=False)
        for ref, sha in (r["refs"] if r else {}).items():
            b = ref.removeprefix("refs/heads/")
            if ref.startswith("refs/heads/") and sha != self.base_ref(key, b) and b not in unfinished and not b.startswith("weave-saved/"):
                for k, x in self._entries(key, sha).items():
                    if (not base.get(k) or base[k]["text"] != x["text"]) and k not in out:
                        out[k] = x
        return out

    def _ticket_branches(self, side: Copy, key: str, done: bool | None = None) -> dict[str, tuple[str, str]]:
        """{branch: (record, Ticket)} of one side's Tickets in a repo. `done`: only finished ones, or only the others."""
        out = {}
        for p, lm in side.records.items():
            for i, t in lm.tickets().items():
                if self.key_of(side, p, t) == key and done in (None, t.state == "INTEGRATED"):
                    out[lm.ticket_branch(t)] = (p, i)
        return out

    def key_of(self, side: Copy, prefix: str, t) -> str:
        lm = side.records[prefix]
        return f"0/{(prefix + lm.repo_of(t).prefix).rstrip('/') or '.'}"

    def _decisions(self, p: str) -> None:
        self.entries = getattr(self, "entries", {})
        for key in self.repo_keys(p):
            if key not in self.t.repos or key not in self.k.repos:
                continue
            base = self._entries(key, self.split_tree(key))
            for ref, sha in self.rec["repos"].get(key, {"refs": {}})["refs"].items():
                if ref.startswith("refs/heads/weave/"):
                    base = {**self._entries(key, sha), **base}
            mine, theirs = self._side_entries(self.k, key, base), self._side_entries(self.t, key, base)
            top: dict[str, int] = {}
            for side in (self.k, self.t):         # numbers unfinished Tickets took count too, so none is given out twice
                for ref, sha in side.repos[key]["refs"].items():
                    if ref.startswith("refs/heads/"):
                        for e in areas.entries_at(Path(self.q(key)), sha):
                            top[e.code] = max(top.get(e.code, 0), e.num)
            for c, n in [*base, *mine, *theirs]:
                top[c] = max(top.get(c, 0), n)
            nm = self.names[p]
            for k in sorted(theirs):
                if k not in base and k in mine and mine[k]["ident"] != theirs[k]["ident"]:
                    top[k[0]] += 1
                    nm.decisions[k] = top[k[0]]
                    name = theirs[k]["file"].rsplit("/", 1)[-1]
                    if m := areas.ADR_FILE.match(name):
                        nm.adr[name] = f"{top[k[0]]:0{len(m[1])}d}-{m[2]}.md"
            self.entries[key] = (base, mine, theirs)

    def _tasks(self) -> None:
        """Two new Hub tasks with one slug are two things, unless they say the same."""
        kd, td = hubs.tasks_dir(self.k.loom), hubs.tasks_dir(self.t.loom)
        have = {p.stem for d in (kd, td) if d.is_dir() for p in d.glob("*.md")}
        for p in sorted(td.glob("*.md")) if td.is_dir() else []:
            if (kd / p.name).exists() and self.plan_at_split(f".orchestrator/tasks/{p.name}") is None and read(kd / p.name) != read(p):
                n = 2
                while f"{p.stem}-{n}" in have:
                    n += 1
                self.tasks[p.stem] = f"{p.stem}-{n}"
                have.add(self.tasks[p.stem])

    def numbers(self) -> list[str]:
        out = []
        for p, nm in sorted(self.names.items()):
            at = f" in {p.rstrip('/')}" if p else ""
            tt = self.t.records[p].tickets()
            out += [f"Feature {a} → {b}{at}" for a, b in sorted(nm.features.items())]
            out += [f"Ticket {a} → {b}{at} ({tt[a].title})" for a, b in sorted(nm.tickets.items())]
            for key in self.repo_keys(p):
                theirs = self.entries.get(key, ({}, {}, {}))[2]
                out += [f"Decision {theirs[k]['id']} → {k[0]}-{n:0{len(theirs[k]['id'].split('-')[1])}d}{at} ({theirs[k]['title']})"
                        for k, n in sorted(nm.decisions.items()) if k in theirs]
        return out + [f"group task {a} → {b}" for a, b in sorted(self.tasks.items())]

    # -- Tickets
    def ticket_facts(self, side: Copy, p: str, tid: str) -> dict:
        lm = side.records[p]
        t = lm.tickets(tid.split("/")[0]).get(tid)
        if not t:
            return {}
        key = self.key_of(side, p, t)
        branch = lm.ticket_branch(t)
        sha = (side.repos.get(key) or {"refs": {}})["refs"].get(f"refs/heads/{branch}", "")
        wt = next((w for w in (side.repos.get(key) or {"worktrees": []})["worktrees"]
                   if Path(F.at(side.tops, w["at"])).resolve() == lm.ticket_worktree(t).resolve()), None)
        own, recs = f"0/{p}.orchestrator/", {}
        for f, v in side.files.items():
            if f.startswith(own) and (m := TICKET_REC.fullmatch(f[len(own):])) and f"{m['f'] or m['g']}/{int(m['n']):02d}" == tid:
                recs[f] = v
        return {"t": t, "key": key, "branch": branch, "sha": sha, "wt": wt, "recs": recs}

    def touched(self, side: Copy, x: dict, old: str) -> bool:
        """Has one side worked on a Ticket that was there at the split? Becoming READY by itself isn't work."""
        t = x["t"]
        was = re.search(r"^\*\*State:\*\*\s*(\w+)", old, re.M)
        idle = {"PLANNED", "READY"}
        before = was[1].upper() if was else "PLANNED"
        if signature(t.text) != signature(old) or (t.state != before and not {t.state, before} <= idle):
            return True
        if x["sha"] != self.base_ref(x["key"], x["branch"]) or any(self.changed(side, f) for f in x["recs"]):
            return True
        return bool(x["wt"]) and self.wt_changed(side, x["wt"]["at"])

    def wt_changed(self, side: Copy, key: str) -> bool:
        was = {f[len(key) + 1:]: v for f, v in self.rec["files"].items() if f.startswith(key + "/")}
        return side.under(key) != was

    def says(self, side: Copy, p: str, x: dict) -> str:
        """One side of a Ticket in a line: how far, its commits, its files, its last results."""
        t, out = x["t"], [x["t"].state]
        if x["sha"]:
            fb = (side.repos[x["key"]]["refs"]).get("refs/heads/" + side.records[p].feature_branch(t.change), "")
            start = self.git(x["key"], "merge-base", x["sha"], self.base_ref(x["key"], x["branch"]) or fb or x["sha"])
            merged = next((c for c, i in self.merges(side, x["key"], p) if i == t.id), "")
            if merged:
                start = self.git(x["key"], "rev-parse", f"{merged}^1")
            n = self.git(x["key"], "rev-list", "--count", f"{start}..{x['sha']}")
            files = self.git(x["key"], "diff", "--name-only", start, x["sha"]).splitlines()
            files = [f for f in files if not f.startswith(".orchestrator/")]
            out.append(f"{many(int(n or 0), 'commit')} since the split" if not merged else many(int(n or 0), "commit"))
            if files:
                out.append(", ".join(files[:5]) + (f" and {len(files) - 5} more" if len(files) > 5 else ""))
        if x["wt"] and x["wt"]["dirty"]:
            out.append(many(x["wt"]["dirty"], "uncommitted file"))
        rounds = [r for r in side.records[p].records("verification", t) if re.fullmatch(r"round-\d+\.json", r.name)]
        if rounds:
            try:
                d = T.load_json(rounds[-1])
                ok = [c.get("rc") == 0 for c in (d.get("machine") or {}).get("checks", [])]
                out.append(f"{sum(ok)} of {len(ok)} checks passed" if ok else "checks run")
                if d.get("review"):
                    out.append(f"review: {d['review'].get('verdict')}")
            except ValueError:
                pass
        return " · ".join(out)

    def merges(self, side: Copy, key: str, p: str) -> list[tuple[str, str]]:
        """[(commit, Ticket)] that weave merged since the split, on any branch of a repo."""
        said = {}
        for line in self.log(side, p):
            if '"commit"' in line or '"rejoin"' in line:
                e = json.loads(line)
                d = e.get("data") or {}
                if e.get("ev") == "transition" and d.get("to") == "INTEGRATED" and d.get("commit"):
                    said[d["commit"]] = e["ticket"]
                elif e.get("ev") == "rejoin":
                    said.update({c["now"]: c["ticket"] for c in d.get("commits") or [] if c.get("ticket")})
        out, seen = [], set()
        old = [f"^{s}" for r, s in self.rec["repos"].get(key, {"refs": {}})["refs"].items() if r.startswith("refs/heads/")]
        tips = [s for r, s in side.repos[key]["refs"].items() if r.startswith(("refs/heads/", "refs/remotes/")) and not r.startswith("refs/heads/weave-saved/")]
        for line in self.git(key, "log", "--format=%H%x00%s", *dict.fromkeys(tips), *dict.fromkeys(old), "--").splitlines() if tips else []:
            sha, _, subject = line.partition("\0")
            tid = next((i for s, i in said.items() if sha.startswith(s)), "") or ((m := INTEGRATE.match(subject)) and m[1]) or ""
            if tid and sha not in seen:
                seen.add(sha)
                out.append((sha, tid))
        return out

    def _tickets(self) -> None:
        for p, nm in sorted(self.names.items()):
            base = self.base_ids[p]
            for tid in sorted(self.t.records[p].tickets()):
                there, here = self.ticket_facts(self.t, p, tid), self.ticket_facts(self.k, p, tid)
                f = tid.split("/")[0]
                if tid not in base:
                    self.take[p, tid] = "same" if here and tid not in nm.tickets and f not in nm.features else "new"
                    continue
                if not self.touched(self.t, there, base[tid]):
                    self.take[p, tid] = "same"
                elif not here or not self.touched(self.k, here, base[tid]):
                    self.take[p, tid] = INCOMING
                elif self._alike(here, there):
                    self.take[p, tid] = "same"
                else:
                    self.take[p, tid] = "ask"
                    a, b = here["t"].state, there["t"].state
                    ends = {"INTEGRATED", "CANCELLED"}
                    pick = "" if {a, b} == ends else KEPT if b == "CANCELLED" else INCOMING if a == "CANCELLED" else \
                        INCOMING if RANK.index(b) > RANK.index(a) else KEPT
                    at = f"{p.rstrip('/')}: " if p else ""
                    it = Item(f"ticket:{p}{tid}", f"Ticket {at}{tid} {there['t'].title}", self.says(self.k, p, here), self.says(self.t, p, there),
                              fp(*(y for x, s in ((here, self.k), (there, self.t)) for y in (x["t"].text, x["sha"], json.dumps(sorted(x["recs"].items())),
                                   json.dumps(sorted(s.under(x["wt"]["at"]).items())) if x["wt"] else ""))), pick,
                              lambda a=here, b=there, o=base[tid]: [(f"the Ticket's text", o, a["t"].text, b["t"].text)], name=f"{at}{tid}")
                    it.ends = {a, b} == ends
                    self.items.append(it)
                    self._item["ticket", p, tid] = it

    @staticmethod
    def _alike(a: dict, b: dict) -> bool:
        return a["t"].text == b["t"].text and a["sha"] == b["sha"] and sorted(a["recs"].values()) == sorted(b["recs"].values()) \
            and (a["wt"] or {}).get("status") == (b["wt"] or {}).get("status")

    def chosen(self, p: str, tid: str) -> str:
        """What happens to one of the Incoming copy's Tickets: new, incoming, kept or same."""
        x = self.take.get((p, tid), "same")
        return self._item["ticket", p, tid].answer if x == "ask" else x

    # -- Decisions both changed
    def _decision_items(self) -> None:
        for key, (base, mine, theirs) in sorted(self.entries.items()):
            nm = self.names[self.record_of_repo(key)]
            for k in sorted(set(mine) & set(theirs)):
                a, b = mine[k], theirs[k]
                if k in nm.decisions or a["text"] == b["text"]:
                    continue
                at = "" if key == "0/." else f" in {key[2:]}"
                say = lambda x: " · ".join(y for y in (x["status"] or "no status", x["date"] or "no date", x["title"]) if y)  # noqa: E731
                it = Item(f"decision:{key}:{a['id']}", f"Decision {a['id']}{at}", say(a), say(b), fp(a["text"], b["text"]), "",
                          lambda a=a, b=b, o=(base.get(k) or {}).get("text"): [("the Decision", o, a["text"], b["text"])], name=a["id"])
                self.items.append(it)
                self._item["decision", key, k] = it

    def decision(self, key: str, k: tuple[str, int]) -> str:
        """'' when only one side changed it."""
        it = self._item.get(("decision", key, k))
        return it.answer if it else ""

    # -- the rest of each record
    def is_derived(self, rel: str) -> bool:
        return rel in OUTPUT or rel.startswith(("moves/", "before-records", "carried")) or \
            any(rel.startswith(d) if d.endswith("/") and "*" not in d else fnmatch.fnmatch(rel, d + ("*" if d.endswith("/") else "")) for d in self.derived)

    def new_rel(self, p: str, rel: str) -> str:
        """Where a file of the Incoming copy's record belongs in the result."""
        nm = self.names[p]
        m = TICKET_FILE.fullmatch(rel) or TICKET_REC.fullmatch(rel) or TICKET_SESSION.fullmatch(rel)
        if m:
            f = m.groupdict().get("f") or m.groupdict().get("g")
            to = nm.ticket(f"{f}/{int(m['n']):02d}")
            g, n = to.split("/")
            i, j = m.span("n")
            rel = rel[:i] + n + rel[j:]
            return rel.replace(f"features/{f}/", f"features/{g}/", 1) if rel.startswith("features/") else rel.replace(f"/{f}/", f"/{g}/", 1)
        if rel.startswith("features/") and (f := rel.split("/")[1]) in nm.features:
            return rel.replace(f"features/{f}/", f"features/{nm.features[f]}/", 1)
        if not p and rel.startswith("tasks/") and rel[6:-3] in self.tasks:
            return f"tasks/{self.tasks[rel[6:-3]]}.md"
        return rel

    def incoming_text(self, p: str, rel: str) -> str:
        """A record's text file as it arrives: new numbers in the lines written since the split."""
        path = self.t.records[p].orch / rel
        text, old = read(path), self.plan_at_split(f"{p}.orchestrator/{rel}") or ""
        text = self.names[p].text(text, old)
        if not p and rel.startswith("todo/"):         # a Hub's Task list names its repos' Tickets: `api:auth/01`
            named = {r.name: self.names[q] for q, r in self.t.records.items() if q and q in self.names}
            text = re.sub(r"(?<![\w:/-])([\w.-]+):([\w.-]+/\d+)(?![\w/-])", lambda m: f"{m[1]}:{named[m[1]].ticket(m[2])}" if m[1] in named else m[0], text)
        if not p and rel.startswith("tasks/"):
            t = hubs.read_task(path)
            for x in t.parts:
                rec = next((q for q, r in self.t.records.items() if r.name == x.repo), None)
                nm = self.names.get(rec) if rec is not None else None
                if nm and x.feature in nm.features:       # its row names the folder: `api/.orchestrator/features/auth`
                    text = re.sub(rf"(^\|\s*{re.escape(x.repo)}\s*\|.*?\.orchestrator/features/){re.escape(x.feature)}(`)", rf"\g<1>{nm.features[x.feature]}\2", text, flags=re.M)
        return text

    def record_files(self, side: Copy, p: str) -> dict[str, list]:
        """A record's files that belong to no Ticket and that nothing rebuilds."""
        own = f"0/{p}.orchestrator/"
        return {f[len(own):]: v for f, v in side.files.items() if f.startswith(own) and f[len(own):] not in NOT_FILES and not self.is_derived(f[len(own):])
                and not any(rx.fullmatch(f[len(own):]) for rx in (TICKET_FILE, TICKET_REC, TICKET_SESSION))}

    def _files(self) -> None:
        """Whole files of the plan: what only one side changed comes across; both, the user picks one."""
        self.copy: dict[str, list[str]] = {p: [] for p in self.names}         # record -> files to take from there
        self.gone: dict[str, list[str]] = {p: [] for p in self.names}
        for p in sorted(self.names):
            there, here = self.record_files(self.t, p), self.record_files(self.k, p)
            for rel in sorted(set(there) | set(here)):
                f = f"0/{p}.orchestrator/{rel}"
                to = self.new_rel(p, rel)
                if to != rel:
                    self.copy[p].append(rel)
                    continue
                was = self.rec["files"].get(f)
                if was is None and self.converted and (old := self.plan_at_split(f[2:])) is not None:
                    was = [len(old.encode("utf-8", "surrogateescape")), hashlib.sha256(old.encode("utf-8", "surrogateescape")).hexdigest()]
                a, b = here.get(rel), there.get(rel)
                if a == b or b == was:
                    continue
                if a == was:
                    (self.copy if b else self.gone)[p].append(rel)
                    continue
                if b is None:
                    self.notes.append(f"{f[2:]} was deleted there and changed here; it stays")
                    continue
                self._ask_file(p, rel, f)
            self._config(p)
        self._other_plans()

    def _ask_file(self, p: str, rel: str, f: str) -> None:
        a, b = read(self.k.path(f)), self.incoming_text(p, rel)
        old = self.plan_at_split(f[2:])
        lines = lambda s: many(len(s.splitlines()), "line")  # noqa: E731
        it = Item(f"file:{f}", f"{f[2:]}", lines(a) if a else "deleted", lines(b), fp(a, b), "", lambda: [(rel, old, a, b)])
        self.items.append(it)
        self._item["file", p, rel] = it

    def files_to_copy(self, p: str) -> list[str]:
        return self.copy[p] + [k[2] for k, it in self._item.items() if k[0] == "file" and k[1] == p and it.answer == INCOMING]

    def _config(self, p: str) -> None:
        def flat(side):
            out = {}

            def walk(d, at):
                for k, v in d.items():
                    walk(v, f"{at}{k}.") if isinstance(v, dict) else out.__setitem__(at + k, v)
            try:
                walk(tomllib.loads(read(side.records[p].orch / "config.toml")), "")
            except tomllib.TOMLDecodeError:
                pass
            return out
        a, b = flat(self.k), flat(self.t)
        if diff := sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k)):
            self.notes.append(f"{p}.orchestrator/config.toml stays this copy's. Settings that differ there: {', '.join(diff)}")

    def _other_plans(self) -> None:
        """Plan files outside the records, such as a tracker's Tickets, that the Incoming copy edited without a commit."""
        self.loose: list[tuple[str, str]] = []       # (key of its repo, path in the repo) to take
        for rel in sorted(self.t.plans):
            f = f"0/{rel}"
            r = workspace.repo_for(self.t.loom.root, rel)
            key = f"0/{r.prefix.rstrip('/') or '.'}"
            sub = rel[len(r.prefix):]
            if sub.startswith(".orchestrator/") or key not in self.k.repos or not self.changed(self.t, f):
                continue
            text = read(self.t.path(f))
            head = F.git(self.q(key), "show", f"{self.t.repos[key]['main']['head']}:{sub}", check=False)
            if head == text or areas.is_generated(text):
                continue            # committed, so it arrives with its commit
            if sub.endswith("DECISIONS.md") or not self.changed(self.k, f) or read(self.k.path(f)) == text or areas.ADR_FILE.match(sub.rsplit("/", 1)[-1]):
                self.loose.append((key, sub))
                continue
            a = read(self.k.path(f))
            it = Item(f"file:{f}", rel, many(len(a.splitlines()), "line"), many(len(text.splitlines()), "line"), fp(a, text), "",
                      lambda a=a, b=text, o=self.plan_at_split(rel): [(rel, o, a, b)])
            self.items.append(it)
            self._item["loose", key, sub] = it

    def loose_files(self) -> list[tuple[str, str]]:
        return self.loose + [k[1:] for k, it in self._item.items() if k[0] == "loose" and it.answer == INCOMING]

    # -- settings files git ignores, and edits nobody committed
    def _env(self) -> None:
        """Ignored files that hold settings or secrets. Only names of files and settings ever leave this function."""
        self.settings: list[str] = []           # whole files only the Incoming copy changed
        self.env: dict[str, dict[str, str]] = {}        # file -> {setting: "" or where it is only}
        self.only_there: list[str] = []
        ks = [w["at"] for r in (*self.k.repos.values(), *self.t.repos.values()) for w in r["worktrees"]]
        for f in sorted(self.t.files):
            if any(f.startswith(k + "/") for k in ks) or f.startswith("0/.orchestrator/") or "/.orchestrator/" in f or not self.changed(self.t, f):
                continue
            key = max((k for k in self.t.repos if f.startswith(k.removesuffix(".") if k.endswith("/.") else k + "/")), key=len, default="")
            if not key:
                continue
            if key not in self.k.repos:
                continue            # that repo comes across whole
            sub = f[len(key.removesuffix(".") if key.endswith("/.") else key + "/"):]
            quiet = self.is_secret(sub)
            if not quiet and F.git(self.q(key), "check-ignore", "-q", "--no-index", "--", sub, check=False) is None:
                continue            # git has it, or shows it: commits and saved edits bring it
            if self.t.files[f] == self.k.files.get(f):
                continue
            if not quiet:
                self.only_there.append(f)
            elif not self.changed(self.k, f):
                self.settings.append(f)
            else:
                self.env[f] = {}
                if self.secrets and (sub.rsplit("/", 1)[-1].startswith(".env") or sub.endswith(".env")):
                    a, b = redact.parse_env(read(self.k.path(f))), redact.parse_env(read(self.t.path(f)))
                    self.env[f] = {n: "only here" if n not in b else "only there" if n not in a else "" for n in sorted(set(a) | set(b)) if a.get(n) != b.get(n)}

    def _submodules(self) -> None:
        """Their own repos live inside the project's .git, so a Rejoin doesn't join them. It says which ones were worked on there."""
        known = {w["at"] for r in self.t.repos.values() for w in r["worktrees"]}
        for key in self.t.linked:
            if key not in known and any(x.startswith(key + "/") and self.changed(self.t, x) and v != self.k.files.get(x) for x, v in self.t.files.items()):
                self.notes.append(f"the submodule {key.partition('/')[2]} was changed there, and a Rejoin doesn't join submodules. Push its commits from there, or copy them yourself, before you delete that copy")

    @staticmethod
    def is_secret(rel: str) -> bool:
        return bool(wtsetup.secret_names([rel]))

    def edited_twice(self) -> list[tuple[str, str | None, str, str]]:
        """Files that weren't committed at the split and that both sides changed since: (key, original, here, there).
        No original where the split has no snapshot."""
        out = []
        for key in self.rec["repos"]:
            snap = self.rec["repos"][key]["snapshots"].get(key)
            head = self.rec["repos"][key]["heads"].get(key)
            if key not in self.t.repos or key not in self.k.repos:
                continue
            dirty = [x for x in (F.git(self.q(key), "diff", "--name-only", "-z", head, snap, check=False) or "").split("\0") if x] if snap and head else []
            if not snap:
                pre = key.removesuffix(".") if key.endswith("/.") else key + "/"
                dirty = [f[len(pre):] for f in self.rec["files"] if f.startswith(pre) and self.changed(self.k, f) and self.changed(self.t, f)
                         and head and F.git(self.q(key), "cat-file", "-e", f"{head}:{f[len(pre):]}", check=False) is not None
                         and hashlib.sha256((F.git(self.q(key), "show", f"{head}:{f[len(pre):]}", check=False) or "").encode("utf-8", "surrogateescape")).hexdigest() != self.rec["files"][f][1]]
            for sub in dirty:
                f = f"{key.removesuffix('.') if key.endswith('/.') else key + '/'}{sub}"
                if sub.startswith(".orchestrator/") or self.is_secret(sub) or not (self.changed(self.k, f) and self.changed(self.t, f)) \
                        or self.k.files.get(f) == self.t.files.get(f):
                    continue
                old = F.git(self.q(key), "show", f"{snap}:{sub}", check=False) if snap else None
                out.append((f, old, read(self.k.path(f)), read(self.t.path(f))))
        return out


def show(title: str, old: str | None, a: str, b: str, limit: int = 120) -> list[str]:
    """The differences as lines for the user's own terminal: each side against the original, or the two sides."""
    def diff(x, y, frm, to):
        rows = list(difflib.unified_diff(x.splitlines(), y.splitlines(), frm, to, lineterm="", n=1))
        return rows[:limit] + ([f"… {len(rows) - limit} more lines"] if len(rows) > limit else [])
    if old is None:
        return [f"{title}: the two versions", *diff(a, b, "this copy", "there")]
    return [f"{title}: each against how it was when the copies parted", *diff(old, a, "original", "this copy"), *diff(old, b, "original", "there")]
