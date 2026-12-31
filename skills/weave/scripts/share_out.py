"""share_out: suggest which Changes can be built at once and on which copy (v0.33, ADR-0047). Standard library only.

Reads planned Changes across the repo (or every repo of a Hub), asks each eligible Test copy once for its strength and last-read
Allowances (`spool_far.op_strength`), applies lend.py's own rules (`planned`, `clash`, `inside`), and prints a split or lends
each Change through `lend.give`. Uses no model.
"""
from __future__ import annotations

import argparse
import contextlib
import platform
import time
from dataclasses import dataclass, field

import allowance as AL
import changes as CH
import copies as C
import hubs
import lend
import spool as S
import spool_far as F
import switch as W
from spool import SpoolError, many, names, say

SIZE_WEIGHT = {"XS": 1, "S": 2, "M": 3, "L": 4}
SYSTEM_LABELS = {"windows": {"windows"}, "darwin": {"darwin", "mac", "macos"}, "linux": {"linux"}}


@dataclass
class ChangeInfo:
    rec: object
    key: str
    mark: str
    tickets: list
    areas: list[str]
    needs: set[str]
    pins: set[str]
    planned_ok: bool
    planned_why: str = ""
    dep_changes: list[str] = field(default_factory=list)
    same_feature: list[str] = field(default_factory=list)
    hub_wait: str = ""
    clashes: list[str] = field(default_factory=list)
    clash_marks: list[str] = field(default_factory=list)
    clashes_fixed: list[str] = field(default_factory=list)

    @property
    def size_key(self) -> tuple[int, int]:
        return len(self.tickets), sum(SIZE_WEIGHT.get(getattr(t, "size", ""), 2) for t in self.tickets)


@dataclass
class CopyInfo:
    entry: dict
    name: str
    system: str
    cpus: int
    memory_gb: int | None
    limit: int
    busy: int
    allowances: dict
    names: set[str]
    labels: set[str]

    @property
    def free(self) -> int:
        return max(0, self.limit - self.busy)

    @property
    def rank(self) -> tuple:
        return self.free > 0, self.free, self.limit, self.cpus, self.memory_gb or 0


@dataclass
class Assign:
    change: ChangeInfo
    copy: CopyInfo
    why: str


@dataclass
class Wait:
    change: ChangeInfo
    why: str


@dataclass
class Plan:
    active_here: list[str] = field(default_factory=list)
    stay: ChangeInfo | None = None
    stay_why: str = ""
    assigns: list[Assign] = field(default_factory=list)
    waits: list[Wait] = field(default_factory=list)
    left_out: list[tuple[str, str]] = field(default_factory=list)
    copies: list[CopyInfo] = field(default_factory=list)
    local_allowances: dict = field(default_factory=dict)
    one_line: str = ""


# ---------------------------------------------------------------- asking copies and reading local facts

def local_system() -> str:
    return platform.system()


def probe(e: dict) -> dict:
    """Ask one Test copy once for its computer's strength and last-read Allowances."""
    with contextlib.closing(W.reach(e)) as ssh:
        ssh.find()
        return ssh.call("strength")


def local_allowances() -> dict:
    """What is left of each Harness's Allowance as last read on this computer."""
    out = {}
    for h in sorted(AL._load()):
        r = AL.last(h)
        if not r or (not r.windows and not r.refused):
            continue
        wins = [{"minutes": w.minutes, "left": round(max(0.0, min(100.0, 100.0 - w.used)), 1), "resets": w.resets, "scope": w.scope} for w in r.windows]
        out[h] = {"windows": wins, "at": r.at, "refused": r.refused}
    return out


def _system_labels(sys_name: str) -> set[str]:
    return set(SYSTEM_LABELS.get(sys_name.lower(), set()))


def _copy_info(top, e: dict, info: dict) -> CopyInfo:
    sys_name = str(info.get("system") or e.get("system") or "")
    labels = _system_labels(sys_name)
    to = e.get("to") or ""
    host = to.split("@")[-1].split(":")[0].lower() if to and to != S.HERE else ""
    copy_names = {e["name"].lower()} | ({to.lower(), host, W.slug(to)} if host else set())
    for m in top.machines.values():
        if not m.main and (m.name.lower() in copy_names or (m.hc and m.hc.lower() in copy_names) or (m.ssh and m.ssh.lower() == to.lower())):
            copy_names.add(m.name.lower())
            labels |= {x.lower() for x in m.labels}
            if m.windows:
                labels.add("windows")
    return CopyInfo(
        entry=e, name=e["name"], system=sys_name, cpus=max(1, int(info.get("cpus") or 1)),
        memory_gb=info.get("memory_gb"), limit=max(1, int(info.get("limit") or 1)),
        busy=max(0, int(info.get("busy") or 0)), allowances=info.get("allowances") or {},
        names=copy_names, labels=labels,
    )


def _live_caps(top) -> tuple[set[str], set[str]]:
    """(names, labels) of this computer (the Live copy)."""
    sys_name = local_system()
    labels = _system_labels(sys_name) | {"you-look"}
    own_name = (C.state(top).get("name") or "first").lower()
    live_names = {"main", "here", own_name, platform.node().lower()}
    ms = top.machines
    if "main" in ms:
        labels |= {x.lower() for x in ms["main"].labels}
    if "darwin" in labels and (not ms or "computer-use" in labels or not any("computer-use" in m.labels for m in ms.values())):
        labels.add("computer-use")
    return live_names, labels


# ---------------------------------------------------------------- collecting Changes with lend.py's own rules

def _collect_changes(top) -> tuple[list[str], list[ChangeInfo], list[Wait]]:
    """(already being built here, planned unstarted unlent Changes, stopped Changes)."""
    active_here: list[str] = []
    candidates: list[ChangeInfo] = []
    stopped_waits: list[Wait] = []
    for rec in top.every_record():
        tix = rec.tickets()
        groups = CH.groups(tix)
        lent = lend.away(rec)
        lg = CH.Log(rec, tix)
        rec_active = {k for k, ts in groups.items() if not CH.over(ts) and k not in lent and k not in lg.rejected
                      and any(t.state in CH.STARTED or rec.claim_live(rec.claim(t.id)) for t in ts)}
        active_here.extend(rec.mark(k) for k in sorted(rec_active))
        fixed = set(lent) | rec_active
        for k, ts in groups.items():
            if CH.over(ts) or k in lent or k in lg.rejected or k in rec_active:
                continue
            live_ts = [t for t in ts if t.state != "CANCELLED"]
            open_ts = [t for t in live_ts if t.state not in CH.FINAL]
            if not open_ts:
                continue
            needs = {n for t in live_ts for n in t.needs}
            pins = {p.lower() for t in live_ts if (p := t.get("machine").strip("` "))}
            mark = rec.mark(k)
            if k in lg.stopped:
                ci = ChangeInfo(rec=rec, key=k, mark=mark, tickets=open_ts, areas=[], needs=needs, pins=pins, planned_ok=False, planned_why=lg.stopped[k])
                stopped_waits.append(Wait(ci, f"stopped: rests on {lg.stopped[k]}"))
                continue
            try:
                areas = lend.planned(rec, k)
                planned_ok, planned_why = True, ""
            except SpoolError as exc:
                areas = list(dict.fromkeys(o for t in live_ts for o in t.owns))
                planned_ok, planned_why = False, str(exc)
            dep_changes = sorted({rec.mark(tix[d].change) for t in live_ts for d in t.deps if d in tix and tix[d].change != k and tix[d].state not in CH.FINAL})
            same_feat = [rec.mark(x) for x, xs in CH.groups(rec.tickets(CH.feature_of(k))).items()
                         if x != k and not CH.over(xs) and CH.number(x) < CH.number(k)]
            hub_wait = hubs.waits(rec, k)
            clashes = lend.clash(rec, k, areas)
            clash_marks = [rec.mark(x) for x in clashes]
            clashes_fixed = [rec.mark(x) for x in clashes if x in fixed]
            candidates.append(ChangeInfo(
                rec=rec, key=k, mark=mark, tickets=open_ts, areas=areas, needs=needs, pins=pins,
                planned_ok=planned_ok, planned_why=planned_why, dep_changes=dep_changes, same_feature=same_feat,
                hub_wait=hub_wait, clashes=clashes, clash_marks=clash_marks, clashes_fixed=clashes_fixed,
            ))
    return active_here, candidates, stopped_waits


# ---------------------------------------------------------------- matching Changes to copies

def _fits_copy(ch: ChangeInfo, cp: CopyInfo) -> bool:
    if any(p != "workers" and p not in cp.names for p in ch.pins):
        return False
    return all(n in cp.labels for n in ch.needs)


def _fits_here(ch: ChangeInfo, live_names: set[str], live_labels: set[str]) -> bool:
    if any(p not in live_names for p in ch.pins):
        return False
    return all(n in live_labels for n in ch.needs)


def _can_lend(ch: ChangeInfo, cp: CopyInfo) -> bool:
    return ch.planned_ok and not ch.hub_wait and not ch.clashes and _fits_copy(ch, cp)


def _can_here(ch: ChangeInfo, live_names: set[str], live_labels: set[str]) -> bool:
    return not ch.dep_changes and not ch.same_feature and not ch.hub_wait and not ch.clashes_fixed and _fits_here(ch, live_names, live_labels)


def _max_match_count(changes: list[ChangeInfo], copies: list[CopyInfo]) -> int:
    """Maximum number of Changes that can be matched to distinct copies."""
    owner: dict[int, int] = {}

    def aug(ci: int, seen: set[int]) -> bool:
        ch = changes[ci]
        for pi, cp in enumerate(copies):
            if pi not in seen and _can_lend(ch, cp):
                seen.add(pi)
                if pi not in owner or aug(owner[pi], seen):
                    owner[pi] = ci
                    return True
        return False

    return sum(1 for ci in range(len(changes)) if aug(ci, set()))


def _assign(changes: list[ChangeInfo], copies: list[CopyInfo]) -> list[Assign]:
    """Assign the maximum number of Changes; among equal-size matchings, the strongest free copy gets the largest Change."""
    ordered_copies = sorted(copies, key=lambda c: c.rank, reverse=True)
    ordered_changes = sorted(changes, key=lambda ch: (-ch.size_key[0], -ch.size_key[1], ch.mark))
    target = _max_match_count(ordered_changes, ordered_copies)
    used_copies: set[str] = set()
    assigns: list[Assign] = []
    for idx, ch in enumerate(ordered_changes):
        if len(assigns) == target:
            break
        rest_changes = ordered_changes[idx + 1:]
        for cp in ordered_copies:
            if cp.name in used_copies or not _can_lend(ch, cp):
                continue
            rest_copies = [c for c in ordered_copies if c.name not in used_copies and c.name != cp.name]
            if len(assigns) + 1 + _max_match_count(rest_changes, rest_copies) == target:
                used_copies.add(cp.name)
                assigns.append(Assign(ch, cp, _assign_why(ch, cp, len(assigns) == 0)))
                break
    return assigns


def _assign_why(ch: ChangeInfo, cp: CopyInfo, first: bool) -> str:
    hw = f"{cp.cpus} CPUs{f', {cp.memory_gb} GB' if cp.memory_gb else ''}, {cp.free} of {cp.limit} Sessions free"
    if ch.pins:
        lead = f"pinned to {names(sorted(ch.pins))}"
    elif ch.needs:
        lead = f"needs {names(sorted(ch.needs))}"
    elif cp.free == 0:
        lead = "all Sessions busy now"
    else:
        lead = "strongest free copy" if first else "free copy"
    return f"{lead} ({hw})"


def _wait_why(ch: ChangeInfo, stay: ChangeInfo | None, active_here: list[str], assigns: list[Assign], copies: list[CopyInfo]) -> str:
    if ch.dep_changes:
        return f"waits for {names(ch.dep_changes)}"
    if ch.same_feature:
        return f"builds on the same Feature as {names(ch.same_feature)}"
    if ch.hub_wait:
        return ch.hub_wait
    if ch.clashes_fixed:
        return f"touches the same files as {names(ch.clashes_fixed)}"
    if ch.clash_marks:
        who = stay.mark if stay and stay.mark in ch.clash_marks else names(ch.clash_marks)
        return f"touches the same files as {who}"
    if (ch.needs or ch.pins) and not any(_fits_copy(ch, cp) for cp in copies):
        req = ", ".join(sorted(ch.needs | {f"machine {p}" for p in ch.pins}))
        return f"needs {req} (no free copy has it)"
    if stay:
        return f"no free Test copy left; waits for {stay.mark} here"
    if active_here:
        return f"no free Test copy left; waits for {active_here[0]} here"
    if assigns:
        return f"no free Test copy left; waits for {assigns[0].change.mark}"
    return "no free Test copy left"


def suggest(top) -> Plan:
    """Work out which Changes can be built at once and on which copy. Changes nothing."""
    rows = W.listed(top)
    if not rows:
        return Plan(one_line="No Test copies yet. Make one first: weave copies test --to COMPUTER")
    active_here, candidates, stopped_waits = _collect_changes(top)
    if not candidates and not stopped_waits:
        if active_here:
            verb = "is" if len(active_here) == 1 else "are"
            return Plan(active_here=active_here, one_line=f"No other planned Change is ready to lend ({names(active_here)} {verb} already under way here). Plan another first, or check `weave status`.")
        return Plan(one_line="No planned Change is ready to lend. Plan one first, or check `weave status`.")
    if len(candidates) == 1 and not active_here and not stopped_waits:
        c = candidates[0]
        return Plan(one_line=f"Only one Change ('{c.mark}') is ready; build it here with /weave-run, or lend it on its own: weave copies lend {c.mark} --to COPY")

    copies: list[CopyInfo] = []
    left_out: list[tuple[str, str]] = []
    for e in rows:
        if e.get("loan"):
            left_out.append((e["name"], f"already building '{e['loan']['mark']}'"))
        elif e.get("lost"):
            left_out.append((e["name"], "lost (was the Live copy)"))
        elif e.get("secrets") or e.get("history"):
            left_out.append((e["name"], "holds secrets"))
        elif not e.get("to"):
            left_out.append((e["name"], "no address to reach it"))
        else:
            try:
                info = probe(e)
            except (SpoolError, F.Far, OSError, EOFError):
                left_out.append((e["name"], "can't be reached"))
            else:
                copies.append(_copy_info(top, e, info))

    if not copies:
        return Plan(active_here=active_here, left_out=left_out, one_line="No Test copy is free to lend to. Make another: weave copies test --to COMPUTER")

    live_names, live_labels = _live_caps(top)
    stay: ChangeInfo | None = None
    stay_why = ""
    if not active_here:
        here_ok = [c for c in candidates if _can_here(c, live_names, live_labels)]
        if here_ok:
            def stay_score(c: ChangeInfo) -> tuple:
                rem = [x for x in candidates if x is not c]
                only_here = not any(_can_lend(c, cp) for cp in copies)
                return _max_match_count(rem, copies), only_here, c.size_key[0], c.size_key[1]

            best_score = max(stay_score(c) for c in here_ok)
            stay = sorted((c for c in here_ok if stay_score(c) == best_score), key=lambda c: c.mark)[0]
            only_here = not any(_can_lend(stay, cp) for cp in copies)
            t_txt = many(len(stay.tickets), "Ticket")
            if only_here and stay.clash_marks:
                stay_why = f"{t_txt}; shares files with {names(stay.clash_marks)}, so only this computer can build it now"
            elif only_here:
                stay_why = f"{t_txt}; only this computer can do it"
            else:
                stay_why = f"{t_txt}, largest"

    remaining = [c for c in candidates if c is not stay]
    assigns = _assign(remaining, copies)
    assigned_marks = {a.change.mark for a in assigns}
    waits = [Wait(c, _wait_why(c, stay, active_here, assigns, copies)) for c in remaining if c.mark not in assigned_marks]
    waits.extend(stopped_waits)
    return Plan(
        active_here=active_here, stay=stay, stay_why=stay_why, assigns=assigns, waits=waits,
        left_out=left_out, copies=copies, local_allowances=local_allowances(),
    )


# ---------------------------------------------------------------- formatting and command

def _format_allowances(raw: dict, now: float) -> str:
    if not raw:
        return "no plan limit read yet"
    parts = []
    for h in sorted(raw):
        entry = raw[h]
        wins = [AL.Window(minutes=int(w["minutes"]), used=round(100.0 - float(w["left"]), 1), resets=float(w.get("resets") or 0), scope=str(w.get("scope") or ""))
                for w in entry.get("windows") or []]
        if wins:
            chunks = []
            for w in sorted(wins, key=lambda x: x.minutes):
                left = 100.0 if (w.resets and w.resets <= now) else round(max(0.0, 100.0 - w.used), 1)
                chunks.append(f"{w.name} {left:g}% left" + (f" (resets {AL.clock(w.resets)})" if w.resets and w.resets > now else ""))
            parts.append(f"{h}: {', '.join(chunks)}")
        elif entry.get("refused"):
            parts.append(f"{h}: limit reached")
    return "; ".join(parts) if parts else "no plan limit read yet"


def render(plan: Plan, show_cmd: bool = True, now: float | None = None) -> str:
    """Short plain English summary of a suggested split."""
    if plan.one_line:
        lines = [plan.one_line]
        for name, why in plan.left_out:
            lines.append(f"  left out: {name} ({why})")
        return "\n".join(lines)

    now = time.time() if now is None else now
    lines: list[str] = []
    if plan.active_here:
        lines.append(f"Stays here (Live copy): {names(plan.active_here)} (already under way)")
    elif plan.stay:
        lines.append(f"Stays here (Live copy): {plan.stay.mark} ({plan.stay_why})")
    else:
        lines.append("Stays here (Live copy): nothing fits this computer right now")

    for a in plan.assigns:
        lines.append(f"Lend {a.change.mark} ({many(len(a.change.tickets), 'Ticket')}) -> {a.copy.name}: {a.why}")

    for w in plan.waits:
        lines.append(f"Waits: {w.change.mark} ({w.why})")

    if plan.left_out:
        lines.append("Left out: " + ", ".join(f"{name} ({why})" for name, why in plan.left_out))

    shown_copies = [a.copy for a in plan.assigns] or plan.copies
    lines.append("Plan limits (what is left of your subscription until it resets), last read:")
    if plan.local_allowances:
        lines.append(f"  here: {_format_allowances(plan.local_allowances, now)}")
    for cp in shown_copies:
        lines.append(f"  {cp.name}: {_format_allowances(cp.allowances, now)}")

    lines.append("Lending suits high plan limits or a larger API budget: several Sessions at once use up the limits of a plan faster.")
    if plan.assigns and show_cmd:
        lines.append("Nothing has changed. To lend them all: weave copies lend --suggest --yes")
    elif not plan.assigns:
        lines.append("Nothing can be lent right now.")
    return "\n".join(lines)


def command(top, a, api) -> None:
    if not a.yes:
        return say(render(suggest(top), show_cmd=True))
    with S.only_one(top):
        plan = suggest(top)
        if not plan.assigns:
            return say(render(plan, show_cmd=False))
        lent_ok, failed = 0, []
        for item in plan.assigns:
            la = argparse.Namespace(change=item.change.key, to=item.copy.name, idea=None, areas="", refresh="", secrets=False)
            try:
                lend.give(item.change.rec, la, api)
                lent_ok += 1
            except (SpoolError, F.Far, OSError, *api.error) as exc:
                msg = f"couldn't lend '{item.change.mark}' to {item.copy.name}: {exc}"
                say(msg)
                failed.append(msg)
        if not lent_ok and failed:
            raise SpoolError("none of the suggested Changes could be lent")
