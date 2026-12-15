"""picture: the Deployment picture (ADR-0020 Stage C, v0.18).

One picture per environment, drawn by the same vendored Graphviz as the Lenses (ADR-0012, amended for v0.18):
Nodes nest as frames from the environment down to each container or function, each Component that runs on a Node
sits inside its frame, and Outside services sit at the right edge, outside every environment, as closed boxes.

An Outside service shows only what the repo cites, each fact with its `file:line`: the address it is called at,
a region written next to it, and how we sign in to it: the *name* of the setting that holds the key, and any
OAuth scope. Values are never read, and the dashboard state still goes through the redactor (redact.py).

Everything here is stdlib and deterministic: the same tables and files give the same picture.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

import lenses
import redact

MAX_FACTS = 4
SCOPE_URL = re.compile(r"https://www\.googleapis\.com/auth/[\w.-]+")
SCOPE_LIT = re.compile(r"""\bscopes?["']?\s*(?:[:=,(]|to\b|=>)\s*(?:\[|listOf\(|arrayOf\(|setOf\()?\s*["']([\w:./-]{3,100})["']""", re.I)
REGION = re.compile(r"\b((?:us|eu|ap|sa|ca|me|af|il|mx)-(?:gov-)?(?:east|west|north|south|central|northeast|northwest|"
                    r"southeast|southwest)-\d|(?:us|europe|asia|australia|northamerica|southamerica|me|africa)-"
                    r"(?:east|west|north|south|central|northeast|northwest|southeast|southwest)\d{1,2})\b")
CRED_WORD = re.compile(r"SERVICE_ACCOUNT|CREDENTIAL|(?:^|_)O?AUTH(?:_|$)|CLIENT_ID")
GENERIC_LABEL = {"api", "www", "oauth2", "app", "apps", "cloud", "v1", "v2", "googleapis", "com", "io", "net", "org"}
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|testing)/|(_test|\.test|\.spec|Test|Tests)\.\w+$")


# ---------------------------------------------------------------- what the repo says about each Outside service

def _tokens(svc: dict) -> set[str]:
    """Lower-case words that tie a setting name to a service: its name's words and its addresses' first labels."""
    out = {w for w in re.split(r"[^a-z0-9]+", svc["name"].lower()) if len(w) >= 3}
    for h in svc.get("hosts", []):
        first = h.split(".")[0]
        if first not in GENERIC_LABEL and len(first) >= 3:
            out.add(first)
    return out - GENERIC_LABEL - {"services", "service", "web", "amazon", "google"}


def _owner(host: str, catalogue: list[dict]) -> str | None:
    """The service with the most specific address match (fcm.googleapis.com is Firebase, not Google Cloud)."""
    best = max(((len(x), s["name"]) for s in catalogue for x in s.get("hosts", []) if host == x or host.endswith("." + x)),
               default=None)
    return best[1] if best else None


def service_facts(root: Path, files: list[str], owned: dict[str, list[str]], found: list[dict],
                  catalogue: list[dict] | None = None) -> dict[str, dict]:
    """For each Outside service found, the facts its users' files cite: endpoints, regions, key names and scopes.

    Only lines of files in Components that use the service are read; tests are read last, so a fact is cited from
    product code when it can be. A key is a setting *name* read by code (never a value, never an .env file)."""
    catalogue = catalogue if catalogue is not None else lenses.load_services(root / ".orchestrator" / "services.json")
    cat = {s["name"]: s for s in catalogue}
    users: dict[str, list[str]] = {}
    for s in found:
        if s["status"] == "found":
            for u in s["uses"]:
                users.setdefault(u["component"], []).append(s["name"])
    out = {s["name"]: {"endpoints": [], "regions": [], "keys": [], "scopes": []} for s in found if s["status"] == "found"}

    def add(svc: str, kind: str, value: str, cite: str, comp: str) -> None:
        xs = out[svc][kind]
        if len(xs) < MAX_FACTS and value not in [x["value"] for x in xs]:
            xs.append({"value": value, "cite": cite, "component": comp})

    todo = sorted(((f, c) for c, fs in owned.items() if c in users for f in fs
                   if PurePosixPath(f).suffix in lenses.SOURCE_EXT), key=lambda x: (bool(TEST_PATH.search(x[0])), x[0]))
    for f, comp in todo:
        src = lenses._read(root, f)
        if src is None:
            continue
        mine = users[comp]
        lines = src.splitlines()
        here: set[str] = set()  # services this file itself shows (an address or an import)
        hosts_at: list[tuple[int, str, str]] = []
        for i, line in enumerate(lines, 1):
            for url in re.finditer(r"https?://[^\s'\"`)]+", line):
                if SCOPE_URL.match(url.group(0)):
                    continue  # an OAuth scope names a permission, not an address
                m = lenses.HOST_RE.match(url.group(0))
                if m and (o := _owner(m.group(1).lower(), catalogue)) in mine:
                    here.add(o)
                    hosts_at.append((i, m.group(1).lower(), o))
        pk = lenses.imported_packages(src, PurePosixPath(f).suffix) if PurePosixPath(f).suffix in lenses.CODE_EXT else set()
        for name in mine:
            if any(lenses._pkg_match(p, cat.get(name, {}).get("packages", [])) for p in pk):
                here.add(name)
        for i, host, svc in hosts_at:
            add(svc, "endpoints", host, f"{f}:{i}", comp)
        for i, line in enumerate(lines, 1):
            for rx in lenses.ENV_RES:
                for n in rx.findall(line):
                    if not (redact.secret_name(n) or CRED_WORD.search(n)):
                        continue
                    parts = set(n.lower().split("_"))
                    for svc in mine:
                        s = cat.get(svc, {})
                        if any(n.startswith(p) for p in s.get("env", [])) or parts & _tokens(s) or (svc in here and len(here) == 1):
                            add(svc, "keys", n, f"{f}:{i}", comp)
            for sc in SCOPE_URL.findall(line) + [x for x in SCOPE_LIT.findall(line) if not x.startswith("http")]:
                tied = [svc for svc in mine if any(t in sc.lower() for t in _tokens(cat.get(svc, {"name": svc})))]
                for svc in tied or ([next(iter(here))] if len(here) == 1 else []):
                    add(svc, "scopes", sc, f"{f}:{i}", comp)
            for rg in REGION.findall(line):
                if "region" in line.lower() or any(rg in h for _, h, _ in hosts_at):
                    for svc in sorted(here) or []:
                        add(svc, "regions", rg, f"{f}:{i}", comp)
    return out


# ---------------------------------------------------------------- the picture of one environment

PROD = ("prod", "production", "live", "main")
FRAME = {"environment": 'style="dashed,rounded"; penwidth=1.4', "cluster": 'style="rounded"; penwidth=1.2',
         "host": 'style="solid"; penwidth=1.2', "container": 'style="rounded"; penwidth=1',
         "function": 'style="rounded"; penwidth=1', "store": 'style="rounded"; penwidth=1'}
LEAF = {"store": "cylinder", "function": "component"}
VERB = {"cloud": "calls"}  # on the map "runs on" a cloud reads fine; here it would say the Component is hosted there


def _label(name: str, kind: str) -> str:
    return f'<<b>{lenses._h(lenses._cut(name, 34))}</b> <font point-size="9" color="#8a8a8a">{kind}</font>>'


def _svc_lines(name: str, f: dict) -> list[tuple[str, str]]:
    """(text, cite) lines a closed box shows."""
    out = [(f"endpoint {x['value']}", x["cite"]) for x in f.get("endpoints", [])[:2]]
    out += [(f"region {x['value']}", x["cite"]) for x in f.get("regions", [])[:1]]
    out += [(f"signs in with {x['value']} (name only)", x["cite"]) for x in f.get("keys", [])[:2]]
    out += [(f"OAuth scope {x['value'].replace('https://www.googleapis.com/auth/', '…/auth/')}", x["cite"])
            for x in f.get("scopes", [])[:2]]
    return out


def scene(m: dict, dep: dict, env: str) -> tuple[list[dict], dict[str, list[str]], dict[str, list[str]]]:
    """(the Nodes in this environment, in table order; children by parent; Components by Node). `env` "" is the
    Nodes that sit in no environment."""
    live = [n for n in dep["nodes"] if not n.get("stale")]
    here = [n for n in live if (n.get("env") or "") == env and (env or n["is"] != "environment")]
    names = {n["name"] for n in here}
    kids: dict[str, list[str]] = {}
    for n in here:
        if n.get("inside") in names and n["inside"] != n["name"]:
            kids.setdefault(n["inside"], []).append(n["name"])
    comps = {c["name"] for c in m["components"]}
    by = {n["name"]: n for n in here}

    def above(name: str) -> set[str]:
        out, cur = set(), by.get(by[name].get("inside", ""))
        while cur and cur["name"] not in out:
            out.add(cur["name"])
            cur = by.get(cur.get("inside", ""))
        return out

    where: dict[str, list[str]] = {}
    for r in dep["runs_on"]:
        if not r.get("stale") and r["node"] in names and r["component"] in comps and r["node"] not in where.get(r["component"], []):
            where.setdefault(r["component"], []).append(r["node"])
    on: dict[str, list[str]] = {}
    for c, ns in where.items():
        outer = set().union(*(above(n) for n in ns))
        for n in ns:
            if n not in outer:  # a Component on a cluster and on a pod inside it is drawn once, in the pod
                on.setdefault(n, []).append(c)
    on = {n: sorted(on[n], key=list(where).index) for n in sorted(on, key=lambda n: [x["name"] for x in here].index(n))}
    return here, kids, on


def dot(m: dict, dep: dict, services: list[dict], facts: dict[str, dict], env: str) -> tuple[str, dict]:
    """The DOT for one environment's picture, and what each drawn id stands for (for clicks)."""
    here, kids, on = scene(m, dep, env)
    by = {n["name"]: n for n in here}
    types = {c["name"]: (c.get("type") or "code") for c in m["components"]}
    q, h = lenses._q, lenses._h
    ids: dict[str, dict] = {}
    nid: dict[str, str] = {}  # Node name → the drawn id an arrow can attach to
    out = ["digraph deploy {",
           '  graph [rankdir=LR, compound=true, nodesep=0.35, ranksep=0.9, bgcolor="transparent", fontname="Helvetica", pad=0.2, fontsize=11];',
           '  node [shape=box, style="rounded,filled", fillcolor="white", fontname="Helvetica", fontsize=11, margin="0.16,0.07"];',
           '  edge [fontname="Helvetica", fontsize=9, arrowsize=0.7];']
    count = {"d": 0, "p": 0}
    inst: dict[str, list[str]] = {}  # Component → its drawn instances
    depth_of: dict[str, int] = {}

    def draw(name: str, depth: int) -> None:
        n, pad = by[name], "  " * depth
        count["d"] += 1
        k = f"d{count['d']}"
        ids[f"d-{count['d']}"] = {"node": name}
        cls = f"dnode is-{n['is']}"
        tip = f"{name} ({n['is']}): {n.get('evidence') or 'your row'}"
        if not kids.get(name) and not on.get(name):
            out.append(f'{pad}{k} [id={q("d-" + str(count["d"]))}, class={q(cls + " leaf")}, shape={LEAF.get(n["is"], "box3d")}, '
                       f'style="filled", label={_label(name, n["is"])}, tooltip={q(tip)}];')
            nid[name] = k
            return
        out.append(f'{pad}subgraph cluster_{k} {{ id={q("d-" + str(count["d"]))}; class={q(cls)}; label={_label(name, n["is"])}; '
                   f'tooltip={q(tip)}; labeljust=l; {FRAME.get(n["is"], FRAME["host"])}; color="#8a8a8a"; margin=12;')
        for c in on.get(name, []):
            count["p"] += 1
            p = f"p{count['p']}"
            ids[f"p-{count['p']}"] = {"comp": c, "node": name}
            inst.setdefault(c, []).append(p)
            depth_of[p] = depth
            typ = types.get(c, "code") if types.get(c, "code") in lenses.DOT_SHAPE else "code"
            style = ("rounded," if typ == "code" else "") + "filled"
            out.append(f'{pad}  {p} [id={q("p-" + str(count["p"]))}, class={q("inst comp type-" + typ)}, shape={lenses.DOT_SHAPE[typ]}, '
                       f'style="{style}", label=<<b>{h(lenses._cut(c, 30))}</b><br/><font point-size="8" color="#8a8a8a">{typ}</font>>, '
                       f'tooltip={q(c + " runs on " + name)}];')
            nid.setdefault(name, p)
        for child in kids.get(name, []):
            draw(child, depth + 1)
            nid.setdefault(name, nid.get(child, ""))
        out.append(f"{pad}}}")

    for n in here:
        if not n.get("inside") or n["inside"] not in by:
            draw(n["name"], 1)
    # Outside services: closed boxes at the right edge, in no environment frame
    sids: dict[str, str] = {}
    shown = [s for s in services if s["status"] == "found" and any(u["component"] in inst for u in s["uses"])]
    for i, s in enumerate(shown, 1):
        sids[s["name"]] = f"s{i}"
        ids[f"s-{i}"] = {"service": s["name"]}
        f = {k: [x for x in v if x.get("component") in inst] for k, v in facts.get(s["name"], {}).items()}
        lines = _svc_lines(s["name"], f)  # only what the Components drawn here cite
        body = "".join(f'<br/><font point-size="9">{h(lenses._cut(t, 60))}</font>' for t, _ in lines)
        none = "" if lines else '<br/><font point-size="9" color="#8a8a8a">no address or sign-in cited</font>'
        tip = "; ".join(f"{t}: {c}" for t, c in lines) or f"{s['name']}: the repo cites no address, region or sign-in"
        out.append(f'  s{i} [id={q("s-" + str(i))}, class={q("svc kind-" + s["kind"])}, shape=box, style="filled", peripheries=2, '
                   f'label=<<b>{h(lenses._cut(s["name"], 30))}</b> <font point-size="9" color="#8a8a8a">Outside service</font>{body}{none}>, '
                   f'tooltip={q(tip)}];')
    if sids:
        out.append("  { rank=sink; " + " ".join(sids.values()) + "; }")
    # arrows go from the caller, with the information in the label (ADR-0020 Stage A)
    # one arrow per pair, from the instance on the innermost Node, so a Component on two Nodes doesn't double them
    first = {c: max(ps, key=lambda p: depth_of[p]) for c, ps in inst.items()}
    for e in m["edges"]:
        a, b = first.get(e["from"]), first.get(e["to"])
        if a and b and a != b:
            out.append(f'  {a} -> {b} [class="uses map", label={q(lenses._cut(e.get("label") or "", 30))}, '
                       f'tooltip={q(e["from"] + " → " + e["to"] + " (the Weave map)")}];')
    for s in shown:
        for u in s["uses"]:
            if (a := first.get(u["component"])):
                tip = "; ".join(x["what"] for x in u.get("evidence", [])[:3]) or f"{u['component']} uses {s['name']}"
                out.append(f'  {a} -> {sids[s["name"]]} [class="uses svcedge", label={q(VERB.get(s["kind"]) or lenses.SVC_VERB.get(s["kind"], "uses"))}, '
                           f'tooltip={q(tip)}];')
    for n in here:
        for d in n.get("depends_on") or []:
            if d in by and nid.get(n["name"]) and nid.get(d) and nid[n["name"]] != nid[d]:
                attrs = [f'class="dependson"', 'style=dashed', 'label="waits for"',
                         f'tooltip={q(n["name"] + " depends_on " + d + ": " + (n.get("evidence") or ""))}']
                if kids.get(n["name"]) or on.get(n["name"]):
                    attrs.append(f"ltail=cluster_{nid_cluster(ids, n['name'])}")
                if kids.get(d) or on.get(d):
                    attrs.append(f"lhead=cluster_{nid_cluster(ids, d)}")
                out.append(f'  {nid[n["name"]]} -> {nid[d]} [{", ".join(attrs)}];')
    out.append("}")
    return "\n".join(out), ids


def nid_cluster(ids: dict, name: str) -> str:
    return next(k.replace("-", "") for k, v in ids.items() if k.startswith("d-") and v.get("node") == name)


def build(m: dict, dep: dict | None, services: list[dict], facts: dict[str, dict]) -> dict | None:
    """Every environment's picture, or None when the Deployment table has no live row."""
    if not dep or not any(not n.get("stale") for n in dep["nodes"]):
        return None
    envs = [e for e in dep["envs"]]
    loose = [n for n in dep["nodes"] if not n.get("stale") and not n.get("env") and n["is"] != "environment"]
    order = envs + ([""] if loose or not envs else [])
    pics, listed = {}, []
    for e in order:
        d, ids = dot(m, dep, services, facts, e)
        here, _, on = scene(m, dep, e)
        pics[e] = {"dot": d, "ids": ids}
        listed.append({"env": e, "nodes": len(here), "components": len({c for cs in on.values() for c in cs})})
    default = next((e for e in envs if e in PROD), envs[0] if envs else "")
    return {"envs": listed, "default": default, "pictures": pics, "facts": facts}
