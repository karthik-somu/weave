"""Suggest which Changes to build at once and on which copy (v0.33, ADR-0047)."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_loom  # noqa: F401  (puts the scripts folder on sys.path)
import loom as L
import spool_far as F
from test_hubs import HubCase
from test_lend import LendCase
from test_loom import sh


def _write_allowances(home: Path, data: dict) -> None:
    p = home / ".weave" / "allowances.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")


def _write_limits(home: Path, sessions: int) -> None:
    p = home / ".weave" / "limits.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"sessions": sessions}), encoding="utf-8")


def _write_busy(home: Path, name: str, root: str, sessions: int, until: float) -> None:
    p = home / ".weave" / "busy" / f"{name}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"root": root, "sessions": sessions, "until": until}), encoding="utf-8")


class StrengthTests(unittest.TestCase):
    def test_op_strength_reads_limits_busy_and_redacted_allowances(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            active_proj = home / "proj-a"
            active_proj.mkdir()
            now = time.time()
            _write_limits(home, 5)
            _write_busy(home, "a", str(active_proj), 2, now + 600)
            _write_busy(home, "helper", "helper", 1, now + 600)
            _write_busy(home, "expired", str(active_proj), 4, now - 60)
            _write_busy(home, "gone", str(home / "no-such-dir"), 3, now + 600)
            _write_allowances(home, {
                "claude-code": {
                    "last": {
                        "harness": "claude-code",
                        "windows": [
                            {"minutes": 300, "used": 25.0, "resets": now + 3600, "scope": ""},
                            {"minutes": 10080, "used": 40.0, "resets": now + 86400, "scope": "Sonnet"},
                        ],
                        "charges": "secret-account-info-never-send",
                        "error": "secret-error-never-send",
                        "account": "user@example.invalid",
                        "api_key": "sk-secret-value",
                        "refused": False,
                        "at": now,
                    }
                }
            })
            with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
                got = F.op_strength({}, None)
            self.assertIn(got["system"], ("Darwin", "Linux", "Windows"))
            self.assertGreaterEqual(got["cpus"], 1)
            self.assertTrue(got["memory_gb"] is None or got["memory_gb"] >= 1)
            self.assertEqual(got["limit"], 5)
            self.assertEqual(got["busy"], 3)
            self.assertIn("claude-code", got["allowances"])
            cc = got["allowances"]["claude-code"]
            self.assertEqual([(w["minutes"], w["left"], w["scope"]) for w in cc["windows"]],
                             [(300, 75.0, ""), (10080, 60.0, "Sonnet")])
            blob = json.dumps(got)
            for forbidden in ("secret-account", "secret-error", "user@example", "sk-secret"):
                self.assertNotIn(forbidden, blob)


class SuggestTests(LendCase):
    def add_copy(self, name: str, to: str = "mini", subdir: str = "", **extra):
        folder = f"~/{subdir or f'tests-{name}'}/proj"
        self.loom("spool", "--to", f"{to}:{folder}", "--test", "--name", name, "--go")
        if extra:
            rows = self.copies()
            for c in rows:
                if c["name"] == name:
                    c.update(extra)
            F.save(str(self.repo / ".orchestrator/copies.json"), {"copies": rows})

    def test_no_test_copy_says_so_in_one_line(self):
        out = self.loom("lend", "--suggest").strip()
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("Test cop", out)
        self.assertIn("copies test", out)

    def test_only_one_change_says_so_in_one_line(self):
        self.loom("cut", "shop/01", "--reason", "not needed")
        self.make()
        out = self.loom("lend", "--suggest").strip()
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("auth", out)

    def test_refuses_in_a_test_copy(self):
        self.make()
        self.assertIn("Test copy", self.far_loom("lend", "--suggest", cwd=self.test, ok=False))
        self.loom("lend", "auth", "--to", "mini")
        self.assertIn("Test copy", self.far_loom("lend", "--suggest", cwd=self.test, ok=False))

    def test_suggest_prints_split_allowances_warning_and_changes_nothing(self):
        self.make()
        now = time.time()
        _write_limits(self.far, 4)
        _write_allowances(self.far, {
            "claude-code": {"last": {"harness": "claude-code", "windows": [{"minutes": 300, "used": 20.0, "resets": now + 3600, "scope": ""}],
                                     "charges": "", "error": "", "refused": False, "at": now}}
        })
        self.ssh_log.write_text("")
        out = self.loom("lend", "--suggest")
        # Live copy keeps auth (2 Tickets), lends shop (1 Ticket) to mini
        self.assertIn("auth", out)
        self.assertIn("shop", out)
        self.assertIn("mini", out)
        self.assertIn("80%", out)
        self.assertIn("faster", out.lower())
        self.assertTrue(out.strip().splitlines()[-1].strip().endswith("weave copies lend --suggest --yes"), out)
        # Asked the copy once with op_strength (plus initial look)
        ops = self.ssh_log.read_text().splitlines()
        self.assertEqual([x for x in ops if x != "look"], ["strength"], ops)         # Windows takes two looks
        # Nothing changed
        self.assertIsNone(self.loan())
        self.assertIsNone(self.copies()[0].get("loan"))

    def test_left_out_copies_are_named_with_reasons(self):
        self.make()
        self.tty("spool", "--to", "mini:~/tests-sec/proj", "--test", "--name", "secret-box", "--secrets", "--go", answers="y\ny\n")
        self.add_copy("busy-box")
        self.add_copy("lost-box", lost=True)
        self.add_copy("down-box", to="mini")
        # Give busy-box a loan on a third Change, and mark down-box's target as unreachable
        self.ticket("pay", 1, "Pay page", owns="src/pay.py")
        self.loom("thread", "pay", "--approve")
        sh("git add -A && git commit -qm pay", self.repo)
        self.loom("lend", "pay", "--to", "busy-box")
        rows = self.copies()
        for c in rows:
            if c["name"] == "down-box":
                c["to"] = "down"
        F.save(str(self.repo / ".orchestrator/copies.json"), {"copies": rows})

        out = self.loom("lend", "--suggest")
        self.assertIn("secret-box", out)
        self.assertIn("secrets", out)
        self.assertIn("busy-box", out)
        self.assertIn("lost-box", out)
        self.assertIn("down-box", out)
        self.assertIn("reached", out.lower())
        self.assertIn("shop", out)
        self.assertIn("mini", out)

    def test_clashing_and_dependent_changes_wait_and_never_split_together(self):
        self.ticket("login", 1, "Also login", owns="src/login_form.py")
        self.ticket("profile", 1, "User profile", owns="src/profile.py", blocked="auth/01")
        self.loom("thread", "login", "--approve")
        self.loom("thread", "profile", "--approve")
        sh("git add -A && git commit -qm more", self.repo)
        self.make()
        self.add_copy("second")

        out = self.loom("lend", "--suggest")
        # auth stays here (clashes with login, so only this computer can build it), shop is lent, login and profile wait for auth
        self.assertIn("login", out)
        self.assertIn("profile", out)
        self.assertIn("shop", out)
        # Neither login nor profile may be suggested to be lent
        for line in out.splitlines():
            if "->" in line:
                self.assertNotIn("login", line)
                self.assertNotIn("profile", line)

    def test_in_progress_change_is_not_lent(self):
        self.make()
        self.loom("shuttle", "auth/01")
        out = self.loom("lend", "--suggest")
        self.assertIn("shop", out)
        self.assertIn("mini", out)
        for line in out.splitlines():
            if "->" in line:
                self.assertNotIn("auth", line)

    def test_needs_windows_machine_pin_and_only_here_preference(self):
        import share_out

        # Make shop have 3 Tickets (more than auth's 2), add a windows Change and a you-look Change
        self.ticket("shop", 2, "Checkout", owns="src/checkout.py")
        self.ticket("shop", 3, "Receipt", owns="src/receipt.py")
        self.ticket("winapp", 1, "Win tray", owns="src/win_tray.py")
        p_win = self.repo / ".orchestrator/features/winapp/issues/01-win_tray.md"
        p_win.write_text(p_win.read_text() + "\n**Needs:** windows\n")
        self.ticket("look", 1, "Check layout", owns="src/layout.py")
        p_look = self.repo / ".orchestrator/features/look/issues/01-check_layout.md"
        p_look.write_text(p_look.read_text() + "\n**Needs:** you-look\n")
        self.loom("thread", "shop", "--approve")
        self.loom("thread", "winapp", "--approve")
        self.loom("thread", "look", "--approve")
        sh("git add -A && git commit -qm needs", self.repo)

        self.make()
        self.add_copy("pc")
        self.add_copy("big")

        fake = {
            "mini": {"system": "Darwin", "cpus": 4, "memory_gb": 8, "limit": 2, "busy": 0, "allowances": {}},
            "pc": {"system": "Windows", "cpus": 8, "memory_gb": 32, "limit": 4, "busy": 0, "allowances": {}},
            "big": {"system": "Linux", "cpus": 16, "memory_gb": 64, "limit": 6, "busy": 0, "allowances": {}},
        }
        with mock.patch.dict(os.environ, dict(self.env, WEAVE_ROLE="orchestrator")):
            lm = L.Loom(self.repo)
            with mock.patch.object(share_out, "probe", side_effect=lambda e: fake[e["name"]]), \
                 mock.patch.object(share_out, "local_system", return_value="Darwin"):
                plan = share_out.suggest(lm)
        # Live copy keeps `look` (only this computer can do it, even though shop has 3 Tickets!)
        self.assertEqual(plan.stay.mark, "look")
        by_change = {a.change.mark: a.copy.name for a in plan.assigns}
        self.assertEqual(by_change["winapp"], "pc")       # needs windows -> only pc
        self.assertEqual(by_change["shop"], "big")        # strongest free copy gets largest Change (3 Tickets)
        self.assertEqual(by_change["auth"], "mini")       # remaining Change (2 Tickets) goes to mini

    def test_strongest_free_beats_stronger_busy(self):
        import share_out

        self.ticket("pay", 1, "Pay", owns="src/pay.py")
        self.ticket("pay", 2, "Refund", owns="src/refund.py")
        self.ticket("pay", 3, "Invoice", owns="src/invoice.py")
        self.loom("thread", "pay", "--approve")
        sh("git add -A && git commit -qm pay", self.repo)

        self.make()
        self.add_copy("busy-beefy")

        fake = {
            "mini": {"system": "Darwin", "cpus": 8, "memory_gb": 16, "limit": 4, "busy": 0, "allowances": {}},
            "busy-beefy": {"system": "Darwin", "cpus": 16, "memory_gb": 64, "limit": 6, "busy": 5, "allowances": {}},
        }
        with mock.patch.dict(os.environ, dict(self.env, WEAVE_ROLE="orchestrator")):
            lm = L.Loom(self.repo)
            with mock.patch.object(share_out, "probe", side_effect=lambda e: fake[e["name"]]), \
                 mock.patch.object(share_out, "local_system", return_value="Darwin"):
                plan = share_out.suggest(lm)
        # pay (3 Tickets) stays here; auth (2 Tickets) goes to mini (4 free > 1 free); shop (1 Ticket) goes to busy-beefy
        self.assertEqual(plan.stay.mark, "pay")
        by_change = {a.change.mark: a.copy.name for a in plan.assigns}
        self.assertEqual(by_change["auth"], "mini")
        self.assertEqual(by_change["shop"], "busy-beefy")

    def test_same_ranking(self):
        import share_out

        self.ticket("shop", 2, "Checkout", owns="src/checkout.py")
        self.ticket("pay", 1, "Pay", owns="src/pay.py")
        self.ticket("pay", 2, "Refund", owns="src/refund.py")
        self.ticket("pay", 3, "Invoice", owns="src/invoice.py")
        self.loom("thread", "shop", "--approve")
        self.loom("thread", "pay", "--approve")
        sh("git add -A && git commit -qm more", self.repo)
        self.make()
        self.add_copy("big", to="big")
        fake = {
            "mini": {"system": "Darwin", "cpus": 4, "memory_gb": 8, "limit": 2, "busy": 0, "allowances": {}},
            "big": {"system": "Darwin", "cpus": 16, "memory_gb": 64, "limit": 6, "busy": 0, "allowances": {}},
        }

        def suggested(order):
            with mock.patch.dict(os.environ, dict(self.env, WEAVE_ROLE="orchestrator")):
                with mock.patch.object(share_out, "probe", side_effect=lambda e: fake[e["name"]]), \
                     mock.patch.object(share_out, "local_system", return_value="Darwin"), \
                     mock.patch.object(share_out.fastest, "ranking", return_value=order):
                    return share_out.suggest(L.Loom(self.repo))

        plan = suggested([])
        largest = plan.assigns[0]
        self.assertEqual(largest.copy.name, "big")                       # unranked: the strongest free copy
        plan = suggested(["mini", "big"])
        self.assertEqual({a.change.mark: a.copy.name for a in plan.assigns}[largest.change.mark], "mini")
        self.assertIn("first in your ranking", share_out.render(plan))
        fake["mini"]["busy"] = 2                                         # the first is busy: the next one gets the work
        plan = suggested(["mini", "big"])
        self.assertEqual({a.change.mark: a.copy.name for a in plan.assigns}[largest.change.mark], "big")

    def test_machine_pin_sends_change_only_to_that_copy(self):
        import share_out

        p = self.repo / ".orchestrator/features/shop/issues/01-cart_page.md"
        p.write_text(p.read_text() + "\n**Machine:** mini\n")
        self.loom("thread", "shop", "--approve")
        sh("git add -A && git commit -qm pin", self.repo)

        self.make()
        self.add_copy("big", to="big")
        fake = {
            "mini": {"system": "Darwin", "cpus": 4, "memory_gb": 8, "limit": 2, "busy": 0, "allowances": {}},
            "big": {"system": "Darwin", "cpus": 16, "memory_gb": 64, "limit": 6, "busy": 0, "allowances": {}},
        }
        with mock.patch.dict(os.environ, dict(self.env, WEAVE_ROLE="orchestrator")):
            lm = L.Loom(self.repo)
            with mock.patch.object(share_out, "probe", side_effect=lambda e: fake[e["name"]]), \
                 mock.patch.object(share_out, "local_system", return_value="Darwin"):
                plan = share_out.suggest(lm)
        by_change = {a.change.mark: a.copy.name for a in plan.assigns}
        self.assertEqual(by_change["shop"], "mini")

    def test_windows_change_waits_when_no_windows_copy_exists(self):
        import share_out

        self.ticket("winapp", 1, "Win tray", owns="src/win_tray.py")
        p_win = self.repo / ".orchestrator/features/winapp/issues/01-win_tray.md"
        p_win.write_text(p_win.read_text() + "\n**Needs:** windows\n")
        self.loom("thread", "winapp", "--approve")
        sh("git add -A && git commit -qm win", self.repo)
        self.make()

        fake = {"mini": {"system": "Darwin", "cpus": 8, "memory_gb": 16, "limit": 4, "busy": 0, "allowances": {}}}
        with mock.patch.dict(os.environ, dict(self.env, WEAVE_ROLE="orchestrator")):
            lm = L.Loom(self.repo)
            with mock.patch.object(share_out, "probe", side_effect=lambda e: fake[e["name"]]), \
                 mock.patch.object(share_out, "local_system", return_value="Darwin"):
                plan = share_out.suggest(lm)
        self.assertNotIn("winapp", {a.change.mark for a in plan.assigns})
        self.assertNotEqual(plan.stay.mark, "winapp")
        waits = {w.change.mark: w.why for w in plan.waits}
        self.assertIn("winapp", waits)
        self.assertIn("windows", waits["winapp"])

    def test_all_clashing_changes_lend_nothing(self):
        self.loom("cut", "shop/01", "--reason", "not needed")
        self.ticket("login", 1, "Also login", owns="src/login_form.py")
        self.loom("thread", "login", "--approve")
        sh("git add -A && git commit -qm clash", self.repo)
        self.make()

        out = self.loom("lend", "--suggest")
        self.assertIn("auth", out)
        self.assertIn("login", out)
        self.assertIn("Nothing can be lent", out)
        self.assertNotIn("--suggest --yes", out)

    def test_all_copies_left_out_names_each_with_reason(self):
        self.tty("spool", "--to", "mini", "--test", "--secrets", "--go", answers="y\n")
        out = self.loom("lend", "--suggest")
        self.assertIn("No Test copy is free", out)
        self.assertIn("mini", out)
        self.assertIn("secrets", out)

    def test_suggest_yes_lends_via_lend_give(self):
        self.ticket("pay", 1, "Pay form", owns="src/pay_form.py")
        self.loom("thread", "pay", "--approve")
        sh("git add -A && git commit -qm pay", self.repo)
        self.make()
        self.add_copy("second")

        out = self.loom("lend", "--suggest", "--yes")
        self.assertIn("done:", out)
        loans = {c["name"]: (c.get("loan") or {}).get("change") for c in self.copies()}
        self.assertEqual(set(loans.values()), {"shop", "pay"})
        # auth (2 Tickets) stayed here, so it is NOT lent
        self.assertNotIn("auth", loans.values())

    def test_suggest_yes_continues_on_partial_failure_and_fails_when_none_lent(self):
        self.ticket("pay", 1, "Pay form", owns="src/pay_form.py")
        self.loom("thread", "pay", "--approve")
        sh("git add -A && git commit -qm pay", self.repo)
        self.make()
        self.add_copy("second")

        # Edit a file in mini so its refresh refuses without a terminal, while second succeeds
        (self.test / "README.md").write_text("local edit\n")
        out = self.loom("lend", "--suggest", "--yes", ok=True)
        self.assertIn("couldn't lend", out)
        loans = [c["loan"]["change"] for c in self.copies() if c.get("loan")]
        self.assertEqual(len(loans), 1)

        # Now dirty the remaining copy too and try again with another Change: none can be lent -> failure exit
        self.ticket("blog", 1, "Blog page", owns="src/blog.py")
        self.loom("thread", "blog", "--approve")
        sh("git add -A && git commit -qm blog", self.repo)
        out2 = self.loom("lend", "--suggest", "--yes", ok=False)
        self.assertIn("couldn't lend", out2)


class HubSuggestTests(HubCase):
    def test_hub_suggests_and_lends_changes_across_repos(self):
        far = self.base.resolve() / "elsewhere"
        far.mkdir()
        self.plan_in(self.plan, "docs", "Strategy doc", "`docs/extra.md`")
        self.plan_in(self.infra, "edge", "Edge rules", "`stacks/edge/**`")
        for d in (self.plan, self.infra):
            sh("git add -A && git commit -qm plans", d)
        self.loom("spool", "--to", f"here:{far / self.hub.name}", "--test", "--name", "second", "--go")

        out = self.loom("lend", "--suggest")
        self.assertIn("plan:docs", out)
        self.assertIn("infra:edge", out)
        self.assertIn("second", out)

        yes_out = self.loom("lend", "--suggest", "--yes")
        self.assertIn("done:", yes_out)
        status = self.loom("lend")
        self.assertTrue("infra:edge" in status or "plan:docs" in status, status)


if __name__ == "__main__":
    unittest.main()
