"""guard: nothing is spent beyond a subscription unless the user allows it (v0.32, ADR-0044). Standard library only.

Two guards live here. The lock goes into the user's own Claude Code settings, so it holds in every app that starts Claude
Code: it blanks what makes it bill an account, and turns full access off. The check looks, before each Session, for a key,
another provider or paid credits. Both are for one computer, not for one project:

  ~/.weave/guard.json   what the lock changed, so that taking it off puts it back; and which Harness may cost money
  ~/.weave/guard.log    each change of these, with its time

No key is ever written to either file: only its name, and the file or place it was found in.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import allowance as AL
import system
import textio as T

# What Claude Code uses before the subscription's sign-in (code.claude.com/docs, "Authentication precedence", 2026-12-31).
# An empty value counts as not set. Not CLAUDE_CODE_OAUTH_TOKEN: that is the subscription's own.
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID")
CLOUDS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_MANTLE",
          "CLAUDE_CODE_USE_ANTHROPIC_AWS", "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD")
BILLS = KEYS + CLOUDS
HELPER = "apiKeyHelper"
FULL = "disableBypassPermissionsMode"
CHECKED = ("claude-code", "codex", "antigravity")      # weave can tell whether these might charge
MEASURED = ("claude-code",)                            # and what a Session of these cost
NOBODY = "WEAVE_UNATTENDED"                            # set in every Session weave starts with nobody there
UNSURE = {"cursor": "sources disagree on whether it goes on at a price once the plan's limit is reached",
          "grok": "no way was found to read its sign-in or its credit"}
LOOK = 600               # seconds a reading of an Allowance is good for before an attended Session


class GuardError(Exception):
    pass


# ---------------------------------------------------------------- what weave remembers on this computer

def store_path() -> Path:
    return Path.home() / ".weave" / "guard.json"


def load() -> dict:
    p = store_path()
    if not p.exists():
        return {}
    try:
        d = T.load_json(p)
    except (OSError, ValueError) as exc:
        raise GuardError(f"{p} can't be read ({exc}), so weave can't tell what was allowed") from None
    return d if isinstance(d, dict) else {}


def _save(d: dict, what: str) -> None:
    p = store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    put(p, json.dumps(d, indent=1) + "\n")
    with open(p.with_suffix(".log"), "a", encoding="utf-8", newline="\n") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {what}\n")


def put(p: Path, text: str) -> None:
    """Replace a file in one step. One that is a link stays a link, and its permissions stay as they are."""
    p = Path(os.path.realpath(p))
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if p.exists():
            shutil.copymode(p, tmp)
        os.replace(tmp, p)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------- the lock

def settings_path() -> Path:
    """The user's own Claude Code settings on this computer."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def backup_path() -> Path:
    p = settings_path()
    return p.with_name(p.name + ".before-weave")


def _read(p: Path) -> tuple[dict, str]:
    """(settings, their text). ({}, "") when there is no such file."""
    if not p.exists():
        return {}, ""
    try:
        text = p.read_bytes().decode("utf-8-sig")
        d = json.loads(text) if text.strip() else {}
    except (OSError, ValueError) as exc:
        raise GuardError(f"{p} can't be read: {exc}. Nothing was changed") from None
    if not isinstance(d, dict) or any(not isinstance(d.get(k, {}), dict) for k in ("env", "permissions")):
        raise GuardError(f"{p} isn't laid out as Claude Code's settings are. Nothing was changed")
    return d, text


def _write(p: Path, d: dict, was: str) -> None:
    """In the file's own indent and line ends."""
    m = re.search(r"\n([ \t]+)\"", was)
    text = json.dumps(d, indent=(m[1] if "\t" in m[1] else len(m[1])) if m else 2, ensure_ascii=False)
    if not was or was.endswith("\n"):
        text += "\n"
    put(p, text.replace("\n", "\r\n") if "\r\n" in was else text)


def own_keys(d: dict) -> list[str]:
    """What in a settings file makes Claude Code bill an account: names, never a value."""
    env = d.get("env") if isinstance(d.get("env"), dict) else {}
    return [k for k in BILLS if env.get(k)] + ([HELPER] if d.get(HELPER) else [])


def _without(d: dict) -> dict:
    """The settings as they were before the lock. What the user changed since stays."""
    d = json.loads(json.dumps(d))
    mine = load().get("lock") or {}
    for name, x in (mine.get("set") or {}).items():
        part, _, k = name.partition(".")
        if (d.get(part) or {}).get(k) == x["to"]:
            if x["was"] is None:
                del d[part][k]
            else:
                d[part][k] = x["was"]
    for part in mine.get("made") or []:         # a part that only the lock had made
        if d.get(part) == {}:
            del d[part]
    return d


def _with(d: dict) -> tuple[dict, dict]:
    """(the settings with the lock, what it sets). With paid use allowed for Claude Code, only full access is locked off."""
    d, made = json.loads(json.dumps(d)), {}
    want = {} if allowed("claude-code") else {("env", k): "" for k in BILLS}
    want |= {("permissions", FULL): "disable", ("permissions", "defaultMode"): "auto"}
    for (part, k), v in want.items():
        was = (d.get(part) or {}).get(k)
        if was == v or k == "defaultMode" and was not in (None, "bypassPermissions"):
            continue             # there already; and the user's own choice of another mode stays
        made[f"{part}.{k}"] = {"to": v, "was": was}
        d.setdefault(part, {})[k] = v
    return d, made


def lock_state() -> str:
    """on | off | part: some of it is missing, or was changed since. Reads the settings, not what weave remembers."""
    d, _ = _read(settings_path())
    if not _with(d)[1]:
        return "on"
    return "part" if load().get("lock") else "off"


def lock_plan(on: bool) -> list[str]:
    """What putting the lock on, or taking it off, changes in the user's settings, line by line."""
    d, _ = _read(settings_path())
    new = _with(_without(d))[0] if on else _without(d)
    out = []
    for part in ("env", "permissions"):
        a, b = d.get(part) or {}, new.get(part) or {}
        out += [f"{part}.{k}: {_shown(part, a.get(k))} → {_shown(part, b.get(k))}" for k in dict.fromkeys([*a, *b]) if a.get(k) != b.get(k)]
    return out


def _shown(part: str, v) -> str:
    return "not there" if v is None else "a value" if part == "env" and v else '"" (empty)' if v == "" else json.dumps(v)


def lock(on: bool) -> list[str]:
    """Put the lock on or take it off. Returns what changed. Only on the user's yes."""
    p, store = settings_path(), load()
    d, text = _read(p)
    if on and not allowed("claude-code") and (keys := own_keys(d)):
        raise GuardError(f"{p} itself sets {', '.join(keys)}, so Claude Code bills an account. weave doesn't take your own setting out: "
                         "clear it there first, or allow paid use of Claude Code. Nothing was changed")
    done, bare, first = lock_plan(on), _without(d), not store.get("lock")
    fresh = (store.get("lock") or {}).get("fresh", not p.exists())       # the lock made the file itself
    if on:
        new, made = _with(bare)
        store["lock"] = {"file": str(p), "set": made, "made": [x for x in ("env", "permissions") if x in new and x not in bare], "fresh": fresh}
    else:
        new = bare
        store.pop("lock", None)
    if not on and fresh and not new:
        p.unlink(missing_ok=True)
    elif done:
        if on and text and first:
            shutil.copy2(p, backup_path())      # beside it, with its permissions, since it may hold a key
        _write(p, new, text)
        with contextlib.suppress(OSError):
            if not on and backup_path().read_bytes() == p.read_bytes():
                backup_path().unlink()          # everything is back, so the copy says nothing new
    _save(store, f"lock {'on' if on else 'off'}: {p}")
    return done


# ---------------------------------------------------------------- paid use, which only the user allows

def allowed(harness: str) -> bool:
    return harness in (load().get("paid") or {})


def allow(harness: str, on: bool) -> None:
    """Allow a Harness to cost money on this computer, or end that. The lock follows. Only on the user's yes."""
    store = load()
    paid = {k: v for k, v in (store.get("paid") or {}).items() if k != harness}
    if on:
        paid[harness] = {"since": time.strftime("%Y-%m-%d %H:%M")}
    _save({**store, "paid": paid}, f"paid use of {harness} {'allowed' if on else 'no longer allowed'}")
    if harness == "claude-code" and store.get("lock"):
        lock(True)


def refuse_here(environ: dict | None = None, cwd: Path | None = None) -> str:
    """Why this program may not loosen a guard, or ''. An agent the user talks to may, on their word; one that works on a Ticket,
    or with nobody there, never."""
    env = os.environ if environ is None else environ
    if env.get("WEAVE_ROLE", "orchestrator") != "orchestrator" or env.get(NOBODY):
        return "a Session that works on a Ticket can't change this; only the user can"
    here = Path(cwd or Path.cwd())
    if any((d / ".weave" / x).exists() for d in (here, *here.parents) for x in ("worker", "handover.md", "review.md", "proof.md", "brief")):
        return "this folder is a worker's; only the user can change this, in their own terminal or Session"
    return ""


# ---------------------------------------------------------------- the check before each Session

def managed_files() -> list[Path]:
    """Claude Code's computer-wide settings, which win over the lock."""
    top = {"windows": Path(os.environ.get("ProgramFiles", r"C:\Program Files"), "ClaudeCode"),
           "mac": Path("/Library/Application Support/ClaudeCode")}.get(system.NAME, Path("/etc/claude-code"))
    more = sorted((top / "managed-settings.d").glob("*.json")) if (top / "managed-settings.d").is_dir() else []
    return [top / "managed-settings.json", *more]


def _json(p: Path) -> dict:
    with contextlib.suppress(OSError, ValueError):
        d = T.load_json(p)
        return d if isinstance(d, dict) else {}
    return {}


def _toml(p: Path) -> dict:
    with contextlib.suppress(OSError, ValueError):
        return T.load_toml(p)
    return {}


def blank() -> str:
    """Claude Code's `--settings` for a Session that may use nothing but the subscription. The command line's settings win over
    the user's and a project's, so a key there isn't used either (tried 2026-12-31 with Claude Code 2.1.358)."""
    return json.dumps({"env": {k: "" for k in BILLS}, HELPER: ""})


def read(harness: str, program: str = "", now: float | None = None) -> AL.Reading:
    """What a Harness says is left of the subscription, whatever key is around."""
    return AL.read(harness, program, now, ["--settings", blank()] if harness == "claude-code" else [])


def left_out(harness: str) -> list[str]:
    """Variables weave takes out of a terminal it starts this Harness in: also with paid use allowed, as long as the subscription
    has room, since Claude Code uses a key before the subscription."""
    if harness != "claude-code":
        return []
    r = AL.last(harness) if allowed(harness) else None
    return list(BILLS) if not allowed(harness) or r and not r.error and not AL.spent(r, time.time())[0] else []


def blanked(folder: Path) -> list[str]:
    """Names the lock empties that this project's own files mention, so its programs may miss them when Claude Code starts them."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        r = subprocess.run(["git", "grep", "-hoIwE", "|".join(BILLS)], cwd=folder, capture_output=True, **T.TEXT, timeout=20)
        return sorted(set(r.stdout.split()))
    return []


def project_line(folder: Path) -> str:
    names = blanked(folder)
    return f"This project's own files mention {', '.join(names)}. With the lock on, programs that Claude Code starts here see {'it' if len(names) == 1 else 'them'} empty: " \
        "run what needs a key in your own terminal, or have it read the key from a file" if names else ""


def why_project(harness: str, folders: list[Path]) -> str:
    """Why this project's own settings might make a Harness cost money on any computer, or ''."""
    places = [x for x in found(harness, folders, {}) if any(str(f) in x for f in folders)]
    return f"it might cost money: {'; '.join(places[:4])}. Clear that in the project" if places and not allowed(harness) else ""


def may_cost(harness: str, program: str, folders: list[Path] | tuple = (), environ: dict | None = None) -> str:
    """Why weave starts no attended Session of this Harness here, or ''. One whose Allowance can't be read is used, since the
    user is there to see it."""
    if allowed(harness) or harness not in CHECKED:
        return ""
    if why := why_not(harness, folders, environ):
        return why
    now, r = time.time(), AL.last(harness)
    if not r or now - r.at > LOOK:
        AL.note(r := read(harness, program, now))
    return f"it might cost money: {r.charges}. Switch that off, or allow it: `weave settings spending allow {harness}`" if r.charges else ""


def antigravity_settings() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli" / "settings.json"


def found(harness: str, folders: list[Path] | tuple = (), environ: dict | None = None) -> list[str]:
    """Where a key, another provider or paid credits would be used by this Harness: "NAME in PLACE", never a value.
    `environ`: what the Session would inherit; {} when weave clears it."""
    env = os.environ if environ is None else environ
    folders = list(dict.fromkeys(Path(f) for f in folders))
    out = []
    if harness == "claude-code":
        files = [settings_path(), *managed_files(), *(f / ".claude" / n for f in folders for n in ("settings.json", "settings.local.json"))]
        out = [f"{k} in {p}" for p in dict.fromkeys(files) for k in own_keys(_json(p))]
        if blank := [k for k in BILLS if env.get(k)]:
            mine = _json(settings_path()).get("env")
            mine = mine if isinstance(mine, dict) else {}
            out += [f"{k} in the environment" for k in blank if mine.get(k) != ""]
    elif harness == "codex":
        home = Path(env.get("CODEX_HOME") or os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        for p in (home / "config.toml", *(f / ".codex" / "config.toml" for f in folders)):
            d = _toml(p)
            own = (d.get("profiles") or {}).get(d.get("profile")) if isinstance(d.get("profiles"), dict) else None
            d = {**d, **(own if isinstance(own, dict) else {})}
            if (x := d.get("model_provider")) and x != "openai":
                out.append(f"model_provider = {x} in {p}")
            if d.get("openai_base_url"):
                out.append(f"openai_base_url in {p}")
    elif harness == "antigravity":
        d = _json(p := antigravity_settings())
        if d.get("modelProvider") == "gemini":
            out.append(f"modelProvider = gemini in {p}")
        if d.get("useG1Credits"):
            out.append(f"useG1Credits in {p}")
    return out


def why_not(harness: str, folders: list[Path] | tuple = (), environ: dict | None = None) -> str:
    """Why a Session of this Harness might cost money though the user hasn't allowed it, or ''."""
    if allowed(harness) or not (places := found(harness, folders, environ)):
        return ""
    fix = " or put the lock on (`weave settings spending on`)" if any(x.endswith("in the environment") for x in places) and harness == "claude-code" else ""
    return f"it might cost money: {'; '.join(places[:4])}. Clear that{fix}, or allow it: `weave settings spending allow {harness}`"


# ---------------------------------------------------------------- `loom guard`: works outside a project too

LIMIT_AT = {"claude-code": "claude.ai > Settings > Usage, and for a key at platform.claude.com > Settings > Limits",
            "codex": "chatgpt.com/codex > Settings > Usage, and for a key at platform.openai.com > Settings > Limits",
            "antigravity": "one.google.com/ai/credits, and for a key in Google AI Studio's billing page"}


def lines(names: list[str], known: dict) -> list[str]:
    """What each guard does on this computer now. `names`: the Harnesses that are installed here."""
    out, app = [], f"app ({AL.PLAIN['app']})"
    if "claude-code" in names:
        try:
            st = lock_state()
        except GuardError as exc:
            st, out = "", [f"lock: {exc}"]
        if st:
            out.append({"on": f"lock: on, in {settings_path()}" + (": full access is off; keys aren't blanked, since paid use is allowed" if allowed("claude-code") else
                                                                      f": Claude Code uses no key and no full access, in any {app}"),
                        "part": f"lock: only partly there in {settings_path()} → `weave settings spending on` puts it right",
                        "off": f"lock: off, so a stray key could be used in any {app}, and an app may start Claude Code with full access → weave settings spending on"}[st])
    for n in names:
        if n not in CHECKED:
            continue
        places = found(n)
        out.append(f"{n}: paid use {'allowed since ' + load()['paid'][n]['since'] if allowed(n) else 'off'}" + (f" · found: {'; '.join(places)}" if places else ""))
    if "codex" in names and os.environ.get("CODEX_API_KEY"):
        out.append("CODEX_API_KEY is in the environment: weave leaves it out of the background Sessions it starts")
    if rest := [n for n in names if n not in CHECKED]:
        out.append(f"weave can't check {', '.join(rest)}: {'it' if len(rest) == 1 else 'they'} may use a key or credits of {'its' if len(rest) == 1 else 'their'} own, "
                   "so none is used with nobody there. Look at their settings yourself")
    return out


def summary(names: list[str]) -> dict:
    """The same in a few words, for the main computer: no path and no name of a key."""
    lock = ""
    if "claude-code" in names:
        try:
            lock = lock_state()
        except GuardError:
            lock = "unreadable"
    return {"lock": lock, "paid": sorted(n for n in names if allowed(n)), "found": sorted(n for n in names if n in CHECKED and found(n)),
            "unchecked": sorted(n for n in names if n not in CHECKED)}


def there(name: str, d: dict | None) -> str:
    """`summary` of another computer, as a line."""
    if not d:
        return f"guards on {name}: not known; its weave is older than 0.32, or only herdr reaches it"
    says = {"on": "the lock is on", "part": "the lock is only partly there", "off": "the lock is off", "unreadable": "its Claude Code settings can't be read"}
    parts = [says[d["lock"]]] if d.get("lock") in says else []
    parts += [f"paid use of {', '.join(d['paid'])} allowed"] if d.get("paid") else ["paid use off"]
    parts += [f"a key or paid credits found for {', '.join(d['found'])}"] if d.get("found") else []
    parts += [f"weave can't check {', '.join(d['unchecked'])}"] if d.get("unchecked") else []
    return f"guards on {name}: {'; '.join(parts)}" + (f" → on {name}: weave settings spending on" if d.get("lock") in ("off", "part") else "")


def command(a, names: list[str], known: dict, busy: str = "") -> None:
    """`busy`: the Unattended run that goes on here, when there is one."""
    loosens = a.off or a.paid
    if loosens and (why := refuse_here() or (f"an autorun goes on ({busy}); end it first" if busy else "")):
        raise GuardError(why)
    if a.on or a.off:
        plan = lock_plan(bool(a.on))
        what = "put the lock in" if a.on else "take the lock out of"
        if not plan and not (a.off and load().get("lock")):
            return print(f"nothing to change: the lock is {'on' if a.on else 'not there'}")
        if not a.yes:
            print(f"To {what} {settings_path()}:")
            print("\n".join(f"  {x}" for x in plan))
            if a.on:
                print("Then Claude Code uses the subscription whatever key is around, and no app can start it with full access. That also stops you "
                      "choosing full access by hand, until `weave settings spending off`. A program Claude Code starts, such as your tests, sees those names empty. "
                      "Your other settings stay as they are"
                      + (f", and a copy of the file as it is now goes to {backup_path()}." if settings_path().exists() and not load().get("lock") else "."))
                if x := project_line(Path.cwd()):
                    print(x + ".")
            return print(f"Nothing has changed. On the user's yes: weave settings spending {'on' if a.on else 'off'} --yes")
        done = lock(bool(a.on))
        return print("\n".join([f"The lock is {'on' if a.on else 'off'}, in {settings_path()}:", *(f"  {x}" for x in done)]))
    if a.paid or a.unpaid:
        name = a.paid or a.unpaid
        if name not in known:
            raise GuardError(f"no agent called {name}; there are {', '.join(known)}")
        if allowed(name) == bool(a.paid):
            return print(f"nothing to change: paid use of {name} is {'allowed' if a.paid else 'off'} already")
        if a.paid and not a.yes:
            print(f"To allow {name} to cost money on this computer: weave then starts Sessions of it with whatever sign-in, key or credits it has. "
                  "weave never stores a key, and full access stays off. In a run, and in terminals that weave opens, the subscription goes first. Anywhere else Claude Code uses a key it finds before the subscription. An autorun (weave works through approved work with nobody there) spends nothing until it gets "
                  "an amount of its own (`weave autorun now … --spend USD`).")
            print(f"Set a limit with the provider too, since only that one holds in every app: {LIMIT_AT.get(name, 'in its own account settings')}.")
            return print(f"Nothing has changed. Only when the user asked for this in the conversation: weave settings spending allow {name} --yes")
        allow(name, bool(a.paid))
        return print(f"Paid use of {name} is {'allowed' if a.paid else 'off'} on this computer." + (f" Set a limit with the provider too: {LIMIT_AT.get(name, 'in its own account settings')}." if a.paid else ""))
    print("\n".join(lines(names, known)) or "no agent is installed here")
