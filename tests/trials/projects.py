"""Throwaway projects and homes for a trial: python3 tests/trials/projects.py project|group|home [-- COMMAND...]

project: a small git repo. group: two small repos, each with a local bare remote. home: a home folder with a build of weave
of the current commit in it (`--weave` puts one in the home of a project or group too). COMMAND runs there, with the
throwaway home; without one a shell opens. All of it is cleared when that ends."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import common
import system


def project(folder: Path) -> Path:
    """A small git repo with one commit."""
    folder.mkdir(parents=True)
    (folder / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (folder / "README.md").write_text(f"# {folder.name}\n\nMade up, for a trial.\n", encoding="utf-8")
    common.git(folder, "init", "-q", "-b", "main")
    for k, v in (("user.name", "trial"), ("user.email", "trial")):      # so that what runs in it can commit
        common.git(folder, "config", k, v)
    common.git(folder, "add", "-A")
    common.git(folder, "commit", "-qm", "A small app")
    return folder


def group(folder: Path) -> Path:
    """A folder with two small repos, `app` and `lib`, and beside it a local bare remote for each."""
    remotes = folder.parent / "remotes"
    for name in ("app", "lib"):
        bare = remotes / f"{name}.git"
        bare.mkdir(parents=True)
        common.git(bare, "init", "-q", "--bare", "-b", "main")
        repo = project(folder / name)
        common.git(repo, "remote", "add", "origin", str(bare))
        common.git(repo, "push", "-q", "-u", "origin", "main")
    return folder


def build(home: Path, repo: Path = common.REPO) -> Path:
    """Install weave as the current commit of `repo` would be released into `home`, with the installer a release has."""
    sys.path.insert(0, str(repo / "tools"))
    import release
    home.mkdir(parents=True, exist_ok=True)
    out, new = home.parent / "release", home.parent / "unpacked"
    release.build(repo, out)
    with zipfile.ZipFile(out / f"weave-{system.NAME}.zip") as z:
        z.extractall(new)
    r = subprocess.run([sys.executable, "-B", str(new / "skills" / "weave" / "scripts" / "install.py")], env=common.throwaway_env(home),
                       cwd=home, capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if r.returncode:
        raise common.TrialError(f"the build of weave wasn't installed: {(r.stderr or r.stdout).strip()[-400:]}")
    return home / ".weave" / "app"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    at = argv.index("--") if "--" in argv else len(argv)
    ap = argparse.ArgumentParser(prog="projects.py", description=__doc__.splitlines()[0])
    ap.add_argument("kind", choices=("project", "group", "home"))
    ap.add_argument("--weave", action="store_true", help="put a build of weave in the throwaway home")
    ap.add_argument("--keep", action="store_true", help="don't clear it; `weave settings leftovers` removes it later")
    a, cmd = ap.parse_args(argv[:at]), argv[at + 1:]
    common.interruptible()
    try:
        with common.workspace(keep=a.keep) as root:
            home = root / "home"
            home.mkdir()
            if a.weave or a.kind == "home":
                build(home)
            where = home if a.kind == "home" else project(root / "app") if a.kind == "project" else group(root / "group")
            print(f"A throwaway {a.kind} in {where}, with the home folder {home}", flush=True)
            env = common.throwaway_env(home)
            if not cmd:         # a shell of the user's own keeps the terminal, so Ctrl+C is its own too
                print("Leave the shell to clear it all.", flush=True)
                return subprocess.run([os.environ.get("SHELL") or shutil.which("powershell") or "/bin/sh"], cwd=where, env=env).returncode
            if sys.stdin.isatty():      # it may ask something, so it gets the terminal too
                return subprocess.run(system.program(cmd), cwd=where, env=env).returncode
            with common.running(system.program(cmd), root, cwd=where, env=env) as p:
                return p.wait()
    except common.TrialError as exc:
        print(f"projects.py: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"projects.py: {exc.filename} isn't on this computer", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
