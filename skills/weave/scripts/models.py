"""Context windows from published data and running servers (ADR-0018). Standard library only.

Order, never guessing: a local server's loaded window (Ollama, LM Studio, llama.cpp) → the Harness's own
default (a model can run with a smaller window inside a Harness than its API maximum) → models.dev
(cached, re-checked by ETag) → OpenRouter's model list → the snapshot shipped below. Nothing answers →
unknown, and loom asks the user.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

MODELS_DEV = "https://models.dev/api.json"
OPENROUTER = "https://openrouter.ai/api/v1/models"
TIMEOUT = 8
LOCAL_TIMEOUT = 2
NET_ERRORS = (urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError, ValueError)

# The snapshot: context limits only, a few KB, for when there is no network. Refreshed with weave releases.
SNAPSHOT = {
    "as_of": "2026-12-13",
    # A Harness's own defaults where they differ from the API maximum
    "harness": {
        "codex": {"gpt-6.3-astra": 272_000, "gpt-6.2-sol": 500_000},
    },
    # Short names a Harness accepts, mapped to provider/model ids
    "alias": {
        "claude-code": {"opus": "anthropic/claude-opus-5-5", "sonnet": "anthropic/claude-sonnet-5-5",
                        "haiku": "anthropic/claude-haiku-5-5", "fable": "anthropic/claude-fable-5-2"},
        "antigravity": {"pro": "google/gemini-4-carbon", "flash": "google/gemini-4-neon"},
        "gemini": {"pro": "google/gemini-4-carbon", "flash": "google/gemini-4-neon", "flash-lite": "google/gemini-4-hydrogen"},
    },
    "models": {
        "anthropic/claude-fable-5-2": 1_000_000, "anthropic/claude-opus-5-5": 1_000_000,
        "anthropic/claude-sonnet-5-5": 1_000_000, "anthropic/claude-haiku-5-5": 1_000_000,
        "anthropic/claude-haiku-4-5": 200_000,
        "openai/gpt-6.3-astra": 1_050_000, "openai/gpt-6.2-sol": 1_050_000, "openai/gpt-6.1-terra": 1_050_000,
        "openai/gpt-6-luna": 1_050_000,
        "google/gemini-4-carbon": 1_000_000, "google/gemini-4-neon": 1_000_000, "google/gemini-4-hydrogen": 1_000_000,
        "google/gemini-4-live": 128_000,
    },
}
PROVIDER_OF = {"claude-code": "anthropic", "codex": "openai", "antigravity": "google", "gemini": "google",
               "grok": "xai"}
LOCAL = {"ollama", "lmstudio", "llamacpp", "llama.cpp"}


@dataclass
class Window:
    context: int | None
    source: str
    maximum: int | None = None      # a local model's maximum, when the loaded window is smaller

    @property
    def fix(self) -> str:
        if self.maximum and self.context and self.maximum > self.context and self.source.startswith("ollama"):
            want = min(self.maximum, 65_536)
            return f"OLLAMA_CONTEXT_LENGTH={want} (then restart Ollama) gives {want // 1000}k of its {self.maximum // 1000}k"
        if self.maximum and self.context and self.maximum > self.context:
            return f"load the model with a larger context (it supports {self.maximum // 1000}k)"
        return ""


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "weave" / "models"


def _get(url: str, timeout: float, headers: dict | None = None, data: bytes | None = None) -> tuple[int, bytes, dict]:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "weave-loom", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, b"", dict(e.headers or {})
        raise


def cached_json(name: str, url: str, offline: bool) -> dict | None:
    """A catalogue, re-checked by ETag; the cached copy when offline or the network fails."""
    d = cache_dir()
    body, meta = d / f"{name}.json", d / f"{name}.meta.json"
    old = None
    with contextlib.suppress(OSError, json.JSONDecodeError):
        old = json.loads(body.read_text())
    if offline:
        return old
    headers = {}
    with contextlib.suppress(OSError, json.JSONDecodeError):
        if old is not None and (etag := json.loads(meta.read_text()).get("etag")):
            headers["If-None-Match"] = etag
    try:
        status, raw, hdrs = _get(url, TIMEOUT, headers)
    except NET_ERRORS:
        return old
    if status == 304:
        return old
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return old
    with contextlib.suppress(OSError):
        d.mkdir(parents=True, exist_ok=True)
        body.write_text(json.dumps(data))
        meta.write_text(json.dumps({"etag": hdrs.get("ETag") or hdrs.get("etag"), "at": time.time()}))
    return data


# ---------------------------------------------------------------- local servers

def ollama(model: str) -> Window | None:
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
    host = host if host.startswith("http") else f"http://{host}"
    maximum = None
    try:
        _, raw, _ = _get(f"{host}/api/show", LOCAL_TIMEOUT, {"Content-Type": "application/json"},
                         json.dumps({"model": model}).encode())
        show = json.loads(raw)
        info = show.get("model_info") or {}
        arch = info.get("general.architecture", "")
        maximum = info.get(f"{arch}.context_length") or next(
            (v for k, v in info.items() if k.endswith(".context_length")), None)
    except NET_ERRORS:
        return None   # no server, or no such model: not this source
    with contextlib.suppress(*NET_ERRORS):
        _, raw, _ = _get(f"{host}/api/ps", LOCAL_TIMEOUT)
        for m in json.loads(raw).get("models") or []:
            if m.get("name") == model or m.get("model") == model:
                if m.get("context_length"):
                    return Window(int(m["context_length"]), "ollama (loaded)", maximum)
    # a Modelfile's `PARAMETER num_ctx` sets this model's window (Ollama API docs, /api/show `parameters`)
    if (m := re.search(r"^\s*num_ctx\s+(\d+)", str(show.get("parameters") or ""), re.M)):
        ctx = min(int(m[1]), maximum) if maximum else int(m[1])
        return Window(ctx, "ollama (the model's num_ctx)", maximum)
    env = os.environ.get("OLLAMA_CONTEXT_LENGTH", "")
    if env.isdigit() and int(env) > 0:
        ctx = min(int(env), maximum) if maximum else int(env)
        return Window(ctx, "ollama (OLLAMA_CONTEXT_LENGTH)", maximum)
    # Ollama sizes the default by VRAM: 4k under 24 GiB, 32k to 48, 256k above (docs.ollama.com/context-length).
    # loom can't see VRAM, so it plans for the smallest
    ctx = min(4096, maximum) if maximum else 4096
    return Window(ctx, "ollama (default; load the model to see its real window)", maximum)


def lmstudio(model: str) -> Window | None:
    base = os.environ.get("LMSTUDIO_HOST", "http://127.0.0.1:1234")
    try:
        _, raw, _ = _get(f"{base}/api/v1/models", LOCAL_TIMEOUT)
    except NET_ERRORS:
        return None
    for m in json.loads(raw).get("data") or json.loads(raw).get("models") or []:
        if model in (m.get("id"), m.get("key"), m.get("model")):
            maximum = m.get("max_context_length")
            loaded = [i.get("config", {}).get("context_length") for i in m.get("loaded_instances") or []]
            loaded = [x for x in loaded if x]
            if loaded:
                return Window(int(loaded[0]), "lmstudio (loaded)", maximum)
            return Window(int(maximum), "lmstudio (maximum; not loaded)", maximum) if maximum else None
    return None


def _llamacpp_same(mid, model: str) -> bool:
    """A llama-server's model id is its alias or the GGUF path it was started with."""
    mid = str(mid or "")
    return bool(mid) and model in (mid, Path(mid).name, Path(mid).stem)


def llamacpp(model: str) -> Window | None:
    base = os.environ.get("LLAMACPP_HOST", "http://127.0.0.1:8080")
    try:
        _, raw, _ = _get(f"{base}/v1/models", LOCAL_TIMEOUT)
        listed = [m.get("id") for m in json.loads(raw).get("data") or [] if isinstance(m, dict)]
    except NET_ERRORS:
        return None
    try:
        _, raw, _ = _get(f"{base}/props", LOCAL_TIMEOUT)
        props = json.loads(raw)
    except urllib.error.HTTPError:
        props = None   # router mode: /props needs ?model= (llama.cpp server README)
    except NET_ERRORS:
        return None
    if props is not None:   # one model per server: answer only for that model
        if not any(_llamacpp_same(i, model) for i in listed):
            return None
        n = (props.get("default_generation_settings") or {}).get("n_ctx")
        return Window(int(n), "llama.cpp (loaded)") if n else None
    q = urllib.parse.urlencode({"model": model, "autoload": "false"})   # never load a model just to ask
    with contextlib.suppress(*NET_ERRORS):
        _, raw, _ = _get(f"{base}/props?{q}", LOCAL_TIMEOUT)
        if (n := (json.loads(raw).get("default_generation_settings") or {}).get("n_ctx")):
            return Window(int(n), "llama.cpp router (loaded)")
    with contextlib.suppress(*NET_ERRORS):
        _, raw, _ = _get(f"{base}/models", LOCAL_TIMEOUT)
        for m in json.loads(raw).get("data") or []:
            if isinstance(m, dict) and m.get("id") == model:
                mem = m.get("memory") or {}
                eff = (mem.get("effective") or {}).get("n_ctx")
                top = (mem.get("max") or {}).get("n_ctx")
                if eff:
                    return Window(int(eff), "llama.cpp router (loaded)", top)
                if top:
                    return Window(int(top), "llama.cpp router (maximum; not loaded)", int(top))
    return None


# ---------------------------------------------------------------- lookup

def codex_catalog() -> list[dict]:
    """The models Codex itself offers this account, from its own cache file (no network, nothing started)."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        data = json.loads((home / "models_cache.json").read_text())
    except (OSError, ValueError):
        return []
    models = data.get("models") if isinstance(data, dict) else None
    return [m for m in models or [] if isinstance(m, dict) and m.get("slug")]


def codex_listed() -> list[str] | None:
    """Slugs Codex shows in its model picker, or None when Codex has no catalog here."""
    cat = codex_catalog()
    return [m["slug"] for m in cat if m.get("visibility", "list") == "list"] if cat else None


def lookup(harness: str, model: str, offline: bool = False) -> Window:
    """The context window to plan against for `model` run inside `harness`."""
    model = (model or "").strip()
    if not model:
        return Window(None, "no model")
    provider, _, rest = model.partition("/")
    if provider in LOCAL and rest:
        fn = {"ollama": ollama, "lmstudio": lmstudio, "llamacpp": llamacpp, "llama.cpp": llamacpp}[provider]
        w = fn(rest)
        return w or Window(None, f"{provider} is not running or doesn't have {rest}")
    if harness == "codex":
        for m in codex_catalog():
            if m["slug"] == model and m.get("context_window"):
                return Window(int(m["context_window"]) * int(m.get("effective_context_window_percent") or 100) // 100,
                              "Codex's model catalog")
    if (n := SNAPSHOT["harness"].get(harness, {}).get(model)):
        return Window(n, f"{harness} default")
    full = SNAPSHOT["alias"].get(harness, {}).get(model, model)
    provider, _, rest = full.partition("/")
    if not rest:
        provider, rest = PROVIDER_OF.get(harness, ""), full
    if provider == "openrouter" or harness == "openrouter":
        if (n := openrouter(rest if provider == "openrouter" else full, offline)):
            return Window(n, "openrouter")
    if (n := models_dev(provider, rest, offline)):
        return Window(n, "models.dev")
    if (n := SNAPSHOT["models"].get(f"{provider}/{rest}")):
        return Window(n, f"weave snapshot ({SNAPSHOT['as_of']})")
    return Window(None, "not found in models.dev, OpenRouter or weave's snapshot")


def models_dev(provider: str, model: str, offline: bool) -> int | None:
    data = cached_json("models-dev", MODELS_DEV, offline)
    if not isinstance(data, dict):
        return None
    candidates = [data.get(provider)] if provider in data else list(data.values())
    for p in candidates:
        m = ((p or {}).get("models") or {}).get(model)
        if m and (n := (m.get("limit") or {}).get("context")):
            return int(n)
    return None


def openrouter(model: str, offline: bool) -> int | None:
    data = cached_json("openrouter", OPENROUTER, offline)
    for m in (data or {}).get("data") or []:
        if m.get("id") == model:
            n = m.get("context_length") or (m.get("top_provider") or {}).get("context_length")
            return int(n) if n else None
    return None
