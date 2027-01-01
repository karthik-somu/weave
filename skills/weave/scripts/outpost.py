"""outpost: the main computer's side of a Helper (v0.31, ADR-0043). Standard library only.

An `Outpost` is one paired computer: it sends that Helper signed jobs (mail.py), reads its signs of life and its results,
and says why it can't take work now. helper.py is what runs there. The record, the order of the work and every merge stay
here. `api` is the loom module.

  ~/.weave/paired.json   each paired computer by its Machine name: the code, the way, and what the user approved for it
  ~/.weave/outposts/     what each last said, and results that are here but not collected yet
"""
from __future__ import annotations

import contextlib
import datetime as dt
import os
import platform
import re
import time
from pathlib import Path

import harness as H
import helper
import machines as MA
import mail
import pulls
import redact
import spool
import textio as T
import workspace
import wtsetup

AWAY = 2 * 3600                         # a computer that is gone this long gets its Ticket Parked
FRESH, FRESH_SLOW = 3, 20               # seconds that what it said is used again
QUIET, QUIET_SLOW = 600, 1500           # seconds without a sign of life before it counts as away
CHECK_ROOM = 300                        # what a check may take beside its commands: the timer, a worktree, the way back
ON_ITS_WAY = 900         # seconds a job may take to show up there, as in a folder that syncs slowly
RESULT_HERE = "its result is here"
WAYS = ("folder", "github", "herdr")


class OutpostError(Exception):
    pass


def paired_file() -> Path:
    return Path.home() / ".weave" / "paired.json"


def paired() -> dict:
    return mail.load(paired_file())


def cache(pair: str) -> Path:
    return Path.home() / ".weave" / "outposts" / pair


class Outpost:
    def __init__(self, loom, m: MA.Machine):
        self.loom, self.m = loom, m
        self.d = paired().get(m.name) or {}
        self.keys = mail.Keys(self.d["code"]) if self.d else None
        self._read = 0.0
        self._asked: dict[str, float] = {}         # a job → when its result was last looked for, through GitHub

    def save(self) -> None:
        mail.save(paired_file(), {**paired(), self.m.name: self.d})

    def way(self, repo=None):
        """Where the mail of one repo is. Through GitHub that is the repo itself, so nobody else's access to another matters."""
        if self.d["way"] == "folder":
            return mail.Folder(self.d["place"], self.keys.pair)
        if self.d["way"] == "herdr":
            return mail.There(self.m, self.keys.pair, self.loom.hc_lines)
        repo = repo or workspace.hub(self.loom.root)
        if not (slug := pulls.github(repo)):
            raise mail.MailError(f"{self.loom.repo_label(repo)} has no origin on GitHub, and {self.m.name} is reached through GitHub")
        return mail.GitHub(slug, self.keys.pair, Path.home() / ".weave" / "outposts" / "github.git")

    # -- what it said
    def state(self, fresh: bool = False) -> dict:
        """Its last sign of life, asked again at most every few seconds; {} when it never gave one. `trouble`: why it can't be asked."""
        if not self.d:                  # in config.toml, and never paired from here
            return {}
        f = cache(self.keys.pair) / "state.json"
        d = mail.load(f)
        now = time.time()
        if not fresh and now - max(self._read, d.get("read", 0)) < (FRESH_SLOW if self.d["way"] == "github" else FRESH):
            return d
        self._read = now
        d = {**d, "read": now, "trouble": ""}
        try:
            data = self.way().read(mail.RESULTS, mail.STATE)
            new = self.keys.unseal(mail.RESULTS, mail.STATE, data) if data else {}
            if new.get("at", 0) >= d.get("at", 0):          # an older one that someone put back says nothing
                d |= new
        except (mail.MailError, MA.MachineError) as exc:
            d["trouble"] = str(exc)
        mail.save(f, d)
        return d

    def quiet(self) -> float:
        """Seconds since its last sign of life, or since the pairing."""
        return time.time() - (self.state().get("at") or self.d.get("at") or 0)

    def sessions(self) -> int:
        """This Helper's own Session limit, from what it last reported; 1 for an older Helper that says nothing."""
        if not self.d:
            return 1
        n = self.state().get("sessions")
        return n if isinstance(n, int) and not isinstance(n, bool) and n >= 1 else 1

    def down(self) -> str:
        """Why it can't take work now, in one sentence, or ''."""
        if not self.d:
            return f"{self.m.name} isn't paired from this computer (`weave computers {self.m.name} --pair --through …`)"
        s = self.state()
        if self.d.get("off") or s.get("off"):
            return f"{self.m.name}'s Helper is turned off (`weave computers this on` there)"
        if s.get("at") and self.quiet() < (QUIET_SLOW if self.d["way"] == "github" else QUIET):
            return ""
        why = f": {s['trouble']}" if s.get("trouble") else ""
        if not s.get("at"):
            return f"{self.m.name} hasn't answered yet; run `weave computers this join` there{why}"
        return f"{self.m.name} was last heard of at {time.strftime('%Y-%m-%d %H:%M', time.localtime(s['at']))}{why}"

    def cant(self, repo) -> str:
        """Why it can't take a Ticket of this repo, though it is there, or ''."""
        name, s = MA.clone_name(repo.path), self.state()
        mine, there = (self.d.get("projects") or {}).get(name), (s.get("projects") or {}).get(name) or {}
        go = f"`weave computers {self.m.name} --go` asks you to"
        if not mine:
            return f"{self.m.name} doesn't have this project yet; {go} copy it there"
        if (cmds := standing(self.loom, repo)) != (mine["commands"], mine["setup"]):
            new = [c for c in [*cmds[0], *(x for _, x in cmds[1])] if c not in [*mine["commands"], *(x for _, x in mine["setup"])]]
            return f"{self.m.name} may not run {f'`{new[0]}`' if new else 'the setup as it is now'}: it changed since you approved it; {go} approve it"
        if there.get("why") and there.get("asked", mine["job"]) == mine["job"]:
            return f"{self.m.name} couldn't set up this project: {there['why']}"
        if not there.get("ready") or there.get("asked") != mine["job"]:
            return f"{self.m.name} is still copying this project"
        return ""

    # -- jobs
    def send(self, kind: str, repo=None, id: str = "", **body) -> str:
        """One signed job. Returns its ID. MailError when it surely didn't go; `Unsure` when it may have."""
        job = id or mail.job_id()
        name = f"job-{job}"
        data = self.keys.seal(mail.JOBS, name, {**body, "kind": kind, "id": job, "at": time.time()})
        way = self.way(repo)
        try:
            way.write(mail.JOBS, name, data)
        except mail.MailError as exc:
            if getattr(way, "_private", True):          # else it was refused before anything was written
                try:
                    way.delete(mail.JOBS, name)
                except mail.MailError:
                    raise Unsure(str(exc)) from exc
            raise
        return job

    def result(self, job: str, repo=None) -> dict | None:
        """The result of one job, kept here once it came: it is deleted on the way it took."""
        f = cache(self.keys.pair) / f"result-{job}.json"
        if d := mail.load(f):
            return d
        name = f"result-{job}"
        way = self.way(repo)
        if way.slow:
            if time.time() - self._asked.get(job, 0) < FRESH_SLOW:
                return None
            self._asked[job] = time.time()
        if not (data := way.read(mail.RESULTS, name)):
            return None
        d = self.keys.unseal(mail.RESULTS, name, data)
        mail.save(f, d)
        with contextlib.suppress(mail.MailError):
            way.delete(mail.RESULTS, name)
        return d

    def forget(self, job: str) -> None:
        (cache(self.keys.pair) / f"result-{job}.json").unlink(missing_ok=True)

    def session(self, s: dict, repo) -> tuple[str, str]:
        """(state, detail) of a Session there, as harness.session_state gives it. "unreachable": it may still be running."""
        job = s.get("ref", "")
        try:
            if self.result(job, repo):
                return "ended", RESULT_HERE
        except mail.Refused as exc:
            return "unknown", str(exc)
        except mail.MailError as exc:
            return "unreachable", str(exc)
        if why := self.down():
            return "unreachable", why
        x = (self.state().get("jobs") or {}).get(job)
        if not x:
            if self.state().get("received", 0) < stamp(s.get("dispatched", "")) + ON_ITS_WAY:       # it hasn't looked for jobs since
                return "working", f"the job is on its way to {self.m.name}"
            return "lost", f"{self.m.name} no longer knows of it"
        if x["phase"] == "got":
            return "working", x["detail"] or f"it waits for its turn on {self.m.name}"
        if x["phase"] in ("merging", "finishing") or x["fixing"]:
            return "working", f"{self.m.name} " + (self.state().get("busy") or "brings in the newest work and checks it")
        if x["state"] == "stopped":
            return "stopped", f"{x['detail']} on {self.m.name}"
        return "working", x["detail"]

    def note(self, s: dict, repo) -> tuple[str, bool]:
        """(the Session's note, whether its result is here). Until then it is only the note under way."""
        try:
            if r := self.result(s.get("ref", ""), repo):
                return result_note(r), True
        except mail.MailError:
            pass
        return ((self.state().get("jobs") or {}).get(s.get("ref", "")) or {}).get("note", ""), False


class Unsure(mail.MailError):
    """It may have arrived, so it counts as sent."""


def how_elsewhere(tid: str) -> str:
    return f"Only if the user says yes to starting it elsewhere: `echo elsewhere | weave review answer {tid} -` (what the other computer makes of it then no longer counts)"


def stamp(text: str) -> float:
    """A time from the record, as seconds."""
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def result_note(r: dict) -> str:
    """The note of a finished Session. One that can't be used says why, as a worker that stopped early would."""
    if why := r.get("error"):
        return f"NOT DONE\n\n## Problems\n{why}\n" + (f"\n## Its note\n\n{r['note']}\n" if r.get("note") else "")
    return r.get("note") or ""


# ---------------------------------------------------------------- what goes there

def standing(loom, repo) -> tuple[list[str], list[list[str]]]:
    """(the project's own check commands, its setup scripts), which the user approves for a Helper once and again when they change."""
    try:
        plan = wtsetup.load(repo.path, loom.base_of(repo), lambda _: None) if loom.rset(repo, "worktree", "setup", True) else None
    except wtsetup.SetupError:
        plan = None
    return list(loom.suite_of(repo) or []), [[a, b] for a, b in (plan.scripts if plan else [])]


def is_env(name: str) -> bool:
    last = name.rpartition("/")[2]
    return last.startswith(".env") or last.endswith(".env")


def refuse_secrets(repo: Path, shas: list[str], has: list[str], fine: list[str], who: str) -> list[str]:
    """Nothing with an `.env` file goes anywhere. Other names that look like keys go only when the user said they are no secrets."""
    names = helper.secrets_in(repo, shas, has)
    if env := [n for n in names if is_env(n)]:
        raise OutpostError(f"git tracks {', '.join(env[:3])} or did in the past, and such a file never goes to {who}. "
                           "Nothing was sent; this project stays on this computer")
    return [n for n in names if n not in fine]


def no_secret(loom, cmds: list[str], who: str) -> None:
    """A command goes as it is, since it must match the one the user approved. So one with a secret in it doesn't go."""
    if bad := [loom.clean(c) for c in cmds if loom.clean(c) != c]:
        raise OutpostError(f"`{bad[0]}` has a secret in it, so it never goes to {who}. Read it from the environment instead")


def commits_for(post: Outpost, repo, refs: dict[str, str]) -> dict:
    name = MA.clone_name(repo.path)
    has = ((post.state().get("projects") or {}).get(name) or {}).get("has") or []
    mine = (post.d.get("projects") or {}).get(name) or {}
    if new := refuse_secrets(repo.path, list(refs.values()), has, mine.get("fine") or [], post.m.name):
        raise OutpostError(f"{', '.join(new[:3])} looks like a key and is new since you approved this project for {post.m.name}. "
                           f"Nothing was sent; `weave computers {post.m.name} --go` asks you about it")
    return mail.pack_for(repo.path, refs, has)


def send_session(loom, api, t, d, text: str, files: dict[str, bytes], wt: Path) -> dict:
    """The job for one Session, ready to send: everything the Helper needs up to the merge."""
    post, repo = d.machine.post, loom.repo_of(t)
    branch, feature = loom.ticket_branch(t), loom.feature_branch(t.change)
    sha = lambda ref: api.git(repo.path, "rev-parse", ref)  # noqa: E731
    d.pushed, tip = sha(f"refs/heads/{branch}"), sha(f"refs/heads/{feature}")
    build = d.role == "implementer"
    label = H.session_title(loom.repo_label(repo), t.id, d.role)
    no_secret(loom, [*t.verify, *t.proof], post.m.name)
    refs = {MA.incoming(branch): d.pushed, f"refs/heads/{feature}": tip}
    return {
        "project": MA.clone_name(repo.path), "ticket": loom.mark(t.id), "title": label, "role": d.role, "harness": d.harness,
        "model": H.flag_model(d.model), "unattended": loom.queue is not None, "show": loom.queue.app if loom.queue is not None and loom.queue.app != "claude" else "", "minutes": loom.c("run", "session_timeout", 240),
        "command_timeout": loom.c("run", "command_timeout", 900), "brief": loom.clean(text), "files": {k: mail.b64(v) for k, v in files.items()},
        "note": api.NOTES[d.role], "branch": branch, "worktree": wt.name, "ref": MA.incoming(branch), "pushed": d.pushed, "feature": feature,
        "feature_sha": tip, "first_feature": tip, "checks": list(t.verify) if build else [], "allow": [*t.verify, *t.proof],
        "ticket_text": loom.clean(T.read(t.path, "replace")), "env": loom.stack_env(wt, repo, d.machine),
        "terminal": H.herdr_session(loom.repo_label(repo), t.id, d.role), "fine": ((post.d.get("projects") or {}).get(MA.clone_name(repo.path)) or {}).get("fine") or [], "shots": int(loom.effective("machines", "screenshots")),
        "pull": pull_for(loom, t, repo) if build else None, "commits": commits_for(post, repo, refs)}


def pull_for(loom, t, repo) -> dict | None:
    """The Ticket's pull request, for the Helper to open: only in a run whose rules have them, as on this computer."""
    if loom.queue is None or not loom.queue.rules["pull_requests"] or not pulls.wanted(loom, t, repo):
        return None
    return {"repo": pulls.github(repo), "base": loom.feature_branch(t.change), "title": loom.clean(f"{t.id}: {t.title}"), "body": loom.clean(pulls.ticket_body(loom, t))}


def send_latest(loom, api, t) -> None:
    """After a merge: each Helper that builds a Ticket of this Feature gets the Feature branch as it is now."""
    repo = loom.repo_of(t)
    ref = f"refs/heads/{loom.feature_branch(t.change)}"
    for x in loom.in_change(t.change).values():
        for role, s, m in api.far_sessions(loom, x) if x.id != t.id and loom.repo_of(x).name == repo.name else []:
            if m.helper and role == "implementer":
                with contextlib.suppress(mail.MailError, MA.MachineError, OutpostError):      # it finishes with what it has, and `bind` looks again
                    tip = api.git(repo.path, "rev-parse", ref)
                    m.post.send("latest", repo, project=MA.clone_name(repo.path), session=s["ref"], feature_sha=tip, commits=commits_for(m.post, repo, {ref: tip}))


def check(loom, api, m: MA.Machine, cmds: list[str], wt: Path, repo, sha: str, why: str, files: tuple[str, list[str]], t) -> list[dict]:
    """Run commands on a Helper and wait for what it measured. Raises, with nothing recorded, when no answer comes."""
    post, name = m.post, f"{wt.name}--{why}"
    if no := m.post.down() or m.post.cant(repo):
        raise OutpostError(f"{no}. Nothing was recorded")
    no_secret(loom, cmds, m.name)
    ref = f"refs/weave/check/{name}"
    refs = {ref: sha, **({f"{ref}--files": api.git(repo.path, "rev-parse", files[0])} if files[1] else {})}
    near = wt.with_name(name)
    loom._cf[str(near)] = loom.compose_of(wt)
    env, limit = loom.stack_env(near, repo, m), loom.c("run", "command_timeout", 900)
    job = post.send("check", repo, project=MA.clone_name(repo.path), ticket=loom.mark(t.id), ticket_text=loom.clean(T.read(t.path, "replace")), cmds=cmds,
                    ref=ref, files=[f"{ref}--files", files[1]] if files[1] else None, worktree=wt.name, env=env, command_timeout=limit,
                    commits=commits_for(post, repo, refs))
    end = time.time() + limit * len(cmds) + CHECK_ROOM + (helper.BEAT_SLOW if post.d["way"] == "github" else 0)
    try:
        while time.time() < end:
            with contextlib.suppress(mail.MailError):
                if r := post.result(job, repo):
                    post.forget(job)
                    if r.get("error"):
                        raise OutpostError(f"{m.name} didn't check it: {r['error']}. Nothing was recorded")
                    return [{**c, "on": m.name} for c in r["checks"]]
            time.sleep(float(os.environ.get("WEAVE_WAIT_POLL", "5")))
    finally:
        if env:
            loom.free_slot(env["COMPOSE_PROJECT_NAME"], machine=m.name)
    raise OutpostError(f"{m.name} sent no result of its checks in time. Nothing was recorded: run the same command again")


# ---------------------------------------------------------------- the commands: `loom frame <name> --pair | --go | --off`

def pair(loom, api, a) -> None:
    spool.need_terminal(f"weave computers {a.machine} --pair")
    name = a.machine
    way, _, place = (a.through or "").partition(":")
    if way not in WAYS or (way == "folder" and not place) or (way == "github" and place):
        raise OutpostError("say how its work travels: `--through folder:PATH` (a folder both computers see), `--through github` (this project's private repo) or "
                           "`--through herdr` (`herdr:NAME` when `hc machine ls` has it under another name)")
    if way == "folder" and not Path(place).expanduser().is_dir():
        raise OutpostError(f"{place} isn't a folder")
    if name in paired() and not spool.ask(f"{name} is paired already. Make a new code? The old one stops working"):
        print("Nothing was done")
        return
    d = {"code": mail.new_code(), "way": way, "place": str(Path(place).expanduser().resolve()) if way == "folder" else "", "at": time.time(), "off": False, "projects": {}}
    m = loom.machines.get(name) or MA.Machine(name, hc=name)
    m.helper = True
    if way == "herdr":
        m.hc = place or m.hc
        try:
            if why := MA.line_down(m, loom.hc_lines()):
                raise MA.MachineError(why)
            m.os, m.sh = MA.recognise(m)            # a PC has no `sh` of its own
        except MA.MachineError as exc:
            raise OutpostError(f"{exc}. Nothing was paired") from None
    post = Outpost(loom, m)
    post.d, post.keys = d, mail.Keys(d["code"])
    box = post.way()
    try:
        box.write(mail.JOBS, "hello", post.keys.seal(mail.JOBS, "hello", {"name": name, "main": platform.node(), "at": time.time()}))
    except mail.MailError as exc:
        raise OutpostError(f"{exc}. Nothing was paired") from None
    post.save()
    set_machine(loom, api, name, {"helper": ("true", "weave runs there too and does the work (ADR-0043)"), **({"hc": (api.json.dumps(m.hc), "its name in `hc machine ls`")} if way == "herdr" else {}),
                                   **({"os": ('"windows"', "it takes only Tickets chosen for it (ADR-0033)"), "sh": (api.json.dumps(m.sh), "Git for Windows, for its Unix tools")} if m.windows else {})})
    there = {"folder": "<the same folder, as that computer sees it>", "github": f"github:{getattr(box, 'slug', '')}", "herdr": "herdr"}[way]
    print(f"The pairing code for {name}, shown only now:\n\n    {d['code']}\n")
    print(f"On {name}, in a terminal of your own:\n  1. install weave, if it isn't there (its README says how)\n  2. weave computers this join {there}\n"
          "  3. type the code\nWhoever has the code can give that computer work, so send it to nobody.\n"
          f"Then, here: `weave computers {name}`")


def set_machine(loom, api, name: str, values: dict[str, tuple[str, str]]) -> None:
    p = loom.orch / "config.toml"
    with loom.lock():
        text = T.read(p)
        for k, (v, why) in values.items():
            text = api.toml_set(text, f"machine.{name}", k, f"{k} = {v}  {api.LOOM_MARK} {why}")
        api.tomllib.loads(text)              # never leave a config loom can't read
        workspace.put(p, text)
        loom.forget_config()
        loom.event("frame", None, machine=name)
        loom.rebuild(promote=False)


def frame(loom, api, m: MA.Machine) -> None:
    """What a paired computer says of itself, written into its entry."""
    s = m.post.state(fresh=True)
    if why := m.post.down():
        raise OutpostError(f"{why}. Nothing was written")
    tools = {h: v for h, v in (s.get("tools") or {}).items() if h in H.KNOWN}
    ver = ", ".join(f"{h} {v}".strip() for h, v in tools.items())
    set_machine(loom, api, m.name, {"harnesses": (api.json.dumps(list(tools)), ver or "none found"),
                                    **({"os": ('"windows"', "it takes only Tickets chosen for it (ADR-0033)")} if s.get("os") == "windows" else {})})
    print(f"{m.name}: its Helper answers · {s.get('system')} · weave {s.get('version')} · agents (the AI that does the work, such as Claude Code, Codex or Antigravity): {ver or 'none found (install one there and sign in)'}")
    if s.get("version") != api.LOOM_VERSION:
        print(f"note: this computer has weave {api.LOOM_VERSION}; give both the same version (`weave update` there or here)")
    where = H.HOSTS[s["app"]]["title"] if s.get("app") else ""
    is_open = [H.HOSTS[x]["title"] for x in s.get("apps") or [] if x in H.HOSTS]
    print(f"its Sessions start in {where or 'the first app that is open'} · open there now: {', '.join(is_open) or 'none of T3 Code, Orca and herdr'}")
    print("the first Session in herdr there asks whether to trust the project's folder: answer it once, in herdr")
    print("Sessions of an autorun (weave works through approved work with nobody there) there show in the app you start the run from, when it is open there; else they run in the background")
    for name, why in (s.get("refused") or {}).items():
        print(f"note: it refused {name}: {why}")
    for name, why in (s.get("left") or {}).items():
        print(f"note: it couldn't clean up after {name}: {why}")
    for r in api.repos_of(loom):
        print(f"{loom.repo_label(r)}: {m.post.cant(r) or 'ready there'}")
    if s.get("os") == "windows":
        print(f"choose its Tickets: `**Needs:** windows` or `**Machine:** {m.name}` on a Ticket, or a rule under [placement]. No other work goes there")


def go(loom, api, m: MA.Machine) -> None:
    """The user's yes to copy this project there, and to the commands that may run there."""
    spool.need_terminal(f"weave computers {m.name} --go")
    post = m.post
    if why := post.down():
        raise OutpostError(f"{why}. Nothing was sent")
    for r in api.repos_of(loom):
        label, name, base = loom.repo_label(r), MA.clone_name(r.path), loom.base_of(r)
        cmds, setup = standing(loom, r)
        no_secret(loom, [*cmds, *(x for _, x in setup)], m.name)
        tip = api.git(r.path, "rev-parse", f"refs/heads/{base}")
        fine = refuse_secrets(r.path, [tip], [], [], m.name)
        print(f"{label} → {m.name}, through {post.way(r)}: the branch {base} with its history, and later each Ticket's commits.")
        print("Commands that may run there without asking again: " + (", ".join(f"`{c}`" for c in [*cmds, *(x for _, x in setup)]) or "none of the project's own")
              + "; and the Verify and Proof lines of each Ticket you approve.")
        if ignored := local_files(r.path):
            print(f"Git ignores {', '.join(ignored[:6])} here, so they never go. If {m.name} needs them, put them in ~/.weave/keep/{name}/ there yourself.")
        if fine and not spool.ask(f"These files are in git and look like keys: {', '.join(fine[:8])}. Are they safe to copy (test keys, no real ones)?"):
            print(f"{label}: nothing was sent")
            continue
        if not spool.ask(f"Copy {label} to {m.name} and let it run those commands?"):
            print(f"{label}: nothing was sent")
            continue
        job = mail.job_id()
        old = (post.d.setdefault("projects", {})).get(name)
        post.d["projects"][name] = {"commands": cmds, "setup": setup, "fine": fine, "job": job, "at": time.time()}
        has = ((post.state().get("projects") or {}).get(name) or {}).get("has") or []
        try:
            post.send("project", r, id=job, project=name, title=label, commands=cmds, setup=setup, commits=mail.pack_for(r.path, {f"refs/heads/{base}": tip}, has),
                      email=api.git(r.path, "config", "user.email", check=False), name=api.git(r.path, "config", "user.name", check=False))
        except mail.MailError as exc:
            if old:
                post.d["projects"][name] = old
            else:
                del post.d["projects"][name]
            raise OutpostError(f"{label} wasn't sent: {exc}") from None
        post.save()
        print(f"{label}: sent. It is ready there in a minute or two, and `weave computers {m.name}` says so; until then its Tickets run here")


def local_files(repo: Path) -> list[str]:
    """Files here that git ignores and a project often needs: `.env` and its like. Names only."""
    out = MA.git_here(repo, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory").stdout.split("\0")
    return [f for f in out if f and not f.endswith("/") and f in wtsetup.secret_names([f]) and not f.endswith(redact.NOT_REAL)]


def off(loom, m: MA.Machine) -> None:
    """Turn a Helper off from here. Only that computer turns it on again."""
    post = m.post
    if not post.d:
        raise OutpostError(f"{m.name} isn't paired from this computer")
    post.d["off"] = True
    post.save()
    try:
        post.send("off")
        print(f"{m.name}: turned off; its Helper stops at its next look, within a minute or so once it is reachable")
    except mail.MailError as exc:
        print(f"{m.name}: gets no more work from here, but it couldn't be told ({exc}). `weave computers this off` there turns it off")
    print(f"To use it again: `weave computers this on` there, then `weave computers {m.name} --on` here")


def on(m: MA.Machine) -> None:
    if not m.post.d:
        raise OutpostError(f"{m.name} isn't paired from this computer")
    m.post.d["off"] = False
    m.post.save()
    print(f"{m.name}: may get work again, once `weave computers this on` was run there")
