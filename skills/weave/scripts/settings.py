"""Every setting of weave, with its value, default, meaning and how to change it (v0.34, docs/proposals/v0-34.md, section 5).

`SETTINGS` is the one list. A key with `read` is kept outside `config.toml`, or is read in its own way; every other key is the
dotted place in the project's `config.toml`. `every()` gives each with what it is now, and `change(key, value)` changes one.
A switch that has a command of its own is changed by calling that command, so that its guard decides, as before.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path
from typing import Callable, NamedTuple

import backup
import backup_far as BF
import copies
import creel
import guard as G
import helper
import hidden
import limits
import mail
import names as N
import phone
import pulls
import redact
import switch
import system
import textio as T
import unattended as U
import workspace

COMMON, ADVANCED = "common", "advanced"
ON, OFF = ("on", "true", "yes"), ("off", "false", "no")

ROWS = [("settings advanced", "", "every setting; `weave settings KEY VALUE` changes one", N.MORE, False),
        ("settings offline", "[FOLDER]", "keep every skill weave uses, for work without internet", N.MORE, False),
        ("settings backup", "[PLACE|off]", "back up what GitHub doesn't have; alone: how the backup stands", N.MORE, False),
        ("settings backup add", "FILE...", "a secret file goes into the backups from now on", N.MORE, True),
        ("settings backup remove", "FILE...", "that file no longer goes into them", N.MORE, False),
        ("copies restore", "PLACE [NUMBER] [FOLDER]", "the backups in a place; with a number, restore that one into a new folder", N.MORE, False)]


class Spec(NamedTuple):
    key: str
    topic: str
    default: object
    kind: object                    # "bool" | ("int", least) | ("choice", words) | "str" | ("list", words or None) | ...
    meaning: str
    level: str = ADVANCED
    read: Callable | None = None    # (api, loom) -> the value; loom is None outside a project
    words: tuple = ()               # the command that changes it, `{}` standing for the value
    how: str = ""                   # for one that `weave settings KEY VALUE` doesn't change


class Setting(NamedTuple):
    key: str
    topic: str
    value: object
    default: object
    meaning: str
    level: str
    how: str


# ---------------------------------------------------------------- what is kept outside config.toml

def _pair() -> dict:
    return mail.load(helper.pair_file()) if helper.pair_file().exists() else {}


def _work(api, loom):
    return ("off" if _pair().get("off") else "on") if helper.pair_file().exists() else "nobody"


def _lock(api, loom):
    try:
        return G.lock_state()
    except G.GuardError:
        return "unknown"


def _hidden(loom) -> dict:
    return (hidden.of(loom.root) if loom else None) or {}


def _merge(api, loom):
    if not loom:
        return False
    repos = loom.repos() if loom.ws and not loom.split else [workspace.hub(loom.root)]
    return all(pulls.allowed(r) for r in repos)


def _auto(api, loom):
    return bool(loom) and any(switch.one_folder(x, loom.root) for x in switch.mine().get("auto", []))


def _paid(harness: str) -> Spec:
    return Spec(f"paid.{harness}", "spending", False, "bool", f"Whether {harness} may cost money on this computer, beyond your subscription.",
                COMMON, lambda api, loom: G.allowed(harness), how=f"weave settings spending allow|forbid {harness}")


def _prefer(kind: str) -> Spec:
    return Spec(f"queue.prefer.{kind}", "apps", [], "agents", f"Which agent an autorun gives {kind} work to first.")


SHARED = ("run.concurrency", "machine.main.cap")      # limits that a group of repos has in its own file only (hubs.py)
TOKENS = ("choice", ("low", "high"))
LENS = ("choice", ("on", "off"))
PASS = ("choice", ("offer", "run"))

SETTINGS = [
    # spending: this computer
    Spec("lock", "spending", "off", None, "Whether Claude Code is kept from using a key, paid use or full access in any app.", COMMON, _lock,
         how="weave settings spending on|off"),
    _paid("claude-code"), _paid("codex"), _paid("antigravity"),
    # secrets
    Spec("secrets.hidden", "secrets", False, "bool", "Whether the secrets of this project are hidden from agents on this computer.", COMMON,
         lambda api, loom: bool(loom and hidden.on(loom.root)), how="weave settings secrets on|off"),
    Spec("secrets.names", "secrets", [], None, "The names of the files and variables that are hidden, never their values.", ADVANCED,
         lambda api, loom: [*_hidden(loom).get("files", []), *_hidden(loom).get("vars", [])], how="weave settings secrets on --also NAME"),
    Spec("secrets.tests", "secrets", [], None, "The test commands that may use the hidden secrets, outside the agents.", ADVANCED,
         lambda api, loom: _hidden(loom).get("commands", []), how="weave settings secrets tests"),
    Spec("run.env", "secrets", "inherit", ("choice", ("inherit", "minimal")), "Whether commands that weave runs see your whole shell environment or only the basics."),
    Spec("run.env_allow", "secrets", [], ("list", None), "Names of extra variables that commands see when the environment is minimal."),
    # limits
    Spec("sessions", "limits", "auto", "sessions", "How many Sessions run at once on this computer.", COMMON,
         lambda api, loom: limits.configured() or "auto", how="weave settings limits sessions NUMBER|auto"),
    Spec("run.concurrency", "limits", 3, ("int", 1), "How many Tickets of this project are built at once.", COMMON),
    Spec("queue.builds", "limits", 3, ("int", 1), "How many builds an autorun runs at once, over all repos.", COMMON),
    Spec("queue.reserve", "limits", 0, "reserve", "The percent of each plan limit that an autorun leaves for your own chats.", COMMON),
    Spec("queue.margin_hours", "limits", 3, "number", "How many hours early an autorun starts the work it saved for the end of the week."),
    Spec("queue.min_free_gb", "limits", 10, "number", "The free disk space in GB below which an autorun starts nothing new."),
    Spec("run.stale_minutes", "limits", 30, ("int", 1), "After how many minutes without a sign of life a claimed Ticket counts as given up."),
    Spec("run.session_timeout", "limits", 240, ("int", 1), "After how many minutes without a new note a Session counts as gone."),
    Spec("run.command_timeout", "limits", 900, ("int", 1), "How many seconds a check or set-up command may run."),
    # computers
    Spec("computers.names", "computers", [], None, "The other computers that weave may use for this project.", COMMON,
         lambda api, loom: [n for n in (loom.cfg.get("machine") or {}) if n != "main"] if loom else [], how="weave computers NAME --pair --through PLACE"),
    Spec("computer.work", "computers", "nobody", ("choice", ("on", "off")), "Whether this computer takes work from another one.", ADVANCED, _work,
         words=("computers", "this", "{}")),
    Spec("computer.app", "computers", "any", ("choice", ("t3", "orca", "herdr")), "The app that Sessions open in when this computer works for another one.",
         ADVANCED, lambda api, loom: _pair().get("app") or "any", words=("computers", "this", "--app", "{}")),
    Spec("machine.main.cap", "computers", 0, ("int", 1), "How many Sessions this project may run on the main computer, where 0 means no limit of its own."),
    Spec("machine.main.labels", "computers", [], ("list", None), "What the main computer is allowed to do, such as computer-use for work on its screen."),
    Spec("placement.implementer", "computers", "", "str", "Which computer builds: a computer's name, main or workers, where empty leaves it to weave."),
    Spec("machines.screenshots", "computers", 3, ("int", 0), "The most screenshots that a Ticket which works on a screen brings back."),
    Spec("copies.default", "computers", "", ("choice", ("test", "move")), "What /weave-move offers first: a Test copy or a move.", ADVANCED,
         lambda api, loom: switch.mine().get("default", ""), words=("copies", "default", "{}")),
    Spec("copies.auto", "computers", False, "bool", "Whether this project's Test copies are refreshed by themselves at each pause.", ADVANCED, _auto,
         words=("copies", "auto", "{}")),
    Spec("copies.main", "computers", "", ("choice", ("yes", "no")), "Whether this is the computer you mainly use.", ADVANCED,
         lambda api, loom: switch.mine().get("main", ""), words=("copies", "main", "{}")),
    Spec("copies.folders", "computers", [], None, "The folders that Test copies go into, for each computer.", ADVANCED,
         lambda api, loom: [f"{k}:{v}" for k, v in switch.mine().get("folders", {}).items()], how="weave copies folder COMPUTER:FOLDER"),
    # repos
    Spec("repos.names", "repos", [], None, "The repos in this group of repos.", COMMON,
         lambda api, loom: [r.name for r in loom.repos()[1:]] if loom and loom.ws else [], how="weave settings repos add NAME=FOLDER"),
    Spec("git.base", "repos", "main", "branch", "The branch that finished work goes into.", COMMON),
    Spec("git.worktree_dir", "repos", "", "str", "Where weave makes the separate folders it builds Tickets in."),
    Spec("worktree.setup", "repos", True, "bool", "Whether a new work folder is set up the way the repo says."),
    Spec("tasks.in_git", "repos", False, "bool", "Whether git may have the tasks that you and agents add.", ADVANCED,
         lambda api, loom: bool(loom) and creel.in_git(loom), words=("tasks", "in-git", "{}")),
    # merging
    Spec("base_merge", "merging", False, "bool", "Whether weave may merge finished Features into the main branch by itself.", COMMON, _merge,
         words=("settings", "merging", "{}")),
    # approvals
    Spec("autonomy", "approvals", "supervised", ("choice", ("supervised", "autonomous")), "Whether weave asks you to approve plans and changes of scope.", COMMON),
    Spec("gates.plan_approval", "approvals", True, "bool", "Whether you approve the Tickets before the first one is built.", COMMON),
    Spec("gates.scope_change", "approvals", True, "bool", "Whether you approve a change to what a Ticket may do, while it is built."),
    Spec("gates.human_review_high_risk", "approvals", True, "bool", "Whether work of high risk is waiting for your review before it counts as done.", COMMON),
    Spec("gates.breaking_review", "approvals", True, "bool", "Whether a reviewer also tries to break work of high risk."),
    Spec("gates.max_rework", "approvals", 2, ("int", 0), "How many times failed work goes back before weave asks you."),
    # detail
    Spec("token_mode", "detail", "low", TOKENS, "Whether weave saves your plan limit (low) or spends more of it for more detail (high).", COMMON),
    Spec("map.detail", "detail", "standard", ("choice", ("standard", "full")), "How detailed the Weave map is drawn."),
    Spec("unravel.default_level", "detail", "glance", ("choice", ("glance", "guide", "detail")), "How deep /unravel explains when you name no level."),
    Spec("unravel.confirm_above", "detail", 150000, ("int", 0), "The estimated size in tokens above which weave asks before it writes an explanation."),
    Spec("unravel.ai_patterns", "detail", [], "patterns", "Extra patterns that mark a commit as written with an AI."),
    Spec("lenses.cited_links", "detail", "on", LENS, "Whether the map may look for links that code alone can't find."),
    Spec("lenses.deployment", "detail", "on", LENS, "Whether the map may show where things run."),
    Spec("lenses.cited_links_pass", "detail", "offer", PASS, "Whether weave asks first or just runs the search for links that code can't find."),
    Spec("lenses.nodes_pass", "detail", "offer", PASS, "Whether weave asks first or just runs the search for where things run."),
    Spec("proof.enabled", "detail", True, "bool", "Whether weave can prove work by running the product."),
    Spec("proof.formal", "detail", "off", ("choice", ("off", "ask")), "Whether weave offers a formal check for work of high risk."),
    Spec("proof.propose", "detail", "offer", ("choice", ("offer", "size-m")), "Whether proofs are listed with their cost or proposed for every medium Ticket."),
    # apps: which agent and app
    Spec("run.home", "apps", "auto", "agent", "The agent that runs weave, where auto takes the one you opened."),
    Spec("run.prefer", "apps", [], "agents", "Which agent goes first when two fit a Ticket equally well."),
    Spec("run.hosts", "apps", ["t3", "orca", "herdr", "hermes"], ("list", ("t3", "orca", "herdr", "hermes")), "The apps that weave may open Sessions in."),
    Spec("run.tier", "apps", "auto", ("choice", ("auto", "native", "sequential", "manual")), "How the agent you use starts the others."),
    Spec("run.room", "apps", {}, "room", "The tokens of free room that a Ticket of each size needs."),
    Spec("orca.allowed", "apps", False, "bool", "Whether you agreed that weave sets up Orca.", ADVANCED,
         lambda api, loom: bool(loom and ((loom.cfg.get("host") or {}).get("orca") or {}).get("allowed"))),
    *(_prefer(k) for k in U.KINDS),
    # tests
    Spec("verify.suite", "tests", [], "commands", "The commands that run all tests of the project.", COMMON),
    Spec("verify.test_globs", "tests", ["**/*test*", "**/*spec*", "test/**", "tests/**", "__tests__/**"], ("list", None), "Which files count as tests."),
    Spec("verify.can_fail", "tests", True, "bool", "Whether new tests must fail without the new code."),
    Spec("verify.by_type", "tests", True, "bool", "Whether the kind of a Ticket decides how it is checked."),
    Spec("runtime.isolate", "tests", True, "bool", "Whether each work folder gets its own set of containers."),
    Spec("pipeline.decision", "tests", "ask", ("choice", ("ask", "planned", "later", "declined")), "What you said when weave offered to run the tests on GitHub."),
    # autorun
    Spec("queue.pull_requests", "autorun", True, "bool", "Whether an autorun opens one pull request for each Ticket."),
    Spec("queue.clean_test_data", "autorun", True, "bool", "Whether an autorun deletes the test data it made once a Ticket is merged."),
    # phone: this computer, since one bot serves all projects
    Spec("phone.short", "phone", False, "bool", "Whether a message to your phone gives only numbers, without the project's name and the Tickets' titles.", COMMON,
         lambda api, loom: phone.choices()["phone.short"]),
    Spec("phone.quiet", "phone", "22:00-07:00", "quiet", "The hours in which nothing is sent to your phone; what happens then is told after them.", COMMON,
         lambda api, loom: phone.choices()["phone.quiet"]),
    # pages
    Spec("dashboard.open", "pages", True, "bool", "Whether the dashboard opens in your browser by itself."),
    Spec("dashboard.check_seconds", "pages", 30, ("int", 1), "How many seconds an open dashboard waits between looks for news."),
    Spec("dashboard.reopen_hours", "pages", 12, ("int", 0), "For how many hours weave prints the dashboard's link instead of opening another tab."),
    # skills
    Spec("fibre.pack", "skills", "", "str", "A folder of skills that weave uses instead of fetching them."),
    Spec("fibre.offline", "skills", False, "bool", "Whether weave stays off the internet when it needs a skill."),
    # backup
    Spec("backup.place", "upkeep", "", "str", "Where what GitHub doesn't have is backed up, where empty means that nothing is.", COMMON,
         how="weave settings backup PLACE|off"),
    # upkeep
    Spec("hygiene.claim_days", "upkeep", 7, ("int", 0), "After how many days without a commit a claimed Ticket is called old."),
    Spec("hygiene.statuses", "upkeep", [], ("list", None), "Extra status words that are fine in this repo."),
    Spec("hygiene.off", "upkeep", [], ("list", ("duplicate-number", "map-gap", "unknown-status", "stale-claim", "dead-path")),
         "The free checks on your task files that are switched off."),
    Spec("areas.doc_lines", "upkeep", 300, ("int", 1), "How many lines a main README has before weave offers to split the project."),
    Spec("areas.doc_sections", "upkeep", 8, ("int", 1), "How many sections a main README has before weave offers to split the project."),
    Spec("areas.folder_files", "upkeep", 15, ("int", 1), "How many files a folder without an index has before weave offers one."),
    Spec("areas.area_decisions", "upkeep", 40, ("int", 1), "How many accepted Decisions one topic has before weave offers to split it."),
    Spec("areas.area_lines", "upkeep", 400, ("int", 1), "How many lines one topic's README has before weave offers to split it."),
]
BY_KEY = {s.key: s for s in SETTINGS}
TOPICS = list(dict.fromkeys(s.topic for s in SETTINGS))


# ---------------------------------------------------------------- where it all is

def _api(loom):
    """loom.py as it runs now: a second import of it would raise errors that the running one doesn't know."""
    if loom:
        return sys.modules[type(loom).__module__]
    main = sys.modules.get("__main__")
    return main if hasattr(main, "DEFAULT_CONFIG") else importlib.import_module("loom")


def _project(api):
    with contextlib.suppress(api.LoomError, OSError):
        loom = api.Loom()
        return loom if loom.warped else None
    return None


def _at(cfg: dict, key: str):
    for part in key.split("."):
        cfg = cfg.get(part) if isinstance(cfg, dict) else None
    return cfg


def _default(api, loom, s: Spec):
    path = tuple(s.key.split("."))
    if len(path) == 2 and path in api.MODE_DEFAULTS:
        return api.MODE_DEFAULTS[path][api.MODES.index(loom.token_mode if loom else "low")]
    if s.key == "git.worktree_dir" and loom:
        return f"../{loom.root.name}.weave"
    return s.default


def _home(loom, key: str):
    """The record whose config.toml this key belongs to: the group's for the autorun's rules and the shared limits."""
    return loom.top if key.startswith("queue.") or key in SHARED else loom


def _value(api, loom, s: Spec):
    if s.read:
        return s.read(api, loom)
    cfg = _home(loom, s.key).cfg if loom else {}
    got = _at(cfg, s.key)
    return _default(api, loom, s) if got is None else got


def _how(s: Spec) -> str:
    if s.key.startswith("queue."):
        return f"{_plain(s)} --yes"
    return _plain(s)


def _plain(s: Spec) -> str:
    if s.how:
        return s.how
    kind = s.kind
    takes = ("on|off" if kind == "bool" else "|".join(kind[1]) if isinstance(kind, tuple) and kind[0] == "choice"
             else "NUMBER" if isinstance(kind, tuple) and kind[0] == "int" or kind in ("number", "reserve")
             else "A,B" if isinstance(kind, tuple) or kind == "agents" else "HH:MM-HH:MM|off" if kind == "quiet" else "VALUE")
    return f"weave settings {s.key} {takes}"


def every(loom=None, topic: str = "") -> list[Setting]:
    """Each setting, or those of one topic, with what it is now. Outside a project, the project's ones show their defaults."""
    api = _api(loom)
    loom = loom or _project(api)
    return [Setting(s.key, s.topic, _value(api, loom, s), _default(api, loom, s), s.meaning, s.level, _how(s)) for s in SETTINGS if topic in ("", s.topic)]


# ---------------------------------------------------------------- showing

def _shown(v) -> str:
    if isinstance(v, bool):
        return "on" if v else "off"
    if v == "" or v == [] or v == {}:
        return "none"
    if isinstance(v, list):
        return ", ".join(map(str, v))
    return ", ".join(f"{k}={x}" for k, x in v.items()) if isinstance(v, dict) else str(v)


def _lines(s: Setting) -> list[str]:
    note = "(default)" if s.value == s.default else f"(default: {_shown(s.default)})"
    return [f"  {s.key} = {_shown(s.value)} {note}", f"      {s.meaning}", f"      change: {s.how}"]


def listing(some: list[Setting]) -> str:
    out = []
    for topic in dict.fromkeys(s.topic for s in some):
        out += ["", topic, *(x for s in some if s.topic == topic for x in _lines(s))]
    return "\n".join(out[1:])


def _clean(loom, text: str) -> str:
    """No value of a secret is ever shown, also when one stands in a setting."""
    if loom:
        return loom.clean(text)
    return redact.Redactor([(k, v) for k, v in os.environ.items() if k != "PWD" and redact.secret_name(k)]).clean(text)


def _state(api, loom, topic: str) -> None:
    """What the old command alone showed. It only looks."""
    old = {"spending": ["guard"], "limits": ["limits"], "secrets": ["selvage"], "apps": ["host"]}.get(topic)
    if topic == "computers" and loom:
        print()
        return api.show_computers(loom)
    if not old or not loom and topic in ("secrets", "apps"):
        return
    a = api.build_parser().parse_args(old)
    print()
    try:
        if topic == "spending":
            G.command(a, api.H.installed({}), api.H.KNOWN, api.treadle.run_here() or helper.unattended_here())
        elif topic == "limits":
            limits.command(a)
        else:
            api.COMMANDS[a.cmd](loom, a)
    except (api.LoomError, G.GuardError, hidden.HiddenError, api.H.HarnessError) as exc:
        print(_clean(loom, str(exc)))


# ---------------------------------------------------------------- changing

def _words(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


def _array(value: str) -> list | None:
    """A list written as TOML writes it, or None."""
    with contextlib.suppress(tomllib.TOMLDecodeError):
        got = tomllib.loads(f"x = {value}")["x"]
        if isinstance(got, list) and all(isinstance(x, str) for x in got):
            return got
    return None


def _checked(api, loom, s: Spec, value: str):
    """What the typed words stand for, or a Problem that says what is allowed. Nothing is written here."""
    kind, low = s.kind, value.strip().lower()

    def no(allowed: str):
        raise N.Problem(f"{s.key} takes {allowed}, not '{value}'. Nothing was changed")

    if kind == "bool":
        return True if low in ON else False if low in OFF else no("on or off")
    if kind == "str":
        return value
    if kind == "branch":
        return value.strip() or no("the name of a branch")
    if kind == "sessions":
        return "auto" if low == "auto" else int(low) if low.isdigit() and int(low) >= 1 else no("a whole number (1 or more) or auto")
    if kind in ("number", "reserve"):
        try:
            return U.check(s.key.partition(".")[2], value)
        except ValueError:
            no("a number from 0 to 100" if kind == "reserve" else "a number, 0 or more")
    if kind == "quiet":
        try:
            return phone.checked(s.key, value)
        except ValueError:
            no("hours such as 22:00-07:00, or off")
    if kind in ("agent", "agents"):
        known = list(dict.fromkeys([*api.H.KNOWN, *(loom.profiles if loom else ())]))
        if kind == "agent":
            return low if low in ("auto", *known) else no(", ".join(["auto", *known]))
        got = _array(value) if value.lstrip().startswith("[") else _words(value)
        if got is None or any(api.H.canon(x) not in known for x in got):
            no(f"a list of {', '.join(known)}")
        return got
    if kind == "room":
        pairs = [x.partition("=") for x in _words(value)]
        if not pairs or not all(k.strip().upper() in ("XS", "S", "M") and v.strip().isdigit() for k, _, v in pairs):
            no("sizes and numbers, such as XS=12000,S=40000")
        return {k.strip().upper(): int(v) for k, _, v in pairs}
    if kind == "commands":
        got = _array(value)
        return got if got is not None else [value] if value.strip() else []
    if kind == "patterns":
        got = _array(value)
        got = got if got is not None else [value] if value.strip() else []
        for x in got:
            try:
                re.compile(x)
            except re.error:
                no("regular expressions")
        return got
    if kind[0] == "int":
        return int(low) if re.fullmatch(r"\d+", low) and int(low) >= kind[1] else no(f"a whole number, {kind[1]} or more")
    if kind[0] == "choice":
        return low if low in kind[1] else no(" or ".join(kind[1]))
    got = _array(value) if value.lstrip().startswith("[") else _words(value)
    if got is None or kind[1] and any(x not in kind[1] for x in got):
        no(f"a list of {', '.join(kind[1])}" if kind[1] else "a list, such as A,B")
    return got


def _toml(v) -> str:
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_toml(x)}" for k, x in v.items()) + " }"
    return json.dumps(v, ensure_ascii=False)


def _value_end(lines: list[str], i: int) -> int:
    """The last line of the value that starts in line `i`: a list may go over several."""
    for j in range(i, len(lines)):
        with contextlib.suppress(tomllib.TOMLDecodeError):
            tomllib.loads("\n".join(lines[i:j + 1]))
            return j
    return i


def _comment(line_before: list[str], last: str) -> str:
    """The comment behind a value, with the blanks in front of it."""
    for m in re.finditer("#", last):
        with contextlib.suppress(tomllib.TOMLDecodeError):
            tomllib.loads("\n".join([*line_before, last[:m.start()]]))
            return last[len(last[:m.start()].rstrip()):]
    return ""


def edited(api, text: str, key: str, value) -> str:
    """The file with this one key set. Every comment and every other line stays; ValueError when that can't be done."""
    lines = text.split("\n")
    section, _, name = key.rpartition(".")
    heads = [i for i, l in enumerate(lines) if api.SECTION_RE.match(l)]
    start = next((i for i in heads if api.SECTION_RE.match(lines[i])["name"].strip() == section), None) if section else -1
    new = f"{name} = {_toml(value)}"
    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", f"[{section}]", new, ""]
    else:
        end = next((i for i in heads if i > start), len(lines))
        at = next((i for i in range(start + 1, end) if re.match(rf"\s*{re.escape(name)}\s*=", lines[i])), None)
        if at is None:
            after = max((i for i in range(start + 1, end) if lines[i].strip() and not lines[i].lstrip().startswith("#")), default=start)
            after = _value_end(lines, after) if after > start else after
            lines.insert(after + 1, new)
        else:
            last = _value_end(lines, at)
            if any("#" in x for x in lines[at:last]):
                raise ValueError("its list has comments of yours inside")
            indent = lines[at][:len(lines[at]) - len(lines[at].lstrip())]
            lines[at:last + 1] = [indent + new + _comment(lines[at:last], lines[last])]
    out = "\n".join(lines)
    want = tomllib.loads(text)
    here = want
    for part in section.split(".") if section else []:
        here = here.setdefault(part, {})
    here[name] = value
    if tomllib.loads(out) != want:
        raise ValueError("it is written there in another way")
    return out


def _may_write(api, loom) -> None:
    """loom's checks for a command that changes a project's record, which don't run by themselves for a module (names.py).
    The approvals and limits are in that file, so an agent that nobody watches, or in a worker's folder, is refused (guard.py)."""
    loom.require_role("orchestrator")
    if why := G.refuse_here():
        raise api.LoomError(why)
    a = api.build_parser().parse_args(["treadle", "--rule", "builds=1"])      # the old command that writes config.toml
    api.spool.refuse_in_test_copy(loom.top, a)
    api.lend.refuse(loom, a)
    api.spool.rejoin.refuse_if_half(loom.top, a)
    api.rehome.refuse_if_moving(loom, a)
    api.leads.guard(loom, a, api.area_now)


def _write(api, loom, key: str, value) -> None:
    _may_write(api, loom)
    p = loom.orch / "config.toml"
    with loom.lock():
        crlf = b"\r\n" in p.read_bytes()
        try:
            text = edited(api, T.read(p), key, value)
        except ValueError as exc:
            raise N.Problem(f"{key} can't be changed by weave, since {exc}. Change it in {p}. Nothing was changed") from None
        workspace.put(p, text.replace("\n", "\r\n") if crlf else text)
    loom.forget_config()


def _call(api, words: list[str]) -> None:
    """The command that has the guard today, under its new name."""
    if code := api.main(words):
        raise SystemExit(code)


def change(key: str, value: str, loom=None, more: tuple = ()) -> None:
    """Change one setting where it belongs. A wrong value is refused before anything is written."""
    api = _api(loom)
    loom = loom or _project(api)
    s = BY_KEY.get(key)
    if not s:
        raise N.Problem(f"there is no setting `{key}`; `weave settings advanced` lists them")
    if s.how and not s.key.startswith("paid.") and s.key not in ("lock", "secrets.hidden", "sessions"):
        raise N.Problem(f"{key} is changed with: {s.how}")
    if extra := [x for x in more if x != "--yes"]:
        raise N.Problem(f"{key} takes one value, so put quotes around one with spaces; also typed: {' '.join(extra)}. Nothing was changed")
    got = _checked(api, loom, s if s.kind else s._replace(kind=("choice", ("on", "off"))), value)
    word = ("on" if got else "off") if isinstance(got, bool) else str(got)
    if key == "lock":
        return _call(api, ["settings", "spending", word, *more])
    if key.startswith("paid."):
        return _call(api, ["settings", "spending", "allow" if got else "forbid", key[5:], *more])
    if key == "secrets.hidden":
        return _call(api, ["settings", "secrets", word, *more])
    if key == "sessions":
        return _call(api, ["settings", "limits", "sessions", word])
    if s.words:
        return _call(api, [*(x.format(word) for x in s.words), *more])
    if s.topic == "phone":
        if why := G.refuse_here():
            raise api.LoomError(why)
        phone.choose(key, got)
        return print(f"{key} = {_shown(got)}")
    if not loom:
        raise N.Problem(f"{key} belongs to a project; run this in one that weave is set up in. Nothing was changed")
    if key == "orca.allowed":
        if got:
            return _call(api, ["settings", "apps", "orca", "--allow"])
        _write(api, loom, "host.orca.allowed", got)
    elif key.startswith("queue."):
        typed_ = ",".join(got) if isinstance(got, list) else str(got)
        if U.active(loom.top):                                  # the run that goes on takes it from its record
            return _call(api, ["autorun", "rule", f"{key[6:]}={typed_}", *more])
        if "--yes" not in more:                                 # as `weave autorun rule`, which only shows it then
            print(_clean(loom, f"{key}: {_shown(_value(api, loom, s))} → {_shown(got)}\nNothing has changed. On the user's yes: "
                               f"weave settings {key} {api.system.quote(typed_)} --yes"))
            return
        _write(api, _home(loom, key), key, got)
    else:
        _write(api, _home(loom, key), key, got)
    print(_clean(loom, f"{key} = {_shown(got)}"))


# ---------------------------------------------------------------- the backup

def _backup_place(root: Path, typed: str) -> str:
    """The typed place as it is stored, or a Problem: a folder that is there, or `computer:folder` that answers."""
    if not BF._elsewhere(typed):
        typed = os.path.abspath(os.path.expanduser(typed))
        if system.inside(typed, root):
            raise N.Problem(f"{typed} is inside the project, so it would be lost with it. Choose another folder. Nothing was changed")
        if why := BF.cloud(typed):
            raise N.Problem(why)
    BF.listed(typed)
    return typed


def _names(names: list[str]) -> str:
    more = f", and {len(names) - 20} more" if len(names) > 20 else ""
    return ", ".join(backup._text(x) for x in names[:20]) + more


def _backup_shown(api, loom) -> str:
    import backup_restore as R
    import backup_when as W
    place = str(loom.c("backup", "place", "")).strip()
    if not place:
        return ("No place is chosen, so nothing is backed up. Choose a folder on another disk, or one on another computer:\n"
                "  weave settings backup FOLDER\n  weave settings backup COMPUTER:FOLDER")
    out, state = [f"Backups go to {backup._text(place)}"], W.state(loom)
    try:
        mine = api.treadle.my_backups(loom, place)
    except backup.BackupError as exc:
        out.append(f"That place can't be read now: {exc}")
        if state.get("checked_at"):
            out.append(f"The last backup was up to date {R._format_age(R._when(state['checked_at'])).removesuffix(' old')} ago.")
    else:
        if not mine:
            out.append("No backup yet. One is made at the next pause, at the end of an autorun, or while an autorun works.")
        else:
            newest = mine[0]
            age = R._format_age(R._when(newest.at))
            out.append(f"The last backup is {age}. There {'is 1 backup' if len(mine) == 1 else f'are {len(mine)} backups'} of this project.")
            if state.get("last_id") == newest.id and state.get("checked_at", "") > newest.at and R._format_age(R._when(state["checked_at"])) != age:
                out.append(f"It was still up to date {R._format_age(R._when(state['checked_at'])).removesuffix(' old')} ago.")
            if secret := [n for n, why in newest.left_out if why == backup.SECRET]:
                out.append(f"Secret files left out: {_names(secret)}\n  To take one along: weave settings backup add FILE")
            if newest.chosen:
                out.append(f"Secret files that you added: {_names(list(newest.chosen))}")
            if ignored := [n for n, why in newest.left_out if why == backup.IGNORED]:
                out.append(f"Left out, since git ignores them: {_names(ignored)}")
            if newest.missed:
                out.append(f"Left out, since they couldn't be read: {_names([n for n, _ in newest.missed])}")
            if not newest.private:
                out.append("Others can read the last backup: its disk keeps no permissions, or not for your account alone.")
            if newest.in_commits:
                out.append(f"These look like secrets and are in it, inside commits: {_names(list(newest.in_commits))}")
            if newest.uncertain:
                out.append(f"Changed all the time while it was made, so it may hold an older text of: {_names(list(newest.uncertain))}")
    if state.get("last_error"):
        out.append(f"The last try didn't finish: {state['last_error']}")
    return "\n".join(out)


def _backup(api, loom, rest: list[str]) -> None:
    if not loom:
        raise N.Problem("a backup is of a project; run this in one that weave is set up in. Nothing was changed")
    loom = loom.top
    if not rest:
        return print(_clean(loom, _backup_shown(api, loom)))
    place = str(loom.c("backup", "place", "")).strip()
    if rest[0] in ("add", "remove"):
        if len(rest) == 1:
            raise N.Problem(f"name the file: weave settings backup {rest[0]} FILE")
        if not place:
            raise N.Problem("no place is chosen yet: weave settings backup PLACE. Nothing was changed")
        if copies.test_copy(loom):
            raise N.Problem("a Test copy makes no backups. Nothing was changed")
        files = [os.path.abspath(os.path.expanduser(x)) for x in rest[1:]]
        made = BF.make(loom, place, **{rest[0]: files})
        api.treadle.remember_place(place)
        return print(_clean(loom, f"A new backup is made. Secret files that you added: {_names(list(made.chosen)) or 'none'}"))
    if len(rest) > 1:
        raise N.Problem("one place: put quotes around one with spaces. Nothing was changed")
    if rest[0] == "off":
        _write(api, loom, "backup.place", "")
        return print("Backups are off." + (f" Those that were made stay in {backup._text(place)}." if place else ""))
    new = _backup_place(loom.root, rest[0])
    _write(api, loom, "backup.place", new)
    print(_clean(loom, f"Backups go to {backup._text(new)}. One is made at each pause, at the end of an autorun, and at most once an hour "
                       "while an autorun works."))


# what runs on the other computer to send one backup folder here
_SEND = """import json, sys, tarfile
q = json.loads(sys.stdin.buffer.readline())
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as t:
    t.add(q["folder"], arcname="b")
"""


@contextlib.contextmanager
def _here(place: str, b: backup.Backup):
    """The folder of a backup on this computer. One that is on another computer is fetched first, and removed afterwards."""
    far = BF._elsewhere(place)
    if not far:
        yield b.folder
        return
    with tempfile.TemporaryDirectory(prefix="weave-backup-") as d, BF._reached(far[0], "the backup couldn't be fetched") as there:
        top = Path(d, b.folder.name)
        there.find()
        code = _SEND.encode()
        p = subprocess.Popen(there.argv(there.far("backup")), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            p.stdin.write(b"%d\n" % len(code) + code + json.dumps({"folder": b.folder.as_posix()}).encode() + b"\n")
            p.stdin.close()
            with tarfile.open(fileobj=p.stdout, mode="r|") as t:
                for m in t:                             # plain files only, and none that leads out of the folder
                    parts = m.name.split("/")[1:]
                    if not m.isfile() or not parts or any(x in ("", ".", "..") or "\\" in x or ":" in x for x in parts):
                        continue
                    to = top.joinpath(*parts)
                    to.parent.mkdir(parents=True, exist_ok=True)
                    with open(to, "wb") as out:
                        shutil.copyfileobj(t.extractfile(m), out)
        except (OSError, tarfile.TarError):
            p.kill()
            raise N.Problem(f"the backup couldn't be fetched from {far[0]}. Nothing was restored") from None
        finally:
            p.stdout.close()
            p.wait()
        yield top


def _restore(rest: list[str]) -> None:
    import backup_restore as R
    if not 1 <= len(rest) <= 3:
        raise N.Problem("write it as: weave copies restore PLACE [NUMBER] [FOLDER]")
    place = rest[0]
    found = BF.listed(place)
    if not found:
        raise N.Problem(f"there is no backup in {backup._text(place)}")
    if len(rest) == 1:
        for i, b in enumerate(found, 1):
            print(f"{i}. {backup._text(b.project)}, {R._format_age(R._when(b.at))} ({b.at[:16].replace('T', ' ')} UTC), id {b.id}")
        return print(f"Restore one into a new folder: weave copies restore {system.quote(place)} NUMBER [FOLDER]")
    pick = next((b for b in found if b.id == rest[1]), None)
    if not pick and rest[1].isdigit() and 1 <= int(rest[1]) <= len(found):
        pick = found[int(rest[1]) - 1]
    if not pick:
        raise N.Problem(f"there is no backup {rest[1]} there; `weave copies restore {system.quote(place)}` lists them. Nothing was written")
    name = re.sub(r"[^\w.-]+", "-", pick.project).strip("-.") or "project"
    dest = rest[2] if len(rest) > 2 else str(Path.cwd() / f"{name}-restored")
    with _here(place, pick) as folder:
        print(R.report(R.restore(folder, dest)))


# ---------------------------------------------------------------- the command

def takes(rest: list[str]) -> bool:
    """Whether these words after `weave settings` are for this module: a topic alone, or a setting."""
    return not rest or rest[0] in BY_KEY or rest[0] == "offline" or len(rest) == 1 and rest[0] in (*TOPICS, "advanced")


def offline(api, folder: str) -> None:
    dest = Path(folder) if folder else Path.home() / ".weave" / "skill-pack"
    api.fibre_pack(dest)
    print(f"To use these without internet: weave settings fibre.pack {dest}")


def command(loom, args: list[str]) -> None:
    api = _api(loom)
    loom = loom if loom and loom.warped else None
    rest = args[1:]
    if args[:2] == ["copies", "restore"] or rest[:1] == ["backup"]:
        try:
            return _restore(args[2:]) if args[0] == "copies" else _backup(api, loom, rest[1:])
        except backup.BackupError as exc:
            raise N.Problem(str(exc)) from None
    if rest[:1] == ["offline"]:
        return offline(api, rest[1] if len(rest) > 1 else "")
    if rest and rest[0] in BY_KEY and len(rest) > 1:
        return change(rest[0], rest[1], loom, tuple(rest[2:]))
    got = every(loom)
    one = rest[0] if rest else ""
    if one in BY_KEY:
        some, head = [s for s in got if s.key == one], ""
    elif one in TOPICS:
        some, head = [s for s in got if s.topic == one], ""
    elif one == "advanced":
        some, head = got, "Every setting. A topic alone shows its own: weave settings spending"
    else:
        some = [s for s in got if s.level == COMMON]
        head = "The common settings. All of them: weave settings advanced"
    out = [*([head, ""] if head else []), listing(some)]
    if not loom:
        out.append("\nNo project here, so its settings show their defaults.")
    print(_clean(loom, "\n".join(out)))
    if one in TOPICS:
        _state(api, loom, one)
