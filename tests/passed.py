"""For CI: which parts of the tests still have to run for the code that is checked out.

    python3 tests/passed.py --python 3.11 --parts 3 [--windows 5] [--mac 4]    # prints jobs=[{"on": "ubuntu-latest", "python": "3.11", "part": "1/3", "record": ...}, ...]

A part that passes leaves an artifact named after the code, the system, the Python version and the part (`record`). A part whose
record is there already is left out. Artifacts, not actions/cache: a cache made on a pull request can't be read on main.
Whenever something can't be told, the part runs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# What docs.yml checks instead. Keep this the same as the lists in tests.yml and docs.yml (test_parallel.py compares them).
DOCS = ["docs/**", "README.md", "GLOSSARY.md", "CHANGELOG.md"]


def is_docs(path: str) -> bool:
    return any(path.startswith(d[:-2]) if d.endswith("/**") else path == d for d in DOCS)


def code_hash(repo: Path = REPO) -> str:
    """Every file of the commit that is checked out but the docs: name, mode and content. The workflow and the test runner
    are among them, so a change to either runs the tests again."""
    listed = subprocess.run(["git", "ls-tree", "-r", "-z", "--full-tree", "HEAD"], cwd=repo, check=True, capture_output=True).stdout
    files = [f for f in listed.split(b"\0") if f and not is_docs(os.fsdecode(f.partition(b"\t")[2]))]
    if not files:
        raise ValueError("no files in the commit")
    return hashlib.sha256(b"\0".join(files)).hexdigest()[:32]


def recorded(name: str) -> bool:
    """Whether this repo has an artifact with this name that hasn't expired, made by one of its own branches."""
    url = f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}/actions/artifacts?name={urllib.parse.quote(name)}"
    ask = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(ask, timeout=20) as r:
        found = json.load(r)["artifacts"]
    return any(a["name"] == name and a["expired"] is False
               and a["workflow_run"]["head_repository_id"] == a["workflow_run"]["repository_id"] for a in found)


def to_run(python: str, n: int, on: str = "ubuntu-latest") -> list[dict]:
    """The parts without a record. "Re-run all jobs" runs every part: whoever presses it wants the tests run."""
    system = {"windows": "-windows", "macos": "-mac"}.get(on.partition("-")[0], "")
    code, again = code_hash(), os.environ.get("GITHUB_RUN_ATTEMPT", "1") != "1"
    out = []
    for m in range(1, n + 1):
        job = {"on": on, "python": python, "part": f"{m}/{n}", "record": f"passed-{code}{system}-py{python}-part{m}of{n}"}
        try:
            done = not again and recorded(job["record"])
        except Exception as e:   # whatever went wrong, the answer is to run the tests
            print(f"couldn't look up {job['record']}, so it runs: {e!r}", file=sys.stderr)
            done = False
        print(f"{on}, Python {python}, part {job['part']}: {'passed before with this code' if done else 'to run'}", file=sys.stderr)
        if not done:
            out.append(job)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--python", required=True)
    ap.add_argument("--parts", type=int, required=True, help="the number of parts on Linux")
    ap.add_argument("--windows", type=int, default=0, metavar="N", help="on Windows too, in N parts")
    ap.add_argument("--mac", type=int, default=0, metavar="N", help="on a Mac too, in N parts")
    a = ap.parse_args(argv)
    asked = (("ubuntu-latest", a.parts), ("windows-latest", a.windows), ("macos-latest", a.mac))
    print("jobs=" + json.dumps([job for on, n in asked for job in to_run(a.python, n, on)]))


if __name__ == "__main__":
    main()
