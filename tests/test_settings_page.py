"""The dashboard's Settings tab (settings_page.py). Run: python3 -m unittest discover -s tests -p "test_settings_page.py" """
from __future__ import annotations

import re
import unittest
from html.parser import HTMLParser

from test_settings import S, SettingsCase

import tapestry  # noqa: E402  (test_loom put the scripts folder on sys.path)

VOID = {"input", "br", "meta", "link", "img", "hr"}


class Page(HTMLParser):
    """The tab's tags, and the text of each setting's row."""

    def __init__(self, text: str):
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.rows: dict[str, dict] = {}
        self._open: list[tuple[str, dict]] = []
        self._row = None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        if "data-key" in a:
            self._row = self.rows[a["data-key"]] = {"text": "", "find": a.get("data-find", ""),
                                                   "folded": any(t == "details" and "open" not in x for t, x in self._open)}
        if tag not in VOID:
            self._open.append((tag, a))

    def handle_endtag(self, tag):
        while self._open and self._open.pop()[0] != tag:
            pass
        if tag == "tr":
            self._row = None

    def handle_data(self, data):
        if self._row is not None:
            self._row["text"] += data + " "


class PageCase(SettingsCase):
    def written(self, **env) -> tuple[str, str]:
        """The two files of the dashboard, as `loom tapestry` writes them."""
        self.env.update(env)
        self.loom("tapestry")
        orch = self.repo / ".orchestrator"
        return (orch / "dashboard.html").read_text(encoding="utf-8"), (orch / "state.js").read_text(encoding="utf-8")

    def tab(self) -> Page:
        return Page(tapestry.read_state(self.written()[1])["settings_page"])


class SettingsPageTests(PageCase):
    def test_all_settings(self):
        rows, want = self.tab().rows, self.every()
        self.assertEqual(sorted(rows), sorted(want))
        for key, s in want.items():
            with self.subTest(key):
                text = rows[key]["text"]
                self.assertIn(S._shown(s.value), text)
                self.assertIn("(default)" if s.value == s.default else f"(default: {S._shown(s.default)})", text)
                self.assertIn(s.meaning, text)
                self.assertIn(s.how, text)
        shell = self.written()[0]
        self.assertIn("TABS.settings", shell)

    def test_common_advanced_and_search(self):
        page, want = self.tab(), self.every()
        for key, s in want.items():
            with self.subTest(key):
                self.assertEqual(page.rows[key]["folded"], s.level == "advanced")
                self.assertIn(key.lower(), page.rows[key]["find"])
                self.assertIn(s.meaning.lower(), page.rows[key]["find"])
        self.assertIn(("input", "search"), [(t, a.get("type")) for t, a in page.tags])

    def test_view_only(self):
        before = self.files()
        html, state = self.written()
        page = Page(tapestry.read_state(state)["settings_page"])
        tags = {t for t, _ in page.tags}
        self.assertEqual(tags & {"form", "button", "select", "textarea", "a", "label"}, set())
        self.assertEqual([a.get("type") for t, a in page.tags if t == "input"], ["search"])
        self.assertEqual([k for _, a in page.tags for k in a if k.startswith("on") or k == "contenteditable"], [])
        script = html[html.index("TABS.settings"):html.index("/* v0.32: everything still to do")]
        for way_out in ("fetch(", "XMLHttpRequest", "sendBeacon", "location", "<button", "<form", ".submit("):
            self.assertNotIn(way_out, script)
        self.assertEqual(self.files(), before)

    def test_no_secret_values(self):
        in_file, in_env = "Zq7-made-up-9Xv2Lm4Pc", "Hk3-made-up-5Tn8Rw1Ys"
        (self.repo / ".env").write_text(f"SERVICE_TOKEN={in_file}\n", encoding="utf-8")
        suite = f'suite = ["check --key {in_file}", "check {in_env}"]'       # a secret that stands in a setting by mistake
        text, found = re.subn(r"(?m)^suite *=.*$", lambda m: suite, self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(found, 1)
        self.cfg.write_text(text, encoding="utf-8")
        html, state = self.written(SERVICE_API_KEY=in_env)
        for name, text in (("dashboard.html", html), ("state.js", state)):
            for value in (in_file, in_env):
                with self.subTest(name, value=value[:3]):
                    self.assertNotIn(value, text)
        self.assertIn("[redacted: SERVICE_TOKEN]", Page(tapestry.read_state(state)["settings_page"]).rows["verify.suite"]["text"])

    def test_narrow(self):
        html, state = self.written()
        page = Page(tapestry.read_state(state)["settings_page"])
        inside: list[tuple[str, str]] = []
        for tag, attrs in page.tags:
            if tag in ("div", "table"):
                inside.append((tag, attrs.get("class", "")))
        tables = [i for i, (tag, _) in enumerate(inside) if tag == "table"]
        self.assertTrue(tables)
        for i in tables:
            self.assertEqual(inside[i - 1], ("div", "settable"))
        self.assertRegex(html, r"\.settable \{[^}]*overflow-x: auto")


if __name__ == "__main__":
    unittest.main()
