"""A stand-in for herdr's `hc` with Machines, and for `ssh`. A Machine is a folder that plays another computer's home.

State lives in $FAKE_HC: machines.json (name → state, target, via, why), terms.json, calls.log. JSON shapes follow
`hc schema` 0.1.23 (MachineView, ExecResult, FileReadResult, Terminal).

A Machine with "os": "windows" behaves as the real PC did on 2026-12-23: only programs on its PATH start (not `sh`),
Git's sh.exe loses the quotes of an argument, `$HOME` is /c/Users/… and paths must be C:/…, git's system setting is
core.autocrlf=true, ssh is refused, and hc keeps the first 8 MB of output."""
import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if os.name == "nt":
    import msvcrt

ROOT = Path(os.environ["FAKE_HC"])
os.environ.pop("MSYS_NO_PATHCONV", None)      # quick.py's stand-ins set it for themselves
PC_HOME = "C:/Users/pc user"
GIT = "C:/Program Files/Git"
KEPT = 8_000_000
SH = "sh" if os.name != "nt" else next(str(d / "bin/sh.exe") for d in Path(shutil.which("git")).parents if (d / "bin/sh.exe").exists() and (d / "cmd").exists())
SHIMS = {"cygpath": 'printf "%s\\n" "$2"', "sha256sum": f'exec "{sys.executable}" -c "import hashlib,sys; '
         'print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest(), 0)"', "uname": "echo MINGW64_NT-10.0"}


def load(name, default):
    p = ROOT / name
    return json.loads(p.read_text()) if p.exists() else default


def put(name, text):
    """A whole file or none: a test, or another of these, may read it at any moment."""
    new = ROOT / f"new-{os.getpid()}"
    new.write_text(text)
    for left in range(200, -1, -1):
        try:
            return os.replace(new, ROOT / name)
        except PermissionError:           # Windows, while somebody reads the old one
            if not left:
                raise
            time.sleep(0.01)


def note(name, x):
    """One line more in a log. loom runs several of these at once, and Windows can write two lines over each other."""
    with open(ROOT / (name + ".lock"), "a") as held:
        while os.name == "nt":
            try:
                msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.005)
        with open(ROOT / name, "a") as fh:
            fh.write(json.dumps(x) + "\n")


def native(x):
    """A path of Git's sh as Windows has it. The folder for temporary files, where the tests are, is `/tmp` there."""
    x = re.sub(r"(^|=)/tmp/", lambda m: m[1] + tempfile.gettempdir().replace("\\", "/") + "/", x)
    return re.sub(r"(^|=)/([a-z])/", lambda m: f"{m[1]}{m[2].upper()}:/", x)


def fail(kind, message, code):
    print(json.dumps({"error": {"hint": "", "kind": kind, "message": message}}), file=sys.stderr)
    sys.exit(code)


def home(on):
    m = load("machines.json", {}).get(on)
    if not m:
        fail("machine_unknown", f'unknown machine "{on}"', 4)
    if m["state"] != "connected":
        fail("unavailable", f"{on} is {m['state']}", 5)
    return ROOT / "homes" / on


def windows(on):
    return load("machines.json", {}).get(on, {}).get("os") == "windows"


def on_pc(args, o, env, h):
    """Run a program on the fake PC. Its home folder is C:/Users/pc user in everything loom sends or gets."""
    there, here = PC_HOME, h.as_posix()
    cwd = o.get("--cwd") or there
    if not re.match(r"[A-Za-z]:/", cwd):
        fail("invalid_params", f"no folder {cwd}", 2)
    if args[0] == "where.exe":
        if (ROOT / "no-git").exists():
            return 1, b"", b"INFO: Could not find files\r\n"
        return 0, GIT.replace("/", "\\").encode() + b"\\cmd\\git.exe\r\n", b""
    if args[0] == "cmd.exe":
        return 0, there.replace("/", "\\").encode() + b"\\AppData\\Local\r\n", b""
    if args[0] != f"{GIT}/bin/sh.exe" or (ROOT / "no-git").exists():
        fail("spawn_failed", f"cannot start {args[0]}: program not found", 1)
    args = [SH] + [a if re.search(r"\s", a) or not a else re.sub("['\"]", "", a) for a in args[1:]]
    if args[1] == "-c" and "base64 -d" in args[2]:
        script = base64.b64decode(args[3]).decode()
        note("pc.log", shlex.split(script))
        args[3] = base64.b64encode(script.replace(there, here).encode()).decode()
    shims = ROOT / "shims"
    if not shims.exists():
        shims.mkdir()
        for name, body in SHIMS.items() if os.name != "nt" else ():      # a real PC has them
            (shims / name).write_text(f"#!/bin/sh\n{body}\n")
            (shims / name).chmod(0o755)
        (ROOT / "gitconfig").write_text("[core]\n\tautocrlf = true\n")
    e = dict(os.environ, HOME=here, GIT_CONFIG_SYSTEM=str(ROOT / "gitconfig"), PATH=f"{shims}{os.pathsep}{os.environ['PATH']}", **env)
    try:
        r = subprocess.run(args, cwd=cwd.replace(there, here), env=e, capture_output=True, timeout=int(o["--timeout"]),
                           stdin=None if "-i" in o else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        print(json.dumps({"code": None, "ms": 1, "signal": None, "timed_out": True, "truncated": False, "stdout": "", "stderr": ""}))
        sys.exit(0)
    return r.returncode, r.stdout.replace(here.encode(), there.encode()), r.stderr.replace(here.encode(), there.encode())


def options(args, flags=("--bg", "--json", "--outlive-parent", "-i")):
    o, env = {}, {}
    while args and args[0].startswith("-"):
        a = args.pop(0)
        if a == "--":
            break
        if a in flags:
            o[a] = True
        elif a == "--env":
            k, _, v = args.pop(0).partition("=")
            env[k] = v
        else:
            o[a] = args.pop(0)
    return o, env, args


def main(argv):
    note("calls.log", argv)
    verb, rest = argv[0], argv[1:]
    if verb == "server":
        return print("{}") if not (ROOT / "down").exists() else sys.exit(1)
    if verb == "machine":
        assert rest[0] == "ls", f"loom must only list Machines, not {rest}"
        return print(json.dumps({"machines": [dict({"name": n, "id": n, "host": n, "version": "0.1.23"}, **m)
                                              for n, m in load("machines.json", {}).items()]}))
    if verb == "exec":
        o, env, args = options(rest)
        h = home(o["--on"])
        if os.name == "nt" and not windows(o["--on"]):       # `/c/x`, a Mac's path here, would be `C:\\c\\x` to git.exe
            args = [native(a) for a in args]
            o = {k: native(v) if isinstance(v, str) else v for k, v in o.items()}
        if args[0] == "cat" and (ROOT / "cat-fails").exists():
            fail("unavailable", "line lost", 5)
        if windows(o["--on"]):
            code, out, err = on_pc(args, o, env, h)
        elif os.name == "nt" and args[-1] == "uname -s":     # a Mac played on Windows
            code, out, err = 0, b"Darwin\n", b""
        else:
            r = subprocess.run([SH if args[0] == "sh" else args[0], *args[1:]], cwd=o.get("--cwd") or h, env=dict(os.environ, HOME=str(h), **env), capture_output=True,
                               stdin=None if "-i" in o else subprocess.DEVNULL)
            code, out, err = r.returncode, r.stdout, r.stderr
        return print(json.dumps({"code": code, "ms": 1, "signal": None, "timed_out": False, "truncated": len(out) > KEPT,
                                 "stdout": base64.b64encode(out[:KEPT]).decode(), "stderr": base64.b64encode(err).decode()}))
    if verb == "file":
        o, _, args = options(rest[1:])
        h = home(o["--on"])
        if windows(o["--on"]) and not re.match(r"[A-Za-z]:/", args[0]):
            fail("not_found", f"no file {args[0]}", 3)
        name = args[0].replace(PC_HOME, str(h)) if windows(o["--on"]) else args[0]
        p = h / (native(name) if os.name == "nt" else name)
        if rest[0] == "write":
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(sys.stdin.buffer.read())
            return print("{}")
        if not p.exists():
            fail("not_found", f"no file {p}", 3)
        try:
            text = p.read_bytes().decode()
        except UnicodeDecodeError:
            fail("not_text", f"{p} is not UTF-8 text", 1)
        return print(json.dumps({"first": 1, "last": 1, "lines": 1, "text": text}))
    terms = load("terms.json", {})
    if verb == "run":
        o, _, args = options(rest)
        if o.get("--on"):
            h = home(o["--on"])
            if windows(o["--on"]) and not Path((o.get("--cwd") or "").replace(PC_HOME, str(h))).is_dir():
                fail("spawn_failed", f"no folder {o.get('--cwd')}", 1)
            if (ROOT / "run-fails").exists():
                fail("spawn_failed", "no such program", 1)
        a = (f"{o['--on']}/" if o.get("--on") else "") + f"t{len(terms) + 1}"
        terms[a] = {"address": a, "name": o.get("--name"), "argv": args, "cwd": o.get("--cwd"), "state": "live", "turn": 0,
                    "exit_code": None, "status": {"app": "x", "state": "working"}}
        put("terms.json", json.dumps(terms))
        return print(json.dumps(terms[a]))
    ref = rest[0]
    if "/" in ref:
        home(ref.split("/")[0])
    t = terms.get(ref) or next((x for x in terms.values() if x["name"] == ref and "/" not in x["address"]), None)
    if not t:
        fail("not_found", f'no terminal "{ref}"', 3)
    if verb == "wait":
        return print(json.dumps({"terminal": ref, "ended": True, "reason": "status", "status": "idle", "turn": 0, "children": []}))
    if verb == "send":
        put(f"sent-{ref.replace('/', '-')}.txt", rest[1])
        return print('{"started": true}')
    if verb == "rm":
        terms.pop(t["address"])
    if verb == "kill":
        t.update(state="finished", exit_code=0)
    if verb in ("rm", "kill"):
        put("terms.json", json.dumps(terms))
        return print("{}")
    print(json.dumps(t))


def ssh(argv):
    """`ssh [options] <target> <command>`, as git and loom call it."""
    while argv[0].startswith("-"):
        argv = argv[2:] if argv[0] in ("-o", "-p") else argv[1:]
    target = argv[0].removeprefix("ssh://")
    name = next((n for n, m in load("machines.json", {}).items()
                 if m.get("target", "").split(":")[0] == target.split(":")[0]), None)
    if not name or load("machines.json", {})[name]["state"] != "connected":
        print("ssh: connect: no route to host", file=sys.stderr)
        sys.exit(255)
    if windows(name):
        print("Permission denied (publickey,password,keyboard-interactive).", file=sys.stderr)
        sys.exit(255)
    h = ROOT / "homes" / name
    sys.exit(subprocess.run([SH, "-c", " ".join(argv[1:])], cwd=h, env=dict(os.environ, HOME=str(h))).returncode)


if __name__ == "__main__":
    ssh(sys.argv[2:]) if sys.argv[1] == "ssh" else main(sys.argv[2:])
