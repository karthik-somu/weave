"""Harness profiles, routing and Hosts (ADR-0018). Standard library only; loom imports this.

A Harness profile is one `[harness.<name>]` table in config.toml. loom picks a Harness per dispatch by a
fixed rule (no model) and reaches it natively, through a running Host (T3 Code, Orca, herdr), over ACP,
or by a brief the user pastes. Launch commands for outside tools live here, as data, not adapters.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import blocks
import guard
import hidden
import system
import textio as T

TIERS = ("deep", "standard", "fast")
ROOM = {"XS": 12_000, "S": 40_000, "M": 100_000}   # tokens of free room each Size needs (editable: [run] room)
XS_MAX_OWNS = 2

# What weave knows about each Harness. Every value is a default a profile may override.
#   bin: the CLI that shows it is installed · env: variables it sets in its own shell (Home detection)
#   native: has its own sub-agents · acp: ACP launch commands from the ACP registry, first installed wins
#   model_flag: how its CLI takes a model (ACP launch when the agent offers no model option; herdr)
#   overhead: its own system prompt and tools, in tokens (a guess you should correct)
#   current: variables naming the model its Session runs on now, joined with "/" (used when no models are listed)
#   one_model: sub-agents can't take a per-call model (Hermes: its delegation config decides)
KNOWN: dict[str, dict] = {
    "claude-code": {"bin": "claude", "env": ["CLAUDECODE"], "native": True, "acp": ["claude-agent-acp"],
                    "model_flag": "--model", "overhead": 20_000,
                    "models": {"deep": "opus", "standard": "sonnet", "fast": "haiku"}},
    "codex": {"bin": "codex", "env": ["CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_SANDBOX"], "native": True,
              "acp": ["codex-acp"], "model_flag": "-m", "overhead": 15_000,
              "models": {"deep": "gpt-6.3-astra", "standard": "gpt-6.2-sol", "fast": "gpt-6-luna"}},
    "opencode": {"bin": "opencode", "env": ["OPENCODE"], "native": True, "acp": ["opencode acp"],
                 "model_flag": "", "overhead": 10_000,
                 # 2.x: no model flag in its TUI; a private server reads the model from inline config (trial)
                 "model_env": "OPENCODE_CONFIG_CONTENT", "tui_args": ["--standalone"]},
    # both are set in its agent's shell (named in agy 1.6.1's own skill text); ANTIGRAVITY_PROJECT_ID is one too
    "antigravity": {"bin": "agy", "env": ["ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID"], "native": True, "acp": ["agy acp"], "model_flag": "--model",
                    "overhead": 15_000},
    "gemini": {"bin": "gemini", "env": ["GEMINI_CLI"], "native": False, "acp": ["gemini --acp"],
               "model_flag": "-m", "overhead": 15_000},
    "hermes": {"bin": "hermes", "env": ["HERMES_AGENT"], "native": True, "acp": ["hermes acp", "hermes-acp"],
               "model_flag": "-m", "overhead": 12_000, "one_model": True},
    "goose": {"bin": "goose", "env": [], "native": False, "acp": ["goose acp"], "model_flag": "", "overhead": 10_000},
    "kiro": {"bin": "kiro-cli", "env": [], "native": False, "acp": ["kiro-cli acp"], "model_flag": "", "overhead": 15_000},
    "copilot": {"bin": "copilot", "env": [], "native": False, "acp": ["copilot --acp"], "model_flag": "--model",
                "overhead": 15_000},
    # CURSOR_AGENT is the agent's shell; CURSOR_TRACE_ID is also in terminals the user opens, so it isn't used
    "cursor": {"bin": "cursor-agent", "env": ["CURSOR_AGENT"], "native": True, "acp": ["cursor-agent acp"],
               "model_flag": "--model", "overhead": 15_000},
    # Grok Build, where Cursor's docs now point; its tool commands get GROK_SESSION_ID (its changelog, 1.0.4).
    # GROK_AGENT is also a setting users make, so it isn't used
    "grok": {"bin": "grok", "env": ["GROK_SESSION_ID"], "native": True, "acp": ["grok agent stdio"],
             "model_flag": "--model", "overhead": 15_000},
    # no sub-agents and no ACP of its own (Pi 1.10 docs); after the others, since programs Pi starts inherit its marker
    "pi": {"bin": "pi", "env": ["PI_CODING_AGENT"], "native": False, "acp": [], "model_flag": "--model",
           "overhead": 5_000, "current": ["PI_PROVIDER", "PI_MODEL"]},
}
ALIASES = {"claude": "claude-code", "claudecode": "claude-code", "agy": "antigravity", "gemini-cli": "gemini",
           "grok-build": "grok"}

# Hosts: apps that run Sessions in many Harnesses. env = set in the Sessions they start; ids = the Host's
# name for each Harness (a profile's `hosts = { t3 = "..." }` overrides). T3's provider instance ids are
# unconfirmed: these are its default instance names.
HOSTS: dict[str, dict] = {
    # `t3 thread list` fails outside a T3 project even while the server runs: only this message means "down"
    "t3": {"title": "T3 Code", "bin": "t3", "env": ["T3CODE_THREAD_ID"], "probe": ["thread", "list", "--json"],
           "down": "No running T3 Code server",
           "ids": {"claude-code": "claudeAgent", "codex": "codex", "opencode": "opencode", "antigravity": "antigravity",
                   "cursor": "cursor", "kiro": "kiro"}},
    "orca": {"title": "Orca", "bin": "orca", "alt_bin": "orca-ide", "env": ["ORCA_TERMINAL_HANDLE", "ORCA_AGENT_SESSION_ID", "ORCA_CLI_COMMAND"],
             "probe": ["status", "--json"],
             # Orca's `--agent` ids; before routing, loom checks the id against `orca agent installed --json`
             "ids": {"claude-code": "claude", "codex": "codex", "opencode": "opencode", "antigravity": "antigravity",
                     "hermes": "hermes", "copilot": "copilot", "cursor": "cursor", "grok": "grok",
                     "pi": "pi"},
             "bundle": ["/Applications/Orca.app/Contents/Resources/bin/orca",
                        "~/Applications/Orca.app/Contents/Resources/bin/orca"],
             "bundle_windows": ["Programs/Orca/resources/bin/orca.exe"],       # under %LOCALAPPDATA%
             "running": lambda out: (json.loads(out).get("result") or {}).get("app", {}).get("running", True)},
    # herdr-core's CLI `hc` (not the older `herdr` multiplexer); ids are the command each Harness runs as
    "herdr": {"title": "herdr", "bin": "hc", "alt_bin": "herdr-core", "env": ["HC_TERMINAL_ID"],
              "probe": ["server", "status", "--json"],
              "ids": {"claude-code": "claude", "codex": "codex", "opencode": "opencode", "antigravity": "agy",
                      "gemini": "gemini", "hermes": "hermes", "copilot": "copilot", "cursor": "cursor", "kiro": "kiro",
                      "grok": "grok", "pi": "pi"}},
    # Hermes Agent's kanban board (v0.15): a Host for the Hermes Harness only; its id is the assignee profile
    # ([host.hermes] profile overrides). A kanban worker committed with no approval prompt (trial 2026-12-13)
    "hermes": {"title": "Hermes kanban", "bin": "hermes", "env": [], "probe": ["gateway", "status"],
               "running": lambda out: "is running" in out and "not running" not in out,
               "ids": {"hermes": "default"}},
}
# agents Orca applies `--model` to (orca-orchestration docs); OpenCode only when Orca can verify its CLI
ORCA_MODEL_AGENTS = {"claude", "codex", "copilot", "cursor", "antigravity", "grok", "muse", "pi", "opencode"}
HERDR_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")   # hc: 1-32 of a-z 0-9 - _ (a letter first, to be safe)
HC_READY_TRIES = 3     # each `hc wait` checks in after 45 s (under LAUNCH_TIMEOUT); this many tries to get ready
HC_ANSWER_WAIT, HC_ANSWER_POLL = 4 * 3600, 3      # seconds a Brief waits for the user's answer to a question in the terminal, and between looks
PROBE_TIMEOUT = 5
NO_SCREEN = "computer_use isn't set to true in its profile"
LAUNCH_TIMEOUT = 60
ORCA_PROMPT_WAIT = 100      # Orca itself gives up after 60 s on an agent that isn't ready, and says so (seen 2026-12-28)
CURRENT = "its current model"   # shown for the Home Harness when its profile lists no models; never passed as a flag


class HarnessError(Exception):
    pass


def canon(name: str) -> str:
    n = (name or "").strip().lower()
    return ALIASES.get(n, n)


@dataclass
class Profile:
    name: str
    models: dict[str, str] = field(default_factory=dict)
    context: int | None = None
    overhead: int = 15_000
    roles: set[str] | None = None
    concurrency: int | None = None
    acp: str = ""
    model_flag: str = ""
    acp_model_flag: str = ""    # only when the ACP agent offers no model option and takes a flag instead
    dispatch: str = ""          # "" (loom decides) | "acp" | "manual" | "vscode"; only the user sets acp/vscode
    bin: str = ""
    native: bool = False
    one_model: bool = False
    hosts: dict[str, str] = field(default_factory=dict)
    legacy: bool = False        # read from an old [models.<harness>] table
    computer_use: bool = False  # only the user sets it: this Harness may control a screen (ADR-0023)
    current: str = ""           # the Home Harness only: the model every tier uses while its profile lists none

    def model(self, tier: str) -> str | None:
        if not self.models:
            return self.current or None
        if self.one_model:
            return next(iter(self.models.values()))
        return self.models.get(tier)

    @property
    def installed(self) -> bool:
        return bool(self.bin) and shutil.which(self.bin) is not None

    def acp_command(self) -> str:
        """The profile's ACP command if its program is installed, else ''."""
        if self.acp:
            exe = system.split(self.acp)[0] if self.acp.strip() else ""
            return self.acp if exe and shutil.which(exe) else ""
        return ""

    def window(self) -> str:
        return f"{self.context // 1000}k" if self.context else "unknown"


def tables(cfg: dict) -> dict:
    """The [harness.*] tables; {} when there are none, or when `harness` is still the one name it was before v0.13."""
    t = cfg.get("harness")
    return t if isinstance(t, dict) else {}


def old_home(cfg: dict) -> str | None:
    """The top-level `harness = "<name>"` of a config from before v0.13 (now `[run] home`), or None."""
    h = cfg.get("harness")
    return h if isinstance(h, str) else None


def profiles(cfg: dict) -> dict[str, Profile]:
    """Every Harness profile: [harness.*] tables, else the old [models.*] tables (read as profiles)."""
    out: dict[str, Profile] = {}
    found = tables(cfg)
    legacy = not found
    if legacy:
        found = {k: {"models": v} for k, v in (cfg.get("models") or {}).items() if isinstance(v, dict)}
    for raw_name, t in found.items():
        if not isinstance(t, dict):
            continue
        name = canon(raw_name)
        k = KNOWN.get(name, {})
        acp = t.get("acp")
        if acp is None:
            acp = next((c for c in k.get("acp", []) if shutil.which(system.split(c)[0])), (k.get("acp") or [""])[0])
        roles = t.get("roles")
        out[name] = Profile(
            name=name, models={x: str(v) for x, v in (t.get("models") or {}).items() if x in TIERS and v},
            context=int(t["context"]) if isinstance(t.get("context"), int) and t["context"] > 0 else None,
            overhead=int(t.get("overhead", k.get("overhead", 15_000))),
            roles=set(roles) if isinstance(roles, list) else None,
            concurrency=int(t["concurrency"]) if isinstance(t.get("concurrency"), int) else None,
            acp=str(acp or ""), model_flag=str(t.get("model_flag", k.get("model_flag", ""))),
            acp_model_flag=str(t.get("acp_model_flag", "")),
            dispatch=str(t.get("dispatch", "")).lower(), bin=str(t.get("bin", k.get("bin", ""))),
            native=bool(t.get("native", k.get("native", False))), one_model=bool(t.get("one_model", k.get("one_model", False))),
            hosts={h: str(v) for h, v in (t.get("hosts") or {}).items()}, legacy=legacy,
            computer_use=t.get("computer_use") is True)
    return out


def detect_home(cfg: dict, environ: dict | None = None) -> str:
    """The Home Harness: WEAVE_HARNESS → [run] home (or the older top-level `harness`) → environment → manual."""
    env = os.environ if environ is None else environ
    if env.get("WEAVE_HARNESS"):
        return canon(env["WEAVE_HARNESS"])
    set_ = (cfg.get("run") or {}).get("home") or old_home(cfg) or "auto"
    if set_ != "auto":
        return canon(set_)
    return detected(env) or "manual"


def detected(environ: dict | None = None) -> str | None:
    """The Harness whose shell this is, from the variables it sets; None when it sets none weave knows."""
    env = os.environ if environ is None else environ
    for name, k in KNOWN.items():
        if any(env.get(v) for v in k["env"]):
            return name
    return None


def current_model(name: str, environ: dict | None = None) -> str:
    """The model a Harness's own Session runs on, when it says so (Pi does), else CURRENT."""
    env = os.environ if environ is None else environ
    parts = [env.get(v, "") for v in KNOWN.get(name, {}).get("current", [])]
    return "/".join(parts) if parts and all(parts) else CURRENT


def flag_model(model: str) -> str:
    """The model to pass to a launch: '' (the Harness's own default) for CURRENT."""
    return "" if model == CURRENT else model


def installed(cfg: dict) -> list[str]:
    """Harnesses whose CLI is on PATH (a profile's `bin` wins over the known one)."""
    out = []
    for name, k in KNOWN.items():
        b = (tables(cfg).get(name) or {}).get("bin", k["bin"])
        if shutil.which(b):
            out.append(name)
    return out


# ---------------------------------------------------------------- routing (no model)

def room_for(size: str, cfg: dict) -> int:
    room = dict(ROOM, **{k.upper(): int(v) for k, v in ((cfg.get("run") or {}).get("room") or {}).items()})
    return room.get(size.upper(), room["M"])


def fits(p: Profile, size: str, reading: int, cfg: dict, home: str) -> tuple[bool, str]:
    """Two-thirds of the window, minus the Harness's overhead and the brief's reading, against the Size's room."""
    need = room_for(size, cfg)
    if not p.context:
        if p.name == home:
            return True, "context unknown (the home agent is assumed to fit, as before v0.13)"
        return False, "context unknown: set `context` in its profile, or run `weave recover` to look it up"
    free = p.context * 2 // 3 - p.overhead - reading
    if free < need:
        return False, f"{free // 1000}k free after overhead and reading; Size {size} needs {need // 1000}k"
    return True, f"{free // 1000}k free"


@dataclass
class Choice:
    profile: Profile | None
    model: str | None
    why: list[str]


def choose(profs: dict[str, Profile], cfg: dict, home: str, *, tier: str, size: str, role: str, reading: int,
           pinned: str = "", busy: dict[str, int] | None = None, avoid_harness: str = "", avoid_model: str = "",
           prefer: list[str] | None = None, have: set[str] | None = None, screen: bool = False,
           out: Callable[[str, str], str] | None = None, press: dict[str, float] | None = None) -> Choice:
    """Filter, then rank. Returns the Harness for one dispatch, or None with the reasons nothing fits.
    `have`: the Harnesses a worker has (else what is installed here). `screen`: computer use is needed.
    In an Unattended run (ADR-0039), `out` says why a Harness and model may not be used now, and `press` how much of
    each Allowance would lapse, which decides after `prefer`; the Home Harness then has no advantage."""
    busy = busy or {}
    why: list[str] = []
    names = [canon(pinned)] if pinned else list(profs)
    ok: list[Profile] = []
    for n in names:
        p = profs.get(n)
        if not p:
            why.append(f"{n}: no such agent profile in config.toml")
            continue
        if have is not None and n not in have:
            why.append(f"{n}: not installed there")
            continue
        if have is None and n != home and not p.installed and not (p.dispatch == "manual"):
            why.append(f"{n}: not installed ({p.bin or 'no CLI named'} not on PATH)")
            continue
        if screen and not p.computer_use:
            why.append(f"{n}: {NO_SCREEN}")
            continue
        if not p.model(tier):
            why.append(f"{n}: no model for the {tier} tier")
            continue
        if out and (reason := out(n, p.model(tier))):
            why.append(f"{n}: {reason}")
            continue
        if p.roles is not None and role not in p.roles:
            why.append(f"{n}: may not take the {role} role")
            continue
        if p.concurrency is not None and busy.get(n, 0) >= p.concurrency:
            why.append(f"{n}: at its concurrency cap ({p.concurrency})")
            continue
        good, reason = fits(p, size, reading, cfg, home)
        if not good:
            why.append(f"{n}: {reason}")
            continue
        ok.append(p)
    if not ok:
        return Choice(None, None, why)
    order = prefer if prefer is not None else (cfg.get("run") or {}).get("prefer", [])
    order = [canon(x) for x in order]

    def rank(p: Profile) -> tuple:
        model = p.model(tier) or ""
        return (bool(avoid_harness) and p.name == avoid_harness,
                bool(avoid_model) and model == avoid_model,
                press is None and not (p.name == home and p.native),
                order.index(p.name) if p.name in order else len(order),
                -(press or {}).get(p.name, 0.0),
                p.name)

    best = sorted(ok, key=rank)[0]
    model = best.model(tier)
    if avoid_harness and best.name == avoid_harness:
        why.append("no other agent can take this role, so it runs on the Implementer's"
                   + ("; same model too" if model == avoid_model else "; another model"))
    return Choice(best, model, why)


# ---------------------------------------------------------------- Hosts

def host_bin(name: str) -> str | None:
    h = HOSTS[name]
    if name == "orca":
        if (cmd := os.environ.get("ORCA_CLI_COMMAND", "").strip()):
            with_args = system.split(cmd)
            if with_args and (exe := shutil.which(with_args[0])):
                return exe
        if system.NAME == "linux":   # bare `orca` there is the GNOME screen reader
            return shutil.which(h["alt_bin"])
        found = shutil.which(h["bin"]) or shutil.which(h["alt_bin"])
        if found:
            return found
        # Orca's CLI ships inside the app; it is on PATH only after "Install CLI" or in Orca's own terminals
        if system.WINDOWS:
            return next((str(b) for x in h["bundle_windows"] if (b := Path(os.environ.get("LOCALAPPDATA", ""), x)).is_file()), None)
        return next((str(b) for b in (Path(x).expanduser() for x in h["bundle"]) if os.access(b, os.X_OK)), None)
    return shutil.which(h["bin"]) or (shutil.which(h["alt_bin"]) if h.get("alt_bin") else None)


def inside_host(environ: dict | None = None) -> str | None:
    env = os.environ if environ is None else environ
    for name, h in HOSTS.items():
        if any(env.get(v) for v in h["env"]):
            return name
    return None


def host_running(name: str, wait: float = PROBE_TIMEOUT) -> bool:
    exe = host_bin(name)
    if not exe:
        return False
    try:
        r = subprocess.run([exe, *HOSTS[name]["probe"]], capture_output=True, **T.TEXT, timeout=wait)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode == 0:
        check = HOSTS[name].get("running")
        if not check:
            return True
        try:
            return bool(check(r.stdout))
        except (ValueError, AttributeError, TypeError):
            return True   # unreadable but it answered: count it as up, and let the launch report a real failure
    down = HOSTS[name].get("down")
    return bool(down) and down not in (r.stdout + r.stderr)


def host_order(cfg: dict, environ: dict | None = None) -> list[str]:
    """The Host you're inside first, then [run] hosts (WEAVE_HOSTS overrides it); only known Hosts."""
    env = os.environ if environ is None else environ
    if "WEAVE_HOSTS" in env:
        listed = [x.strip() for x in env["WEAVE_HOSTS"].split(",") if x.strip()]
    else:
        listed = list((cfg.get("run") or {}).get("hosts", ["t3", "orca", "herdr", "hermes"]))
    inner = inside_host(env)
    order = ([inner] if inner and inner in listed else []) + [h for h in listed if h != inner]
    return [h for h in order if h in HOSTS]


def host_id(host: str, p: Profile, cfg: dict | None = None) -> str | None:
    if host == "hermes" and p.name == "hermes":
        return p.hosts.get(host) or host_cfg(cfg or {}, "hermes").get("profile") or HOSTS[host]["ids"]["hermes"]
    return p.hosts.get(host) or HOSTS[host]["ids"].get(p.name)


def host_cfg(cfg: dict, host: str) -> dict:
    return ((cfg.get("host") or {}).get(host) or {})


_ORCA_AGENTS: dict[str, set[str] | None] = {}


def orca_agents() -> set[str] | None:
    """Agent ids this Orca can launch (`orca agent installed --json`), or None when it can't say."""
    if "ids" not in _ORCA_AGENTS:
        _ORCA_AGENTS["ids"] = None
        exe = host_bin("orca")
        with contextlib.suppress(OSError, subprocess.TimeoutExpired, ValueError, AttributeError, TypeError):
            r = subprocess.run([exe, "agent", "installed", "--json"], capture_output=True, **T.TEXT, timeout=PROBE_TIMEOUT)
            if r.returncode == 0:
                _ORCA_AGENTS["ids"] = {a["id"] for a in json.loads(r.stdout)["result"]["agents"] if a.get("id")}
    return _ORCA_AGENTS["ids"]


def t3_mode() -> str:
    """The mode T3 Code starts a thread in when nobody says one. Its own default is full access."""
    top = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
    with contextlib.suppress(OSError, ValueError, AttributeError):
        return T.load_json(top / "userdata" / "settings.json").get("defaultRuntimeMode") or "full-access"
    return "full-access"


def t3_open(p: Profile) -> str:
    """Why T3 Code would give this Harness full access, or ''. weave's lock holds Claude Code to Auto whatever T3 Code says."""
    if t3_mode() != "full-access":
        return ""
    with contextlib.suppress(guard.GuardError):
        if p.name == "claude-code" and guard.lock_state() == "on":
            return ""
    return "T3 Code would start it with full access: set its default permission to Auto in T3 Code's settings" + \
        (", or put weave's lock on (`weave settings spending on`)" if p.name == "claude-code" else "")


def t3_model(p: Profile, model: str) -> tuple[str, str]:
    """(model, how hard it thinks) as T3 Code takes them. Antigravity's own names end in the second (`gemini-4-neon-high`); T3 Code
    has that as an option (trial 2026-12-31)."""
    m = re.fullmatch(r"(.+)-(low|medium|high|xhigh)", model) if p.name == "antigravity" else None
    return (m[1], m[2]) if m else (model, "")


def pick_host(cfg: dict, p: Profile, environ: dict | None = None) -> tuple[str | None, list[str]]:
    """The first running Host that can run this Harness. loom never starts a Host."""
    notes = []
    for h in host_order(cfg, environ):
        if not host_id(h, p):
            continue
        if not host_running(h):
            continue
        if h == "t3" and (why := t3_open(p)):
            notes.append(f"{p.name} isn't started in T3 Code. {why}")
            continue
        if h == "orca" and not host_cfg(cfg, "orca").get("allowed"):
            notes.append("Orca is running but not set up for weave: ask the user, then `weave settings apps orca --allow`")
            continue
        if h == "orca" and (have := orca_agents()) is not None and host_id(h, p) not in have:
            continue   # this Orca can't launch that agent
        return h, notes
    return None, notes


def route(cfg: dict, p: Profile | None, home: str, home_tier: str, environ: dict | None = None) -> tuple[str, str | None, list[str]]:
    """(route, host, notes). route: native | sequential | t3 | orca | herdr | acp | vscode | manual."""
    if p is None:
        return "manual", None, []
    if p.name == home and home_tier in {"native", "sequential"} and p.dispatch not in {"acp", "manual", "vscode"}:
        return home_tier, None, []
    if p.dispatch in {"manual", "vscode"}:
        return p.dispatch, None, []
    host, notes = pick_host(cfg, p, environ)
    if host:
        return host, host, notes
    if p.dispatch == "acp":
        if p.acp_command():
            return "acp", None, notes
        notes.append(f"{p.name}: dispatch = \"acp\" but its ACP command ({p.acp or 'none'}) is not installed")
    return "manual", None, notes


# ---------------------------------------------------------------- launching (detached; loom never waits)

def _run(cmd: list[str], cwd: Path | None = None, stdin: str | None = None, timeout: float = 0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(system.program(cmd), cwd=cwd, input=stdin, capture_output=True, **T.TEXT, timeout=timeout or LAUNCH_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:       # not the whole command: a Brief may be in it
        why = f"no answer in {exc.timeout:.0f} s" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        raise HarnessError(f"`{shlex.join(cmd)[:160]}` failed: {why[:300]}") from exc


def unsure(exc: BaseException) -> bool:
    """The program gave no answer in time, so what it was asked to do may still happen."""
    return isinstance(exc.__cause__, subprocess.TimeoutExpired)


def detach(cmd: list[str], cwd: Path, log: Path, stdin_file: Path | None = None, env: dict | None = None) -> int:
    """Start a process that outlives loom, output to `log`, with `env` added to loom's environment. Returns its pid."""
    log.parent.mkdir(parents=True, exist_ok=True)
    out = open(log, "ab")
    inp = open(stdin_file, "rb") if stdin_file else subprocess.DEVNULL
    try:
        proc = system.start(cmd, apart=True, cwd=cwd, stdin=inp, stdout=out, stderr=subprocess.STDOUT,
                            env=dict(os.environ, **env) if env else None)
    finally:
        out.close()
        if stdin_file:
            inp.close()
    return proc.pid


# how each app lists the other computers it knows, and where in the answer they are. Only asked: adding one is the user's.
# For T3 Code these are its links, with which agents here work elsewhere; no command of it lists the environments the user sees
LINKED = {"t3": (["environment", "list", "--json"], lambda d: d), "orca": (["host", "list", "--json"], lambda d: [x for x in d["result"]["hosts"] if x["kind"] != "local"]),
          "herdr": (["machine", "ls", "--json"], lambda d: d["machines"])}


def linked(app: str) -> list[dict] | None:
    """The computers in this app's list, in its own words, or None when it doesn't say."""
    args, rows = LINKED[app]
    if not (exe := host_bin(app)):
        return None
    try:
        r = subprocess.run([exe, *args], capture_output=True, **T.TEXT, timeout=PROBE_TIMEOUT)
        got = rows(json.loads(r.stdout)) if r.returncode == 0 else None
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return None
    return [x for x in got if isinstance(x, dict)] if isinstance(got, list) else None


def linked_name(x: dict) -> str:
    return str(next((x[k] for k in ("name", "label", "title", "id") if x.get(k)), "one without a name"))


def t3_environments() -> list[str]:
    """Computers linked in T3 Code, by name. Only listed: `t3 thread start` has no option that picks one (v0.1.15), so weave has
    no way to give one work. Each has a `label`, and a `status` that is `reachable` when it answers (read from a real list, 2027-01-01)."""
    return [linked_name(x) for x in linked("t3") or []]


def launch_t3(p: Profile, model: str, wt: Path, brief: str, title: str = "") -> dict:
    if why := t3_open(p):
        raise HarnessError(why)
    exe = host_bin("t3") or "t3"
    with contextlib.suppress(HarnessError):
        _run([exe, "project", "add", str(wt)])   # already known → harmless failure; thread start reports a real one
    model, hard = t3_model(p, model)
    more = ["--option", f"thought_level={hard}"] if hard else []
    r = _run([exe, "thread", "start", "--provider", host_id("t3", p) or p.name, *(["--model", model] if model else []), *more,
              *(["--title", title] if title else []), "--json",
              str(wt), "-"], cwd=wt, stdin=brief)   # T3's CLI wants flags before its arguments
    if r.returncode != 0:   # exit 2 means "waiting" only with --wait, which loom never passes
        raise HarnessError(f"t3 thread start failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-400:]}")
    return {"ok": True, "out": r.stdout.strip()[-400:], "ref": json_find(r.stdout, "threadId")}


def json_find(text: str, *keys: str) -> str:
    """The first string value under any of `keys`, anywhere in a JSON document; '' when there is none."""
    def walk(o):
        if isinstance(o, dict):
            for k in keys:
                if isinstance(o.get(k), (str, int)) and o.get(k) != "":
                    return str(o[k])
            for v in o.values():
                if (f := walk(v)):
                    return f
        elif isinstance(o, list):
            for v in o:
                if (f := walk(v)):
                    return f
        return ""
    try:
        return walk(json.loads(text))
    except ValueError:
        return ""


def t3_forget(wt: Path) -> str:
    """Remove a Ticket's worktree project from T3 Code. '' when done, else why not."""
    exe = host_bin("t3")
    if not exe:
        return "t3 is not installed"
    try:
        r = _run([exe, "project", "remove", str(wt)])
    except HarnessError as exc:
        return str(exc)
    if r.returncode == 0:
        return ""
    lines = [l.strip() for l in (r.stderr + r.stdout).splitlines() if l.strip() and not l.strip().startswith("at ")]
    why = next((l for l in lines if "rejected" in l), None) or next((l for l in lines if "error" in l.lower()), "") \
        or (lines[-1] if lines else "")
    return why[-160:] or f"exit {r.returncode}"


ORCA_SEE_WORKTREE = 15.0   # seconds to wait for Orca to notice a worktree loom just made


def orca_sees(exe: str, wt: Path, wait: float = ORCA_SEE_WORKTREE) -> bool:
    """Orca finds new git worktrees on its own a moment later, and refuses `path:` until it has (trial)."""
    import time
    want = os.path.realpath(wt)
    end = time.time() + wait
    while True:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired, ValueError, AttributeError, TypeError, KeyError):
            r = subprocess.run([exe, "worktree", "ps", "--json"], capture_output=True, **T.TEXT, timeout=PROBE_TIMEOUT)
            if any(os.path.realpath(w.get("path") or "") == want for w in json.loads(r.stdout)["result"]["worktrees"]):
                return True
        if time.time() >= end:
            return False
        time.sleep(0.5)


def orca_has(root: Path) -> bool | None:
    """Is this project one of Orca's repos? None when it doesn't say."""
    try:
        r = _run([host_bin("orca") or "orca", "repo", "list", "--json"], timeout=PROBE_TIMEOUT)
        return os.path.realpath(root) in [os.path.realpath(x["path"]) for x in json.loads(r.stdout)["result"]["repos"]]
    except (HarnessError, ValueError, KeyError, TypeError):
        return None


def launch_orca(p: Profile, model: str, wt: Path, brief: str, cfg: dict, brief_file: Path | None = None,
                title: str = "", environ: dict | None = None) -> dict:
    """Inside Orca (the Orchestrator runs in an Orca terminal), a supervised orchestration worker in weave's
    worktree, so Orca wakes the coordinator (v0.15). Elsewhere, or when Orca refuses it, `agent launch`."""
    exe = host_bin("orca") or "orca"
    env = os.environ if environ is None else environ
    if not orca_sees(exe, wt):
        raise HarnessError(f"Orca hasn't picked up the worktree {wt} after {int(ORCA_SEE_WORKTREE)}s")
    agent = host_id("orca", p) or p.name
    model_args, note = [], ""
    if model and agent in ORCA_MODEL_AGENTS:
        model_args = ["--model", model]
    elif model:
        note = f"Orca runs {agent} with its own model setting, not {model}"
    # a coordinator is an Orca terminal (ORCA_TERMINAL_HANDLE) or an agent chat Orca runs (ORCA_AGENT_SESSION_ID,
    # trial 2026-12-13); worker-start's --from defaults to either
    if (env.get("ORCA_TERMINAL_HANDLE") or env.get("ORCA_AGENT_SESSION_ID")) and brief_file:
        r = _run([exe, "orchestration", "worker-start", "--spec-file", str(brief_file), "--worktree", f"path:{wt}",
                  "--agent", agent, *model_args, "--task-title", title or wt.name, "--json"], cwd=wt)
        if r.returncode == 0:
            ref = json_find(r.stdout, "dispatchId", "dispatch_id") or json_find(r.stdout, "id")
            return {"ok": True, "out": r.stdout.strip()[-400:], "ref": ref, "via": "worker",
                    **({"note": note} if note else {})}
        why = (r.stderr or r.stdout).strip().splitlines()
        note = "; ".join(x for x in [note, f"Orca refused an orchestration worker ({why[-1][:160] if why else r.returncode}), "
                                           "so loom used `agent launch`"] if x)
    r = _run([exe, "agent", "launch", "--agent", agent, "--worktree", f"path:{wt}", *model_args,
              "--prompt", brief, "--json"], cwd=wt, timeout=ORCA_PROMPT_WAIT)
    if r.returncode != 0:
        raise HarnessError(f"orca failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-400:]}")
    with contextlib.suppress(ValueError, KeyError, TypeError):
        if json.loads(r.stdout)["result"]["prompt"]["outcome"] == "not-delivered":
            raise HarnessError(f"Orca started {p.name} in a terminal, where it first asks something that only you can answer, so it didn't get its work. "
                               "Open that terminal in Orca, on the computer it runs on, and read the question. Once you have answered it, start the Ticket again")
    chat, term = json_find(r.stdout, "sessionId"), json_find(r.stdout, "handle")      # Orca opens one or the other (seen 2026-12-28), as its settings say
    return {"ok": True, "out": r.stdout.strip()[-400:], "via": "agent" if chat else "terminal" if term else "launch",
            **({"ref": chat or term} if chat or term else {}), **({"note": note} if note else {})}


def orca_allow(root: Path) -> list[str]:
    exe = host_bin("orca")
    if not exe:
        raise HarnessError("orca is not installed")
    done = []
    for cmd in ([exe, "repo", "add", "--path", str(root), "--json"],
                [exe, "repo", "set", "--repo", f"path:{root}", "--external-worktree-visibility", "show", "--json"]):
        r = _run(cmd)
        if r.returncode != 0 and "exist" not in (r.stdout + r.stderr).lower():
            raise HarnessError(f"`{shlex.join(cmd)}` failed: {(r.stderr or r.stdout).strip()[-300:]}")
        done.append(shlex.join(cmd))
    return done


def computer_args(name: str, on: bool) -> list[str]:
    """Flags that switch a Harness's computer-use tools on or off for one launch (ADR-0023). Codex has a feature
    flag (`codex features list`: computer_use, on by default). Claude Code documents none: its `computer-use`
    server is off until the user enables it in /mcp, and how to set that per launch is unconfirmed."""
    if name == "codex":
        return ["--enable" if on else "--disable", "computer_use"]
    return []


def remote_args(name: str) -> list[str]:
    """Flags a Harness needs in a terminal on another Machine. hc's manual: Codex must run with --no-daemon, or its
    commands run outside hc."""
    return ["--no-daemon"] if name == "codex" else []


def agent_argv(p: Profile, command: str, model: str, extra: list[str] | None = None) -> list[str]:
    """The command that starts this Harness's interactive CLI on `model` (in a Host terminal)."""
    k = KNOWN.get(p.name, {})
    argv = [command, *k.get("tui_args", []), *(extra or [])]
    if model and p.model_flag:
        argv += [p.model_flag, model]
    elif model and k.get("model_env"):
        argv = ["env", f"{k['model_env']}={json.dumps({'model': model})}", *argv]
    return argv


def session_title(repo: str, tid: str, role: str) -> str:
    """What a Host shows for a Session (v0.20): `<repo> — <ID> — <role>`, e.g. `acme-api — auth/03 — Reviewer`."""
    return f"{repo} — {tid} — {role.replace('-', ' ').capitalize()}"


ROLE_TAG = {"implementer": "imp", "test-author": "test", "reviewer": "rev", "prover": "prov"}


def herdr_session(repo: str, tid: str, role: str, n: int = 1) -> str:
    """herdr's terminal name for a Session: `acme-api-auth-03-rev`, `-d2` on a later dispatch, shortened with a
    hash by herdr_name when it is over 32 characters."""
    return herdr_name(f"{repo}-{tid.replace('/', '-')}-{ROLE_TAG.get(role, role)}" + (f"-d{n}" if n > 1 else ""))


def herdr_name(agent: str) -> str:
    """herdr agent names match [a-z][a-z0-9_-]{0,31}: keep loom's name when it fits, else shorten it uniquely."""
    name = re.sub(r"[^a-z0-9_-]+", "-", agent.lower()).strip("-")
    if not name or not name[0].isalpha():
        name = "w-" + name
    if HERDR_NAME.match(name):
        return name
    import hashlib
    tag = hashlib.sha1(agent.encode()).hexdigest()[:6]
    return f"{name[:25].rstrip('-_')}-{tag}"


def with_env(argv: list[str], env: dict | None) -> list[str]:
    return ["env", *(f"{k}={v}" for k, v in env.items()), *(argv[1:] if argv[0] == "env" else argv)] if env else argv


def send_when_ready(ref: str, brief_file: Path, log: Path) -> int:
    """For a terminal already started on another Machine: wait until its agent is ready, then send the Brief."""
    return detach([sys.executable, str(Path(__file__).resolve()), "herdr-launch", "--agent", ref, "--brief", str(brief_file)],
                  brief_file.parent, log)


def launch_herdr(p: Profile, model: str, wt: Path, brief_file: Path, agent: str, log: Path, env: dict | None = None,
                 extra: list[str] | None = None, drop: list[str] | None = None) -> dict:
    """hc: start the agent in a terminal that stays alive, wait until it is ready, then send the Brief.
    Waiting can take a minute, so the sequence runs in a detached helper. hc has no option for variables, so
    `env` (the worktree's Compose project, v0.20) goes in front of the agent's command as `env K=V`."""
    argv = with_env(agent_argv(p, host_id("herdr", p) or p.name, model, extra), env)
    if drop:   # variables of the Session that starts it, which would make the new one pass as that Session
        argv = ["env", *(x for v in drop for x in ("-u", v)), *(argv[1:] if argv[0] == "env" else argv)]
    if system.WINDOWS and argv[0] == "env":        # not on a PC's PATH; Git for Windows has it beside its sh
        argv = [re.sub(r"/(usr/)?bin/sh\.exe$", "", system.slash(Path(system.shell("")[0]))) + "/usr/bin/env.exe", *argv[1:]]
    cmd = [sys.executable, str(Path(__file__).resolve()), "herdr-launch", "--wt", str(wt), "--agent", herdr_name(agent),
           "--brief", str(brief_file), "--", *argv]
    return {"ok": True, "pid": detach(cmd, wt, log), "ref": herdr_name(agent)}


def herdr_close(name: str) -> str:
    """End a Ticket's hc terminal, then remove it. '' when done, else why not."""
    exe = host_bin("herdr")
    if not exe:
        return "hc is not installed"
    why = ""
    for verb in ("kill", "rm"):
        try:
            r = _run([exe, verb, name, "--json"])
        except HarnessError as exc:
            return str(exc)
        if r.returncode != 0 and verb == "rm":
            why = (r.stderr or r.stdout).strip()[-160:] or f"exit {r.returncode}"
    return why


def launch_hermes(p: Profile, model: str, wt: Path, brief_file: Path, agent: str, title: str, cfg: dict) -> dict:
    """A Hermes kanban card in weave's worktree (`dir:`), assigned to a Hermes profile; the gateway runs it."""
    exe = host_bin("hermes") or "hermes"
    cmd = [exe, "kanban", "create", title, "--body-file", str(brief_file), "--assignee", host_id("hermes", p, cfg) or "default",
           "--workspace", f"dir:{wt}"]
    if model:
        cmd += ["--model", model]
    r = _run(cmd + ["--idempotency-key", f"weave-{agent}", "--json"], cwd=wt)
    if r.returncode != 0:
        raise HarnessError(f"hermes kanban create failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-400:]}")
    return {"ok": True, "out": r.stdout.strip()[-400:], "ref": json_find(r.stdout, "id")}


# ---------------------------------------------------------------- is a Session still going? (v0.15, read-only)

ORCA_WORKING = {"working", "running", "starting", "busy", "queued"}
T3_WORKING = {"running", "starting", "pending", "working", "busy", "streaming", "queued"}
T3_ENDED = {"failed", "error", "cancelled", "canceled", "interrupted", "archived", "deleted", "rolled_back"}
KANBAN_WORKING = {"triage", "todo", "ready", "running", "scheduled"}
KANBAN_ENDED_RUNS = {"crashed", "timed_out", "gave_up"}


def herdr_word(d: dict) -> str | None:
    raw = d.get("status")   # hc 0.1.23 gives {app, state, msg}; a plain program gives null (trial)
    return raw.get("state") if isinstance(raw, dict) else raw


def herdr_state(d: dict) -> tuple[str, str]:
    """(state, detail) from one `hc get --json` document."""
    if d.get("exit_code") is not None or d.get("state") not in (None, "live"):
        return "ended", f"its program exited ({d.get('exit_code')})"
    raw, st = d.get("status"), herdr_word(d)
    if st == "blocked":
        return "stopped", "it is waiting for a permission answer in herdr"
    if st in {"done", "error"} or (st == "idle" and (d.get("turn") or 0) >= 1):
        msg = raw.get("msg") if isinstance(raw, dict) else ""
        what = {"error": "hit an error", "done": "finished its turn"}.get(st, "is idle")
        return "stopped", f"it {what} at its prompt" + (f": {msg[:200]}" if msg else "")
    return "working", st or ""


# ---------------------------------------------------------------- Sessions with nobody there (v0.29, ADR-0038)

# How each Harness runs one prompt to its end in its automatic mode, with its own safety checks on. One that isn't here isn't
# used unattended. Neither are Cursor and Grok Build, since weave can't tell whether they cost money (ADR-0044).
UNATTENDED = ("claude-code", "codex", "antigravity")


def headless_argv(name: str, exe: str, model: str, wt: Path, brief_file: Path, common: str, budget: float = 0, pay: bool = False) -> tuple[list[str], bool]:
    """(command, does it read the brief on stdin). `common`: the repo's git folder, outside the worktree. `budget`: dollars it
    may cost at most. `pay`: it may use the user's own key; without it, only the subscription."""
    follow = f"Follow the brief in {brief_file} from start to end."
    if d := hidden.on(wt):        # agents may not read this project's secrets here (ADR-0016)
        if gaps := blocks.holes(name, [wt]):        # an agent of another Harness may have written them into this branch
            raise HarnessError(f"{hidden.title(name)} isn't started, since these settings let its commands past the block on this project's secrets: {'; '.join(gaps[:3])}")
        return _hidden_argv(name, exe, model, wt, follow, common, budget, blocks.flags(name, d, wt, common, str(git_dir(wt)) if common else "", pay, brief_file))
    if name == "claude-code":     # no MCP servers: a Session nobody watches doesn't reach mail, chat or trackers
        return [exe, "-p", *(["--model", model] if model else []), "--permission-mode", "auto", "--permission-prompts", "none",
                "--strict-mcp-config", "--output-format", "stream-json", "--verbose", *([] if pay else ["--settings", guard.blank()]),
                *(["--max-budget-usd", f"{budget:.2f}"] if budget else [])], True
    if name == "codex":
        # Codex keeps a worktree's own git folder read-only, even inside a folder it may write, unless that is named too (tried 2026-12-31)
        own = [str(git_dir(wt))] if common else []
        return [exe, "exec", *(["-m", model] if model else []), "-C", str(wt), "--approve-for-me", *(x for d in ([common, *own] if common else []) for x in ("--add-dir", d)), "-"], True
    if name == "antigravity":
        return [exe, "-p", follow, "--mode", "auto", *(["--model", model] if model else []), *(["--add-dir", common] if common else [])], False
    raise HarnessError(f"weave knows no automatic mode for {name}")


def _hidden_argv(name: str, exe: str, model: str, wt: Path, follow: str, common: str, budget: float, flags: list[str]) -> tuple[list[str], bool]:
    """The same with the project's secrets blocked. None of these can ask its way out of the sandbox: nobody is there to say yes."""
    use = ["-m" if name == "codex" else "--model", model] if model else []
    if name == "claude-code":
        return [exe, "-p", *use, "--permission-mode", "auto", "--permission-prompts", "none", "--strict-mcp-config", "--output-format", "stream-json",
                "--verbose", *flags, *(["--max-budget-usd", f"{budget:.2f}"] if budget else [])], True
    if name == "codex":
        return [exe, "exec", *use, "-C", str(wt), *flags, "-"], True
    return [exe, "-p", follow, "--mode", "accept-edits", *use, *flags, *(["--add-dir", common] if common else [])], False


def git_dir(wt: Path) -> Path:
    """The git folder of one worktree: what its `.git` file names, or `.git` itself."""
    p = Path(wt) / ".git"
    with contextlib.suppress(OSError):
        if p.is_file():
            return (Path(wt) / T.read(p).removeprefix("gitdir:").strip()).resolve()
    return p


def headless_command(p: Profile, model: str, wt: Path, brief_file: Path, log: Path, env: dict | None, minutes: int, common: str = "",
                     budget: float = 0, pay: bool = False) -> list[str]:
    """What runs one Session to its end, wherever that shows: weave's helper, `--`, the Harness's own command."""
    argv, stdin = headless_argv(p.name, p.bin, model, wt, brief_file, common, budget, pay)
    for f in (log.with_suffix(".exit"), log.with_suffix(".pid")):
        f.unlink(missing_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    T.write(log, "")
    return [sys.executable, str(Path(__file__).resolve()), "headless", "--wt", str(wt), "--log", str(log), "--minutes", str(minutes),
            *(["--pay"] if pay else []), *(["--brief", str(brief_file)] if stdin else []), *(x for k, v in (env or {}).items() for x in ("--set", f"{k}={v}")), "--", *argv]


def launch_headless(p: Profile, model: str, wt: Path, brief_file: Path, log: Path, env: dict | None, minutes: int,
                    common: str = "", terminal: str = "", budget: float = 0, pay: bool = False) -> dict:
    """Run one Session to its end with nobody there: in a herdr terminal when `terminal` names one, else detached with a log.
    Its helper (`run_headless`) leaves API keys out unless it may `pay`, writes the log, and an exit file when it has ended."""
    cmd, done = headless_command(p, model, wt, brief_file, log, env, minutes, common, budget, pay), log.with_suffix(".exit")
    if terminal and (exe := host_bin("herdr")):
        i = cmd.index("--")
        r = _run([exe, "run", "--bg", "--json", "--name", terminal, "--cwd", str(wt), "--outlive-parent", *cmd[:i], "--echo", *cmd[i:]])
        if r.returncode == 0:
            return {"ok": True, "ref": str(done), "terminal": terminal}
    return {"ok": True, "pid": detach(cmd, wt, log.with_suffix(".helper")), "ref": str(done)}


def run_headless(a, argv: list[str]) -> int:
    """The helper beside one Session. It outlives loom; its pid file tells a later loom that the Session still runs."""
    import allowance
    log = Path(a.log)
    env = {**system.tools(allowance.clean_env(keys=a.pay)), **dict(x.split("=", 1) for x in a.set), guard.NOBODY: "1"}
    for k in (hidden.on(a.wt) or {}).get("vars", []):
        env.pop(k, None)
    T.write(log.with_suffix(".pid"), json.dumps({"pid": os.getpid(), "born": system.born(os.getpid())}))
    code, late = 127, []
    with open(log, "ab") as out, open(a.brief, "rb") if a.brief else open(os.devnull, "rb") as inp:
        try:
            q = system.start(argv, cwd=a.wt, stdin=inp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)

            def stop() -> None:
                late.append(1)
                system.end_tree(q)
                time.sleep(20)
                system.end_tree(q, hard=True)
            timer = threading.Timer(60 * a.minutes, stop)
            timer.daemon = True
            timer.start()
            reader = threading.Thread(target=_copy, args=(q.stdout, out, a.echo, None if a.pay else lambda: system.end_tree(q, hard=True)), daemon=True)
            reader.start()
            code = q.wait()
            timer.cancel()
            system.end_tree(q)         # what the Session left running ends with it
            reader.join(10)
        except OSError as exc:
            out.write(f"could not start {argv[0]}: {exc}\n".encode())
    T.write(log.with_suffix(".exit"), f"{124 if late else code}\n")
    log.with_suffix(".pid").unlink(missing_ok=True)
    kick()
    return code


def kick() -> None:
    """A Session is over: the next step needn't wait for the timer."""
    import helper
    import treadle
    helper.kick()
    treadle.kick()


BILLED = re.compile(rb'"apiKeySource":\s*"(?!none")([^"]+)"')      # Claude Code's first line; `none` is the subscription


def _copy(src, out, echo: bool, stop: Callable[[], None] | None = None) -> None:
    """`stop`: ends the Session when its first line says that it bills a key. Nothing has been asked of the model by then."""
    head = b""
    while data := os.read(src.fileno(), 65536):
        if stop and head is not None:
            head += data
            if m := BILLED.search(head):
                out.write(data + f"\nweave ended this Session: it would have been billed to a key ({m[1].decode(errors='replace')})\n".encode())
                stop()
                return
            head = None if len(head) > 200_000 or b'"type":"assistant"' in head else head
        out.write(data)
        out.flush()
        if echo:
            sys.stdout.buffer.write(data)
            sys.stdout.flush()


def orca_terminal(exe: str, ref: str) -> tuple[str, str]:
    """The state of an agent that Orca runs in a terminal; Orca lists it as an agent a moment after it started."""
    def rows(what: str) -> list[dict]:
        r = subprocess.run([exe, what, "list", "--json"], capture_output=True, **T.TEXT, timeout=PROBE_TIMEOUT)
        d = json.loads(r.stdout)["result"]
        if d.get("truncated"):
            raise ValueError("not the whole list")
        return d[f"{what}s"]
    try:
        for a in rows("agent"):
            if a.get("terminalHandle") == ref:
                st = str(a.get("state") or "").lower()
                return ("stopped", "it is waiting for an answer in Orca") if st in ("waiting", "blocked") else \
                    ("working", st) if st in ORCA_WORKING or not st else ("stopped", f"its terminal in Orca is {st}")
        return ("working", "it is starting") if any(x.get("handle") == ref for x in rows("terminal")) else ("ended", "Orca no longer has it")
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError):
        return "unknown", ""


def session_state(route: str, ref: str, via: str = "") -> tuple[str, str]:
    """(state, detail) of one Session from its Host, read-only. state: working | stopped (its turn ended; it may
    be waiting for someone) | ended (gone) | unknown (no Host, no handle, or the Host didn't answer)."""
    if route == "background":
        p = Path(ref) if ref else None
        if p and p.exists():
            return "ended", f"exit {T.read(p).strip()}"
        try:
            d = T.load_json(p.with_suffix(".pid"))
            if system.same(d["pid"], d["born"]):
                return "working", ""
            import shown
            return ("working", "in its app") if shown.again(p.with_suffix(".log")) else ("ended", "its process is gone")
        except (OSError, ValueError, KeyError, AttributeError):
            # a moment between the launch and the helper's first line, or the computer went down in it
            return ("working", "") if p and p.with_suffix(".log").exists() and time.time() - p.with_suffix(".log").stat().st_mtime < 60 else ("ended", "it never started")
    if route == "acp":
        p = Path(ref) if ref else None
        if p and p.exists():
            return "ended", f"exit {T.read(p).strip()}"
        return "unknown", ""
    if not ref or route not in HOSTS or not (exe := host_bin(route)):
        return "unknown", ""
    cmd = {"t3": ["thread", "show", ref, "--json"], "herdr": ["get", ref, "--json"],
           "orca": ["orchestration", "worker-show", "--dispatch", ref, "--json"],
           "hermes": ["kanban", "show", ref, "--json"]}[route]
    if route == "orca" and via == "agent":
        cmd = ["agent", "show", ref, "--json"]
    elif route == "orca" and via == "terminal":
        return orca_terminal(exe, ref)
    elif route == "orca" and via != "worker":
        return "unknown", ""   # `agent launch` gave no handle Orca can report on
    try:
        r = subprocess.run([exe, *cmd], capture_output=True, **T.TEXT, timeout=PROBE_TIMEOUT)
        d = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return "unknown", ""
    if r.returncode != 0:
        gone = any(w in (r.stdout + r.stderr).lower() for w in ("no such", "not found", "unknown terminal", "no terminal"))
        return ("ended", "the app no longer has it") if gone else ("unknown", "")
    try:
        if route == "herdr":
            return herdr_state(d)
        if route == "t3":
            th = d.get("thread") or {}
            st = str(th.get("status") or "").lower()
            if (th.get("pendingRequestCount") or 0) > 0:
                return "stopped", "it is waiting for an answer in T3 Code"
            if st in T3_ENDED:
                return "ended", f"its thread is {st}"
            if st in T3_WORKING or not st:
                return "working", st
            return "stopped", f"its thread is {st}"
        if route == "hermes":
            st = str((d.get("task") or {}).get("status") or "")
            runs = d.get("runs") or []
            last = str((runs[-1] if runs else {}).get("outcome") or (runs[-1] if runs else {}).get("status") or "")
            if st in {"done", "archived"} or last in KANBAN_ENDED_RUNS:
                return "ended", f"its card is {st}" + (f" (last run {last})" if last else "")
            if st in {"blocked", "review"}:
                return "stopped", f"its card is {st} on the Hermes board"
            return "working", st
        res = d.get("result") or d
        if via == "agent":
            places = res.get("places") or []
            st = str((places[0] if places else {}).get("state") or "").lower()
            if not places:
                return "ended", "Orca no longer has it"
            return ("working", st) if st in ORCA_WORKING or not st else ("stopped", f"its chat in Orca is {st}")
        wait = (res.get("observation") or {}).get("agentWait") if isinstance(res.get("observation"), dict) else None
        if str(res.get("waitingOnHuman", "")).lower() in {"yes", "true", "waiting"} or res.get("waitingOnHuman") is True:
            wait = wait or "waitingOnHuman"   # worker-show's field (Orca 1.4.309, trial); "unknown" when it can't tell
        st = str(res.get("state") or json_find(json.dumps(res), "status", "state")).lower()
        if wait:
            return "stopped", "it is waiting for an answer in Orca"
        if st in {"settled", "finished", "succeeded", "failed", "completed", "stopped", "released", "abandoned"}:
            return "ended", f"its worker is {st}"
        return "working", st
    except (AttributeError, TypeError, IndexError):
        return "unknown", ""


def herdr_sequence(wt: str, agent: str, brief: str, argv: list[str]) -> int:
    exe = host_bin("herdr") or "hc"

    def hc(what: str, *args: str) -> tuple[bool, dict]:
        r = _run([exe, *args, "--json"])
        print(f"hc {what}: {(r.stdout + r.stderr).strip()[:400]}", flush=True)
        try:
            d = json.loads(r.stdout)
        except ValueError:
            d = {}
        return r.returncode == 0, d if isinstance(d, dict) else {}

    if argv and not (r := _run([exe, "run", "--bg", "--json", "--name", agent, "--cwd", wt, "--outlive-parent", *argv])).returncode == 0:
        print(f"hc run: {(r.stdout + r.stderr).strip()[:400]}")
        return 1
    tries, end = HC_READY_TRIES, time.time() + HC_ANSWER_WAIT
    while tries:
        ok, d = hc("wait", "wait", agent, "--timeout", "45")
        if not ok:
            return 1
        if d.get("reason") == "exit":   # `ended` is the wait ending; `reason: exit` is the program ending (trial)
            print(f"hc: {agent} exited before it was given the Brief")
            return 1
        if herdr_word(d) == "blocked":  # Claude Code asks whether to trust a new folder: only the user answers, and `hc send` refuses until then
            if time.time() > end:
                print(f"hc: {agent} still waits for an answer, so it wasn't given the Brief")
                return 1
            while herdr_word(d) == "blocked" and time.time() < end:
                time.sleep(HC_ANSWER_POLL)
                r = _run([exe, "get", agent, "--json"])
                if r.returncode != 0:
                    print(f"hc get: {(r.stdout + r.stderr).strip()[:400]}")
                    return 1
                d = json.loads(r.stdout)
            continue
        if d.get("reason") != "timeout":
            break
        tries -= 1
    return 0 if hc("send", "send", agent, brief)[0] else 1


def launch_acp(p: Profile, model: str, wt: Path, brief_file: Path, log: Path, env: dict | None = None) -> dict:
    acp = Path(__file__).resolve().parent / "acp.py"
    log.with_suffix(".exit").unlink(missing_ok=True)   # a fresh Session: forget how the last one ended
    cmd = [sys.executable, str(acp), "--cwd", str(wt), "--command", p.acp_command(), "--model", model,
           "--brief", str(brief_file), "--exit-file", str(log.with_suffix(".exit"))]
    if p.acp_model_flag:
        cmd += ["--model-flag", p.acp_model_flag]
    return {"ok": True, "pid": detach(cmd, wt, log, env=env), "ref": str(log.with_suffix(".exit"))}


def launch_vscode(wt: Path, brief_file: Path, log: Path, env: dict | None = None) -> dict:
    exe = shutil.which("code")
    if not exe:
        raise HarnessError("VS Code's `code` command is not on PATH (VS Code: Shell Command: Install 'code')")
    _run([exe, "-n", str(wt)])
    return {"ok": True, "pid": detach([exe, "chat", "-r", "-m", "agent", "-"], wt, log, stdin_file=brief_file, env=env)}


# ---------------------------------------------------------------- asking a running Session to checkpoint (v0.20)

CHECKPOINT_LINE = ("Commit your work now and write a `NOT DONE` note with Done / Now / Next / Problems, then stop.")


def can_send(route: str, ref: str, via: str = "") -> bool:
    """Whether loom can deliver one message to a running Session: herdr (`hc send`), T3 (`t3 thread send`) and Orca
    orchestration workers (`orca orchestration send --to dispatch:<id>`), with a handle (checked 2026-12-20).
    Native sub-agents, ACP, VS Code, Hermes cards and Orca `agent launch` Sessions can only be listed."""
    if not ref:
        return False
    return route in {"herdr", "t3"} or (route == "orca" and via == "worker")


def send_checkpoint(route: str, ref: str, via: str = "", line: str = CHECKPOINT_LINE) -> str:
    """Send the fixed checkpoint line to one Session. '' when the Host took it, else why not."""
    if not can_send(route, ref, via):
        return "its app can't deliver a message"
    exe = host_bin(route)
    if not exe:
        return f"{HOSTS[route]['bin']} is not installed"
    cmd = {"herdr": [exe, "send", ref, line, "--json"],
           "t3": [exe, "thread", "send", "--json", ref, line],
           "orca": [exe, "orchestration", "send", "--to", f"dispatch:{ref}", "--subject", "weave: pause",
                    "--body", line, "--type", "status", "--json"]}[route]
    try:
        r = _run(cmd)
    except HarnessError as exc:
        return str(exc)[-200:]
    return "" if r.returncode == 0 else ((r.stderr or r.stdout).strip()[-200:] or f"exit {r.returncode}")


def main(argv: list[str]) -> int:
    if argv[:1] == ["from"]:             # a terminal in Orca was given only the name of the file with the command
        argv = T.load_json(Path(argv[1]))
    if argv[:1] == ["headless"]:
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd"); ap.add_argument("--wt"); ap.add_argument("--log"); ap.add_argument("--brief"); ap.add_argument("--minutes", type=float)
        ap.add_argument("--set", action="append", default=[]); ap.add_argument("--echo", action="store_true"); ap.add_argument("--pay", action="store_true")
        cut = argv.index("--")
        return run_headless(ap.parse_args(argv[:cut]), argv[cut + 1:])
    if argv[:1] == ["herdr-launch"]:
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd"); ap.add_argument("--wt"); ap.add_argument("--agent")
        ap.add_argument("--brief")
        cut = argv.index("--") if "--" in argv else len(argv)   # model args after `--` (argparse differs by version)
        a = ap.parse_args(argv[:cut])
        return herdr_sequence(a.wt, a.agent, T.read(Path(a.brief)), argv[cut + 1:])   # the agent's command
    print("usage: harness.py herdr-launch --wt W --agent A --brief F -- <agent command…>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    T.std()             # its output is a Session's log, which loom reads as UTF-8
    sys.exit(main(sys.argv[1:]))
