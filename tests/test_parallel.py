"""Tests for how CI runs the tests: in parts, and not again for code that passed (parallel.py, passed.py)."""
from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import parallel
import passed
import quick  # noqa: F401  (no background git)
from test_loom import sh

HERE = Path(__file__).resolve().parent
WORKFLOWS = HERE.parent / ".github" / "workflows"


class PartTests(unittest.TestCase):
    def test_the_parts_together_are_every_test_once(self):
        loader = unittest.TestLoader()
        ids = [t.id() for t in parallel.every(loader.discover(str(HERE)))]
        self.assertGreater(len(ids), 700)
        for n in (1, 2, 3, 4, 7):
            ps = parallel.parts(ids, n)
            self.assertEqual(len(ps), n)
            self.assertEqual(sorted(i for p in ps for i in p), sorted(ids))
            self.assertEqual(ps, parallel.parts(ids, n))

    def test_the_parts_take_about_as_long_as_each_other(self):
        ids = [f"test_rejoin.C{c}.test_{t}" for c in range(9) for t in range(6)] + [f"test_new.C{c}.test_{t}" for c in range(40) for t in range(5)]
        took = [sum(parallel.SECONDS.get(i.split(".")[0], 1) for i in p) for p in parallel.parts(ids, 3)]
        self.assertLess(max(took) - min(took), 0.1 * max(took))

    def test_the_runner_runs_one_part_and_fails_when_it_is_empty_or_wrong(self):
        def run(*a):
            return subprocess.run([sys.executable, str(HERE / "parallel.py"), "-j", "2", "-k", "test_types.", *a], capture_output=True, encoding="utf-8")
        rs = [run("--part", f"{m}/2") for m in (1, 2)]
        self.assertEqual([r.returncode for r in rs], [0, 0], rs)
        ran = [re.findall(r"(?m)^(test_\S+) \.\.\. ", r.stdout) for r in rs]
        every = [t.id() for t in parallel.every(unittest.TestLoader().discover(str(HERE), pattern="test_types.py"))]
        self.assertEqual(sorted(ran[0] + ran[1]), sorted(every))
        self.assertIn(f"part 1 of 2, {len(every)} tests in all", rs[0].stdout)
        self.assertNotEqual(run("--part", "99/99").returncode, 0)     # nothing in it: a part that runs nothing never passes
        for bad in ("0/3", "4/3", "2", "a/b"):
            self.assertIn("isn't a part", run("--part", bad).stderr)


def steps(workflow: str) -> list[str]:
    """The text of each step of a workflow. The standard library reads no YAML."""
    return re.split(r"(?m)^      - ", (WORKFLOWS / workflow).read_text(encoding="utf-8"))[1:]


def runs_on(system: str, step: str) -> bool:
    """Whether a step of the tests' job runs on this system: Linux, Windows or macOS."""
    when = re.search(r"(?m)^        if: runner\.os (==|!=) '(\w+)'$", step)
    return not when or (when[2] == system) == (when[1] == "==")


class WorkflowTests(unittest.TestCase):
    def test_the_sandbox_has_loopback(self):
        [tests] = [s for s in steps("tests.yml") if "tests/parallel.py" in s and runs_on("Linux", s)]
        outside, sandbox, inside = tests.partition("unshare -rn ")
        self.assertTrue(sandbox, "the Linux tests run in no sandbox")
        self.assertEqual(tests.count("unshare -rn"), 1, "the check and the tests share one sandbox")
        probe = "socket.create_connection(("
        self.assertIn(probe, outside)           # reachable outside, so that a block inside means something
        self.assertNotIn("tests/", outside)
        up, check, loopback, run = (inside.find(x) for x in ("ip link set lo up", "for host in api.github.com 1.1.1.1", "127.0.0.1", "tests/parallel.py"))
        self.assertTrue(0 <= up < check < loopback < run, (up, check, loopback, run))
        self.assertIn("is reachable inside the sandbox", inside[check:run])
        self.assertIn("exit 1", inside[check:run])

    def test_trials_run_everywhere(self):
        for system in ("Linux", "Windows", "macOS"):
            with self.subTest(system=system):
                ran = [s for s in steps("tests.yml") if runs_on(system, s) and "-m unittest discover -s tests/trials" in s]
                self.assertEqual(len(ran), 1)
                if system == "Linux":           # in the sandbox, as every test there
                    self.assertIn("tests/trials", ran[0].partition("unshare -rn ")[2])
        self.assertEqual(sorted(f.name for f in (HERE / "trials").glob("test*.py")), ["test_common.py", "test_runs.py"])

    def test_a_readme_change_runs_the_guide(self):
        self.assertIn("README.md", passed.DOCS)     # which docs.yml runs for (test_the_workflows_name_the_same_docs)
        self.assertTrue([s for s in steps("docs.yml") if re.search(r"-m unittest discover -s tests -p test_guide\.py", s)])


class PassedTests(unittest.TestCase):
    ENV = {"GITHUB_API_URL": "https://api.invalid", "GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t", "GITHUB_RUN_ATTEMPT": "1"}

    def setUp(self):
        for p in (mock.patch.dict("os.environ", self.ENV), redirect_stderr(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def to_run(self, answer):
        """The parts left when GitHub answers each lookup with what `answer` gives for the name asked."""
        def urlopen(ask, timeout):
            return io.BytesIO(json.dumps(answer(ask.full_url.rpartition("name=")[2])).encode())
        with mock.patch("urllib.request.urlopen", urlopen):
            return [j["part"] for j in passed.to_run("3.11", 3)]

    @staticmethod
    def artifact(name, expired=False, head=1):
        return {"artifacts": [{"name": name, "expired": expired, "workflow_run": {"repository_id": 1, "head_repository_id": head}}]}

    def test_only_parts_without_a_record_run(self):
        every = ["1/3", "2/3", "3/3"]
        self.assertEqual(self.to_run(self.artifact), [])
        self.assertEqual(self.to_run(lambda n: {"artifacts": []}), every)
        self.assertEqual(self.to_run(lambda n: self.artifact(n) if "part2of3" in n else {"artifacts": []}), ["1/3", "3/3"])
        self.assertEqual(self.to_run(lambda n: self.artifact(n, expired=True)), every)
        self.assertEqual(self.to_run(lambda n: self.artifact(n, head=2)), every)      # made by a fork
        self.assertEqual(self.to_run(lambda n: self.artifact(n + "x")), every)
        with mock.patch.dict("os.environ", GITHUB_RUN_ATTEMPT="2"):
            self.assertEqual(self.to_run(self.artifact), every)

    def test_a_lookup_that_fails_runs_the_tests(self):
        for answer in (lambda n: {}, lambda n: [], lambda n: {"artifacts": [{"name": n}]}, lambda n: 1 / 0):
            self.assertEqual(self.to_run(answer), ["1/3", "2/3", "3/3"])
        with mock.patch("urllib.request.urlopen", side_effect=OSError("no network")):
            self.assertEqual(len(passed.to_run("3.11", 3)), 3)
            linux, windows = passed.to_run("3.11", 1)[0], passed.to_run("3.11", 1, "windows-latest")[0]
            self.assertNotEqual(linux["record"], windows["record"])       # a pass on one system says nothing of the other

    def jobs(self, answer=lambda n: {"artifacts": []}, windows=True):
        """The jobs that `look` of tests.yml asks for, with the numbers of parts that it names there."""
        workflow = (WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
        linux = re.search(r'passed\.py --python "\$PYTHON" (--parts \d+) \$OTHERS ', workflow)[1]
        others = re.search(r"OTHERS: .*&& '(--windows \d+ --mac \d+)' \|\| ''", workflow)[1]
        argv = ["--python", "3.11", *linux.split(), *(others.split() if windows else [])]
        def urlopen(ask, timeout):
            return io.BytesIO(json.dumps(answer(ask.full_url.rpartition("name=")[2])).encode())
        out = io.StringIO()
        with mock.patch("urllib.request.urlopen", urlopen), mock.patch.object(passed, "code_hash", lambda: "c0de"), redirect_stdout(out):
            passed.main(argv)
        return json.loads(out.getvalue().removeprefix("jobs="))

    def test_parts_cover_each_test_once(self):
        jobs = self.jobs()
        ids = [t.id() for t in parallel.every(unittest.TestLoader().discover(str(HERE)))]
        for on, n in (("ubuntu-latest", 3), ("windows-latest", 5), ("macos-latest", 4)):
            with self.subTest(on=on):
                asked = [parallel.part_arg(j["part"]) for j in jobs if j["on"] == on]
                self.assertEqual(asked, [(m, n) for m in range(1, n + 1)])
                split = parallel.parts(ids, n)
                self.assertEqual(sorted(i for m, _ in asked for i in split[m - 1]), sorted(ids))
        self.assertEqual({j["on"] for j in self.jobs(windows=False)}, {"ubuntu-latest"})     # a draft: neither Windows nor a Mac

    def test_records_differ(self):
        records = [j["record"] for j in self.jobs()]
        self.assertEqual(len(set(records)), len(records))
        every = self.jobs()
        def only(names):
            return self.jobs(lambda n: self.artifact(n) if n in names else {"artifacts": []})
        three = {f"passed-c0de-windows-py3.11-part{m}of3" for m in (1, 2, 3)}      # what a record of 3 parts was called
        self.assertEqual(only(three), every)
        for system in ("ubuntu-latest", "windows-latest", "macos-latest"):
            left = only({j["record"] for j in every if j["on"] == system})
            self.assertEqual(left, [j for j in every if j["on"] != system], system)

    def test_the_hash_changes_with_the_code_and_not_with_the_docs(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            sh("git init -q -b main && git config user.email t@t && git config user.name t && mkdir -p docs/adr skills/docs .github && echo a > a.py "
               "&& echo a > README.md && echo a > skills/README.md && git add . && git commit -qm a", repo)
            seen = [passed.code_hash(repo)]
            sh("echo b > README.md; echo b > docs/adr/1.md; echo b > GLOSSARY.md; echo b > CHANGELOG.md; git add -A && git commit -qm docs", repo)
            self.assertEqual(passed.code_hash(repo), seen[0])
            for change in ("echo b > a.py", "git update-index --chmod=+x a.py && chmod +x a.py", "git mv a.py b.py", "echo b > skills/README.md", "echo b > skills/docs/x.md", "echo b > .github/w.yml"):
                sh(f"{change}; git add -A && git commit -qm code", repo)
                self.assertNotIn(passed.code_hash(repo), seen, change)
                seen.append(passed.code_hash(repo))

    def test_the_workflows_name_the_same_docs(self):
        for f in ("tests.yml", "docs.yml"):
            lists = re.findall(r"paths(?:-ignore)?: (\[.*\])", (WORKFLOWS / f).read_text())
            self.assertEqual([json.loads(x) for x in lists], [passed.DOCS] * 2, f)


if __name__ == "__main__":
    unittest.main()
