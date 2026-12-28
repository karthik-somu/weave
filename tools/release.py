#!/usr/bin/env python3
"""Build a release's files from the commit that is checked out (ADR-0042). It publishes nothing.

    python3 tools/release.py [--out dist]

Makes weave-mac.zip, weave-linux.zip and weave-windows.zip, each with the shared code and that system's own parts, and
copies install.sh and install.ps1 beside them. The same commit always gives the same bytes."""
from __future__ import annotations

import argparse
import io
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "skills/weave/scripts"))
import install  # noqa: E402

MOST = 3_500_000     # bytes an install may take


def files(repo: Path, tree: str) -> dict[str, bytes]:
    """What an install needs, as git has it, so that no line ends of this computer get in."""
    tar = subprocess.run(["git", "-c", "core.autocrlf=false", "archive", "--format=tar", tree, "skills", "LICENSE"], cwd=repo, check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        return {m.name: t.extractfile(m).read() for m in t if m.isfile()}


def build(repo: Path, out: Path, tree: str = "HEAD") -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    every, made = files(repo, tree), []
    parts = {x for names in install.PARTS.values() for x in names}
    for name, own in install.PARTS.items():
        mine = {p: b for p, b in every.items() if Path(p).name not in parts - set(own)}
        if (n := sum(map(len, mine.values()))) > MOST:
            raise SystemExit(f"weave for {name} is {n / 1e6:.2f} MB; an install may take {MOST / 1e6} MB")
        made.append(out / f"weave-{name}.zip")
        with zipfile.ZipFile(made[-1], "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(mine):
                info = zipfile.ZipInfo(p, (1980, 1, 1, 0, 0, 0))
                info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                z.writestr(info, mine[p])
    for name in ("install.sh", "install.ps1"):
        data = subprocess.run(["git", "show", f"{tree}:{name}"], cwd=repo, check=True, capture_output=True).stdout
        made.append(out / name)
        made[-1].write_bytes(data)
    return made


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="dist")
    a = ap.parse_args()
    made = build(REPO, Path(a.out))
    v, sha = install.version(REPO), subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, encoding="utf-8").stdout.strip()
    for p in made:
        print(f"{p}  {p.stat().st_size / 1e6:.2f} MB")
    print(f"weave {v} from {sha}. Nothing is published. To publish it:\n  gh release create v{v} " + " ".join(map(str, made)) + f" --title 'weave {v}' --notes-file NOTES.md")
