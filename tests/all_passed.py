"""For CI: wait for every workflow that had to run on a pull request and report one result.

    python3 tests/all_passed.py --repo owner/name --pr 42 --sha <commit>

Uses GitHub's own read-only token (GITHUB_TOKEN) and standard library only.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import passed

DOCS_WORKFLOW = "docs.yml"
TESTS_WORKFLOW = "tests.yml"
GOOD_CONCLUSIONS = {"success", "skipped"}


def _api_get(path: str) -> object:
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    token = os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request(
        f"{base}{path}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def pr_files(repo: str, pr: int) -> list[str]:
    """Return every changed file path in the pull request."""
    files: list[str] = []
    page = 1
    while True:
        batch = _api_get(f"/repos/{repo}/pulls/{pr}/files?per_page=100&page={page}")
        if not batch:
            break
        for item in batch:
            files.append(item["filename"])
            if item.get("previous_filename"):
                files.append(item["previous_filename"])
        if len(batch) < 100:
            break
        page += 1
    return files


def required_workflows(files: list[str]) -> list[str]:
    """Which workflows had to run for these changed files."""
    workflows: list[str] = []
    if any(passed.is_docs(f) for f in files):
        workflows.append(DOCS_WORKFLOW)
    if any(not passed.is_docs(f) for f in files):
        workflows.append(TESTS_WORKFLOW)
    return workflows


def _workflow_runs(repo: str, workflow: str, sha: str) -> list[dict]:
    q = urllib.parse.urlencode({"head_sha": sha, "event": "pull_request", "per_page": 100})
    data = _api_get(f"/repos/{repo}/actions/workflows/{workflow}/runs?{q}")
    return list(data.get("workflow_runs", []))


def _run_jobs(repo: str, run_id: int) -> list[dict]:
    jobs: list[dict] = []
    page = 1
    while True:
        data = _api_get(f"/repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100&page={page}")
        batch = data.get("jobs", [])
        if not batch:
            break
        jobs.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return jobs


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def _latest_run(runs: list[dict], sha: str, min_created_at: str = "") -> dict | None:
    """Return the newest pull_request run matching `sha`, ignoring older commits."""
    cutoff = _parse_iso(min_created_at) if min_created_at else None
    matching = [
        r for r in runs
        if r.get("head_sha") == sha
        and r.get("event", "pull_request") == "pull_request"
        and (cutoff is None or (r.get("created_at") and _parse_iso(r["created_at"]) >= cutoff))
    ]
    if not matching:
        return None
    return max(matching, key=lambda r: (r.get("run_number", 0), r.get("run_attempt", 0), r.get("id", 0)))


def check_pr(
    repo: str,
    pr: int,
    sha: str,
    *,
    tests_after: str = "",
    start_timeout: float = 600.0,
    poll_interval: float = 15.0,
    max_errors: int = 5,
    sleep=time.sleep,
    now=time.monotonic,
) -> tuple[bool, str]:
    """Wait for every workflow required by the PR's changed files on `sha`."""
    workflows = required_workflows(pr_files(repo, pr))
    if not workflows:
        return True, "no workflows required"

    started_at = now()
    pending = list(workflows)
    consecutive_errors = 0
    while pending:
        still_pending: list[str] = []
        poll_error = False
        for idx, workflow in enumerate(pending):
            min_created_at = tests_after if workflow == TESTS_WORKFLOW else ""
            try:
                run = _latest_run(_workflow_runs(repo, workflow, sha), sha, min_created_at=min_created_at)
                if run is None:
                    if now() - started_at >= start_timeout:
                        return False, f"{workflow}: never started within {int(start_timeout)}s"
                    still_pending.append(workflow)
                    continue
                if run.get("status") != "completed":
                    still_pending.append(workflow)
                    continue
                if run.get("conclusion") not in GOOD_CONCLUSIONS:
                    return False, f"{workflow}: run {run.get('id')} ended {run.get('conclusion')}"
                jobs = _run_jobs(repo, run["id"])
            except (urllib.error.URLError, TimeoutError) as exc:
                if isinstance(exc, urllib.error.HTTPError) and 400 <= exc.code < 500 and exc.code != 429:
                    return False, f"GitHub API error: {exc}"
                consecutive_errors += 1
                if consecutive_errors >= max_errors:
                    return False, f"GitHub API error after {consecutive_errors} attempts: {exc}"
                still_pending.extend(pending[idx:])
                poll_error = True
                break
            if any(j.get("status") != "completed" for j in jobs):
                still_pending.append(workflow)
                continue
            for job in jobs:
                if job.get("conclusion") not in GOOD_CONCLUSIONS:
                    return False, f"{workflow}: job {job.get('name')} ended {job.get('conclusion')}"
        if not poll_error:
            consecutive_errors = 0
        pending = still_pending
        if pending:
            sleep(poll_interval)

    return True, f"passed: {', '.join(workflows)}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="owner/name")
    ap.add_argument("--pr", required=True, type=int, help="pull request number")
    ap.add_argument("--sha", required=True, help="head commit SHA to wait for")
    ap.add_argument("--tests-after", default="", help="ignore tests.yml runs created before this ISO timestamp")
    args = ap.parse_args(argv)
    ok, message = check_pr(args.repo, args.pr, args.sha, tests_after=args.tests_after)
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
