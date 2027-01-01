"""v0.30: weave installed from a release made for one system, updated and removed (ADR-0042). Every release here is built
from this checkout as it is now; nothing is published or downloaded. Run: python3 -m unittest discover -s tests"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import quick
from quick import SYSTEM_DIRS, fake_bin, folder_link, home, path_of, scratch, sh, system
from test_treadle import QueueCase

import blocks  # noqa: E402
import creel  # noqa: E402
import hidden  # noqa: E402
import install as I  # noqa: E402
import names as N  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import release  # noqa: E402

BASH = shutil.which("bash") if not system.WINDOWS else None
SHELL = shutil.which("powershell") or shutil.which("pwsh")


def built() -> Path:
    """The release files of this checkout, uncommitted changes included. Made once per test process."""
    out = scratch() / "release"
    if not out.exists():
        env = {**os.environ, "GIT_INDEX_FILE": str(scratch() / "index")}
        for cmd in (["read-tree", "HEAD"], ["add", "-A"]):
            subprocess.run(["git", *cmd], cwd=REPO, env=env, check=True, capture_output=True)
        tree = subprocess.run(["git", "write-tree"], cwd=REPO, env=env, check=True, capture_output=True, text=True).stdout.strip()
        release.build(REPO, out, tree)
    return out


def names(file: Path) -> set[str]:
    with zipfile.ZipFile(file) as z:
        return set(z.namelist())


class ReleaseTests(unittest.TestCase):
    def test_each_system_gets_its_own_parts_and_only_what_runs(self):
        every = {n: names(built() / f"weave-{n}.zip") for n in I.PARTS}
        parts = {x for own in I.PARTS.values() for x in own}
        on_disk = {p.name for p in (REPO / "skills/weave/scripts").glob("on_*.py")}
        self.assertEqual(on_disk, parts)          # a new part has to be given to a system
        for n, files in every.items():
            self.assertEqual({Path(f).name for f in files} & parts, set(I.PARTS[n]), n)
            self.assertFalse([f for f in files if not f.startswith("skills/") and f != "LICENSE"], n)
            self.assertFalse([f for f in files if "__pycache__" in f or f.endswith(".pyc")], n)
        shared = [f - {f"skills/weave/scripts/{x}" for x in parts} for f in every.values()]
        self.assertTrue(shared[0] == shared[1] == shared[2])

    def test_an_install_is_at_most_five_megabytes(self):
        for n in I.PARTS:
            with zipfile.ZipFile(built() / f"weave-{n}.zip") as z:
                self.assertLessEqual(sum(i.file_size for i in z.infolist()), release.MOST, n)

    def test_the_two_skills_that_are_always_read_stay_small(self):
        """What starts with every /weave and /weave-run is paid for each time (`docs/proposals/v0-30.md`, 3)."""
        for s in ("weave", "weave-run"):
            self.assertLessEqual(len((REPO / "skills" / s / "SKILL.md").read_bytes()), 10_000, s)

    def test_the_windows_starter_is_ascii(self):
        (REPO / "install.ps1").read_bytes().decode("ascii")      # Windows PowerShell 5.1 would garble anything else


NINE = ("weave", "weave-run", "weave-autorun", "weave-pause", "weave-move", "unravel", "weave-map", "weave-settings", "weave-help")
NEW = ("weave-autorun", "weave-map", "weave-settings")


def skill(name: str) -> str:
    return (REPO / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


class NewSkillTests(unittest.TestCase):
    """`/weave-autorun`, `/weave-map` and `/weave-settings` (v0.34)."""

    def test_new_skills_name_real_commands(self):
        rows = N.rows()
        known = {r.words for r in rows if r.words and r.layer != N.CHAT}
        chat = {r.words for r in rows if r.layer == N.CHAT}
        for name in NEW:
            text = skill(name)
            code = re.findall(r"(?ms)^ *```[a-z]*\n(.*?)^ *```", text)
            spans = re.findall(r"`([^`\n]+)`", re.sub(r"(?ms)^ *```.*?^ *```", "", text)) + [x.strip() for b in code for x in b.splitlines()]
            typed = [x.split() for x in spans if x.startswith(("weave ", "/"))]
            self.assertTrue(typed, name)
            for first, *rest in typed:
                if first.startswith("/"):
                    self.assertIn(first, chat, name)
                    continue
                if rest == ["help", "--all"]:          # names.py answers this one without a row
                    self.assertTrue(N.read(rest).say)
                    continue
                words = []
                for w in rest:
                    if not re.fullmatch(r"[a-z][a-z-]*", w):
                        break                       # a value, such as KEY or <topic>, or an option
                    words.append(w)
                line = f"{name}: weave {' '.join(rest)}"
                self.assertIn(" ".join(words), known, line)
                for option in (w for w in rest if w.startswith("--")):
                    self.assertIn(f"{' '.join(words)} {option}", known, line)

    def test_new_skills_are_only_typed(self):
        for name in NEW:
            head = skill(name).split("---")[1]
            self.assertIn(f"name: {name}\n", head)
            self.assertIn("disable-model-invocation: true", head, name)
            yaml = (REPO / "skills" / name / "agents/openai.yaml").read_text(encoding="utf-8")
            self.assertIn("allow_implicit_invocation: false", yaml, name)
            r = subprocess.run([sys.executable, str(REPO / "skills" / name / "scripts/loom.py"), "help"], cwd=scratch(), capture_output=True,
                               encoding="utf-8", timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_new_skills_are_short(self):
        for name in NEW:
            self.assertLessEqual(len(skill(name).splitlines()), 60, name)
        full = skill("weave-map").partition("\n## `full`")[2].partition("\n## ")[0]
        self.assertRegex(full, "estimate")
        self.assertRegex(full, r"wait for (a|their) yes")


class InstallCase(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="weave install \u00e9 ", ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.top = Path(d.name).resolve()
        self.home, self.bin = self.top / "home", self.top / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        fake_bin(self.bin, "gh", 'echo "no network in tests" >&2; exit 1')
        if not system.WINDOWS:
            fake_bin(self.bin, "curl", "exit 6")
        git = str(Path(shutil.which("git")).parent)
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("WEAVE_", "CLAUDE"))}, **home(self.home),
                    "PATH": path_of(self.bin, Path(sys.executable).parent, git, *SYSTEM_DIRS), "WEAVE_NO_BROWSER": "1",
                    "https_proxy": "http://127.0.0.1:9", "no_proxy": ""}       # nothing here may reach the real releases
        self.app = self.home / ".weave" / "app"
        self.zip = built() / f"weave-{system.NAME}.zip"

    def run_(self, argv, code=0, cwd=None, **kw):
        r = subprocess.run([str(x) for x in argv], cwd=cwd or self.top, env=self.env, capture_output=True, encoding="utf-8", errors="replace", timeout=120, **kw)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def starter(self, *args, code=0, folder=None):
        """install.sh or install.ps1, on its own as after a download (`folder`: where it is)."""
        at = folder or built()
        if system.WINDOWS:
            return self.run_([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", at / "install.ps1", *args])
        return self.run_([BASH, at / "install.sh", *args], code)

    def install(self, *args):
        return self.starter("--from", self.zip, *args)

    def loom(self, *args, code=0, cwd=None):
        return self.run_([sys.executable, self.app / "skills/weave/scripts/loom.py", *args], code, cwd)

    def skills(self, folder=".claude/skills"):
        d = self.home / folder
        return {p.name: I.target(p) for p in d.iterdir()} if d.is_dir() else {}

    def version(self, v):
        """A release that differs only in its version."""
        out = self.top / f"weave-{v}.zip"
        with zipfile.ZipFile(self.zip) as a, zipfile.ZipFile(out, "w") as b:
            for i in a.infolist():
                data = a.read(i)
                if i.filename.endswith("scripts/loom.py"):
                    data = re.sub(rb'^LOOM_VERSION = "[^"]+"', f'LOOM_VERSION = "{v}"'.encode(), data, flags=re.M)
                if i.filename == "skills/weave/reference/lead.md" and v != "0.1":
                    continue                    # and in one file that is gone
                b.writestr(i, data)
        return out


@unittest.skipUnless(BASH or (system.WINDOWS and SHELL), "neither bash nor PowerShell is here")
class InstallTests(InstallCase):
    def test_one_copy_and_a_link_to_it_from_each_harness(self):
        (self.home / ".hermes/skills").mkdir(parents=True)
        out = self.install()
        v = I.version(REPO)
        self.assertRegex(out, rf"weave {re.escape(v)} for {'Linux' if system.NAME == 'linux' else system.TITLE}.*, \d\.\d MB, in ")
        for d in (".claude/skills", ".agents/skills", ".hermes/skills"):
            self.assertEqual(self.skills(d), {s: self.app / "skills" / s for s in I.SKILLS}, d)
        self.assertEqual(self.skills(".gemini/config/skills"), {})
        self.assertEqual({p.name for p in self.app.rglob("on_*.py")}, set(I.PARTS[system.NAME]))
        self.assertEqual({p.name for p in self.app.iterdir()}, {"skills", "LICENSE", "install.json"})
        self.assertIn("/weave <objective>", out)
        self.assertIn("update --remove", out)

    def test_nine_skills_are_linked(self):
        folders = (".claude/skills", ".agents/skills")
        self.install()
        for d in folders:
            self.assertEqual(self.skills(d), {s: self.app / "skills" / s for s in NINE}, d)
        self.loom("uninstall", "--go")

        old = self.top / "weave-0.33.0.zip"            # v0.33: six skills, and an installer that knows only those
        with zipfile.ZipFile(self.zip) as a, zipfile.ZipFile(old, "w") as b:
            for i in a.infolist():
                if i.filename.split("/")[1:2] and i.filename.split("/")[1] in NEW:
                    continue
                data = a.read(i)
                if i.filename.endswith("scripts/install.py"):
                    data = re.sub(rb"(?m)^SKILLS = [^\n]+",
                                  b'SKILLS = ("weave", "weave-run", "weave-pause", "weave-move", "unravel", "weave-help")', data)
                if i.filename.endswith("scripts/loom.py"):
                    data = re.sub(rb'(?m)^LOOM_VERSION = "[^"]+"', b'LOOM_VERSION = "0.33.0"', data)
                b.writestr(i, data)
        self.starter("--from", old)
        self.assertEqual(set(self.skills()), set(NINE) - set(NEW))
        self.loom("update", "--from", self.version("99.1"))
        for d in folders:
            self.assertEqual(self.skills(d), {s: self.app / "skills" / s for s in NINE}, d)

    def test_it_works_from_the_install_with_no_network(self):
        self.install()
        repo = self.top / "proj"
        repo.mkdir()
        self.run_(["git", "init", "-q", "-b", "main"], cwd=repo)
        (repo / "app.py").write_text("x = 1\n")
        self.run_(["git", "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A"], cwd=repo)
        self.run_(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], cwd=repo)
        for args in (["warp"], ["pattern"], ["tapestry"], ["welcome", "--first"], ["draft", "--outline"], ["treadle"],
                     ["skein"], ["host"], ["spool"]):
            self.loom(*args, cwd=repo)
        r = self.run_([sys.executable, self.home / ".claude/skills/unravel/scripts/loom.py", "pattern"], cwd=repo)      # through a link
        self.assertNotIn("Traceback", r)
        self.assertTrue((repo / ".orchestrator/dashboard.html").is_file())

    def test_only_one_skill(self):
        self.install("--only", "unravel")
        self.assertEqual(list(self.skills()), ["unravel"])
        self.install()
        self.assertEqual(set(self.skills()), set(I.SKILLS))
        self.install("--only", "unravel", self.top / "elsewhere")
        self.assertEqual([p.name for p in (self.top / "elsewhere").iterdir()], ["unravel"])
        self.assertEqual(set(self.skills()), set(I.SKILLS))            # the others keep what they have

    def test_moving_from_a_clone_takes_one_command(self):
        clone = self.top / "clone"
        shutil.copytree(REPO / "skills", clone / "skills", ignore=shutil.ignore_patterns("__pycache__"))
        for n in ("install.sh", "install.ps1"):
            shutil.copy(REPO / n, clone / n)
        out = self.starter(folder=clone)
        self.assertIn(f"linked to {clone}", out)
        self.assertEqual(self.skills(), {s: clone / "skills" / s for s in I.SKILLS})
        self.assertFalse(self.app.exists())
        said = self.run_([sys.executable, self.home / ".claude/skills/weave/scripts/loom.py", "update"], 2)
        self.assertIn("runs from a clone", said)
        self.assertIn("runs from a clone", self.run_([sys.executable, clone / "skills/weave/scripts/loom.py", "uninstall"], 2))
        folder_link(self.home / ".claude/skills/weave-status", clone / "skills/weave-status") if not system.WINDOWS else None
        out = self.install()
        self.assertIn(f"The skills no longer link to {clone}. Delete that folder yourself", out)
        self.assertEqual(self.skills(), {s: self.app / "skills" / s for s in I.SKILLS})
        self.assertTrue((clone / "skills/weave/SKILL.md").is_file())       # the clone is the user's

    def test_a_folder_of_the_users_is_left_alone(self):
        mine = self.home / ".claude/skills/unravel"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("mine")
        self.assertIn(f"skipped {mine}", self.install())
        self.loom("uninstall", "--go")
        self.assertEqual((mine / "SKILL.md").read_text(), "mine")

    def test_a_link_of_the_users_is_left_alone(self):
        mine = self.top / "my unravel"
        mine.mkdir()
        (self.home / ".claude/skills").mkdir(parents=True)
        p = self.home / ".claude/skills/unravel"
        folder_link(p, mine)
        out = self.install()
        self.assertIn(f"skipped {p}: it links to {mine}", out)
        self.assertNotIn("no longer link to", out)
        self.loom("update", "--from", self.version("99.1"))
        self.loom("uninstall", "--go")
        self.assertEqual(I.target(p), mine)

    def test_an_update_changes_only_what_is_the_copys(self):
        gone = self.top / "gone" / "skills"
        self.install()
        self.install("--only", "unravel", gone)
        shutil.rmtree(gone.parent)
        clone = self.top / "clone"
        shutil.copytree(REPO / "skills", clone / "skills", ignore=shutil.ignore_patterns("__pycache__"))
        p = self.home / ".claude/skills/unravel"
        I.unlink(p)
        folder_link(p, clone / "skills/unravel")
        new = self.version("99.1")
        self.assertIn("There is an installed copy too", self.run_([sys.executable, clone / "skills/weave/scripts/loom.py", "update", "--from", new], 2))
        out = self.loom("update", "--from", new)
        self.assertIn(f"skipped {gone}: the folder is gone", out)
        self.assertFalse(gone.parent.exists())
        self.assertEqual(I.target(p), clone / "skills/unravel")

    def test_an_update_leaves_no_old_files(self):
        self.install()
        elsewhere = self.top / "other skills"
        self.install("--only", "unravel", elsewhere)
        lead = self.app / "skills/weave/reference/lead.md"
        self.assertTrue(lead.is_file())
        (self.app / "skills/weave/stale.txt").write_text("x")
        out = self.loom("update", "--from", self.version("99.1"))
        self.assertIn(f"weave 99.1 (was {I.version(REPO)})", out)
        self.assertFalse(lead.exists() or (self.app / "skills/weave/stale.txt").exists())
        self.assertEqual([p.name for p in (self.home / ".weave").iterdir() if p.name.startswith("app")], ["app"])
        self.assertEqual(set(self.skills()), set(I.SKILLS))
        self.assertEqual([p.name for p in elsewhere.iterdir()], ["unravel"])

    def test_an_update_that_fails_leaves_the_version_that_was_there(self):
        self.install()
        bad = self.top / "bad.zip"
        bad.write_bytes(self.zip.read_bytes()[:5000])
        self.assertIn("isn't a weave release", self.loom("update", "--from", bad, code=2))
        other = next(n for n in I.PARTS if n != system.NAME and set(I.PARTS[n]) != set(I.PARTS[system.NAME]))
        self.assertIn("is for another system than this one", self.loom("update", "--from", built() / f"weave-{other}.zip", code=2))
        self.assertIn("can't be downloaded: gh says: no network in tests", self.loom("update", code=2))
        self.assertIn("weave", self.loom("help"))

    def test_the_newest_release_is_fetched_with_the_users_sign_in(self):
        self.install()
        for v, want in (("99.2", "weave 99.2 (was "), ("99.2", "weave 99.2 is the newest release"), ("0.1", "weave 99.2 is the newest release (0.1 is")):
            fake_bin(self.bin, "gh", f"""[ "$1 $2 $3 $4 $5" = "release download --repo karthik-somu/weave --pattern" ] || exit 1
cp '{quick.slash(self.version(v))}' "$8/$6\"""")
            self.assertIn(want, self.loom("update"))

    def test_removing_it_leaves_nothing(self):
        before = {p for p in self.home.rglob("*")}
        self.install()
        self.install("--only", "unravel", self.top / "elsewhere")
        (self.home / ".weave/allowances.json").write_text("{}")
        mine = self.top / "mine"
        mine.mkdir()
        folder_link(self.home / ".agents/skills/mine", mine)
        plan = self.loom("uninstall")
        self.assertIn("allowances.json", plan)
        self.assertTrue(self.app.is_dir())                                 # it only said what it would do
        self.loom("uninstall", "--go", cwd=self.app / "skills" if not system.WINDOWS else None)
        left = {p for p in self.home.rglob("*") if not p.is_dir() or I.target(p)} - before
        self.assertEqual(left, {self.home / ".agents/skills/mine"})
        self.assertFalse((self.home / ".weave").exists())
        self.assertEqual(list((self.top / "elsewhere").iterdir()), [])

    def test_removing_it_takes_the_bots_token_too(self):
        phone = self.home / ".weave" / "phone"
        for store in (False, True) if system.NAME == "mac" else (False,):           # the store of this computer is the real one: on a Mac a stand-in says no
            with self.subTest(store=store):
                fake_bin(self.bin, "security", f'echo "$*" >> "{self.top}/asked"; exit 36')
                self.install()
                phone.mkdir()
                (phone / "state.json").write_text(json.dumps({"bot": "made_up_bot", "store": store}))
                (phone / "token").write_text("made-up")
                self.assertIn("with the token of your Telegram bot", self.loom("uninstall"))
                self.assertTrue((phone / "token").exists())
                self.assertEqual("Keychain didn't remove the token of your Telegram bot, so remove the entry" in self.loom("uninstall", "--go"), store)
                self.assertFalse((self.home / ".weave").exists())
                self.assertEqual((self.top / "asked").exists(), store)

    def test_removing_it_takes_its_settings_out_of_the_projects_whose_secrets_it_hid(self):
        self.install()
        shop = self.top / "shop"
        shop.mkdir()
        sh("git init -q", shop)
        with mock.patch.dict(os.environ, self.env):
            hidden.forget()
            blocks.put({"root": str(shop), "repos": {"shop": {"path": str(shop), "trees": str(self.top / "t")}}, "files": [".env"], "vars": [], "commands": [], "on": True})
        self.assertTrue((shop / ".claude/settings.local.json").exists())
        self.assertIn("so agents can read its secrets again", self.loom("uninstall"))
        self.loom("uninstall", "--go")
        self.assertFalse((shop / ".claude").exists())
        self.assertFalse((self.home / ".weave").exists())

    def test_work_from_another_computer_stays(self):
        self.install()
        (self.home / ".weave/proj/repo").mkdir(parents=True)
        self.assertIn("stays, with work other computers sent here: proj", self.loom("uninstall", "--go"))
        self.assertEqual([p.name for p in (self.home / ".weave").iterdir()], ["proj"])

    def test_it_says_what_is_missing(self):
        if not system.WINDOWS:
            fake_bin(self.bin, "python3", "exit 1")
            self.assertIn("weave needs Python 3.11 or later", self.starter("--from", self.zip, code=1))
            self.assertFalse(self.app.exists())
            (self.bin / "python3").unlink()
        self.assertIn("no file", self.starter("--from", self.top / "nothing.zip", code=1))

    def without(self, *names):
        """A PATH with this Python on it, the system's own programs, and none of `names`."""
        d = self.top / "less"
        d.mkdir()
        if system.WINDOWS:
            quick.launcher(d / "python.exe", [sys.executable])
            dirs = [d, *SYSTEM_DIRS, Path(SHELL).parent]
        else:
            for x in {p.name: p for s in SYSTEM_DIRS for p in Path(s).iterdir()}.values():
                if not x.name.startswith(names):
                    (d / x.name).symlink_to(x)
            if "python" not in names:
                (d / "python3").unlink(missing_ok=True)
                (d / "python3").symlink_to(sys.executable)
            dirs = [d]
        return path_of(self.bin, *dirs)

    def test_a_missing_git_is_named_with_how_to_get_it(self):
        path = self.env["PATH"]
        self.env["PATH"] = self.without("git")
        out = self.install()
        said = out.strip().splitlines()[-1]
        self.assertIn("Git is missing", said)                              # the last thing on the screen
        self.assertIn({"mac": "xcode-select --install", "linux": "sudo apt install git", "windows": "https://git-scm.com/download/win"}[system.NAME], said)
        self.assertEqual(set(self.skills()), set(I.SKILLS))               # whole, so it works as soon as Git is there
        self.env["PATH"] = path
        self.assertNotIn("missing", self.install())

    @unittest.skipIf(system.WINDOWS, "Windows' test is by hand: its Python can't be hidden from a launcher made of it")
    def test_a_python_that_is_missing_or_too_old_is_named_with_how_to_get_it(self):
        self.env["PATH"] = self.without("python")
        out = self.starter("--from", self.zip, code=1)
        self.assertIn("there is no python3 here", out)
        self.assertIn("https://www.python.org/downloads/", out)
        fake_bin(self.bin, "python3", 'case "$*" in *join*) echo 3.10.12;; *) exit 1;; esac')
        self.assertIn("python3 here is 3.10.12", self.starter("--from", self.zip, code=1))
        self.assertEqual(list(self.home.iterdir()), [])

    @unittest.skipIf(system.WINDOWS, "PowerShell takes no proxy from the environment, so it would reach the real releases")
    def test_github_without_a_sign_in_says_nothing_confusing(self):
        out = self.starter(code=1)
        self.assertIn("can't be downloaded", out)
        self.assertNotIn("no network in tests", out)                      # what `gh` said
        self.assertFalse(self.app.exists())

    @unittest.skipIf(system.WINDOWS, "install.sh is for a Mac and Linux")
    def test_the_starter_works_through_a_pipe(self):
        fake_bin(self.bin, "gh", f"""cp '{self.zip}' "$8\"""" )
        r = subprocess.run([BASH, "-s", "--", "--only", "unravel"], input=(built() / "install.sh").read_text(), cwd=self.top, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(list(self.skills()), ["unravel"])


@unittest.skipUnless(BASH or (system.WINDOWS and SHELL), "neither bash nor PowerShell is here")
class ProgramTests(InstallCase):
    """`weave` and `loom` as typed (v0.34): two small programs in ~/.local/bin."""

    def setUp(self):
        super().setUp()
        self.programs = self.home / ".local" / "bin"

    def program(self, name):
        return self.programs / (f"{name}.cmd" if system.WINDOWS else name)

    def typed(self, name, *args, code=0, cwd=None):
        """`name` as typed in another folder, with the programs' folder on PATH."""
        env = {**self.env, "PATH": path_of(self.env["PATH"], self.programs)}
        exe = shutil.which(name, path=env["PATH"])
        self.assertEqual(Path(exe).parent, self.programs)
        r = subprocess.run([exe, *args], cwd=cwd or self.top, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def stub(self, top, body):
        """A loom.py of the test's own in place of the one below `top`."""
        (top / "skills/weave/scripts/loom.py").write_text('LOOM_VERSION = "0.1"\n' + body, encoding="utf-8")

    def test_both_programs_start_loom(self):
        self.install()
        want = self.loom("help")
        for name in ("weave", "loom"):
            self.assertEqual(self.typed(name, "help"), want, name)
            self.typed(name, "nothing-like-this", code=2)
        for name in ("weave", "loom"):                              # an update replaces both
            self.program(name).write_bytes(self.program(name).read_bytes().replace(b"loom.py", b"gone.py"))
        self.loom("update", "--from", self.version("99.1"))
        for name in ("weave", "loom"):
            self.assertIn("weave help", self.typed(name, "help"), name)

    def test_another_weave_is_left_alone(self):
        theirs = fake_bin(self.bin, "weave", "echo theirs")
        before = theirs.read_bytes()
        out = self.install()
        self.assertEqual(theirs.read_bytes(), before)
        self.assertIn(f"Another program called weave is at {theirs}", out)
        self.assertIn("only `loom`", out)
        self.assertFalse(self.program("weave").exists())
        self.assertIn("weave help", self.typed("loom", "help"))

    def test_a_weave_that_comes_later_is_left_alone_too(self):
        self.install()
        theirs = fake_bin(self.bin, "weave", "echo theirs")
        self.env["PATH"] = path_of(self.env["PATH"], self.programs)      # ours is on PATH by now
        out = self.loom("update", "--from", self.version("99.1"))
        self.assertIn(f"Another program called weave is at {theirs}", out)
        self.assertFalse(self.program("weave").exists())
        self.assertTrue(self.program("loom").exists() and theirs.exists())

    def test_a_folder_on_path_that_lets_nobody_through(self):
        real = os.path.realpath

        def closed(p, **kw):
            if "closed" in str(p):
                raise OSError(22, "The path cannot be traversed because it contains an untrusted mount point")
            return real(p, **kw)
        with mock.patch.object(os.path, "realpath", closed):
            bad = str(self.home / "closed")
            self.assertFalse(I.on_path(bad))
            self.assertTrue(I.on_path(path_of(bad, I.bin_dir())))

    def test_path_is_only_changed_on_a_yes(self):
        self.env["SHELL"] = "/bin/zsh"
        self.env.pop("ZDOTDIR", None)
        rc = self.home / ".zshrc"
        rc.write_text("# mine\n")
        out = self.install()                               # no terminal here
        line = 'export PATH="$HOME/.local/bin:$PATH"'
        if system.WINDOWS:
            self.assertIn("SetEnvironmentVariable('Path'", out)
        else:
            self.assertIn(line, out)
            self.assertIn(str(rc), out)
        self.assertEqual(rc.read_text(), "# mine\n")
        self.assertEqual([p.name for p in self.home.iterdir() if p.is_file()], [".zshrc"])

    @unittest.skipIf(system.WINDOWS, "on Windows the yes writes the user's real PATH")
    def test_a_yes_at_a_terminal_adds_the_line_once(self):
        rc, line = self.home / ".zshrc", 'export PATH="$HOME/.local/bin:$PATH"'
        env = {**home(self.home), "SHELL": "/bin/zsh", "PATH": str(self.bin), "ZDOTDIR": str(self.home)}
        rc.write_text("# mine")
        said = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(said):
            with mock.patch.object(creel, "is_person", return_value=True):
                for answer in ("", "n", "no"):
                    with mock.patch("builtins.input", return_value=answer):
                        I.offer_path()
                    self.assertEqual(rc.read_text(), "# mine", answer)
                with mock.patch("builtins.input", return_value="y"):
                    I.offer_path()
                    I.offer_path()
            self.assertEqual(rc.read_text(), f"# mine\n{line}\n")
            with mock.patch.dict(os.environ, {"PATH": path_of(self.bin, self.programs)}):
                before = said.getvalue()
                I.offer_path()
                self.assertEqual(said.getvalue(), before)          # nothing to say: it is on PATH
        self.assertIn("open a new terminal", said.getvalue())

    @unittest.skipIf(system.WINDOWS, "a Mac and Linux keep PATH in a shell file")
    def test_the_line_goes_to_the_file_the_shell_reads(self):
        for shell, there, want in (("/bin/zsh", [], ".zshrc"), ("/usr/bin/fish", [], ".config/fish/config.fish"), ("/bin/sh", [], ".profile"),
                                   ("/bin/bash", [".profile"], ".profile" if system.NAME == "mac" else ".bashrc")):
            for f in there:
                (self.home / f).write_text("")
            with mock.patch.dict(os.environ, {**home(self.home), "SHELL": shell, "ZDOTDIR": "", "XDG_CONFIG_HOME": ""}):
                self.assertEqual(I.path_line()[0], self.home / want, shell)
        with mock.patch.dict(os.environ, {**home(self.home), "SHELL": "/usr/bin/fish", "XDG_CONFIG_HOME": str(self.top / "settings")}):
            self.assertEqual(I.path_line()[0], self.top / "settings" / "fish" / "config.fish")

    def test_removing_takes_only_our_own(self):
        self.programs.mkdir(parents=True)
        mine = self.program("loom")
        mine.write_text("mine")
        out = self.install()
        self.assertIn(f"{mine} stays: weave didn't make it", out)
        self.assertEqual(mine.read_text(), "mine")
        self.assertIn(str(self.program("weave")), self.loom("uninstall"))
        self.env["PATH"] = path_of(self.env["PATH"], self.programs)
        out = self.typed("weave", "update", "--remove", "--go")      # the program removes itself, and the rest
        self.assertNotIn("batch file", out)                          # cmd doesn't miss the file it was reading
        self.assertEqual({p.name for p in self.programs.iterdir()}, {mine.name})
        self.assertEqual(mine.read_text(), "mine")
        self.assertFalse(self.app.exists())

    def test_after_an_install_the_short_commands_are_named(self):
        self.env["PATH"] = path_of(self.env["PATH"], self.programs)
        out = self.install()
        self.assertIn("To update:  weave update\nTo remove:  weave update --remove", out)
        self.assertNotIn("isn't on your PATH", out)

    def test_a_folder_on_path_that_cannot_be_entered_is_passed_over(self):
        locked = self.top / "locked"
        real = Path.is_file

        def before_3_14(p):        # there, a folder that may not be entered raises; 3.14 only says no
            if locked in p.parents:
                raise PermissionError(13, "Permission denied", str(p))
            return real(p)

        with mock.patch.dict(os.environ, {"PATH": path_of(locked, self.bin)}), mock.patch.object(Path, "is_file", before_3_14):
            self.assertEqual(I.others("weave"), [])

    @unittest.skipIf(system.WINDOWS or os.geteuid() == 0, "needs a file that may be run and not read")
    def test_a_weave_that_cannot_be_read_is_left_alone(self):
        theirs = fake_bin(self.bin, "weave", "echo theirs")
        theirs.chmod(0o111)
        self.addCleanup(theirs.chmod, 0o755)
        self.assertIn(f"Another program called weave is at {theirs}", self.install())
        self.assertFalse(self.program("weave").exists())

    @unittest.skipIf(system.WINDOWS or os.geteuid() == 0, "needs a folder that may not be written to")
    def test_weave_is_in_place_when_the_commands_cannot_be_made(self):
        local = self.home / ".local"
        local.mkdir()
        local.chmod(0o555)
        self.addCleanup(local.chmod, 0o755)
        said = f"weave is in place, but the commands weave and loom couldn't be made in {self.programs}: Permission denied"
        out = self.install()
        self.assertIn(said, out)
        self.assertNotIn("isn't on your PATH", out)
        self.assertIn(said, self.loom("update", "--from", self.version("99.1")))
        self.assertIn("99.1", (self.app / "install.json").read_text())

    def test_path_is_not_offered_when_no_program_was_made(self):
        for name in ("weave", "loom"):
            fake_bin(self.bin, name, "echo theirs")
        self.programs.mkdir(parents=True)
        self.program("loom").write_text("mine")
        self.assertNotIn("isn't on your PATH", self.install())

    @unittest.skipIf(system.WINDOWS, "a link to a file needs a special right on Windows")
    def test_the_users_own_link_to_our_program_is_not_another_weave(self):
        self.install()
        (self.bin / "weave").symlink_to(self.program("weave"))
        out = self.loom("update", "--from", self.version("99.1"))
        self.assertNotIn("Another program called weave", out)
        self.assertIn("weave help", self.run_([self.bin / "weave", "help"]))
        self.assertIn("To update:  weave update\n", self.install())      # the link is how `weave` is found here

    @unittest.skipIf(system.WINDOWS or os.geteuid() == 0, "needs a folder that may not be written to")
    def test_removing_goes_on_when_a_program_cannot_be_deleted(self):
        self.install()
        self.programs.chmod(0o555)
        self.addCleanup(self.programs.chmod, 0o755)
        out = self.loom("uninstall", "--go")
        for name in ("weave", "loom"):
            self.assertIn(f"{self.program(name)} couldn't be removed (Permission denied). Delete it yourself", out)
        self.assertFalse((self.home / ".weave").exists())

    def test_clone_points_at_the_clone(self):
        clone = self.top / "my clone"
        shutil.copytree(REPO / "skills", clone / "skills", ignore=shutil.ignore_patterns("__pycache__"))
        for n in ("install.sh", "install.ps1"):
            shutil.copy(REPO / n, clone / n)
        self.stub(clone, "print('from the clone')\n")
        self.starter(folder=clone)
        for name in ("weave", "loom"):
            self.assertEqual(self.typed(name), "from the clone\n", name)
        self.install()                                          # a release takes them over from the clone
        self.assertIn("weave help", self.typed("weave", "help"))
        self.starter(folder=clone)
        self.loom("update", "--from", self.version("99.1"))     # an update leaves what leads to a clone
        self.assertEqual(self.typed("weave"), "from the clone\n")
        self.loom("uninstall", "--go")
        self.assertEqual(self.typed("weave"), "from the clone\n")

    def test_arguments_pass_through(self):
        self.install()
        self.stub(self.app, "import json, sys\nprint(json.dumps(sys.argv[1:]))\nsys.exit(2)\n")
        args = ["a b", 'say "hi" twice', "it's", ""]
        if not system.WINDOWS:
            args += ["$HOME", "`x`", "*", "a\\b", '"']
        for name in ("weave", "loom"):
            self.assertEqual(json.loads(self.typed(name, *args, code=2)), args, name)


class RunTests(QueueCase):
    """An installed copy and an Unattended run on the same computer."""

    def installed(self):
        app = self.home / ".weave/app"
        app.mkdir(parents=True)
        (app / "install.json").write_text(json.dumps({"version": "0.1", "system": system.NAME, "all": [], "links": {}}))
        return app

    def test_nothing_changes_under_a_run_and_removing_takes_its_timer(self):
        self.plan("Login form")
        self.start()
        app = self.installed()
        self.assertTrue(self.timer())
        for args in (["update", "--from", "x.zip"], ["uninstall", "--go"]):
            self.assertIn(f"an autorun goes on in {self.repo.resolve()}", self.loom(*args, ok=False))
        self.assertTrue(app.is_dir() and self.timer())
        system.rmtree(self.repo / ".orchestrator")                   # the project is gone, and its timer was left behind
        (self.base / "x").mkdir()
        self.assertIn("weave is removed", self.loom("uninstall", "--go"))
        self.assertFalse(self.timer() or app.exists())
        self.assertFalse((self.home / ".weave").exists())


if __name__ == "__main__":
    unittest.main()
