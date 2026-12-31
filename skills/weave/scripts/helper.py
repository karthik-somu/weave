"""helper: weave on a computer that works for the user's main computer (v0.31, ADR-0043). Standard library only.

No model runs here. That computer's own timer starts `loom heddle --step` every minute; one step reads the signed jobs,
brings its Sessions a step further (up to this computer's limit at once), and sends back what it found. It chooses no Ticket, merges none into a Feature
branch, and runs a command only when the user approved it: for the project, or in the approved Ticket.

  ~/.weave/helper/pair.json      the pairing: its code, where the mail is, which app starts the Sessions, on or off
  ~/.weave/helper/ledger.json    every job taken, by ID, so that none is done twice
  ~/.weave/helper/jobs/          the jobs under way, one file each
  ~/.weave/helper/out/           results on their way, kept until they are sent
  ~/.weave/helper/projects.json  the projects copied here, with their approved commands
  ~/.weave/keep/<project>/       files git ignores that the project needs here; the user puts them there
  ~/.weave/mail/                 the mail itself, when the main computer comes through herdr
`api` is the loom module.
"""
from __future__ import annotations

import contextlib
import getpass
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import allowance as AL
import guard as G
import harness as H
import hidden
import limits
import machines as MA
import mail
import redact
import runtime
import shown
import spool
import system
import textio as T
import treadle
import wtsetup

EVERY = 60                      # seconds between two steps
BEAT_SLOW = 540                 # a way that is slow to look at gets a sign of life this often when nothing changed
OLD = 7 * 86400                 # a job older than this is refused: it may be an old one that someone sent again
REMEMBER = 30 * 86400           # how long a job's ID is kept
AHEAD = 3600                    # how far the main computer's clock may be ahead of this one
STOPPED = 1800                  # a Session that stopped with no final note: this long for the user to go on with it in its app
SETTLE = 60                     # a finished note this old is taken as final while its app still says "working"
CONFLICT_TRIES = 2
APPS = ("t3", "orca", "herdr")
HERE = "WEAVE-WORKTREE-HERE"    # stands for the worktree's path in a brief that the main computer writes
SH = "WEAVE-SH-HERE"            # and this for Git's sh.exe on Windows
FIX_NOTE = "merge.md"


class HelperError(Exception):
    pass


class Off(Exception):
    """It was turned off while a step was at work. What isn't done yet stays as it is."""


def top() -> Path:
    return Path.home() / ".weave" / "helper"


def pair_file() -> Path:
    return top() / "pair.json"


def clone_of(project: str) -> Path:
    return Path.home() / ".weave" / "clones" / project


def unattended_here() -> str:
    """What an Unattended run of the main computer does here now, or ''."""
    for f in (top() / "jobs").glob("*.json"):
        with contextlib.suppress(OSError, ValueError, AttributeError):
            if (j := T.load_json(f)).get("unattended") and j.get("kind") == "session" and j.get("phase") != "got":
                return f"{j.get('ticket') or 'a Ticket'}, for another computer"
    return ""


def keep_of(project: str) -> Path:
    return Path.home() / ".weave" / "keep" / project


def worktree_of(project: str, name: str) -> Path:
    return Path.home() / ".weave" / "worktrees" / project / name


def local_mail() -> Path:
    return Path.home() / ".weave" / "mail"


@contextlib.contextmanager
def alone(wait: bool = False):
    """True inside when no other step is at work here."""
    top().mkdir(parents=True, exist_ok=True)
    with open(top() / "lock", "a+", encoding="utf-8") as fh:
        yield system.lock(fh, wait=wait)


def kick() -> None:
    """A Session just ended: the next step needn't wait for the timer."""
    if system.timer_there("helper"):
        system.timer_start("helper")


def git(cwd: Path, *args: str, check: bool = True) -> str:
    r = MA.git_here(cwd, *args)
    if check and r.returncode != 0:
        raise HelperError(f"`git {args[0]}` failed: {r.stderr.strip()[-300:]}")
    return r.stdout.strip()


def ways(p: dict) -> list:
    """Where this pairing's mail is. A Helper that gets it through GitHub has one place for each project's repo."""
    pair = mail.Keys(p["code"]).pair
    if p["way"] == "github":
        return [mail.GitHub(x, pair, top() / "github.git") for x in p["places"]]
    return [mail.Folder(x, pair) for x in (p["places"] if p["way"] == "folder" else [str(local_mail())])]


# ---------------------------------------------------------------- one step

class Step:
    def __init__(self, api, p: dict):
        self.api, self.p, self.keys, self.ways = api, p, mail.Keys(p["code"]), ways(p)
        self.ledger = mail.load(top() / "ledger.json")
        self.projects = mail.load(top() / "projects.json")
        self.said: list[str] = []
        self.busy = ""                   # what a long command is doing, for the beat beside it
        self._send = threading.Lock()
        self.received = mail.load(top() / "received.json").get("at", 0)

    def say(self, text: str) -> None:
        self.said.append(text)
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}", flush=True)

    # -- the jobs on this disk
    def jobs(self) -> list[dict]:
        d = top() / "jobs"
        out = [j for f in sorted(d.glob("*.json")) if (j := mail.load(f))] if d.is_dir() else []
        return sorted(out, key=lambda j: (j["at"], j["id"]))

    def on(self) -> None:
        if mail.load(pair_file()).get("off"):
            raise Off

    def keep(self, j: dict) -> None:
        mail.save(top() / "jobs" / f"{j['id']}.json", j)

    def forget(self, j: dict) -> None:
        (top() / "jobs" / f"{j['id']}.json").unlink(missing_ok=True)

    # -- 1. what came
    def receive(self) -> None:
        now, all_there = time.time(), True
        for i, way in enumerate(self.ways):
            try:
                names = way.names(mail.JOBS)
            except mail.MailError as exc:
                self.say(f"no jobs from {way}: {exc}")
                all_there = False
                continue
            for name in names:
                try:
                    data = way.read(mail.JOBS, name)
                    if data is None:
                        continue
                    j = self.keys.unseal(mail.JOBS, name, data)
                    if name != "hello":            # it only showed `--join` that the code fits
                        self.take(i, name, j, now)
                except mail.Refused as exc:
                    self.refuse(name, str(exc))       # it stays there: it isn't this computer's to delete
                    continue
                except mail.MailError as exc:
                    self.say(f"{name}: {exc}")
                    continue
                with contextlib.suppress(mail.MailError):
                    way.delete(mail.JOBS, name)
        if all_there:                # the main computer counts a job as lost only when this one has looked for it since
            self.received = now
            mail.save(top() / "received.json", {"at": now})

    def take(self, i: int, name: str, j: dict, now: float) -> None:
        """Write a job down before anything of it is done, so that the same one never starts a second Session."""
        if name != f"job-{j.get('id')}":
            raise mail.Refused(f"{name} has another job's name")
        for k in ("project", "worktree", "note"):         # they become folders and files here
            if k in j and not (isinstance(j[k], str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", j[k]) and ".." not in j[k]):
                raise mail.Refused(f"its {k} can't be a name here")
        if j["id"] in self.ledger:
            return
        if not now - OLD < float(j["at"]) < now + AHEAD:
            self.refuse(name, "it is dated " + time.strftime("%Y-%m-%d %H:%M", time.localtime(j["at"])) + ", too far from this computer's clock")
            return
        self.keep({**j, "place": i, "phase": "got"})
        self.ledger = {k: at for k, at in self.ledger.items() if at > now - REMEMBER} | {j["id"]: now}
        mail.save(top() / "ledger.json", self.ledger)

    def refuse(self, name: str, why: str) -> None:
        d = mail.load(top() / "refused.json")
        if d.get(name) != why:
            mail.save(top() / "refused.json", dict([*d.items(), (name, why)][-20:]))
            self.say(f"refused {name}: {why}")

    # -- 2. what each job asks for
    def work(self) -> None:
        with contextlib.suppress(Off):
            self.each()

    def each(self) -> None:
        jobs = self.jobs()
        for off in [j for j in jobs if j["kind"] == "off"]:
            self.forget(off)
            if off["at"] <= self.p.get("on_at", 0):          # the user turned it on here after that
                continue
            self.say("the main computer turned this Helper off")
            return switch(False, self.p)
        quick = {"project": self.project, "latest": self.latest, "clean": self.clean, "drop": self.drop, "check": self.check}
        for j in jobs:
            if j["kind"] in quick:
                self.on()
                try:
                    quick[j["kind"]](j)
                except (HelperError, MA.MachineError, mail.MailError, hidden.HiddenError, OSError, subprocess.SubprocessError) as exc:
                    self.failed(j, str(exc))
                self.forget(j)
        mine = [j for j in self.jobs() if j["kind"] == "session"]
        for j in [x for x in mine if x["phase"] != "got"]:
            self.on()
            try:
                self.advance(j)
            except (HelperError, MA.MachineError, mail.MailError, H.HarnessError, hidden.HiddenError, OSError, subprocess.SubprocessError) as exc:
                self.failed(j, str(exc))
                self.forget(j)
        cap = limits.sessions() - limits.elsewhere(limits.HELPER)
        for j in [x for x in self.jobs() if x["kind"] == "session" and x["phase"] == "got"]:
            active = [x for x in self.jobs() if x["kind"] == "session" and x["phase"] != "got"]
            if len(active) >= cap:
                break
            if any(a["project"] == j["project"] and a.get("worktree") == j.get("worktree") for a in active):
                continue
            self.on()
            try:
                self.advance(j)
            except (HelperError, MA.MachineError, mail.MailError, H.HarnessError, hidden.HiddenError, OSError, subprocess.SubprocessError) as exc:
                self.failed(j, str(exc))
                self.forget(j)
        limits.note(limits.HELPER, sum(1 for x in self.jobs() if x["kind"] == "session" and x["phase"] != "got"), 240)

    def failed(self, j: dict, why: str) -> None:
        self.say(f"{j['kind']} {j.get('ticket', '')}: {why}")
        if j["kind"] in ("session", "check"):
            self.result(j, error=self.clean_text(j, why))
        elif j["kind"] == "clean":
            mail.save(top() / "left.json", dict([*mail.load(top() / "left.json").items(), (j.get("ticket", ""), self.clean_text(j, why))][-20:]))
        elif j["kind"] == "project":
            self.projects[j["project"]] = {**self.projects.get(j["project"], {}), "ready": False, "why": self.clean_text(j, why)}
            mail.save(top() / "projects.json", self.projects)

    def result(self, j: dict, **more) -> None:
        """Into the outbox first: a line that is down loses nothing."""
        name = f"result-{j['id']}"
        body = {"id": j["id"], "at": time.time(), "kind": j["kind"], "ticket": j.get("ticket", ""), **more}
        out = top() / "out"
        out.mkdir(parents=True, exist_ok=True)
        try:
            data = self.keys.seal(mail.RESULTS, name, body)
        except mail.MailError as exc:           # too large to carry: say so in its place
            data = self.keys.seal(mail.RESULTS, name, {**{k: v for k, v in body.items() if k not in ("commits", "shots")}, "error": str(exc)})
        tmp = out / f".{name}"
        tmp.write_bytes(data)
        os.replace(tmp, out / f"{j['place']}.{name}")

    # -- a project
    def known(self, j: dict) -> dict:
        d = self.projects.get(j.get("project", ""))
        if not d or not d.get("ready"):
            raise HelperError("refused: this project isn't set up here (`weave computers <name> --go` on the main computer)")
        return d

    def approved(self, j: dict, cmds: list[str]) -> None:
        """Every command must be one the user approved for the project, or a Verify or Proof line of the approved Ticket."""
        ok = set(self.known(j).get("commands") or [])
        if j.get("ticket_text"):
            f = top() / "ticket" / "01-ticket.md"
            f.parent.mkdir(parents=True, exist_ok=True)
            T.write(f, j["ticket_text"])
            t = self.api.Ticket(f, "ticket")
            ok |= {*t.verify, *t.proof}
        if bad := [c for c in cmds if c not in ok]:
            raise HelperError(f"refused: `{bad[0]}` isn't a command that was approved, for the project or in the Ticket")

    def project(self, j: dict) -> None:
        """The user said yes on the main computer: a bare clone here, and the commands they approved with it."""
        name = j["project"]
        c = clone_of(name)
        if not (c / "HEAD").exists():
            c.mkdir(parents=True, exist_ok=True)
            git(c, "init", "--quiet", "--bare", ".")
        if system.WINDOWS:           # Git for Windows changes line endings on checkout by default, and stops at 260-character paths
            for k, v in (("core.autocrlf", "false"), ("core.eol", "lf"), ("core.longpaths", "true")):
                git(c, "config", k, v)
        ex = c / "info" / "exclude"
        have = T.read(ex) if ex.exists() else ""
        if ".weave/" not in have.split():
            ex.parent.mkdir(exist_ok=True)
            T.write(ex, have + "\n.weave/\n")
        for key, own in (("user.email", j.get("email")), ("user.name", j.get("name"))):
            if not git(c, "config", key, check=False):
                git(c, "config", key, own or "weave")
        mail.unpack(c, j["commits"])
        self.projects[name] = {"ready": True, "why": "", "title": j.get("title") or name, "commands": j["commands"], "setup": j["setup"], "asked": j["id"]}
        mail.save(top() / "projects.json", self.projects)
        keep_of(name).mkdir(parents=True, exist_ok=True)
        self.say(f"{name} is here, with {len(j['commands'])} approved commands")

    def worktree(self, j: dict, name: str, ref: str, branch: str = "") -> Path:
        """A worktree at `ref`, with the user's own files for it and set up by the project's approved scripts."""
        c, wt = clone_of(j["project"]), worktree_of(j["project"], name)
        git(c, "worktree", "prune")
        if not (wt / ".git").exists():
            wt.parent.mkdir(parents=True, exist_ok=True)
            git(c, "worktree", "add", "--quiet", *(["-B", branch] if branch else ["--detach"]), str(wt), ref)
        elif branch:
            self.follow(wt, branch, git(c, "rev-parse", ref))
        keep = keep_of(j["project"])
        for f in sorted(keep.rglob("*")) if keep.is_dir() else []:
            rel = f.relative_to(keep).as_posix()
            if f.is_file() and not f.is_symlink() and not (wt / rel).exists():
                if MA.git_here(wt, "check-ignore", "-q", "--", rel).returncode != 0:
                    raise HelperError(f"{keep / rel}: git doesn't ignore {rel}, so a Ticket could commit it")
                (wt / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, wt / rel)
                with contextlib.suppress(OSError):
                    (wt / rel).chmod(0o600)
        mark = Path(git(wt, "rev-parse", "--absolute-git-dir")) / "weave-setup.json"
        if not mark.exists():
            before = git(wt, "status", "--porcelain")
            for title, cmd in self.known(j).get("setup") or []:
                self.on()
                self.busy = f"sets up a worktree ({title})"
                rc, out, _ = self.sh(cmd, wt, j)
                if rc != 0:
                    raise HelperError(f"worktree setup failed: `{cmd}`: exit {rc}\n{out}")
            if git(wt, "status", "--porcelain") != before:
                raise HelperError("worktree setup failed: it left changes git would commit with a Ticket")
            T.write(mark, '{"state": "ready"}')
        return wt

    def follow(self, wt: Path, branch: str, to: str) -> None:
        """Move an earlier Session's worktree to what the main computer has now. Nothing there is ever lost."""
        head = git(wt, "rev-parse", "HEAD")
        if head == to:
            return
        if git(wt, "status", "--porcelain", "--untracked-files=no"):
            raise HelperError(f"{wt} has uncommitted work of an earlier Session, so it can't move to {to[:9]}")
        if MA.git_here(wt, "merge-base", "--is-ancestor", head, to).returncode != 0:
            git(wt, "update-ref", f"refs/weave/was/{branch}", head)
        git(wt, "reset", "--hard", "--quiet", to)

    # -- commands, run by this program and never by a Session
    def env(self, j: dict) -> dict[str, str]:
        return {**system.tools(dict(os.environ)), **(j.get("env") or {})}

    def redactor(self, j: dict, wt: Path | None = None) -> redact.Redactor:
        dirs = [d for d in (keep_of(j.get("project", "")), wt) if d and d.is_dir()]
        return redact.Redactor([(k, v) for k, v in os.environ.items() if k != "PWD" and redact.secret_name(k)] + redact.env_values(*dirs))

    def clean_text(self, j: dict, text: str, wt: Path | None = None) -> str:
        return self.redactor(j, wt).clean(text)

    def sh(self, cmd: str, wt: Path, j: dict) -> tuple[int, str, list[str]]:
        limit = float(j.get("command_timeout") or 900)
        try:
            r = system.run(cmd, wt, self.env(j), limit)
        except subprocess.TimeoutExpired:
            return -1, f"timed out after {limit:.0f}s", []
        text, hidden = self.redactor(j, wt).scan(r.stdout.replace("\r\n", "\n"))
        return r.returncode, self.api.tail(text), hidden

    def run_checks(self, j: dict, cmds: list[str], ref: str, files: tuple[str, list[str]] = ("", [])) -> list[dict]:
        """The commands' results in a new worktree of `ref` that no agent has touched. It goes when they end."""
        name = f"{j['worktree']}--{j['id'][:8]}"
        c, wt = clone_of(j["project"]), worktree_of(j["project"], name)
        self.remove(c, wt)
        out = []
        suite = set(self.known(j).get("commands") or [])
        def wait_say(msg: str) -> None:
            self.busy = msg
            self.say(msg)
        try:
            self.worktree(j, name, ref)
            if files[1]:
                r = subprocess.run(["git", "--literal-pathspecs", "checkout", "--quiet", files[0], "--pathspec-from-file=-", "--pathspec-file-nul"],
                                   cwd=wt, input="\0".join(files[1]).encode(), capture_output=True)
                if r.returncode != 0:
                    raise HelperError(f"its tests can't be checked out: {r.stderr.decode(errors='replace').strip()[-200:]}")
            what = f"{self.known(j).get('title') or j['project']} {j.get('ticket', '')}".strip()
            turn = limits.suite_turn(what=what, say=wait_say) if any(c in suite for c in cmds) else contextlib.nullcontext()
            with turn:
                for cmd in cmds:
                    self.on()
                    self.busy = f"runs `{cmd[:80]}`"
                    rc, text, hidden = self.sh(cmd, wt, j)
                    out.append({"cmd": cmd, "rc": rc, "tail": text, "on": self.p["name"], **({"redacted": hidden} if hidden else {})})
        finally:
            self.busy = ""
            self.stack_down(j, wt)
            self.remove(c, wt)
        return out

    def stack_down(self, j: dict, wt: Path) -> None:
        name = (j.get("env") or {}).get("COMPOSE_PROJECT_NAME")
        if name and wt.is_dir() and shutil.which("docker"):
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                subprocess.run(["docker", "compose", "-p", name, "down"], cwd=wt, capture_output=True, timeout=runtime.DOWN_TIMEOUT, stdin=subprocess.DEVNULL)

    def remove(self, clone: Path, wt: Path) -> None:
        if wt.exists():
            MA.git_here(clone, "worktree", "remove", "--force", str(wt))
            system.rmtree(wt, ignore_errors=True)
        MA.git_here(clone, "worktree", "prune")

    def check(self, j: dict) -> None:
        """Commands of the approved Ticket at one commit, for the main computer."""
        self.approved(j, j["cmds"])
        mail.unpack(clone_of(j["project"]), j["commits"])
        files = j.get("files") or ["", []]
        self.result(j, checks=self.run_checks(j, j["cmds"], j["ref"], (files[0], files[1])))
        for ref in j["commits"]["refs"]:
            if ref.startswith("refs/weave/check/"):
                git(clone_of(j["project"]), "update-ref", "-d", ref, check=False)
        self.say(f"checked {j.get('ticket')}")

    # -- the one Session
    def advance(self, j: dict) -> None:
        self.on()
        phase = j["phase"]
        if phase == "got":
            return self.start(j)
        if phase == "starting":      # this program stopped between writing that down and hearing that it had started
            if j["route"] == "background" and Path(j["ref"]).with_suffix(".log").exists():
                j["phase"] = phase = "running"
                self.keep(j)
            else:
                self.result(j, error="this computer stopped while it was starting the Session, so one may be running there; loom never starts it a second time by itself")
                return self.forget(j)
        if phase == "running":
            return self.watch(j)
        if phase == "merging":
            return self.merge(j)
        return self.finish(j)

    def start(self, j: dict) -> None:
        self.approved(j, [*j["checks"], *j.get("allow", [])])
        for x in j["files"]:
            if not MA.safe_rel(x):
                raise HelperError(f"refused: {x!r} would be outside the worktree")
        c = clone_of(j["project"])
        if j.get("commits"):
            mail.unpack(c, j["commits"])
        wt = self.worktree(j, j["worktree"], j["ref"], j["branch"])
        d = wt / ".weave"
        system.rmtree(d / "brief", ignore_errors=True)
        d.mkdir(exist_ok=True)
        (d / j["note"]).unlink(missing_ok=True)
        for x, data in j["files"].items():
            (d / x).parent.mkdir(parents=True, exist_ok=True)
            (d / x).write_bytes(mail.raw(data))
        here = system.slash(wt)
        text = j["brief"].replace(f"cd {HERE}", f"cd {system.quote(here)}").replace(f"git -C {HERE}", f"git -C {system.quote(here)}")
        text = text.replace(HERE, here).replace(SH, MA.GIT_SH if not system.WINDOWS else system.shell("")[0].replace("\\", "/"))
        whole = {k: j.get(k) for k in ("files", "commits", "brief")}
        j |= {"files": {}, "commits": None, "brief": text}        # they are in the worktree now
        if not self.launch(j, wt, text):
            self.keep(j | whole)                   # the next step starts from the beginning

    def launch(self, j: dict, wt: Path, text: str) -> bool:
        """Start a Session on this computer, once: what happens is written down before it does. False when no app is open."""
        self.on()
        route = self.app() if not j["unattended"] else "background"
        if not route:
            j["wait"] = f"{', '.join(H.HOSTS[a]['title'] for a in self.wanted())} isn't open on {self.p['name']}"
            self.keep(j)
            return False
        p = H.profiles({"harness": {j["harness"]: {"models": H.KNOWN.get(j["harness"], {}).get("models", {})}}})[j["harness"]]
        if j["unattended"]:           # paid use needs an amount, and only the main computer adds up what a run costs
            r, last = G.read(p.name, p.bin), AL.last(p.name)
            AL.note(r)
            r = last if r.error and last and time.time() - last.at < 24 * 3600 else r
            cost = [] if p.name == "claude-code" else G.found(p.name, [wt], {})       # also with paid use allowed: that is for the user's own work
            why = f"it might cost money: {'; '.join(cost[:4])}" if cost else G.why_not(p.name, [wt], {}) or r.charges or (f"what is left of its plan limit isn't known ({r.error})" if r.error else "")
            why = why or hidden.why_not(p.name, [wt], p.bin) or hidden.kept(keep_of(j["project"]))
            if why:
                raise HelperError(f"refused: {p.name} on this computer isn't used in an autorun: {why}")
        elif why := G.may_cost(p.name, p.bin, [wt]):
            raise HelperError(f"refused: {p.name} isn't started on this computer: {why}")
        n = j.get("starts", 0) + 1
        before = sum(s["route"] == "herdr" for s in mail.load(top() / "started.json").get(f"{j['project']}/{j['worktree']}", []))      # their terminals are open
        d = top() / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        bf, log = d / f"{j['id']}-{n}.md", d / f"{j['id']}-{n}.log"
        T.write(bf, text + "\n")
        j |= {"phase": "starting", "route": route, "starts": n, "wait": "", "ref": str(log.with_suffix(".exit")) if route == "background" else "", "via": ""}
        self.keep(j)
        env = j.get("env") or None
        if route == "t3":
            res = H.launch_t3(p, j["model"], wt, text, j["title"])
        elif route == "orca":
            H.orca_allow(clone_of(j["project"]))         # or it wouldn't see the worktree
            res = H.launch_orca(p, j["model"], wt, text, {}, None, j["title"], environ={})
        elif route == "herdr":
            res = H.launch_herdr(p, j["model"], wt, bf, H.herdr_name(j["terminal"] + (f"-{before + 1}" if before else "")), log, env, drop=G.left_out(p.name))
        else:
            show = j.get("show") if j.get("show") in shown.HOLDS and j["unattended"] else ""       # the app the run was started from
            if show == "orca" and H.host_running("orca"):
                H.orca_allow(clone_of(j["project"]))         # or it wouldn't see the worktree
            res = shown.launch(show, p, j["model"], wt, bf, log, env, j["minutes"], git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir"), j["title"],
                               H.herdr_name(j["terminal"] + (f"-{n}" if n > 1 else "")), builds=j["role"] != "reviewer")
        j |= {"phase": "running", "ref": res.get("ref", ""), "via": res.get("via", ""), "show": res.get("show", ""), "shown_in": res.get("terminal", ""), "began": time.time()}
        self.keep(j)
        self.remember(j)
        self.say(f"started {j['title']} in {shown.TITLES[res['show']] if res.get('show') else 'the background' if route == 'background' else H.HOSTS[route]['title']}"
                 + (f": {res['why']}" if res.get("why") else ""))
        return True

    def wanted(self) -> tuple[str, ...]:
        return (self.p["app"],) if self.p.get("app") else APPS

    def app(self) -> str:
        """The app that starts the Session: the user's, else the first that is open. weave never opens one."""
        return next((a for a in self.wanted() if H.host_running(a)), "")

    def remember(self, j: dict) -> None:
        """What `clean` closes later."""
        f = top() / "started.json"
        d = mail.load(f)
        d.setdefault(f"{j['project']}/{j['worktree']}", []).append({"route": j["route"], "ref": j["ref"], "via": j["via"], "show": j.get("show", ""), "terminal": j.get("shown_in", "")})
        mail.save(f, d)

    def note(self, j: dict) -> str:
        with contextlib.suppress(OSError):
            return T.read(worktree_of(j["project"], j["worktree"]) / ".weave" / j["note"], "replace")
        return ""

    def watch(self, j: dict) -> None:
        wt = worktree_of(j["project"], j["worktree"])
        st, detail = H.session_state(j["route"], j["ref"], j["via"])
        j |= {"state": st, "detail": detail}
        if j.get("fixing"):
            merging = MA.git_here(wt, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").returncode == 0
            if not merging and st != "working":
                j |= {"phase": "merging", "fixing": False}
            elif st in ("ended", "stopped") or time.time() - j["began"] > 60 * j["minutes"]:
                git(wt, "merge", "--abort", check=False)
                j |= {"phase": "merging", "fixing": False}
            self.keep(j)
            return self.merge(j) if j["phase"] == "merging" else None
        text = self.note(j)
        final = self.api.note_final(j["role"], text)
        if final and st == "working":        # its last commit or line may still come
            with contextlib.suppress(OSError):
                final = time.time() - (wt / ".weave" / j["note"]).stat().st_mtime > SETTLE
        j["still"] = (j.get("still") or time.time()) if st == "stopped" and not final else 0
        patience = 60 * j["minutes"] if "waiting for" in detail else STOPPED         # a question only the user can answer
        if not final and st != "ended" and not (j["still"] and time.time() - j["still"] > patience):
            return self.keep(j)
        j |= {"text": text, "final": final}
        done = final and j["role"] == "implementer" and self.api.note_kind(self.api.note_status(text)) == "done"
        j["phase"] = "merging" if done and not self.dirty(wt) else "finishing"
        self.keep(j)
        self.advance(j)

    def dirty(self, wt: Path) -> list[str]:
        return MA.git_here(wt, "status", "--porcelain", "--untracked-files=all").stdout.splitlines()

    def merge(self, j: dict) -> None:
        """Bring the newest Feature branch into the Ticket's, so the main computer gets work that fits what it has now."""
        wt, new = worktree_of(j["project"], j["worktree"]), j["feature_sha"]
        if MA.git_here(wt, "merge-base", "--is-ancestor", new, "HEAD").returncode != 0:
            r = MA.git_here(wt, "merge", "--no-edit", "--no-verify", "-m", f"weave: {j['feature']} into {j['branch']}", new)
            if r.returncode != 0:
                files = git(wt, "diff", "--name-only", "--diff-filter=U", check=False).splitlines()
                if not files or j.get("fixes", 0) >= CONFLICT_TRIES:
                    git(wt, "merge", "--abort", check=False)
                    j |= {"conflict": files or [r.stderr.strip()[-200:]], "phase": "finishing"}
                    self.keep(j)
                    return self.finish(j)
                j |= {"fixing": True, "fixes": j.get("fixes", 0) + 1}
                if not self.launch(j, wt, fix_brief(j, wt, files)):       # its app is closed: the next step tries again
                    git(wt, "merge", "--abort", check=False)
                    self.keep(j | {"fixing": False, "fixes": j["fixes"] - 1})
                return None
            j["merged"] = new
        j["phase"] = "finishing"
        self.keep(j)
        self.finish(j)

    def finish(self, j: dict) -> None:
        """Run the checks here, open the pull request, and send it all back."""
        c, wt = clone_of(j["project"]), worktree_of(j["project"], j["worktree"])
        head = git(wt, "rev-parse", "HEAD")
        out = {"note": self.clean_text(j, j.get("text", ""), wt), "final": j.get("final", False), "detail": j.get("detail", ""),
               "merged": j.get("merged", ""), "conflict": j.get("conflict") or [], "left": [], "head": head}
        if j["route"] == "background":           # a limit it reached, or a permission it was denied: the run there acts on it
            hit, denied, said = treadle.ended(j)
            out["over"] = [hit, [self.clean_text(j, x, wt) for x in denied], self.clean_text(j, said, wt)]
        if j["role"] != "reviewer":
            out["left"] = self.dirty(wt)
            if names := [n for n in secrets_in(c, [head], [j["pushed"], j["first_feature"], j["feature_sha"]]) if n not in j.get("fine", [])]:
                out["error"] = f"its commits hold {', '.join(names)}, which may be secret, so they stay on {self.p['name']}"
                self.result(j, **out)
                return self.forget(j)
        if j["role"] == "implementer" and out["final"] and not out["left"] and not out["conflict"] and j["checks"]:
            out["checks"] = self.run_checks(j, j["checks"], head)
            self.on()
            if j.get("pull") and all(x["rc"] == 0 for x in out["checks"]):
                out |= self.pull(j, head)
        if j["role"] != "reviewer":
            git(c, "update-ref", back := f"refs/weave/back/{j['branch']}", head)
            out["commits"] = mail.pack_for(c, {back: head}, [j["pushed"], j["first_feature"], j["feature_sha"]])
        out["shots"] = self.shots(j, wt)
        self.result(j, **out)
        self.forget(j)
        self.say(f"sent the result of {j['title']}")

    def shots(self, j: dict, wt: Path) -> dict[str, str]:
        out, room = {}, 20_000_000
        for n in MA.shots(j.get("text", ""))[:int(j.get("shots") or 0)]:
            f = wt / ".weave" / "evidence" / n
            if f.is_file() and not f.is_symlink() and f.stat().st_size <= room:
                room -= f.stat().st_size
                out[n] = mail.b64(f.read_bytes())
        return out

    def pull(self, j: dict, head: str) -> dict:
        """The Ticket's pull request, with this computer's `gh`. Without it the main computer opens it, as it always could."""
        x, c = j["pull"], clone_of(j["project"])
        url = mail.github_url(x["repo"])
        try:
            for sha, b in ((j["feature_sha"], x["base"]), (head, j["branch"])):
                r = mail.quiet_git(*mail.GH_LOGIN, "push", "--quiet", "--no-verify", url, f"{sha}:refs/heads/{b}", cwd=c)
                if r.returncode != 0 and b == j["branch"]:       # the Feature branch may be ahead there already
                    return {"pull_why": self.clean_text(j, r.stderr.decode(errors="replace").strip()[-200:])}
            env = {**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}
            r = subprocess.run(["gh", "pr", "create", "--repo", x["repo"], "--head", j["branch"], "--base", x["base"], "--title", x["title"], "--body-file", "-"],
                               cwd=c, input=x["body"], capture_output=True, **T.TEXT, timeout=mail.SECONDS, env=env)
        except (OSError, subprocess.TimeoutExpired, mail.MailError) as exc:
            return {"pull_why": str(exc)[-200:]}
        found = re.findall(r"https://\S+/pull/\d+", r.stdout + r.stderr)        # gh names the one that is open already
        return {"pull": found[-1]} if found else {"pull_why": self.clean_text(j, r.stderr.strip()[-200:])}

    # -- smaller jobs
    def latest(self, j: dict) -> None:
        """The Feature branch moved on while a Session worked."""
        mail.unpack(clone_of(j["project"]), j["commits"])
        for s in self.jobs():
            if s["id"] == j["session"] and s["phase"] in ("got", "starting", "running", "merging"):
                self.keep({**s, "feature_sha": j["feature_sha"]})

    def drop(self, j: dict) -> None:
        """The user said yes to starting this Ticket elsewhere: its result here no longer counts."""
        for s in self.jobs():
            if s["id"] == j["session"]:
                if s.get("route") == "background":
                    end(s)
                self.forget(s)
                self.say(f"dropped {s['title']}: it goes on elsewhere")

    def clean(self, j: dict) -> None:
        """The Ticket is merged: close what was started for it and remove its worktree. The clone stays."""
        f = top() / "started.json"
        started = mail.load(f)
        c, wt = clone_of(j["project"]), worktree_of(j["project"], j["worktree"])
        for s in started.pop(f"{j['project']}/{j['worktree']}", []):
            shown.close(s.get("show", ""), s.get("terminal", ""))
            if s["route"] == "herdr" and s["ref"]:
                H.herdr_close(s["ref"])
            elif s["route"] == "orca" and s.get("via") == "terminal" and (exe := H.host_bin("orca")):
                with contextlib.suppress(H.HarnessError):
                    H._run([exe, "terminal", "close", "--terminal", s["ref"], "--json"])
        if any(s["project"] == j["project"] and s.get("worktree") == j["worktree"] and s["kind"] == "session" for s in self.jobs()):
            raise HelperError(f"{j['worktree']} is still being worked on, so it stays")
        self.stack_down(j, wt)
        if wt.exists() and self.dirty(wt):
            raise HelperError(f"{wt} has uncommitted files, so it stays; look at them and delete it yourself")
        if wt.exists() and H.host_bin("t3"):
            H.t3_forget(wt)
        self.remove(c, wt)
        mail.save(f, started)
        mail.save(top() / "left.json", {k: v for k, v in mail.load(top() / "left.json").items() if k != j.get("ticket")})
        self.say(f"removed the worktree of {j.get('ticket')}")

    # -- 3. what goes back
    def flush(self) -> None:
        out = top() / "out"
        for f in sorted(out.glob("[0-9]*.result-*")) if out.is_dir() else []:
            i, _, name = f.name.partition(".")
            if int(i) >= len(self.ways):
                f.unlink()
                continue
            try:
                self.ways[int(i)].write(mail.RESULTS, name, f.read_bytes())
                f.unlink()
            except mail.MailError as exc:
                self.say(f"{name} waits: {exc}")

    def facts(self) -> dict:
        """What the main computer may know of this one: no path, no name of the user."""
        jobs = [j for j in self.jobs() if j["kind"] == "session"]
        return {"name": self.p["name"], "version": self.api.LOOM_VERSION, "os": system.NAME if system.WINDOWS else "", "system": system.TITLE,
                "off": bool(self.p.get("off")), "app": self.p.get("app", ""), "busy": self.busy, "tools": self.p.get("tools") or {},
                "apps": self.p.get("open") or [], "guards": G.summary(list(self.p.get("tools") or {})), "sessions": limits.sessions(),
                "refused": mail.load(top() / "refused.json"), "left": mail.load(top() / "left.json"),
                "jobs": {j["id"]: {"phase": j["phase"], "state": j.get("state", ""), "detail": j.get("wait") or j.get("detail", ""), "route": j.get("route", ""),
                                   "fixing": bool(j.get("fixing")), "note": self.clean_text(j, self.note(j)) if j["phase"] != "got" else ""} for j in jobs},
                "projects": {n: {"ready": d.get("ready"), "why": d.get("why", ""), "asked": d.get("asked", ""), "has": has(clone_of(n))} for n, d in self.projects.items()}}

    def beat(self, force: bool = False) -> None:
        """Say that this computer is there, and what it does."""
        with self._send:
            sent, facts = mail.load(top() / "sent.json"), self.facts()
            same = sent.get("facts") == json.loads(json.dumps(facts))
            at, ok = time.time(), {}
            for i, way in enumerate(self.ways):
                last = (sent.get("at") or {}).get(str(way), 0)
                ok[str(way)] = last
                if same and not force and at - last < (BEAT_SLOW if way.slow else EVERY / 2):
                    continue
                try:
                    way.write(mail.RESULTS, mail.STATE, self.keys.seal(mail.RESULTS, mail.STATE, {**facts, "at": at, "received": self.received}))
                    ok[str(way)] = at
                except mail.MailError as exc:
                    self.say(str(exc))
            mail.save(top() / "sent.json", {"facts": facts, "at": ok})

    @contextlib.contextmanager
    def beating(self):
        """Go on saying so while a long command runs."""
        stop = threading.Event()

        def run() -> None:
            while not stop.wait(EVERY):
                with contextlib.suppress(Exception):
                    self.beat()
        th = threading.Thread(target=run, daemon=True)
        th.start()
        try:
            yield
        finally:
            stop.set()
            th.join(mail.SECONDS)

    def look(self) -> None:
        """Which apps are open and which Harnesses are here, at most every ten minutes."""
        if time.time() - self.p.get("looked", 0) < 600:
            return
        new = {"looked": time.time(), "open": [a for a in APPS if H.host_running(a)], "tools": tools_here()}
        self.p = {**mail.load(pair_file()), **new}           # it may have been turned off while the apps were asked
        mail.save(pair_file(), self.p)

    def run(self) -> None:
        self.receive()
        self.look()
        with self.beating():
            self.work()
        if mail.load(pair_file()).get("off"):
            self.p["off"] = True
        self.flush()
        self.beat(force=bool(self.p.get("off")))


def has(clone: Path) -> list[str]:
    """Commits the main computer needn't send again."""
    r = MA.git_here(clone, "for-each-ref", "--sort=-committerdate", "--count=60", "--format=%(objectname)") if clone.is_dir() else None
    return list(dict.fromkeys(r.stdout.split())) if r and r.returncode == 0 else []


def secrets_in(repo: Path, shas: list[str], has: list[str]) -> list[str]:
    """The names of files that look like secrets (`.env`, a private key) among everything these commits would carry: what one
    of them added and a later one deleted is still in them."""
    known = [f"^{x}" for x in has if re.fullmatch(r"[0-9a-f]{40,64}", x) and MA.has_here(repo, x)][:100]
    # every name in every commit: `rev-list --objects` gives a file's content one name only, so a renamed `.env` would pass
    out = git(repo, "-c", "log.showRoot=true", "log", "--format=", "--name-only", "-z", "-m", "--no-renames", "--diff-filter=d", "--no-ext-diff", *shas, *known)
    names = {x.strip("\n") for x in out.split("\0")} - {""}
    return secret_looking(wtsetup.secret_names(sorted(names)))


def secret_looking(names: list[str]) -> list[str]:
    """Without the ones that are made to be shared, such as `.env.example`."""
    return [n for n in names if n and not n.endswith(redact.NOT_REAL)]


def tools_here() -> dict[str, str]:
    """Each Harness here and its version."""
    out = {}
    for name, k in H.KNOWN.items():
        if exe := shutil.which(k.get("bin", "")):
            try:
                r = subprocess.run(system.program([exe, "--version"]), capture_output=True, **T.TEXT, timeout=20, stdin=subprocess.DEVNULL)
                out[name] = re.sub(r"[^\w.() -]", "", (r.stdout.strip().splitlines() or [""])[0])[:60]
            except (OSError, subprocess.TimeoutExpired):
                out[name] = ""
    return out


def fix_brief(j: dict, wt: Path, files: list[str]) -> str:
    return "\n".join([
        f"You resolve a merge conflict for Ticket {j['ticket']}. You have no other context.", "",
        f"- Worktree (work only here): {system.slash(wt)}",
        f"- Its Ticket and the brief it was built from: {system.slash(wt)}/.weave/brief/",
        f"- A merge of `{j['feature']}` (the newest work of the other Tickets) into `{j['branch']}` is under way and stopped at: {', '.join(files)}",
        "- Keep what both sides meant to do. Never drop, skip or weaken a test, and change nothing the conflict doesn't need.",
        f"- Then run: {'; '.join(f'`{c}`' for c in j['checks']) or 'the tests that cover those files'}",
        "- Finish with `git add` on those files and `git commit --no-edit`. Never push, and never run `git merge --abort`.", "",
        f"Begin: cd {system.quote(system.slash(wt))}"])


# ---------------------------------------------------------------- the commands: `loom heddle`

def step(api) -> None:
    with alone() as free:
        if not free:
            return
        p = mail.load(pair_file())
        if not p or p.get("off"):           # turned off: it reads no job and runs nothing
            system.timer_remove("helper")
            return
        Step(api, p).run()


def install(api) -> str:
    """'' when the timer runs, else why not."""
    env = {k: os.environ[k] for k in ("PATH", "LANG", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "GH_CONFIG_DIR", "ORCA_CLI_COMMAND") if os.environ.get(k)}
    return system.timer_missing() or system.timer_install([sys.executable, str(api.LOOM_PATH), "heddle", "--step"], env, top() / "helper.log", EVERY, "helper")


def end(s: dict) -> None:
    """End a Session that runs in the background, with all it started."""
    d = mail.load(Path(s["ref"]).with_suffix(".pid"))
    if not d or not system.same(d["pid"], d["born"]):
        return
    rows, tree = system.table(), [d["pid"]]
    for pid in tree:
        tree += [x for x, row in rows.items() if row[0] == pid and x not in tree]
    for pid in tree:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def files_in(name: str) -> list[Path]:
    d = top() / name
    return sorted(f for f in d.iterdir() if not f.name.startswith(".")) if d.is_dir() else []


def at_work() -> str:
    """What this computer still has to do or send for its main computer, or '': weave doesn't change under it."""
    p = mail.load(pair_file())
    if not p or p.get("off"):
        return ""
    return "a job" if files_in("jobs") else "a result to send" if files_in("out") else ""


def switch(on: bool, p: dict) -> None:
    p["off"] = not on
    mail.save(pair_file(), p)
    if not on:
        limits.note(limits.HELPER, 0, 0)
        system.timer_remove("helper")
        for s in map(mail.load, files_in("jobs")):         # nobody sees it in an app, so it would go on unwatched
            if s.get("route") == "background" and s.get("ref"):
                end(s)


def ask_code() -> str:
    return getpass.getpass("The pairing code (it isn't shown): ")


def join(api, a) -> None:
    spool.need_terminal("weave computers this join")
    if p := mail.load(pair_file()):
        raise HelperError(f"this computer already works for {p.get('main') or 'a main computer'}. `weave computers this leave` ends that; "
                          "`weave computers this also PLACE` adds a project's folder or repo to it")
    way, place = where(a.join)
    if way == "folder" and not Path(place).is_dir():
        raise HelperError(f"{place} isn't a folder here; give the shared folder as this computer sees it")
    if why := system.timer_missing():
        raise HelperError(f"{why}, and a Helper needs one")
    code = mail.read_code(ask_code())
    p = {"code": code, "way": way, "places": [place] if place else [], "app": a.app or "", "name": "this computer", "main": "", "off": False, "at": time.time()}
    apps = H.HOSTS[a.app]["title"] if a.app else "T3 Code, Orca or herdr, whichever is open first"
    print(f"From then on this computer works for the one that made the code. It starts Sessions in {apps}, runs the commands you approve there, "
          f"and looks for jobs every minute through {'herdr' if way == 'herdr' else place}. `weave computers this off` turns it off."
          + (" weave adds each project to Orca, so that Orca shows its worktrees." if a.app in (None, "orca") else ""))
    if not spool.ask("Pair it?"):
        print("Nothing was done")
        return
    s = Step(api, p)
    if way == "herdr":
        local_mail().mkdir(parents=True, exist_ok=True)
    hello = None
    for x in s.ways:                # the code must fit what the main computer put there
        data = x.read(mail.JOBS, "hello")
        hello = s.keys.unseal(mail.JOBS, "hello", data) if data else None
    if hello is None and way != "herdr":
        raise HelperError(f"nothing from your main computer is in {place} for this code. Look at the code and the place, and whether the folder has synced; nothing was changed")
    p |= {"name": (hello or {}).get("name") or p["name"], "main": (hello or {}).get("main", "")}
    top().mkdir(parents=True, exist_ok=True)
    mail.save(pair_file(), p)
    if why := install(api):
        pair_file().unlink()
        raise HelperError(f"the timer can't be started: {why}. Nothing was changed")
    print(f"Paired. Its timer is {system.timer_name('helper')}, and its log is {top() / 'helper.log'}")
    if note := system.timer_note():
        print(note.replace("`loom treadle`", "`weave computers this`").replace("`weave autorun`", "`weave computers this`"))
    print("Now run `weave computers <name>` on your main computer, in the project")


def where(text: str) -> tuple[str, str]:
    """(way, place) of what the user gave: `herdr`, `github:owner/name`, or a folder."""
    if text == "herdr":
        return "herdr", ""
    if text.startswith("github:"):
        slug = text.partition(":")[2]
        if not mail.SLUG.fullmatch(slug):
            raise HelperError(f"{slug!r} isn't an owner/name on GitHub")
        return "github", slug
    return "folder", str(Path(text.removeprefix("folder:")).expanduser().resolve())


def command(api, a) -> None:
    if a.step:
        return step(api)
    if a.join:
        return join(api, a)
    p = mail.load(pair_file())
    if not p:
        print("This computer is no Helper. On your main computer, `weave computers <name> --pair --through folder:PATH|github|herdr` makes a pairing code; "
              "`weave computers this join PLACE` takes it here.")
        return
    if a.watch is not None:
        return shown.command([(j["title"], Path(j["ref"]).with_suffix(".log")) for j in Step(api, p).jobs() if j.get("route") == "background" and j.get("ref")], a.watch, str)
    if a.leave or a.also or a.on or a.app:
        spool.need_terminal("weave computers this")            # these change whom and what this computer obeys; --off may come from anyone here
    with alone(wait=not a.off) as _:
        p = mail.load(pair_file())
        if a.off:
            switch(False, p)
            return print("Off: it takes no job and runs nothing until `weave computers this on`. A Session of an autorun was ended; one that is open in an app goes on there.")
        if a.leave:
            busy = [j for j in Step(api, p).jobs() if j["kind"] == "session"]
            if busy and not spool.ask(f"{busy[0]['title']} isn't finished, and its result won't reach the main computer. Leave anyway?"):
                return print("Nothing was done")
            limits.note(limits.HELPER, 0, 0)
            system.timer_remove("helper")
            system.rmtree(top() / "jobs", ignore_errors=True)
            system.rmtree(top() / "out", ignore_errors=True)
            for f in ("pair.json", "sent.json", "projects.json"):
                (top() / f).unlink(missing_ok=True)
            return print(f"This computer works for nobody now. The projects' copies stay in {Path.home() / '.weave'} (clones, worktrees, keep); delete them yourself when you want")
        if a.also:
            way, place = where(a.also)
            if way != p["way"]:
                raise HelperError(f"this pairing goes through {p['way']}, so another place must too")
            p["places"] = list(dict.fromkeys([*p["places"], place]))
        if a.app:
            p["app"] = a.app
        if a.also or a.app:
            mail.save(pair_file(), p)
        if a.on:
            p |= {"off": False, "on_at": time.time()}
            mail.save(pair_file(), p)
            if why := install(api):
                raise HelperError(f"the timer can't be started: {why}")
    show(api, p)


def show(api, p: dict) -> None:
    s, sent = Step(api, p), mail.load(top() / "sent.json")
    print(f"Helper {p['name']}{' of ' + p['main'] if p.get('main') else ''}: {'off' if p.get('off') else 'on'} · through "
          f"{', '.join(str(w) for w in s.ways) if p['way'] != 'herdr' else 'herdr'} · Sessions in "
          f"{H.HOSTS[p['app']]['title'] if p.get('app') else 'the first open of ' + ', '.join(H.HOSTS[a]['title'] for a in APPS)}")
    print(f"timer: {system.timer_said('helper', 'minute', 'weave computers this on')} · log: {top() / 'helper.log'}")
    last = max((sent.get("at") or {"": 0}).values(), default=0)
    print("last sign of life sent: " + (time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else "none yet"))
    for n, d in s.projects.items():
        print(f"project {d.get('title') or n}: {'ready' if d.get('ready') else d.get('why') or 'not ready'} · your own files for it go in {keep_of(n)}")
    for j in s.jobs():
        print(f"job {j.get('title') or j['kind']}: {j['phase']}" + (f" ({j.get('wait') or j.get('detail')})" if j.get("wait") or j.get("detail") else ""))
    for name, why in mail.load(top() / "refused.json").items():
        print(f"refused {name}: {why}")
