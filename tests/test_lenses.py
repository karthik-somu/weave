"""Tests for lenses.py: links found by code alone (ADRs 0012, 0013). Stdlib unittest, no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from quick import fake_bin  # noqa: E402
from test_loom import LOOM, LoomTestCase, map_md, sh  # noqa: E402

sys.path.insert(0, str(LOOM.parent))
import draft  # noqa: E402
import lenses  # noqa: E402


def write(root: Path, files: dict[str, str]) -> None:
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)


class ImportGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_python_js_and_go_imports_resolve_inside_the_repo(self):
        write(self.root, {
            "app/__init__.py": "", "app/api.py": "from app import store\nfrom .util import helper\nimport requests\n",
            "app/store.py": "X = 1\n", "app/util.py": "def helper(): pass\n",
            "web/main.ts": "import { x } from './lib/x'\nimport React from 'react'\n", "web/lib/x.ts": "export const x = 1\n",
            "go.mod": "module example.com/svc\n\ngo 1.22\n",
            "cmd/run.go": 'package main\n\nimport (\n  "fmt"\n  "example.com/svc/internal/db"\n)\n',
            "internal/db/db.go": "package db\n",
        })
        files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        pairs, methods = lenses.import_graph(self.root, files)
        self.assertIn(("app/api.py", "app/store.py"), pairs)  # absolute, via ast
        self.assertIn(("app/api.py", "app/util.py"), pairs)  # relative
        self.assertIn(("web/main.ts", "web/lib/x.ts"), pairs)
        self.assertIn(("cmd/run.go", "internal/db/db.go"), pairs)  # go.mod module path
        self.assertFalse(any(b.endswith("requests") for _, b in pairs))  # outside packages are not repo links
        self.assertEqual(methods["Python"], "built-in (ast)")
        self.assertIn("built-in scan", methods["JS/TS"])
        self.assertIn("Go", methods)

    def test_unparseable_python_falls_back_to_a_scan(self):
        self.assertEqual(lenses.py_modules("from .x import y\nthis is not python ("), [(1, "x")])

    def graph(self, files: dict[str, str]):
        write(self.root, files)
        return lenses.import_graph(self.root, sorted(files))

    def test_typescript_path_aliases_without_dependency_cruiser(self):
        pairs, methods = self.graph({
            # comments and trailing commas, as tsconfig allows; "/*" inside a string is not a comment
            "tsconfig.json": '{\n  // aliases\n  "extends": "./tsconfig.base.json",\n  "compilerOptions": {\n'
                             '    "paths": {"@/*": ["./src/*"], "#ui": ["./src/ui/index.ts"],},\n  },\n}\n',
            "tsconfig.base.json": '{"compilerOptions": {"baseUrl": "."}}',
            "src/ui/index.ts": "export const b = 1\n", "src/lib/util.ts": "export const x = 1\n",
            "src/lib/esm.ts": "export const e = 1\n", "src/shared/date.ts": "export const d = 1\n",
            "src/app.ts": 'import { x } from "@/lib/util"\nimport { b } from "#ui"\nimport "./lib/esm.js"\n'
                          'import { d } from "src/shared/date"\nimport React from "react"\n',
            "web/jsconfig.json": '{"compilerOptions": {"paths": {"~/*": ["./*"]}}}',
            "web/a.js": 'import b from "~/b"\n', "web/b.js": "export default 1\n",
        })
        for pair in [("src/app.ts", "src/lib/util.ts"), ("src/app.ts", "src/ui/index.ts"), ("src/app.ts", "src/lib/esm.ts"),
                     ("src/app.ts", "src/shared/date.ts"),  # baseUrl, inherited through extends
                     ("web/a.js", "web/b.js")]:  # the nearest config wins
            self.assertIn(pair, pairs)
        self.assertEqual(len(pairs), 5)  # react is not a repo file
        self.assertIn("path aliases", methods["JS/TS"])

    def test_solution_style_tsconfig_reads_aliases_from_its_references(self):
        pairs, _ = self.graph({
            "tsconfig.json": '{"files": [], "references": [{"path": "./tsconfig.app.json"}]}',
            "tsconfig.app.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}',
            "src/a.tsx": 'import { B } from "@/components/B"\n', "src/components/B/index.tsx": "export const B = 1\n",
        })
        self.assertEqual(pairs, [("src/a.tsx", "src/components/B/index.tsx")])

    def test_jsonc_reader(self):
        self.assertEqual(lenses.jsonc('{"a": "x//y", /* c */ "b": [1, 2,], // end\n}'), {"a": "x//y", "b": [1, 2]})

    def test_rust_mod_and_crate_paths(self):
        pairs, methods = self.graph({
            "Cargo.toml": '[workspace]\nmembers = ["core"]\n\n[package]\nname = "app"\n',
            "src/main.rs": "mod api;\nmod store;\nuse core_lib::model::User;\nfn main() {}\n",
            "src/api.rs": "mod routes;\nuse crate::store::{db, cache::Cache};\n",
            "src/api/routes.rs": "use super::super::store::db;\nuse self::helpers;\n",
            "src/store/mod.rs": "pub mod db;\npub mod cache;\n", "src/store/db.rs": "", "src/store/cache.rs": "",
            "core/Cargo.toml": '[package]\nname = "core-lib"\n', "core/src/lib.rs": "pub mod model;\n",
            "core/src/model.rs": "pub struct User;\n",
        })
        for pair in [("src/main.rs", "src/api.rs"), ("src/main.rs", "src/store/mod.rs"), ("src/api.rs", "src/api/routes.rs"),
                     ("src/api.rs", "src/store/db.rs"), ("src/api.rs", "src/store/cache.rs"),
                     ("src/api/routes.rs", "src/store/db.rs"), ("src/store/mod.rs", "src/store/db.rs"),
                     ("src/main.rs", "core/src/model.rs"),  # a workspace crate, by its name with - as _
                     ("core/src/lib.rs", "core/src/model.rs")]:
            self.assertIn(pair, pairs)
        self.assertIn("Rust", methods)

    def test_csharp_using_matches_namespaces(self):
        pairs, methods = self.graph({
            "Api/Controllers/Orders.cs": "using System;\nusing Shop.Data;\nusing static Shop.Util.Money;\n"
                                         "namespace Shop.Api;\nclass Orders {}\n",
            "Data/Db.cs": "namespace Shop.Data\n{\n  class Db {}\n}\n", "Data/Repo.cs": "namespace Shop.Data;\nclass Repo {}\n",
            "Util/Money.cs": "namespace Shop.Util;\nstatic class Money {}\n", "Util/Other.cs": "namespace Shop.Util;\n",
        })
        self.assertEqual(pairs, [("Api/Controllers/Orders.cs", "Data/Db.cs"), ("Api/Controllers/Orders.cs", "Data/Repo.cs"),
                                 ("Api/Controllers/Orders.cs", "Util/Money.cs")])  # the static class, not its namespace
        self.assertIn("namespace", methods["C#"])

    def test_ruby_require_relative(self):
        pairs, methods = self.graph({
            "app/main.rb": "require_relative 'models/user'\nrequire_relative '../lib/thing.rb'\nrequire 'json'\nrequire 'billing/invoice'\n",
            "app/models/user.rb": "", "lib/thing.rb": "", "lib/billing/invoice.rb": "",
        })
        self.assertEqual(pairs, [("app/main.rb", "app/models/user.rb"), ("app/main.rb", "lib/billing/invoice.rb"),
                                 ("app/main.rb", "lib/thing.rb")])
        self.assertIn("require_relative", methods["Ruby"])

    def test_php_use_and_require(self):
        pairs, methods = self.graph({
            "src/Http/Controller.php": "<?php\nnamespace App\\Http;\n\nuse App\\Models\\User;\nuse App\\Services\\{Mailer, Billing as B};\n"
                                       "use Stripe\\StripeClient;\nrequire_once __DIR__ . '/../helpers.php';\n"
                                       "class Controller { use Traits\\Loggable; }\n",
            "src/Models/User.php": "<?php\nnamespace App\\Models;\nclass User {}\n",
            "src/Services/Mailer.php": "<?php\nnamespace App\\Services;\nclass Mailer {}\n",
            "src/Services/Billing.php": "<?php\nnamespace App\\Services;\nclass Billing {}\n",
            "src/helpers.php": "<?php\nfunction h() {}\n",
        })
        self.assertEqual(pairs, [("src/Http/Controller.php", "src/Models/User.php"),
                                 ("src/Http/Controller.php", "src/Services/Billing.php"),
                                 ("src/Http/Controller.php", "src/Services/Mailer.php"),
                                 ("src/Http/Controller.php", "src/helpers.php")])
        self.assertIn("PHP", methods)

    def test_dart_package_and_relative_imports(self):
        pairs, methods = self.graph({
            "app/pubspec.yaml": "name: shop_app\ndependencies:\n  flutter:\n    sdk: flutter\n",
            "app/lib/main.dart": "import 'package:shop_app/screens/home.dart';\nimport 'package:flutter/material.dart';\n"
                                 "import 'dart:async';\nexport 'util.dart';\npart 'main.g.dart';\n",
            "app/lib/screens/home.dart": "import '../util.dart';\n", "app/lib/util.dart": "", "app/lib/main.g.dart": "",
        })
        self.assertEqual(pairs, [("app/lib/main.dart", "app/lib/main.g.dart"), ("app/lib/main.dart", "app/lib/screens/home.dart"),
                                 ("app/lib/main.dart", "app/lib/util.dart"), ("app/lib/screens/home.dart", "app/lib/util.dart")])
        self.assertIn("Dart", methods)

    def test_c_includes_resolve_next_to_the_file_then_by_name(self):
        pairs, methods = self.graph({
            "src/net/socket.c": '#include "socket.h"\n#include "util/log.h"\n#include <stdio.h>\n#include "missing.h"\n',
            "src/net/socket.h": "", "include/util/log.h": "", "other/util/log.h.bak": "",
            "src/app/main.cpp": '#include "config.hpp"\n', "src/app/config.hpp": "", "vendor/x/config.hpp": "",
        })
        self.assertEqual(pairs, [("src/app/main.cpp", "src/app/config.hpp"), ("src/net/socket.c", "include/util/log.h"),
                                 ("src/net/socket.c", "src/net/socket.h")])
        self.assertIn("C/C++", methods)

    def test_swift_is_named_as_not_linked(self):
        pairs, methods = self.graph({"App/View.swift": "import SwiftUI\n", "App/Model.swift": "struct M {}\n"})
        self.assertEqual(pairs, [])
        self.assertIn("not linked", methods["Swift"])


class ServicesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_evidence_decides_found_or_possible(self):
        write(self.root, {
            "pay/charge.py": "import stripe\nKEY = os.environ['STRIPE_SECRET']\n",
            "mail/send.ts": "const k = process.env.SENDGRID_API_KEY\n",
            "requirements.txt": "stripe==9.0\nopenai>=1\n",
            "store/db.py": "import psycopg\n",
        })
        files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        owned = {"Payments": ["pay/charge.py"], "Mail": ["mail/send.ts"], "Store": ["store/db.py"]}
        found = {s["name"]: s for s in lenses.find_services(self.root, files, owned, lenses.load_services())}
        self.assertEqual(found["Stripe"]["status"], "found")
        self.assertEqual(found["Stripe"]["uses"][0]["component"], "Payments")
        kinds = {e["kind"] for e in found["Stripe"]["uses"][0]["evidence"]}
        self.assertEqual(kinds, {"import", "setting"})
        self.assertEqual(found["SendGrid"]["status"], "possible")  # one setting name alone is a weak clue
        self.assertEqual(found["OpenAI API"]["status"], "possible")  # listed in a manifest, never imported
        self.assertEqual(found["OpenAI API"]["uses"], [])
        self.assertEqual(found["PostgreSQL"]["kind"], "data")

    def found(self, files: dict[str, str], owned: dict[str, list[str]]) -> dict:
        write(self.root, files)
        return {s["name"]: s for s in lenses.find_services(self.root, sorted(files), owned, lenses.load_services())}

    def test_sdk_imports_in_every_language(self):
        found = self.found({
            "rs/pay.rs": "use stripe::Client;\n", "cs/Mail.cs": "using SendGrid;\nusing SendGrid.Helpers.Mail;\n",
            "rb/sms.rb": "require 'twilio-ruby'\n", "php/Db.php": "<?php\nuse MongoDB\\Client;\n",
            "dart/main.dart": "import 'package:firebase_core/firebase_core.dart';\n",
            "kt/Pay.kt": "import com.anthropic.client.AnthropicClient\n",  # JVM namespaces match as prefixes too
        }, {"Rs": ["rs/pay.rs"], "Cs": ["cs/Mail.cs"], "Rb": ["rb/sms.rb"], "Php": ["php/Db.php"],
            "Dart": ["dart/main.dart"], "Kt": ["kt/Pay.kt"]})
        for svc, comp in [("Stripe", "Rs"), ("SendGrid", "Cs"), ("Twilio", "Rb"), ("MongoDB", "Php"), ("Firebase", "Dart"),
                          ("Anthropic API", "Kt")]:
            self.assertEqual(found[svc]["status"], "found", svc)
            self.assertEqual([u["component"] for u in found[svc]["uses"]], [comp])

    def test_settings_and_addresses_in_any_source_file(self):
        found = self.found({
            "ios/Api.swift": 'let u = URL(string: "https://api.openai.com/v1")!\n',
            "deploy.sh": 'curl https://api.stripe.com/v1/charges\n',
            "rs/cfg.rs": 'let k = std::env::var("SENTRY_DSN");\n', "rb/cfg.rb": "k = ENV.fetch('POSTHOG_KEY')\n",
            "cs/Cfg.cs": 'var k = Environment.GetEnvironmentVariable("ALGOLIA_APP_ID");\n',
            "README.md": "See https://api.twilio.com for details\n",  # docs are not sources
        }, {"Ios": ["ios/Api.swift"], "Ops": ["deploy.sh"], "Rs": ["rs/cfg.rs"], "Rb": ["rb/cfg.rb"], "Cs": ["cs/Cfg.cs"]})
        self.assertEqual(found["OpenAI API"]["status"], "found")
        self.assertEqual(found["Stripe"]["uses"][0]["component"], "Ops")
        self.assertEqual(found["Sentry"]["uses"][0]["evidence"][0]["what"], "rs/cfg.rs reads SENTRY_DSN")
        self.assertEqual(found["PostHog"]["uses"][0]["component"], "Rb")
        self.assertEqual(found["Algolia"]["uses"][0]["component"], "Cs")
        self.assertNotIn("Twilio", found)

    def test_manifests_of_every_ecosystem(self):
        write(self.root, {
            "Cargo.toml": '[package]\nname = "x"\n\n[dependencies]\nasync-stripe = "0.37"\nserde = "1"\n\n'
                          '[dependencies.aws-sdk-s3]\nversion = "1"\n\n[target.\'cfg(unix)\'.dev-dependencies]\nrusqlite = "0.31"\n',
            "Api/Api.csproj": '<Project><ItemGroup><PackageReference Include="Npgsql" Version="8" /></ItemGroup></Project>',
            "Gemfile": "source 'https://rubygems.org'\ngem 'sentry-ruby'\ngem \"rails\", \"~> 7\"\n",
            "composer.json": '{"require": {"php": "^8.2", "predis/predis": "^2"}, "require-dev": {"phpunit/phpunit": "^10"}}',
            "app/pubspec.yaml": "name: app\ndependencies:\n  flutter:\n    sdk: flutter\n  supabase_flutter: ^2.0.0\n"
                                "dev_dependencies:\n  test: any\nflutter:\n  uses-material-design: true\n",
        })
        files = ["Api/Api.csproj", "Cargo.toml", "Gemfile", "app/pubspec.yaml", "composer.json"]
        declared = lenses.manifest_packages(self.root, files)
        for name in ["async-stripe", "aws_sdk_s3", "rusqlite", "Npgsql", "sentry-ruby", "rails", "predis/predis",
                     "supabase_flutter", "test"]:
            self.assertIn(name, declared)
        for name in ["x", "version", "php", "uses-material-design", "sdk"]:
            self.assertNotIn(name, declared)
        found = {s["name"]: s for s in lenses.find_services(self.root, files, {}, lenses.load_services())}
        for svc in ["Stripe", "Amazon Web Services", "SQLite", "PostgreSQL", "Sentry", "Redis", "Supabase"]:
            self.assertEqual(found[svc]["status"], "possible", svc)


class CouplingTests(unittest.TestCase):
    def commits(self, groups):
        return [{"added": {f: 1 for f in g}} for g in groups]

    def test_thresholds_follow_code_maat(self):
        h = self.commits([["a.py", "b.py"]] * 5 + [["a.py"]] * 2 + [["c.py", "d.py"]] * 4)
        out = lenses.coupling(h, {"a.py", "b.py", "c.py", "d.py"})
        self.assertEqual([(x["a"], x["b"]) for x in out], [("a.py", "b.py")])  # c/d share only 4 commits
        self.assertAlmostEqual(out[0]["degree"], round(5 / 6, 2))

    def test_big_commits_are_ignored(self):
        big = [f"f{i}.py" for i in range(40)]
        out = lenses.coupling(self.commits([big] * 6), set(big))
        self.assertEqual(out, [])


class ImpactTests(unittest.TestCase):
    def data(self):
        pairs = [("b/b.py", "a/a.py"), ("c/c.py", "b/b.py"), ("d/d.py", "c/c.py"), ("e/e.py", "d/d.py"),
                 ("tests/test_a.py", "a/a.py")]
        return {"pairs": pairs, "coupling": [{"a": "a/a.py", "b": "x/x.py", "shared": 6, "degree": 0.6}],
                "tests": lenses.test_map(pairs, ["a/a.py", "b/b.py", "tests/test_a.py"]),
                "services": [{"name": "Stripe", "kind": "payments", "status": "found",
                              "uses": [{"component": "A", "evidence": [{"kind": "import", "what": "a/a.py imports stripe"}]}]}]}

    def test_groups_by_distance_and_evidence(self):
        owned = {n: [f"{n.lower()}/{n.lower()}.py"] for n in "ABCDEX"}
        owned["Tests"] = ["tests/test_a.py"]
        m = {"components": [{"name": n} for n in owned], "edges": []}
        flows = [{"title": "Checkout", "steps": [{"component": "B"}]}]
        imp = lenses.impact(self.data(), m, owned, ["a/a.py"], flows, start_comps=["A"])
        names = lambda g: [i["name"] for i in imp[g]]  # noqa: E731
        self.assertIn("B", names("must"))  # imports the change directly
        self.assertIn("tests/test_a.py", names("must"))
        self.assertIn("Checkout", names("must"))  # a journey through a directly affected Component
        self.assertIn("C", names("should"))  # two steps away
        self.assertIn("D", names("should"))  # three steps away
        self.assertIn("X", names("should"))  # changes together, no import
        self.assertIn("E", names("fyi"))  # four steps away
        self.assertIn("Stripe", names("fyi"))
        x = next(i for i in imp["should"] if i["name"] == "X")
        self.assertIn("60% of their commits", x["why"][0])
        c = next(i for i in imp["should"] if i["name"] == "C")
        self.assertIn("2 steps away", c["why"][0])

    def test_weave_map_edges_count_as_direct_use(self):
        owned = {"A": ["a/a.py"], "Docs": ["docs/x.md"]}
        m = {"components": [{"name": "A"}, {"name": "Docs"}], "edges": [{"from": "Docs", "to": "A", "label": "describes"}]}
        imp = lenses.impact({"pairs": [], "coupling": [], "tests": {}, "services": []}, m, owned, ["a/a.py"], [], ["A"])
        self.assertEqual(imp["must"][0]["why"], ["the Weave map says Docs uses A (describes)"])

    def test_checklist_lines_come_from_templates(self):
        owned = {n: [f"{n.lower()}/{n.lower()}.py"] for n in "ABCDEX"}
        m = {"components": [{"name": "B", "purpose": "billing"}] + [{"name": n} for n in "ACDEX"], "edges": []}
        flows = [{"title": "Checkout", "steps": [{"component": "B"}]}]
        imp = lenses.impact(self.data(), m, owned, ["a/a.py"], flows, ["A"])
        md = lenses.checklist_md("Pay faster", imp, m, flows, "main", "proj@abc")
        self.assertIn("# Release checklist: Pay faster", md)
        self.assertIn("- [ ] **B** (billing) may be affected: b/b.py imports a/a.py. Check: *Checkout* still works.", md)
        self.assertIn("Check: no journey recorded", md)  # never invents a check
        self.assertIn("## Must check", md)
        self.assertIn("## FYI", md)


class WorkOrderTests(unittest.TestCase):
    def t(self, state, deps=()):
        return {"state": state, "deps": list(deps)}

    def test_critical_path_is_the_longest_unfinished_chain(self):
        tix = {"f/01": self.t("INTEGRATED"), "f/02": self.t("READY", ["f/01"]), "f/03": self.t("PLANNED", ["f/02"]),
               "f/04": self.t("PLANNED", ["f/03"]), "f/05": self.t("READY")}
        w = lenses.work_order(tix)
        self.assertEqual(w["critical"], ["f/02", "f/03", "f/04"])
        self.assertEqual(w["ready"], ["f/02", "f/05"])
        self.assertEqual(w["cycle"], [])

    def test_a_cycle_is_named(self):
        w = lenses.work_order({"f/01": self.t("READY", ["f/02"]), "f/02": self.t("READY", ["f/01"])})
        self.assertTrue(w["cycle"])
        self.assertEqual(w["critical"], [])


class DotTests(unittest.TestCase):
    def test_one_stable_graph_for_every_lens(self):
        m = {"components": [{"name": "API", "purpose": "routes", "status": "built"},
                            {"name": "Store", "purpose": 'db "main"', "status": "planned"}],
             "edges": [{"from": "API", "to": "Store", "label": "SQL"}]}
        data = {"services": [{"name": "Redis", "kind": "data", "status": "found",
                              "uses": [{"component": "API", "evidence": [{"kind": "import", "what": "api imports redis"}]}]}],
                "code_edges": [{"from": "API", "to": "Store", "count": 3, "examples": ["a imports b"]}],
                "comp_coupling": [{"a": "API", "b": "Store", "degree": 0.5, "pairs": [{"a": "x", "b": "y", "degree": 0.5}]}]}
        dot = lenses.map_dot(m, data)
        self.assertEqual(dot, lenses.map_dot(m, data))  # deterministic
        self.assertIn('class="uses map code"', dot)  # the table edge and the code edge are one line
        self.assertIn('label="SQL"', dot)  # stored words only; the count is in the hover text
        self.assertIn("API imports Store 3×", dot)
        self.assertIn("shape=cylinder", dot)  # data store
        self.assertIn('class="together"', dot)
        self.assertIn("constraint=false", dot)  # coupling never moves Components
        self.assertIn("dashed", dot)  # planned
        self.assertIn('db \\"main\\"', dot)  # quotes escaped


class LoomLensTests(LoomTestCase):
    def build(self) -> Path:
        r = self.base / "shop"
        write(r, {
            "pay/__init__.py": "", "pay/charge.py": "import stripe\nfrom store import db\n",
            "store/__init__.py": "", "store/db.py": "X = 1\n",
            "web/app.py": "from pay import charge\n",
            "tests/test_db.py": "from store import db\n",
        })
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        (r / ".orchestrator").mkdir()
        (r / ".orchestrator/weave-map.md").write_text(map_md(
            [("Payments", "takes money", ["pay/**"]), ("Store", "keeps data", ["store/**"]),
             ("Web", "pages", ["web/**"]), ("Tests", "checks", ["tests/**"])], [("Web", "Payments", "")]))
        self.loom("warp", cwd=r)
        self.loom("draft", cwd=r)
        return r

    def test_pattern_impact_and_dashboard_state(self):
        r = self.build()
        out = self.loom("pattern", cwd=r)
        self.assertIn("links · 3 code links between Components (2 not in the Edges table), 1 Outside services", out)
        out = self.loom("unravel", "impact", "Store", cwd=r)
        self.assertIn("impact of Store:", out)
        self.assertIn("must: Payments, Tests, tests/test_db.py (test)", out)
        self.assertIn("should: Web", out)
        self.assertNotIn("imports", out)  # counts and names only: evidence stays out of agent context
        self.assertIn("impact of store/db.py", self.loom("unravel", "impact", "store/db.py", cwd=r))
        self.loom("unravel", "impact", "nothing/here.py", cwd=r, ok=False)
        self.loom("tapestry", cwd=r)
        js = (r / ".orchestrator/state.js").read_text()
        s = json.loads(js[len("weaveState("):js.rstrip().rindex(")")])
        self.assertIn("digraph weave", s["lenses"]["dot"])
        self.assertEqual([x["name"] for x in s["lenses"]["services"]], ["Stripe"])
        self.assertNotIn("pairs", s["lenses"])  # file-level lists stay in the cache
        self.assertIn("lenses.json", (r / ".orchestrator/.gitignore").read_text().split())
        self.assertFalse((r / ".orchestrator/unravel/lenses.json").exists())  # the cache lives beside state.js

    def test_checklist_from_a_feature_diff(self):
        r = self.build()
        d = r / ".orchestrator/features/speed/issues"
        d.mkdir(parents=True)
        (r / ".orchestrator/features/speed/spec.md").write_text("# Faster storage\n")
        (d / "01-db.md").write_text("# 01: db\n\n**Blocked by:** None\n\n**Owns:** store/db.py\n\n**Size:** S\n\n**Risk:** low\n")
        sh("git add -A && git commit -qm plan && git switch -qc weave/speed && echo 'X = 2' > store/db.py "
           "&& git commit -qam faster && git switch -q main", r)
        out = self.loom("checklist", "speed", cwd=r)
        self.assertIn("1 changed files", out)
        md = (r / ".orchestrator/features/speed/release-checklist.md").read_text()
        self.assertIn("# Release checklist: Faster storage", md)
        self.assertIn("**Payments** (takes money) may be affected: pay/charge.py imports store/db.py", md)
        self.assertIn("Run `tests/test_db.py`", md)
        self.assertIn("features/*/release-checklist.md", (r / ".orchestrator/.gitignore").read_text())

    def test_unlabeled_links_are_listed_for_words(self):
        r = self.build()
        sys.path.insert(0, str(LOOM.parent))
        import loom as L
        import os
        cwd = os.getcwd()
        os.chdir(r)
        try:
            links = L.unlabeled_links(L.Loom())
        finally:
            os.chdir(cwd)
        self.assertIn("Payments → Store: pay/charge.py imports store/db.py", links)
        self.assertIn("Payments → Stripe (payments): pay/charge.py imports stripe", links)
        self.assertFalse(any(x.startswith("Web → Payments") for x in links))  # already in the Edges table


if __name__ == "__main__":
    unittest.main()


class ContextTests(LoomLensTests):
    """Context files, the Context index and the routing block (ADRs 0014, 0015)."""
    test_pattern_impact_and_dashboard_state = None
    test_checklist_from_a_feature_diff = None
    test_unlabeled_links_are_listed_for_words = None

    def test_every_component_gets_a_context_file_with_links_from_code(self):
        r = self.build()
        p = r / ".orchestrator/unravel/payments.md"
        text = p.read_text()
        self.assertIn("level=links", text)
        self.assertIn("- **Uses:** Store (1 imports)", text)
        self.assertIn("- **Used by:** Web (1 imports)", text)
        self.assertIn("- **Outside services:** Stripe", text)
        self.assertIn("If it changes:", text)
        # prose added by hand survives a refresh; only Links is rewritten
        p.write_text(text.replace("## Links", "## Purpose\n\nTakes card payments.\n\n## Links"))
        (r / "pay/refund.py").write_text("from store import db\n")
        sh("git add -A && git commit -qm refund", r)
        out = self.loom("mend", cwd=r)
        self.assertIn("links refreshed", out)
        text = p.read_text()
        self.assertIn("Takes card payments.", text)
        self.assertIn("- **Uses:** Store (2 imports)", text)
        self.assertNotIn("payments", self.loom("pattern", cwd=r).split("unravel ·")[-1].split("\n")[0].lower())

    def test_new_guide_keeps_the_links(self):
        r = self.build()
        self.loom("unravel", "new", "guide", "Payments", cwd=r)
        text = (r / ".orchestrator/unravel/payments.md").read_text()
        self.assertIn("## Purpose", text)
        self.assertIn("- **Uses:** Store", text)
        self.assertNotIn("level=links", text)

    def test_index_lists_files_and_keeps_the_users_rows(self):
        r = self.build()
        mp = r / ".orchestrator/weave-map.md"
        text = mp.read_text()
        self.assertIn("## Context index", text)
        self.assertIn("| `.orchestrator/unravel/payments.md` | Component Payments: takes money |  | links only (no prose yet) |", text)
        text = text.replace("| `.orchestrator/unravel/store.md` | Component Store: keeps data |  |",
                            "| `.orchestrator/unravel/store.md` | Component Store: keeps data | schema changes |")
        text = text.rstrip() + "\n| `docs/api.md` | the public API contract | API work | mine |\n"
        mp.write_text(text)
        self.loom("draft", cwd=r)
        text = mp.read_text()
        self.assertIn("| `.orchestrator/unravel/store.md` | Component Store: keeps data | schema changes |", text)
        self.assertIn("| `docs/api.md` | the public API contract | API work | user-added |", text)
        self.assertEqual(text.count("## Context index"), 1)
        self.assertEqual(text.count("## Diagram"), 1)

    def test_routing_block_goes_into_the_existing_instruction_file(self):
        r = self.build()
        before = (r / "AGENTS.md").read_text()
        self.assertIn("Read `.orchestrator/weave-map.md` first", before)  # warp writes it with the weave block
        out = self.loom("draft", "--routing", cwd=r)
        self.assertIn("routing rules written to AGENTS.md", out)
        self.assertEqual((r / "AGENTS.md").read_text().count("Reading only what a task needs"), 1)

    def test_routing_alone_in_an_unwarped_repo(self):
        r = self.base / "plain"
        write(r, {"a.py": "x = 1\n", "CLAUDE.md": "# Rules\n"})
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        self.loom("draft", "--routing", cwd=r)
        text = (r / "CLAUDE.md").read_text()
        self.assertTrue(text.startswith("# Rules"))
        self.assertIn("## Weave map", text)
        self.assertFalse((r / "AGENTS.md").exists())  # never AGENTS.md beside a lone CLAUDE.md

    def test_planned_component_gets_a_folder_with_an_in_place_context_file(self):
        r = self.build()
        mp = r / ".orchestrator/weave-map.md"
        mp.write_text(mp.read_text().replace("| Tests | checks | `tests/**` |",
                                             "| Tests | checks | `tests/**` |\n| Mailer | sends receipts | `mailer/**` | planned |"))
        self.loom("draft", cwd=r)
        agents = r / "mailer/AGENTS.md"
        self.assertIn("<!-- weave:context -->", agents.read_text())
        self.assertEqual((r / "mailer/CLAUDE.md").read_text(), "@AGENTS.md\n")
        self.assertFalse((r / ".orchestrator/unravel/mailer.md").exists())
        self.assertIn("| `mailer/AGENTS.md` | Component Mailer: sends receipts |", mp.read_text())
        # an existing folder is never given an AGENTS.md: weave doesn't add files to code it didn't create
        self.assertFalse((r / "store/AGENTS.md").exists())

    def test_rethread_moves_old_records_into_the_feature_folder(self):
        r = self.build()
        d = r / ".orchestrator/features/speed/issues"
        d.mkdir(parents=True)
        (d / "01-db.md").write_text("# 01: db\n\n**Blocked by:** None\n\n**Owns:** store/db.py\n")
        old = r / ".orchestrator/handovers/speed/01"
        old.mkdir(parents=True)
        (old / "x.md").write_text("# Handover\n")
        out = self.loom("rethread", cwd=r)
        self.assertIn("moved handovers/speed/ → features/speed/handovers/", out)
        self.assertTrue((r / ".orchestrator/features/speed/handovers/01/x.md").exists())
        self.assertFalse((r / ".orchestrator/handovers").exists())


class PipelineTests(LoomTestCase):
    def test_offer_answer_and_template(self):
        out = self.loom("pattern")
        self.assertIn("pipeline · no CI yet", out)
        out = self.loom("pipeline")
        self.assertIn("decision ask · CI found: none", out)
        self.assertIn("offer:", out)
        self.set_config('suite = []', 'suite = ["python3 -m pytest -q"]')
        (self.repo / "requirements.txt").write_text("pytest\n")
        y = self.loom("pipeline", "--template")
        self.assertIn("uses: actions/setup-python@v5", y)
        self.assertIn("python -m pip install -r requirements.txt", y)
        self.assertIn("          python3 -m pytest -q", y)
        self.assertIn("branches: [main]", y)
        self.assertNotIn("loom", y.split("\n", 1)[1])  # CI runs plain commands; weave isn't needed there
        self.loom("pipeline", "--decide", "declined")
        self.assertIn('decision = "declined"', (self.repo / ".orchestrator/config.toml").read_text())
        self.assertNotIn("pipeline ·", self.loom("pattern"))

    def test_existing_ci_means_no_offer(self):
        (self.repo / ".github/workflows").mkdir(parents=True)
        (self.repo / ".github/workflows/ci.yml").write_text("name: ci\n")
        self.assertNotIn("offer:", self.loom("pipeline"))
        self.assertIn("CI found: .github/workflows", self.loom("pipeline"))


class DepcruiseTests(unittest.TestCase):
    """dependency-cruiser is used only when the repo has it installed; a stand-in script plays it here (no Node needed)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write(self.root, {
            "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["src/*"]}}}',
            "src/lib/util.ts": "export const x = 1\n",
            "src/api/routes.ts": 'import { x } from "@/lib/util"\n',  # an alias
        })
        self.files = ["src/api/routes.ts", "src/lib/util.ts", "tsconfig.json"]

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, modules: list) -> Path:
        (d := self.root / "node_modules/.bin").mkdir(parents=True, exist_ok=True)
        log = self.root.parent / (self.root.name + "-args.txt")      # beside the repo, so that the scan doesn't read it
        self.addCleanup(log.unlink, missing_ok=True)
        payload = json.dumps({"modules": modules}).replace("'", "'\\''")
        fake_bin(d, "depcruise", f"printf '%s\\n' \"$*\" > '{log}'\ncat \"$2\" >> '{log}'\nprintf '%s' '{payload}'")
        return log

    def test_exact_links_from_dependency_cruiser(self):
        log = self.fake([{"source": "src/api/routes.ts", "dependencies": [{"resolved": "src/lib/util.ts"}]},
                         {"source": "src/lib/util.ts", "dependencies": []}])
        pairs, methods = lenses.import_graph(self.root, self.files)
        self.assertEqual(pairs, [("src/api/routes.ts", "src/lib/util.ts")])
        self.assertEqual(methods["JS/TS"], "dependency-cruiser (exact)")
        args = log.read_text()
        self.assertIn("--config", args)
        self.assertIn('"tsConfig": {"fileName": "tsconfig.json"}', args)  # weave's temporary config, outside the repo
        self.assertFalse(any(p.name.startswith("weave-depcruise") for p in self.root.rglob("*")))

    def test_an_empty_result_falls_back_and_says_why(self):
        self.fake([])
        pairs, methods = lenses.import_graph(self.root, self.files)
        self.assertEqual(pairs, [("src/api/routes.ts", "src/lib/util.ts")])  # the built-in scan reads the alias too
        self.assertIn("read no files", methods["JS/TS"])
        self.assertIn("path aliases", methods["JS/TS"])

    def test_the_repos_own_config_wins(self):
        (self.root / ".dependency-cruiser.cjs").write_text("module.exports = {}\n")
        log = self.fake([{"source": "src/lib/util.ts", "dependencies": []}])
        lenses.import_graph(self.root, self.files)
        self.assertIn(str(self.root / ".dependency-cruiser.cjs"), log.read_text())


import cited  # noqa: E402


class CitedCheckTests(unittest.TestCase):
    """Cited links (ADR-0017): a model proposes, code decides."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write(self.root, {
            "web/client.py": "import requests\n\ndef place(o):\n    return requests.post(BASE + \"/orders\", json=o)\n",
            "orders/routes.py": "app = App()\n\n@app.post(\"/orders\")\ndef create(o):\n    pass\n",
            "orders/ledger.py": "X = 1\n",
        })
        self.comps = {"Web": {"name": "Web", "aliases": []}, "Orders": {"name": "Orders", "aliases": ["order book"]}}
        self.owned = {"Web": ["web/client.py"], "Orders": ["orders/routes.py", "orders/ledger.py"]}
        self.comp_of = {f: c for c, fs in self.owned.items() for f in fs}

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, cell, frm="Web", to="Orders", strict=True):
        return cited.check(self.root, cited.parse(cell), frm, to, self.comps, self.comp_of, self.owned, strict)

    def test_evidence_cells_round_trip(self):
        cell = "`web/client.py:4` → `orders/routes.py:3` (`/orders`)"
        ev = cited.parse(cell)
        self.assertEqual(ev, {"stale": False, "cites": [("web/client.py", 4), ("orders/routes.py", 3)], "literal": "/orders"})
        self.assertEqual(cited.render(ev["cites"], ev["literal"]), cell)
        self.assertTrue(cited.parse("stale: " + cell)["stale"])
        self.assertIsNone(cited.parse(""))
        self.assertIsNone(cited.parse("calls over HTTP"))
        bare = cited.parse("deploy/compose.yaml:2 → core/Dockerfile:1 (`localhost:8080`)")  # as a model often writes it
        self.assertEqual(bare["cites"], [("deploy/compose.yaml", 2), ("core/Dockerfile", 1)])
        self.assertEqual(bare["literal"], "localhost:8080")

    def test_both_sides_must_hold_the_literal(self):
        self.assertEqual(self.check("`web/client.py:4` → `orders/routes.py:3` (`/orders`)")[0], "ok")
        status, _, why = self.check("`web/client.py:3` → `orders/routes.py:3` (`/orders`)")
        self.assertEqual((status, why), ("rejected", "`web/client.py:3` doesn't contain `/orders`"))
        self.assertIn("belongs to Orders", self.check("`orders/routes.py:3` → `web/client.py:4` (`/orders`)")[2])
        self.assertIn("not a file", self.check("`web/nope.py:1` → `orders/routes.py:3` (`/orders`)")[2])
        self.assertIn("at least 3", self.check("`web/client.py:4` → `orders/routes.py:3` (`/o`)")[2])
        self.assertIn("different Components", self.check("`web/client.py:4` (`/orders`)", to="Web")[2])

    def test_a_plain_word_is_too_weak_to_tie_two_lines(self):
        write(self.root, {"web/client.py": "orders = 1\n", "orders/routes.py": "orders = 2\n"})
        self.assertIn("too plain", self.check("`web/client.py:1` → `orders/routes.py:1` (`orders`)")[2])
        for lit in ("/orders", "ORDER_URL", "OrderPlaced", "order.placed", "ordersqueue"):
            self.assertTrue(cited.distinctive(lit), lit)

    def test_weakness_counts_test_files_and_comment_lines(self):
        write(self.root, {"tests/test_routes.py": "post('/orders')\n", "web/notes.py": "# see /orders\n"})
        self.assertEqual(cited.weakness(self.root, cited.parse("`web/client.py:4` → `orders/routes.py:3` (`/orders`)")), (0, 0))
        self.assertEqual(cited.weakness(self.root, cited.parse("`web/notes.py:1` → `tests/test_routes.py:1` (`/orders`)")), (1, 1))

    def test_one_line_must_name_the_target(self):
        self.assertIn("doesn't name Orders", self.check("`web/client.py:4` (`requests.post`)")[2])
        (self.root / "web/client.py").write_text("from x import ledger_client\nledger.send()\n# the order book\n")
        self.assertEqual(self.check("`web/client.py:2` (`ledger`)")[0], "ok")  # one of Orders' file names
        self.assertEqual(self.check("`web/client.py:3` (`order book`)")[0], "ok")  # one of its Also called words

    def test_stored_links_move_with_their_lines_and_go_stale_when_gone(self):
        cell = "`web/client.py:4` → `orders/routes.py:3` (`/orders`)"
        (self.root / "orders/routes.py").write_text("# new\n# lines\napp = App()\n\n@app.post(\"/orders\")\n")
        self.assertEqual(self.check(cell, strict=True)[0], "rejected")  # a proposal must cite exactly
        status, cites, _ = self.check(cell, strict=False)
        self.assertEqual((status, cites), ("moved", [("web/client.py", 4), ("orders/routes.py", 5)]))
        (self.root / "orders/routes.py").write_text("@app.post(\"/purchases\")\n")
        status, _, why = self.check(cell, strict=False)
        self.assertEqual((status, why), ("stale", "`/orders` is no longer in `orders/routes.py`"))

    def test_guides_talks_to_rows_become_proposals(self):
        g = {"name": "Web", "talks_to": [
            {"component": "Orders", "direction": "out", "mechanism": "HTTP POST, `web/client.py:4` to `orders/routes.py:3`"},
            {"component": "Orders", "direction": "in", "mechanism": "nothing cited"},
            {"component": "Nowhere", "direction": "out", "mechanism": "`web/client.py:4`"}]}
        import unravel
        props = cited.from_guide(g, self.comps, self.comp_of, self.owned, self.root, unravel.CITE_RE)
        self.assertEqual(props, [{"from": "Web", "to": "Orders", "label": "HTTP POST, to",
                                  "evidence": "`web/client.py:4` → `orders/routes.py:3` (`/orders`)"}])

    def test_the_edges_table_is_rewritten_in_place(self):
        text = map_md([("Web", "pages", ["web/**"])], [("Web", "Orders", "")]) + "\n## Diagram\n\nold\n"
        out = draft.replace_edges(text, [{"from": "Web", "to": "Orders", "label": "places orders with",
                                          "evidence": "`web/client.py:4` (`Orders`)"}])
        self.assertIn("| Web | Orders | places orders with | `web/client.py:4` (`Orders`) |", out)
        self.assertEqual(draft.parse(out)["edges"][0]["evidence"], "`web/client.py:4` (`Orders`)")
        self.assertTrue(out.endswith("## Diagram\n\nold\n"))
        self.assertIn("| Component | Purpose | Paths |", out)


class LoomCitedTests(LoomTestCase):
    def build(self) -> Path:
        r = self.base / "shop"
        write(r, {
            "web/client.py": "import requests\n\ndef place(o):\n    return requests.post(BASE + \"/orders\", json=o)\n",
            "orders/routes.py": "app = App()\n\n@app.post(\"/orders\")\ndef create(o):\n    pass\n",
        })
        sh("git init -q -b main && git config user.email t@t && git config user.name t && git add . && git commit -qm init", r)
        (r / ".orchestrator").mkdir()
        (r / ".orchestrator/weave-map.md").write_text(map_md(
            [("Web", "pages", ["web/**"]), ("Orders", "takes orders", ["orders/**"])], [("Web", "Orders", "")]))
        self.loom("warp", cwd=r)
        out = self.loom("draft", cwd=r)
        self.assertIn("2 Components could get Cited links", out)
        return r

    def lens(self, r: Path) -> dict:
        return json.loads((r / ".orchestrator/lenses.json").read_text())["data"]

    def test_propose_check_store_draw_and_go_stale(self):
        r = self.build()
        brief = self.loom("draft", "--cited", cwd=r)
        self.assertIn("## Web", brief)
        self.assertIn("`from/file.ext:LINE` → `to/file.ext:LINE` (`literal`)", brief)
        self.assertIn("Edges rows with no evidence yet", brief)
        self.assertIn("  Web → Orders\n", brief)
        props = r.parent / "props.txt"
        (r / "web/notes.py").write_text("# posts to /orders\n")
        props.write_text("| Web | Orders | mentions | web/notes.py:1 → orders/routes.py:3 (`/orders`) |\n"  # a comment: weaker
                         "| Web | Orders | names | `web/client.py:4` (`orders`) |\n"  # one line only: weaker than two
                         "| Web | Orders | places orders with | `web/client.py:4` → `orders/routes.py:3` (`/orders`) |\n"
                         "| Orders | Web | calls back | `orders/routes.py:1` (`App`) |\n")
        out = self.loom("draft", "--cite", str(props), cwd=r)
        self.assertIn("kept Web → Orders: `web/client.py:4`", out)  # the line in code wins over the comment
        self.assertIn("turned down Web → Orders: already cited, so web/notes.py:1", out)
        self.assertIn("turned down Web → Orders: already cited, so `web/client.py:4` (`orders`)", out)
        self.assertIn("turned down Orders → Web: `App` doesn't name Web", out)
        self.assertNotIn("could get Cited links", out)  # both were read; nothing changed since
        m = draft.parse((r / ".orchestrator/weave-map.md").read_text())
        self.assertEqual(m["edges"], [{"from": "Web", "to": "Orders", "label": "places orders with",  # the row is backed
                                       "evidence": "`web/client.py:4` → `orders/routes.py:3` (`/orders`)"}])
        store = json.loads((r / ".orchestrator/cited.json").read_text())
        self.assertEqual(sorted(store["asked"]), ["Orders", "Web"])
        self.assertTrue(store["rejected"][0]["reason"].startswith("`App` doesn't name Web"))
        self.assertIn("cited.json", (r / ".orchestrator/.gitignore").read_text())
        data = self.lens(r)
        self.assertIn("arrowhead=onormal", data["dot"])
        html = (r / ".orchestrator/dashboard.html").read_text()  # the page's arrowhead fill must not undo the hollow
        self.assertIn(".vizwrap svg g.edge.cited:not(.code) polygon { fill: var(--panel); }", html)
        self.assertIn("uses, found by a model reading the code", html)
        self.assertIn("found by a model reading the code", data["dot"])
        must = data["impact"]["Orders"]["must"]
        self.assertEqual([i["name"] for i in must], ["Web"])
        self.assertIn("`web/client.py:4` → `orders/routes.py:3`", must[0]["why"][0])
        self.assertEqual([i["name"] for i in data["impact"]["Web"]["must"]], ["Orders"])  # both ways
        ctx = next((r / ".orchestrator").rglob("web.md")).read_text()
        self.assertIn("Orders (places orders with; found by reading the code: `web/client.py:4`", ctx)

        # the literal moves: mend re-anchors it for free
        (r / "orders/routes.py").write_text("# moved\napp = App()\n\n@app.post(\"/orders\")\n")
        out = self.loom("mend", cwd=r)
        self.assertIn("lines moved; line numbers updated", out)
        self.assertIn("`orders/routes.py:4`", (r / ".orchestrator/weave-map.md").read_text())
        # the literal is gone: stale, not drawn, not in Impact, and Web is offered again
        (r / "orders/routes.py").write_text("@app.post(\"/purchases\")\n")
        out = self.loom("mend", cwd=r)
        self.assertIn("stale (`/orders` is no longer in `orders/routes.py`)", out)
        self.assertIn("| stale: `web/client.py:4`", (r / ".orchestrator/weave-map.md").read_text())
        data = self.lens(r)
        self.assertNotIn("onormal", data["dot"])
        self.assertEqual(data["impact"]["Orders"]["must"], [])
        self.assertIn("## Web (has a stale Cited link)", self.loom("draft", "--cited", cwd=r))

    def test_imports_already_show_it_and_off_switch(self):
        r = self.build()
        (r / "web/client.py").write_text("from orders import routes\n# Orders\n")
        sh("git add . && git commit -qm imp", r)
        self.loom("draft", cwd=r)
        props = r.parent / "props.txt"
        props.write_text("Web | Orders | uses | `web/client.py:2` (`Orders`)\n")
        self.assertIn("imports already show this link", self.loom("draft", "--cite", str(props), cwd=r))
        cfg = r / ".orchestrator/config.toml"
        cfg.write_text(cfg.read_text() + "\n[lenses]\ncited_links = \"off\"\n")
        self.assertIn("cited links are off", self.loom("draft", "--cited", cwd=r))


class TestFileLinkTests(unittest.TestCase):
    """Production code never imports test sources, so no link goes from a non-test file to a test file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_package_import_does_not_link_main_code_to_tests_in_that_package(self):
        files = {
            "app/src/main/kotlin/a/Main.kt": "package com.x.app\n\nimport com.x.core.makeClient\n",
            "core/src/main/kotlin/core/Client.kt": "package com.x.core\n\nfun makeClient() = 1\n",
            "core/src/test/kotlin/core/ClientTest.kt": "package com.x.core\n\nimport com.x.app.Main\n",
            "core/src/jvmTest/kotlin/core/Fixtures.kt": "package com.x.core\n\nval f = 1\n",
        }
        write(self.root, files)
        pairs, _ = lenses.import_graph(self.root, sorted(files))
        main = "app/src/main/kotlin/a/Main.kt"
        self.assertIn((main, "core/src/main/kotlin/core/Client.kt"), pairs)
        self.assertNotIn((main, "core/src/test/kotlin/core/ClientTest.kt"), pairs)
        self.assertNotIn((main, "core/src/jvmTest/kotlin/core/Fixtures.kt"), pairs)
        self.assertIn(("core/src/test/kotlin/core/ClientTest.kt", main), pairs)  # a test may import main code

    def test_an_import_links_only_to_files_that_declare_it_never_a_parent_package(self):
        files = {
            # SampleDb is generated (no file declares it); cloudEventFor is a top-level function in one file
            "shared/src/test/kotlin/OutboxTest.kt": "package com.x.outbox\n\nimport com.x.db.SampleDb\nimport com.x.core.cloudEventFor\n",
            "app/src/main/kotlin/MainActivity.kt": "package com.x\n\nclass MainActivity\n",
            "shared/src/main/kotlin/core/Events.kt": "package com.x.core\n\nfun cloudEventFor(s: String) = s\n",
            "app/src/main/kotlin/core/AndroidCore.kt": "package com.x.core\n\nclass AndroidCore\n",
            "shared/src/main/kotlin/util/All.kt": "package com.x.util\n\nimport com.x.core.*\n",
        }
        write(self.root, files)
        pairs, _ = lenses.import_graph(self.root, sorted(files))
        test = "shared/src/test/kotlin/OutboxTest.kt"
        self.assertIn((test, "shared/src/main/kotlin/core/Events.kt"), pairs)
        self.assertNotIn((test, "app/src/main/kotlin/MainActivity.kt"), pairs)  # not com.x, the db package's parent
        self.assertNotIn((test, "app/src/main/kotlin/core/AndroidCore.kt"), pairs)  # same package, doesn't declare it
        wild = "shared/src/main/kotlin/util/All.kt"  # a wildcard import still reaches the whole package
        self.assertIn((wild, "app/src/main/kotlin/core/AndroidCore.kt"), pairs)
        self.assertIn((wild, "shared/src/main/kotlin/core/Events.kt"), pairs)

    def test_a_java_static_import_links_to_its_class(self):
        files = {"a/Use.java": "package com.x.a;\n\nimport static com.x.b.Util.helper;\n",
                 "b/Util.java": "package com.x.b;\n\npublic class Util { public static int helper() { return 1; } }\n"}
        write(self.root, files)
        pairs, _ = lenses.import_graph(self.root, sorted(files))
        self.assertIn(("a/Use.java", "b/Util.java"), pairs)

    def test_kotlin_multiplatform_test_source_sets_are_tests(self):
        import unravel
        for p in ("app/shared/src/jvmTest/kotlin/x/Fixtures.kt", "m/src/commonTest/kotlin/A.kt",
                  "m/src/androidUnitTest/kotlin/A.kt", "m/src/androidInstrumentedTest/kotlin/A.kt"):
            self.assertTrue(unravel.is_test(p), p)
        for p in ("m/src/commonMain/kotlin/A.kt", "docs/latest/notes.kt", "m/src/main/kotlin/Latest.kt"):
            self.assertFalse(unravel.is_test(p), p)


class ServiceVerbTests(unittest.TestCase):
    """The words on an arrow to an Outside service say what the code uses it for (ADR-0020)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def found(self, files: dict[str, str], owned: dict[str, list[str]]) -> dict:
        write(self.root, files)
        return {s["name"]: s for s in lenses.find_services(self.root, sorted(files), owned, lenses.load_services())}

    def dot(self, svcs: dict, edges: list[dict] | None = None) -> str:
        comps = sorted({u["component"] for s in svcs.values() for u in s["uses"]})
        m = {"components": [{"name": c, "purpose": "", "status": "built"} for c in comps], "edges": edges or []}
        return lenses.map_dot(m, {"services": list(svcs.values()), "code_edges": [], "comp_coupling": []})

    def test_push_through_firebase_reads_as_messaging_not_storage(self):
        svcs = self.found({"core/Push.kt": 'val url = "https://fcm.googleapis.com/v1/projects/p/messages:send"\n'},
                          {"Core": ["core/Push.kt"]})
        self.assertEqual(svcs["Firebase"]["uses"][0]["kind"], "messaging")
        self.assertEqual(svcs["Firebase"]["kind"], "messaging")  # drawn as an Outside service, not a data store
        dot = self.dot(svcs)
        self.assertIn('label="sends messages via"', dot)
        self.assertNotIn("shape=cylinder", dot)
        self.assertNotIn("stores data in", dot)

    def test_firebase_naming_no_product_says_only_uses(self):
        svcs = self.found({"core/Push.kt": 'val url = "https://fcm.googleapis.com/v1/x"\n',
                           "app/Main.kt": "import com.google.firebase.FirebaseApp\n"},
                          {"Core": ["core/Push.kt"], "App": ["app/Main.kt"]})
        kinds = {u["component"]: u["kind"] for u in svcs["Firebase"]["uses"]}
        self.assertEqual(kinds, {"Core": "messaging", "App": "any"})
        self.assertEqual(svcs["Firebase"]["kind"], "messaging")  # the one product named decides the box
        dot = self.dot(svcs)
        self.assertIn('label="sends messages via"', dot)
        self.assertIn('label="uses"', dot)
        self.assertNotIn("stores data in", dot)

    def test_firestore_still_reads_as_storage(self):
        svcs = self.found({"web/db.ts": "import { getFirestore } from 'firebase/firestore'\n"}, {"Web": ["web/db.ts"]})
        self.assertIn('label="stores data in"', self.dot(svcs))

    def test_a_label_in_the_edges_table_wins(self):
        svcs = self.found({"core/Push.kt": 'val url = "https://fcm.googleapis.com/v1/x"\n'}, {"Core": ["core/Push.kt"]})
        dot = self.dot(svcs, [{"from": "Core", "to": "Firebase", "label": "sends task reminders via"}])
        self.assertIn('label="sends task reminders via"', dot)
        self.assertNotIn('label="sends messages via"', dot)
