"""allowance: what each subscription has left, and when it resets (v0.29, ADR-0039). Standard library only.

An Allowance is read by asking the Harness's own program, which costs no tokens. Windows are told apart by their length,
never by position. What is read is kept in `~/.weave/allowances.json`, only to measure how much of the week one short window
uses. In an Unattended run a Harness whose Allowance can't be read isn't used, and one that might charge only within the amount
the user gave that run (v0.32, ADR-0044). Nothing here needs loom.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fnmatch
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import system
import textio as T
import workspace

# the new words of v0.34 (section 5 of its proposal), each with what stands beside it where it comes up first
PLAIN = {
    "autorun": "weave works through approved work with nobody there",
    "plan limit": "what is left of your subscription until it resets",
    "agent": "the AI that does the work, such as Claude Code, Codex or Antigravity",
    "app": "the window you see agents work in, such as T3 Code, Orca or herdr",
    "group of repos": "one folder over several git repos that belong together",
    "waiting for your review": "merged into the Feature branch already, and you can still reject it",
    "waiting for your answer": "stopped at a question only you can answer; the rest goes on",
}
HOUR = 3600
READ_TIMEOUT = 60
SHORT = 24 * 60          # minutes: a window up to a day long caps how fast the long one can be used
ROOM = 5                 # percent of a short window that must be left before a Session is started in it
SHARE = {"claude-code": 13.0}   # percent of the week one full short window used on a Claude Pro plan (2026-12-25)
MIN_SHORT = 30           # points of a short window seen before the measured share replaces the one above
KEEP = 12                # short windows remembered per Harness
# what makes a Harness bill an account instead of using the subscription's sign-in
PAID_ENV = ("ANTHROPIC_*", "CLAUDE_CODE_USE_*", "AWS_BEARER_TOKEN_BEDROCK", "OPENAI_*", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN",
            "GEMINI_*", "GOOGLE_API_KEY", "GOOGLE_GENAI_*", "XAI_*", "GROK_CODE_XAI_API_KEY", "OPENROUTER_*", "MISTRAL_API_KEY", "DEEPSEEK_API_KEY",
            "GROQ_API_KEY")
# what would make a new Session pass as the one that started it
SESSION_ENV = ("CLAUDECODE", "CLAUDE_CODE_*", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_AGENT_SDK_*", "AI_AGENT", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
               "CODEX_SANDBOX*", "GROK_SESSION_ID", "ANTIGRAVITY_*", "CURSOR_AGENT", "GEMINI_CLI", "PI_CODING_AGENT")


def leave_out(environ: dict | None = None, keys: bool = False) -> list[str]:
    """Names in the environment that a Harness started for an Unattended run must not see. `keys`: it may see the user's own keys."""
    out = SESSION_ENV if keys else PAID_ENV + SESSION_ENV
    return sorted(k for k in (os.environ if environ is None else environ) if any(fnmatch.fnmatchcase(k, p) for p in out)
                  and not (keys and k.startswith("CLAUDE_CODE_USE_")))


def clean_env(environ: dict | None = None, keys: bool = False) -> dict[str, str]:
    env = dict(os.environ if environ is None else environ)
    for k in leave_out(env, keys):
        del env[k]
    return env


@dataclass
class Window:
    minutes: int
    used: float                 # percent
    resets: float               # seconds since 1970; 0 when it isn't said
    scope: str = ""             # the models it covers, when not all

    @property
    def short(self) -> bool:
        return self.minutes <= SHORT

    @property
    def name(self) -> str:
        n = {300: "5-hour", 1440: "daily", 10080: "weekly"}.get(self.minutes) or \
            (f"{self.minutes // 1440}-day" if self.minutes >= 1440 else f"{self.minutes // 60}-hour")
        return n + (f" ({self.scope})" if self.scope else "")


@dataclass
class Reading:
    harness: str
    windows: list[Window] = field(default_factory=list)
    charges: str = ""           # why using it might cost money, as far as can be told
    error: str = ""             # why it couldn't be read
    refused: bool = False       # it says itself that nothing more may be used now
    at: float = 0.0

    def long(self) -> Window | None:
        return max((w for w in self.windows if not w.short and not w.scope), key=lambda w: w.minutes, default=None) or \
            max((w for w in self.windows if not w.short), key=lambda w: w.minutes, default=None)

    def quick(self) -> Window | None:
        return min((w for w in self.windows if w.short and not w.scope), key=lambda w: w.minutes, default=None)


# ---------------------------------------------------------------- reading what each program says

MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
DAYS = {d: i for i, d in enumerate("mon tue wed thu fri sat sun".split())}
WHEN = re.compile(r"(?:\bresets?|\btry again)\s+(?:in\s+(?P<in>(?:\d+\s*[dhm][a-z]*[ ,]*)+)|(?:at\s+)?(?:(?P<mon>[A-Za-z]{3})[a-z]*\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(?P<year>\d{4}))?(?:,?\s+at)?\s+"
                  r"|(?P<wday>[A-Za-z]{3})[a-z]*\s+(?:at\s+)?)?(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>[ap]m))(?:\s*\((?P<tz>[A-Za-z_/+\-0-9]+)\))?", re.I)


def when(text: str, now: float) -> float:
    """The moment in `resets Jan 3, 2027 at 2pm (Asia/Singapore)`, `resets Mon 12:00am`, `will reset at 3pm`, `try again at 3:14 PM`
    or `try again at Dec 28th, 2026 3:14 PM`; 0 when there is none."""
    if m := re.search(r"limit reached\|(\d{10})\b", text):     # older Claude Code: seconds since 1970
        return float(m[1])
    m = WHEN.search(text)
    if not m:
        return 0.0
    if m["in"]:
        return now + sum(int(n) * {"d": 24 * HOUR, "h": HOUR, "m": 60}[u.lower()] for n, u in re.findall(r"(\d+)\s*([dhm])", m["in"], re.I))
    zone = system.zone(m["tz"]) if m["tz"] else None      # one this computer doesn't know is read as local time
    here = dt.datetime.fromtimestamp(now, zone) if zone else dt.datetime.fromtimestamp(now)
    at = here.replace(hour=int(m["h"]) % 12 + (12 if m["ap"].lower() == "pm" else 0), minute=int(m["m"] or 0), second=0, microsecond=0)
    try:
        if m["mon"]:
            at = at.replace(year=int(m["year"] or here.year), month=MONTHS[m["mon"].lower()], day=int(m["day"]))
            if not m["year"] and at < here - dt.timedelta(days=180):
                at = at.replace(year=here.year + 1)
        elif m["wday"]:
            at += dt.timedelta(days=(DAYS[m["wday"].lower()] - here.weekday()) % 7)
            at += dt.timedelta(days=7 if at < here else 0)
        elif at < here:
            at += dt.timedelta(days=1)
    except (KeyError, ValueError):
        return 0.0
    return at.timestamp()


def parse_claude(text: str, now: float) -> Reading:
    r = Reading("claude-code", at=now)
    for line in text.splitlines():
        m = re.match(r"\s*Current (session|week)(?: \(([^)]*)\))?\s*:\s*(\d+(?:\.\d+)?)% used", line)
        if m:
            scope = "" if m[1] == "session" or (m[2] or "all models").lower() == "all models" else m[2]
            size = re.search(r"of (\d+)h\b", line)
            minutes = (int(size[1]) * 60 if size else 300) if m[1] == "session" else 7 * 1440
            r.windows.append(Window(minutes, float(m[3]), when(line, now), scope))
        elif re.search(r"\b(usage credits|extra usage)\b", line, re.I) and not re.search(r"\b(off|disabled|not enabled|turn on|enable)\b", line, re.I):
            r.charges = "paid usage credits look switched on (Claude's Settings > Usage)"
        elif re.search(r"\bAPI (key|usage billing|billing)\b", line, re.I) and "subscription" not in line.lower():
            r.charges = "it is signed in with an API key, not a subscription"
    if not r.windows and not r.charges:
        r.error = "`claude -p /usage` said nothing loom can read"
    return r


def parse_codex(limits: dict, account: dict, now: float) -> Reading:
    r = Reading("codex", at=now)
    lim = (limits.get("rateLimitsByLimitId") or {}).get("codex") or limits.get("rateLimits") or {}
    for w in (lim.get("primary"), lim.get("secondary")):
        if isinstance(w, dict) and w.get("windowDurationMins"):
            r.windows.append(Window(int(w["windowDurationMins"]), float(w.get("usedPercent") or 0), float(w.get("resetsAt") or 0)))
    credits_ = lim.get("credits") or {}
    if str((account.get("account") or {}).get("type", "")).lower() == "apikey":
        r.charges = "it is signed in with an API key, not a subscription"
    elif credits_.get("hasCredits") or credits_.get("unlimited"):
        r.charges = "the account has paid credits, which Codex uses once the plan's limit is reached"
    r.refused = limits.get("ordinaryUsageAllowed") is False or bool(lim.get("rateLimitReachedType"))
    if not r.windows and not r.charges:
        r.error = "Codex gave no limits"
    return r


def parse_antigravity(d: dict, now: float) -> Reading:
    r = Reading("antigravity", at=now)
    sizes = {"weekly": 10080, "daily": 1440, "5h": 300, "five_hour": 300, "5-hour": 300}
    groups = (((d.get("command") or {}).get("data") or {}).get("groups")) or []
    for g in groups:
        for b in g.get("buckets") or []:
            if (n := sizes.get(str(b.get("window", "")).lower())) and isinstance(b.get("remaining_fraction"), (int, float)):
                at = 0.0
                with contextlib.suppress(ValueError):
                    at = dt.datetime.fromisoformat(str(b.get("reset_time", "")).replace("Z", "+00:00")).timestamp()
                r.windows.append(Window(n, round(100 * (1 - b["remaining_fraction"]), 1), at, "" if len(groups) == 1 else str(g.get("name", ""))))
    if not r.windows:
        r.error = "`agy usage` gave no limits"
    return r


def _ask(cmd: list[str]) -> str:
    q = subprocess.run(system.program(cmd), stdin=subprocess.DEVNULL, capture_output=True, **T.TEXT, timeout=READ_TIMEOUT, env=clean_env(), cwd=Path.home())
    return q.stdout


def _codex(exe: str) -> tuple[dict, dict]:
    """(limits, account) from `codex app-server`: one JSON message per line."""
    p = system.start([exe, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_env(), cwd=Path.home())
    end, lines = time.time() + READ_TIMEOUT, queue.Queue()

    def listen() -> None:         # a pipe can't be waited on with a time limit on Windows
        for line in p.stdout:
            lines.put(line)
        lines.put(None)
    ear = threading.Thread(target=listen, daemon=True)
    ear.start()

    def send(**m) -> None:
        p.stdin.write(json.dumps(m).encode() + b"\n")
        p.stdin.flush()

    def answer(i: int) -> dict:
        with contextlib.suppress(queue.Empty):
            while (line := lines.get(timeout=max(0.0, end - time.time()))) is not None:
                with contextlib.suppress(ValueError):
                    m = json.loads(line)
                    if isinstance(m, dict) and m.get("id") == i and "method" not in m:
                        return m
        return {}
    try:
        send(id=1, method="initialize", params={"clientInfo": {"name": "weave", "title": None, "version": "0"}})
        if not answer(1):
            return {}, {}
        send(method="initialized")
        send(id=2, method="account/rateLimits/read")
        limits = answer(2).get("result") or {}
        send(id=3, method="account/read", params={})
        return limits, answer(3).get("result") or {}
    finally:
        system.end_tree(p, hard=True)
        p.wait()
        ear.join(5)
        for f in (p.stdin, *([] if ear.is_alive() else [p.stdout])):
            with contextlib.suppress(OSError):
                f.close()


CAN_READ = {"claude-code": "claude", "codex": "codex", "antigravity": "agy"}


def read(harness: str, program: str = "", now: float | None = None, more: list[str] | tuple = ()) -> Reading:
    """Ask one Harness, with `more` on its command line. Never raises: what can't be read says why."""
    now = time.time() if now is None else now
    if harness not in CAN_READ:
        return Reading(harness, error="weave knows no way to read it", at=now)
    exe = shutil.which(program or CAN_READ[harness])
    if not exe:
        return Reading(harness, error="not installed", at=now)
    try:
        if harness == "claude-code":
            return parse_claude(_ask([exe, "-p", "/usage", "--no-session-persistence", *more]), now)
        if harness == "codex":
            return parse_codex(*_codex(exe), now)
        return parse_antigravity(json.loads(_ask([exe, "usage", "--json"])), now)
    except (OSError, ValueError, subprocess.TimeoutExpired, AttributeError, TypeError) as exc:
        return Reading(harness, error=f"it couldn't be read ({type(exc).__name__})", at=now)


# ---------------------------------------------------------------- a Session that was refused

# Each Harness's own words, at the start of its message: a Session that only writes about limits isn't stopped by one.
OWN = {
    # Claude Code's docs, "Error reference", and the older "Claude AI usage limit reached"
    "claude-code": re.compile(r"(?:You.ve hit your (?:[\w.-]+ ){0,3}limit(?=\s*(?:$|[.,|\u00b7\u2219\u2022(]))|(?:Claude (?:AI )?)?usage limit reached\b|You.re out of (?:usage credits|extra usage)\b)", re.I),
    # codex-rs/protocol/src/error.rs, read on 2026-12-28; `codex exec` prints it after "ERROR:"
    "codex": re.compile(r"(?:You.ve hit your usage limit(?=\s*(?:$|[.,]|for\b|or\b))|Quota exceeded\.|Your workspace is out of credits\.|You hit your spend cap)", re.I),
}
# one whose words weave hasn't seen: a short last line that is about a limit and nothing else
ANY = re.compile(r"(?:You.ve (?:hit|reached) your (?:[\w.-]+ ){0,3}(?:limit|quota)|(?:[\w.-]+ ){0,3}(?:usage|rate|session|weekly|daily) limit (?:reached|exceeded)|(?:[\w.-]+ ){0,2}quota (?:exceeded|exhausted|reached))\b", re.I)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
FULL = 90                # percent used from which a refusal is believed: readings are whole numbers and a little late


def limit_hit(text: str, now: float, harness: str) -> tuple[str, float] | None:
    """(what it said, when it resets or 0) when the last thing a stopped Session's Harness said is that a limit is reached.
    `text`: Claude Code's own result message, or the end of another Harness's log."""
    text = ANSI.sub("", text).strip()
    if harness == "claude-code":
        said = [text] if len(text) <= 400 else []
    else:
        lines = [x.strip() for x in text[-6000:].splitlines() if x.strip()]
        if harness == "codex":
            said = [m[1] for x in lines if (m := re.match(r"(?:\[[^\]]*\]\s*)?ERROR:\s*(.+)", x))][-1:]
        else:
            said = [x for x in (re.sub(r"^(?:\[[^\]]*\]\s*)?(?:error:\s*)?", "", y, flags=re.I) for y in lines[-3:]) if len(x) <= 200]
    for x in said:
        if OWN.get(harness, ANY).match(x):
            return " ".join(x.split())[:240], when(x, now)
    return None


def agrees(r: Reading, now: float) -> float | None:
    """What the Allowance says of a refusal: None when nothing of it is used up, else when what is used up resets (0: not said)."""
    full = [w.resets for w in r.windows if w.used >= FULL and (not w.resets or w.resets > now)]
    return max(full) if full else 0.0 if r.refused else None


# ---------------------------------------------------------------- may it be used, and which one first

def spent(r: Reading, now: float, model: str = "", reserve: float = 0) -> tuple[str, float]:
    """(why it can't take a Session now, until when) or ("", 0). A window whose reset has passed counts as empty."""
    for w in sorted(r.windows, key=lambda w: -w.resets):
        if w.scope and w.scope.lower() not in model.lower():
            continue
        if w.resets and w.resets <= now:
            continue
        if w.used >= 100 - max(reserve, ROOM if w.short else 1):
            return f"its {w.name} plan limit is at {w.used:g}%" + (f", and {reserve:g}% is kept for you" if reserve else ""), w.resets
    return ("it says its limit is reached", 0) if r.refused else ("", 0)


def lapsing(r: Reading, now: float, reserve: float = 0) -> float:
    """How pressing it is to use this one: percent left of its longest window, for each hour until that resets."""
    w = r.long() or r.quick()
    if not w or not w.resets:
        return 0.0
    left = 100.0 if w.resets <= now else max(0.0, 100 - reserve - w.used)
    return left / max(1.0, (w.resets - now) / HOUR)


def latest_start(r: Reading, share: float | None, now: float, margin: float = 3, reserve: float = 0, need: float | None = None) -> float | None:
    """The last moment to begin and still use what is left of the long window: windows needed x their length, before its reset.
    `need`: percent of the long window the queued work takes, when that is known. None: no reason to wait, or no way to tell."""
    long, quick = r.long(), r.quick()
    if not long or not long.resets or long.resets <= now:
        return None
    left = max(0.0, 100 - reserve - long.used)
    if need is not None:
        left = min(left, need)
    if quick and share:
        hours = math.ceil(left / share) * quick.minutes / 60
    else:                      # nothing caps how fast it can be used: its last day is enough
        hours = 24
    return long.resets - (hours + margin) * HOUR


# ---------------------------------------------------------------- the words of an answer

def explain(text: str, said: set[str]) -> str:
    """`text` with the explanation beside each word of `PLAIN` that no earlier part of the answer had, which `said` collects,
    and without an explanation that an earlier part had.
    A word in a command, such as `weave autorun`, is left as it is. So are "agent" and "app": a Ticket's title may mean
    something else by them, so weave's own texts write their explanations out."""
    for word, why in PLAIN.items():
        if word in said:
            text = text.replace(f" ({why})", "")
        elif why in text:
            said.add(word)
        if word in said or word in ("agent", "app"):
            continue
        for m in re.finditer(rf"(?<!weave )(?<![\w/-]){word}s?\b(?![\w/-])", text):
            if text.count("`", 0, m.start()) % 2 == 0:
                said.add(word)
                text = f"{text[:m.end()]} ({why}){text[m.end():]}"
                break
    return text


def explained(lines: list[str]) -> list[str]:
    """The lines of one answer, each new word explained where it comes up first."""
    said: set[str] = set()
    return [explain(x, said) for x in lines]


@contextlib.contextmanager
def explaining():
    """The same for an answer that is printed bit by bit."""
    out, said = sys.stdout, set()

    class Out:
        def __getattr__(self, name: str):
            return getattr(out, name)

        def write(self, text: str) -> int:
            out.write(explain(text, said))
            return len(text)

    with contextlib.redirect_stdout(Out()):
        yield


# ---------------------------------------------------------------- how much of the week one short window uses, measured

def store_path() -> Path:
    return Path.home() / ".weave" / "allowances.json"


def _load() -> dict:
    with contextlib.suppress(OSError, ValueError):
        d = T.load_json(store_path())
        return d if isinstance(d, dict) else {}
    return {}


def _save(d: dict) -> None:
    """Not being able to keep a reading is never a reason for a command to fail: on Windows another process can hold the file."""
    p = store_path()
    with contextlib.suppress(OSError):
        p.parent.mkdir(parents=True, exist_ok=True)
        workspace.put(p, json.dumps(d, indent=1))


def note(r: Reading) -> None:
    """Remember a reading: the first and last one of each short window, which is what the share is measured from."""
    d = _load()
    mine = d.setdefault(r.harness, {})
    if r.windows or r.charges:
        mine["last"] = asdict(r)
    q, w = r.quick(), r.long()
    if q and w and q.resets and w.resets:
        spans = mine.setdefault("spans", [])
        s = spans[-1] if spans else None
        near = lambda a, b: abs(a - b) < 600  # noqa: E731  (a reset time moves by a few seconds between readings)
        if not s or not near(s["reset"], q.resets) or not near(s["week_reset"], w.resets) or q.used < s["short"][1]:
            spans.append({"reset": q.resets, "week_reset": w.resets, "short": [q.used, q.used], "week": [w.used, w.used]})
        else:
            s["short"][1], s["week"][1] = q.used, w.used
        mine["spans"] = spans[-KEEP:]
    _save(d)


def last(harness: str) -> Reading | None:
    """The latest reading that said something."""
    d = (_load().get(harness) or {}).get("last")
    return Reading(**{**d, "windows": [Window(**w) for w in d["windows"]]}) if d else None


def share_of(harness: str) -> tuple[float | None, bool]:
    """(percent of the long window one full short window uses, was it measured here)."""
    spans = (_load().get(harness) or {}).get("spans") or []
    short, week = (sum(s[k][1] - s[k][0] for s in spans) for k in ("short", "week"))
    if short >= MIN_SHORT and week > 0:
        return round(100 * week / short, 1), True
    return SHARE.get(harness), False


COSTS = 3        # builds of a Size seen before its cost is trusted


def note_cost(harness: str, size: str, week: float) -> None:
    """Percent of the long window one Ticket of a Size took, when nothing else ran beside it."""
    d = _load()
    seen = d.setdefault(harness, {}).setdefault("sizes", {}).setdefault(size, [])
    seen.append(round(max(0.0, week), 1))
    d[harness]["sizes"][size] = seen[-KEEP:]
    _save(d)


def need_for(harness: str, sizes: list[str]) -> float | None:
    """Percent of the long window these Tickets should take, or None while one of their Sizes isn't known. Readings are whole
    percents, so each Ticket counts one more."""
    seen = (_load().get(harness) or {}).get("sizes") or {}
    if not sizes or any(len(seen.get(s, [])) < COSTS for s in sizes):
        return None
    return sum(max(seen[s]) + 1 for s in sizes)


def clock(at: float) -> str:
    return dt.datetime.fromtimestamp(at).strftime("%a %d %b %H:%M") if at else "an unknown time"


def describe(r: Reading, now: float) -> list[str]:
    if r.error:
        return [f"{r.harness}: not known: {r.error}. So it isn't used with nobody there"]
    out = [f"{r.harness}: {w.name} {w.used:g}% used" + (f", resets {clock(w.resets)}" if w.resets else "") for w in sorted(r.windows, key=lambda w: w.minutes)]
    share, measured = share_of(r.harness)
    if share and r.quick() and r.long():
        out.append(f"{r.harness}: one full {r.quick().name} window is about {share:g}% of the {r.long().name} one"
                   + ("" if measured else " (measured once on a Claude Pro plan; loom replaces it as it sees more of your own use)"))
    if r.charges:
        out.append(f"{r.harness}: might cost money: {r.charges}")
    return out
