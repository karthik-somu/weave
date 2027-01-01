"""far_tests: a full test run on another computer counts, and this one doesn't repeat it (v0.34, docs/proposals/v0-34.md, section 4).

  suite(loom, repo, wt, cmds, what, needs)   the full tests of what is checked out in `wt`: on the computer `fastest.py` names, else here.
                                             (`Run`, None), or (`Run`, (command, output)) when one fails here
  keep(loom, repo, commit, run)              note the run for the commit that holds exactly what was tested
  said(loom, slug) / for_pull(…)             where, when and how long: for the user with the computer's name, for a pull request without it
  weave check full FEATURE [here|COMPUTER]   the user wants more tests first

What counts is a run that passed, of exactly the same commit and files, on a computer the user paired or has a Test copy on, started by
this module and answered to it: by a Helper's signed result, or over the user's own ssh. Whatever else comes back (a failure, a stopped
run, tests skipped that may run here, a result nobody signed) doesn't, and then the tests run here, which decides.

  ~/.weave/full-runs/<id>.json   the runs, each signed with this computer's own key (`key.json`), so a file made by hand isn't one
"""
from __future__ import annotations

import contextlib
import hashlib
import inspect
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import changes as CH
import copies
import errand
import fastest
import helper
import hidden
import limits
import machines as MA
import mail
import names
import outpost
import pulls
import selvage
import spool
import spool_far as F
import switch
import system
import wtsetup

ROWS = [("check full", "FEATURE [here|COMPUTER]", "run a Feature's full tests once more, here or there", names.MORE, False)]
KEPT = 200                      # runs remembered
SYSTEMS = {"mac": "Mac", "darwin": "Mac", "linux": "Linux", "windows": "Windows"}
REFUSED = 5                     # looks at the same unsigned result before weave gives up on it: a synced folder may hold half a file for a moment
UNTAKEN = 180                   # seconds until a computer that hasn't even taken the job is no longer waited for: it looks every minute
PROBLEMS = (outpost.OutpostError, mail.MailError, MA.MachineError, spool.SpoolError, helper.HelperError, hidden.HiddenError, wtsetup.SetupError, F.Far,
            OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError)


class NotCounted(ValueError):
    """Why a run there can't stand for one here."""


@dataclass
class Run:
    cmds: list[str]
    on: str = MA.MAIN                   # the computer; `machines.MAIN`: this one
    system: str = system.TITLE
    seconds: float = 0.0                # of one there: with the way there and back
    ok: bool = False
    but: str = ""                       # why one that passed doesn't count
    at: float = 0.0
    tree: str = ""                      # the files that were tested, and what they were merged from
    parents: list[str] = field(default_factory=list)
    skips: dict[str, list[str]] = field(default_factory=dict)      # command → the tests it said it skipped


def say(loom, text: str) -> None:
    text = loom.clean(text)
    loom.queue.say(text) if loom.queue else print(text, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- what is tested

def _git(cwd: Path, *args: str) -> str:
    r = MA.git_here(cwd, *args)
    if r.returncode != 0:
        raise NotCounted(f"git {args[0]} failed")
    return r.stdout.strip()


def _state(wt: Path) -> tuple[str, list[str]] | None:
    """(tree, parents) of what is checked out, a merge that isn't committed yet too. None: there are files that no commit would hold."""
    if MA.git_here(wt, "diff", "--quiet").returncode != 0 or _git(wt, "ls-files", "--others", "--exclude-standard"):
        return None
    tree, head = _git(wt, "write-tree"), _git(wt, "rev-parse", "HEAD")
    merged = MA.git_here(wt, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").stdout.strip()
    if not merged and tree == _git(wt, "rev-parse", "HEAD^{tree}"):
        return _of(wt, head)
    return tree, [head, *([merged] if merged else [])]


def _of(repo: Path, commit: str) -> tuple[str, list[str]]:
    return _git(repo, "rev-parse", f"{commit}^{{tree}}"), _git(repo, "rev-list", "--parents", "-n", "1", commit).split()[1:]


def _commit(wt: Path, state: tuple[str, list[str]]) -> str:
    """The commit to send: the one checked out, or one of the merge as it will be."""
    head = _git(wt, "rev-parse", "HEAD")
    if _of(wt, head) == state:
        return head
    return _git(wt, "commit-tree", state[0], *(x for p in state[1] for x in ("-p", p)), "-m", "weave: full tests")


# ---------------------------------------------------------------- the runs that are remembered

def folder() -> Path:
    return Path.home() / ".weave" / "full-runs"


def _keys() -> mail.Keys:
    p = folder() / "key.json"
    if not (code := mail.load(p).get("code")):
        code = mail.new_code()
        mail.save(p, {"code": code})
    return mail.Keys(code)


def _name(loom, repo, commit: str, on: str) -> str:
    return hashlib.sha256("\0".join([os.path.realpath(repo.path), commit, on]).encode("utf-8", "replace")).hexdigest()[:32]


def keep(loom, repo, commit: str, run: Run | None) -> bool:
    """Note a run for the commit that holds what was tested. False when it holds something else, or the note can't be written."""
    with contextlib.suppress(*PROBLEMS):
        if not run or run.tree and (run.tree, run.parents) != _of(repo.path, commit):
            return False
        name = _name(loom, repo, commit, run.on)
        folder().mkdir(parents=True, exist_ok=True)
        data = _keys().seal("full-runs", name, {**asdict(run), "commit": commit, "repo": os.path.realpath(repo.path)})
        tmp = folder() / f".{name}.{os.getpid()}"
        tmp.write_bytes(data)
        os.replace(tmp, folder() / f"{name}.json")
        old = sorted((f for f in folder().glob("*.json") if f.name != "key.json"), key=lambda f: f.stat().st_mtime)[:-KEPT]
        for f in old:
            f.unlink(missing_ok=True)
        return True
    return False


def _all(loom, repo) -> list[tuple[str, Run]]:
    """(commit, run) of this repo's remembered runs, the oldest first. A file that this computer didn't sign isn't one."""
    out, root = [], os.path.realpath(repo.path)
    for f in folder().glob("*.json") if (folder() / "key.json").is_file() else ():
        with contextlib.suppress(*PROBLEMS):
            d = _keys().unseal("full-runs", f.stem, f.read_bytes())
            commit, where = d.pop("commit"), d.pop("repo")
            if where == root:
                out.append((commit, Run(**d)))
    return sorted(out, key=lambda x: x[1].at)


def runs(loom, repo, commit: str) -> list[Run]:
    return [r for c, r in _all(loom, repo) if c == commit]


def _others(loom) -> dict[str, dict | None]:
    """The other computers that may run tests: {name: its Test copy, or None for a paired one}."""
    return {**{e["name"]: e for e in switch.listed(loom.top) if e.get("to") and e["to"] != spool.HERE}, **dict.fromkeys(outpost.paired())}


def counted(loom, repo, commit: str, cmds: list[str]) -> Run | None:
    """The run on another computer that stands for one here. None when these tests failed somewhere since."""
    others = _others(loom)
    for r in reversed(runs(loom, repo, commit)):
        if r.cmds == list(cmds):
            if r.ok and r.on in others:
                return r
            if not r.ok and not r.but:
                return None
    return None


# ---------------------------------------------------------------- running them

def suite(loom, repo, wt: Path, cmds: list[str], what: str, needs=()) -> tuple[Run, tuple[str, str] | None]:
    """The full tests of what is checked out in `wt`, once: on another computer when that is the better one and its run counts, else here."""
    if run := elsewhere(loom, repo, wt, cmds, needs):
        return run, None
    return here(loom, repo, wt, cmds, what)


def here(loom, repo, wt: Path, cmds: list[str], what: str) -> tuple[Run, tuple[str, str] | None]:
    run = Run(list(cmds))
    with loom.suite_turn(repo, what):           # it notes the time
        began = time.monotonic()
        failed = None
        for c in cmds:
            rc, out = loom.sh(c, wt, repo)[:2]
            if rc != 0:
                failed = (c, out)
                break
            run.skips[c] = skipped(out)[1]
        run.seconds, run.at, run.ok = time.monotonic() - began, time.time(), failed is None
    return run, failed


def elsewhere(loom, repo, wt: Path, cmds: list[str], needs=()) -> Run | None:
    """A run on another computer that counts: one that is known, or a new one when `fastest` names another computer. None: run them here."""
    if not cmds or not _others(loom) or copies.test_copy(loom.top):
        return None
    try:
        if not (state := _state(wt)):
            say(loom, f"{wt.name} has files that aren't in the commit, so its full tests run here")
            return None
        commit = _commit(wt, state)
        if run := counted(loom, repo, commit, cmds):
            say(loom, f"the full tests aren't repeated here: they {line(run)}")
            return run
        a = fastest.choose(loom, "full", needs, cmds, repo)
        for x in a.notes:
            say(loom, x)
        if a.computer in (None, MA.MAIN):
            return None
        say(loom, f"the full tests run on {a.computer}: {a.why}")
        run, why = run_on(loom, repo, wt, cmds, a.computer, commit, state)
        if run.ok and _state(wt) != state:
            why = f"the files in {wt.name} changed meanwhile"
        if not why:
            return run
        say(loom, f"the run on {a.computer} doesn't count: {why}. The full tests run here now")
    except PROBLEMS as exc:
        say(loom, f"the full tests run here: {exc}")
    return None


def run_on(loom, repo, wt: Path, cmds: list[str], name: str, commit: str, state: tuple[str, list[str]]) -> tuple[Run, str]:
    """(the run, why it doesn't count or ''). Raises when none came back."""
    e, secret = _others(loom)[name], set((hidden.of(loom.top.root) or {}).get("commands", []))
    if (need := [c for c in cmds if c in secret]) and not (e and e.get("secrets")):
        raise NotCounted(f"`{need[0]}` needs this project's secrets, which aren't on {name}")
    began = time.monotonic()
    checks, title = _in_copy(loom, repo, wt, cmds, e, commit) if e else _by_helper(loom, repo, wt, cmds, name, commit)
    run = Run(list(cmds), name, SYSTEMS.get(str(title).lower(), "another system"), time.monotonic() - began, all(c["rc"] == 0 for c in checks),
              at=time.time(), tree=state[0], parents=state[1])
    limits.took("full", run.seconds, run.ok, name)
    if bad := next((c for c in checks if c["rc"] != 0), None):
        return run, f"`{bad['cmd']}` failed there:\n{bad['tail']}"
    for c in checks:
        n, which = skipped(c["tail"])
        run.skips[c["cmd"]] = which
        known = next((set(r.skips[c["cmd"]]) for _, r in reversed(_all(loom, repo)) if r.on == MA.MAIN and c["cmd"] in r.skips), set())
        if n and (n != len(which) or set(which) - known):
            run.ok, run.but = False, f"it skipped {n} test{'' if n == 1 else 's'} that may run here"
            return run, run.but
    return run, ""


# What the common test programs say of the tests they skipped: how many, and which
COUNTS = re.compile(r"\b(?:skipped|ignored|pending)\b[ \t]*[=:]?[ \t]*(\d+)|\b(\d+)[ \t]+(?:tests?[ \t]+)?(?:skipped|ignored|pending)\b", re.I)
WHICH = re.compile(r"^(?:skipped (?P<weave>.+?): |(?P<unittest>\S+ \([^)]*\)).* \.\.\. skipped\b|SKIPPED \[(?P<times>\d+)\] (?P<pytest>\S+): "
                   r"|(?P<verbose>\S+::\S+) SKIPPED\b|\s*--- SKIP: (?P<go>\S+)|ok \d+ - (?P<tap>.+?) # SKIP\b)", re.M)


def skipped(text: str) -> tuple[int, list[str]]:
    """(how many tests were skipped, those that are named). Fewer names than tests: nobody can tell which they were."""
    which = []
    for m in WHICH.finditer(text):
        name = next(m[k] for k in ("weave", "unittest", "pytest", "verbose", "go", "tap") if m[k])
        which += [name] if not m["times"] else [f"{name} {i}" for i in range(int(m["times"]))]
    return max(sum(int(a or b) for a, b in COUNTS.findall(text)), len(which)), which


# ---------------------------------------------------------------- on a paired computer: a signed job for its Helper

def _by_helper(loom, repo, wt: Path, cmds: list[str], name: str, commit: str) -> tuple[list[dict], str]:
    m = loom.machines.get(name) or MA.Machine(name, helper=True)
    m.post = post = getattr(m, "post", None) or outpost.Outpost(loom, m)
    if no := post.down() or post.cant(repo):
        raise outpost.OutpostError(no)
    outpost.no_secret(loom, cmds, name)
    near = wt.with_name(f"{wt.name}--full")         # never made here: only its name counts, for a Compose project of its own there
    loom._cf[str(near)] = loom.compose_of(wt)
    ref, env, limit = f"refs/weave/check/{near.name}", loom.stack_env(near, repo, m), loom.c("run", "command_timeout", 900)
    way, job = post.way(repo), ""
    try:
        job = post.send("check", repo, project=MA.clone_name(repo.path), ticket="full tests", cmds=cmds, ref=ref, files=None, worktree=wt.name, env=env,
                        command_timeout=limit, commits=outpost.commits_for(post, repo, {ref: commit}))
        # as long as they may take there, and once more for a run that is before them
        return _wait(post, way, job, cmds, time.time() + 2 * limit * len(cmds) + outpost.CHECK_ROOM + (helper.BEAT_SLOW if way.slow else 0)), post.state().get("system", "")
    except BaseException:
        if job:
            with contextlib.suppress(mail.MailError):       # one that it hasn't taken yet is no longer wanted
                way.delete(mail.JOBS, f"job-{job}")
        raise
    finally:
        if env:
            loom.free_slot(env["COMPOSE_PROJECT_NAME"], machine=name)


def _wait(post, way, job: str, cmds: list[str], end: float) -> list[dict]:
    """The checks of this job, as its Helper signed them. Read where the Helper put them, never from a file kept here."""
    name, bad, sent, taken = f"result-{job}", 0, time.time(), False
    poll = max(float(os.environ.get("WEAVE_WAIT_POLL", "5")), outpost.FRESH_SLOW if way.slow else 0)
    while time.time() < end:
        data = None
        with contextlib.suppress(mail.MailError):
            data = way.read(mail.RESULTS, name)
        if data:
            try:
                got = answer(post.keys, name, data, job, cmds)
            except mail.Refused:
                if (bad := bad + 1) >= REFUSED:
                    raise
            else:
                with contextlib.suppress(mail.MailError):
                    way.delete(mail.RESULTS, name)
                return got
        elif why := post.down():
            raise outpost.OutpostError(why)
        elif not taken and time.time() - sent > UNTAKEN * (2 if way.slow else 1):
            with contextlib.suppress(mail.MailError):
                if f"job-{job}" in way.names(mail.JOBS):
                    raise outpost.OutpostError(f"{post.m.name} didn't take the tests in time")
                taken = True
        time.sleep(poll)
    raise outpost.OutpostError(f"{post.m.name} sent no result of the full tests in time")


def answer(keys: mail.Keys, name: str, data: bytes, job: str, cmds: list[str]) -> list[dict]:
    """What a Helper's own script measured for this job: one result for each command. Raises for anything else."""
    d = keys.unseal(mail.RESULTS, name, data)
    if d.get("id") != job or d.get("kind") != "check":
        raise mail.Refused(f"{name} answers another job")
    if d.get("error"):
        raise NotCounted(d["error"])
    return _complete(d.get("checks"), cmds)


def _complete(checks, cmds: list[str]) -> list[dict]:
    if not isinstance(checks, list) or [c.get("cmd") for c in checks] != list(cmds) or any(type(c.get("rc")) is not int for c in checks):
        raise NotCounted("it was stopped before every command had run")
    return [{"cmd": c["cmd"], "rc": c["rc"], "tail": str(c.get("tail") or "")} for c in checks]


# ---------------------------------------------------------------- on the computer of a Test copy: a worktree of its own, over the user's ssh

def op_tests(q, src):
    """Runs there, inside spool_far.py (`F`): the commands in a new worktree of one commit beside the Test copy, which itself stays as it is."""
    folder = F.the_folder(q["folder"])
    c = F.load(F.copy_file(folder))
    if c.get("kind") != "test" or c.get("id") != q["copy"]:
        raise F.Far("that folder isn't this Test copy any more")
    repo = F.os.path.realpath(F.os.path.join(folder, q["at"]))
    if q.get("ask"):
        return {"has": (F.git(repo, "for-each-ref", "--sort=-committerdate", "--count=60", "--format=%(objectname)") or "").split()}
    wt, ref = f"{folder}.tests-{q['job']}", f"refs/weave/check/{q['job']}"
    bundle = wt + ".bundle"
    try:
        if q["size"]:
            with open(bundle, "wb") as fh:
                fh.write(src.read(q["size"]))
            F.git(repo, "fetch", "--quiet", "--no-tags", "--no-auto-maintenance", bundle, f"+{q['in']}:{ref}")
        else:
            F.git(repo, "update-ref", ref, q["commit"])
        F.git(repo, "worktree", "add", "--quiet", "--detach", wt, ref)
        for f in q["files"]:
            a, b = F.os.path.join(repo, f), F.os.path.join(wt, f)
            if not F.os.path.isfile(a) or F.os.path.lexists(b):
                continue
            if F.git(wt, "check-ignore", "-q", "--", f, check=False) is None or not (F.os.path.realpath(b) + F.os.sep).startswith(F.os.path.realpath(wt) + F.os.sep):
                raise F.Far("a file that git ignores in the Test copy isn't ignored in this commit")
            F.os.makedirs(F.os.path.dirname(b), exist_ok=True)
            F.shutil.copyfile(a, b)
            F.os.chmod(b, 0o600)
        at = F.slash(F.os.path.relpath(wt, folder))

        def run(cmds):
            """As `op_run`, but that one also notes what a run left in the Test copy. This one runs beside it: what changes in there is the user's."""
            tool = F.os.path.join(F.os.path.dirname(F.weave_versions()[q["version"]]), "errand.py")
            r = F.subprocess.run([F.sys.executable, tool, "copy", folder], input=F.json.dumps({"commands": [[at, x] for x in cmds], "timeout": q["timeout"]}).encode(),
                                 env=F.login_env(), stdout=F.subprocess.PIPE, stderr=F.subprocess.DEVNULL)
            if r.returncode:
                raise F.Far("weave there couldn't run the tests")
            return F.json.loads(F.decode(r.stdout).splitlines()[-1])
        if q["setup"] and any(r["rc"] for r in run(q["setup"])):
            raise F.Far("setting up a worktree failed there")
        if F.git(wt, "rev-parse", "HEAD").strip() != q["commit"] or F.git(wt, "status", "--porcelain").strip():
            raise F.Far("the files there aren't exactly those of the commit")
        return {"results": run(q["cmds"])}
    finally:
        with F.contextlib.suppress(OSError):
            F.os.unlink(bundle)
        F.git(repo, "worktree", "remove", "--force", wt, check=False)
        if F.os.path.isdir(wt):
            F.drop_tree(wt)
        F.git(repo, "worktree", "prune", check=False)
        F.git(repo, "update-ref", "-d", ref, check=False)


def _there(ssh, data: bytes = b"", **req) -> dict:
    """`Ssh.call` for `op_tests`: that one goes along with spool_far.py."""
    far = spool.FAR_SOURCE.read_text(encoding="utf-8").rpartition("\nif __name__ ==")[0]
    code = f"{far}\nimport types\nF = types.SimpleNamespace(**globals())\n\n{inspect.getsource(op_tests)}\nOPS['tests'] = op_tests\nserve()\n".encode()

    def feed(w):
        w.write(b"%d\n" % len(code) + code + json.dumps({"op": "tests", "size": len(data), **req}).encode() + b"\n" + data)
        w.flush()
    rc, out = ssh._run("tests", ssh.far("tests"), feed)
    got = next((json.loads(x[len(F.MARK):]) for x in out.splitlines() if x.startswith(F.MARK)), None)
    if got is None or "far" in got:
        raise spool.SpoolError(f"on {ssh.target}: {got['far']}" if got else f"{ssh.target} stopped during the tests (exit {rc})")
    return got["ok"]


def _in_copy(loom, repo, wt: Path, cmds: list[str], e: dict, commit: str) -> tuple[list[dict], str]:
    top, name, version = loom.top, e["name"], CH._api(loom).LOOM_VERSION
    plan = wtsetup.load(repo.path, loom.base_of(repo), lambda _: None) if loom.rset(repo, "worktree", "setup", True) else None
    setup = [c for _, c in plan.scripts] if plan else []
    d = hidden.of(top.root) or {}
    fine = {*d.get("commands", []), *e.get("tests", [])}
    if not (e.get("secrets") or e.get("history")):
        fine |= {*selvage.project_tests(top), *setup}
    if new := [c for c in [*setup, *cmds] if c not in fine]:
        raise NotCounted(f"you haven't said yes to `{new[0]}` in {name}, which holds secrets (weave copies run {name})")
    if loom.compose_of(wt):
        raise NotCounted(f"its tests may start Docker, and weave does that only on a paired computer, not in the Test copy {name}")
    files = wtsetup.included(repo.path, plan) if plan else []
    if d:
        files = list(dict.fromkeys([*files, *errand.hidden_in(d, errand.repo_of(d, repo.path))]))
    with contextlib.closing(spool.connect(e["to"], batch=True)) as ssh:
        ssh.find()
        have = ssh.call("versions")["weave"]
        if version not in have:
            raise NotCounted(f"{e['to']} has weave {', '.join(sorted(have)) or '(none)'} and this computer has {version}; make them the same")
        about = {"folder": e["folder"], "copy": e["id"], "at": F.slash(os.path.relpath(repo.path, top.root))}
        has = _there(ssh, ask=True, **about)["has"]
        if odd := [x for x in helper.secrets_in(repo.path, [commit], has) if x not in (e.get("history") or [])]:
            raise NotCounted(f"{', '.join(odd[:3])} looks like a secret and isn't in {name} yet, so nothing was sent")
        ref = "refs/weave/check/full"
        known = [f"^{x}" for x in has if re.fullmatch(r"[0-9a-f]{40,64}", x) and MA.has_here(repo.path, x)][:100]
        data, inside = MA.pack(repo.path, {ref: commit}, known)
        got = _there(ssh, data, job=mail.job_id(), commit=commit, files=files, setup=setup, cmds=list(cmds), version=version,
                     timeout=loom.c("run", "command_timeout", 900), **{"in": inside.get(ref, "")}, **about)["results"]
        return _complete([{"cmd": c, "rc": r["rc"], "tail": "\n".join(r["out"].rstrip().splitlines()[-30:])} for c, r in zip(cmds, got)], cmds), ssh.system


# ---------------------------------------------------------------- what the user and a pull request are told

def took(seconds: float) -> str:
    return f"{max(1, round(seconds))} s" if seconds < 90 else f"{round(seconds / 60)} min"


def line(r: Run) -> str:
    """For the user alone: it has the computer's name."""
    how = "passed" if r.ok or r.but else "failed"
    on = f"{fastest.say(r.on)} ({r.system})"
    return f"{how} on {on} on {time.strftime('%Y-%m-%d at %H:%M', time.localtime(r.at))}, in {took(r.seconds)}" + (f"; {r.but}" if r.but else "")


def _tested(loom, slug: str) -> list[tuple[object, list[Run]]]:
    """(repo, the runs of the work as it is now) for each repo of a Change that names its full tests."""
    done = [t for t in loom.in_change(slug).values() if t.state == "INTEGRATED"]
    return [(r, runs(loom, r, pulls.sha(r.path, f"refs/heads/{loom.feature_branch(slug)}"))) for r in loom.feature_repos(done) if loom.suite_of(r)]


def said(loom, slug: str) -> list[str]:
    """Where the full tests of a finished Change ran, for the question whether to merge it, and how to have more of them first."""
    got = _tested(loom, slug)
    out = [f"Full tests{f' of {loom.repo_label(r)}' if len(got) > 1 else ''}: {line(x)}" for r, xs in got for x in xs]
    return [*out, f"More tests first: weave check full {slug} (or `here`, or a computer, after it)"] if got else []


def for_pull(loom, slug: str, repo=None) -> str:
    """The same for a pull request, which others read: the system, never the computer."""
    return "\n".join(f"Full tests {'passed' if x.ok or x.but else 'failed'} on {x.system} on {time.strftime('%Y-%m-%d at %H:%M UTC', time.gmtime(x.at))}, in {took(x.seconds)}{f', but {x.but}' if x.but else ''}."
                     for r, xs in _tested(loom, slug) for x in xs if repo is None or r.name == repo.name)


# ---------------------------------------------------------------- weave check full

def command(loom, words: list[str]) -> None:
    """The user wants the full tests once more. It runs them, also when a run counts already."""
    given = words[2:]
    if not loom:
        raise names.Problem("run this in a project's folder")
    loom.require_orch()
    loom.require_role("orchestrator")
    if not 1 <= len(given) <= 2 or given[0].startswith("-"):
        raise names.Problem("say which Feature: weave check full FEATURE [here|COMPUTER]")
    if copies.test_copy(loom.top):
        raise names.Problem("this is a Test copy. Run it where the Live copy is")
    slug, on = given[0], given[1] if len(given) > 1 else ""
    others = _others(loom)
    if on and on not in fastest.HERE and on not in others:
        raise names.Problem(f"weave can't run tests on {on}. It can on: {', '.join(['here', *others])}")
    import lend
    if CH.feature_of(slug) in {CH.feature_of(k) for k in lend.away(loom)}:
        raise names.Problem(f"'{slug}' is lent to another copy. Bring it back first: weave copies lend")
    tix = [t for t in loom.in_change(slug).values() if t.state == "INTEGRATED"]
    repos = [r for r in loom.feature_repos(tix) if loom.suite_of(r)]
    if not repos:
        raise names.Problem(f"nothing of '{slug}' is merged yet" if not tix else "this project names no full test run ([verify] suite in .orchestrator/config.toml)")
    with loom.lock():
        bad = [x for r in repos if (x := _again(loom, slug, r, on, sorted({n for t in tix for n in t.needs})))]
    if bad:
        raise names.Problem("\n".join(bad))


def _again(loom, slug: str, repo, on: str, needs: list[str]) -> str:
    """Run them on what the Change is now. What went wrong, or ''."""
    cmds, wt = loom.suite_of(repo), loom.integration_worktree(slug, repo)
    loom.ensure_worktree(wt, loom.feature_branch(slug), repo=repo)
    commit, state = _git(wt, "rev-parse", "HEAD"), _state(wt)
    if state != _of(wt, commit):
        return f"{wt} has uncommitted changes, so nothing was tested"
    if not on:
        a = fastest.choose(loom, "full", needs, cmds, repo)
        on = a.computer or MA.MAIN
        say(loom, f"the full tests run on {fastest.say(on)}: {a.why}")
    try:
        if on in fastest.HERE:
            run, failed = here(loom, repo, wt, cmds, slug)
            why = f"`{failed[0]}` failed:\n{failed[1]}" if failed else ""
            loom.stack_down(wt, repo, slug)
        else:
            run, why = run_on(loom, repo, wt, cmds, on, commit, state)
    except PROBLEMS as exc:
        return loom.clean(f"the full tests didn't run on {on}: {exc}")
    keep(loom, repo, commit, run)
    print(loom.clean(f"Full tests: {line(run)}"))
    return "" if run.ok or run.but else loom.clean(why)
