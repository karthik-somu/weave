"""A stand-in for herdr's `hc` with Machines, and for `ssh`. A Machine is a folder that plays another computer's home.

State lives in $FAKE_HC: machines.json (name → state, target, via, why), terms.json, calls.log. JSON shapes follow
`hc schema` 0.1.23 (MachineView, ExecResult, FileReadResult, Terminal)."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ["FAKE_HC"])


def load(name, default):
    p = ROOT / name
    return json.loads(p.read_text()) if p.exists() else default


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
    with open(ROOT / "calls.log", "a") as fh:
        fh.write(json.dumps(argv) + "\n")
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
        if args[0] == "cat" and (ROOT / "cat-fails").exists():
            fail("unavailable", "line lost", 5)
        r = subprocess.run(args, cwd=o.get("--cwd") or h, env=dict(os.environ, HOME=str(h), **env), capture_output=True,
                           stdin=None if "-i" in o else subprocess.DEVNULL)
        return print(json.dumps({"code": r.returncode, "ms": 1, "signal": None, "timed_out": False, "truncated": False,
                                 "stdout": base64.b64encode(r.stdout).decode(), "stderr": base64.b64encode(r.stderr).decode()}))
    if verb == "file":
        o, _, args = options(rest[1:])
        p = home(o["--on"]) / args[0]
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
            home(o["--on"])
            if (ROOT / "run-fails").exists():
                fail("spawn_failed", "no such program", 1)
        a = (f"{o['--on']}/" if o.get("--on") else "") + f"t{len(terms) + 1}"
        terms[a] = {"address": a, "name": o.get("--name"), "argv": args, "cwd": o.get("--cwd"), "state": "live", "turn": 0,
                    "exit_code": None, "status": {"app": "x", "state": "working"}}
        (ROOT / "terms.json").write_text(json.dumps(terms))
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
        (ROOT / f"sent-{ref.replace('/', '-')}.txt").write_text(rest[1])
        return print('{"started": true}')
    if verb == "rm":
        terms.pop(t["address"])
    if verb == "kill":
        t.update(state="finished", exit_code=0)
    if verb in ("rm", "kill"):
        (ROOT / "terms.json").write_text(json.dumps(terms))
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
    h = ROOT / "homes" / name
    sys.exit(subprocess.run(["sh", "-c", " ".join(argv[1:])], cwd=h, env=dict(os.environ, HOME=str(h))).returncode)


if __name__ == "__main__":
    ssh(sys.argv[2:]) if sys.argv[1] == "ssh" else main(sys.argv[2:])
