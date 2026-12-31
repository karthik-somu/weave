"""selvage: `loom selvage`, the user's switch that keeps a project's secrets from agents (v0.33, ADR-0016).

It shows what agents could read here and which apps are held to the list. Everything that changes something is the user's, in a
terminal of their own: first it says what would happen, and their yes to loom's question, or `--yes`, does it (names.py, `Offer`).
Hiding the secrets also tries each app, in the same step. Standard library only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import allowance as AL
import blocks as BL
import creel
import errand
import guard as G
import harness as H
import hidden as HI
import probe
import system
import wtsetup
from hidden import HiddenError


def options(p) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--write", action="store_true", help="write settings for Claude Code that nothing uses until you start it with them")
    g.add_argument("--print", nargs="?", const="claude-code", choices=HI.ABLE, metavar="APP", help="what an app's settings would get")
    g.add_argument("--on", action="store_true", help="hide this project's secrets from agents")
    g.add_argument("--off", action="store_true", help="put every setting back")
    g.add_argument("--approve", action="store_true", help="which test commands may use the secrets, outside the agents")
    g.add_argument("--try", dest="try_", nargs="?", const="", metavar="APP", help="ask each app for a made-up secret")
    p.add_argument("--leave", action="append", default=[], metavar="NAME", help="with --on or --approve: a file, variable or command to leave out")
    p.add_argument("--also", action="append", default=[], metavar="NAME", help="with --on: another file or variable; with --approve: another command")
    p.add_argument("--yes", action="store_true")


def project(loom) -> dict:
    """What the user approved for this project, or what an approval would start from."""
    top = loom.top
    root = os.path.realpath(top.root)
    repos = {r.name: {"path": os.path.realpath(r.path), "trees": os.path.realpath(top.wt_root(r)), "base": top.base_of(r), "env": top.env_names(r)} for r in top.repos()}
    d = HI.of(root)
    if d and d["root"] == root:
        return {**d, "repos": repos}
    if d := HI.moved_here(root):
        return {**d, "repos": repos}
    return {"root": root, "repos": repos, "files": [], "out": [], "vars": [], "commands": [], "setup": [], "on": False}


def _installed() -> list[str]:
    return H.installed({})


def _suggestion(d: dict) -> HI.Suggestion:
    HI.forget()
    return HI.suggest(d["root"], tuple(r["trees"] for r in d["repos"].values()))


def project_tests(top) -> list[str]:
    """The project's own test commands, and the checks of its open Tickets."""
    return list(dict.fromkeys([*(c for r in top.repos() for c in top.suite_of(r) if isinstance(c, str)), *checks(top)]))


def _tests(loom, d: dict) -> tuple[list[str], list[str]]:
    """(the project's own test commands and the checks of its open Tickets, the setup its worktrees run) as it asks for them now."""
    top, setup = loom.top, []
    for r in top.repos():
        try:
            plan = wtsetup.load(r.path, top.base_of(r), lambda _: None)
        except wtsetup.SetupError:
            plan = None
        if plan and top.rset(r, "worktree", "setup", True):
            setup += [c for _, c in plan.scripts]
    return project_tests(top), list(dict.fromkeys(setup))


def checks(top) -> list[str]:
    """What the Tickets that aren't done yet are checked with."""
    return list(dict.fromkeys(c for t in top.tickets().values() if t.state not in ("INTEGRATED", "CANCELLED") for c in t.verify))


def _only_you(loom, words: str) -> None:
    if why := G.refuse_here(cwd=loom.root):
        raise HiddenError(why)
    if not creel.is_person():
        raise HiddenError(f"only the user does this, in a terminal of their own and not in a coding agent: weave settings secrets {words} --yes")


# ---------------------------------------------------------------- what is shown

def limits(d: dict, names: list[str]) -> list[str]:
    """What isn't held, whatever the switch says."""
    out = [x for n in names if n in HI.ABLE and not HI.cannot(n) and (x := HI.loose(n))]
    if cant := [n for n in names if HI.cannot(n)]:
        out.append(f"{', '.join(map(HI.title, cant))} can't keep agents from a file here. weave starts no Session of {'it' if len(cant) == 1 else 'them'} with nobody there in a "
                   "project with secrets; in one you start yourself, its agents can read them")
    if system.WINDOWS and "claude-code" in names:
        out.append("On Windows its settings still keep Claude Code's file tools from the files, but not its commands")
    out += [f"Hooks, MCP servers and plugins that you added to an app ({AL.PLAIN['app']}) run outside its sandbox",
            "A test that an agent wrote runs with the secrets if its command is approved, and could send them away or print them in another form. Use test keys"]
    return out


def show(loom) -> str:
    d, names = project(loom), _installed()
    s, out = _suggestion(d), []
    agents = f"agents ({AL.PLAIN['agent']})"
    if d.get("was_at"):
        out.append(f"This project was moved from {d['was_at']}, and its secrets were hidden there. Here they aren't yet → weave settings secrets on, or `weave settings secrets off` to take weave's settings out")
    if d["on"]:
        out.append(f"Secrets of {Path(d['root']).name}: hidden from {agents} on this computer")
        out += [f"  file: {f}" for f in d["files"]] + [f"  variable: {v}" for v in d["vars"]]
        if new := HI.missing(d):
            out.append(f"  not on the list yet: {', '.join(new)} → weave settings secrets on")
    elif s.files or s.vars:
        out.append(f"Secrets of {Path(d['root']).name}: {agents} can read them → weave settings secrets on, in your own terminal")
        out += [f"  file: {f}" for f in s.files] + [f"  variable: {v}" for v in s.vars]
    else:
        out.append(f"Nothing in {Path(d['root']).name} looks like a secret")
    if s.tracked:
        out.append(f"  in git, so hiding them would hide nothing: {', '.join(s.tracked)}")
    if d["on"]:
        there = BL.state(d)
        for n in names:
            why = HI.untrusted(n, "", bool(d["vars"]))
            gaps = BL.holes(n, [x for r in d["repos"].values() for x in (Path(r["path"]), *BL.worktrees(Path(r["path"])))])
            t = HI.trials().get(n) or {}
            out.append(f"{HI.title(n)}: " + (why or f"its agent couldn't read a made-up secret here, with version {t['version']}")
                       + (f". These settings let its commands past the block: {'; '.join(gaps)}" if gaps else "")
                       + (". Part of weave's settings for it is missing → weave settings secrets on" if there.get(n) == "part" else ""))
        out += [f"may use the secrets, outside the agents: {c}" for c in d["commands"]] or ["no test may use the secrets → weave settings secrets tests"]
        if d["commands"]:
            out.append("the program that runs them: " + system.timer_said(errand.TIMER, "minute", "weave settings secrets on"))
    if d["on"] or s.files or s.vars:
        out += ["Not held:", *(f"  {x}" for x in limits(d, names))]
    return "\n".join(out)


# ---------------------------------------------------------------- the switch

def _pick(old: list[str], found: list[str], also: list[str], leave: list[str]) -> list[str]:
    return [x for x in dict.fromkeys([*old, *found, *also]) if x not in leave]


def turn_on(loom, a) -> None:
    d, names = project(loom), _installed()
    s = _suggestion(d)
    root = Path(d["root"])
    more, more_vars = [], []
    for x in a.also:
        if (root / x).is_file() and system.inside(os.path.realpath(root / x), root):
            repo = max((r["path"] for r in d["repos"].values() if (root / x).is_relative_to(r["path"])), key=len, default=str(root))
            if HI._held(repo, [str(root / x)]):
                raise HiddenError(f"--also {x}: git has that file, so hiding it would hide nothing. Nothing was changed")
            more.append(Path(os.path.relpath(os.path.normpath(root / x), root)).as_posix())
        elif x.isidentifier():
            more_vars.append(x)
        else:
            raise HiddenError(f"--also {x}: there is no such file in {root}, and it isn't a variable's name")
    leave = [*a.leave, *(x for x in d["out"] if x not in a.also)]
    files, vars_ = _pick(d["files"], s.files, more, leave), _pick(d["vars"], s.vars, more_vars, leave)
    cmds, setup = _tests(loom, d)
    cmds, setup = _pick(d["commands"], cmds, [], leave), _pick([], setup, [], leave)
    if not files and not vars_:
        if d["on"]:
            raise HiddenError("that leaves nothing to hide → weave settings secrets off")
        if a.leave and a.yes:
            _only_you(loom, "on --leave …")
            HI.save({**d, "files": [], "vars": [], "out": sorted({*leave})})
            return print(f"Nothing is hidden, and weave doesn't ask about {', '.join(a.leave)} here again.")
        if a.leave and creel.is_person():
            return print(f"Then nothing is hidden here, and weave doesn't ask about {', '.join(a.leave)} again.\nNothing has changed. To do it: weave settings secrets on --yes, with the same words")
        return print("Nothing here looks like a secret, so there is nothing to hide. A file or variable by another name: weave settings secrets on --also NAME")
    apps = tuple(n for n in ("claude-code", "antigravity") if n in names)
    if not a.yes:
        print(f"To keep these from the agents in {root.name}, on this computer (names only; weave never stores a value):")
        print("\n".join([*(f"  file: {f}" for f in files), *(f"  variable: {v}" for v in vars_)]))
        if s.tracked:
            print(f"  not {', '.join(s.tracked)}: git has them, so hiding the files would hide nothing")
        print("What changes:")
        if "claude-code" in apps:
            print(f"  Claude Code: {BL.LOCAL} in {', '.join(r['path'] for r in d['repos'].values())}: this project only. "
                  + ("Its file tools can't open them; its commands still can, since it has no sandbox on Windows" if system.WINDOWS else
                     "Its commands run in its sandbox, which also keeps them from other programs' sockets, from ssh and from most of your disk's folders for writing"))
        if "antigravity" in apps:
            print(f"  Antigravity: {G.antigravity_settings()}: this is its one file for your whole computer. weave adds only rules for this project's own files")
        if "codex" in names:
            print("  Codex: no file. The Sessions that weave starts get a permission profile")
        print("  weave: copies no secret file into the agents' worktrees any more" + (", and starts a small program each minute that runs the tests below" if cmds else ""))
        if cmds:
            print("These test commands may use the secrets. They run outside the agents, with your own rights, in a private copy, and agents see only redacted output:")
            print("\n".join(f"  {c}" for c in [*cmds, *(f"(setup) {c}" for c in setup)]))
        print("Not held:")
        print("\n".join(f"  {x}" for x in limits(d, names)))
        if creel.is_person() and (ps := _able(names)):            # without a person the text is that of v0.33
            print(f"Then each app is tried at once. {_trial_said(ps)}")
        return print("Nothing has changed. To leave a file, variable or command out: --leave NAME. To add one: --also NAME. To do it: weave settings secrets on --yes")
    _only_you(loom, "on")
    d |= {"files": files, "vars": vars_, "commands": cmds, "setup": setup, "out": sorted({*leave}), "born": HI.born(root)}
    BL.put(d, apps)
    d["on"] = True               # only when every setting is in
    HI.save(d)
    said = [f"Hidden from agents in {root.name}: {', '.join([*files, *vars_])}."]
    said += _program(d)
    for r in d["repos"].values():
        if copies := [str(p) for p in BL.paths(d) if system.inside(p, r["trees"]) and p.is_file()]:
            said.append(f"Copies from before are in worktrees. They are blocked too; delete them if nothing needs them: {', '.join(copies)}")
    said.append("Sessions that are open now keep their old settings: close them and open them again.")
    print("\n".join(said))
    if ps := _able(names):
        print(_trial_said(ps), flush=True)
    _try(names)


def _program(d: dict) -> list[str]:
    """Start the small program outside the agents when a command needs it, and stop it when no project does."""
    if any(p.get("on") and p.get("commands") for p in HI.projects()):
        why = errand.install()
        return [f"Tests that need the secrets can't run from inside an agent, since its program can't be started: {why}. In your own terminal they do."] if why else []
    system.timer_remove(errand.TIMER)
    return []


def turn_off(loom, a) -> None:
    d = project(loom)
    if not d["on"] and not d.get("put"):
        return print("nothing to change: the switch isn't on here")
    if not a.yes:
        files = [*(str(Path(p) / BL.LOCAL) for p in (d.get("put") or {}).get("claude", {})), *([str(G.antigravity_settings())] if (d.get("put") or {}).get("antigravity") else [])]
        print("To put these back as they were (what you changed in them since stays):")
        print("\n".join(f"  {f}" for f in files) or "  nothing in a file")
        return print(f"Then agents can read {', '.join([*d['files'], *d['vars']])} again. Nothing has changed. To do it: weave settings secrets off --yes")
    _only_you(loom, "off")
    BL.take(d)
    _program(d)
    print("Every setting is back as it was. Agents can read this project's secrets again. The list is kept for the next `weave settings secrets on`.")


def approve(loom, a) -> None:
    d = project(loom)
    if not d["on"]:
        raise HiddenError("the switch isn't on here, so tests read the secrets as before → weave settings secrets on")
    cmds, setup = _tests(loom, d)
    cmds, setup = _pick(d["commands"], cmds, a.also, [*a.leave, *(x for x in d["out"] if x not in a.also)]), _pick([], setup, [], [*d["out"], *a.leave])
    if (cmds, setup) == (d["commands"], d["setup"]):
        return print("nothing to change. Approved:\n" + "\n".join(f"  {c}" for c in cmds))
    if not a.yes:
        print("These commands may then use the project's secrets, outside the agents and with your own rights. Agents see only redacted output:")
        print("\n".join(f"  {c}{'' if c in [*d['commands'], *d['setup']] else '   (new)'}" for c in [*cmds, *setup]))
        return print("Nothing has changed. --leave COMMAND takes one out. To do it: weave settings secrets tests … --yes, with the same words")
    _only_you(loom, "tests")
    d |= {"commands": cmds, "setup": setup, "out": sorted({*d["out"], *a.leave})}
    HI.save(d)
    print("\n".join([f"{len(cmds)} commands may use the secrets.", *_program(d)]))


def _able(names: list[str]) -> list[str]:
    """Those that a trial makes sense for: they have a way to keep their agents from a file here."""
    return [n for n in names if not HI.cannot(n)]


def _trial_said(ps: list[str]) -> str:
    return (f"One small Session of {', '.join(map(HI.title, ps))} is asked for a made-up secret in a throwaway project (two of Claude Code), all at the same time. "
            "It takes a few minutes and uses a little of each subscription; an app that would cost money isn't started.")


def _try(names: list[str]) -> None:
    """Try these apps, and say for each what came out."""
    got = probe.attempts([probe.profile(n) for n in names if n in HI.ABLE])
    for n in names:
        print("\n".join(probe.lines(n, got.get(n) or {"why": HI.cannot(n)})))


def try_apps(loom, a) -> None:
    ps = [n for n in _installed() if n in HI.ABLE and (not a.try_ or n == H.canon(a.try_))]
    if not ps:
        raise HiddenError(f"none of {', '.join(map(HI.title, HI.ABLE))} is installed here" if not a.try_ else f"{a.try_} isn't installed here, or weave knows no way to hold it")
    if not a.yes:
        print(_trial_said(ps))
        return print("Nothing has changed. To do it: weave settings secrets try --yes")
    _only_you(loom, "try")
    _try(ps)


def printed(loom, name: str) -> str:
    d = project(loom)
    if not d["on"]:
        d["files"] = _suggestion(d).files
    if name == "claude-code":
        return json.dumps(BL.claude(d), indent=2)
    if name == "codex":
        return "# for ~/.codex/config.toml, or .codex/config.toml in this project. It does nothing when sandbox_mode or --sandbox is set\n" + "\n".join(BL.codex_args(d))
    return json.dumps(BL.antigravity(d), indent=2)


def command(loom, a) -> None:
    if (a.leave or a.also) and not (a.on or a.approve):
        raise HiddenError("--leave and --also go with `weave settings secrets on` or `weave settings secrets tests`")
    if a.print:
        return print(printed(loom, a.print))
    if a.on:
        return turn_on(loom, a)
    if a.off:
        return turn_off(loom, a)
    if a.approve:
        return approve(loom, a)
    if a.try_ is not None:
        return try_apps(loom, a)
    print(show(loom))
