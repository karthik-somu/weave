#!/usr/bin/env python3
"""A minimal Agent Client Protocol client: run one Session of any ACP agent on one brief (ADR-0018).

Standard library only. Spec: https://agentclientprotocol.com (Apache-2.0). JSON-RPC 2.0 over the agent's
stdin/stdout, one message per line. The client advertises no file system or terminal, so the agent uses
its own tools; it answers each permission request with the agent's first "allow" option, and logs it.
loom starts this detached, only for a Harness where the user set `dispatch = "acp"`.

Exit codes: 0 the turn ended normally · 1 it stopped for another reason · 2 usage or launch error ·
3 the agent needs a login first · 4 protocol error or timeout.
"""
from __future__ import annotations

import argparse
import json
import queue
import shlex
import subprocess
import sys
import threading
import time

import system
import textio as T

PROTOCOL_VERSION = 1


class AcpError(Exception):
    def __init__(self, msg: str, code: int = 4):
        super().__init__(msg)
        self.code = code


def log(msg: str) -> None:
    print(f"[acp {time.strftime('%H:%M:%S')}] {msg}", flush=True)


class Client:
    def __init__(self, argv: list[str], cwd: str, timeout: float):
        try:
            self.proc = subprocess.Popen(system.program(argv), cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=sys.stdout, **T.TEXT, bufsize=1)
        except OSError as exc:
            raise AcpError(f"could not start {shlex.join(argv)}: {exc}", 2) from exc
        self.timeout = timeout
        self.next_id = 0
        self.pending: dict[int, queue.Queue] = {}
        self.ended = False                 # the agent's output is over, so no answer can come any more
        self.waiting = threading.Lock()    # over `pending` and `ended`
        self.lock = threading.Lock()       # one message at a time to the agent
        self.approvals = 0
        self.text: list[str] = []
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    # -- wire
    def _send(self, msg: dict) -> None:
        msg["jsonrpc"] = "2.0"
        with self.lock:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()

    def request(self, method: str, params: dict, timeout: float | None = None) -> dict:
        self.next_id += 1
        rid, q = self.next_id, queue.Queue()
        with self.waiting:
            if self.ended:
                raise AcpError(f"the agent exited during {method}")
            self.pending[rid] = q
        try:
            self._send({"id": rid, "method": method, "params": params})
        except OSError as exc:
            raise AcpError(f"the agent exited during {method}") from exc
        try:
            msg = q.get(timeout=timeout or self.timeout)
        except queue.Empty as exc:
            raise AcpError(f"no answer to {method} within {int(timeout or self.timeout)}s") from exc
        if msg is None:
            raise AcpError(f"the agent exited during {method}")
        if "error" in msg:
            err = msg["error"] or {}
            text = f"{method} failed: {err.get('message', err)}"
            if err.get("code") == -32000 or "auth" in str(err.get("message", "")).lower():
                raise AcpError(text + " (log in to the agent first)", 3)
            raise AcpError(text)
        return msg.get("result") or {}

    def _read(self) -> None:
        try:
            self._read_all()
        finally:                           # however it ends, nobody goes on waiting
            with self.waiting:
                self.ended = True
                left = list(self.pending.values())
            for q in left:
                q.put(None)

    def _read_all(self) -> None:
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                log(f"agent: {line[:300]}")
                continue
            if "method" in msg and "id" in msg:
                try:
                    self._answer(msg)
                except OSError:
                    log(f"the agent stopped listening before the answer to {msg['method']}")
            elif "method" in msg:
                self._notify(msg)
            elif msg.get("id") in self.pending:
                self.pending.pop(msg["id"]).put(msg)

    # -- the agent asks
    def _answer(self, msg: dict) -> None:
        method, params = msg["method"], msg.get("params") or {}
        if method == "session/request_permission":
            opts = params.get("options") or []
            pick = next((o for o in opts if o.get("kind") in {"allow_once", "allow_always"}), None)
            tool = (params.get("toolCall") or {}).get("title") or (params.get("toolCall") or {}).get("kind") or "a tool call"
            if pick:
                self.approvals += 1
                log(f"approved: {tool} ({pick.get('name') or pick.get('optionId')})")
                self._send({"id": msg["id"], "result": {"outcome": {"outcome": "selected", "optionId": pick["optionId"]}}})
            else:
                log(f"no allow option offered for {tool}; cancelled")
                self._send({"id": msg["id"], "result": {"outcome": {"outcome": "cancelled"}}})
            return
        self._send({"id": msg["id"], "error": {"code": -32601, "message": f"{method} is not offered by this client"}})

    def _notify(self, msg: dict) -> None:
        if msg["method"] != "session/update":
            return
        up = (msg.get("params") or {}).get("update") or {}
        kind = up.get("sessionUpdate")
        if kind == "agent_message_chunk":
            c = up.get("content") or {}
            if c.get("type") == "text":
                self.text.append(c.get("text", ""))
        elif kind in {"tool_call", "tool_call_update"} and up.get("title"):
            log(f"tool: {up.get('title')} {up.get('status', '')}".rstrip())

    def close(self) -> None:
        with_timeout = 5
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=with_timeout)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()


def match_model(values: list[str], model: str) -> str | None:
    """The agent's value for `model`: exact, or under a provider prefix (Hermes lists `openrouter:<id>`)."""
    if model in values:
        return model
    suffix = [v for v in values if ":" in v and v.split(":", 1)[1] == model]
    if suffix:
        return suffix[0]
    provider, _, rest = model.partition("/")
    if rest and f"{provider}:{rest}" in values:
        return f"{provider}:{rest}"
    return None


def set_model(c: Client, session: str, options: list, model: str) -> bool | None:
    """True when set; False when the agent has a model option without this model; None when it has none."""
    options = [o for o in options or [] if isinstance(o, dict)]
    # `category` is display-only and may be missing (ACP schema): fall back to an option called "model"
    found = [o for o in options if o.get("category") == "model"] or \
        [o for o in options if "model" in {str(o.get("id", "")).lower(), str(o.get("name", "")).lower()}]
    for o in found[:1]:
        flat = []
        for v in o.get("options") or []:   # a flat list, or groups that each hold their own options
            if isinstance(v, dict):
                flat += [x for x in v.get("options") or [] if isinstance(x, dict)] if "options" in v else [v]
        values = {str(v.get("value")): v for v in flat}
        names = {str(v.get("name")): str(v.get("value")) for v in values.values() if v.get("name")}
        pick = match_model(list(values), model) or names.get(model)
        if not pick:
            shown = list(values)[:8]
            log(f"model {model} is not among the agent's {len(values)} choices (e.g. {', '.join(shown)})")
            return False
        c.request("session/set_config_option", {"sessionId": session, "configId": o.get("id"), "value": pick})
        log(f"model set to {pick}")
        return True
    return None


def run(command: str, cwd: str, brief: str, model: str = "", model_flag: str = "", timeout: float = 600,
        turn_timeout: float = 4 * 3600) -> int:
    argv = system.split(command)
    if model and model_flag:
        argv += [model_flag, model]
    try:
        c = Client(argv, cwd, timeout)
    except AcpError as exc:
        log(str(exc))
        return exc.code
    try:
        init = c.request("initialize", {"protocolVersion": PROTOCOL_VERSION,
                                        "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False},
                                                               "terminal": False},
                                        "clientInfo": {"name": "weave-loom", "version": "0.13"}})
        log(f"agent: {(init.get('agentInfo') or {}).get('name', argv[0])} (protocol {init.get('protocolVersion')})")
        sess = c.request("session/new", {"cwd": cwd, "mcpServers": []})
        sid = sess.get("sessionId")
        if not sid:
            raise AcpError("session/new returned no sessionId")
        if model:
            done = set_model(c, sid, sess.get("configOptions") or [], model)
            if done is None and not model_flag:
                log(f"the agent offers no model option and no model flag is set; it uses its own default, not {model}")
            elif done is False:
                log(f"it uses its own default model, not {model}: fix the profile's model name to one of its choices")
        res = c.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": brief}]},
                        timeout=turn_timeout)
        stop = res.get("stopReason", "")
        if c.text:
            log("last reply: " + "".join(c.text)[-1500:])
        log(f"stopped: {stop} · {c.approvals} permission(s) approved")
        return 0 if stop == "end_turn" else 1
    except AcpError as exc:
        log(str(exc))
        return exc.code
    finally:
        c.close()


def write_exit(path: str, code: int) -> None:
    """Tell loom how the Session ended, so `loom wait` notices a Session that never reported."""
    if path:
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(f"{code}\n")
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="acp.py", description="Run one ACP agent Session on one brief.")
    ap.add_argument("--command", required=True, help="the agent's ACP launch command, e.g. 'opencode acp'")
    ap.add_argument("--cwd", required=True)
    ap.add_argument("--brief", required=True, help="file holding the brief ('-' for stdin)")
    ap.add_argument("--model", default="")
    ap.add_argument("--model-flag", default="", help="pass the model on the command line when the agent has no model option")
    ap.add_argument("--timeout", type=float, default=600, help="seconds for each setup request")
    ap.add_argument("--exit-file", default="", help="write the exit code here when the Session ends")
    a = ap.parse_args(argv)
    code = 4
    try:
        brief = sys.stdin.read() if a.brief == "-" else T.read(a.brief)
        code = run(a.command, a.cwd, brief, a.model, a.model_flag, a.timeout)
    finally:                               # also after an error nobody expected: `loom wait` looks for this file
        write_exit(a.exit_file, code)
    return code


if __name__ == "__main__":
    T.std()             # its output is a Session's log, which loom reads as UTF-8
    sys.exit(main())
