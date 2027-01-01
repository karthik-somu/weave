"""shown: a Session with nobody there, in the app its run was started from (v0.32). Standard library only.

An Unattended run shows its Sessions where the user started it: in T3 Code, Orca, herdr, or Claude Code's own list of
background sessions (`claude agents`). In Orca and herdr weave's own headless command runs in a terminal of the app. In T3 Code
and in Claude Code the app starts the Session, and a small program of weave's watches it (`watch`), which writes the same log and
exit file as `harness.run_headless`. So the Queue script and a Helper collect every Session in one way.

Where the app isn't open, or can't hold a Session to Auto, the Session runs in the background and `launch` says why. weave never
opens an app and never picks another one.

Since v0.34 the user can name the app (`--in`), also for a run on a Test copy. Then a run starts only when `unready` finds nothing
wrong with it. What an app is signed in to, paired with or set to is the user's: weave only asks it, and says what to do.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import allowance as AL
import guard as G
import harness as H
import hidden
import system
import textio as T

# The systems on which a test showed that a Session in the app stays in Auto and is collected (docs/proposals/v0-32.md, 3).
HOLDS = {"herdr": ("mac", "linux", "windows"), "orca": ("mac", "linux", "windows"), "t3": ("mac", "linux", "windows"),
         "claude": ("mac",)}                    # elsewhere not tried yet: the user has to trust a folder there first
THREADS = ("claude-code", "codex", "antigravity")            # the Harnesses that T3 Code's own Auto was shown to hold
LOOK = float(os.environ.get("WEAVE_LOOK") or 5)      # seconds between two looks at a Session
SURE = 2                              # looks in a row that must say the same before a Session counts as over
AWAY = 24                             # looks in a row without an answer before its app counts as closed
APPS = ("t3", "orca", "herdr")          # what `--in` takes, besides BACKGROUND
BACKGROUND = "background"
TITLES = {**{k: h["title"] for k, h in H.HOSTS.items()}, "claude": "Claude Code's background sessions"}


class NoName(H.HarnessError):
    """The app started a Session and didn't say which."""


def started_from(home: str, environ: dict | None = None) -> str:
    """The app that a run started now shows in: the one this Session is in, else Claude Code itself, else ''."""
    inner = H.inside_host(environ)
    return inner if inner in HOLDS else "claude" if home == "claude-code" else ""


def unready(app: str, folder: Path) -> tuple[str, str]:
    """What keeps every Session of the project in `folder` out of this app now, and what the user does about it. Two empty texts when nothing does."""
    name = TITLES[app]
    if system.NAME not in HOLDS[app]:
        return f"{name} hasn't passed weave's test on {system.TITLE}", "Name another app"
    if not H.host_bin(app):
        return f"{name} isn't installed", "Install it and open it"
    if not (H.host_running(app) or H.host_running(app, 30)):
        return f"{name} isn't open", "Open it"
    if app != "herdr" and _lock() != "on":
        return f"{name} needs weave's lock in your Claude Code settings", "Run `weave settings spending on`"
    if app == "t3" and (mode := H.t3_mode()) != "auto":
        return f"T3 Code's default permission is {mode}, not Auto", "Set it to Auto in T3 Code's Settings"
    if app == "orca" and H.orca_has(folder) is False:
        return "Orca doesn't have this project", "Run `weave settings apps orca --allow` in the project"
    return "", ""


def each(app: str, harness: str, paid: bool, folder: Path) -> str:
    """For one agent, before the yes: do its Sessions show in this app?"""
    untried = f"weave hasn't tried whether {TITLES[app]} keeps this project's secrets from its agents" if app == "t3" and hidden.on(folder) else ""
    builds, reviews = (why_not(app, harness, paid, builds=x) or untried for x in (True, False))
    if not builds:
        return f"{harness}: its Sessions show in {TITLES[app]}"
    if not reviews:
        return f"{harness}: only its reviews show in {TITLES[app]}. Its builds run in the background: {builds}"
    return f"{harness}: its Sessions run in the background: {builds}"


CONNECT = {"t3": "To connect it yourself, run `t3 pair` there and enter what it shows in T3 Code here: Settings, Connections, Environments, Add environment.",
           "orca": "To connect it yourself, add that computer in Orca's Settings here.",
           "herdr": "To connect it yourself, run `hc machine add` here with what ssh takes for that computer."}


def connected(app: str, copy: str, at: str, host: str) -> str:
    """One line on whether this computer's app is connected to the one that holds `copy`: ssh reaches that one as `at`, and it calls itself
    `host` ("" when that isn't known). An app that lists its computers is believed; with one that doesn't, nothing is claimed. T3 Code
    doesn't: its command lists only links, with which agents here work elsewhere, not the environments whose Sessions the user sees."""
    name, rows = TITLES[app], None if app == "t3" else H.linked(app)
    if rows is None:
        return f"weave can't see whether {name} here is connected to {copy}. {CONNECT[app]}"
    called = lambda x: {_plain(str(x.get(k) or "")) for k in ("name", "label", "title", "machineName", "host", "target")}  # noqa: E731
    # `copy` isn't looked for: the user chose that name, and another computer may have it
    hit = next((x for want in filter(None, map(_plain, (at, host))) for x in rows if want in called(x)), None)
    if hit is None:
        return f"{name} here isn't connected to {copy}: it lists {', '.join(map(H.linked_name, rows)) or 'no other computer'}. {CONNECT[app]}"
    there = H.linked_name(hit)
    state = str((hit.get("state") if app == "herdr" else "") or ("not connected" if hit.get("connected") is False else "connected"))
    return f"{name} here lists {copy}{'' if _plain(there) == _plain(copy) else f' as {there}'}, " + (
        "so look for its Sessions there." if state == "connected" else f"but isn't connected to it now ({state}).")


def _plain(name: str) -> str:
    """A computer's name as apps and ssh write it differently: `me@Mini.local` and `mini` are one. Dots stay: 10.0.1.12 isn't 10.0.11.2."""
    return re.sub(r"[^a-z0-9.:]", "", re.sub(r"\.(local|lan)$", "", name.lower().rpartition("@")[2]))


def _lock() -> str:
    try:
        return G.lock_state()
    except G.GuardError:
        return ""


def why_not(app: str, harness: str, paid: bool = False, builds: bool = False) -> str:
    """Why a Session of this Harness can't show in this app now, or ''."""
    name = TITLES[app]
    if system.NAME not in HOLDS[app]:
        return f"{name} hasn't passed weave's test on {system.TITLE}"
    if app == "claude":
        return "only Claude Code has background sessions of its own" if harness != "claude-code" else "they can't be held to an amount" if paid else ""
    if not (H.host_running(app) or H.host_running(app, 30)):          # nobody waits for it, and on a busy computer 5 s weren't enough (2026-12-31)
        return f"{name} isn't open"
    if app == "herdr":
        return ""
    if _lock() != "on":
        return f"{name} needs weave's lock in your Claude Code settings (`weave settings spending on`)"
    if app == "t3":
        if harness not in THREADS:
            return f"no test has shown that T3 Code holds {harness} to its automatic mode"
        if harness == "codex" and builds:         # tried 2026-12-31: `git commit` was refused, and T3 Code passes on no folder to allow
            return "Codex's sandbox can't commit there, so only its reviews show in T3 Code"
        if paid or G.allowed(harness):
            return "weave can't measure what a T3 Code thread costs, and paid use is allowed"
        if (mode := H.t3_mode()) != "auto":
            return f"T3 Code's default permission is {mode}, not Auto (its Settings), so its threads could do anything"
    return ""


def launch(app: str, p: H.Profile, model: str, wt: Path, brief: Path, log: Path, env: dict | None, minutes: int, common: str,
           title: str, terminal: str, paid: dict | None = None, builds: bool = False) -> dict:
    """Start one Session: in `app` when it can be there, else in the background. `show` in the result says where it went, and
    `why` why not in the app. Raises HarnessError when it couldn't be started at all."""
    paid = paid or {}
    why = why_not(app, p.name, bool(paid), builds) if app else ""
    if app in ("t3", "claude") and not why and hidden.on(wt):
        why = f"weave hasn't tried whether {TITLES[app]} keeps this project's secrets from its agents"
    if app and not why:
        try:
            if app == "herdr":
                res = H.launch_headless(p, model, wt, brief, log, env, minutes, common, terminal, **paid)
                if res.get("terminal"):
                    return {**res, "show": app}
                return {**res, "why": "herdr didn't take it"}
            if app == "orca":
                return {**in_orca(H.headless_command(p, model, wt, brief, log, env, minutes, common, **paid), wt, log, title), "show": app}
            ref = in_t3(p, model, wt, brief, title) if app == "t3" else in_claude(p, model, wt, brief, title, env)
            return {"ok": True, "pid": watched(app, ref, p, wt, log, minutes), "ref": str(log.with_suffix(".exit")), "show": app, "shown": ref}
        except H.HarnessError as exc:
            why = " ".join(str(exc).split())[-300:]
            if H.unsure(exc) or isinstance(exc, NoName):           # it may have started: a second one would work in the same folder
                asked = f"{TITLES[app]} didn't say whether it started this Session. Look there, stop it if it did, then let the Ticket go on"
                T.write(log, json.dumps({"type": "result", "is_error": False, "result": asked, "permission_denials": [{"tool_name": asked}]}) + "\n")
                T.write(log.with_suffix(".exit"), "0\n")
                return {"ok": True, "ref": str(log.with_suffix(".exit")), "show": app, "why": why}
    return {**H.launch_headless(p, model, wt, brief, log, env, minutes, common, **paid), **({"why": why} if why else {})}


def close(app: str, terminal: str) -> None:
    """The Ticket is merged: close its terminal. A thread and a session of Claude Code stay for the user to read."""
    if app == "herdr" and terminal:
        H.herdr_close(terminal)
    elif app == "orca" and terminal and (exe := H.host_bin("orca")):
        with contextlib.suppress(H.HarnessError):
            H._run([exe, "terminal", "close", "--terminal", terminal, "--json"])


# ---------------------------------------------------------------- starting one

def in_orca(cmd: list[str], wt: Path, log: Path, title: str) -> dict:
    """weave's headless command in a terminal of Orca. Orca types it into a shell, so it is only a file's name."""
    exe = H.host_bin("orca") or "orca"
    if not H.orca_sees(exe, wt, 45):              # nobody waits for it, and on a busy computer it took more than 15 (Ubuntu, 2026-12-31)
        raise H.HarnessError("Orca doesn't show this project's worktrees (`weave settings apps orca --allow` changes that)")
    f = log.with_suffix(".run")
    T.write(f, json.dumps([*cmd[2:cmd.index("--")], "--echo", *cmd[cmd.index("--"):]]))
    words = [cmd[0], cmd[1], "from", str(f)]
    line = subprocess.list2cmdline(words) if system.WINDOWS else system.join(words)
    log.with_suffix(".pid").unlink(missing_ok=True)
    try:
        r = H._run([exe, "terminal", "create", "--worktree", f"path:{wt}", "--title", title, *(["--shell", "cmd.exe"] if system.WINDOWS else []),
                    "--command", line, "--json"], cwd=wt)
    except H.HarnessError as exc:
        f.unlink(missing_ok=True)              # a terminal that opens now finds nothing to run
        time.sleep(SURE)
        if log.with_suffix(".pid").exists():
            return {"ok": True, "ref": str(log.with_suffix(".exit"))}
        raise H.HarnessError(str(exc)) from None
    if r.returncode != 0:
        raise H.HarnessError(f"orca terminal create failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}")
    return {"ok": True, "ref": str(log.with_suffix(".exit")), "terminal": H.json_find(r.stdout, "handle")}


def in_t3(p: H.Profile, model: str, wt: Path, brief: Path, title: str) -> str:
    ref = H.launch_t3(p, model, wt, T.read(brief), title).get("ref")
    if not ref:
        raise NoName("T3 Code gave no id for the thread")
    return ref


def in_claude(p: H.Profile, model: str, wt: Path, brief: Path, title: str, env: dict | None) -> str:
    """`claude --bg`. A service starts the Session, in the environment of whoever started that service first, so what it must
    and mustn't see goes in its settings (tried 2026-12-31). It refuses in a folder the user hasn't trusted."""
    s = json.loads(G.blank())
    s["env"] |= {**(env or {}), G.NOBODY: "1"}
    s["worktree"] = {"bgIsolation": "none"}            # else it would make a worktree of its own
    copy = wt / ".weave" / "session.md"
    copy.parent.mkdir(exist_ok=True)
    T.write(copy, T.read(brief))
    try:
        r = subprocess.run(system.program([p.bin, "--bg", "--name", title, *(["--model", model] if model else []), "--permission-mode", "auto", "--strict-mcp-config",
                                           "--settings", json.dumps(s), "Follow the brief in .weave/session.md from start to end."]),
                           cwd=wt, env=system.tools(AL.clean_env()), stdin=subprocess.DEVNULL, capture_output=True, **T.TEXT, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise H.HarnessError(f"claude --bg: {exc}") from exc
    said = AL.ANSI.sub("", r.stdout + r.stderr)
    if r.returncode or not (m := re.search(r"backgrounded\W+([0-9a-f]{6,})", said)):
        raise H.HarnessError("the project's folder isn't trusted in Claude Code yet: open it there once and answer its question" if "not trusted" in said else f"claude --bg: {said.strip()}")
    return m[1]


# ---------------------------------------------------------------- watching one that an app started

def watched(app: str, ref: str, p: H.Profile, wt: Path, log: Path, minutes: int) -> int:
    for f in (log.with_suffix(".exit"), log.with_suffix(".pid")):
        f.unlink(missing_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    T.write(log, "")
    cmd = [sys.executable, str(Path(__file__).resolve()), "watch", "--app", app, "--id", ref, "--harness", p.name, "--bin", p.bin, "--wt", str(wt),
           "--log", str(log), "--minutes", str(minutes)]
    T.write(log.with_suffix(".shown"), json.dumps(cmd))
    return H.detach(cmd, wt, log.with_suffix(".helper"))


def again(log: Path) -> bool:
    """The program that watched a Session is gone, but the app may still work on it: watch it again, so that no second Session
    starts in the same worktree. Where the app is gone too, the new one says so."""
    f = log.with_suffix(".shown")
    if not f.exists() or not Path((cmd := T.load_json(f))[cmd.index("--wt") + 1]).is_dir():
        return False
    log.with_suffix(".pid").unlink(missing_ok=True)
    log.touch()
    H.detach(cmd, log.parent, log.with_suffix(".helper"))
    return True


def transcript(wt: Path, session: str = "") -> tuple[str, str]:
    """(the last thing Claude Code said in this folder, the API error it is, or '') from its own record of the Session."""
    top = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    d = top / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(wt))
    files = list(d.glob(f"{session}*.jsonl")) if d.is_dir() else []
    for line in reversed(T.read(max(files, key=lambda f: f.stat().st_mtime), "replace").splitlines()) if files else []:
        with contextlib.suppress(ValueError, AttributeError, TypeError):
            e = json.loads(line)
            if e.get("type") == "assistant" and not e.get("isSidechain"):
                said = " ".join(x.get("text", "") for x in e["message"]["content"] if x.get("type") == "text").strip()
                return said, str(e.get("apiError") or ("error" if e.get("isApiErrorMessage") else ""))
    return "", ""


def look(app: str, ref: str, harness: str, wt: Path, exe: str = "claude") -> tuple[str, str]:
    """(working | done | asks | failed | away, what it said) of one Session."""
    if app == "t3":
        r = H._run([H.host_bin("t3") or "t3", "thread", "show", ref, "--messages", "1", "--json"], cwd=wt)
        try:
            d = json.loads(r.stdout)
            th, last = d["thread"], [m for m in d.get("messages") or [] if m.get("role") == "assistant"]
        except (ValueError, KeyError, TypeError):
            return "away", " ".join((r.stderr or r.stdout).split())[-200:]
        st, text = str(th.get("status") or "").lower(), str(last[-1].get("text") or "") if last else ""
        if (th.get("runtimeMode") or "auto") != "auto":
            return "asks", f"its thread runs in {th['runtimeMode']}, not in Auto. Stop it in T3 Code, and set the project's permission to Auto"
        if (th.get("pendingRequestCount") or 0) > 0:
            return "asks", f"it asks something in T3 Code, in the thread \u201c{th.get('title')}\u201d"
        if st in H.T3_WORKING or not st:
            return "working", text
        said, wrong = transcript(wt) if harness == "claude-code" else ("", "")
        if wrong or st in H.T3_ENDED:
            err = d.get("error")
            return "failed", said if wrong else str(err.get("message") if isinstance(err, dict) else err or text or f"its thread is {st}")
        return "done", text
    r = H._run([exe, "agents", "--json", "--all", "--cwd", str(wt)], cwd=wt)
    try:
        x = next((a for a in json.loads(r.stdout) if a.get("id") == ref), None)
    except (ValueError, AttributeError, TypeError):
        return "away", " ".join((r.stderr or r.stdout).split())[-200:]
    if not x:
        return "away", "Claude Code no longer lists it"
    said, wrong = transcript(wt, x.get("sessionId") or ref)
    st = x.get("state")
    if st == "blocked":              # the same word for a limit and for a question; only its record tells them apart
        return ("failed", said) if wrong else ("asks", f"it asks something: `claude attach {ref}` shows it")
    return ("failed", said) if wrong and st != "working" else ("done", said) if st == "done" else ("failed", said or f"it is {st}") if st in ("stopped", "failed") else ("working", said)


def watch(a) -> int:
    """Until the Session is over. Writes what `treadle.ended` reads."""
    log, wt, end = Path(a.log), Path(a.wt), time.time() + 60 * a.minutes
    T.write(log.with_suffix(".pid"), json.dumps({"pid": os.getpid(), "born": system.born(os.getpid())}))
    with open(log, "a", encoding="utf-8", newline="\n") as out:
        def write(**d) -> None:
            out.write(json.dumps(d, ensure_ascii=False) + "\n")
            out.flush()
        write(type="shown", app=a.app, id=a.id)
        before, same, heard = "", 0, ""
        while True:
            try:
                st, said = look(a.app, a.id, a.harness, wt, a.bin)
            except H.HarnessError as exc:
                st, said = "away", str(exc)
            if st == "working" and time.time() > end:
                st, same = "late", SURE
            same = same + 1 if st == before else max(1, same if st == "late" else 1)
            before = st
            if st == "working" and said != heard:
                write(type="said", text=said)
                heard = said
            if st == "late" or st != "working" and same >= (AWAY if st == "away" else SURE):
                break
            time.sleep(LOOK)
        if st == "late" and a.app == "t3":                  # its command line has no way to end a thread
            st, said = "asks", f"it has run for {a.minutes:g} minutes in T3 Code, and weave can't end a thread there. Stop it yourself"
        elif a.app == "claude" and st in ("late", "asks", "failed"):          # it would wait for good; its talk stays readable
            with contextlib.suppress(H.HarnessError):
                H._run([a.bin, "stop", a.id])
        write(type="result", is_error=st in ("failed", "away", "late"), result=said,
              permission_denials=[{"tool_name": said}] if st == "asks" else [])
    T.write(log.with_suffix(".exit"), {"done": "0", "asks": "0", "late": "124"}.get(st, "1") + "\n")
    log.with_suffix(".pid").unlink(missing_ok=True)
    H.kick()
    return 0


# ---------------------------------------------------------------- reading a log while it grows

def lines(text: str) -> list[str]:
    """A Session's log as a person reads it: what it said, and each tool it used."""
    out = []
    for x in text.splitlines():
        try:
            d = json.loads(x)
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            out += [AL.ANSI.sub("", x)] if x.strip() else []
            continue
        if d.get("type") == "said":
            out.append(d.get("text") or "")
        elif d.get("type") == "shown":
            out.append(f"it shows in {TITLES.get(d.get('app'), 'its app')}")
        elif d.get("type") == "result":
            out.append(f"ended: {str(d.get('result') or '').strip()}")
        elif d.get("type") == "assistant":
            for c in (d.get("message") or {}).get("content") or []:
                if c.get("type") == "text" and c["text"].strip():
                    out.append(c["text"].strip())
                elif c.get("type") == "tool_use":
                    i = c.get("input") or {}
                    out.append(f"  \u2192 {c.get('name')} {str(i.get('command') or i.get('file_path') or i.get('pattern') or i.get('description') or '').splitlines()[:1] or ''}".replace("['", "").replace("']", "")[:200])
    return out


def follow(log: Path, clean, every: float = 1.0) -> None:
    """Print a log as it grows, until its Session is over. Ctrl+C stops the looking, not the Session."""
    at, rest = 0, b""
    with contextlib.suppress(KeyboardInterrupt):
        while True:
            over = log.with_suffix(".exit").exists() or not log.exists()
            if log.exists():
                with open(log, "rb") as f:
                    f.seek(at)
                    new = f.read()
                at += len(new)
                whole, _, rest = (rest + new).rpartition(b"\n")
                if over:
                    whole, rest = whole + b"\n" + rest, b""
                for x in lines(whole.decode("utf-8", "replace")):
                    print(clean(x), flush=True)
            if over:
                return
            time.sleep(every)


def command(rows: list[tuple[str, Path]], which: str, clean) -> None:
    """`loom watch [TICKET]`: list what runs, or show one live. `rows` are (its title, its log)."""
    hits = [r for r in rows if which.lower() in r[0].lower()] if which else rows
    if len(hits) == 1:
        print(f"{hits[0][0]} (Ctrl+C stops the looking, not the Session)")
        return follow(hits[0][1], clean)
    print("Nothing runs in the background here" + (f" for {which}" if which and rows else "") if not hits else "Name one of these: " + ", ".join(r[0] for r in hits))


if __name__ == "__main__":
    T.std()
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["watch"])
    for x in ("--app", "--id", "--harness", "--bin", "--wt", "--log"):
        ap.add_argument(x)
    ap.add_argument("--minutes", type=float)
    sys.exit(watch(ap.parse_args()))
