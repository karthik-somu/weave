"""A stand-in for Telegram's Bot API on this computer, so that no test ever reaches the real one. Standard library only.

    with StandIn() as telegram:
        phone.send(CHAT, "hello", address=telegram.address)
        telegram.sent           # [{"chat": 42, "text": "hello"}]
        telegram.write("yes")   # what a person writes to the bot; the next getUpdates brings it

It answers as https://core.telegram.org/bots/api says: getMe, sendMessage and getUpdates, their parameters in the address, a form or
JSON, and `{"ok": false, "error_code": …, "description": …}` for what it refuses. `trouble` makes every answer go wrong in one way:

  "not found", "unauthorized", "server"   an error whose text quotes the address that was asked for, token and all
  "not ok"        status 200, and `ok` is false
  "page"          status 502 and a web page, as something in between may send, quoting the address
  "garbage"       status 200 and no JSON, quoting the address
  "bad line"      an answer that isn't HTTP, quoting the address
  "redirect"      another address, `elsewhere`, with the same path
  "drop"          the connection ends without an answer
  "silent"        it is open and nothing ever comes
  "drip"          a byte of the answer now and then, without an end; "drip head": the same with its headers
"""
from __future__ import annotations

import http.server
import json
import re
import threading
import time
import urllib.parse

# Shaped like a real one, and put together here so that nothing that looks for tokens takes it for one
SECRET = "AAmadeUp" + "0forTests1only2" + "xyzXYZ_w-v9Q"
TOKEN = "7000000001:" + SECRET
BOT = {"id": 7000000001, "is_bot": True, "first_name": "Made-up weave", "username": "made_up_weave_bot"}
USER = 4200000001               # the account that writes to the bot; a private chat has the number of its account
TROUBLES = ("not found", "unauthorized", "server", "not ok", "page", "garbage", "bad line", "redirect", "drop")     # those that end at once
STUCK = ("silent", "drip", "drip head")


class StandIn(http.server.ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def __init__(self, token: str = TOKEN, trouble: str = "", elsewhere: str = ""):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.token, self.trouble, self.elsewhere = token, trouble, elsewhere
        self.connections = 0                # of any kind, also those that never became a request
        self.requests: list[tuple[str, dict]] = []      # (method of the Bot API, its parameters)
        self.sent: list[dict] = []
        self.updates: list[dict] = []
        self._number, self._lock, self.over = 100, threading.Lock(), threading.Event()

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def __enter__(self) -> StandIn:
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self.over.set()
        self.shutdown()
        self.server_close()

    def verify_request(self, request, client_address) -> bool:
        with self._lock:
            self.connections += 1
        return True

    def handle_error(self, request, client_address) -> None:
        pass                                # a caller that hung up

    def write(self, text: str, user: int = USER, chat: int | None = None, kind: str = "private", **more) -> int:
        """Somebody writes to the bot. `more` goes into the message, such as `reply_to_message` or `forward_origin`. Gives the update's number."""
        with self._lock:
            self._number += 1
            message = {"message_id": self._number, "from": {"id": user, "is_bot": False, "first_name": "Somebody"},
                       "chat": {"id": user if chat is None else chat, "type": kind}, "date": int(time.time()), "text": text, **more}
            self.updates.append({"update_id": self._number, "message": message})
            return self._number

    # ------------------------------------------------ the methods: (status, result or description)

    def getMe(self, _: dict):
        return 200, BOT

    def sendMessage(self, args: dict):
        if not (text := str(args.get("text") or "").strip()):
            return 400, "Bad Request: message text is empty"
        if len(text) > 4096:
            return 400, "Bad Request: message is too long"
        try:
            chat = int(args["chat_id"])
        except (KeyError, ValueError):
            return 400, "Bad Request: chat not found"
        with self._lock:
            self.sent.append({"chat": chat, "text": text})
            return 200, {"message_id": len(self.sent), "from": BOT, "chat": {"id": chat, "type": "private"}, "date": int(time.time()), "text": text}

    def getUpdates(self, args: dict):
        offset, limit, wait = (int(args.get(k) or d) for k, d in (("offset", 0), ("limit", 100), ("timeout", 0)))
        end = time.monotonic() + wait
        while True:
            with self._lock:
                self.updates = [u for u in self.updates if u["update_id"] >= offset]       # asking for later ones confirms the earlier
                got = self.updates[:limit]
            if got or time.monotonic() >= end or self.over.wait(0.05):
                return 200, got


class _Handler(http.server.BaseHTTPRequestHandler):
    server: StandIn

    def log_message(self, *_) -> None:
        pass

    def do_GET(self) -> None:
        self.answer()

    do_POST = do_GET

    def arguments(self) -> dict:
        out = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if "json" in (self.headers.get("Content-Type") or ""):
            return {**out, **json.loads(body or b"{}")}
        return {**out, **dict(urllib.parse.parse_qsl(body.decode()))}

    def say(self, status: int, body: str, kind: str = "application/json", **headers) -> None:
        data = body.encode()
        self.send_response(status)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(data)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def refuse(self, status: int, description: str) -> None:
        self.say(status, json.dumps({"ok": False, "error_code": status, "description": description}))

    def answer(self) -> None:
        args = self.arguments()
        m = re.fullmatch(r"/bot([^/]+)/(\w+)", urllib.parse.unquote(urllib.parse.urlsplit(self.path).path))
        self.server.requests.append((m[2] if m else self.path, args))
        if self.server.trouble:
            return self.go_wrong(self.server.trouble)
        if not m or m[2] not in ("getMe", "sendMessage", "getUpdates") or not re.fullmatch(r"\d+:[\w-]+", m[1]):
            return self.refuse(404, "Not Found")
        if m[1] != self.server.token:
            return self.refuse(401, "Unauthorized")
        status, got = getattr(self.server, m[2])(args)
        if status != 200:
            return self.refuse(status, got)
        self.say(200, json.dumps({"ok": True, "result": got}))

    def go_wrong(self, how: str) -> None:
        asked = f"{self.server.address}{self.path}"
        errors = {"not found": 404, "unauthorized": 401, "server": 500, "not ok": 200}
        if how in errors:
            self.refuse(errors[how], f"can't do {asked}")
        elif how == "page":
            self.say(502, f"<html><body>Bad gateway: {asked}</body></html>", "text/html")
        elif how == "garbage":
            self.say(200, f"nothing at {asked}")
        elif how == "redirect":
            self.say(302, "", Location=f"{self.server.elsewhere}{self.path}")
        elif how == "bad line":
            self.wfile.write(f"no answer for {asked}\r\n\r\n".encode())
        elif how == "drip":
            self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 1000000\r\n\r\n")
            self.drip(b" ")
        elif how == "drip head":
            self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
            self.drip(b"x")
        elif how == "silent":
            self.server.over.wait()
        elif how != "drop":
            raise ValueError(how)
        self.close_connection = True

    def drip(self, byte: bytes) -> None:
        while not self.server.over.wait(0.5):
            self.wfile.write(byte)
            self.wfile.flush()
