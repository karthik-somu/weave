"""One Change built in a Test copy and brought back (v0.33, ADR-0047)."""
import contextlib
import io
import json
import re
import unittest
from unittest import mock

import test_loom  # noqa: F401  (puts the scripts folder on sys.path)
import guard as G
import harness as H
import loom as L
import spool_far as F
import treadle as Q
import test_shown
import test_spool
import test_treadle
import unattended as U
import quick
from quick import bin_of, fake_bin
from test_changes import MAP
from test_hubs import HubCase
from test_live import LiveCase
from test_loom import sh


class LendCase(LiveCase):
    def setUp(self):
        super().setUp()
        (self.repo / ".orchestrator/weave-map.md").write_text(MAP)
        self.set_config('suite = []', 'suite = ["test ! -f broken.txt"]')
        self.ticket("auth", 1, "Login form", owns="src/login_form.py")
        self.ticket("auth", 2, "Session cookie", owns="src/session_cookie.py")
        self.ticket("shop", 1, "Cart page", owns="src/cart_page.py")
        self.loom("thread", "auth", "--approve")
        self.loom("thread", "shop", "--approve")
        sh("git add -A && git commit -qm plans", self.repo)

    @contextlib.contextmanager
    def there_now(self):
        """The helpers of the other tests, at work in the Test copy."""
        was = self.repo, self.base, self.env
        self.repo, self.base = self.test, self.test.parent
        self.env = {**self.env, "HOME": str(self.far), "USERPROFILE": str(self.far)}
        try:
            yield
        finally:
            self.repo, self.base, self.env = was

    def build(self, tid, files=None):
        self.loom("shuttle", tid)
        slug = self.state(tid)["title"].lower().replace(" ", "_")
        self.implement(tid, files or {f"src/{slug}.py": f"x = '{tid}'\n"})
        self.loom("inspect", tid)
        self.loom("inspect", tid, "--review", "pass", "--note", "-", stdin="VERDICT: pass\n\nTried: ran it, and it works.")
        return self.loom("bind", tid)

    def lend(self, change="auth", **kw):
        self.make()
        return self.loom("lend", change, "--to", "mini", **kw)

    def loan(self, repo=None):
        return F.load(str((repo or self.test) / ".orchestrator/copy.json")).get("loan")

    def on(self, branch, repo=None):
        return sh(f"git ls-tree -r --name-only {branch}", repo or self.repo)


class LendTests(LendCase):
    def test_each_copy_builds_its_own_change_and_the_lent_one_comes_back(self):
        self.lend()
        self.assertIn("lent to mini", self.loom("shuttle", "auth/01", ok=False))
        self.assertIn("lent to mini", self.loom("thread", "auth", ok=False))
        self.assertIn("lent to mini", self.loom("pattern"))
        self.build("shop/01")
        with self.there_now():
            self.assertIn("wasn't lent", self.loom("shuttle", "shop/01", ok=False))
            self.assertIn("wasn't lent", self.loom("thread", "shop", "--approve", ok=False))
            self.build("auth/01")
            self.build("auth/02")
            self.assertFalse(self.pushes(self.repo))
        out = self.loom("lend", "--back", "mini")
        self.assertIn("auth", out)
        self.assertIn("src/login_form.py", self.on("weave/auth"))
        self.assertIn("src/session_cookie.py", self.on("weave/auth"))
        self.assertNotIn("src/cart_page.py", self.on("weave/auth"))
        self.assertEqual(self.lm_state("auth/01"), "INTEGRATED")
        self.assertIsNone(self.loan())
        self.assertEqual((self.copies()[0].get("loan"), self.kinds()), (None, ("live", "test")))
        self.assertIn('"copy": "mini"', (self.repo / ".orchestrator/events.jsonl").read_text())
        self.assertNotIn("lent to mini", self.loom("pattern"))
        self.assertIn("this is a Test copy", self.loom("thread", "auth", cwd=self.test, ok=False))
        self.assertIn("done", self.loom("spool", "--refresh", "mini"))              # all of it is here, so nobody is asked

    def lm_state(self, tid):
        self.loom("pattern")
        return self.state(tid)["state"]

    def test_progress_is_stored_here_and_nothing_is_joined(self):
        self.lend()
        with self.there_now():
            self.build("auth/01")
        self.assertIn("1 of 2", self.loom("tie", "--reason", "x"))         # by itself, without a question
        self.assertIn("1 of 2", self.loom("lend"))
        self.assertNotIn("weave/auth\n", sh("git branch --format='%(refname:short)'", self.repo) + "\n")
        self.assertIn("isn't finished", self.loom("lend", "--back", "mini", ok=False))

    def test_work_that_has_only_begun_can_be_looked_at(self):
        self.lend()
        with self.there_now():
            self.loom("shuttle", "auth/01")
            self.implement("auth/01", {"src/login_form.py": "x = 1\n"})         # weave/auth is there, without a commit of its own
        self.assertIn("0 of 2", self.loom("lend"))
        self.assertIn("refs/weave/lent", sh("git for-each-ref", self.repo))

    def test_an_idea_keeps_its_components_free(self):
        self.make()
        self.assertIn("name the Components", self.loom("lend", "--idea", "pay", "--to", "mini", ok=False))
        self.assertIn("shop", self.loom("lend", "--idea", "pay", "--areas", "Shop", "--to", "mini", ok=False))     # planned work wants those files
        self.loom("cut", "shop/01", "--reason", "x")
        self.loom("lend", "--idea", "pay", "--areas", "Shop", "--to", "mini")
        self.ticket("till", 1, "Card form", owns="src/card_form.py")
        self.loom("thread", "till", "--approve")
        self.assertIn("lent to mini", self.loom("shuttle", "till/01", ok=False))
        with self.there_now():
            self.ticket("pay", 1, "Card check", owns="src/card_check.py")
            self.ticket("pay", 2, "Login pay", owns="src/login_form.py")
            self.loom("thread", "pay", "--approve")
            self.assertIn("wasn't lent", self.loom("shuttle", "pay/02", ok=False))
            self.build("pay/01")

    def test_a_free_file_is_added_when_the_two_meet(self):
        self.lend()
        with self.there_now():
            self.ticket("auth", 3, "Readme", owns="README.md")
            self.loom("thread", "auth", "--approve")
            self.assertIn("wasn't lent", self.loom("shuttle", "auth/03", ok=False))
        self.assertIn("README.md", self.loom("lend"))
        with self.there_now():
            self.loom("shuttle", "auth/03")

    def test_what_cant_be_lent(self):
        self.ticket("login", 1, "Also login", owns="src/login_form.py")
        self.loom("thread", "login", "--approve")
        self.make()
        self.assertIn("login", self.loom("lend", "auth", "--to", "mini", ok=False))
        self.loom("lend", "shop", "--to", "mini")
        self.assertIn("already", self.loom("lend", "auth", "--to", "mini", ok=False))
        self.assertIn("lent", self.loom("spool", "--refresh", "mini", ok=False))
        self.assertIn("lent", self.loom("spool", "--remove", "mini", ok=False))

    def test_a_copy_with_secrets_is_lent_nothing(self):
        self.tty("spool", "--to", "mini", "--test", "--secrets", "--go", answers="y\ny\n")
        self.assertIn("secrets", self.loom("lend", "auth", "--to", "mini", ok=False))


class ReturnTests(LendCase):
    def built(self):
        self.lend()
        with self.there_now():
            self.build("auth/01")
            self.build("auth/02")

    def test_it_is_brought_up_to_date_and_tested_first(self):
        self.built()
        sh("echo later > later.txt && git add later.txt && git commit -qm later", self.repo)
        self.loom("lend", "--back")
        self.assertIn("later.txt", self.on("weave/auth"))

    def test_one_that_fails_changes_nothing_here(self):
        self.built()
        sh("echo x > broken.txt && git add broken.txt && git commit -qm broken", self.repo)
        self.assertIn("fails", self.loom("lend", "--back", ok=False))
        self.assertFalse(self.on_here("weave/auth"))
        self.assertTrue(self.loan())
        self.assertIn("lent to mini", self.loom("pattern"))

    def on_here(self, branch):
        return branch in sh("git branch --format='%(refname:short)'", self.repo).split()

    def test_taken_back_and_late_work_keeps_its_own_branch(self):
        self.lend()
        with self.there_now():
            self.build("auth/01")
        self.loom("lend")
        with self.there_now():
            self.build("auth/02")
        out = self.loom("lend", "--take", "mini", "--away")
        self.assertIn("auth/02", out)
        self.assertIn("src/login_form.py", self.on("weave/auth"))
        self.assertNotIn("src/session_cookie.py", self.on("weave/auth"))
        self.build("auth/02", {"src/session_cookie.py": "x = 'here'\n"})
        self.loom("lend")                                   # the two meet again
        late = [b for b in sh("git branch --format='%(refname:short)'", self.repo).split() if b.startswith("weave-saved/")]
        self.assertTrue(any("src/session_cookie.py" in self.on(b) and "auth/02" in sh(f"git show {b}:src/session_cookie.py", self.repo) for b in late), late)
        self.assertIn("'here'", sh("git show weave/auth:src/session_cookie.py", self.repo))
        self.assertIsNone(self.loan())

    def test_a_copy_with_a_ticket_of_its_own_is_refreshed_and_lent_again(self):
        self.lend()
        with self.there_now():
            self.loom("shuttle", "auth/01")                 # its worktree is only there
        self.loom("lend", "--take", "mini")
        out = self.tty("spool", "--refresh", "mini", answers="y\n" * 3)
        self.assertIn("done", out)
        self.assertIn("is lent to mini", self.loom("lend", "shop", "--to", "mini"))

    def second(self):
        """Another Test copy, which holds the Change `shop`."""
        self.loom("spool", "--to", "mini:~/tests2/proj", "--test", "--name", "second", "--go")
        self.loom("lend", "shop", "--to", "second")
        return self.far / "tests2/proj"

    def test_several_come_back_and_one_that_fails_doesnt_stop_the_others(self):
        self.built()
        other = self.second()
        with mock.patch.object(type(self), "test", other), self.there_now():
            self.build("shop/01")
        self.set_config("test ! -f broken.txt", "test ! -f src/cart_page.py")
        out = self.loom("lend", "--back", ok=False)
        self.assertIn("'auth' is back", out)
        self.assertIn("shop", out.partition("not brought back")[2])
        self.assertTrue(self.on_here("weave/auth"))
        self.assertFalse(self.on_here("weave/shop"))

    def test_another_copys_loan_goes_on_with_the_new_live_copy(self):
        self.make()
        other = self.second()
        self.switch("mini")
        self.assertTrue(self.loan(other))
        with self.there_now():
            self.assertIn("lent to second", self.loom("shuttle", "shop/01", ok=False))

    def test_a_run_goes_on_in_the_holder_and_opens_no_pull_request(self):
        self.lend()
        with self.there_now(), mock.patch.dict("os.environ", dict(self.env, WEAVE_ROLE="orchestrator")):
            lm = L.Loom(self.repo)
            run = {"rules": {**U.defaults(), "pull_requests": True}, "tickets": {"auth/01": lm.ticket("auth/01").scope, "shop/01": lm.ticket("shop/01").scope}, "app": "", "at": "", "until": 0}
            with mock.patch.object(U, "active", lambda _: {**run, "over": ""}):
                turn = Q.Turn(lm, L, run)
                self.assertFalse(turn.rules["pull_requests"])
                self.assertEqual(list(turn.queued(lm)), ["auth/01"])

    def test_the_loan_goes_on_with_a_new_live_copy_and_ends_when_the_holder_becomes_it(self):
        self.built()
        self.switch("mini")
        self.assertIsNone(self.loan())
        self.assertIn("src/session_cookie.py", self.on("weave/auth", self.test))
        self.assertEqual(self.kinds(), ("test", "live"))


class BrokenOffTests(LendCase):
    def test_a_return_that_broke_off_after_the_work_was_in_goes_on(self):
        self.lend()
        with self.there_now():
            self.build("auth/01")
            self.build("auth/02")
        import lend
        with mock.patch.dict("os.environ", {**self.env, "WEAVE_ROLE": "orchestrator"}), mock.patch.object(lend, "over", side_effect=KeyboardInterrupt), contextlib.suppress(KeyboardInterrupt), \
                contextlib.redirect_stdout(io.StringIO()):
            lm = L.Loom(root=self.repo)
            lend.back(lm, mock.Mock(back=["mini"]))
        self.assertIn("src/login_form.py", self.on("weave/auth"))
        brought = lambda: [x for x in (self.repo / ".orchestrator/events.jsonl").read_text().splitlines() if '"copy": "mini"' in x and "lent-back" not in x]  # noqa: E731
        before = brought()
        self.assertTrue(before)
        F.op_loan({"folder": str(self.test), "copy": self.copies()[0]["id"], "was": self.loan()["id"], "loan": None}, None)        # and the other copy had let go
        self.loom("lend", "--back", "mini")
        self.assertEqual(brought(), before)
        self.assertIsNone(self.loan())
        self.assertIsNone(self.copies()[0].get("loan"))

    def test_a_lent_copy_approves_and_plans_only_its_own(self):
        self.lend()
        with self.there_now():
            self.assertIn("Live copy only", self.loom("creel", "--add", "x", ok=False))


    def test_a_run_there_takes_only_what_was_lent_and_spends_nothing(self):
        self.lend()
        with self.there_now():
            self.assertIn("paid", self.loom("treadle", "--start", "now", "--spend", "5", ok=False))
            with mock.patch.dict("os.environ", dict(self.env, WEAVE_ROLE="orchestrator")):
                lm = L.Loom(self.repo)
                a = mock.Mock(features=["shop"], spend=None, only=None, start="now", until=None)
                with self.assertRaisesRegex(L.LoomError, "no approved Ticket"):
                    Q.begin(lm, L, a)


class AfarCase(test_treadle.Fakes, LendCase):
    """The main computer starts the run of a copy. Both have the stand-in apps; the other one's settings are in its own home folder."""

    def setUp(self):
        super().setUp()
        self.fakes(self.repo)
        self.home = self.base                   # where this computer's weave keeps the folder for its Test copies
        self.env.update(quick.home(self.base))
        sh("git add -A && git commit -qm queue", self.repo)
        test_shown.stand_ins(bin_of(self.env), self.ctl)
        # a login shell would put the system's folders first, and with them the real programs for timers
        fake_bin(bin_of(self.env), "login-shell", 'printf "\\n%s" "$PATH"')
        self.env["SHELL"] = str(bin_of(self.env) / "login-shell")
        mine = [v for h in H.HOSTS.values() for v in h["env"]] + ["T3CODE_HOME", "CLAUDECODE", G.NOBODY]
        for var in mine:
            self.env.pop(var, None)
        self.env["WEAVE_LOOK"] = "0.05"
        # as a real ssh: what this computer's Session has in its environment stays here
        self.program("ssh", test_spool.FAKE_SSH.replace('env["HOME"] = ', f'[env.pop(k, None) for k in {mine}]\nenv["HOME"] = ', 1))
        self.lock_there()
        p = self.far / ".t3/userdata/settings.json"
        p.parent.mkdir(parents=True)
        p.write_text('{"defaultRuntimeMode": "auto"}')

    def lock_there(self, on=True):
        (self.far / ".claude/settings.json").write_text(json.dumps(G._with({})[0] if on else {}))

    def now(self, *more, app="t3", ok=True):
        """`weave autorun now --copy mini`, typed in a Session of this app."""
        var = {H.HOSTS[app]["env"][0]: "1"} if app else {}
        with mock.patch.dict(self.env, var):
            return self.loom("treadle", "--start", "now", "--copy", "mini", *more, ok=ok)

    def began(self, repo):
        """What the runs that were started in this copy hold."""
        lines = (repo / ".orchestrator/events.jsonl").read_text().splitlines()
        return [json.loads(x)["data"] for x in lines if '"queue-start"' in x]

    def untouched(self):
        timer = self.ctl / "timer"
        told = [x for x in timer.read_text().splitlines() if "show-environment" not in x] if timer.exists() else []        # on Linux weave asks whether there is a systemd
        self.assertEqual((self.began(self.test), self.began(self.repo), told), ([], [], []))


class AfarTests(AfarCase):
    def test_start_there_from_here(self):
        self.lend()
        before = (self.repo / ".orchestrator/events.jsonl").read_text(), self.copies()
        said = self.now()
        self.assertIn("2 Tickets for the Queue: auth/01, auth/02", said)
        self.assertNotIn("shop/01", said)
        self.assertIn("claude-code: its Sessions show in T3 Code", said)
        self.assertIn("weave can't see whether T3 Code here is connected to mini", said)
        self.assertEqual(said.count("On the user's yes:"), 1)
        self.assertIn("On the user's yes: weave autorun now --copy mini --in t3 --yes", said)
        self.untouched()
        self.assertEqual(((self.repo / ".orchestrator/events.jsonl").read_text(), self.copies()), before)

        said = self.now("--yes")
        self.assertIn("The run has begun", said)
        run, = self.began(self.test)
        self.assertEqual((sorted(run["tickets"]), run["app"]), (["auth/01", "auth/02"], "t3"))
        self.assertEqual(((self.repo / ".orchestrator/events.jsonl").read_text(), self.began(self.repo)), (before[0], []))       # no name of a computer gets into the record
        self.assertNotIn("mini", json.dumps(run))
        self.assertRegex(self.loom("spool", "--copies"), "mini: .*\\n.*builds 'auth'.*look in T3 Code")
        with self.there_now():
            self.assertIn("in T3 Code", self.step())
        start = next(x for x in self.asked() if x[:2] == ["thread", "start"])
        self.assertTrue(any(str(self.far) in x for x in start), start)

    def test_the_lent_change_can_be_named(self):
        self.lend()
        said = self.now("auth")
        self.assertIn("2 Tickets for the Queue: auth/01, auth/02", said)
        self.assertIn("On the user's yes: weave autorun now --copy mini --in t3 auth --yes", said)
        self.untouched()
        self.assertIn("weave there says: 'shop' wasn't lent to this copy", self.refused("shop"))
        self.assertIn("'auth' is lent to mini, and this copy leaves it alone", self.loom("treadle", "--start", "now", "auth", ok=False))
        self.assertIn("The run has begun", self.now("auth", "--yes"))
        self.assertEqual([sorted(r["tickets"]) for r in self.began(self.test)], [["auth/01", "auth/02"]])
        self.assertEqual(self.began(self.repo), [])

    def refused(self, *more, app="t3"):
        """What both the first run and the one with `--yes` say, when nothing may start."""
        out = [self.now(*more, *yes, app=app, ok=False) for yes in ((), ("--yes",))]
        self.assertEqual(out[0], out[1])
        self.untouched()
        return out[0]

    def test_refusals_hold_from_afar(self):
        self.make()
        self.assertIn("nothing is lent to mini, so no run can start there", self.refused())
        self.loom("cut", "shop/01", "--reason", "x")
        self.loom("lend", "--idea", "pay", "--areas", "Shop", "--to", "mini")
        with self.there_now():
            self.ticket("pay", 1, "Card check", owns="src/card_check.py")
        out = self.refused()
        self.assertIn("no run has started in mini. weave there says: no approved Ticket can go into the Queue", out)
        self.assertIn("pay/01: its plan isn't approved", out)
        self.assertNotIn("auth/0", out)             # approved, and the Live copy's own
        with self.there_now():
            self.loom("thread", "pay", "--approve")

        self.lock_there(on=False)
        self.assertRegex(self.refused(), "T3 Code needs weave's lock in your Claude Code settings. Run `weave settings spending on`, then start again")
        self.lock_there()
        auto = self.far / ".t3/userdata/settings.json"
        auto.write_text("{}")
        self.assertIn("Set it to Auto in T3 Code's Settings", self.refused())
        auto.write_text('{"defaultRuntimeMode": "auto"}')
        (self.ctl / "t3-closed").touch()
        self.assertIn("T3 Code isn't open. Open it", self.refused())
        (self.ctl / "t3-closed").unlink()
        self.assertIn("uses no paid credits", self.refused("--spend", "5"))
        self.assertIn("--in t3, orca, herdr", self.refused(app=""))
        self.assertIn("only the Live copy starts a run", self.loom("treadle", "--start", "now", "--copy", "mini", cwd=self.test, ok=False))
        self.assertIn("pay/01", self.now("--in", "background", app=""))             # with all of it in order
        F.op_loan({"folder": str(self.test), "copy": self.copies()[0]["id"], "was": self.loan()["id"], "loan": None}, None)
        self.assertIn("doesn't hold the Change", self.refused())

    def test_only_the_users_yes_starts_it_from_afar(self):
        """What follows `--`, and the value of an option, never becomes an option there. Over ssh weave there can't see that a worker asks."""
        self.lend()
        with mock.patch.dict(self.env, {G.NOBODY: "1"}):
            self.assertIn("only the user can", self.now("--yes", ok=False))
            for more in (["--", "--yes"], ["--", "auth", "--yes"], ["--", "--spend=5"], ["--", "--in=background"], ["--", "-h"]):
                with self.subTest(more):
                    self.assertIn(f"'{more[-1]}' is no Feature or Change", self.now(*more, ok=False))
                    self.untouched()
            for more in ("--until=--yes", "--only=--yes", "--on=--yes"):
                with self.subTest(more):
                    self.assertIn("no run has started in mini. weave there says: ", said := self.now(more, ok=False))
                    self.assertNotIn("expected one argument", said)         # it was read as a value, and refused as one
                    self.untouched()
        # weave there doesn't rely on the check here
        q = {"folder": str(self.test), "copy": self.copies()[0]["id"], "loan": self.loan()["id"], "weave": L.__file__, "version": L.LOOM_VERSION,
             "options": ["--start", "now", "--in", "background"], "yes": False}
        with mock.patch.dict("os.environ", {**self.env, "HOME": str(self.far)}):
            self.assertNotEqual(F.op_autorun({**q, "features": ["--yes"]}, None)["code"], 0)
            self.untouched()
            with mock.patch.object(F.platform, "release", return_value="6.6.87-generic"):           # this test may run in WSL itself
                got = F.op_autorun({**q, "features": ["auth"]}, None)
            self.assertEqual((got["code"], got["name"]), (0, F.platform.node()))
            with mock.patch.object(F.platform, "release", return_value="6.6.87-microsoft-standard-WSL2"):       # WSL has the name of its Windows, which is another computer
                self.assertEqual(F.op_autorun({**q, "features": ["auth"]}, None)["name"], "")
        self.untouched()

    def test_app_setup_is_the_users(self):
        self.ticket("auth", 1, "Login form", owns="`src/login_*.py`")          # room for one more Ticket in each app
        self.loom("thread", "auth", "--approve")
        sh("git add -A && git commit -qm wider", self.repo)
        self.lend()
        self.does(**{"auth/02 implementer": "denied"})          # it waits for an answer, so the Change stays open between the runs
        self.env["WEAVE_TEST_BASE"] = str(self.test.parent / "proj.weave")
        settings = [self.far / ".t3/userdata/settings.json", self.far / ".claude/settings.json"]
        before = [f.read_text() for f in settings]
        for n, (app, prog) in enumerate((("t3", "t3"), ("orca", "orca"), ("herdr", "hc")), 3):
            with self.subTest(app):
                with self.there_now():
                    self.ticket("auth", n, f"Login {app}", owns=f"src/login_{app}.py")
                    self.loom("thread", "auth", "--approve")
                (self.ctl / f"{prog}-closed").touch()
                self.assertIn("Open it, then start again", self.now(app=app, ok=False))
                (self.ctl / f"{prog}-closed").unlink()
                self.assertIn("To connect it yourself", self.now(app=app))           # said, and left to the user
                self.now("--yes", app=app)
                with self.there_now():
                    self.steps()
                    self.assertEqual(self.state(f"auth/{n:02d}")["state"], "INTEGRATED")
                    self.loom("treadle", "--stop")
        # every one of these asks, starts a Session, or clears up after one. Pairing, signing in, adding a
        # computer and settings aren't among them
        may = {"t3": {"thread list", "thread start", "thread show", "project add", "project remove"},
               "orca": {"status --json", "repo list", "worktree ps", "terminal create", "terminal close", "host list"},
               "hc": {"server status", "machine ls", "run --bg", "kill its own", "rm its own"}}
        rows = [json.loads(x) for x in (self.ctl / "apps").read_text().splitlines()]
        did = {n: {re.sub("^(kill|rm) proj-auth-.*", r"\1 its own", " ".join(r["argv"][:2])) for r in rows if r["app"] == n} for n in may}
        for n, each in may.items():
            self.assertEqual(did[n] - each, set(), n)
        for n, what in (("t3", "thread start"), ("orca", "terminal create"), ("hc", "run --bg"), ("orca", "host list"), ("hc", "machine ls")):
            self.assertIn(what, did[n])
        self.assertEqual([f.read_text() for f in settings], before)

    def asked(self):
        return [json.loads(x)["argv"] for x in (self.ctl / "apps").read_text().splitlines()]


class HubTests(HubCase):
    def test_a_change_of_one_repo_is_lent_and_comes_back(self):
        far = self.base.resolve() / "elsewhere"
        far.mkdir()
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        self.loom("spool", "--to", f"here:{far / self.hub.name}", "--test", "--name", "second", "--go")
        self.loom("lend", "infra:edge", "--to", "second")
        self.assertIn("lent to second", self.loom("shuttle", "edge/01", cwd=self.infra, ok=False))
        there = far / self.hub.name / self.infra.relative_to(self.hub)
        self.loom("shuttle", "edge/01", cwd=there)
        self.assertIn("infra:edge", self.loom("lend"))
        self.assertIn("0 of 1", self.loom("lend"))
        self.loom("lend", "--take", "second")
        self.assertIn("edge/01", self.loom("shuttle", "edge/01", cwd=self.infra))


if __name__ == "__main__":
    unittest.main()
