"""Harness profiles, routing and Hosts (ADR-0018). Standard library only; loom imports this.

A Harness profile is one `[harness.<name>]` table in config.toml. loom picks a Harness per dispatch by a
fixed rule (no model) and reaches it natively, through a running Host (T3 Code, Orca, herdr), over ACP,
or by a brief the user pastes. Launch commands for outside tools live here, as data, not adapters.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

TIERS = ("deep", "standard", "fast")
ROOM = {"XS": 12_000, "S": 40_000, "M": 100_000}   # tokens of free room each Size needs (editable: [run] room)
XS_MAX_OWNS = 2

# What weave knows about each Harness. Every value is a default a profile may override.
#   bin: the CLI that shows it is installed · env: variables it sets in its own shell (Home detection)
#   native: has its own sub-agents · acp: ACP launch commands from the ACP registry, first installed wins
#   model_flag: how its CLI takes a model (ACP launch when the agent offers no model option; herdr)
#   overhead: its own system prompt and tools, in tokens (a guess you should correct)
#   one_model: sub-agents can't take a per-call model (Hermes: its delegation config decides)
KNOWN: dict[str, dict] = {
    "claude-code": {"bin": "claude", "env": ["CLAUDECODE"], "native": True, "acp": ["claude-agent-acp"],
                    "model_flag": "--model", "overhead": 20_000,
                    "models": {"deep": "opus", "standard": "sonnet", "fast": "haiku"}},
    "codex": {"bin": "codex", "env": ["CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_SANDBOX"], "native": True,
              "acp": ["codex-acp"], "model_flag": "-m", "overhead": 15_000,
              "models": {"deep": "gpt-6.3-astra", "standard": "gpt-6.2-sol", "fast": "gpt-6-luna"}},
    "opencode": {"bin": "opencode", "env": ["OPENCODE"], "native": True, "acp": ["opencode acp"],
                 "model_flag": "-m", "overhead": 10_000},
    "antigravity": {"bin": "agy", "env": [], "native": True, "acp": ["agy acp"], "model_flag": "--model",
                    "overhead": 15_000},
    "gemini": {"bin": "gemini", "env": ["GEMINI_CLI"], "native": False, "acp": ["gemini --acp"],
               "model_flag": "-m", "overhead": 15_000},
    "hermes": {"bin": "hermes", "env": ["HERMES_AGENT"], "native": True, "acp": ["hermes acp", "hermes-acp"],
               "model_flag": "-m", "overhead": 12_000, "one_model": True},
    "goose": {"bin": "goose", "env": [], "native": False, "acp": ["goose acp"], "model_flag": "", "overhead": 10_000},
    "kiro": {"bin": "kiro-cli", "env": [], "native": False, "acp": ["kiro-cli acp"], "model_flag": "", "overhead": 15_000},
    "copilot": {"bin": "copilot", "env": [], "native": False, "acp": ["copilot --acp"], "model_flag": "--model",
                "overhead": 15_000},
    "cursor": {"bin": "cursor-agent", "env": [], "native": False, "acp": ["cursor-agent acp"], "model_flag": "--model",
               "overhead": 15_000},
}
ALIASES = {"claude": "claude-code", "claudecode": "claude-code", "agy": "antigravity", "gemini-cli": "gemini"}

# Hosts: apps that run Sessions in many Harnesses. env = set in the Sessions they start; ids = the Host's
# name for each Harness (a profile's `hosts = { t3 = "..." }` overrides). T3's provider instance ids are
# unconfirmed: these are its default instance names.
HOSTS: dict[str, dict] = {
    # `t3 thread list` fails outside a T3 project even while the server runs: only this message means "down"
    "t3": {"title": "T3 Code", "bin": "t3", "env": ["T3CODE_THREAD_ID"], "probe": ["thread", "list", "--json"],
           "down": "No running T3 Code server",
           "ids": {"claude-code": "claudeAgent", "codex": "codex", "opencode": "opencode", "antigravity": "antigravity",
                   "cursor": "cursor", "kiro": "kiro"}},
    "orca": {"title": "Orca", "bin": "orca", "alt_bin": "orca-ide", "env": ["ORCA_TERMINAL_HANDLE", "ORCA_CLI_COMMAND"],
             "probe": ["status", "--json"],
             "ids": {"claude-code": "claude", "codex": "codex", "opencode": "opencode", "antigravity": "antigravity",
                     "hermes": "hermes", "copilot": "copilot", "cursor": "cursor", "goose": "goose", "kiro": "kiro"}},
    "herdr": {"title": "herdr", "bin": "herdr", "env": ["HERDR_ENV"], "probe": ["status"],
              "ids": {"claude-code": "claude", "codex": "codex", "opencode": "opencode", "antigravity": "agy",
                      "gemini": "gemini", "hermes": "hermes", "copilot": "copilot", "cursor": "cursor", "kiro": "kiro"}},
}
PROBE_TIMEOUT = 5
LAUNCH_TIMEOUT = 60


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

    def model(self, tier: str) -> str | None:
        if self.one_model and self.models:
            return next(iter(self.models.values()))
        return self.models.get(tier)

    @property
    def installed(self) -> bool:
        return bool(self.bin) and shutil.which(self.bin) is not None

    def acp_command(self) -> str:
        """The profile's ACP command if its program is installed, else ''."""
        if self.acp:
            exe = shlex.split(self.acp)[0] if self.acp.strip() else ""
            return self.acp if exe and shutil.which(exe) else ""
        return ""

    def window(self) -> str:
        return f"{self.context // 1000}k" if self.context else "unknown"


def profiles(cfg: dict) -> dict[str, Profile]:
    """Every Harness profile: [harness.*] tables, else the old [models.*] tables (read as profiles)."""
    out: dict[str, Profile] = {}
    tables = cfg.get("harness")
    legacy = not isinstance(tables, dict) or not tables
    if legacy:
        tables = {k: {"models": v} for k, v in (cfg.get("models") or {}).items() if isinstance(v, dict)}
    for raw_name, t in tables.items():
        if not isinstance(t, dict):
            continue
        name = canon(raw_name)
        k = KNOWN.get(name, {})
        acp = t.get("acp")
        if acp is None:
            acp = next((c for c in k.get("acp", []) if shutil.which(shlex.split(c)[0])), (k.get("acp") or [""])[0])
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
            hosts={h: str(v) for h, v in (t.get("hosts") or {}).items()}, legacy=legacy)
    return out


def detect_home(cfg: dict, environ: dict | None = None) -> str:
    """The Home Harness: WEAVE_HARNESS → [run] home (or the older top-level `harness`) → environment → manual."""
    env = os.environ if environ is None else environ
    if env.get("WEAVE_HARNESS"):
        return canon(env["WEAVE_HARNESS"])
    set_ = (cfg.get("run") or {}).get("home") or cfg.get("harness") or "auto"
    if set_ != "auto":
        return canon(set_)
    for name, k in KNOWN.items():
        if any(env.get(v) for v in k["env"]):
            return name
    return "manual"


def installed(cfg: dict) -> list[str]:
    """Harnesses whose CLI is on PATH (a profile's `bin` wins over the known one)."""
    out = []
    for name, k in KNOWN.items():
        b = ((cfg.get("harness") or {}).get(name) or {}).get("bin", k["bin"])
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
            return True, "context unknown (the Home Harness is assumed to fit, as before v0.13)"
        return False, "context unknown: set `context` in its profile, or run `loom rethread` to look it up"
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
           prefer: list[str] | None = None) -> Choice:
    """Filter, then rank. Returns the Harness for one dispatch, or None with the reasons nothing fits."""
    busy = busy or {}
    why: list[str] = []
    names = [canon(pinned)] if pinned else list(profs)
    ok: list[Profile] = []
    for n in names:
        p = profs.get(n)
        if not p:
            why.append(f"{n}: no such Harness profile in config.toml")
            continue
        if n != home and not p.installed and not (p.dispatch == "manual"):
            why.append(f"{n}: not installed ({p.bin or 'no CLI named'} not on PATH)")
            continue
        if not p.model(tier):
            why.append(f"{n}: no model for the {tier} tier")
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
                not (p.name == home and p.native),
                order.index(p.name) if p.name in order else len(order),
                p.name)

    best = sorted(ok, key=rank)[0]
    model = best.model(tier)
    if avoid_harness and best.name == avoid_harness:
        why.append("no other Harness can take this role, so it runs on the Implementer's"
                   + ("; same model too" if model == avoid_model else "; another model"))
    return Choice(best, model, why)


# ---------------------------------------------------------------- Hosts

def host_bin(name: str) -> str | None:
    h = HOSTS[name]
    return shutil.which(h["bin"]) or (shutil.which(h["alt_bin"]) if h.get("alt_bin") else None)


def inside_host(environ: dict | None = None) -> str | None:
    env = os.environ if environ is None else environ
    for name, h in HOSTS.items():
        if any(env.get(v) for v in h["env"]):
            return name
    return None


def host_running(name: str) -> bool:
    exe = host_bin(name)
    if not exe:
        return False
    try:
        r = subprocess.run([exe, *HOSTS[name]["probe"]], capture_output=True, text=True, timeout=PROBE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode == 0:
        return True
    down = HOSTS[name].get("down")
    return bool(down) and down not in (r.stdout + r.stderr)


def host_order(cfg: dict, environ: dict | None = None) -> list[str]:
    """The Host you're inside first, then [run] hosts (WEAVE_HOSTS overrides it); only known Hosts."""
    env = os.environ if environ is None else environ
    if "WEAVE_HOSTS" in env:
        listed = [x.strip() for x in env["WEAVE_HOSTS"].split(",") if x.strip()]
    else:
        listed = list((cfg.get("run") or {}).get("hosts", ["t3", "orca", "herdr"]))
    inner = inside_host(env)
    order = ([inner] if inner and inner in listed else []) + [h for h in listed if h != inner]
    return [h for h in order if h in HOSTS]


def host_id(host: str, p: Profile) -> str | None:
    return p.hosts.get(host) or HOSTS[host]["ids"].get(p.name)


def host_cfg(cfg: dict, host: str) -> dict:
    return ((cfg.get("host") or {}).get(host) or {})


def pick_host(cfg: dict, p: Profile, environ: dict | None = None) -> tuple[str | None, list[str]]:
    """The first running Host that can run this Harness. loom never starts a Host."""
    notes = []
    for h in host_order(cfg, environ):
        if not host_id(h, p):
            continue
        if not host_running(h):
            continue
        if h == "orca" and not host_cfg(cfg, "orca").get("allowed"):
            notes.append("Orca is running but not set up for weave: ask the user, then `loom host orca --allow`")
            continue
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

def _run(cmd: list[str], cwd: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=LAUNCH_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HarnessError(f"`{shlex.join(cmd)}` failed: {exc}") from exc


def detach(cmd: list[str], cwd: Path, log: Path, stdin_file: Path | None = None) -> int:
    """Start a process that outlives loom, output to `log`. Returns its pid."""
    log.parent.mkdir(parents=True, exist_ok=True)
    out = open(log, "ab")
    inp = open(stdin_file, "rb") if stdin_file else subprocess.DEVNULL
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=inp, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    finally:
        out.close()
        if stdin_file:
            inp.close()
    return proc.pid


def launch_t3(p: Profile, model: str, wt: Path, brief: str) -> dict:
    exe = host_bin("t3") or "t3"
    _run([exe, "project", "add", str(wt)])   # already known → harmless failure; thread start reports a real one
    r = _run([exe, "thread", "start", "--provider", host_id("t3", p) or p.name, "--model", model, "--json",
              str(wt), "-"], cwd=wt, stdin=brief)   # T3's CLI wants flags before its arguments
    if r.returncode == 2:
        return {"ok": True, "waiting": True, "out": r.stdout.strip()[-400:]}
    if r.returncode != 0:
        raise HarnessError(f"t3 thread start failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-400:]}")
    return {"ok": True, "out": r.stdout.strip()[-400:]}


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


def launch_orca(p: Profile, model: str, wt: Path, brief: str, cfg: dict) -> dict:
    exe = host_bin("orca") or "orca"
    agent = host_id("orca", p) or p.name
    if host_cfg(cfg, "orca").get("orchestration") and inside_host() == "orca":
        cmd = [exe, "orchestration", "worker-start", "--agent", agent, "--model", model,
               "--worktree", f"path:{wt}", "--prompt", brief, "--json"]
    else:
        cmd = [exe, "agent", "launch", "--agent", agent, "--worktree", f"path:{wt}", "--model", model,
               "--prompt", brief, "--json"]
    r = _run(cmd, cwd=wt)
    if r.returncode != 0:
        raise HarnessError(f"orca failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-400:]}")
    return {"ok": True, "out": r.stdout.strip()[-400:]}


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


def model_args(p: Profile, model: str) -> list[str]:
    return [p.model_flag, model] if p.model_flag and model else []


def launch_herdr(p: Profile, model: str, wt: Path, brief_file: Path, agent: str, log: Path) -> dict:
    """herdr's `agent start` blocks until the agent is ready, so the sequence runs in a detached helper."""
    cmd = [sys.executable, str(Path(__file__).resolve()), "herdr-launch", "--wt", str(wt), "--agent", agent,
           "--kind", host_id("herdr", p) or p.name, "--brief", str(brief_file), "--", *model_args(p, model)]
    return {"ok": True, "pid": detach(cmd, wt, log)}


def herdr_sequence(wt: str, agent: str, kind: str, brief: str, margs: list[str]) -> int:
    exe = host_bin("herdr") or "herdr"
    r = _run([exe, "workspace", "create", "--cwd", wt, "--label", agent, "--no-focus"])
    if r.returncode != 0:
        print(r.stdout + r.stderr)
        return 1
    try:
        res = json.loads(r.stdout)["result"]
        pane = (res.get("root_pane") or {}).get("pane_id") or (res.get("root_pane") or {}).get("id")
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        pane = None
    if not pane:
        print(f"herdr: no pane id in {r.stdout[:300]}")
        return 1
    steps = [[exe, "agent", "start", agent, "--kind", kind, "--pane", str(pane), *(["--", *margs] if margs else [])],
             [exe, "agent", "prompt", agent, brief]]
    for cmd in steps:
        r = _run(cmd)
        print(r.stdout + r.stderr)
        if r.returncode != 0:
            return 1
    return 0


def launch_acp(p: Profile, model: str, wt: Path, brief_file: Path, log: Path) -> dict:
    acp = Path(__file__).resolve().parent / "acp.py"
    log.with_suffix(".exit").unlink(missing_ok=True)   # a fresh Session: forget how the last one ended
    cmd = [sys.executable, str(acp), "--cwd", str(wt), "--command", p.acp_command(), "--model", model,
           "--brief", str(brief_file), "--exit-file", str(log.with_suffix(".exit"))]
    if p.acp_model_flag:
        cmd += ["--model-flag", p.acp_model_flag]
    return {"ok": True, "pid": detach(cmd, wt, log)}


def launch_vscode(wt: Path, brief_file: Path, log: Path) -> dict:
    exe = shutil.which("code")
    if not exe:
        raise HarnessError("VS Code's `code` command is not on PATH (VS Code: Shell Command: Install 'code')")
    _run([exe, "-n", str(wt)])
    return {"ok": True, "pid": detach([exe, "chat", "-r", "-m", "agent", "-"], wt, log, stdin_file=brief_file)}


def main(argv: list[str]) -> int:
    if argv[:1] == ["herdr-launch"]:
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd"); ap.add_argument("--wt"); ap.add_argument("--agent"); ap.add_argument("--kind")
        ap.add_argument("--brief")
        cut = argv.index("--") if "--" in argv else len(argv)   # model args after `--` (argparse differs by version)
        a = ap.parse_args(argv[:cut])
        return herdr_sequence(a.wt, a.agent, a.kind, Path(a.brief).read_text(), argv[cut + 1:])
    print("usage: harness.py herdr-launch --wt W --agent A --kind K --brief F -- [model args]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
