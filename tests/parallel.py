"""Run every test, several at once: python3 tests/parallel.py [-j N] [-k NAME] [--part 1/3]

The same tests as `python3 -m unittest discover -s tests`, which still works. Each worker is its own process and runs one
test at a time; every test makes its own folder, so none can see another's files.
`--part 1/3` runs the first of three parts that take about as long as each other: CI gives each part its own computer."""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import time
import traceback
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

# About how many seconds one test takes on CI, for the files where that is well over one. Only the balance of the parts
# depends on it: a file that isn't here is still run.
SECONDS = {"test_rejoin": 9, "test_windows": 3.4, "test_treadle": 3.2, "test_spool": 3, "test_leads": 2.6, "test_hubs": 2.6, "test_machines": 2}


def every(suite) -> list[unittest.TestCase]:
    return [t for x in suite for t in (every(x) if isinstance(x, unittest.TestSuite) else [x])]


def parts(ids: list[str], n: int) -> list[list[str]]:
    """The tests in n parts, each test in exactly one. The same list always gives the same parts, so n computers agree
    without talking. A class stays whole, since its tests share a starting repo that takes long to make."""
    classes: dict[str, list[str]] = {}
    for i in ids:
        classes.setdefault(i.rpartition(".")[0], []).append(i)
    took = {c: len(ts) * SECONDS.get(c.split(".")[0], 1) for c, ts in classes.items()}
    out, total = [[] for _ in range(n)], [0.0] * n
    for c in sorted(classes, key=lambda c: (-took[c], c)):   # the longest first, each to the part with the least so far
        k = total.index(min(total))
        out[k] += classes[c]
        total[k] += took[c]
    return out


def part_arg(text: str) -> tuple[int, int]:
    m, _, n = text.partition("/")
    if not (m.isdecimal() and n.isdecimal() and 1 <= int(m) <= int(n)):
        raise argparse.ArgumentTypeError(f"{text!r} isn't a part such as 1/3")
    return int(m), int(n)


def run_one(test_id: str) -> dict:
    """In a worker: run one test and say how it went."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    began = time.time()
    suite = unittest.defaultTestLoader.loadTestsFromName(test_id)
    r = unittest.TestResult()
    suite.run(r)
    bad = [("ERROR", str(t), text) for t, text in r.errors] + [("FAIL", str(t), text) for t, text in r.failures]
    bad += [("UNEXPECTED SUCCESS", str(t), "") for t in r.unexpectedSuccesses]
    return {"id": test_id, "ran": r.testsRun, "bad": bad, "skipped": [(str(t), why) for t, why in r.skipped],
            "seconds": time.time() - began}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-j", type=int, default=0, help="tests at once (default: one per CPU, at least 2)")
    ap.add_argument("-k", default="", help="only tests whose name contains this")
    ap.add_argument("--part", type=part_arg, default=(1, 1), metavar="M/N", help="only part M of N")
    ap.add_argument("--slowest", type=int, default=0, help="also list the N slowest tests")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")       # Windows writes to a file or a CI log in a code page without `→`
    jobs = a.j or max(2, os.cpu_count() or 2)
    pycache = tempfile.mkdtemp(prefix="weave-pycache-")   # before anything imports loom: every worker shares it
    os.environ["PYTHONPYCACHEPREFIX"] = pycache
    sys.pycache_prefix, sys.dont_write_bytecode = pycache, False
    os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
    began = time.time()
    try:
        # importing here also shows a file that can't be imported, as unittest does, and fills the shared cache
        loader = unittest.TestLoader()
        ids = [t.id() for t in every(loader.discover(str(HERE))) if a.k in t.id()]
        found, (m, n) = len(ids), a.part
        ids = parts(ids, n)[m - 1]
        bad, skipped, times, ran = [("ERROR", "import", x) for x in loader.errors], [], [], 0
        with cf.ProcessPoolExecutor(jobs, mp_context=mp.get_context("spawn")) as pool:
            waiting = {pool.submit(run_one, i): i for i in ids}
            for f in cf.as_completed(waiting):
                i = waiting[f]
                try:
                    r = f.result()
                except Exception:   # a worker died: that is a failure of the run, never a test left out
                    r = {"ran": 0, "bad": [("ERROR", i, traceback.format_exc())], "skipped": [], "seconds": 0.0}
                ran += r["ran"]
                bad += r["bad"]
                skipped += r["skipped"]
                times.append((r["seconds"], i))
                word = "/".join(sorted({b[0] for b in r["bad"]})) or ("skipped" if r["skipped"] else "ok")
                print(f"{i} ... {word} ({r['seconds']:.1f}s)", flush=True)
    finally:
        shutil.rmtree(pycache, ignore_errors=True)
    for kind, name, text in bad:
        print(f"\n{'=' * 70}\n{kind}: {name}\n{'-' * 70}\n{text}")
    for name, why in skipped:
        print(f"skipped {name}: {why}")
    for s, i in sorted(times, reverse=True)[:a.slowest]:
        print(f"{s:6.1f}s  {i}")
    print(f"\nRan {ran} of {len(ids)} tests in {time.time() - began:.0f}s, {jobs} at once" + (f" (part {m} of {n}, {found} tests in all)" if n > 1 else ""))
    ok = not bad and ran == len(ids) and ran > 0
    print("OK" + (f" (skipped={len(skipped)})" if skipped else "") if ok else f"FAILED ({len(bad)} failures or errors)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
