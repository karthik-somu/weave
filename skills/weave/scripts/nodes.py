"""nodes: where Components run (ADR-0020 Stage B, v0.17).

Two tables in weave-map.md say it:

    ## Deployment
    | Node | Is | Inside | Defined by | Evidence |
    ## Runs on
    | Component | Node | Evidence |

A Node is something running (an environment, cluster, host, container, function or store), never a Component. An
infra Component *defines* Nodes and a Component *runs on* them, so one Component can run in several places.

Who wrote a row is in its Evidence cell:
- `read: …` rows are loom's own, read for free from Dockerfiles, compose files, CI deploy jobs and environment
  variable names. `mend` and `draft` re-read them: new facts are added, rows whose facts are gone are dropped.
- `cited: \\`file:LINE\\` (\\`literal\\`)` rows were proposed by the opt-in model pass over Terraform, Helm and
  Kubernetes files and kept only because the literal is on the cited line. They are re-checked for free and marked
  `stale: cited: …` when the line no longer shows them.
- Anything else is the user's row. loom never changes it; `draft` warns when it names a Component or Node that is gone.

Everything here is stdlib and deterministic: no YAML or HCL parser, only line-by-line reading of the simple parts.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath

import textio as T

KINDS = ("environment", "cluster", "host", "container", "function", "store")
DEPLOY = "Deployment"
RUNS = "Runs on"
DEPLOY_HEADER = "| Node | Is | Inside | Defined by | Evidence |"
RUNS_HEADER = "| Component | Node | Evidence |"
NOTE = ("<!-- Rows whose Evidence starts `read:` are read by loom from Dockerfiles, compose files, CI deploy jobs and "
        "environment variable names, and kept fresh by `weave refresh`; `cited:` rows come from the opt-in model pass "
        "(`weave map draw --nodes`) and are checked against their lines. Any other row is yours: loom never changes it. -->")
MAX_BYTES = 200_000
SCAN_FILES = 6000

CITE = re.compile(r"`?([\w./@+-]*[\w-]):(\d+)`?")
LIT = re.compile(r"\(`([^`]+)`\)")


# ---------------------------------------------------------------- reading a file

def _lines(root: Path, f: str) -> list[str] | None:
    p = root / f
    try:
        if p.stat().st_size > MAX_BYTES:
            return None
        return T.read(p, "ignore").splitlines()
    except OSError:
        return None


def _cell(s: str) -> str:
    return (s or "").strip().strip("`*").strip()


# ---------------------------------------------------------------- the tables

def origin(evidence: str) -> tuple[str, bool]:
    """(who wrote the row, stale): read (loom, free), cited (a checked model row) or user."""
    s = (evidence or "").strip()
    low = s.lower()
    stale = low.startswith("stale:")
    if stale:
        low = low[6:].strip()
    if low.startswith("read:"):
        return "read", False
    if low.startswith("cited:"):
        return "cited", stale
    return "user", False


def parse_tables(text: str, table) -> tuple[list[dict], list[dict], bool]:
    """(Deployment rows, Runs on rows, whether the map has the tables). `table` is draft.table."""
    has = bool(re.search(rf"^##\s+({DEPLOY}|{RUNS})\s*$", text, re.M | re.I))
    nodes, runs = [], []
    for r in table(text, DEPLOY):
        r = r + [""] * (5 - len(r))
        name = _cell(r[0])
        if not name or name.startswith("<"):
            continue
        who, stale = origin(r[4])
        nodes.append({"name": name, "is": _cell(r[1]).lower(), "inside": _cell(r[2]), "defined_by": _cell(r[3]),
                      "evidence": r[4].strip(), "origin": who, "stale": stale})
    for r in table(text, RUNS):
        r = r + [""] * (3 - len(r))
        comp, node = _cell(r[0]), _cell(r[1])
        if not comp or comp.startswith("<") or not node:
            continue
        who, stale = origin(r[2])
        runs.append({"component": comp, "node": node, "evidence": r[2].strip(), "origin": who, "stale": stale})
    return nodes, runs, has


def _row(cells: list[str]) -> str:
    return "| " + " | ".join(str(c or "").replace("|", "/").replace("\n", " ") for c in cells) + " |"


def render(nodes: list[dict], runs: list[dict]) -> str:
    """Both tables, as one block of markdown."""
    out = [f"## {DEPLOY}", "", NOTE, "", DEPLOY_HEADER, "|---|---|---|---|---|"]
    out += [_row([n["name"], n["is"], n.get("inside", ""), n.get("defined_by", ""), n.get("evidence", "")]) for n in nodes]
    out += ["", f"## {RUNS}", "", RUNS_HEADER, "|---|---|---|"]
    out += [_row([r["component"], r["node"], r.get("evidence", "")]) for r in runs]
    return "\n".join(out) + "\n"


def replace(text: str, nodes: list[dict], runs: list[dict]) -> str:
    """Write both tables into the map: in place when they are there, otherwise after the Edges table."""
    block = render(nodes, runs)
    lines = text.split("\n")
    heads = [i for i, l in enumerate(lines) if re.match(rf"^##\s+({DEPLOY}|{RUNS})\s*$", l, re.I)]
    if heads:
        start = heads[0]
        end = heads[-1] + 1
        while end < len(lines) and not lines[end].startswith("## "):
            end += 1
        return "\n".join(lines[:start] + block.rstrip("\n").split("\n") + [""] + lines[end:])
    stops = [i for i, l in enumerate(lines) if l.strip() in ("## Diagram", "## Context index")]
    at = stops[0] if stops else len(lines)
    return "\n".join(lines[:at] + block.rstrip("\n").split("\n") + [""] + lines[at:])


def template_tables() -> str:
    return render([], [])


# ---------------------------------------------------------------- environments

ENV_ALIAS = {"production": "prod", "prd": "prod", "stage": "staging", "stg": "staging", "development": "dev",
             "develop": "dev", "uat": "uat", "qa": "qa"}
USUAL_ENVS = {"prod", "staging", "dev", "qa", "uat", "test", "preview", "sandbox", "demo", "canary", "beta", "integration"}
NOT_ENV = {"override", "base", "common", "shared", "local", "example", "examples", "sample", "template", "dist",
           "defaults", "default", "test", "tests", "ci", "bak", "keep", "vault", "auto", "terraform", "yml", "yaml",
           "json", "secret", "secrets", "tpl", "orig", "old", "new"}
COMPOSE_RE = re.compile(r"^(?:docker-)?compose(?:[.-]([\w-]+))?\.ya?ml$", re.I)
ENVFILE_RE = re.compile(r"^\.env\.([\w-]+)")
TFVARS_RE = re.compile(r"^([\w-]+?)(?:\.auto)?\.tfvars(?:\.json)?$", re.I)
TF_WORKSPACE_RE = re.compile(r"terraform\s+workspace\s+(?:select|new)\s+(?:-or-create\s+)?(?:-\S+\s+)*([A-Za-z][\w-]*)")
TF_WS_EQ_RE = re.compile(r"terraform\.workspace\s*==\s*\"([A-Za-z][\w-]*)\"")


def env_name(word: str) -> str | None:
    """The environment a word names, or None. `production` and `prod` are one environment."""
    w = (word or "").strip().strip("'\"").lower()
    if not w or "$" in w or "{" in w or w in NOT_ENV or not re.fullmatch(r"[a-z][a-z0-9_-]{1,30}", w):
        return None
    return ENV_ALIAS.get(w, w)


def compose_env(path: str) -> str | None:
    m = COMPOSE_RE.match(PurePosixPath(path).name)
    return env_name(m.group(1)) if m and m.group(1) else None


# ---------------------------------------------------------------- compose files, line by line

def _strip(line: str) -> str:
    if "#" in line and not re.search(r"""['"][^'"]*#""", line):
        line = re.sub(r"(^|\s)#.*$", "", line)
    return line.rstrip()


def _ind(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _val(s: str) -> str:
    return s.strip().strip("'\"").strip()


def _flow(s: str) -> list[str]:
    s = s.strip()
    if s.startswith("[") and s.endswith("]"):
        return [_val(x) for x in s[1:-1].split(",") if _val(x)]
    return [_val(s)] if _val(s) else []


def compose_services(lines: list[str]) -> dict[str, dict]:
    """The simple parts of a compose file: each service's line, build context and Dockerfile, image, ports,
    depends_on and environment variable names. Anything fancier (anchors, merges, profiles) is skipped."""
    out: dict[str, dict] = {}
    start = next((k for k, l in enumerate(lines) if re.match(r"^services:\s*$", _strip(l))), None)
    if start is None:
        return out
    svc_ind = key_ind = sub_ind = None
    cur: dict | None = None
    key = None
    for k in range(start + 1, len(lines)):
        raw = _strip(lines[k])
        if not raw.strip():
            continue
        ind, s, ln = _ind(raw), raw.strip(), k + 1
        if ind == 0:
            break
        svc_ind = ind if svc_ind is None else svc_ind
        if ind <= svc_ind:  # a service
            m = re.match(r"^([\w.-]+):\s*(\{\s*\})?$", s)
            cur = out.setdefault(m.group(1), {"line": ln, "build": None, "build_line": None, "dockerfile": None,
                                              "image": None, "image_line": None, "ports": [], "depends_on": [],
                                              "env": []}) if m else None
            key = key_ind = None
            continue
        if cur is None:
            continue
        key_ind = ind if key_ind is None else key_ind
        if ind <= key_ind:  # one of the service's keys
            m = re.match(r"^([\w.-]+):\s*(.*)$", s)
            key, sub_ind = (m.group(1), None) if m else (None, None)
            rest = m.group(2).strip() if m else ""
            if key == "build" and rest:
                cur["build"], cur["build_line"] = _val(rest), ln
            elif key == "image" and rest:
                cur["image"], cur["image_line"] = _val(rest), ln
            elif key == "ports" and rest:
                cur["ports"] += _flow(rest)
            elif key == "depends_on" and rest:
                cur["depends_on"] += _flow(rest)
            elif key == "environment" and rest.startswith("["):
                cur["env"] += [x.split("=")[0] for x in _flow(rest)]
            continue
        if key is None:
            continue
        sub_ind = ind if sub_ind is None else sub_ind
        if ind != sub_ind:  # nested deeper: a depends_on condition, a long-form port's other fields
            continue
        item = re.match(r"^-\s*(.*)$", s)
        v = _val(item.group(1)) if item else s
        if key == "build":
            m = re.match(r"^(context|dockerfile):\s*(.+)$", s)
            if m and m.group(1) == "context":
                cur["build"], cur["build_line"] = _val(m.group(2)), ln
            elif m:
                cur["dockerfile"] = _val(m.group(2))
        elif key == "ports":
            m = re.match(r"^(?:target|published):\s*(\S+)", v)
            cur["ports"].append(_val(m.group(1)) if m else v)
        elif key == "depends_on":
            cur["depends_on"].append(v if item else re.sub(r":.*$", "", s))
        elif key == "environment":
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)", v)
            if m:
                cur["env"].append(m.group(1))
    return out


# ---------------------------------------------------------------- what Compose can't separate (v0.20, ADR-0025)

PORT_VAR = re.compile(r"\$\{WEAVE_PORT_(\d+)(?::?-[^}]*)?\}")   # "${WEAVE_PORT_5432:-5432}:5432" opts a port in
_INTERP = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _resolve(s: str) -> str | None:
    """A compose value with ${VAR:-default} replaced by its default; None when a variable has no default."""
    bad = False

    def rep(m: re.Match) -> str:
        nonlocal bad
        if m.group(2) is not None:
            return m.group(2)
        bad = True
        return ""
    out = _INTERP.sub(rep, s)
    return None if bad else out


def host_ports(spec: str) -> list[int]:
    """Host ports a short-form `ports` entry publishes: 8080:80 → [8080]; 127.0.0.1:8080-8081:80-81 → [8080, 8081];
    a bare container port (80) publishes a random host port, so none. Unknown variables count as none."""
    v = _resolve(_val(spec).split("/")[0])
    if not v or ":" not in v:
        return []
    parts = v.rsplit(":", 2)
    host = parts[-2]
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", host.strip("[]"))
    if not m:
        return []
    lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
    return list(range(lo, min(hi, lo + 200) + 1))


def compose_facts(root: Path, files: list[str]) -> dict[str, dict]:
    """Per compose file (repo-relative path): the fixed host ports it publishes, the ones it opts in by writing
    them as ${WEAVE_PORT_<P>:-<P>} (`opted`),
    and what one Compose project per worktree can't separate: a fixed container_name, external volumes or
    networks, and bind mounts to paths outside the repo. Read line by line, like compose_services."""
    out: dict[str, dict] = {}
    for f in sorted(x for x in files if COMPOSE_RE.match(PurePosixPath(x).name)):
        lines = _lines(root, f)
        if lines is None:
            continue
        folder = PurePosixPath(f).parent
        ports: set[int] = set()
        opted: set[int] = set()

        def publish(spec: str, short: bool) -> None:
            host = spec.rsplit(":", 1)[0] if short and ":" in spec else spec
            m = PORT_VAR.search(host)
            if m:
                opted.add(int(m.group(1)))
            elif short:
                ports.update(host_ports(spec))
            elif (r := _resolve(_val(spec))) and r.isdigit():
                ports.add(int(r))
        warnings: list[str] = []
        services: list[str] = []
        section = None         # top-level key: services / volumes / networks
        svc = key = None
        svc_ind = key_ind = None
        top_name = None        # a named volume or network under the top-level table
        for n, raw0 in enumerate(lines, 1):
            raw = _strip(raw0)
            if not raw.strip():
                continue
            ind, s = _ind(raw), raw.strip()
            if ind == 0:
                m = re.match(r"^([\w.-]+):", s)
                section, svc, key, svc_ind, key_ind, top_name = (m.group(1) if m else None), None, None, None, None, None
                continue
            if section == "services":
                svc_ind = ind if svc_ind is None else svc_ind
                if ind <= svc_ind:
                    m = re.match(r"^([\w.-]+):", s)
                    svc, key, key_ind = (m.group(1) if m else None), None, None
                    if svc:
                        services.append(svc)
                    continue
                key_ind = ind if key_ind is None else key_ind
                if ind <= key_ind:
                    m = re.match(r"^([\w.-]+):\s*(.*)$", s)
                    key = m.group(1) if m else None
                    rest = m.group(2).strip() if m else ""
                    if key == "container_name" and rest:
                        warnings.append(f"{f}:{n}: service {svc} has a fixed container_name ({_val(rest)})")
                    elif key == "ports" and rest:
                        for p in _flow(rest):
                            publish(p, True)
                    elif key == "volumes" and rest:
                        for v in _flow(rest):
                            if (w := _outside(v, folder)):
                                warnings.append(f"{f}:{n}: service {svc} mounts {w}, outside the repo")
                    continue
                item = re.match(r"^-\s*(.*)$", s)
                v = _val(item.group(1)) if item else s
                if key == "ports":
                    m = re.match(r"^published:\s*(\S+)", v)
                    if m:
                        publish(m.group(1), False)
                    elif item and ":" in v and not re.match(r"^\w+:\s", v):
                        publish(v, True)
                elif key == "volumes":
                    m = re.match(r"^source:\s*(\S+)", v)
                    src = _val(m.group(1)) if m else (v if item and not re.match(r"^\w+:\s", v) else "")
                    if src and (w := _outside(src if m else v, folder, long_form=bool(m))):
                        warnings.append(f"{f}:{n}: service {svc} mounts {w}, outside the repo")
            elif section in ("volumes", "networks"):
                m = re.match(r"^([\w.-]+):\s*(.*)$", s)
                if m and (top_name is None or ind <= top_name[1]):
                    top_name = (m.group(1), ind)
                    if m.group(2).strip().startswith("{") and re.search(r"external:\s*true", m.group(2)):
                        warnings.append(f"{f}:{n}: {section[:-1]} {m.group(1)} is external: true")
                    continue
                if top_name and re.match(r"^external:\s*(true|yes)\b", s):
                    warnings.append(f"{f}:{n}: {section[:-1]} {top_name[0]} is external: true")
        out[f] = {"dir": "" if str(folder) == "." else str(folder), "ports": sorted(ports), "opted": sorted(opted),
                  "warnings": warnings, "services": services}
    return out


def _outside(spec: str, folder: PurePosixPath, long_form: bool = False) -> str | None:
    """The host path of a bind mount that leaves the repo, else None (named volumes and repo paths are fine)."""
    src = _resolve(spec if long_form else spec.split(":")[0]) or ""
    if not src or not (src.startswith(("/", "~", ".")) or "/" in src):
        return None   # a named volume
    if src.startswith(("/", "~")):
        return src
    depth = len([p for p in folder.parts if p != "."])
    up = 0
    for part in PurePosixPath(src).parts:
        if part == "..":
            up += 1
            if up > depth:
                return src
        elif part != ".":
            depth += 1
    return None


# ---------------------------------------------------------------- Dockerfiles

DOCKERFILE_RE = re.compile(r"(^|/)(Dockerfile(\.[\w.-]+)?|[\w.-]+\.dockerfile)$", re.I)
STORE_IMAGE = re.compile(
    r"(^|/)(postgres|postgis|mysql|mariadb|mongo|mongodb|redis|valkey|keydb|memcached|elasticsearch|opensearch|"
    r"minio|clickhouse|cassandra|scylla|neo4j|couchdb|couchbase|influxdb|timescaledb|cockroach|etcd|qdrant|"
    r"weaviate|chroma|milvus|meilisearch|typesense|dynamodb-local|mssql|azure-sql-edge|questdb|surrealdb)"
    r"([:@/-]|$)", re.I)


def dockerfile_facts(lines: list[str]) -> dict:
    """FROM (the last stage's image and its line) and the COPY or ADD sources taken from the build context."""
    froms, copies = [], []
    for i, l in enumerate(lines, 1):
        s = l.strip()
        m = re.match(r"^FROM\s+(?:--\S+\s+)*(\S+)", s, re.I)
        if m:
            froms.append((m.group(1), i))
            continue
        m = re.match(r"^(COPY|ADD)\s+(.*)$", s, re.I)
        if m:
            rest = m.group(2)
            if "--from" in rest:
                continue
            if rest.strip().startswith("["):
                parts = [_val(x) for x in rest.strip()[1:-1].split(",")]
            else:
                parts = [p for p in rest.split() if not p.startswith("--")]
            for src in parts[:-1]:
                if not re.match(r"^[a-z]+://", src):
                    copies.append((src, i))
    image, line = (froms[-1] if froms else ("", 0))
    return {"image": image, "line": line, "copies": copies}


def dockerfile_node_name(path: str, repo: str) -> str:
    p = PurePosixPath(path)
    name = p.name
    m = re.match(r"^Dockerfile\.([\w-]+)$", name, re.I) or re.match(r"^([\w.-]+)\.dockerfile$", name, re.I)
    if m and not env_name(m.group(1)) and m.group(1).lower() not in NOT_ENV:
        return m.group(1)
    return p.parent.name if str(p.parent) not in ("", ".") else repo


def _join(base: str, rel: str) -> str:
    parts: list[str] = []
    for seg in (base.split("/") if base not in ("", ".") else []) + rel.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    return "/".join(parts)


# ---------------------------------------------------------------- CI deploy jobs

DEPLOY_CMDS = [
    (re.compile(r"\bgcloud\s+run\s+deploy\s+([A-Za-z][\w-]*)"), "container", "Cloud Run"),
    (re.compile(r"\bgcloud\s+functions\s+deploy\s+([A-Za-z][\w-]*)"), "function", "Cloud Functions"),
    (re.compile(r"\bgcloud\s+app\s+deploy\b"), "host", "App Engine"),
    (re.compile(r"\baws\s+lambda\s+update-function-code\b.*?--function-name[ =]([\w-]+)"), "function", "AWS Lambda"),
    (re.compile(r"\baws\s+ecs\s+update-service\b.*?--service[ =]([\w-]+)"), "container", "AWS ECS"),
    (re.compile(r"\bsam\s+deploy\b"), "function", "AWS SAM"),
    (re.compile(r"\b(?:serverless|sls)\s+deploy\b"), "function", "Serverless"),
    (re.compile(r"\bfly(?:ctl)?\s+deploy\b"), "host", "Fly.io"),
    (re.compile(r"\bvercel\b.*(?:--prod|\bdeploy\b)"), "function", "Vercel"),
    (re.compile(r"\bnetlify\s+deploy\b"), "function", "Netlify"),
    (re.compile(r"\bwrangler\s+(?:deploy|publish)\b"), "function", "Cloudflare Workers"),
    (re.compile(r"\brailway\s+up\b"), "host", "Railway"),
    (re.compile(r"\bheroku\s+container:release\b|\bgit\s+push\s+heroku\b"), "host", "Heroku"),
    (re.compile(r"\bfirebase\s+deploy\b"), "host", "Firebase"),
    (re.compile(r"\baz\s+webapp\s+(?:deploy|up)\b.*?--name[ =]([\w-]+)"), "host", "Azure App Service"),
    (re.compile(r"\baz\s+containerapp\s+(?:update|up)\b.*?--name[ =]([\w-]+)"), "container", "Azure Container Apps"),
    (re.compile(r"\bkubectl\s+(?:apply|set\s+image|rollout\s+restart)\b"), "cluster", "Kubernetes"),
    (re.compile(r"\bhelm\s+(?:upgrade|install)\b"), "cluster", "Kubernetes"),
]
DEPLOY_ACTIONS = [
    (re.compile(r"uses:\s*google-github-actions/deploy-cloudrun"), "container", "Cloud Run", r"service:\s*([\w-]+)"),
    (re.compile(r"uses:\s*aws-actions/amazon-ecs-deploy-task-definition"), "container", "AWS ECS", r"service:\s*([\w-]+)"),
    (re.compile(r"uses:\s*superfly/flyctl-actions"), "host", "Fly.io", None),
    (re.compile(r"uses:\s*azure/webapps-deploy"), "host", "Azure App Service", r"app-name:\s*([\w-]+)"),
    (re.compile(r"uses:\s*cloudflare/wrangler-action"), "function", "Cloudflare Workers", None),
    (re.compile(r"uses:\s*amondnet/vercel-action"), "function", "Vercel", None),
]
GITLAB_RESERVED = {"stages", "variables", "default", "include", "workflow", "image", "services", "before_script",
                   "after_script", "cache", "pages"}


def ci_jobs(path: str, lines: list[str]) -> list[dict]:
    """Jobs in a GitHub Actions workflow or a GitLab CI file: (name, line, environment and its line, deploy steps,
    working folders). Read line by line."""
    gitlab = PurePosixPath(path).name.lower() == ".gitlab-ci.yml"
    jobs: list[dict] = []
    if gitlab:
        heads = [(i, m.group(1)) for i, l in enumerate(lines)
                 if (m := re.match(r"^([.\w][\w .:/-]*):\s*$", _strip(l))) and m.group(1) not in GITLAB_RESERVED
                 and not m.group(1).startswith(".")]
    else:
        start = next((i for i, l in enumerate(lines) if re.match(r"^jobs:\s*$", _strip(l))), None)
        if start is None:
            return []
        ind = None
        heads = []
        for i in range(start + 1, len(lines)):
            s = _strip(lines[i])
            if not s.strip():
                continue
            if _ind(s) == 0:
                break
            ind = ind if ind is not None else _ind(s)
            m = re.match(r"^\s*([\w-]+):\s*$", s)
            if _ind(s) == ind and m:
                heads.append((i, m.group(1)))
    ends = [h[0] for h in heads[1:]] + [len(lines)]
    for (i, name), end in zip(heads, ends):
        job = {"name": name, "line": i + 1, "env": None, "env_line": None, "deploys": [], "dirs": []}
        body = lines[i + 1:end]
        for k, l in enumerate(body):
            n = i + 2 + k
            s = _strip(l).strip()
            m = re.match(r"^environment:\s*(\S.*)?$", s)
            if m and job["env"] is None:
                v = (m.group(1) or "").strip()
                if v.startswith("{"):
                    v = (re.search(r"name:\s*([^,}]+)", v) or [None, ""])[1]
                if not v:
                    nxt = next((x for x in body[k + 1:k + 4] if re.match(r"^\s*name:\s*\S", x)), "")
                    v = re.sub(r"^\s*name:\s*", "", _strip(nxt))
                e = env_name(_val(v))
                if e:
                    job["env"], job["env_line"] = e, n
                continue
            m = re.match(r"^(?:-\s*)?working-directory:\s*(\S+)", s)
            if m:
                job["dirs"].append((_val(m.group(1)), n))
            for m in re.finditer(r"(?:^|&&|;|\brun:\s*)\s*cd\s+([\w./-]+)", s):
                job["dirs"].append((_val(m.group(1)), n))
            for rx, kind, label in DEPLOY_CMDS:
                m = rx.search(s)
                if m:
                    job["deploys"].append({"name": (m.group(1) if m.groups() and m.group(1) else label), "is": kind,
                                           "label": label, "line": n})
                    break
            else:
                for rx, kind, label, key in DEPLOY_ACTIONS:
                    if rx.search(s):
                        target = None
                        if key:
                            for x in body[k + 1:k + 10]:
                                mm = re.search(key, x)
                                if mm and "$" not in mm.group(1):
                                    target = mm.group(1)
                                    break
                        job["deploys"].append({"name": target or label, "is": kind, "label": label, "line": n})
                        break
        jobs.append(job)
    return jobs


def ci_base(path: str) -> str:
    """The top of the repo a CI file belongs to (a child repo's folder in a hub)."""
    p = PurePosixPath(path)
    top = p.parent.parent.parent if ".github" in p.parts else p.parent
    return "" if str(top) == "." else str(top)


def is_ci(path: str) -> bool:
    return bool(re.search(r"(^|/)\.github/workflows/[^/]+\.ya?ml$", path) or PurePosixPath(path).name.lower() == ".gitlab-ci.yml")


# ---------------------------------------------------------------- platform variables read by code

PLATFORM_VARS = {
    "AWS_LAMBDA_FUNCTION_NAME": ("AWS Lambda", "function"), "LAMBDA_TASK_ROOT": ("AWS Lambda", "function"),
    "ECS_CONTAINER_METADATA_URI": ("AWS ECS", "container"), "ECS_CONTAINER_METADATA_URI_V4": ("AWS ECS", "container"),
    "K_SERVICE": ("Cloud Run", "container"), "FUNCTION_TARGET": ("Cloud Functions", "function"),
    "GAE_SERVICE": ("App Engine", "host"), "VERCEL_ENV": ("Vercel", "function"), "VERCEL_URL": ("Vercel", "function"),
    "NETLIFY": ("Netlify", "function"), "FLY_APP_NAME": ("Fly.io", "host"), "FLY_REGION": ("Fly.io", "host"),
    "RAILWAY_ENVIRONMENT": ("Railway", "host"), "RENDER_SERVICE_NAME": ("Render", "host"),
    "HEROKU_APP_NAME": ("Heroku", "host"), "DYNO": ("Heroku", "host"),
    "WEBSITE_SITE_NAME": ("Azure App Service", "host"), "KUBERNETES_SERVICE_HOST": ("Kubernetes", "cluster"),
}
ENV_READ = re.compile(r"getenv|environ|process\.env|import\.meta\.env|ENV\[|ENV\.fetch|env::var|Getenv|LookupEnv|"
                      r"GetEnvironmentVariable|System\.getenv|Deno\.env|os\.Getenv|\$_ENV|\$_SERVER")
PLATFORM_RE = re.compile(r"\b(" + "|".join(sorted(PLATFORM_VARS, key=len, reverse=True)) + r")\b")


# ---------------------------------------------------------------- the free reading

def _cite(f: str, n: int | None = None) -> str:
    return f"`{f}:{n}`" if n else f"`{f}`"


def scan(root: Path, files: list[str], comps: list[dict], owned: dict[str, list[str]], source_ext: set[str],
         repo: str | None = None) -> dict:
    """Every Node and Runs on row loom can read for free, each with `read:` evidence, plus what the Lens and the
    Deployment picture use (ports, depends_on) and the environments found. Deterministic: same files, same rows."""
    repo = repo or root.name
    comp_of = {f: c for c, fs in owned.items() for f in fs}
    types = {c["name"]: c.get("type", "code") for c in comps}
    fileset = set(files)
    nodes: dict[str, dict] = {}
    runs: dict[tuple[str, str], dict] = {}
    extra: dict[str, dict] = {}
    envs: dict[str, list[str]] = {}

    def env_seen(e: str | None, ev: str) -> str | None:
        if e:
            envs.setdefault(e, [])
            if ev not in envs[e]:
                envs[e].append(ev)
        return e

    def add_node(name: str, kind: str, inside: str, defined_in: str | None, ev: str) -> str:
        cur = nodes.get(name)
        if cur:
            if ev not in cur["_ev"]:
                cur["_ev"].append(ev)
            return name
        nodes[name] = {"name": name, "is": kind, "inside": inside or "",
                       "defined_by": comp_of.get(defined_in, "") if defined_in else "", "_ev": [ev]}
        return name

    def add_run(comp: str, node: str, ev: str) -> None:
        k = (comp, node)
        if k not in runs:
            runs[k] = {"component": comp, "node": node, "_ev": [ev]}
        elif ev not in runs[k]["_ev"] and len(runs[k]["_ev"]) < 2:
            runs[k]["_ev"].append(ev)

    def code_under(folder: str) -> list[str]:
        """Code Components with source files under a folder (the whole repo for `.`), most files first."""
        pre = "" if folder in ("", ".") else folder.rstrip("/") + "/"
        count: dict[str, int] = {}
        for f in files:
            if (f.startswith(pre) or f == folder) and PurePosixPath(f).suffix in source_ext and (c := comp_of.get(f)) \
                    and types.get(c, "code") == "code":
                count[c] = count.get(c, 0) + 1
        return sorted(count, key=lambda c: (-count[c], c))

    def runs_from_build(context: str, dockerfile: str | None) -> list[tuple[str, str]]:
        """(Component, evidence) for what a build copies in: the code Components under each COPY source."""
        df = _join(context, dockerfile) if dockerfile else _join(context, "Dockerfile")
        lines = _lines(root, df) if df in fileset else None
        if lines is None:
            return [(c, _cite(df) if df in fileset else "") for c in code_under(context)]
        out = []
        copies = dockerfile_facts(lines)["copies"]
        for src, n in copies:
            for c in code_under(_join(context, src.rstrip("*").rstrip("/") or ".")):
                if c not in [x for x, _ in out]:
                    out.append((c, _cite(df, n)))
        if not out and copies:  # it copies only what a build makes (a jar, dist/): that build is the context's code
            out = [(c, _cite(df, copies[0][1])) for c in code_under(context)]
        return out

    def built_store(context: str, dockerfile: str | None) -> bool:
        df = _join(context, dockerfile or "Dockerfile")
        lines = _lines(root, df) if df in fileset else None
        return bool(lines and STORE_IMAGE.search(dockerfile_facts(lines)["image"] or ""))

    # 1. environments from names the repo already uses
    for f in files:
        name = PurePosixPath(f).name
        if (e := compose_env(f)):
            env_seen(e, f)
        elif (m := ENVFILE_RE.match(name)):  # the name only: never read
            env_seen(env_name(m.group(1).split(".")[0]), f)
        elif (m := TFVARS_RE.match(name)):
            env_seen(env_name(m.group(1)), f)
    for f in files:
        if PurePosixPath(f).suffix in (".tf", ".sh", ".yml", ".yaml") or PurePosixPath(f).name in ("Makefile", "justfile"):
            if not (is_ci(f) or f.endswith(".tf") or PurePosixPath(f).suffix == ".sh"
                    or PurePosixPath(f).name in ("Makefile", "justfile")):
                continue
            for i, l in enumerate(_lines(root, f) or [], 1):
                for rx in (TF_WORKSPACE_RE, TF_WS_EQ_RE):
                    for m in rx.finditer(l):
                        env_seen(env_name(m.group(1)), f"{f}:{i}")
    ci = {f: ci_jobs(f, _lines(root, f) or []) for f in files if is_ci(f)}
    for f, jobs in ci.items():  # a job's environment counts when the job deploys, or the name is a usual one
        for j in jobs:
            if j["env"] and (j["deploys"] or j["env"] in USUAL_ENVS):
                env_seen(j["env"], f"{f}:{j['env_line']}")

    # 2. compose services: containers and stores, Inside the file's environment
    compose = sorted((f for f in files if COMPOSE_RE.match(PurePosixPath(f).name)), key=lambda f: (compose_env(f) is not None, f))
    base_build: dict[str, tuple[str, str | None, str]] = {}  # service → (context, dockerfile, evidence)
    built_by_compose: set[str] = set()
    base_stores: set[str] = set()
    for f in compose:
        lines = _lines(root, f)
        if not lines:
            continue
        env = compose_env(f)
        folder = str(PurePosixPath(f).parent) if str(PurePosixPath(f).parent) != "." else ""
        for svc, s in compose_services(lines).items():
            name = f"{env}/{svc}" if env else svc
            if not env and name in nodes and nodes[name]["_ev"] and not nodes[name]["_ev"][0].startswith(f"read: `{f}:"):
                name = f"{svc} ({PurePosixPath(folder).name or repo})"
            ctx = _join(folder, s["build"]) if s["build"] else ""
            store = bool(s["image"] and STORE_IMAGE.search(s["image"])) or bool(s["build"] and built_store(ctx, s["dockerfile"])) \
                or bool(env and svc in base_stores)  # an override file keeps what the base file's service is
            if not env and store:
                base_stores.add(svc)
            add_node(name, "store" if store else "container", env or "", f, _cite(f, s["line"]))
            extra[name] = {"ports": s["ports"], "depends_on": [f"{env}/{d}" if env else d for d in s["depends_on"]],
                           "image": s["image"] or "", "env_vars": sorted(set(s["env"]))[:40]}
            if s["build"]:
                built_by_compose.add(_join(ctx, s["dockerfile"] or "Dockerfile"))
                if not env:
                    base_build[svc] = (ctx, s["dockerfile"], _cite(f, s["build_line"]))
                if store:  # a database built from its own Dockerfile runs no Component of ours
                    continue
                for c, ev in runs_from_build(ctx, s["dockerfile"]):
                    add_run(c, name, _cite(f, s["build_line"]) + (f", {ev}" if ev else ""))
            elif env and svc in base_build:  # an override file: the service is built as the base file says
                ctx, df, ev0 = base_build[svc]
                for c, ev in runs_from_build(ctx, df):
                    add_run(c, name, _cite(f, s["line"]) + f", {ev0}")

    # 3. Dockerfiles no compose file builds: one container (or store) each
    for f in files:
        if not DOCKERFILE_RE.search(f) or f in built_by_compose:
            continue
        lines = _lines(root, f)
        if not lines:
            continue
        facts = dockerfile_facts(lines)
        name = dockerfile_node_name(f, repo)
        if name in nodes:
            name = f"{name} (image)"
        store = bool(facts["image"] and STORE_IMAGE.search(facts["image"]))
        add_node(name, "store" if store else "container", "", f, _cite(f, facts["line"] or 1))
        extra.setdefault(name, {"ports": [], "depends_on": [], "image": facts["image"], "env_vars": []})
        ctx = str(PurePosixPath(f).parent) if str(PurePosixPath(f).parent) != "." else ""
        for c, ev in ([] if store else runs_from_build(ctx, PurePosixPath(f).name)):
            add_run(c, name, ev)

    # 4. CI deploy jobs: what they deploy to, Inside the job's environment
    platform_nodes: dict[str, list[str]] = {}
    for f, jobs in ci.items():
        for j in jobs:
            for d in j["deploys"]:
                name = f"{j['env']}/{d['name']}" if j["env"] else d["name"]
                add_node(name, d["is"], j["env"] or "", f, _cite(f, d["line"]))
                if d["label"]:
                    platform_nodes.setdefault(d["label"], []).append(name)
                for folder, n in j["dirs"]:  # a job's folders are relative to its repo's top
                    for c in code_under(_join(ci_base(f), folder)):
                        add_run(c, name, _cite(f, n))

    # 5. environment variable names a platform sets, read by code (a test only pretends to run there)
    import unravel  # here, not at the top: unravel imports draft, which imports this module
    scanned = 0
    for f in files:
        c = comp_of.get(f)
        if not c or PurePosixPath(f).suffix not in source_ext or unravel.is_test(f) or scanned >= SCAN_FILES:
            continue
        scanned += 1
        lines = _lines(root, f)
        for i, l in enumerate(lines or [], 1):
            m = PLATFORM_RE.search(l)
            if not m or not ENV_READ.search(l):
                continue
            label, kind = PLATFORM_VARS[m.group(1)]
            for name in platform_nodes.get(label) or [add_node(label, kind, "", None, _cite(f, i))]:
                add_run(c, name, _cite(f, i))
            break

    # environments are Nodes too; a Node that names a missing environment loses it
    env_rows = []
    for e, evs in sorted(envs.items()):
        first = evs[0]
        ff = first.rsplit(":", 1)[0] if re.search(r":\d+$", first) else first
        n = int(first.rsplit(":", 1)[1]) if re.search(r":\d+$", first) else None
        env_rows.append({"name": e, "is": "environment", "inside": "", "defined_by": comp_of.get(ff, ""),
                         "evidence": "read: " + ", ".join(_cite(*(_split(x))) for x in evs[:3])
                         + (f" +{len(evs) - 3}" if len(evs) > 3 else "")})
    rows = [r for r in env_rows if r["name"] not in nodes]
    for n in nodes.values():
        rows.append({"name": n["name"], "is": n["is"], "inside": n["inside"], "defined_by": n["defined_by"],
                     "evidence": "read: " + ", ".join(n["_ev"][:3])})
    run_rows = [{"component": r["component"], "node": r["node"], "evidence": "read: " + ", ".join(e for e in r["_ev"] if e)}
                for r in runs.values()]
    return {"nodes": rows, "runs_on": run_rows, "envs": sorted(envs), "extra": extra}


def _split(x: str) -> tuple:
    m = re.match(r"^(.*):(\d+)$", x)
    return (m.group(1), int(m.group(2))) if m else (x,)


# ---------------------------------------------------------------- merging the free rows into the tables

def merge(nodes: list[dict], runs: list[dict], fresh: dict) -> tuple[list[dict], list[dict], list[str]]:
    """The tables with loom's `read:` rows re-read: new facts added, facts that are gone dropped, the rest updated
    in place. Cited and user rows are never touched. Returns (nodes, runs, what changed)."""
    notes = []
    fn = {r["name"]: r for r in fresh["nodes"]}
    fr = {(r["component"], r["node"]): r for r in fresh["runs_on"]}
    have_n = {n["name"] for n in nodes if n["origin"] != "read"}
    out_n = []
    for n in nodes:
        if n["origin"] != "read":
            out_n.append(n)
        elif n["name"] in fn and n["name"] not in have_n:
            new = dict(n, **{k: fn[n["name"]][k] for k in ("is", "inside", "defined_by", "evidence")})
            if any(new[k] != n[k] for k in ("is", "inside", "defined_by", "evidence")):
                notes.append(f"Node {n['name']}: re-read ({fn[n['name']]['evidence'][6:]})")
            out_n.append(new)
            have_n.add(n["name"])
        else:
            notes.append(f"Node {n['name']}: dropped (what loom read it from is gone)")
    for name, r in fn.items():
        if name not in have_n:
            out_n.append(dict(r, origin="read", stale=False))
            have_n.add(name)
            notes.append(f"Node {name} ({r['is']}): added ({r['evidence'][6:]})")
    have_r = {(r["component"], r["node"]) for r in runs if r["origin"] != "read"}
    out_r = []
    for r in runs:
        k = (r["component"], r["node"])
        if r["origin"] != "read":
            out_r.append(r)
        elif k in fr and k not in have_r:
            if fr[k]["evidence"] != r["evidence"]:
                notes.append(f"{r['component']} runs on {r['node']}: re-read")
            out_r.append(dict(r, evidence=fr[k]["evidence"]))
            have_r.add(k)
        else:
            notes.append(f"{r['component']} runs on {r['node']}: dropped (its evidence is gone)")
    for k, r in fr.items():
        if k not in have_r:
            out_r.append(dict(r, origin="read", stale=False))
            have_r.add(k)
            notes.append(f"{r['component']} runs on {r['node']}: added ({r['evidence'][6:]})")
    return out_n, out_r, notes


# ---------------------------------------------------------------- cited rows: the opt-in model pass

MODEL_FILE = re.compile(r"\.(tf|tfvars|hcl)$|(^|/)Chart\.ya?ml$|(^|/)values[^/]*\.ya?ml$|(^|/)kustomization\.ya?ml$", re.I)
K8S_HINT = re.compile(r"^\s*apiVersion:\s*\S+", re.M)


def model_files(root: Path, files: list[str]) -> list[str]:
    """Terraform, Helm and Kubernetes files: what the opt-in model pass reads."""
    out = []
    for f in files:
        name = PurePosixPath(f).name
        if name == ".terraform.lock.hcl" or "/.terraform/" in f:
            continue
        if MODEL_FILE.search(f):
            out.append(f)
            continue
        if PurePosixPath(f).suffix in (".yaml", ".yml") and not is_ci(f) and not COMPOSE_RE.match(name):
            head = "\n".join((_lines(root, f) or [])[:40])
            if K8S_HINT.search(head) and re.search(r"^\s*kind:\s*\w+", head, re.M):
                out.append(f)
    return out


def fingerprint(root: Path, f: str) -> str:
    try:
        st = (root / f).stat()
    except OSError:
        return ""
    return hashlib.sha1(f"{f}\0{st.st_size}\0{st.st_mtime_ns}".encode()).hexdigest()[:12]


def estimate(root: Path, files: list[str], overhead: int) -> int:
    """Tokens for one pass: config is read whole, about four bytes a token, capped per file."""
    size = 0
    for f in files:
        try:
            size += min((root / f).stat().st_size // 4, 8_000)
        except OSError:
            pass
    return overhead + 1_500 * len(files) // 4 + size if files else 0


def parse_cited(evidence: str) -> dict | None:
    s = (evidence or "").strip()
    if s.lower().startswith("stale:"):
        s = s[6:].strip()
    if not s.lower().startswith("cited:"):
        s = "cited: " + s  # a proposal may leave the mark off
    s = s[6:].strip()
    lit = LIT.search(s)
    cites = [(f, int(n)) for f, n in CITE.findall(LIT.sub("", s))]
    if not cites or not lit:
        return None
    return {"file": cites[0][0], "line": cites[0][1], "literal": lit.group(1)}


def render_cited(f: str, n: int, literal: str, stale: bool = False) -> str:
    s = f"cited: `{f}:{n}` (`{literal}`)"
    return "stale: " + s if stale else s


def _names_node(name: str, line: str, literal: str) -> bool:
    words = [w for w in re.split(r"[^A-Za-z0-9]+", name.lower()) if len(w) >= 3] or [name.lower()]
    low = (line + " " + literal).lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low) for w in words)


def check_line(root: Path, ev: dict, strict: bool) -> tuple[str, int, str]:
    """(status, line, reason) for one cited line: ok, moved (the literal moved within the file), stale, or rejected."""
    bad = "rejected" if strict else "stale"
    lines = _lines(root, ev["file"])
    if lines is None:
        return bad, ev["line"], f"`{ev['file']}` can't be read"
    n, lit = ev["line"], ev["literal"]
    if len(lit) < 3:
        return bad, n, "name a literal of at least 3 characters as (`literal`)"
    if 1 <= n <= len(lines) and lit in lines[n - 1]:
        return "ok", n, ""
    if strict:
        return "rejected", n, f"`{ev['file']}:{n}` doesn't contain `{lit}`"
    hits = [i + 1 for i, l in enumerate(lines) if lit in l]
    if not hits:
        return "stale", n, f"`{lit}` is no longer in `{ev['file']}`"
    return "moved", min(hits, key=lambda i: (abs(i - n), i)), ""


def check_proposal(root: Path, kind: str, row: dict, comps: dict[str, dict], comp_of: dict[str, str],
                   owned: dict[str, list[str]], node_rows: dict[str, dict], points_to) -> tuple[bool, str, str]:
    """A model's proposed row, checked strictly: (ok, evidence to store, reason it was turned down)."""
    ev = parse_cited(row.get("evidence", ""))
    if ev is None:
        return False, "", "write the evidence as `path/to/file:LINE` (`literal`)"
    if ev["file"] not in comp_of:
        return False, "", f"`{ev['file']}` is not a file of a Component on the Weave map"
    status, n, reason = check_line(root, ev, strict=True)
    if status != "ok":
        return False, "", reason
    line = (_lines(root, ev["file"]) or [""] * n)[n - 1]
    if kind == "node":
        if row["is"] not in KINDS:
            return False, "", f"Is must be one of: {', '.join(KINDS)}"
        if row.get("defined_by") and row["defined_by"] not in comps:
            return False, "", f"Defined by '{row['defined_by']}' is not a Component on the Weave map"
        if row.get("defined_by") and comp_of[ev["file"]] != row["defined_by"]:
            return False, "", f"`{ev['file']}` belongs to {comp_of[ev['file']]}, not {row['defined_by']}"
        if row.get("inside") and row["inside"] not in node_rows:
            return False, "", f"Inside '{row['inside']}' is not a Node (propose it first, or leave Inside empty)"
        if not _names_node(row["name"], line, ev["literal"]):
            return False, "", f"`{ev['file']}:{n}` doesn't name the Node '{row['name']}'"
    else:
        if row["component"] not in comps:
            return False, "", f"'{row['component']}' is not a Component on the Weave map"
        nd = node_rows.get(row["node"])
        if not nd:
            return False, "", f"'{row['node']}' is not a Node in the Deployment table"
        side = comp_of[ev["file"]]
        if side not in (row["component"], nd.get("defined_by")):
            return False, "", (f"`{ev['file']}` belongs to {side}; cite a line in {row['component']} or in the "
                               f"Component that defines {row['node']}")
        if side != row["component"] and not points_to(ev["literal"], comps[row["component"]], owned.get(row["component"], [])):
            return False, "", f"`{ev['literal']}` doesn't name {row['component']} (its name, an Also called word or a file name)"
    return True, render_cited(ev["file"], n, ev["literal"]), ""


def recheck(root: Path, nodes: list[dict], runs: list[dict], comps: set[str]) -> tuple[list[dict], list[dict], list[str]]:
    """Free, on every `draft` and `mend`: each cited row's line re-checked. A moved literal gets its new line number,
    a missing one marks the row stale (and the mark comes off when the line shows it again)."""
    notes = []
    names = {n["name"] for n in nodes}

    def one(r: dict, what: str, gone: str | None) -> dict:
        if r["origin"] != "cited":
            return r
        ev = parse_cited(r["evidence"])
        if ev is None:
            return r
        status, n, reason = check_line(root, ev, strict=False)
        if gone and status != "stale":
            status, reason = "stale", gone
        new = render_cited(ev["file"], n, ev["literal"], stale=status == "stale")
        if new != r["evidence"]:
            notes.append(f"{what}: " + {"moved": "its line moved; line number updated", "ok": "its line shows it again",
                                        "stale": f"stale ({reason}); offered for reading again"}[status])
            return dict(r, evidence=new, stale=status == "stale")
        return r

    nodes = [one(n, f"Node {n['name']}", None) for n in nodes]
    runs = [one(r, f"{r['component']} runs on {r['node']}",
                f"{r['component']} is no longer on the Weave map" if r["component"] not in comps else
                f"Node {r['node']} is gone" if r["node"] not in names else None) for r in runs]
    return nodes, runs, notes


# ---------------------------------------------------------------- checks and what the Lens needs

def validate(nodes: list[dict], runs: list[dict], comps: set[str]) -> tuple[list[str], list[str]]:
    """(errors, warnings). Every row needs a known Is and a unique Node; a row of yours that names a Component or
    Node that is gone gets a warning and stays as you wrote it."""
    errors, warnings = [], []
    names = [n["name"] for n in nodes]
    for n in sorted({x for x in names if names.count(x) > 1}):
        errors.append(f"Node '{n}' appears {names.count(n)} times in the Deployment table")
    known = set(names)
    for n in nodes:
        if n["is"] not in KINDS:
            errors.append(f"Node '{n['name']}': unknown Is '{n['is']}' (use one of: {', '.join(KINDS)})")
        if n["origin"] != "user":
            continue
        if n["inside"] and n["inside"] not in known:
            warnings.append(f"your Deployment row '{n['name']}' is Inside '{n['inside']}', which is not a Node any more")
        if n["defined_by"] and n["defined_by"] not in comps:
            warnings.append(f"your Deployment row '{n['name']}' is Defined by '{n['defined_by']}', which is not a Component any more")
    for n in nodes:  # Inside must not go round in a circle
        seen, cur = {n["name"]}, n["inside"]
        parent = {x["name"]: x["inside"] for x in nodes}
        while cur:
            if cur in seen:
                errors.append(f"Node '{n['name']}' is Inside itself (through {cur})")
                break
            seen.add(cur)
            cur = parent.get(cur, "")
    for r in runs:
        if r["origin"] != "user":
            continue
        if r["component"] not in comps:
            warnings.append(f"your Runs on row '{r['component']} | {r['node']}' names a Component that is not on the Weave map")
        if r["node"] not in known:
            warnings.append(f"your Runs on row '{r['component']} | {r['node']}' names a Node that is not in the Deployment table")
    return errors, warnings


def env_of(name: str, nodes: list[dict]) -> str:
    by = {n["name"]: n for n in nodes}
    seen = set()
    cur = by.get(name)
    while cur and cur["name"] not in seen:
        if cur["is"] == "environment":
            return cur["name"]
        seen.add(cur["name"])
        cur = by.get(cur["inside"])
    return ""


def counts(rows: list[dict]) -> dict:
    return {"rows": len(rows), "read": sum(r["origin"] == "read" for r in rows),
            "cited": sum(r["origin"] == "cited" and not r["stale"] for r in rows),
            "stale": sum(r["stale"] for r in rows), "yours": sum(r["origin"] == "user" for r in rows)}


def lens(nodes: list[dict], runs: list[dict], fresh: dict | None, pending: dict | None = None) -> dict:
    """What the dashboard's Runs on Lens draws, and how fresh each table is."""
    extra = (fresh or {}).get("extra", {})
    out_n = [dict({k: n[k] for k in ("name", "is", "inside", "defined_by", "evidence", "origin", "stale")},
                  env=env_of(n["name"], nodes), **extra.get(n["name"], {})) for n in nodes]
    behind = {"nodes": 0, "runs_on": 0}
    if fresh is not None:
        _, _, notes = merge(nodes, runs, fresh)
        behind = {"nodes": sum(x.startswith("Node ") for x in notes), "runs_on": sum(not x.startswith("Node ") for x in notes)}
    return {"nodes": out_n, "runs_on": [{k: r[k] for k in ("component", "node", "evidence", "origin", "stale")} for r in runs],
            "envs": [n["name"] for n in nodes if n["is"] == "environment"],
            "fresh": {"nodes": dict(counts(nodes), behind=behind["nodes"]),
                      "runs_on": dict(counts(runs), behind=behind["runs_on"]),
                      "pass": pending or {"files": [], "tokens": 0}}}
