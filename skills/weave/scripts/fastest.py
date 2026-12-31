"""fastest: on which computer should this kind of work run now, and why? (v0.34, docs/proposals/v0-34.md, section 4)

  choose(loom, kind, needs, cmds, repo)   an `Answer`. `kind`: one of `learn.KINDS`; `needs`: the Ticket's `**Needs:**`;
                                          `cmds`: the commands it runs; `repo`: whose code a paired computer must have
  ranking()                               the user's order, the fastest first; [] when they gave none

It chooses among this computer, the paired ones and the Test copies of this project, and asks each at most once per answer,
only when it may get the work. Only `weave computers rank` changes the ranking. `~/.weave/fastest.json` keeps it, with the
measured order weave saw last for each kind of work, so that each change of that order is said once.
"""
from __future__ import annotations

import contextlib
import statistics
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import creel
import hidden
import learn
import limits
import machines as MA
import mail
import names
import outpost
import spool
import spool_far
import switch
import system

ROWS = [("computers rank", "[COMPUTER...]", "your computers, the fastest first; only you change it", 3, False)]
RUNS = 10              # of one kind of work on each of two computers, before weave compares their measured order
SOONER = 0.8           # waiting is worth it when it ends at least a fifth sooner
HERE = ("here", "this", MA.MAIN)
WORK = {"check": "a Ticket's checks", "full": "the full tests", "build": "a build", "setup": "setting up a worktree"}


@dataclass
class Answer:
    computer: str | None                # `machines.MAIN`: this one. None: no computer can do it
    why: str
    wait: bool = False                  # it is busy, and waiting for it is the quickest
    seconds: float | None = None        # how long the work takes there, when that was measured
    notes: list[str] = field(default_factory=list)     # to tell the user once


@dataclass
class _Computer:
    name: str
    os: str = ""                        # "windows", else ""
    labels: set[str] = field(default_factory=set)
    machine: MA.Machine | None = None   # a paired one
    copy: dict | None = None            # a Test copy


def say(name: str) -> str:
    return "this computer" if name == MA.MAIN else name


# ---------------------------------------------------------------- which computers there are

def _computers(loom) -> dict[str, _Computer]:
    """This computer, the paired ones, and the ones with a Test copy of this project. Nothing is asked."""
    cfg = loom.cfg if loom else {}
    table = MA.load(cfg)
    main = table.get(MA.MAIN) or MA.Machine(MA.MAIN)
    out = {MA.MAIN: _Computer(MA.MAIN, MA.WINDOWS if system.WINDOWS else "", main.labels)}
    for name, pair in outpost.paired().items():
        m = table.get(name) or MA.Machine(name, helper=True)
        m.helper = True
        said = {}
        with contextlib.suppress(mail.MailError, ValueError, KeyError, TypeError):
            said = mail.load(outpost.cache(mail.Keys(pair["code"]).pair) / "state.json")
        windows = m.windows or said.get("os") == MA.WINDOWS
        out[name] = _Computer(name, MA.WINDOWS if windows else "", m.labels, machine=m)
    for e in switch.listed(loom.top) if loom else []:
        if e.get("to") and e["to"] != spool.HERE and e.get("name") not in out:
            windows = str(e.get("system", "")).lower() == MA.WINDOWS
            out[e["name"]] = _Computer(e["name"], MA.WINDOWS if windows else "", copy=e)
    return out


def _can(c: _Computer, needs: list[str], secrets: bool, machines: bool) -> bool:
    if MA.WINDOWS in needs and c.os != MA.WINDOWS:
        return False
    if MA.LOOK in needs and c.name != MA.MAIN:
        return False
    if MA.SCREEN in needs and not (c.name == MA.MAIN and system.NAME == "mac" and (not machines or MA.SCREEN in c.labels)):
        return False
    if secrets and c.name != MA.MAIN and not (c.copy and c.copy.get("secrets")):
        return False
    return all(n in c.labels for n in needs if n not in (MA.WINDOWS, MA.LOOK, MA.SCREEN))


def _needed(needs: list[str], secrets: bool) -> str:
    words = {MA.WINDOWS: "Windows", MA.SCREEN: "a screen to control", MA.LOOK: "your eyes"}
    out = [words.get(n, n) for n in needs] + (["secrets"] if secrets else [])
    return " and ".join(out)


# ---------------------------------------------------------------- is it free

class _Once(outpost.Outpost):
    """A paired computer that is asked once, however long it takes to answer: all it is judged by comes from that one answer."""
    said: dict | None = None

    def state(self, fresh: bool = False) -> dict:
        if self.said is None:
            self.said = super().state(fresh)
        return self.said


def _ask(loom, c: _Computer, kind: str, repo) -> tuple[str, str, float | None]:
    """("", "", None) when it is free; else ("off" or "busy", why, for how many seconds it has been at it, when known)."""
    if c.name == MA.MAIN:
        if (why := limits.full(str(loom.top.root), loom.sessions_here())):
            return "busy", why, None
        if kind == "full":
            with limits.suite_turn(wait=False, what="a look") as free:
                if not free:
                    at = None
                    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
                        at = max(0.0, time.time() - mail.load(limits.lock_dir() / "suite.json")["at"])
                    return "busy", "it runs a full test run", at
        return "", "", None
    if c.machine:
        post = _Once(loom, c.machine)
        try:
            if why := post.down() or (post.cant(repo) if repo else ""):
                return "off", why, None
            state = post.state()
            jobs = [j for j in (state.get("jobs") or {}).values() if j.get("state") != "stopped"]
            if state.get("busy") or len(jobs) >= post.sessions():
                return "busy", state.get("busy") or "it has as many Sessions as it takes", None
        except (mail.MailError, MA.MachineError, OSError) as exc:
            return "off", str(exc), None
        return "", "", None
    try:
        with contextlib.closing(spool.connect(c.copy["to"], batch=True)) as ssh:
            ssh.find()
    except (spool.SpoolError, spool_far.Far, OSError, subprocess.SubprocessError) as exc:
        return "off", str(exc), None
    return "", "", None


# ---------------------------------------------------------------- the ranking, and what was measured

def _file() -> Path:
    return Path.home() / ".weave" / "fastest.json"


def _kept() -> dict:
    try:
        return mail.load(_file())
    except (OSError, ValueError):
        return {}


@contextlib.contextmanager
def _changing():
    """What is kept, read, changed and written while no other process does the same. OSError when it can't be."""
    _file().parent.mkdir(parents=True, exist_ok=True)
    with open(_file().with_suffix(".lock"), "a+", encoding="utf-8") as fh:
        system.lock(fh)
        try:
            kept = mail.load(_file())
        except ValueError:                  # it can't be read as JSON, so nothing in it is lost
            kept = {}
        yield kept
        mail.save(_file(), kept)


def ranking() -> list[str]:
    return [x for x in _kept().get("order", []) if isinstance(x, str)]


def _median(times: dict, name: str, kind: str) -> float | None:
    got = times.get(name, {}).get(kind)
    return statistics.median(got) if got else None


def _other_order(kind: str, times: dict) -> list[str]:
    """What to tell the user when the measured order of their ranked computers is not their order; once per change of it."""
    kept = _kept()
    order = kept.get("order", [])
    ranked = [n for n in order if len(times.get(n, {}).get(kind, [])) >= RUNS]
    if len(ranked) < 2:
        return []
    measured = sorted(ranked, key=lambda n: _median(times, n, kind))       # a tie stays as the user has it
    if measured == kept.get("said", {}).get(kind):
        return []
    with contextlib.suppress(OSError), _changing() as now:      # a note that can't be written never stops the work
        now.setdefault("said", {})[kind] = measured
    if measured == ranked:
        return []
    take = iter(measured)
    new = [next(take) if n in ranked else n for n in order]
    return [f"Measured for {WORK[kind]}, your computers are in another order: {', '.join(map(say, measured))} (your ranking: "
            f"{', '.join(map(say, ranked))}). The ranking stays as it is. To change it: weave computers rank "
            + " ".join("here" if n == MA.MAIN else n for n in new)]


# ---------------------------------------------------------------- the answer

def choose(loom, kind: str, needs: list[str] = (), cmds: list[str] = (), repo=None) -> Answer:
    """The computer that should run this work now."""
    if kind not in learn.KINDS:
        raise ValueError(f"kind must be one of {', '.join(learn.KINDS)}, not {kind!r}")
    needs = list(needs)
    approved = (hidden.of(loom.top.root) or {}).get("commands", [])        # also while the switch is off: they need the secrets still
    secrets = any(c in approved for c in cmds)             # only this computer and a copy that holds them have the secrets
    every = _computers(loom)
    machines = bool(MA.load(loom.cfg))
    able = {n: c for n, c in every.items() if _can(c, needs, secrets, machines)}
    times = learn.times()
    notes = _other_order(kind, times)
    needed = f"the work needs {what}; " if (what := _needed(needs, secrets)) else ""
    if not able:
        return Answer(None, f"the work needs {what}, and no computer weave may use has that", notes=notes)

    took = {n: _median(times, n, kind) for n in able}
    order = ranking()
    ranked = [n for n in order if n in able]
    if not ranked and not any(t is not None for t in took.values()):
        name = MA.MAIN if MA.MAIN in able else next(iter(able))
        return Answer(name, f"{needed}{say(name)}, as nothing is known yet about how fast your computers are", notes=notes)
    rest = sorted((n for n in able if n not in ranked), key=lambda n: (took[n] is None, took[n] or 0, n != MA.MAIN))

    def copy_time(n: str) -> float:        # the code is here already; elsewhere, what setting up a worktree took there
        return 0.0 if n == MA.MAIN or kind == "setup" else _median(times, n, "setup") or 0.0

    def reason(n: str) -> str:
        if n in ranked:
            return "the first in your ranking" if order and n == order[0] else "the next in your ranking"
        if took[n] is not None:
            return "measured the fastest of those that can take it"
        return "nothing is known yet about how fast it is"

    busy: list[tuple[str, float | None]] = []      # (name, the seconds until it would be done with this work)
    passed: list[str] = []
    for name in [*ranked, *rest]:
        state, why, at_it = _ask(loom, able[name], kind, repo)
        if state == "off":
            passed.append(why if why.startswith(name) else f"{say(name)} is off: {why}")
            continue
        if state == "busy":
            left = None
            if took[name] is not None:        # unknown since when: as if it had just started
                left = max(0.0, took[name] - (at_it or 0.0)) + copy_time(name) + took[name]
            busy.append((name, left))
            passed.append(f"{say(name)} is busy ({why})")
            continue
        there = None if took[name] is None else copy_time(name) + took[name]
        if there is not None and (soon := [(left, n) for n, left in busy if left is not None and left <= SOONER * there]):
            left, first = min(soon)
            return Answer(first, f"{needed}{say(first)} is busy, and waiting for it ends at least a fifth sooner than {say(name)} would",
                          wait=True, seconds=took[first], notes=notes)
        return Answer(name, needed + "".join(f"{x}; " for x in passed) + f"{say(name)}: {reason(name)}", seconds=took[name], notes=notes)

    if busy:
        name = min(busy, key=lambda x: float("inf") if x[1] is None else x[1])[0]
        return Answer(name, needed + "".join(f"{x}; " for x in passed) + f"no other one is free, so wait for {say(name)}",
                      wait=True, seconds=took[name], notes=notes)
    return Answer(None, needed + "; ".join(passed), notes=notes)


# ---------------------------------------------------------------- weave computers rank

def command(loom, words: list[str]) -> None:
    given = words[2:]
    every, order = _computers(loom), ranking()
    if not given:
        if not order:
            return print("You haven't ranked your computers. The fastest first: weave computers rank NAME NAME …\n"
                         f"The names: {', '.join('here' if n == MA.MAIN else n for n in every)}")
        return print("Your computers, the fastest first:\n" + "\n".join(f"  {i}. {say(n)}" for i, n in enumerate(order, 1)))
    if not creel.is_person():
        raise names.Problem("only the user ranks the computers, in a terminal of their own, and nothing was changed: weave computers rank")
    new = [MA.MAIN if x in HERE else x for x in given]
    if unknown := [x for x in new if x not in every and x not in order]:
        raise names.Problem(f"weave knows no computer called {', '.join(unknown)}. It knows: "
                            f"{', '.join('here' if n == MA.MAIN else n for n in every)}. Nothing was changed")
    if len(set(new)) < len(new):
        raise names.Problem("a computer is named twice, and nothing was changed")
    with _changing() as kept:
        kept["order"] = new
    print("Saved. The fastest first: " + ", ".join(map(say, new)) + ". weave uses this order until you change it.")
