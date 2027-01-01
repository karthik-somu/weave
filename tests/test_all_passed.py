"""Tests for the All checks PR gate (tests/all_passed.py and .github/workflows/all-checks.yml)."""
from __future__ import annotations

import io
import json
import re
import unittest
import urllib.error
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import all_passed
import quick  # noqa: F401  (no background git)

HERE = Path(__file__).resolve().parent
WORKFLOW = HERE.parent / ".github" / "workflows" / "all-checks.yml"


def _fake_urlopen(routes):
    """Return a fake urlopen that dispatches GET requests by URL path + query to `routes`."""
    def urlopen(req, timeout=20):
        url = req.full_url
        data = routes(url)
        return io.BytesIO(json.dumps(data).encode("utf-8"))
    return urlopen


class AllPassedTests(unittest.TestCase):
    ENV = {
        "GITHUB_API_URL": "https://api.invalid",
        "GITHUB_TOKEN": "test-token",
    }

    def setUp(self):
        for p in (mock.patch.dict("os.environ", self.ENV), redirect_stderr(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def test_docs_only(self):
        seen_urls = []

        def routes(url):
            seen_urls.append(url)
            if "/pulls/42/files" in url:
                return [{"filename": "docs/adr/0001.md"}, {"filename": "README.md"}]
            if "/actions/workflows/docs.yml/runs" in url:
                return {
                    "workflow_runs": [
                        {
                            "id": 101,
                            "run_number": 1,
                            "run_attempt": 1,
                            "head_sha": "sha-docs",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/actions/runs/101/jobs" in url:
                return {
                    "jobs": [
                        {"name": "Docs check", "status": "completed", "conclusion": "success"}
                    ]
                }
            raise AssertionError(f"unexpected request: {url}")

        with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
            ok, message = all_passed.check_pr("owner/repo", 42, "sha-docs", sleep=lambda _: None)

        self.assertTrue(ok, message)
        self.assertEqual(message, "passed: docs.yml")
        self.assertTrue(any("/actions/workflows/docs.yml/runs" in u for u in seen_urls), seen_urls)
        self.assertTrue(any("/actions/runs/101/jobs" in u for u in seen_urls), seen_urls)
        self.assertFalse(any("tests.yml" in u for u in seen_urls), seen_urls)

    def test_waits_for_the_newest_commit(self):
        polls = {"runs": 0, "jobs": 0}
        slept = []

        def routes(url):
            if "/pulls/7/files" in url:
                return [{"filename": "loom.py"}]
            if "/actions/workflows/tests.yml/runs" in url:
                polls["runs"] += 1
                old_success = {
                    "id": 10,
                    "run_number": 9,
                    "run_attempt": 1,
                    "head_sha": "sha-old",
                    "event": "pull_request",
                    "status": "completed",
                    "conclusion": "success",
                }
                if polls["runs"] == 1:
                    # Only the older commit's successful run exists so far; must be ignored
                    return {"workflow_runs": [old_success]}
                if polls["runs"] == 2:
                    newest = {
                        "id": 20,
                        "run_number": 2,
                        "run_attempt": 1,
                        "head_sha": "sha-new",
                        "event": "pull_request",
                        "status": "in_progress",
                        "conclusion": None,
                    }
                    return {"workflow_runs": [newest, old_success]}
                newest = {
                    "id": 20,
                    "run_number": 2,
                    "run_attempt": 1,
                    "head_sha": "sha-new",
                    "event": "pull_request",
                    "status": "completed",
                    "conclusion": "success",
                }
                old_failed = dict(old_success, conclusion="failure")
                return {"workflow_runs": [newest, old_failed]}
            if "/actions/runs/20/jobs" in url:
                polls["jobs"] += 1
                if polls["jobs"] == 1:
                    return {
                        "jobs": [
                            {"name": "What has to run", "status": "completed", "conclusion": "success"},
                            {"name": "Python 3.11, part 1/3", "status": "in_progress", "conclusion": None},
                        ]
                    }
                return {
                    "jobs": [
                        {"name": "What has to run", "status": "completed", "conclusion": "success"},
                        {"name": "Python 3.11, part 1/3", "status": "completed", "conclusion": "skipped"},
                    ]
                }
            raise AssertionError(f"unexpected request: {url}")

        with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
            ok, message = all_passed.check_pr(
                "owner/repo", 7, "sha-new", poll_interval=5.0, sleep=slept.append
            )

        self.assertTrue(ok, message)
        self.assertEqual(message, "passed: tests.yml")
        self.assertEqual(polls["runs"], 4)
        self.assertEqual(polls["jobs"], 2)
        self.assertEqual(slept, [5.0, 5.0, 5.0])

    def test_failed_cancelled_and_missing(self):
        for bad in ("failure", "cancelled", "timed_out"):
            with self.subTest(run_conclusion=bad):
                def routes(url, conclusion=bad):
                    if "/pulls/9/files" in url:
                        return [{"filename": "loom.py"}]
                    if "/actions/workflows/tests.yml/runs" in url:
                        return {
                            "workflow_runs": [
                                {
                                    "id": 30,
                                    "run_number": 1,
                                    "run_attempt": 1,
                                    "head_sha": "sha-bad",
                                    "event": "pull_request",
                                    "status": "completed",
                                    "conclusion": conclusion,
                                }
                            ]
                        }
                    raise AssertionError(f"unexpected request: {url}")

                with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
                    ok, message = all_passed.check_pr("owner/repo", 9, "sha-bad", sleep=lambda _: None)

                self.assertFalse(ok, f"expected failure for {bad}")
                self.assertIn(bad, message)

        # Run says success, but one job inside it failed
        with self.subTest(job_conclusion="failure"):
            def job_failed_routes(url):
                if "/pulls/9/files" in url:
                    return [{"filename": "loom.py"}]
                if "/actions/workflows/tests.yml/runs" in url:
                    return {
                        "workflow_runs": [
                            {
                                "id": 31,
                                "run_number": 1,
                                "run_attempt": 1,
                                "head_sha": "sha-job-bad",
                                "event": "pull_request",
                                "status": "completed",
                                "conclusion": "success",
                            }
                        ]
                    }
                if "/actions/runs/31/jobs" in url:
                    return {
                        "jobs": [
                            {"name": "What has to run", "status": "completed", "conclusion": "success"},
                            {"name": "Python 3.11, part 1/3", "status": "completed", "conclusion": "failure"},
                        ]
                    }
                raise AssertionError(f"unexpected request: {url}")

            with mock.patch("urllib.request.urlopen", _fake_urlopen(job_failed_routes)):
                ok, message = all_passed.check_pr("owner/repo", 9, "sha-job-bad", sleep=lambda _: None)

            self.assertFalse(ok)
            self.assertIn("failure", message)

        # Missing workflow that never starts within the 10-minute (600s) limit
        clock = {"t": 0.0}

        def advance(dt):
            clock["t"] += dt
            if clock["t"] > 1200.0:
                raise RuntimeError("did not time out after 10 minutes")

        def missing_routes(url):
            if "/pulls/9/files" in url:
                return [{"filename": "loom.py"}, {"filename": "README.md"}]
            if "/actions/workflows/docs.yml/runs" in url:
                return {
                    "workflow_runs": [
                        {
                            "id": 40,
                            "run_number": 1,
                            "run_attempt": 1,
                            "head_sha": "sha-miss",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/actions/runs/40/jobs" in url:
                return {"jobs": [{"name": "Docs check", "status": "completed", "conclusion": "success"}]}
            if "/actions/workflows/tests.yml/runs" in url:
                return {"workflow_runs": []}
            raise AssertionError(f"unexpected request: {url}")

        with mock.patch("urllib.request.urlopen", _fake_urlopen(missing_routes)):
            ok, message = all_passed.check_pr(
                "owner/repo", 9, "sha-miss", poll_interval=60.0, sleep=advance, now=lambda: clock["t"]
            )

        self.assertFalse(ok)
        self.assertIn("tests.yml", message)
        self.assertGreaterEqual(clock["t"], 600.0)

    def test_a_replaced_run(self):
        seen_urls = []

        def routes(url):
            seen_urls.append(url)
            if "/pulls/11/files" in url:
                return [{"filename": "loom.py"}]
            if "/actions/workflows/tests.yml/runs" in url:
                return {
                    "workflow_runs": [
                        # Cancelled run from an older commit replaced by the newer push
                        {
                            "id": 50,
                            "run_number": 4,
                            "run_attempt": 1,
                            "head_sha": "sha-older",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "cancelled",
                        },
                        # Earlier cancelled run on the same commit replaced by a newer run
                        {
                            "id": 51,
                            "run_number": 5,
                            "run_attempt": 1,
                            "head_sha": "sha-newest",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "cancelled",
                        },
                        # The active replacement run on the newest commit
                        {
                            "id": 52,
                            "run_number": 6,
                            "run_attempt": 2,
                            "head_sha": "sha-newest",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "success",
                        },
                    ]
                }
            if "/actions/runs/52/jobs" in url:
                self.assertIn("filter=latest", url)
                return {
                    "jobs": [
                        {"name": "What has to run", "status": "completed", "conclusion": "success"},
                        {"name": "Python 3.11, part 1/3", "status": "completed", "conclusion": "success"},
                    ]
                }
            raise AssertionError(f"unexpected request (cancelled run counted?): {url}")

        with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
            ok, message = all_passed.check_pr("owner/repo", 11, "sha-newest", sleep=lambda _: None)

        self.assertTrue(ok, message)
        self.assertFalse(any("/runs/50/" in u or "/runs/51/" in u for u in seen_urls), seen_urls)

    def test_paginated_pr_files(self):
        def routes(url):
            if "/pulls/12/files" in url and url.endswith("&page=1"):
                return [{"filename": f"docs/page-{i}.md"} for i in range(100)]
            if "/pulls/12/files" in url and url.endswith("&page=2"):
                return [{"filename": "loom.py"}]
            if "/actions/workflows/docs.yml/runs" in url:
                return {
                    "workflow_runs": [
                        {
                            "id": 60,
                            "run_number": 1,
                            "run_attempt": 1,
                            "head_sha": "sha-paged",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/actions/runs/60/jobs" in url:
                return {"jobs": [{"name": "Docs check", "status": "completed", "conclusion": "success"}]}
            if "/actions/workflows/tests.yml/runs" in url:
                return {
                    "workflow_runs": [
                        {
                            "id": 61,
                            "run_number": 1,
                            "run_attempt": 1,
                            "head_sha": "sha-paged",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/actions/runs/61/jobs" in url:
                return {"jobs": [{"name": "Python 3.11, part 1/3", "status": "completed", "conclusion": "success"}]}
            raise AssertionError(f"unexpected request: {url}")

        with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
            ok, message = all_passed.check_pr("owner/repo", 12, "sha-paged", sleep=lambda _: None)

        self.assertTrue(ok, message)
        self.assertEqual(message, "passed: docs.yml, tests.yml")

    def test_ready_for_review_waits_for_new_tests_run(self):
        for draft_conclusion in ("success", "cancelled"):
            with self.subTest(draft_conclusion=draft_conclusion):
                polls = {"tests": 0}
                slept = []

                def routes(url, conclusion=draft_conclusion):
                    if "/pulls/15/files" in url:
                        return [{"filename": "loom.py"}, {"filename": "README.md"}]
                    if "/actions/workflows/docs.yml/runs" in url:
                        # docs.yml does not re-run on ready_for_review; its earlier run must still count
                        return {
                            "workflow_runs": [
                                {
                                    "id": 70,
                                    "run_number": 1,
                                    "run_attempt": 1,
                                    "head_sha": "sha-ready",
                                    "event": "pull_request",
                                    "created_at": "2026-12-31T16:40:00Z",
                                    "status": "completed",
                                    "conclusion": "success",
                                }
                            ]
                        }
                    if "/actions/runs/70/jobs" in url:
                        return {"jobs": [{"name": "Docs check", "status": "completed", "conclusion": "success"}]}
                    if "/actions/workflows/tests.yml/runs" in url:
                        polls["tests"] += 1
                        draft_run = {
                            "id": 71,
                            "run_number": 1,
                            "run_attempt": 1,
                            "head_sha": "sha-ready",
                            "event": "pull_request",
                            "created_at": "2026-12-31T16:40:00Z",
                            "status": "completed",
                            "conclusion": conclusion,
                        }
                        if polls["tests"] == 1:
                            return {"workflow_runs": [draft_run]}
                        ready_run = {
                            "id": 72,
                            "run_number": 2,
                            "run_attempt": 1,
                            "head_sha": "sha-ready",
                            "event": "pull_request",
                            "created_at": "2026-12-31T16:50:02Z",
                            "status": "completed",
                            "conclusion": "success",
                        }
                        return {"workflow_runs": [ready_run, draft_run]}
                    if "/actions/runs/72/jobs" in url:
                        return {
                            "jobs": [
                                {"name": "What has to run", "status": "completed", "conclusion": "success"},
                                {"name": "Windows, Python 3.11, part 1/3", "status": "completed", "conclusion": "success"},
                            ]
                        }
                    raise AssertionError(f"unexpected request: {url}")

                with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
                    ok, message = all_passed.check_pr(
                        "owner/repo",
                        15,
                        "sha-ready",
                        tests_after="2026-12-31T16:50:00Z",
                        poll_interval=5.0,
                        sleep=slept.append,
                    )

                self.assertTrue(ok, message)
                self.assertEqual(message, "passed: docs.yml, tests.yml")
                self.assertEqual(polls["tests"], 2)
                self.assertEqual(slept, [5.0])

    def test_retries_transient_api_errors(self):
        with self.subTest("recovers after 502 and timeout"):
            calls = {"runs": 0}
            slept = []

            def routes(url):
                if "/pulls/16/files" in url:
                    return [{"filename": "loom.py"}]
                if "/actions/workflows/tests.yml/runs" in url:
                    calls["runs"] += 1
                    if calls["runs"] == 1:
                        raise urllib.error.HTTPError(url, 502, "Bad Gateway", {}, None)
                    if calls["runs"] == 2:
                        raise TimeoutError("timed out")
                    return {
                        "workflow_runs": [
                            {
                                "id": 80,
                                "run_number": 1,
                                "run_attempt": 1,
                                "head_sha": "sha-retry",
                                "event": "pull_request",
                                "status": "completed",
                                "conclusion": "success",
                            }
                        ]
                    }
                if "/actions/runs/80/jobs" in url:
                    return {"jobs": [{"name": "Python 3.11, part 1/3", "status": "completed", "conclusion": "success"}]}
                raise AssertionError(f"unexpected request: {url}")

            with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
                ok, message = all_passed.check_pr(
                    "owner/repo", 16, "sha-retry", poll_interval=5.0, sleep=slept.append
                )

            self.assertTrue(ok, message)
            self.assertEqual(message, "passed: tests.yml")
            self.assertEqual(calls["runs"], 3)
            self.assertEqual(slept, [5.0, 5.0])

        with self.subTest("gives up after repeated errors"):
            calls = {"runs": 0}
            slept = []

            def failing_routes(url):
                if "/pulls/16/files" in url:
                    return [{"filename": "loom.py"}]
                if "/actions/workflows/tests.yml/runs" in url:
                    calls["runs"] += 1
                    raise urllib.error.URLError("connection reset")
                raise AssertionError(f"unexpected request: {url}")

            with mock.patch("urllib.request.urlopen", _fake_urlopen(failing_routes)):
                ok, message = all_passed.check_pr(
                    "owner/repo", 16, "sha-retry", poll_interval=5.0, sleep=slept.append
                )

            self.assertFalse(ok)
            self.assertIn("connection reset", message)
            self.assertEqual(calls["runs"], 5)
            self.assertEqual(slept, [5.0, 5.0, 5.0, 5.0])

    def test_renamed_code_file_into_docs_requires_tests(self):
        def routes(url):
            if "/pulls/17/files" in url:
                return [{"filename": "docs/moved.md", "previous_filename": "loom.py"}]
            if "/actions/workflows/docs.yml/runs" in url:
                return {
                    "workflow_runs": [
                        {
                            "id": 90,
                            "run_number": 1,
                            "run_attempt": 1,
                            "head_sha": "sha-rename",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/actions/runs/90/jobs" in url:
                return {"jobs": [{"name": "Docs check", "status": "completed", "conclusion": "success"}]}
            if "/actions/workflows/tests.yml/runs" in url:
                return {
                    "workflow_runs": [
                        {
                            "id": 91,
                            "run_number": 1,
                            "run_attempt": 1,
                            "head_sha": "sha-rename",
                            "event": "pull_request",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/actions/runs/91/jobs" in url:
                return {"jobs": [{"name": "Python 3.11, part 1/3", "status": "completed", "conclusion": "success"}]}
            raise AssertionError(f"unexpected request: {url}")

        with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
            ok, message = all_passed.check_pr("owner/repo", 17, "sha-rename", sleep=lambda _: None)

        self.assertTrue(ok, message)
        self.assertEqual(message, "passed: docs.yml, tests.yml")

    def test_mac_and_windows_are_waited_for(self):
        def check(jobs, created="2026-12-31T16:50:02Z", **kw):
            clock = {"t": 0.0}
            def routes(url):
                if "/pulls/18/files" in url:
                    return [{"filename": "loom.py"}]
                if "/actions/workflows/tests.yml/runs" in url:
                    return {"workflow_runs": [{"id": 95, "run_number": 1, "run_attempt": 1, "head_sha": "sha", "event": "pull_request",
                                               "created_at": created, "status": "completed", "conclusion": "success"}]}
                if "/actions/runs/95/jobs" in url:
                    return {"jobs": [{"name": n, "status": "completed", "conclusion": c} for n, c in jobs]}
                raise AssertionError(f"unexpected request: {url}")
            def sleep(s):
                clock["t"] += s
            with mock.patch("urllib.request.urlopen", _fake_urlopen(routes)):
                return all_passed.check_pr("owner/repo", 18, "sha", sleep=sleep, now=lambda: clock["t"], poll_interval=60.0, **kw)

        linux = ("Python 3.11, part 1/3", "success")
        for name in ("Windows, Python 3.11, part 5/5", "Mac, Python 3.11, part 4/4"):
            for conclusion in ("failure", "cancelled", "timed_out"):
                with self.subTest(job=name, conclusion=conclusion):
                    ok, message = check([linux, (name, conclusion)])
                    self.assertFalse(ok)
                    self.assertIn(name, message)
        # Missing: the run from the draft had neither, so once ready it doesn't count, and no newer one starts
        with self.subTest("missing"):
            ok, message = check([linux], created="2026-12-31T16:40:00Z", tests_after="2026-12-31T16:50:00Z")
            self.assertFalse(ok)
            self.assertIn("never started", message)

    def test_it_waits_longer_than_any_job_may_take(self):
        """The limit of All checks: past what has to run first and then the slowest part, with time left for a queue."""
        def limits(name):
            text = (WORKFLOW.parent / name).read_text(encoding="utf-8")
            return [[int(n) for n in re.findall(r"\b\d+\b", line)] for line in re.findall(r"(?m)^    timeout-minutes: ([^#\n]*)", text)]
        [[waits]] = limits("all-checks.yml")
        look, test = limits("tests.yml")
        self.assertGreaterEqual(waits - max(look) - max(test), 60)

    def test_rights(self):
        self.assertTrue(WORKFLOW.is_file(), f"missing workflow file: {WORKFLOW}")
        text = WORKFLOW.read_text(encoding="utf-8")
        code_lines = [line.split("#", 1)[0].rstrip() for line in text.splitlines()]
        code = "\n".join(code_lines)

        # Runs on every pull request to main (including docs-only) and every later push; never pull_request_target
        self.assertNotIn("pull_request_target", code)
        self.assertIn("pull_request:", code)
        self.assertRegex(code, r"branches:\s*\[main\]")
        self.assertIn("synchronize", code)
        self.assertNotRegex(code, r"\bpaths(?:-ignore)?:")
        self.assertRegex(code, r"(?m)^\s+name:\s*All checks\s*$")
        self.assertIn("cancel-in-progress: true", code)

        # Asks only for read rights (no write, write-all, or read-all)
        perm_blocks = list(re.finditer(r"(?m)^([ \t]*)permissions:(.*)$", code))
        self.assertTrue(perm_blocks, "workflow must declare explicit permissions")
        found_scopes = {}
        for match in perm_blocks:
            inline = match.group(2).strip()
            if inline:
                self.assertIn(inline, {"none"}, f"unexpected inline permissions: {inline}")
            indent = len(match.group(1))
            rest = code[match.end():].splitlines()
            for line in rest[1:]:
                if not line.strip():
                    continue
                line_indent = len(line) - len(line.lstrip(" "))
                if line_indent <= indent:
                    break
                scope, _, level = line.strip().partition(":")
                found_scopes[scope.strip()] = level.strip()
        self.assertTrue(found_scopes, "permissions block must list read scopes")
        for scope, level in found_scopes.items():
            self.assertIn(level, {"read", "none"}, f"scope {scope!r} asks for {level!r}, not read")

        # Names no secret and uses only GitHub's own token
        self.assertNotIn("secrets.", code.lower())
        self.assertIn("github.token", code)
        self.assertIn("--tests-after", code)
        self.assertIn("ready_for_review", code)


if __name__ == "__main__":
    unittest.main()
